"""Helpers for the studio features that sit on top of record, edit, and share."""
import copy
import json
import re
import secrets
from urllib.parse import urlparse, urlunparse

PRESETS = {
    "standard": (1280, 800),
    "docs": (960, 600),
    "square": (800, 800),
    "master": (1280, 800),
    "vertical": (720, 1280),
    "hook": (1280, 800),
}
VIEWPORTS = {
    "desktop": {"width": 1280, "height": 800},
    "mobile": {"width": 390, "height": 844},
}


def substitute(value, variables: dict | None):
    if not value or not variables:
        return value
    def repl(match):
        return str(variables.get(match.group(1), match.group(0)))
    return re.sub(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}", repl, str(value))


def environment_base(project: dict) -> str:
    envs = project.get("environments") or {}
    active = project.get("active_environment") or "production"
    base = (envs.get(active) or project.get("target_url") or "").strip()
    return base.rstrip("/")


def rewrite_url(url: str | None, project: dict) -> str | None:
    if not url:
        return url
    base = environment_base(project)
    if not base or not url.startswith(("http://", "https://")):
        return url
    target = project.get("target_url") or ""
    if not target:
        return url
    src, dest = urlparse(target), urlparse(base)
    if not dest.netloc or src.netloc == dest.netloc:
        return url
    parsed = urlparse(url)
    if parsed.netloc != src.netloc:
        return url
    return urlunparse((dest.scheme or parsed.scheme, dest.netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))


def element_selector(el: dict) -> str:
    """Recorder selector for one control returned by Capture next.

    Same order as the studio picker: test id, id, visible text, aria label,
    then the bare tag. The condition pick-list uses this so the user picks a
    control instead of typing its selector.
    """
    if not isinstance(el, dict):
        return ""
    testid = str(el.get("testid") or "").strip()
    if testid:
        return f"[data-testid={json.dumps(testid)}]"
    ident = str(el.get("id") or "").strip()
    if ident:
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", ident):
            return f"#{ident}"
        return f"[id={json.dumps(ident)}]"
    text = str(el.get("text") or "").strip()[:60]
    if text:
        return f"text={json.dumps(text)}"
    aria = str(el.get("aria") or "").strip()
    if aria:
        return f"[aria-label={json.dumps(aria)}]"
    return str(el.get("tag") or "").strip()


def merge_projects(projects: list) -> tuple[list, list]:
    """Join several demos into one timeline: steps in order, clips re-indexed.

    Each source project keeps its own ``video_clips`` list. The merged project
    holds every clip, so each step's ``video.clip`` index moves by the number
    of clips before it. Steps get new ids because ids are unique per project.
    """
    steps: list[dict] = []
    clips: list[str] = []
    for project in projects or []:
        offset = len(clips)
        clips.extend(project.get("video_clips") or [])
        for step in project.get("steps") or []:
            item = copy.deepcopy(step)
            item["id"] = f"st_{secrets.token_hex(6)}"
            video = item.get("video")
            if isinstance(video, dict) and isinstance(video.get("clip"), int):
                item["video"] = {**video, "clip": video["clip"] + offset}
            steps.append(item)
    return steps, clips


def prepare_step(step: dict, project: dict) -> dict:
    ready = dict(step)
    variables = project.get("variables") or {}
    ready["text"] = substitute(ready.get("text"), variables)
    ready["url"] = rewrite_url(substitute(ready.get("url"), variables), project)
    ready["caption"] = substitute(ready.get("caption"), variables)
    return ready


def estimate_seconds(project: dict) -> int:
    steps = project.get("steps") or []
    login = project.get("login") or {}
    extra = 12 if login.get("url") else 0
    passes = 2 if project.get("viewport") == "both" else 1
    body = sum(0 if s.get("scene_type") else 14 if s.get("action") == "scroll" else 8 for s in steps)
    return (body + extra) * passes


def transcript(project: dict, fmt: str = "txt") -> str:
    lines = []
    clock = 0
    for i, step in enumerate(project.get("steps") or [], 1):
        text = (step.get("voiceover") or step.get("caption") or step.get("action") or "").strip()
        ms = int(step.get("audio_duration_ms") or step.get("duration_ms") or 3000)
        if fmt == "vtt":
            lines.append(f"{_ts(clock)} --> {_ts(clock + ms)}")
            lines.append(text or " ")
            lines.append("")
        else:
            chapter = step.get("chapter")
            prefix = f"{chapter} — " if chapter else ""
            lines.append(f"{i}. {prefix}{text}")
        clock += ms
    if fmt == "vtt":
        return "WEBVTT\n\n" + "\n".join(lines)
    return "\n".join(lines)


def _ts(ms: int) -> str:
    s, milli = divmod(max(ms, 0), 1000)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}.{milli:03d}"


# ---------- Playwright import ----------
#
# ``parse_playwright`` reads a pasted Playwright test and returns studio steps.
# It is a reader, not a JavaScript parser: every statement is reduced to a
# *shape* (the statement lowercased, with each string literal replaced by
# §N) and matched against the patterns below. That covers single and double
# quotes, Python's ``get_by_role`` spelling, extra whitespace, and chained
# calls split across lines, without adding a JS parser to the API image.
#
# Supported constructs (anything else is ignored):
#   page.goto(url)                                -> goto
#   page.locator(sel).click()                     -> click (dblclick/check too)
#   page.locator(sel).hover()                     -> hover
#   page.locator(sel).fill(text) / .type(text)    -> type
#   page.locator(sel).press(key)                  -> press
#   getByRole|getByText|getByLabel|getByPlaceholder|getByTestId(...) + above
#   page.click(sel) / page.fill(sel, text)        -> click / type (two-argument)
#   page.mouse.wheel(0, px), evaluate(scrollBy…) -> scroll
#   page.waitForTimeout(ms)                       -> wait
#   expect(locator).toContainText(text)            -> assert
#
# Playwright locators are mapped onto the selector strings the recorder
# resolves through ``engine._locate``: ``role=…[name="…"]``, ``text=…`` or CSS.
_PW_TOKEN = "§"
_PW_STRING = re.compile(r"""(['"])((?:\\.|(?!\1).)*)\1""")
_PW_COMMENT_OR_STRING = re.compile(
    r"""(?P<str>(['"])(?:\\.|(?!\2).)*\2)|/\*.*?\*/|//[^\n]*""", re.S)
_PW_LOCATOR = (
    r"(?:"
    r"locator\s*\(\s*§(?P<css>\d+)\s*\)"
    r"|get_?by_?role\s*\(\s*§(?P<role>\d+)\s*(?:,\s*(?P<opts>\{[^}]*\}|[^)]*))?\s*\)"
    r"|get_?by_?text\s*\(\s*§(?P<text>\d+)\s*\)"
    r"|get_?by_?label\s*\(\s*§(?P<label>\d+)\s*\)"
    r"|get_?by_?placeholder\s*\(\s*§(?P<placeholder>\d+)\s*\)"
    r"|get_?by_?test_?id\s*\(\s*§(?P<testid>\d+)\s*\)"
    r")"
    r"(?:\s*\.\s*(?:first|last|nth)\s*\([^)]*\))?"
)
_PW_ACTION = re.compile(
    _PW_LOCATOR
    + r"\s*\.\s*(?P<act>click|dblclick|hover|fill|type|press|check|uncheck)"
    r"\s*\(\s*(?:§(?P<arg>\d+))?[^)]*\)"
)
_PW_PAGE_CALL = re.compile(
    r"\bpage\s*\.\s*(?P<act>click|dblclick|hover|fill|type|press|check|select_option)"
    r"\s*\(\s*§(?P<sel>\d+)\s*(?:,\s*§(?P<arg>\d+))?\s*\)"
)


def _pw_statements(source: str) -> list[str]:
    """Split a test into one-line statements, keeping chained calls whole."""
    def keep_strings(match: re.Match) -> str:
        return match.group("str") if match.group("str") else " "

    text = _PW_COMMENT_OR_STRING.sub(keep_strings, source or "")
    text = re.sub(r"\bawait\b", " ", text)
    joined: list[str] = []
    pending = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if pending and (line.startswith(".") or pending.count("(") > pending.count(")")):
            pending = f"{pending} {line}"
            continue
        if pending:
            joined.append(pending)
        pending = line
    if pending:
        joined.append(pending)
    out: list[str] = []
    for chunk in joined:
        for piece in chunk.split(";"):
            piece = re.sub(r"\s+", " ", piece).strip()
            if piece:
                out.append(piece)
    return out


def _pw_shape(statement: str) -> tuple[str, list[str]]:
    """Lowercased statement with every string literal swapped for §N."""
    values: list[str] = []

    def swap(match: re.Match) -> str:
        values.append(match.group(2))
        return f"{_PW_TOKEN}{len(values) - 1}"

    return _PW_STRING.sub(swap, statement).lower(), values


def _pw_attr(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def _pw_role_name(opts: str, values: list[str]) -> str:
    found = re.search(r"name\s*[:=]\s*§(\d+)", opts or "")
    return values[int(found.group(1))].strip() if found else ""


def _pw_selector(match: re.Match, values: list[str]) -> tuple[str | None, list[str]]:
    """Map one Playwright locator onto a recorder selector plus fallbacks."""
    if match.group("css") is not None:
        return values[int(match.group("css"))].strip(), []
    # Each primary below is the form measured to resolve exactly the elements
    # Playwright's own locator resolves (tests/test_import_locators.py): getByRole
    # matches a name substring, so the role selector needs [name*="…"i];
    # getByLabel also reads <label for>, which only internal:label covers;
    # getByPlaceholder is case-insensitive and substring.
    #
    # internal:label is a Playwright-internal engine, not documented selector
    # syntax, so it is the one mapping here that could change under an upgrade.
    # The fallbacks are what keep such a step working then, and the fidelity
    # test compares this selector against get_by_label on every run, so a change
    # fails in CI rather than in a customer's recording.
    if match.group("role") is not None:
        role = values[int(match.group("role"))].strip()
        name = _pw_role_name(match.group("opts") or "", values)
        if not name:
            return f"role={role}", []
        escaped = _pw_attr(name)
        return (f'role={role}[name*="{escaped}"i]',
                [f'role={role}[name="{escaped}"i]', f"text={name}"])
    if match.group("text") is not None:
        return f"text={values[int(match.group('text'))].strip()}", []
    if match.group("label") is not None:
        label = values[int(match.group("label"))].strip()
        escaped = _pw_attr(label)
        return (f'internal:label="{escaped}"',
                [f'[aria-label="{escaped}"]', f'label:text-is("{escaped}") + input'])
    if match.group("placeholder") is not None:
        value = values[int(match.group("placeholder"))].strip()
        escaped = _pw_attr(value)
        return f'[placeholder*="{escaped}" i]', [f'[placeholder="{escaped}" i]']
    if match.group("testid") is not None:
        value = values[int(match.group("testid"))].strip()
        return f'[data-testid="{_pw_attr(value)}"]', []
    return None, []


def _pw_label(selector: str) -> str:
    """A short human label for a caption, taken from the selector itself."""
    named = re.search(r'\[name\*?="([^"]*)"', selector)
    if named:
        return named.group(1)
    if selector.startswith("text="):
        return selector[5:]
    return selector[:48]


def _pw_make(action: str, selector: str, fallbacks: list[str], caption: str, text: str | None = None) -> dict:
    step = {"action": action, "selector": selector, "caption": caption, "voiceover": ""}
    if fallbacks:
        step["fallback_selectors"] = fallbacks
    if text is not None:
        step["text"] = text
    return step


def _pw_action_step(act: str, selector: str | None, arg: str, fallbacks: list[str]) -> dict | None:
    if not selector:
        return None
    label = _pw_label(selector)
    if act in {"click", "dblclick", "check", "uncheck"}:
        return _pw_make("click", selector, fallbacks, f"Click {label}")
    if act == "hover":
        return _pw_make("hover", selector, fallbacks, f"Hover {label}")
    if act in {"fill", "type"}:
        return _pw_make("type", selector, fallbacks, f"Type into {label}", arg)
    if act == "press":
        key = arg or "Enter"
        return {"action": "press", "text": key, "selector": "body", "caption": f"Press {key}", "voiceover": ""}
    return None


def _pw_step(shape: str, values: list[str]) -> dict | None:
    """One step for one statement, or None when the statement is not a demo action."""
    goto = re.search(r"\.\s*goto\s*\(\s*§(\d+)", shape)
    if goto:
        url = values[int(goto.group(1))].strip()
        return {"action": "goto", "url": url, "caption": f"Open {url}", "voiceover": ""}

    key = re.search(r"keyboard\s*\.\s*press\s*\(\s*§(\d+)", shape)
    if key:
        pressed = values[int(key.group(1))].strip()
        return {"action": "press", "text": pressed, "selector": "body",
                "caption": f"Press {pressed}", "voiceover": ""}

    call = _PW_PAGE_CALL.search(shape)
    if call:
        act = call.group("act")
        selector = values[int(call.group("sel"))].strip()
        arg = values[int(call.group("arg"))] if call.group("arg") else ""
        if act == "press" and not arg:
            return _pw_action_step("press", "body", selector, [])
        return _pw_action_step(act, selector, arg, [])

    match = _PW_ACTION.search(shape)
    if match:
        selector, fallbacks = _pw_selector(match, values)
        arg = values[int(match.group("arg"))] if match.group("arg") else ""
        return _pw_action_step(match.group("act"), selector, arg, fallbacks)

    wheel = re.search(r"wheel\s*\(\s*-?\d+\s*,\s*(-?\d+)\s*\)", shape)
    if wheel:
        amount = int(wheel.group(1))
        return {"action": "scroll", "amount": amount, "caption": f"Scroll {amount}px", "voiceover": ""}

    script = re.search(r"evaluate\s*\(\s*§(\d+)", shape)
    if script:
        by = re.search(r"scroll(?:by|to)?\s*\(\s*[^,]*,\s*(-?\d+)", values[int(script.group(1))].lower())
        if by:
            amount = int(by.group(1))
            return {"action": "scroll", "amount": amount, "caption": f"Scroll {amount}px", "voiceover": ""}

    pause = re.search(r"wait_?for_?timeout\s*\(\s*(\d+)", shape)
    if pause:
        ms = max(0, min(int(pause.group(1)), 30000))
        return {"action": "wait", "wait_ms": ms, "caption": f"Pause {ms}ms", "voiceover": ""}

    expectation = re.search(r"to_?(?:contain_?text|have_?text)\s*\(\s*§(\d+)", shape)
    if expectation:
        expected = values[int(expectation.group(1))].strip()
        return {"action": "assert", "text": expected,
                "caption": f"Verify “{expected}”", "voiceover": ""}
    return None


def parse_playwright(source: str) -> list[dict]:
    steps = []
    for statement in _pw_statements(source):
        step = _pw_step(*_pw_shape(statement))
        if step:
            steps.append(step)
    return steps


def speak(text: str, glossary: list | None) -> str:
    out = text or ""
    for item in glossary or []:
        word = (item.get("word") or "").strip()
        spoken = (item.get("spoken") or "").strip()
        if word and spoken:
            out = re.sub(rf"\b{re.escape(word)}\b", spoken, out, flags=re.IGNORECASE)
    return out


def publish_diff(current: list, published: list) -> dict:
    pub = {s.get("id"): s for s in published or [] if s.get("id")}
    cur_ids = {s.get("id") for s in current or [] if s.get("id")}
    added = sum(1 for s in current or [] if s.get("id") and s.get("id") not in pub)
    removed = sum(1 for s in published or [] if s.get("id") and s.get("id") not in cur_ids)
    changed = []
    keys = ("caption", "voiceover", "selector", "action", "url", "text", "scene_type", "scene", "exit_trigger", "skippable")
    for step in current or []:
        old = pub.get(step.get("id"))
        if not old:
            continue
        fields = [k for k in keys if (step.get(k) or "") != (old.get(k) or "")]
        if (step.get("screenshot_path") or "") != (old.get("screenshot_path") or ""):
            fields.append("frame")
        if fields:
            changed.append({"id": step.get("id"), "fields": fields, "caption": step.get("caption") or ""})
    return {"added": added, "removed": removed, "changed": changed}


def apply_track(steps: list, track: str) -> list:
    if track != "alt":
        return steps
    out = []
    for step in steps:
        copy = dict(step)
        if copy.get("caption_alt"):
            copy["caption"] = copy["caption_alt"]
        if copy.get("voiceover_alt"):
            copy["voiceover"] = copy["voiceover_alt"]
            copy["audio_path"] = copy.get("audio_path_alt")
            copy["audio_duration_ms"] = copy.get("audio_duration_alt")
        out.append(copy)
    return out


def assert_public_url(url: str) -> str:
    """Shared outbound destination check (delegates to netpolicy)."""
    import netpolicy
    return netpolicy.validate_url_sync(url).url


def public_view(project: dict) -> dict | None:
    """Return an explicit, immutable published release view, or None if not published.

    Never falls back to draft ``project["steps"]`` so unpublished edits cannot leak.
    """
    import copy
    published = project.get("published") or {}
    steps = published.get("steps")
    if not isinstance(steps, list) or not steps:
        return None
    view = dict(project)
    view["steps"] = copy.deepcopy(steps)
    view["name"] = published.get("name") or project.get("name")
    view["brand"] = copy.deepcopy(published.get("brand") or project.get("brand"))
    view["narration_mode"] = published.get("narration_mode") or project.get("narration_mode")
    view["cta"] = copy.deepcopy(published.get("cta") or project.get("cta"))
    view["published_at"] = published.get("published_at")
    view["release_id"] = published.get("release_id")
    return view
