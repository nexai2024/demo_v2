#!/usr/bin/env python3
"""Seed a finished sample project so a fresh checkout shows a real showcase.

The demo is a six-step product tour whose screenshots are drawn here with
Pillow, so seeding needs no browser, no recording run and no network. Assets go
through the same storage layer a real recording uses (S3/R2 or the local
fallback), the project is published (``published`` snapshot + ``is_public``),
and the printed share id resolves at ``/share/<id>`` without signing in.

Run it through the venv, from anywhere:

    backend/.venv/bin/python scripts/seed_demo.py
    backend/.venv/bin/python scripts/seed_demo.py --verify
    backend/.venv/bin/python scripts/seed_demo.py --remove

``--verify`` is a read-only smoke test: it reads the demo back the way the
share page does (row, snapshot, every screenshot) and exits non-zero if
something is missing. It writes nothing, so it runs against any store.

``scripts/demo.sh`` calls it with ``--print-share-id`` (stdout: the id only).
Re-seeding replaces the same project id, so it stays a single row.

Seeding writes real rows and real objects, so it refuses to run against what
looks like production data (``APP_ENV=production``, a ``MONGO_URL`` that is not on
this machine, or a non-local ``S3_BUCKET``). Point ``backend/.env`` at a local database, or pass
``--allow-remote`` / set ``ALLOW_DEMO_SEED=1`` when you really mean it.
"""
import argparse
import asyncio
import io
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from core import db, now_iso  # noqa: E402
from storage import get_object, put_object  # noqa: E402

PROJECT_ID = "prj_demo_tour"
SHARE_ID = "demo-appshowcase"
OWNER_ID = "demo_user"
NAME = "AppShowcase product tour"

W, H = 1280, 800
BG = (247, 248, 251)
INK = (15, 23, 42)
MUTED = (100, 116, 139)
LINE = (226, 232, 240)
ACCENT = (99, 102, 241)
WHITE = (255, 255, 255)

_FONT_PATHS = (
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial.ttf"),
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ("/Library/Fonts/Arial Bold.ttf", "/Library/Fonts/Arial.ttf"),
)


def log(message: str) -> None:
    print(f"demo: {message}", file=sys.stderr)


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
_GUARD_BYPASS = {"1", "true", "yes"}


def _host(url: str) -> str:
    """Hostname only. A connection string can carry a password, so never echo it."""
    try:
        return urlsplit(url).hostname or "unknown host"
    except ValueError:
        return "unparsed host"


def _clean_mongo(value: str) -> str:
    """Mirror core._mongo_url, tolerating MONGO_URL=MONGODB_URI="mongodb+srv://..."."""
    raw = (value or "").strip().strip('"').strip("'")
    if raw and not raw.startswith(("mongodb://", "mongodb+srv://")) and "mongodb" in raw:
        raw = raw[raw.index("mongodb"):].strip().strip('"').strip("'")
    return raw


def _remote_targets() -> list[str]:
    """Everything about this configuration that says "this is not a laptop database"."""
    hits: list[str] = []
    env = (os.environ.get("APP_ENV") or "development").strip().lower()
    if env in {"production", "prod"}:
        hits.append(f"APP_ENV={env}")

    # Any MongoDB that is not on this machine counts: Atlas, a managed cluster and
    # a self-hosted production host all look the same from here.
    mongo = _clean_mongo(os.environ.get("MONGO_URL") or "")
    if mongo and _host(mongo) not in _LOCAL_HOSTS:
        hits.append(f"MongoDB at {_host(mongo)}")

    bucket = (os.environ.get("S3_BUCKET") or "").strip()
    if bucket:
        endpoint = (os.environ.get("S3_ENDPOINT_URL") or "").strip()
        if not endpoint:
            hits.append(f"S3 bucket {bucket} (AWS)")
        elif _host(endpoint) not in _LOCAL_HOSTS:
            hits.append(f"S3 bucket {bucket} at {_host(endpoint)}")
    return hits


def assert_local_data_store(action: str, allow_remote: bool) -> None:
    """Refuse to write demo rows/assets into what looks like production.

    The sample project is useful, but it must not appear in a real customer's
    project list or overwrite a project id that production already uses. Both
    seed and remove go through here.
    """
    hits = _remote_targets()
    if not hits or allow_remote:
        return
    log(f"refusing to {action}: this configuration looks like production data")
    for hit in hits:
        log(f"  - {hit}")
    log("The demo belongs in a local database. Either point backend/.env at a")
    log("local MongoDB (or leave MONGO_URL unset for the local store), or re-run")
    log("with --allow-remote (ALLOW_DEMO_SEED=1) if you really mean this store.")
    raise SystemExit(1)


def _font(size: int, bold: bool = False):
    for bold_path, regular_path in _FONT_PATHS:
        candidate = Path(bold_path if bold else regular_path)
        if candidate.exists():
            try:
                return ImageFont.truetype(str(candidate), size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=size)  # Pillow >= 10.1
    except TypeError:  # pragma: no cover - very old Pillow
        return ImageFont.load_default()


def _window(url: str):
    """A 1280x800 canvas with a browser chrome bar and a white app surface."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((24, 20, W - 24, H - 20), 18, fill=WHITE, outline=LINE, width=2)
    d.rounded_rectangle((24, 20, W - 24, 66), 18, fill=(241, 245, 249))
    d.rectangle((24, 50, W - 24, 66), fill=(241, 245, 249))
    for i, colour in enumerate(((239, 68, 68), (245, 158, 11), (34, 197, 94))):
        d.ellipse((50 + i * 22, 37, 62 + i * 22, 49), fill=colour)
    d.rounded_rectangle((140, 32, 560, 56), 12, fill=WHITE, outline=LINE)
    d.text((154, 38), url, font=_font(14), fill=MUTED)
    return img, d


def _text(d, xy, text, size=16, colour=INK, bold=False):
    d.text(xy, text, font=_font(size, bold), fill=colour)


def _pill(d, xy, text, fill=(238, 242, 255), colour=ACCENT, pad=10, size=13):
    x, y = xy
    width = d.textlength(text, font=_font(size, True)) + pad * 2
    d.rounded_rectangle((x, y, x + width, y + size + 14), (size + 14) // 2, fill=fill)
    d.text((x + pad, y + 6), text, font=_font(size, True), fill=colour)


def _card(d, box, radius=16, fill=WHITE):
    d.rounded_rectangle(box, radius, fill=fill, outline=LINE, width=2)


def _sidebar(d):
    d.rounded_rectangle((24, 66, 268, 780), 16, fill=(15, 23, 42))
    d.rectangle((252, 66, 268, 780), fill=(15, 23, 42))
    d.ellipse((56, 100, 84, 128), fill=ACCENT)
    _text(d, (96, 103), "AppShowcase", 17, WHITE, bold=True)
    for i, item in enumerate(("Projects", "Recordings", "Brand kit", "Analytics", "Settings")):
        top = 180 + i * 56
        if i == 0:
            d.rounded_rectangle((44, top - 12, 248, top + 30), 10, fill=(51, 65, 85))
        _text(d, (64, top), item, 16, WHITE if i == 0 else (148, 163, 184), bold=i == 0)


def _kpi(d, x, y, label, value, note):
    _card(d, (x, y, x + 268, y + 110))
    _text(d, (x + 22, y + 20), label, 14, MUTED)
    _text(d, (x + 22, y + 42), value, 34, INK, bold=True)
    _text(d, (x + 22, y + 84), note, 13, (16, 185, 129))


def _screen_hero() -> Image.Image:
    img, d = _window("acme.io")
    _pill(d, (80, 128), "Product tour · 60 seconds")
    _text(d, (80, 186), "Demos that close", 52, bold=True)
    _text(d, (80, 252), "the loop.", 52, ACCENT, bold=True)
    _text(d, (80, 336), "Record your product once. Ship a narrated", 19, MUTED)
    _text(d, (80, 364), "walkthrough to every buyer, doc and landing page.", 19, MUTED)
    d.rounded_rectangle((80, 420, 300, 480), 14, fill=ACCENT)
    _text(d, (124, 440), "Start free", 18, WHITE, bold=True)
    _card(d, (660, 130, 1200, 660))
    d.rounded_rectangle((660, 130, 1200, 200), 16, fill=(248, 250, 252))
    d.rectangle((660, 184, 1200, 200), fill=(248, 250, 252))
    _text(d, (690, 152), "Live demo", 15, MUTED, bold=True)
    for i in range(4):
        y = 240 + i * 92
        d.rounded_rectangle((690, y, 1170, y + 70), 12, fill=(248, 250, 252), outline=LINE)
        d.ellipse((712, y + 20, 742, y + 50), fill=(224, 231, 255))
        d.rounded_rectangle((764, y + 20, 1000 + i * 30, y + 32), 6, fill=(203, 213, 225))
        d.rounded_rectangle((764, y + 40, 900, y + 50), 5, fill=(226, 232, 240))
    return img


def _screen_dashboard() -> Image.Image:
    img, d = _window("acme.io/projects")
    _sidebar(d)
    _text(d, (300, 110), "Projects", 30, bold=True)
    _text(d, (300, 152), "3 demos · 1 recording in progress", 15, MUTED)
    _kpi(d, 300, 196, "Views this month", "4,128", "+18% vs last month")
    _kpi(d, 592, 196, "Avg. completion", "74%", "+6 pts")
    _kpi(d, 884, 196, "Leads captured", "96", "+21")
    _card(d, (300, 336, 1230, 720))
    _text(d, (330, 364), "Name", 14, MUTED, bold=True)
    _text(d, (760, 364), "Status", 14, MUTED, bold=True)
    _text(d, (960, 364), "Updated", 14, MUTED, bold=True)
    rows = (
        ("Onboarding tour", "Published", "2 hours ago"),
        ("Billing walkthrough", "Published", "Yesterday"),
        ("Admin setup", "Draft", "3 days ago"),
        ("Release notes · v2.4", "Recording", "Just now"),
    )
    for i, (name, status, updated) in enumerate(rows):
        y = 400 + i * 78
        d.line((300, y, 1230, y), fill=LINE)
        d.rounded_rectangle((330, y + 26, 360, y + 56), 8, fill=(224, 231, 255))
        _text(d, (376, y + 30), name, 17, bold=True)
        colour = (16, 185, 129) if status == "Published" else (148, 163, 184)
        _pill(d, (760, y + 26), status, fill=(236, 253, 245) if status == "Published" else (241, 245, 249),
              colour=colour, size=12)
        _text(d, (960, y + 32), updated, 14, MUTED)
    return img


def _screen_record() -> Image.Image:
    img, d = _window("acme.io/projects/onboarding/studio")
    _text(d, (64, 110), "Record a flow", 30, bold=True)
    _text(d, (64, 152), "Your click path, captured with narration", 15, MUTED)
    _card(d, (64, 200, 620, 740))
    steps = ("Open the projects list", "Create a new project", "Pick a template",
             "Record the happy path", "Review the captions", "Publish the share link")
    for i, caption in enumerate(steps):
        y = 232 + i * 82
        done = i < 4
        d.ellipse((92, y, 132, y + 40), fill=(224, 231, 255) if done else (241, 245, 249))
        _text(d, (104, y + 8), str(i + 1), 17, ACCENT if done else MUTED, bold=True)
        _text(d, (152, y + 8), caption, 17, INK if done else MUTED, bold=done)
        if done:
            _text(d, (540, y + 8), "done", 13, (16, 185, 129), bold=True)
    _card(d, (660, 200, 1230, 740))
    _text(d, (692, 228), "Preview", 15, MUTED, bold=True)
    d.ellipse((1150, 226, 1164, 240), fill=(239, 68, 68))
    _text(d, (1172, 222), "REC", 12, (239, 68, 68), bold=True)
    d.rounded_rectangle((692, 266, 1198, 620), 12, fill=(248, 250, 252), outline=LINE)
    d.rounded_rectangle((692, 266, 1198, 300), 12, fill=(241, 245, 249))
    for i in range(3):
        y = 330 + i * 84
        d.rounded_rectangle((720, y, 1170, y + 60), 10, fill=WHITE, outline=LINE)
        d.rounded_rectangle((740, y + 22, 980, y + 38), 6, fill=(226, 232, 240))
    d.rounded_rectangle((692, 650, 1198, 664), 7, fill=(226, 232, 240))
    d.rounded_rectangle((692, 650, 1000, 664), 7, fill=ACCENT)
    _text(d, (692, 686), "Step 4 of 6 · auto-advance in 4.2s", 14, MUTED)
    return img


def _screen_brand() -> Image.Image:
    img, d = _window("acme.io/projects/onboarding/brand")
    _text(d, (64, 110), "Brand kit", 30, bold=True)
    _text(d, (64, 152), "Accent, captions and watermark applied to every export", 15, MUTED)
    _card(d, (64, 200, 560, 740))
    _text(d, (92, 232), "Accent", 15, MUTED, bold=True)
    for i, colour in enumerate(((99, 102, 241), (14, 165, 233), (16, 185, 129), (244, 63, 94))):
        x = 92 + i * 78
        d.ellipse((x, 268, x + 60, 328), fill=colour, outline=WHITE, width=3)
    _text(d, (92, 380), "Caption position", 15, MUTED, bold=True)
    d.rounded_rectangle((92, 414, 260, 466), 12, fill=(241, 245, 249), outline=LINE)
    d.rounded_rectangle((228, 420, 254, 460), 10, fill=WHITE, outline=LINE)
    _text(d, (112, 428), "Bottom", 15, INK)
    for i, label in enumerate(("Watermark", "Auto zoom", "Cursor highlight")):
        y = 520 + i * 66
        d.rounded_rectangle((92, y, 156, y + 32), 16, fill=(220, 252, 231))
        d.ellipse((126, y + 2, 154, y + 30), fill=(16, 185, 129))
        _text(d, (176, y + 6), label, 16)
    _card(d, (600, 200, 1230, 740))
    _text(d, (628, 228), "Preview", 15, MUTED, bold=True)
    d.rounded_rectangle((628, 266, 1202, 620), 12, fill=(248, 250, 252), outline=LINE)
    d.rounded_rectangle((680, 300, 1150, 560), 10, fill=(224, 231, 255))
    d.rounded_rectangle((680, 536, 1150, 588), 10, fill=ACCENT)
    _text(d, (704, 550), "This is how your caption looks", 17, WHITE, bold=True)
    return img


def _screen_publish() -> Image.Image:
    img, d = _window("acme.io/projects/onboarding/share")
    _text(d, (64, 110), "Publish", 30, bold=True)
    _text(d, (64, 152), "One link, no player to install", 15, MUTED)
    _card(d, (64, 200, 820, 520))
    _text(d, (92, 232), "Share link", 15, MUTED, bold=True)
    d.rounded_rectangle((92, 266, 700, 326), 12, fill=(248, 250, 252), outline=LINE)
    _text(d, (112, 284), "appshowcase.xyz/share/onboarding-tour", 16, INK)
    d.rounded_rectangle((716, 266, 792, 326), 12, fill=ACCENT)
    _text(d, (738, 285), "Copy", 16, WHITE, bold=True)
    _text(d, (92, 368), "Views", 14, MUTED)
    _text(d, (92, 392), "4,128", 26, INK, bold=True)
    _text(d, (252, 368), "Leads", 14, MUTED)
    _text(d, (252, 392), "96", 26, INK, bold=True)
    _text(d, (412, 368), "Completion", 14, MUTED)
    _text(d, (412, 392), "74%", 26, INK, bold=True)
    _text(d, (572, 368), "Avg. watch", 14, MUTED)
    _text(d, (572, 392), "48s", 26, INK, bold=True)
    _card(d, (64, 556, 820, 740))
    _text(d, (92, 584), "Password protection", 16, bold=True)
    _text(d, (92, 612), "Reviewers unlock with a password you set", 14, MUTED)
    d.rounded_rectangle((700, 592, 764, 624), 16, fill=(241, 245, 249), outline=LINE)
    _card(d, (856, 200, 1230, 740), fill=(248, 250, 252))
    _text(d, (884, 228), "What viewers see", 15, MUTED, bold=True)
    d.rounded_rectangle((884, 266, 1202, 588), 12, fill=WHITE, outline=LINE)
    d.rounded_rectangle((884, 266, 1202, 300), 12, fill=(241, 245, 249))
    d.rounded_rectangle((910, 330, 1176, 470), 10, fill=(224, 231, 255))
    d.rounded_rectangle((884, 500, 1202, 552), 10, fill=(15, 23, 42))
    _text(d, (906, 514), "Create your first project", 14, WHITE)
    d.rounded_rectangle((940, 620, 1146, 664), 12, fill=ACCENT)
    _text(d, (976, 632), "Book a demo", 15, WHITE, bold=True)
    return img


def _screen_analytics() -> Image.Image:
    img, d = _window("acme.io/analytics")
    _text(d, (64, 110), "Analytics", 30, bold=True)
    _text(d, (64, 152), "Where viewers drop off, step by step", 15, MUTED)
    _kpi(d, 64, 200, "Views", "4,128", "+18% month over month")
    _kpi(d, 364, 200, "Completion", "74%", "+6 pts")
    _kpi(d, 664, 200, "Leads", "96", "+21")
    _card(d, (64, 342, 1230, 740))
    _text(d, (94, 370), "Completion by step", 16, bold=True)
    heights = (620, 560, 470, 380, 280, 190)
    for i, height in enumerate(heights):
        x = 130 + i * 170
        d.rounded_rectangle((x, 700 - height, x + 96, 700), 10, fill=ACCENT if i < 4 else (199, 210, 254))
        _text(d, (x + 20, 676 - height), f"{100 - i * 6}%", 15, INK, bold=True)
        _text(d, (x + 28, 712), f"Step {i + 1}", 13, MUTED)
    d.line((94, 700, 1200, 700), fill=LINE, width=2)
    return img


SCREENS = (
    ("st_demo_1", "Meet AppShowcase — demos your buyers actually watch.", _screen_hero,
     "Your product, recorded once. Every visitor gets the same perfect tour."),
    ("st_demo_2", "Every project keeps its flow, brand and stats in one place.", _screen_dashboard,
     "Projects, views, completion and leads sit on one screen."),
    ("st_demo_3", "Record a real click path — no video editor, no screen share.", _screen_record,
     "Recorded in a real browser, so the demo shows the product, not a mock."),
    ("st_demo_4", "Pick an accent and caption style; every export follows it.", _screen_brand,
     "Brand settings apply to shares, exports and embeds automatically."),
    ("st_demo_5", "Publish one link. No player to install, no meeting to book.", _screen_publish,
     "A single URL your buyers can open, with password and CTA options."),
    ("st_demo_6", "See exactly where viewers drop off, then fix that step.", _screen_analytics,
     "Completion by step tells you which scene to rewrite first."),
)

BRAND = {"accent": "#6366F1", "caption_position": "bottom", "watermark": True, "zoom": True}
CTA = {"label": "Book a walkthrough", "url": "https://appshowcase.xyz"}


def _jpeg(img: Image.Image) -> bytes:
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=90, optimize=True)
    return buffer.getvalue()


def _step(step_id: str, caption: str, voiceover: str, path: str, index: int) -> dict:
    return {
        "id": step_id, "action": "wait", "url": None, "selector": None, "text": None,
        "caption": caption, "voiceover": voiceover, "duration_ms": 6000, "transition": "fade",
        "transition_ms": 700, "screenshot_path": path, "thumb_path": path, "status": "done",
        "hotspot": None, "chapter": "Getting started" if index < 2 else "", "callout": "",
        "annotations": [], "comments": [], "motion_paths": [], "scene_type": "",
        "scene": {}, "exit_trigger": "timer", "skippable": False, "video": None, "words": [],
        "audio_duration_ms": None, "sensitive": False, "branch": "", "choices": [],
        "attempts": 1, "error": None, "regression": False, "voice": None,
    }


async def seed() -> str:
    steps = []
    for index, (step_id, caption, render, voiceover) in enumerate(SCREENS):
        data = await asyncio.to_thread(lambda r=render: _jpeg(r()))
        path = await put_object(f"appshowcase/{PROJECT_ID}/{step_id}.jpg", data, "image/jpeg")
        steps.append(_step(step_id, caption, voiceover, path, index))
        log(f"uploaded {path}")

    stamp = now_iso()
    document = {
        "id": PROJECT_ID, "user_id": OWNER_ID, "name": NAME,
        "draft": "Sample project seeded by scripts/seed_demo.py",
        "target_url": "https://appshowcase.xyz",
        "steps": steps, "status": "ready", "voice": "nova", "narration_mode": "captions",
        "share_id": SHARE_ID, "is_public": True, "is_demo": True,
        "thumbnail_path": steps[0]["screenshot_path"], "exports": [], "brand": dict(BRAND),
        "cta": dict(CTA), "auto_refresh": False, "health": None,
        "share_password_hash": None, "share_expires_at": None, "active_run_id": None,
        "is_deleted": False, "created_at": stamp, "updated_at": stamp,
        "active_track": "primary", "guided": False, "product_slug": "", "tour_order": 1,
        "variables": {}, "environments": {}, "glossary": [],
        # The share page reads the published snapshot only, so seed one: this is
        # exactly what POST /projects/{id}/publish writes.
        "published": {
            "release_id": "rel_demo_1", "steps": [dict(s) for s in steps], "name": NAME,
            "brand": dict(BRAND), "narration_mode": "captions", "cta": dict(CTA),
            "published_at": stamp,
        },
    }
    await db.projects.replace_one({"id": PROJECT_ID}, document, upsert=True)
    return SHARE_ID


async def verify() -> list[str]:
    """Read the demo back the way the share page does. Returns the problems found."""
    problems: list[str] = []
    project = await db.projects.find_one({"id": PROJECT_ID}, {"_id": 0})
    if not project:
        return [f"project {PROJECT_ID} is not in this database — run the seeder first"]
    if project.get("share_id") != SHARE_ID:
        problems.append(f"share id is {project.get('share_id')!r}, not {SHARE_ID!r}")
    if not project.get("is_public"):
        problems.append("is_public is off, so /share/<id> answers 404")
    steps = project.get("steps") or []
    if len(steps) != len(SCREENS):
        problems.append(f"{len(steps)} steps in the project, expected {len(SCREENS)}")
    published = (project.get("published") or {}).get("steps") or []
    if len(published) != len(steps):
        problems.append(f"published snapshot has {len(published)} steps, expected {len(steps)}")
    if not project.get("thumbnail_path"):
        problems.append("no thumbnail_path, so the dashboard card has no image")
    for index, step in enumerate(steps, 1):
        path = step.get("screenshot_path")
        if not path:
            problems.append(f"step {index} has no screenshot_path")
            continue
        try:
            data, content_type = await get_object(path)
        except Exception as exc:
            problems.append(f"step {index} asset unreadable ({path}): {str(exc)[:120]}")
            continue
        if not data:
            problems.append(f"step {index} asset is empty ({path})")
        elif not (content_type or "").startswith("image/"):
            problems.append(f"step {index} asset is {content_type or 'unknown'}, not an image")
    return problems


async def remove() -> None:
    result = await db.projects.delete_one({"id": PROJECT_ID})
    log(f"removed the demo project ({result.deleted_count} row); its uploaded images stay in storage")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed a finished AppShowcase demo project.")
    parser.add_argument("--verify", action="store_true",
                        help="read the demo back, print what is missing, and exit non-zero on a problem")
    parser.add_argument("--remove", action="store_true", help="delete the seeded demo project and exit")
    parser.add_argument("--print-share-id", action="store_true", help="print only the share id on stdout")
    parser.add_argument("--allow-remote", action="store_true",
                        help="seed even when backend/.env points at production (APP_ENV, remote Mongo or S3)")
    args = parser.parse_args()

    allow_remote = args.allow_remote or \
        (os.environ.get("ALLOW_DEMO_SEED") or "").strip().lower() in _GUARD_BYPASS

    if args.verify:
        problems = asyncio.run(verify())
        if problems:
            log(f"verify failed for {PROJECT_ID}:")
            for problem in problems:
                log(f"  - {problem}")
            raise SystemExit(1)
        log(f"verified — {len(SCREENS)} steps, every screenshot readable, share id {SHARE_ID}")
        return

    if args.remove:
        assert_local_data_store(f"delete {PROJECT_ID}", allow_remote)
        asyncio.run(remove())
        return

    assert_local_data_store(f"seed {PROJECT_ID}", allow_remote)

    share_id = asyncio.run(seed())
    log(f'seeded "{NAME}" — {len(SCREENS)} steps, share id {share_id}')
    log(f"open /share/{share_id} once the stack is running (scripts/dev.sh or scripts/demo.sh)")
    if args.print_share_id:
        print(share_id)


if __name__ == "__main__":
    main()
