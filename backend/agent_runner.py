# app/capture/agent_runner.py
from __future__ import annotations

import base64
import json
import os
import time
from typing import Any, Literal
from urllib.parse import urlparse, urlunparse

from openai import OpenAI
from playwright.async_api import BrowserContext, Page, async_playwright
from pydantic import BaseModel, Field


class NormalizedBox(BaseModel):
    x: float = Field(ge=0.0, le=1.0)
    y: float = Field(ge=0.0, le=1.0)
    width: float = Field(ge=0.0, le=1.0)
    height: float = Field(ge=0.0, le=1.0)


class CandidateElement(BaseModel):
    index: int
    role: str
    label: str
    selector: str
    box: NormalizedBox


class AgentDecision(BaseModel):
    thought: str
    action: Literal["click", "fill", "select", "scroll", "done"]
    element_index: int | None = None
    value: str | None = None
    scroll_delta_y: int = 0
    step_title: str
    instruction: str
    voiceover_script: str


class CapturedStepRecord(BaseModel):
    order: int
    url: str
    action: str
    title: str
    instruction: str
    voiceover_script: str
    selector: str
    element_label: str
    normalized_box: NormalizedBox
    screenshot_b64: str
    state_changed: bool


def sanitize_url(raw_url: str) -> str:
    parsed = urlparse(raw_url)
    # Strip query params to avoid leaking tokens/session ids
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))


async def hide_visual_noise(page: Page) -> None:
    await page.add_style_tag(
        content="""
        [id*="intercom"], [class*="intercom"],
        [id*="drift"], [class*="drift"],
        [id*="crisp"], [class*="crisp"],
        [id*="cookie"], [class*="cookie-banner"] {
            display: none !important;
        }
        """
    )


async def extract_candidates(page: Page, limit: int = 45) -> list[CandidateElement]:
    raw_items: list[dict[str, Any]] = await page.evaluate(
        """(maxItems) => {
            const vpW = window.innerWidth || 1440;
            const vpH = window.innerHeight || 900;
            const selectorStr = 'a, button, input, select, textarea, [role="button"], [role="link"], [role="menuitem"], [data-tour]';
            const nodes = Array.from(document.querySelectorAll(selectorStr));
            const out = [];

            for (const el of nodes) {
                if (out.length >= maxItems) break;
                const rect = el.getBoundingClientRect();
                const style = window.getComputedStyle(el);
                if (
                    rect.width < 4 || rect.height < 4 ||
                    style.visibility === 'hidden' || style.display === 'none' ||
                    parseFloat(style.opacity || '1') === 0
                ) continue;
                if (rect.bottom < 0 || rect.top > vpH || rect.right < 0 || rect.left > vpW) continue;

                const tourAttr = el.getAttribute('data-tour') || el.getAttribute('data-testid');
                const idAttr = el.id ? `#${CSS.escape(el.id)}` : '';
                const label = (
                    el.getAttribute('aria-label') ||
                    el.getAttribute('placeholder') ||
                    (el.innerText || '').trim() ||
                    el.getAttribute('name') ||
                    el.tagName.toLowerCase()
                ).replace(/\\s+/g, ' ').slice(0, 80);

                let cssSelector = '';
                if (tourAttr) {
                    cssSelector = el.hasAttribute('data-tour')
                        ? `[data-tour="${tourAttr.replace(/"/g, '&quot;')}"]`
                        : `[data-testid="${tourAttr.replace(/"/g, '&quot;')}"]`;
                } else if (idAttr) {
                    cssSelector = idAttr;
                } else {
                    const parts = [];
                    let cur = el;
                    let depth = 0;
                    while (cur && cur.nodeType === 1 && depth < 4) {
                        let seg = cur.tagName.toLowerCase();
                        const parent = cur.parentElement;
                        if (parent) {
                            const siblings = Array.from(parent.children).filter(c => c.tagName === cur.tagName);
                            if (siblings.length > 1) {
                                seg += `:nth-of-type(${siblings.indexOf(cur) + 1})`;
                            }
                        }
                        parts.unshift(seg);
                        cur = parent;
                        depth++;
                    }
                    cssSelector = parts.join(' > ');
                }

                out.push({
                    index: out.length,
                    role: el.getAttribute('role') || el.tagName.toLowerCase(),
                    label,
                    selector: cssSelector,
                    box: {
                        x: Math.max(0, Math.min(1, rect.left / vpW)),
                        y: Math.max(0, Math.min(1, rect.top / vpH)),
                        width: Math.max(0, Math.min(1, rect.width / vpW)),
                        height: Math.max(0, Math.min(1, rect.height / vpH)),
                    }
                });
            }
            return out;
        }""",
        limit,
    )
    return [CandidateElement(**item) for item in raw_items]


async def wait_for_ui_settle(page: Page, quiet_ms: int = 350, max_wait_ms: int = 3500) -> None:
    try:
        await page.wait_for_load_state("networkidle", timeout=max_wait_ms)
    except Exception:
        pass

    await page.evaluate(
        """({ quietMs, maxWaitMs }) => new Promise((resolve) => {
            let timer = null;
            const start = Date.now();
            const finish = () => {
                if (timer) clearTimeout(timer);
                observer.disconnect();
                resolve(true);
            };
            const reset = () => {
                if (timer) clearTimeout(timer);
                if (Date.now() - start >= maxWaitMs) return finish();
                timer = setTimeout(finish, quietMs);
            };
            const observer = new MutationObserver(reset);
            observer.observe(document.body || document.documentElement, {
                childList: true,
                subtree: true,
                attributes: true,
            });
            reset();
            setTimeout(finish, maxWaitMs);
        })""",
        {"quietMs": quiet_ms, "maxWaitMs": max_wait_ms},
    )


async def run_autonomous_capture(
    *,
    start_url: str,
    goal: str,
    max_steps: int = 8,
    cdp_ws_url: str | None = None,
    storage_state_path: str | None = None,
    model: str = "gpt-4o-mini",
) -> list[CapturedStepRecord]:
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    steps: list[CapturedStepRecord] = []

    async with async_playwright() as p:
        if cdp_ws_url:
            browser = await p.chromium.connect_over_cdp(cdp_ws_url)
            context: BrowserContext = (
                await browser.new_context(
                    viewport={"width": 1440, "height": 900},
                    device_scale_factor=2,
                    storage_state=storage_state_path,
                )
            )
        else:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                viewport={"width": 1440, "height": 900},
                device_scale_factor=2,
                storage_state=storage_state_path,
            )

        page = await context.new_page()
        await page.goto(start_url, wait_until="domcontentloaded", timeout=30000)
        await wait_for_ui_settle(page)
        await hide_visual_noise(page)

        history_summary: list[str] = []

        for step_num in range(1, max_steps + 1):
            before_url = sanitize_url(page.url)
            before_text_hash = hash(await page.evaluate("() => (document.body?.innerText || '').slice(0, 4000)"))
            shot_bytes = await page.screenshot(type="webp", quality=85)
            shot_b64 = base64.b64encode(shot_bytes).decode("ascii")
            candidates = await extract_candidates(page)

            prompt_payload = {
                "goal": goal,
                "current_url": before_url,
                "history": history_summary[-6:],
                "interactive_elements": [c.model_dump() for c in candidates],
            }

            response = client.responses.parse(
                model=model,
                input=[
                    {
                        "role": "system",
                        "content": (
                            "You are a product walkthrough agent capturing a clean, outcome-focused demo. "
                            "Pick the single best action to advance the user's goal. "
                            "Choose 'done' once the goal is achieved or no further useful step exists. "
                            "Write concise, active-voice walkthrough copy."
                        ),
                    },
                    {
                        "role": "user",
                        "content": [
                            {"type": "input_text", "text": json.dumps(prompt_payload)},
                            {
                                "type": "input_image",
                                "image_url": f"data:image/webp;base64,{shot_b64}",
                            },
                        ],
                    },
                ],
                text_format=AgentDecision,
            )

            decision: AgentDecision = response.output_parsed
            if decision.action == "done":
                break

            target_box = NormalizedBox(x=0.5, y=0.5, width=0.1, height=0.05)
            target_selector = "body"
            target_label = decision.step_title

            if decision.element_index is not None and 0 <= decision.element_index < len(candidates):
                chosen = candidates[decision.element_index]
                target_box = chosen.box
                target_selector = chosen.selector
                target_label = chosen.label
                locator = page.locator(chosen.selector).first

                if decision.action == "click":
                    await locator.click(timeout=8000)
                elif decision.action == "fill":
                    await locator.fill(decision.value or "", timeout=8000)
                elif decision.action == "select":
                    await locator.select_option(decision.value or "", timeout=8000)
            elif decision.action == "scroll":
                await page.mouse.wheel(0, decision.scroll_delta_y or 400)

            await wait_for_ui_settle(page)
            await hide_visual_noise(page)

            after_url = sanitize_url(page.url)
            after_text_hash = hash(await page.evaluate("() => (document.body?.innerText || '').slice(0, 4000)"))
            state_changed = (before_url != after_url) or (before_text_hash != after_text_hash) or (decision.action == "fill")

            post_shot_bytes = await page.screenshot(type="webp", quality=85)
            post_shot_b64 = base64.b64encode(post_shot_bytes).decode("ascii")

            history_summary.append(
                f"Step {step_num}: {decision.action} '{target_label}' -> url={after_url}, changed={state_changed}"
            )

            # Skip dead clicks that neither navigated nor altered visible UI state
            if not state_changed and decision.action == "click":
                continue

            steps.append(
                CapturedStepRecord(
                    order=len(steps) + 1,
                    url=after_url,
                    action=decision.action,
                    title=decision.step_title,
                    instruction=decision.instruction,
                    voiceover_script=decision.voiceover_script,
                    selector=target_selector,
                    element_label=target_label,
                    normalized_box=target_box,
                    screenshot_b64=post_shot_b64,
                    state_changed=state_changed,
                )
            )
            time.sleep(0.1)

        await context.close()
        if not cdp_ws_url:
            await browser.close()

    return steps