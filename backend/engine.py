import asyncio
import contextlib
import json
import os
import sys
import tempfile
import threading
import time
from typing import TYPE_CHECKING, Awaitable, Callable

import netpolicy

if TYPE_CHECKING:
    from pathlib import Path


def _driver_lib_dir(platform: str | None = None) -> "Path | None":
    """Directory with vendored shared libraries for the Playwright driver.

    The driver's bundled Node binary links libatomic.so.1, which minimal
    serverless images (Amazon Linux 2023 on Vercel) do not ship — the
    driver then dies at load with "error while loading shared libraries:
    libatomic.so.1", surfaced to Python as "Connection closed while
    reading from the driver". A copy is vendored under backend/native/lib.
    """
    from pathlib import Path

    if not (platform or sys.platform).startswith("linux"):
        return None
    lib_dir = Path(__file__).resolve().parent / "native" / "lib"
    return lib_dir if (lib_dir / "libatomic.so.1").is_file() else None


def _ensure_driver_runtime() -> None:
    """Make the environment safe for the Playwright Node driver to launch."""
    if os.environ.get("VERCEL"):
        # Serverless filesystems are read-only outside /tmp. If the driver
        # tries to resolve its browser registry under HOME or the package
        # directory it dies before speaking; keep it in /tmp.
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "/tmp/ms-playwright")
    lib_dir = _driver_lib_dir()
    if lib_dir is not None:
        parts = [p for p in os.environ.get("LD_LIBRARY_PATH", "").split(":") if p]
        if str(lib_dir) not in parts:
            os.environ["LD_LIBRARY_PATH"] = ":".join([str(lib_dir), *parts])


def _playwright():
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError("Playwright is not installed. Install it with `pip install playwright` "
                           "and `playwright install chromium`.") from exc
    _ensure_driver_runtime()
    return async_playwright


class _DriverStderr:
    """Temporarily redirect fd 2 to a temp file while the Playwright Node
    driver starts. When the driver dies on a serverless host, Python only
    reports "Connection closed while reading from the driver" — the actual
    reason is whatever the driver printed to stderr, which would otherwise
    vanish into platform logs. Capture it so errors can quote it."""

    def __init__(self):
        self._tmp = None
        self._saved = None
        self._fd = None
        self._locked = False

    def __enter__(self):
        if not _STDERR_LOCK.acquire(blocking=False):
            return self
        self._locked = True
        try:
            self._fd = sys.stderr.fileno()
            self._tmp = tempfile.TemporaryFile()
            self._saved = os.dup(self._fd)
            os.dup2(self._tmp.fileno(), self._fd)
        except Exception:
            self.stop()
        return self

    def stop(self) -> None:
        if self._saved is not None and self._fd is not None:
            try:
                sys.stderr.flush()
            except Exception:
                pass
            try:
                os.dup2(self._saved, self._fd)
            except Exception:
                pass
            try:
                os.close(self._saved)
            except Exception:
                pass
            self._saved = None
        if self._locked:
            self._locked = False
            _STDERR_LOCK.release()

    def tail(self, limit: int = 700) -> str:
        if self._tmp is None:
            return ""
        try:
            self._tmp.seek(0)
            return self._tmp.read().decode("utf-8", "replace").strip()[-limit:]
        except Exception:
            return ""

    def __exit__(self, *exc):
        self.stop()
        if self._tmp is not None:
            try:
                self._tmp.close()
            except Exception:
                pass
            self._tmp = None
        return False


_STDERR_LOCK = threading.Lock()


def _with_driver_stderr(exc: Exception, cap: "_DriverStderr") -> RuntimeError:
    detail = cap.tail()
    base = _short(exc)
    if detail and detail not in base:
        return RuntimeError(f"{base} — the browser driver reported: {detail}")
    return RuntimeError(base)


@contextlib.asynccontextmanager
async def _driver():
    """Start Playwright with driver stderr captured until first connect.

    Yields (playwright, capture). Callers should invoke this only around
    startup + the first browser launch; the capture releases fd 2 when
    stopped or when the context exits. If startup fails, the raised error
    quotes the driver's own stderr instead of the generic closed-connection
    message.
    """
    cap = _DriverStderr()
    with cap:
        cm = _playwright()()
        p = None
        try:
            p = await cm.__aenter__()
            yield p, cap
        except Exception as exc:
            if cap.tail():
                raise _with_driver_stderr(exc, cap) from exc
            raise
        finally:
            if p is not None:
                await cm.__aexit__(None, None, None)

VIEWPORT = {"width": 1280, "height": 800}
MOBILE_VIEWPORT = {"width": 390, "height": 844}
PRE_CAPTURE = {"click"}

INSPECT_JS = """() => {
  const out = [];
  const viewTop = window.scrollY;
  const viewBottom = viewTop + window.innerHeight;
  const els = document.querySelectorAll('a,button,input,textarea,select,[role=button],[data-testid],[aria-label]');
  for (const el of els) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const top = r.top + window.scrollY;
    if (top < viewTop - 8 || top > viewBottom - 8) continue;
    out.push({tag: el.tagName.toLowerCase(), text: (el.innerText || el.value || '').trim().slice(0, 60),
      id: el.id || undefined, name: el.getAttribute('name') || undefined, type: el.getAttribute('type') || undefined,
      placeholder: el.getAttribute('placeholder') || undefined, aria: el.getAttribute('aria-label') || undefined,
      testid: el.getAttribute('data-testid') || undefined, href: (el.getAttribute('href') || '').slice(0, 80) || undefined});
    if (out.length >= 90) break;
  }
    return out;
}"""

BRIEF_JS = """() => ({
  title: (document.title || "").slice(0, 140),
  description: ((document.querySelector('meta[name="description"]') || {}).content || "").slice(0, 280),
  headings: [...document.querySelectorAll("h1,h2")].map((h) => (h.innerText || "").trim().slice(0, 90)).filter(Boolean).slice(0, 8)
})"""


CHROMIUM_ARGS = ["--disable-dev-shm-usage", "--disable-gpu"]


def _enabled() -> bool:
    return (os.environ.get("PLAYWRIGHT_ENABLED") or "true").strip().lower() not in {"0", "false", "no", "off"}


def is_configured() -> bool:
    """Recording drives a local Playwright Chromium; there is no remote browser API.

    The Playwright package is what this check can verify cheaply. Whether the
    browser binary itself is installed is proven by launching it: the Settings
    probe and every recording do exactly that.
    """
    if not _enabled():
        return False
    try:
        import playwright.async_api  # noqa: F401
    except ImportError:
        return False
    return True


def browser_label() -> str:
    """Short admin-facing description of the browser this API launches."""
    return os.environ.get("PLAYWRIGHT_BROWSER_LABEL") or "Chromium via local Playwright"


def launch_timeout_ms() -> int:
    try:
        return max(1000, int(os.environ.get("PLAYWRIGHT_LAUNCH_TIMEOUT_MS", "45000")))
    except ValueError:
        return 45000


def session_seconds() -> int:
    """Optional cap on one browser session. 0 (the default) keeps it open."""
    try:
        return max(0, int(os.environ.get("PLAYWRIGHT_SESSION_SECONDS", "0")))
    except ValueError:
        return 0


async def launch_browser(playwright):
    """Launch the local Chromium build Playwright manages.

    Replaces the previous remote CDP connection: no API key, no websocket,
    and no provider session limit.
    """
    headless = (os.environ.get("PLAYWRIGHT_HEADLESS") or "true").strip().lower() not in {"0", "false", "no", "off"}
    kwargs = {}
    executable = os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE")
    if executable:
        kwargs["executable_path"] = executable
    return await playwright.chromium.launch(
        headless=headless,
        args=list(CHROMIUM_ARGS),
        chromium_sandbox=False,
        timeout=launch_timeout_ms(),
        **kwargs,
    )


def describe(step: dict) -> str:
    a = step.get("action")
    sel = step.get("selector") or ""
    base = {
        "goto": f"Navigating to {step.get('url')}",
        "click": f"Clicking {sel}",
        "type": f"Typing into {sel}",
        "hover": f"Hovering over {sel}",
        "scroll": f"Scrolling {step.get('amount', 600)}px",
        "press": f"Pressing {step.get('text') or 'Enter'}",
        "wait": f"Waiting {step.get('wait_ms', 800)}ms",
    }.get(a, a)
    cond = step.get("condition_selector") or ""
    if not cond:
        return base
    alt = f"else {step['else_action']}" if step.get("else_action") else "else skip"
    return f"If {cond} is on the page: {base}, {alt}"


def _short(exc: Exception) -> str:
    return str(exc).split("\n")[0][:240]


def blocked_page(url: str) -> str | None:
    text = (url or "").lower()
    if "google." in text and "/sorry" in text:
        return ("Google blocked this browser with its unusual-traffic check. "
                "Open the site directly instead of searching Google, then record again.")
    if "challenges.cloudflare.com" in text or "/cdn-cgi/challenge" in text:
        return "Cloudflare blocked this browser. Record a direct visit to a page that does not present a challenge."
    if "captcha" in text and ("google." in text or "hcaptcha" in text or "recaptcha" in text):
        return "A CAPTCHA page stopped the recording. Open the product directly instead of a page that challenges automated browsers."
    return None


def _text_label(selector: str) -> "str | None":
    """The label inside a ``text=`` selector, or None for another engine."""
    raw = (selector or "").strip()
    if not raw.startswith("text="):
        return None
    raw = raw[5:].strip()
    if raw.startswith(("\"", "'")):
        if len(raw) < 2 or raw[-1] != raw[0]:
            return None
        raw = raw[1:-1]
    if not raw or raw.startswith("/") or ">>" in raw:
        return None
    return raw


def _label_aliases(step: dict) -> list[str]:
    """Every label the same control may show, primary first.

    Apps relabel controls as state changes: "Add first property" becomes
    "Manage properties" after the first item exists. ``label_alternatives``
    lists those other labels, so the recorder clicks whichever one is on the
    page instead of failing on the old wording.
    """
    labels: list[str] = []
    primary = _text_label(step.get("selector") or "")
    if primary:
        labels.append(primary)
    for raw in step.get("label_alternatives") or []:
        alias = str(raw or "").strip()
        alias = _text_label(alias) or alias
        if alias and alias not in labels:
            labels.append(alias)
    return labels


def _candidates(step: dict) -> list[str]:
    """Selectors the recorder tries, in order: the step's own comes first.

    A text selector is followed by each accepted label, so a control that was
    renamed between runs is still found. Explicit ``fallback_selectors`` come
    last, because they usually change the engine, not only the wording.
    """
    selector = step.get("selector") or ""
    out: list[str] = [selector] if selector else []
    primary = _text_label(selector)
    for label in _label_aliases(step):
        if label == primary:
            continue
        candidate = "text=" + json.dumps(label)
        if candidate not in out:
            out.append(candidate)
    for fallback in step.get("fallback_selectors") or []:
        if fallback and fallback not in out:
            out.append(fallback)
    return out


class ControlNotFound(RuntimeError):
    """The control, its other labels, and its fallbacks were not on the page."""


async def _locate(page, step: dict, quick: bool = False):
    first, later, scroll = (1200, 700, 800) if quick else (6000, 2500, 5000)
    last = None
    for i, sel in enumerate(_candidates(step)):
        try:
            loc = page.locator(sel).first
            await loc.wait_for(state="visible", timeout=first if i == 0 else later)
            await loc.scroll_into_view_if_needed(timeout=scroll)
            step["resolved_selector"] = sel
            return loc, await loc.bounding_box()
        except Exception as exc:
            last = exc
    raise ControlNotFound(_short(last) if last is not None else "No selector to try")


CONDITION_TIMEOUT_MS = 1200


async def condition_met(page, step: dict, timeout: int = CONDITION_TIMEOUT_MS) -> bool:
    """True when the control in ``condition_selector`` is visible on the page.

    The test runs before the step itself. Found: the step runs as written.
    Not found: the step's else action runs, or the step is skipped when it has
    no else action. Any Playwright selector works, including a regex
    ``text=/Add first|Manage properties/i`` for two possible labels.
    """
    selector = (step.get("condition_selector") or "").strip()
    if not selector:
        return True
    for candidate in _candidates({"selector": selector}):
        try:
            await page.locator(candidate).first.wait_for(state="visible", timeout=timeout)
            return True
        except Exception:
            continue
    return False


async def glide_scroll(page, amount: int, capture: bool = False, on_frame=None) -> list:
    """Move the page in small steps so a person can watch the scroll. A fast replay is one wheel."""
    total = int(amount or 0)
    shots: list = []
    if total == 0:
        return shots
    if not capture and on_frame is None:
        await page.mouse.wheel(0, total)
        return shots
    step_px = 48 if total > 0 else -48
    planned = max(1, abs(total) // 48)
    take_every = max(1, planned // 8)
    left, n = total, 0
    while left:
        chunk = step_px if abs(left) > abs(step_px) else left
        await page.mouse.wheel(0, int(chunk))
        left -= int(chunk)
        n += 1
        await page.wait_for_timeout(140)
        if on_frame:
            await on_frame()
        if capture and n % take_every == 0 and len(shots) < 8:
            try:
                shots.append(await page.screenshot(type="jpeg", quality=80))
            except Exception:
                pass
    return shots


async def _perform(page, step: dict, capture: bool, pace: str = "show"):
    a = step["action"]
    box, pre_shot = None, None
    step["resolved_selector"] = None
    step.pop("branch_taken", None)
    if step.get("condition_selector"):
        if await condition_met(page, step):
            step["branch_taken"] = "then"
        elif not step.get("else_action"):
            step["branch_taken"] = "skip"
            return None, None
        else:
            step["branch_taken"] = "else"
            alt = {**step, "action": step["else_action"], "selector": step.get("else_selector") or None,
                   "text": step.get("else_text"), "url": step.get("else_url") or None, "optional": False}
            alt.pop("condition_selector", None)
            alt.pop("label_alternatives", None)
            alt.pop("fallback_selectors", None)
            if alt["action"] in ("click", "hover", "type") and not alt["selector"]:
                raise ValueError("Else action needs a selector")
            box, pre_shot = await _perform(page, alt, capture, pace)
            step["resolved_selector"] = alt.get("resolved_selector")
            if alt.get("_action_at") is not None:
                step["_action_at"] = alt["_action_at"]
            if alt.get("_motion"):
                step["_motion"] = alt["_motion"]
            return box, pre_shot
    if a == "goto":
        await netpolicy.validate_url(step["url"])
        await page.goto(step["url"], wait_until="domcontentloaded", timeout=30000)
        try:
            await page.wait_for_load_state("networkidle", timeout=6000)
        except Exception:
            pass
    elif a in ("click", "hover", "type"):
        if not step.get("selector"):
            raise ValueError(f"{a} step needs a selector")
        loc, box = await _locate(page, step, quick=pace == "fast")
        if box:
            # Glide the (injected) cursor onto the target so the action is
            # performed on camera instead of teleporting between stills.
            try:
                await page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=24)
                await page.wait_for_timeout(90)
            except Exception:
                pass
        if a == "click":
            if capture:
                pre_shot = await page.screenshot(type="jpeg", quality=85)
            step["_action_at"] = _VideoRecorder.now_ms()
            await loc.click(timeout=10000)
        elif a == "hover":
            step["_action_at"] = _VideoRecorder.now_ms()
            await loc.hover(timeout=10000)
        else:
            step["_action_at"] = _VideoRecorder.now_ms()
            await loc.click(timeout=10000)
            await loc.fill("")
            await loc.press_sequentially(step.get("text") or "", delay=35)
    elif a == "scroll":
        motion = await glide_scroll(page, int(step.get("amount") or 600), capture and pace == "show")
        if motion:
            step["_motion"] = motion
    elif a == "press":
        step["_action_at"] = _VideoRecorder.now_ms()
        key = step.get("text") or "Enter"
        if len(key) > 1 and key not in {"Enter", "Tab", "Escape", "Backspace", "Delete", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"}:
            await page.keyboard.insert_text(key)
        else:
            await page.keyboard.press(key)
    elif a == "assert":
        expected = (step.get("text") or "").strip()
        if not expected:
            raise ValueError("Assert step needs the text to look for")
        content = await page.content()
        if expected.lower() not in content.lower():
            raise RuntimeError(f"Expected to find “{expected}” on {page.url}")
    settle = 80 if pace == "fast" else max(int(step.get("wait_ms") or 0), 1400 if a == "scroll" else 900)
    await page.wait_for_timeout(settle)
    return box, pre_shot


async def _sign_in(page, login: dict | None) -> None:
    if not login or not (login.get("url") or login.get("recipe")):
        return
    if login.get("url"):
        await netpolicy.validate_url(login["url"])
        await page.goto(login["url"], wait_until="domcontentloaded", timeout=30000)
    recipe = [step for step in (login.get("recipe") or []) if step.get("action")]
    if recipe:
        for step in recipe:
            await _perform(page, step, False, "fast")
        return
    if login.get("username"):
        box = page.locator(login.get("user_selector") or "input[type=email], input[name=email], input[type=text]").first
        await box.fill(login["username"])
    if login.get("password"):
        box = page.locator(login.get("password_selector") or "input[type=password]").first
        await box.fill(login["password"])
    await page.locator(login.get("submit_selector") or "button[type=submit], button:has-text('Sign in')").first.click(timeout=10000)
    await page.wait_for_timeout(1200)


CURSOR_JS = """(() => {
  if (window.__fcCursor) return;
  window.__fcCursor = true;
  const boot = () => {
    if (!document.body || document.getElementById('__fc_cursor')) return;
    const style = document.createElement('style');
    style.textContent = '#__fc_cursor{position:fixed;left:0;top:0;width:26px;height:26px;z-index:2147483647;pointer-events:none;filter:drop-shadow(0 2px 6px rgba(0,0,0,.45))}'
      + '#__fc_cursor .ring{position:absolute;left:2px;top:2px;width:16px;height:16px;border:2px solid rgba(255,255,255,.92);border-radius:50%;opacity:0}'
      + '#__fc_cursor.boom .ring{animation:fcboom .45s ease-out}@keyframes fcboom{0%{opacity:.95;transform:scale(.4)}100%{opacity:0;transform:scale(2.8)}}';
    document.head.appendChild(style);
    const el = document.createElement('div');
    el.id = '__fc_cursor';
    el.innerHTML = '<svg width="26" height="26" viewBox="0 0 24 24"><path d="M5 3l14 7-6.5 1.5L9 18z" fill="#fff" stroke="#0f172a" stroke-width="1.6"/></svg><span class="ring"></span>';
    document.body.appendChild(el);
    let tx = innerWidth / 2, ty = innerHeight / 2, x = tx, y = ty, pressed = false;
    addEventListener('mousemove', (e) => { tx = e.clientX; ty = e.clientY; }, true);
    addEventListener('mousedown', () => { pressed = true; el.classList.remove('boom'); void el.offsetWidth; el.classList.add('boom'); }, true);
    addEventListener('mouseup', () => { pressed = false; }, true);
    const loop = () => {
      x += (tx - x) * 0.34; y += (ty - y) * 0.34;
      el.style.transform = 'translate(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px) scale(' + (pressed ? 0.8 : 1) + ')';
      requestAnimationFrame(loop);
    };
    loop();
  };
  if (document.body) boot(); else addEventListener('DOMContentLoaded', boot);
})()"""


async def _install_cursor(context) -> None:
    """Animated on-screen cursor: glides with easing, presses, ripples on click.

    The page has no visible pointer in headless/CDP sessions; this overlay is
    the demo's performer, in both the recorded video and poster screenshots.
    It is JS-driven, so its motion also makes the screencast emit frames.
    """
    try:
        await context.add_init_script(CURSOR_JS)
    except Exception:
        pass


class _VideoRecorder:
    """Streams CDP screencast frames to disk and encodes per-session clips.

    Frames arrive only when the page repaints, each with an epoch-ms
    timestamp. Steps are marked on the same clock and rebased to the clip's
    first frame, giving the player/export an edit decision list:
    step -> (clip, start_ms, end_ms). Encoding mirrors render._slideshow's
    concat-demuxer approach, with our own ffmpeg (no Playwright ffmpeg).
    """

    def __init__(self, enabled: bool = True):
        self.enabled = enabled and os.environ.get("VIDEO_CAPTURE", "true").strip().lower() not in {"0", "false", "no"}
        self.clips: list[dict] = []
        self._clip: dict | None = None

    @staticmethod
    def now_ms() -> float:
        return time.time() * 1000

    async def start(self, page) -> bool:
        if not self.enabled:
            return False
        import tempfile

        clip = {"dir": tempfile.mkdtemp(prefix="fc_clip_"), "frames": [], "t0": None, "started": self.now_ms()}

        def on_frame(frame):
            try:
                idx = len(clip["frames"])
                path = os.path.join(clip["dir"], f"{idx:05d}.jpg")
                with open(path, "wb") as handle:
                    handle.write(frame["data"])
                ts = float(frame["timestamp"])
                if clip["t0"] is None:
                    clip["t0"] = ts
                clip["frames"].append((path, ts))
            except Exception:
                pass

        try:
            await page.screencast.start(on_frame=on_frame, size={"width": 1920, "height": 1200}, quality=88)
        except Exception:
            self._clip = None
            return False
        clip["index"] = len(self.clips)
        self.clips.append(clip)
        self._clip = clip
        return True

    async def stop(self, page) -> None:
        if self._clip is None:
            return
        try:
            await page.screencast.stop()
        except Exception:
            pass
        self._clip = None

    def range_for(self, start_epoch: float, end_epoch: float, action_epoch: float | None = None) -> dict | None:
        clip = self._clip
        if clip is None or clip["t0"] is None:
            return None
        start = max(0, int(start_epoch - clip["t0"]))
        end = max(start + 100, int(end_epoch - clip["t0"]))
        window = {"clip": clip["index"], "start_ms": start, "end_ms": end}
        if action_epoch:
            # When the action itself landed (click/press/first keystroke),
            # so renderers can time the zoom settle and click ripple to it.
            window["action_ms"] = min(end, max(start, int(action_epoch - clip["t0"])))
        return window

    def encode_all(self) -> list[bytes]:
        """Encode each clip to H.264 MP4 bytes (30fps, from frame timestamps)."""
        import subprocess

        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        out: list[bytes] = []
        for clip in self.clips:
            frames = clip["frames"]
            if len(frames) < 2:
                out.append(b"")
                continue
            lines, last = [], None
            for j, (path, ts) in enumerate(frames):
                nxt = frames[j + 1][1] if j + 1 < len(frames) else ts + 500
                dur = max(0.016, min(2.0, (nxt - ts) / 1000))
                lines.append(f"file '{path}'\nduration {dur:.3f}\n")
                last = path
            lines.append(f"file '{last}'\n")
            list_path = os.path.join(clip["dir"], "frames.txt")
            with open(list_path, "w") as handle:
                handle.writelines(lines)
            target = os.path.join(clip["dir"], "clip.mp4")
            subprocess.run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", list_path,
                            "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
                            "-pix_fmt", "yuv420p", "-movflags", "+faststart", target],
                           check=True, capture_output=True)
            with open(target, "rb") as handle:
                out.append(handle.read())
        return out

    def cleanup(self) -> None:
        import shutil

        for clip in self.clips:
            shutil.rmtree(clip["dir"], ignore_errors=True)
        self.clips = []


async def _connect_page(playwright, viewport: dict | None, storage_state: dict | None):
    browser = await launch_browser(playwright)
    kwargs = {"viewport": viewport or VIEWPORT, "device_scale_factor": 1}
    if storage_state:
        kwargs["storage_state"] = storage_state
    context = await browser.new_context(**kwargs)
    await netpolicy.install_browser_guard(context)
    await _install_cursor(context)
    return browser, context, await context.new_page()


@contextlib.asynccontextmanager
async def page_session(viewport: dict | None = None, storage_state: dict | None = None,
                        login: dict | None = None, on_storage=None,
                        on_preview: "Callable[[bytes, str], Awaitable[None]] | None" = None):
    """A single authenticated, network-guarded page for callers that drive
    the browser directly (goal-driven exploration, one-off inspection).

    Mirrors run_steps' setup: driver, browser, guard, cursor, sign-in via
    storage_state or the login recipe, plus the optional low-fps preview
    stream. The caller yields a Page and does its own walking.
    """
    async with _driver() as (p, cap):
        browser = None
        preview_task = None
        try:
            browser, context, page = await _connect_page(p, viewport, storage_state)
            cap.stop()
            if not storage_state:
                await _sign_in(page, login)
                if on_storage is not None:
                    try:
                        await on_storage(await context.storage_state())
                    except Exception:
                        pass

            async def preview_loop() -> None:
                while True:
                    await asyncio.sleep(0.5)
                    try:
                        shot = await page.screenshot(type="jpeg", quality=40)
                        await on_preview(shot, page.url or "")
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        pass

            if on_preview is not None:
                preview_task = asyncio.create_task(preview_loop())
            yield page
        finally:
            if preview_task is not None:
                preview_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await preview_task
            if browser is not None:
                await browser.close()


ProgressFn = Callable[[int, dict, str, dict], Awaitable[None]]
PreviewFn = Callable[[bytes, str], Awaitable[None]]


def settle_state(err: str | None, step: dict, missing: bool = False) -> tuple[str, str | None]:
    """What one step's attempt means: done, skipped, or failed.

    A step whose condition was not met takes the skip path: ``skipped``, with
    no error. So does an ``optional`` step whose control is not on the page.
    Every other error stays a failure.
    """
    if err is None:
        return ("skipped" if step.get("branch_taken") == "skip" else "done"), None
    if missing and step.get("optional"):
        return "skipped", None
    return "failed", err


async def run_steps(steps: list, on_progress: ProgressFn, capture_only: set | None = None, retries: int = 1,
                    viewport: dict | None = None, login: dict | None = None, storage_state: dict | None = None,
                    on_storage=None, record_video: bool = True, on_phase=None, on_preview: PreviewFn | None = None):
    """Record steps in the local Playwright browser.

    ``PLAYWRIGHT_SESSION_SECONDS`` can cap one session (0 = no cap, the
    default); when a cap is set and reached, the browser is relaunched and
    the steps so far are replayed, as the old remote-session limit required.
    """
    budget = session_seconds()
    recorder = _VideoRecorder(enabled=record_video)
    async with _driver() as (p, cap):
        browser = None
        preview_task = None
        try:
            browser, context, page = await _connect_page(p, viewport, storage_state)
            cap.stop()
            await recorder.start(page)
            started = time.monotonic()
            if not storage_state:
                await _sign_in(page, login)
                if on_storage is not None:
                    try:
                        await on_storage(await context.storage_state())
                    except Exception:
                        pass

            async def renew(upto: int) -> None:
                nonlocal browser, context, page, started
                await recorder.stop(page)
                try:
                    await browser.close()
                except Exception:
                    pass
                browser, context, page = await _connect_page(p, viewport, storage_state)
                await recorder.start(page)
                started = time.monotonic()
                if not storage_state:
                    await _sign_in(page, login)
                for prev in steps[:upto]:
                    try:
                        await _perform(page, prev, False, "fast")
                    except Exception:
                        break

            async def preview_loop() -> None:
                # Cheap JPEG stream for the studio player while the worker drives the page.
                while True:
                    await asyncio.sleep(0.4)
                    current = page
                    if on_preview is None or current is None:
                        continue
                    try:
                        shot = await current.screenshot(type="jpeg", quality=28)
                        await on_preview(shot, current.url or "")
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        pass

            if on_preview is not None:
                preview_task = asyncio.create_task(preview_loop())

            for i, step in enumerate(steps):
                if budget and i and time.monotonic() - started > budget:
                    await renew(i)
                capture = capture_only is None or i in capture_only
                await on_progress(i, step, "running", {})
                v_start = recorder.now_ms()
                err, box, pre_shot, attempts, missing = None, None, None, 0, False
                for attempts in range(1, retries + 2):
                    try:
                        box, pre_shot = await _perform(page, step, capture, "show" if capture else "fast")
                        err = None
                        break
                    except Exception as exc:
                        missing = isinstance(exc, ControlNotFound)
                        err = blocked_page(page.url) or _short(exc)
                        if blocked_page(page.url):
                            break
                        wanted = step.get("else_selector") if step.get("branch_taken") == "else" else step.get("selector")
                        if "Timeout" in err and wanted:
                            err = (f"Couldn't find '{wanted}' (or its other labels and fallback "
                                   f"selectors) on {page.url} — try Fix with AI")
                        await page.wait_for_timeout(700)
                state, err = settle_state(err, step, missing)
                shot = pre_shot
                if capture and shot is None and state != "skipped":
                    try:
                        shot = await page.screenshot(type="jpeg", quality=85)
                    except Exception:
                        shot = None
                if on_preview is not None and shot:
                    try:
                        await on_preview(shot, page.url or "")
                    except Exception:
                        pass
                await on_progress(i, step, state, {
                    "screenshot": shot if capture else None, "hotspot": box, "error": err,
                    "attempts": attempts, "url": page.url, "captured": capture,
                    "resolved_selector": step.get("resolved_selector"),
                    "branch_taken": step.get("branch_taken") or "",
                    "motion": step.pop("_motion", None) if capture and state == "done" else None,
                    "video": recorder.range_for(v_start, recorder.now_ms(), step.get("_action_at")) if capture and state == "done" else None,
                })
                if err and blocked_page(page.url):
                    raise RuntimeError(err)
            await recorder.stop(page)
            clips: list[bytes] = []
            if recorder.clips:
                if on_phase is not None:
                    await on_phase("encoding")
                try:
                    clips = await asyncio.to_thread(recorder.encode_all)
                except Exception:
                    clips = []
            return {"video_clips": clips}
        finally:
            if preview_task is not None:
                preview_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await preview_task
            recorder.cleanup()
            if browser is not None:
                await browser.close()


async def _collect_elements(page) -> list:
    try:
        await page.wait_for_load_state("networkidle", timeout=5000)
    except Exception:
        pass
    items = await page.evaluate(INSPECT_JS)
    return [{k: v for k, v in it.items() if v} for it in items]


async def inspect_page(url: str) -> list:
    found = await inspect_after(url, [])
    return found["elements"]


async def read_page(url: str) -> dict:
    """Elements plus the page's own title, description, and headings, for the script."""
    found = await inspect_after(url, [])
    return {"elements": found.get("elements") or [], "brief": found.get("brief") or {}, "url": found.get("url") or url}


async def inspect_after(start_url: str, steps: list, login: dict | None = None, scroll: int = 0,
                        storage_state: dict | None = None) -> dict:
    """Open the target, replay steps, then list the elements visible on that screen."""
    await netpolicy.validate_url(start_url)
    async with _driver() as (p, cap):
        browser, _, page = await _connect_page(p, VIEWPORT, storage_state)
        cap.stop()
        try:
            if not storage_state:
                await _sign_in(page, login)
            await page.goto(start_url, wait_until="domcontentloaded", timeout=30000)
            for i, step in enumerate(steps):
                try:
                    await _perform(page, step, False, "fast")
                except Exception as exc:
                    wall = blocked_page(page.url)
                    if wall:
                        raise RuntimeError(wall) from exc
                    raise RuntimeError(f"Step {i + 1} failed before the scan: {_short(exc)}") from exc
                wall = blocked_page(page.url)
                if wall:
                    raise RuntimeError(wall)
            if scroll:
                await page.mouse.wheel(0, int(scroll))
                await page.wait_for_timeout(400)
            brief = {}
            try:
                brief = await page.evaluate(BRIEF_JS)
            except Exception:
                brief = {}
            return {"url": page.url, "elements": await _collect_elements(page), "brief": brief}
        finally:
            await browser.close()


async def capture_storage(login: dict) -> dict:
    async with _driver() as (p, cap):
        browser, context, page = await _connect_page(p, VIEWPORT, None)
        cap.stop()
        try:
            await _sign_in(page, login)
            return await context.storage_state()
        finally:
            await browser.close()


# Preflight rows: engine.score_script, the /preflight route and check_selectors.py
# all produce these keys, and the studio renders them as-is. Status is one of
# found, ambiguous, missing (selector steps) or ok, failed (every other step).
def _preflight_row(index: int, action: str, status: str, selector: str = "", count: int = 0,
                   via: str = "", resolved: str = "") -> dict:
    row = {"index": index, "action": action, "status": status}
    if action in ("click", "hover", "type"):
        row.update(selector=selector, count=count, via=via, resolved_selector=resolved)
    return row


async def _resolve_candidates(page, step: dict) -> tuple[int, str, str]:
    """How many elements a selector step matches, and which candidate matched.

    The recorder tries the primary selector and then each fallback, so preflight
    has to answer the same question: a dead primary with a live fallback is a
    step that records fine. Returns (count, matched selector, via label); an
    invalid selector counts as no match rather than aborting the whole check.
    """
    for rank, candidate in enumerate(_candidates(step)):
        try:
            count = await page.locator(candidate).count()
        except Exception:
            count = 0
        if count:
            return count, candidate, "primary" if rank == 0 else f"fallback {rank}"
    return 0, step["selector"], ""


async def score_script(start_url: str, steps: list, login: dict | None = None, storage_state: dict | None = None) -> list:
    """Replay a script without saving frames. Each selector is found, ambiguous, or missing.

    Selector steps are resolved the way the recorder resolves them — primary
    first, then each fallback — so a step the recorder would complete with its
    second selector is not reported as missing here. A step that matches but
    cannot be performed (a hidden control, an overlay) is ``failed``, not
    ``found``: the match alone does not mean the recording will work.
    """
    if start_url:
        await netpolicy.validate_url(start_url)
    results = []
    async with _driver() as (p, cap):
        browser, _, page = await _connect_page(p, VIEWPORT, storage_state)
        cap.stop()
        try:
            if not storage_state:
                await _sign_in(page, login)
            if start_url:
                await page.goto(start_url, wait_until="domcontentloaded", timeout=30000)
            for i, step in enumerate(steps):
                action = step.get("action")
                selector = step.get("selector")
                if action in ("click", "hover", "type") and selector and not step.get("condition_selector"):
                    count, matched, via = await _resolve_candidates(page, step)
                    if count == 0 and step.get("optional"):
                        results.append(_preflight_row(i, action, "skipped", selector, 0))
                        continue
                    status = "missing" if count == 0 else "ambiguous" if count > 1 else "found"
                    row = _preflight_row(i, action, status, selector, count,
                                         via=via, resolved=matched if count else "")
                    results.append(row)
                    if count:
                        try:
                            await _perform(page, step, False, "fast")
                        except Exception as exc:
                            row["status"] = "failed"
                            row["error"] = _short(exc)
                    continue
                try:
                    await _perform(page, step, False, "fast")
                    results.append(_preflight_row(i, action, "skipped" if step.get("branch_taken") == "skip" else "ok"))
                except Exception as exc:
                    wall = blocked_page(page.url)
                    row = _preflight_row(i, action, "failed")
                    row["error"] = wall or _short(exc)
                    results.append(row)
                    break
            return results
        finally:
            await browser.close()


async def test_connection() -> None:
    """Launch and close the local browser: proves the binary is installed."""
    async with _driver() as (p, cap):
        browser = await launch_browser(p)
        cap.stop()
        await browser.close()
