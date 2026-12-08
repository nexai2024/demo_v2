"""Pre-flight selector check for demo steps.

Replays the steps through ``engine.score_script`` — the same replay the in-app
preflight route and the recorder run — so the answer here is the answer a
recording would get: earlier steps are performed (a menu a previous click opens
is open), saved sign-in state is loaded, fallback selectors are tried, and a
blocked destination is refused instead of visited.

    python check_selectors.py --steps steps.json
    python check_selectors.py --url https://example.com --steps steps.json --json
    python check_selectors.py --project project.json --storage-state auth.json

``--steps`` accepts either a JSON list of steps or an object with a ``steps``
key (the shape ``GET /api/projects/{id}`` returns; ``target_url`` is used as the
page when present). Statuses are the preflight vocabulary the studio also
renders: ``found``, ``ambiguous`` (matched more than one element; the recorder
uses the first), ``missing``, plus ``ok``/``failed`` for non-selector steps.

Exit codes: 0 every step resolved a control, 1 at least one step is missing its
control or failed to replay, 2 the check could not run (no browser, or the
destination is blocked). Ambiguous matches are reported with their count and do
not fail the run.
"""
import argparse
import asyncio
import json
import os
import sys

FAILING = ("missing", "failed")


def load_target(path: str) -> tuple[list, str]:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if isinstance(data, list):
        return data, ""
    return data.get("steps") or [], data.get("target_url") or ""


async def check(url: str, steps: list, storage_state: str) -> list[dict]:
    import engine

    state = None
    if storage_state:
        with open(storage_state, encoding="utf-8") as handle:
            state = json.load(handle)
    return await engine.score_script(url, steps, storage_state=state)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Check that recorded selectors resolve on the live page.")
    parser.add_argument("--steps", required=True, help="JSON file: a list of steps or a project object")
    parser.add_argument("--url", default="", help="page to check (defaults to the project's target_url or first goto)")
    parser.add_argument("--storage-state", default="", help="Playwright storage_state JSON for signed-in pages")
    parser.add_argument("--headed", action="store_true", help="show the browser window")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = parser.parse_args(argv)

    steps, target = load_target(args.steps)
    url = args.url or target or next(
        (s.get("url") for s in steps if s.get("action") == "goto" and s.get("url")), "")
    if not steps or not url:
        print("Need steps and a URL: pass --url or include a goto step.", file=sys.stderr)
        return 2

    if not args.headed:
        os.environ["PLAYWRIGHT_HEADLESS"] = "true"
    try:
        rows = asyncio.run(check(url, steps, args.storage_state))
    except Exception as exc:
        print(f"Could not run the check: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps({"url": url, "checked": len(rows), "results": rows}, indent=2))
    else:
        print(f"Replayed {len(rows)} step(s) against {url}\n")
        print(f"{'#':>3}  {'action':<6} {'status':<9} {'n':>3}  selector")
        for row in rows:
            count = "-" if "count" not in row else str(row["count"])
            print(f"{row['index'] + 1:>3}  {row['action']:<6} {row['status']:<9} {count:>3}  "
                  f"{row.get('selector') or '-'}")
            if (row.get("via") or "").startswith("fallback"):
                print(f"       └─ resolved with {row['via']}: {row.get('resolved_selector')}")
            if row.get("error"):
                print(f"       └─ {row['error']}")
        failing = [row for row in rows if row["status"] in FAILING]
        ambiguous = [row for row in rows if row["status"] == "ambiguous"]
        print(f"\n{len(rows) - len(failing)}/{len(rows)} step(s) resolved a control.")
        if ambiguous:
            print(f"{len(ambiguous)} step(s) matched more than one element; the recorder uses the first.")
        if failing:
            print("Fix the steps above before recording: the recorder retries fallbacks, "
                  "but it cannot invent a target.")

    return 1 if any(row["status"] in FAILING for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
