# autonomous_agent.py
"""Goal-driven browser exploration for one-click demos.

Instead of pre-scripting every click, the agent loops
observe -> decide -> act -> settle -> state-diff on a live,
already-authenticated Playwright page and writes Step-compatible
dicts (selector, fallback_selectors, hotspot, caption, voiceover,
sensitive, ...) straight into the project's step list. The resulting
steps are then recorded, narrated and composited by the existing
job_record / job_voiceover / job_export pipeline.

Decisions come from the same OpenAI account the rest of the app uses
(ai.provider / ai.models), called over httpx so no new dependency is
introduced. `should_stop` lets the server cancel mid-walk.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import random
from typing import Any, Awaitable, Callable, Literal

import httpx
from pydantic import BaseModel, Field

from core import new_id

logger = logging.getLogger(__name__)

DECIDE_SYSTEM = """You drive a browser to create a crisp SaaS product walkthrough. Each turn you see a screenshot and a numbered list of visible interactive elements. Choose the single best action toward the goal; prefer the most direct meaningful path over exhaustive touring. A walkthrough needs a full arc of at least 10 distinct scenes: the opening, the goal itself, and then other valuable screens of the product (features, settings, pricing, reports — whatever this app actually has). Keep choosing new screens even after the goal is shown, until told otherwise; return action='done' only when you have covered the goal AND several more distinct screens. Never revisit a state listed in the history; if an action produced no visible change, that path is a dead end — try a different element or navigate to a different page.

Reply with ONLY a JSON object:
{"thought": "one short sentence", "action": "click|type|scroll|done", "candidate_index": 0, "text": "value to type or null", "scroll_amount": 600, "caption": "title card under 70 chars naming the idea", "voiceover": "one or two present-tense sentences about what is on screen and why it matters"}

Narration rules: never say click, open, navigate, scroll, hover, press, type, or go to. The caption names the idea, not the gesture. The voiceover describes what the viewer is looking at."""

RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}


class ActionPlan(BaseModel):
    thought: str = ""
    action: Literal["click", "type", "scroll", "done"]
    candidate_index: int | None = None
    text: str | None = None
    scroll_amount: int = Field(default=600, ge=-2400, le=2400)
    caption: str = Field(default="", max_length=90)
    voiceover: str = Field(default="", max_length=1000)


class ExplorationCancelled(Exception):
    """Raised when should_stop() reports the run was cancelled."""


async def _settle_page(page: Any, quiet_ms: int = 350, max_ms: int = 3500) -> None:
    """Wait for network and DOM churn to quiet down (bounded)."""
    try:
        await page.wait_for_load_state("networkidle", timeout=max_ms)
    except Exception:
        pass
    await page.evaluate(
        """({ quietMs, maxMs }) => new Promise((resolve) => {
            let timer = null;
            const deadline = Date.now() + maxMs;
            const done = () => {
                if (timer) clearTimeout(timer);
                try { observer.disconnect(); } catch (e) {}
                resolve(true);
            };
            const bump = () => {
                if (timer) clearTimeout(timer);
                if (Date.now() >= deadline) return done();
                timer = setTimeout(done, quietMs);
            };
            const observer = new MutationObserver(bump);
            observer.observe(document.body || document.documentElement, {
                childList: true, subtree: true, attributes: true
            });
            bump();
            setTimeout(done, maxMs);
        })""",
        {"quietMs": quiet_ms, "maxMs": max_ms},
    )


async def _clean_noise(page: Any) -> None:
    """Hide chat widgets and cookie banners that steal clicks and frames."""
    try:
        await page.add_style_tag(
            content="""
            [id*="intercom"], [class*="intercom"],
            [id*="drift"], [class*="drift"],
            [id*="crisp"], [class*="crisp"],
            [id*="onetrust"], [class*="onetrust"],
            [id*="cookie-banner"], [class*="cookie-consent"],
            [class*="toast"], [class*="announcements"] {
                display: none !important;
            }
            """
        )
    except Exception:
        pass  # add_style_tag can race navigation on some drivers


async def _collect_elements(page: Any, limit: int = 40) -> list[dict[str, Any]]:
    """Visible interactive elements with a unique primary selector and fallbacks.

    The primary selector must resolve to EXACTLY ONE element: a generic
    "a"/"button" selector makes every click land on the first match, so the
    page never changes and the walk dead-ends. Stable hooks first
    (data-tour, data-testid, name, id), then a unique CSS path, then an
    explicitly scoped nth= selector. Fallbacks use different strategies
    (text, role) so the recorded replay survives minor UI changes.
    """
    return await page.evaluate(
        """(maxCount) => {
            const w = window.innerWidth || 1280;
            const h = window.innerHeight || 800;

            const cssPath = (el) => {
                const parts = [];
                let node = el;
                while (node && node.nodeType === 1 && parts.length < 5) {
                    let part = node.tagName.toLowerCase();
                    if (node.id) { parts.unshift('#' + CSS.escape(node.id)); break; }
                    const parent = node.parentElement;
                    if (parent) {
                        const sameTag = Array.from(parent.children)
                            .filter((n) => n.tagName === node.tagName);
                        if (sameTag.length > 1)
                            part += `:nth-of-type(${sameTag.indexOf(node) + 1})`;
                    }
                    parts.unshift(part);
                    node = parent;
                }
                return parts.join(' > ');
            };

            const uniqueSelector = (el, tag) => {
                try {
                    const path = cssPath(el);
                    if (document.querySelectorAll(path).length === 1) return path;
                } catch (e) {}
                // Last resort: the element's index among all same-tag nodes.
                const all = Array.from(document.querySelectorAll(tag));
                const idx = all.indexOf(el);
                if (idx >= 0) return `${tag} >> nth=${idx}`;
                return tag;
            };

            const nodes = Array.from(document.querySelectorAll(
                'a, button, input, select, textarea, [role="button"], [role="link"], [data-testid], [data-tour]'
            ));
            const items = [];
            for (const el of nodes) {
                if (items.length >= maxCount) break;
                const r = el.getBoundingClientRect();
                const cs = window.getComputedStyle(el);
                if (r.width < 4 || r.height < 4 || cs.display === 'none' || cs.visibility === 'hidden') continue;
                if (r.bottom < 0 || r.top > h || r.right < 0 || r.left > w) continue;

                const label = (
                    el.getAttribute('aria-label') ||
                    el.getAttribute('placeholder') ||
                    (el.innerText || '').trim() ||
                    el.getAttribute('data-tour') ||
                    el.getAttribute('data-testid') ||
                    el.id ||
                    el.tagName.toLowerCase()
                ).replace(/\\s+/g, ' ').slice(0, 80);

                const testid = el.getAttribute('data-testid');
                const tour = el.getAttribute('data-tour');
                const role = el.getAttribute('role') ||
                    (el.tagName === 'A' ? 'link' : (el.tagName === 'BUTTON' ? 'button' : null));
                const tag = el.tagName.toLowerCase();

                let selector;
                if (tour) selector = `[data-tour="${tour.replace(/"/g, '&quot;')}"]`;
                else if (testid) selector = `[data-testid="${testid.replace(/"/g, '&quot;')}"]`;
                else if (el.name) selector = `${tag}[name="${el.name}"]`;
                else if (el.id) selector = `#${CSS.escape(el.id)}`;
                else selector = uniqueSelector(el, tag);

                // The click target must be unique; a selector matching many
                // elements silently clicks the first one every time.
                if (!selector.includes('nth=') && document.querySelectorAll(selector).length > 1) {
                    selector = uniqueSelector(el, tag);
                }

                const fallbacks = [];
                if (label && label.length >= 2 && label.length <= 60) {
                    fallbacks.push(`text="${label.replace(/"/g, '\\"')}"`);
                    if (el.tagName === 'A') fallbacks.push(`a:has-text("${label.replace(/"/g, '\\"')}")`);
                }
                if (role && label) {
                    fallbacks.push(`role=${role}[name="${label.replace(/"/g, '\\"')}"]`);
                }
                if (el.id && selector !== `#${CSS.escape(el.id)}`) fallbacks.push(`#${CSS.escape(el.id)}`);
                if (testid && !selector.includes('data-testid')) fallbacks.push(`[data-testid="${testid}"]`);

                items.push({
                    index: items.length,
                    tag,
                    label,
                    selector,
                    fallbacks: fallbacks.slice(0, 3),
                    input_type: (el.getAttribute('type') || '').toLowerCase(),
                    hotspot: {
                        x: Math.round(r.left + r.width / 2),
                        y: Math.round(r.top + r.height / 2),
                        width: Math.round(r.width),
                        height: Math.round(r.height),
                    }
                });
            }
            return items;
        }""",
        limit,
    )


def _state_sig(url: str, body_text: str) -> str:
    return hashlib.sha1(f"{url}::{body_text[:3000]}".encode()).hexdigest()


async def _focus_point(page: Any) -> dict:
    """Center-of-attention box for non-interactive scenes (the opening shot,
    scroll reveals): the largest text block in view, else the viewport
    middle. The same width/height shape the recorder's hotspots use, so the
    zoom camera, highlight box and annotations all read it."""
    try:
        box = await page.evaluate(
            """() => {
                const w = window.innerWidth || 1280, h = window.innerHeight || 800;
                let best = null;
                for (const el of document.querySelectorAll('h1,h2,h3,h4,p,li,section,article,[class*="card"],[class*="panel"],[class*="hero"]')) {
                    const r = el.getBoundingClientRect();
                    if (r.width < 60 || r.height < 30 || r.height > h * 0.7) continue;
                    if (r.bottom < 0 || r.top > h || r.right < 0 || r.left > w) continue;
                    const area = r.width * r.height;
                    if (!best || area > best.area) best = { area, r };
                }
                if (!best) return null;
                const r = best.r;
                return { x: Math.round(r.left), y: Math.round(r.top),
                         width: Math.round(r.width), height: Math.round(r.height) };
            }"""
        )
        if box:
            return box
    except Exception:
        pass
    return {"x": 240, "y": 300, "width": 800, "height": 200}


async def _body_text(page: Any) -> str:
    try:
        return await page.evaluate("() => (document.body && document.body.innerText || '').slice(0, 4000)")
    except Exception:
        return ""


async def _decide_next(goal: str, url: str, title: str, history: list[str],
                       candidates: list[dict], shot_bytes: bytes) -> ActionPlan:
    """Ask the vision model for one action. Retries transient failures and
    one invalid-JSON reply, mirroring ai.ask_json's contract."""
    import ai

    if not candidates:
        candidates = []
    payload_text = json.dumps({
        "goal": goal,
        "url": url,
        "page_title": title,
        "history": history[-8:],
        "candidates": [{k: c.get(k) for k in ("index", "tag", "label", "selector", "input_type")} for c in candidates],
    })
    b64 = base64.b64encode(shot_bytes).decode("ascii")
    content = [
        {"type": "text", "text": payload_text},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
    ]
    key = os.environ.get("OPENAI_API_KEY", "")
    if not key:
        raise ai.AIUnavailable("AI is not configured. Set OPENAI_API_KEY.", "not_configured")
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    stop_model: Exception | None = None  # error that should not fall through to the fallback model
    for model in ai.models():
        last: Exception | None = None
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=120) as client:
                    response = await client.post(
                        f"{base}/chat/completions",
                        headers={"Authorization": f"Bearer {key}"},
                        json={"model": model,
                              "response_format": {"type": "json_object"},
                              "messages": [{"role": "system", "content": DECIDE_SYSTEM},
                                           {"role": "user", "content": content}]},
                    )
            except httpx.HTTPError:
                last = ai.AIUnavailable("Could not reach OpenAI. Check the network and retry.", "network")
                await asyncio.sleep(min(8.0, 0.8 * 2 ** attempt) * (0.75 + random.random() / 2))
                continue
            if response.status_code >= 400:
                last = ai.classify_error(response.status_code, response.text)
                retryable = response.status_code in RETRY_STATUS and last.code != "quota"
                if retryable:
                    await asyncio.sleep(min(8.0, 0.8 * 2 ** attempt) * (0.75 + random.random() / 2))
                    continue
                break  # non-retryable on this model
            raw = response.json()["choices"][0]["message"]["content"]
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                import re as _re
                match = _re.search(r"\{.*\}", raw or "", _re.S)
                if not match:
                    last = ValueError("decision was not valid JSON")
                    continue
                data = json.loads(match.group(0))
            if data.get("action") not in {"click", "type", "scroll", "done"}:
                last = ValueError("decision had no usable action")
                continue
            return ActionPlan(**{k: v for k, v in data.items() if k in ActionPlan.model_fields})
        # this model exhausted its attempts: fall through to the cheaper model
        # unless the failure is one the fallback will share (no key, network)
        if last is not None and getattr(last, "code", "") in {"quota", "model", "upstream", "rate_limit", "not_configured", "network"}:
            stop_model = last
            if getattr(last, "code", "") in {"not_configured", "quota", "network"}:
                break
    raise stop_model or ai.AIUnavailable("OpenAI decision request failed.")


def _step_dict(action: str, plan: ActionPlan, chosen: dict | None, page_url: str,
               hotspot: dict | None = None) -> dict[str, Any]:
    caption = (plan.caption or (chosen or {}).get("label") or "").strip() or "Continue"
    sensitive = bool(chosen and chosen.get("input_type") == "password")
    return {
        "id": new_id("st_"),
        "action": action,
        "url": None,
        "selector": (chosen or {}).get("selector") if action != "scroll" else None,
        "fallback_selectors": ((chosen or {}).get("fallbacks") or []) if action != "scroll" else [],
        "text": plan.text if action == "type" else None,
        "sensitive": sensitive,
        "amount": plan.scroll_amount if action == "scroll" else 600,
        "caption": caption[:90],
        "voiceover": (plan.voiceover or "").strip(),
        "status": "pending",
        "wait_ms": 1000,
        "duration_ms": 8000 if action == "scroll" else 6000,
        "transition": "fade",
        "transition_ms": 800,
        "hotspot": hotspot or ((chosen or {}).get("hotspot")),
    }


async def explore_goal_steps(
    page: Any,
    start_url: str,
    goal: str,
    max_steps: int | None = None,
    min_scenes: int | None = None,
    on_preview: Callable[[bytes, str], Awaitable[None]] | None = None,
    on_progress: Callable[[str], Awaitable[None]] | None = None,
    should_stop: Callable[[], Awaitable[bool]] | None = None,
) -> list[dict[str, Any]]:
    """Run goal-driven exploration on an already-authenticated Playwright Page.

    Every performed action is recorded as a step, so the later
    engine.run_steps replay reproduces the exact walk. The walk aims for
    ``min_scenes`` scenes (default GOAL_MIN_SCENES, 10): once the goal
    itself is covered it keeps touring distinct screens, so the film has
    an opening, the goal, and supporting scenes instead of a few beats.
    States that did not change are kept in the step list (the click
    happened) but noted in the model's history as dead ends.
    """
    if max_steps is None:
        max_steps = int(os.environ.get("GOAL_MAX_STEPS", "16"))
    if min_scenes is None:
        min_scenes = int(os.environ.get("GOAL_MIN_SCENES", "10"))

    async def progress(msg: str) -> None:
        if on_progress is not None:
            try:
                await on_progress(msg)
            except Exception:
                logger.debug("goal progress callback failed", exc_info=True)

    await page.goto(start_url, wait_until="domcontentloaded", timeout=30000)
    await _settle_page(page)
    await _clean_noise(page)

    steps: list[dict[str, Any]] = []
    history: list[str] = []
    seen_sigs: set[str] = set()

    shot = await page.screenshot(type="jpeg", quality=82)
    if on_preview is not None:
        try:
            await on_preview(shot, page.url or "")
        except Exception:
            pass
    try:
        title = await page.title()
    except Exception:
        title = ""
    steps.append({
        "id": new_id("st_"),
        "action": "goto",
        "url": page.url or start_url,
        "caption": f"Open {title or goal[:60]}".strip()[:90],
        "voiceover": (f"We start on {title or 'the home screen'}." if title else f"Starting with {goal[:120]}."),
        "status": "pending",
        "wait_ms": 1000,
        "duration_ms": 6000,
        "transition": "fade",
        "transition_ms": 800,
        "hotspot": await _focus_point(page),
    })
    seen_sigs.add(_state_sig(page.url or "", await _body_text(page)))
    await progress(f"Goal walk started: {goal[:80]} (target: {min_scenes} scenes)")

    dead_ends = 0
    action_failures = 0
    done_votes = 0
    goal_covered = False
    wrap_noted = False
    for _ in range(max_steps):
        if should_stop is not None and await should_stop():
            raise ExplorationCancelled()

        shot = await page.screenshot(type="jpeg", quality=82)
        if on_preview is not None:
            try:
                await on_preview(shot, page.url or "")
            except Exception:
                pass
        candidates = await _collect_elements(page)
        try:
            title = await page.title()
        except Exception:
            title = ""
        plan = await _decide_next(goal, page.url or "", title, history, candidates, shot)
        if plan.action == "done":
            if len(steps) >= min_scenes:
                await progress(f"Goal covered with {len(steps)} scenes — writing the step list.")
                break
            if not goal_covered:
                # The goal is demonstrated but the film is too short. Tour more.
                goal_covered = True
                await progress(
                    f"Goal covered with {len(steps)} scenes — touring {min_scenes - len(steps)} more "
                    f"to reach the {min_scenes}-scene baseline.")
                history.append(
                    "SYSTEM: the goal is demonstrated. Do NOT return done. Now showcase other "
                    "distinct, valuable screens of this product (features, settings, pricing, "
                    "reports — whatever exists). Explore broadly; one screen per action."
                )
                continue
            done_votes += 1
            if done_votes >= 2:
                await progress(f"Model insists there are no more screens after {len(steps)} scenes; stopping.")
                break
            history.append(
                f"SYSTEM: keep going. Do NOT return done until at least {min_scenes} scenes exist. "
                "Pick a new screen, navigate there, and showcase it."
            )
            continue

        chosen = (
            candidates[plan.candidate_index]
            if plan.candidate_index is not None and 0 <= plan.candidate_index < len(candidates)
            else None
        )

        acted = False
        try:
            if plan.action == "click" and chosen:
                loc = page.locator(chosen["selector"]).first
                await loc.scroll_into_view_if_needed(timeout=4000)
                await loc.click(timeout=8000)
                acted = True
            elif plan.action == "type" and chosen and plan.text is not None:
                loc = page.locator(chosen["selector"]).first
                await loc.scroll_into_view_if_needed(timeout=4000)
                await loc.click(timeout=8000)
                await loc.fill(str(plan.text)[:500], timeout=8000)
                acted = True
            elif plan.action == "scroll":
                await page.mouse.wheel(0, plan.scroll_amount)
                acted = True
        except Exception as exc:
            action_failures += 1
            await progress(f"Action failed ({(chosen or {}).get('label') or plan.action}): {str(exc)[:100]}")
            if action_failures >= 3:
                await progress("Three actions failed in a row — stopping the walk.")
                break
            continue

        if not acted:
            break

        await _settle_page(page)
        await _clean_noise(page)

        action_failures = 0
        body = await _body_text(page)
        new_sig = _state_sig(page.url or "", body)
        unchanged = new_sig in seen_sigs
        label = (chosen or {}).get("label")
        history.append(
            f"{plan.action} '{label if chosen else plan.scroll_amount}' -> {page.url}"
            + (" (NO VISIBLE CHANGE — dead end, do not repeat)" if unchanged else "")
        )
        if unchanged:
            dead_ends += 1
        else:
            dead_ends = 0
        seen_sigs.add(new_sig)

        # Scroll scenes carry no control of their own: give them the focus
        # point of what the scroll revealed, so they zoom and highlight too.
        hotspot = (chosen or {}).get("hotspot") if plan.action != "scroll" else None
        if plan.action == "scroll":
            hotspot = await _focus_point(page)
        steps.append(_step_dict(plan.action, plan, chosen, page.url or "", hotspot=hotspot))
        await progress(f"Scene {len(steps)}/{min_scenes}: {plan.action} on '{label or plan.scroll_amount}' at {page.url or ''}")

        if not wrap_noted and len(steps) >= min_scenes:
            wrap_noted = True
            history.append(
                "SYSTEM: the baseline scene count is reached. Return action done on your next turn "
                "to finish the film."
            )

        if dead_ends >= 3:
            if len(steps) >= min_scenes:
                await progress("The page stopped changing — no more distinct screens here.")
                break
            await progress("Page stopped changing — steering to other parts of the product.")
            history.append(
                "SYSTEM: this area is exhausted. Navigate somewhere new (a menu, a different "
                "page of this product) and keep showcasing distinct screens. Do not return done."
            )
            dead_ends = 0

    if len(steps) < min_scenes:
        await progress(f"Walk finished with {len(steps)} scenes (baseline is {min_scenes}).")
    return steps
