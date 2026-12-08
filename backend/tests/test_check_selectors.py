"""The preflight CLI is a view over ``engine.score_script``, not a second replay.

A separate replay loop used to test selectors on a page where no earlier step
had run, so every control behind a click answered "missing" and a fallback that
the recorder would have used was never tried. These checks pin the CLI to the
engine's rows, whatever the engine decides.
"""
import json
import sys
import types

import check_selectors


def _stub_engine(monkeypatch, rows, calls):
    async def score_script(start_url, steps, login=None, storage_state=None):
        calls.update(start_url=start_url, steps=steps, storage_state=storage_state)
        return rows

    monkeypatch.setitem(sys.modules, "engine", types.SimpleNamespace(score_script=score_script))


def _steps_file(tmp_path, steps, url="https://example.com/app"):
    payload = {"steps": steps}
    if url:
        payload["target_url"] = url
    path = tmp_path / "project.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def _rows(*statuses):
    return [{"index": i, "action": "click", "status": s, "selector": "#go", "count": 1, "via": "primary",
             "resolved_selector": "#go"} for i, s in enumerate(statuses)]


def test_all_found_exits_zero(monkeypatch, tmp_path, capsys):
    calls = {}
    _stub_engine(monkeypatch, _rows("found", "ok"), calls)
    code = check_selectors.main(["--steps", _steps_file(tmp_path, [{"action": "click", "selector": "#go"}])])
    assert code == 0
    assert "2/2 step(s) resolved" in capsys.readouterr().out


def test_a_missing_control_exits_one(monkeypatch, tmp_path, capsys):
    calls = {}
    _stub_engine(monkeypatch, _rows("found", "missing"), calls)
    code = check_selectors.main(["--steps", _steps_file(tmp_path, [{"action": "click", "selector": "#go"}])])
    assert code == 1
    assert "before recording" in capsys.readouterr().out


def test_ambiguous_is_reported_but_does_not_fail(monkeypatch, tmp_path, capsys):
    calls = {}
    _stub_engine(monkeypatch, _rows("ambiguous"), calls)
    code = check_selectors.main(["--steps", _steps_file(tmp_path, [{"action": "click", "selector": "#go"}])])
    assert code == 0
    assert "more than one element" in capsys.readouterr().out


def test_json_reports_the_engine_rows_unchanged(monkeypatch, tmp_path, capsys):
    calls = {}
    rows = _rows("found")
    _stub_engine(monkeypatch, rows, calls)
    code = check_selectors.main(["--steps", _steps_file(tmp_path, [{"action": "click", "selector": "#go"}]), "--json"])
    printed = json.loads(capsys.readouterr().out)
    assert code == 0 and printed["results"] == rows and printed["checked"] == 1


def test_storage_state_is_loaded_and_passed_as_data(monkeypatch, tmp_path):
    calls = {}
    _stub_engine(monkeypatch, _rows("found"), calls)
    state = tmp_path / "auth.json"
    state.write_text(json.dumps({"cookies": [], "origins": []}), encoding="utf-8")
    check_selectors.main(["--steps", _steps_file(tmp_path, [{"action": "click", "selector": "#go"}]),
                          "--storage-state", str(state)])
    assert calls["storage_state"] == {"cookies": [], "origins": []}


def test_project_target_url_is_the_page(monkeypatch, tmp_path):
    calls = {}
    _stub_engine(monkeypatch, _rows("found"), calls)
    check_selectors.main(["--steps", _steps_file(tmp_path, [{"action": "click", "selector": "#go"}])])
    assert calls["start_url"] == "https://example.com/app"


def test_no_url_is_a_usage_error(monkeypatch, tmp_path):
    calls = {}
    _stub_engine(monkeypatch, _rows("found"), calls)
    code = check_selectors.main(["--steps", _steps_file(tmp_path, [{"action": "click", "selector": "#go"}], url="")])
    assert code == 2 and calls == {}
