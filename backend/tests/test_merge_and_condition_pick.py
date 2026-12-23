"""Condition pick-list data and merging separately recorded demos into one."""
import asyncio

import pytest
from fastapi.testclient import TestClient

import core
import product
import server
import vault
from test_p0_hardening import memdb  # noqa: F401  (fixture)


@pytest.fixture
def client(memdb, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "K8mN2pQ5rS9tV3wX7yZ1cB4fG6hJ0lM2")
    monkeypatch.setenv("VAULT_MASTER_KEY", "V1aB2cD3eF4gH5iJ6kL7mN8oP9qR0sT1")
    server.app.dependency_overrides[core.get_current_user] = lambda: {"user_id": "u1", "email": "a@example.com", "name": "Alice"}
    yield TestClient(server.app)
    server.app.dependency_overrides.clear()


def _project(pid, name, steps, clips=None):
    return {
        "id": pid, "user_id": "u1", "name": name, "draft": "", "target_url": "https://example.com",
        "steps": steps, "video_clips": clips or [], "status": "ready",
        "share_id": f"sh_{pid}", "is_public": False, "is_deleted": False,
        "brand": server.DEFAULT_BRAND, "exports": [], "created_at": core.now_iso(), "updated_at": core.now_iso(),
    }


def test_element_selector_prefers_testid_then_id_text_aria_tag():
    assert product.element_selector({"testid": "save-btn", "text": "Save"}) == '[data-testid="save-btn"]'
    assert product.element_selector({"id": "email", "tag": "input"}) == "#email"
    assert product.element_selector({"id": "my field", "tag": "input"}) == '[id="my field"]'
    assert product.element_selector({"text": 'Sign "in"', "tag": "button"}) == 'text="Sign \\"in\\""'
    assert product.element_selector({"aria": "Close", "tag": "button"}) == '[aria-label="Close"]'
    assert product.element_selector({"tag": "select"}) == "select"


def test_merge_projects_joins_steps_and_reindexes_video_clips():
    first = {"video_clips": ["c0.mp4"], "steps": [
        {"id": "st_a", "action": "click", "selector": "a", "video": {"clip": 0, "start_ms": 0, "end_ms": 900}},
        {"id": "st_b", "action": "wait"},
    ]}
    second = {"video_clips": ["c1.mp4", "c2.mp4"], "steps": [
        {"id": "st_a", "action": "type", "selector": "input", "video": {"clip": 1, "start_ms": 10, "end_ms": 800}},
    ]}
    steps, clips = product.merge_projects([first, second])
    assert clips == ["c0.mp4", "c1.mp4", "c2.mp4"]
    assert [s["action"] for s in steps] == ["click", "wait", "type"]
    assert len({s["id"] for s in steps}) == 3
    assert steps[0]["video"]["clip"] == 0
    assert steps[2]["video"]["clip"] == 2  # second project's clip 1 moves past first project's clip
    assert steps[2]["video"]["start_ms"] == 10


def test_merge_route_builds_one_project_with_both_timelines(client, memdb):  # noqa: F811
    p1 = _project("p1", "Login flow", [
        {"id": "st_1", "action": "click", "selector": "a", "caption": "Open", "screenshot_path": "s1.jpg",
         "video": {"clip": 0, "start_ms": 0, "end_ms": 500}},
    ], ["clip0.mp4"])
    p2 = _project("p2", "Dashboard review", [
        {"id": "st_2", "action": "click", "selector": "b", "caption": "Review", "screenshot_path": "s2.jpg",
         "video": {"clip": 0, "start_ms": 0, "end_ms": 700}},
    ], ["clip1.mp4"])
    second_step = _project("p3", "New account", [
        {"id": "st_3", "action": "type", "selector": "input", "caption": "Sign up", "screenshot_path": "s3.jpg"},
    ])
    for p in (p1, p2, second_step):
        asyncio.run(memdb.projects.insert_one(p))

    res = client.post("/api/projects/merge", json={"project_ids": ["p1", "p2", "p3"], "name": "Full tour"})
    assert res.status_code == 200, res.text
    body = res.json()
    merged = body["project"]
    assert merged["name"] == "Full tour"
    assert len(merged["steps"]) == 3
    assert [s["caption"] for s in merged["steps"]] == ["Open", "Review", "Sign up"]
    assert merged["status"] == "ready"
    assert merged["merged_from"] == ["p1", "p2", "p3"]
    assert body["run"] is not None and body["run"]["kind"] == "export"

    stored = asyncio.run(memdb.projects.find_one({"id": merged["id"]}))
    assert stored["video_clips"] == ["clip0.mp4", "clip1.mp4"]
    assert stored["steps"][1]["video"]["clip"] == 1
    # The source demos are untouched.
    assert len(asyncio.run(memdb.projects.find_one({"id": "p1"}))["steps"]) == 1


def test_merge_reseals_sensitive_step_text_for_the_new_project(client, memdb):  # noqa: F811
    p1 = _project("p1", "Login", [
        {"id": "st_s", "action": "type", "selector": "input[type=password]", "text": "hunter2", "sensitive": True},
    ])
    p1["steps"] = vault.seal_steps(p1["steps"], "p1")
    p2 = _project("p2", "Dashboard", [{"id": "st_2", "action": "click", "selector": "a"}])
    asyncio.run(memdb.projects.insert_one(p1))
    asyncio.run(memdb.projects.insert_one(p2))

    res = client.post("/api/projects/merge", json={"project_ids": ["p1", "p2"]})
    assert res.status_code == 200, res.text
    merged = res.json()["project"]
    stored = asyncio.run(memdb.projects.find_one({"id": merged["id"]}))
    step = stored["steps"][0]
    assert step["sensitive"] is True
    assert vault.is_sealed(step["text"])
    assert vault.open_step_text(step, merged["id"]) == "hunter2"
    # The API view masks the value, like every other project read.
    assert merged["steps"][0]["text"] == vault.MASK


def test_merge_needs_two_distinct_demos_with_steps(client, memdb):  # noqa: F811
    asyncio.run(memdb.projects.insert_one(_project("p1", "One", [{"id": "st_1", "action": "wait"}])))
    asyncio.run(memdb.projects.insert_one(_project("p2", "Empty", [])))
    one = client.post("/api/projects/merge", json={"project_ids": ["p1"]})
    assert one.status_code == 422
    same = client.post("/api/projects/merge", json={"project_ids": ["p1", "p1"]})
    assert same.status_code == 400
    empty = client.post("/api/projects/merge", json={"project_ids": ["p1", "p2"]})
    assert empty.status_code == 400
    assert "no steps" in empty.json()["detail"]


def test_capture_next_saves_controls_with_selectors_for_the_pick_list(client, memdb, monkeypatch):  # noqa: F811
    p = _project("p1", "Demo", [{"id": "st_1", "action": "click", "selector": "a"}])

    async def fake_inspect(start_url, steps, login=None, scroll=0, storage_state=None):
        return {"url": "https://example.com/next", "elements": [
            {"tag": "button", "text": "Skip tour", "testid": "skip-tour"},
            {"tag": "a", "text": "Settings"},
        ]}

    monkeypatch.setattr(server, "_require_browser", lambda: None)
    monkeypatch.setattr(server, "_validate_customer_url", lambda url, label="URL": url or "")
    monkeypatch.setattr(server.engine, "inspect_after", fake_inspect)
    asyncio.run(memdb.projects.insert_one(p))

    res = client.post("/api/projects/p1/capture", json={"after": 1})
    assert res.status_code == 200, res.text
    elements = res.json()["elements"]
    assert elements[0]["selector"] == '[data-testid="skip-tour"]'
    assert elements[1]["selector"] == 'text="Settings"'

    stored = asyncio.run(memdb.projects.find_one({"id": "p1"}))
    assert stored["captured_elements"] == elements
    project = client.get("/api/projects/p1").json()
    assert project["captured_elements"][0]["selector"] == '[data-testid="skip-tour"]'
