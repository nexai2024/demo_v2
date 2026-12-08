"""Goal-driven discovery: loop mechanics, step shape, cancellation, scene baseline."""
import asyncio

import autonomous_agent


class FakeLocator:
    def __init__(self, page):
        self.page = page

    @property
    def first(self):
        return self

    async def scroll_into_view_if_needed(self, timeout=0):
        pass

    async def click(self, timeout=0):
        self.page.clicks += 1
        self.page.body = "after-click " + self.page.body

    async def fill(self, text, timeout=0):
        self.page.body = "typed " + text + " " + self.page.body


class FakePage:
    def __init__(self, url="https://app.example.com/dash"):
        self.url = url
        self.body = "home"
        self.clicks = 0
        self.mouse = self

    async def goto(self, url, **kw):
        self.url = url

    async def wait_for_load_state(self, *a, **kw):
        pass

    async def evaluate(self, script, arg=None):
        # _focus_point: a stable "largest text block" box
        return {"x": 100, "y": 200, "width": 900, "height": 160}

    async def add_style_tag(self, content=""):
        pass

    async def screenshot(self, **kw):
        return b"shot"

    async def title(self):
        return "Dashboard"

    async def wait_for_timeout(self, ms):
        pass

    def locator(self, selector):
        return FakeLocator(self)

    async def wheel(self, x, y):
        self.body = "scrolled " + self.body


def _candidates(n=2):
    return [{"index": i, "tag": "button", "label": f"Control {i}", "selector": f"#btn{i}",
             "fallbacks": [f'text="Control {i}"'], "input_type": "",
             "hotspot": {"x": 10 * i, "y": 20, "width": 80, "height": 24}} for i in range(n)]


def _patch_mechanics(monkeypatch, decide=None, collect=None, body="home"):
    async def fake_collect(p, limit=40):
        return collect() if collect else _candidates()

    async def fake_body(p):
        return body if isinstance(body, str) else body(p)

    if decide is not None:
        monkeypatch.setattr(autonomous_agent, "_decide_next", decide)
    monkeypatch.setattr(autonomous_agent, "_collect_elements", fake_collect)
    monkeypatch.setattr(autonomous_agent, "_body_text", fake_body)
    monkeypatch.setattr(autonomous_agent, "_settle_page", lambda p, **kw: asyncio.sleep(0))
    monkeypatch.setattr(autonomous_agent, "_clean_noise", lambda p: asyncio.sleep(0))


def test_goal_walk_records_every_performed_action(monkeypatch):
    page = FakePage()
    plans = [
        autonomous_agent.ActionPlan(thought="", action="click", candidate_index=0,
                                    caption="Open settings", voiceover="Settings is one click away."),
        # done before the 10-scene baseline -> tour; repeated done -> stop
        autonomous_agent.ActionPlan(thought="", action="done"),
        autonomous_agent.ActionPlan(thought="", action="done"),
        autonomous_agent.ActionPlan(thought="", action="done"),
    ]

    async def fake_decide(goal, url, title, history, candidates, shot):
        return plans.pop(0)

    _patch_mechanics(monkeypatch, decide=fake_decide)

    steps = asyncio.run(autonomous_agent.explore_goal_steps(
        page, "https://app.example.com/dash", "show settings"))
    assert len(steps) == 2
    assert steps[0]["action"] == "goto" and steps[0]["url"].endswith("/dash")
    assert steps[0]["hotspot"] == {"x": 100, "y": 200, "width": 900, "height": 160}
    assert steps[1]["action"] == "click" and steps[1]["selector"] == "#btn0"
    assert steps[1]["fallback_selectors"] == ['text="Control 0"']
    assert steps[1]["hotspot"]["width"] == 80
    assert steps[1]["caption"] == "Open settings"
    assert steps[1]["status"] == "pending"


def test_tours_extra_screens_until_the_scene_baseline(monkeypatch):
    """Goal covered early: the walk keeps exploring, not just 5 scenes."""
    page = FakePage()
    calls = {"n": 0}

    async def fake_decide(goal, url, title, history, candidates, shot):
        calls["n"] += 1
        if calls["n"] == 2:
            return autonomous_agent.ActionPlan(thought="", action="done")  # goal covered at 2 scenes
        page.body = f"screen {calls['n']}"
        return autonomous_agent.ActionPlan(thought="", action="click", candidate_index=1,
                                            caption=f"Screen {calls['n']}", voiceover="More to see.")

    _patch_mechanics(monkeypatch, decide=fake_decide, body=lambda p: p.body)

    steps = asyncio.run(autonomous_agent.explore_goal_steps(
        page, "https://app.example.com/", "demo the app", max_steps=16, min_scenes=10))
    # one 'done' turn did not end the walk; the budget of actions was spent
    assert len(steps) >= 10
    assert all(s["action"] in ("goto", "click") for s in steps)
    assert len({s["caption"] for s in steps}) >= 9  # distinct scenes, not one repeated


def test_dead_ends_break_only_after_the_baseline(monkeypatch):
    page = FakePage()
    plan_iter = iter(autonomous_agent.ActionPlan(thought="", action="click", candidate_index=0,
                                                  caption="c", voiceover="v") for _ in range(50))

    async def fake_decide(goal, url, title, history, candidates, shot):
        return next(plan_iter)

    _patch_mechanics(monkeypatch, decide=fake_decide, body="constant")

    # Small baseline: 3 dead ends stop the walk right after it.
    steps = asyncio.run(autonomous_agent.explore_goal_steps(
        page, "https://app.example.com/", "goal", max_steps=50, min_scenes=3))
    assert len(steps) == 4  # goto + 3 dead-end clicks
    assert steps[-1]["action"] == "click"

    # Default baseline: dead ends steer elsewhere and the walk keeps going.
    page2 = FakePage()
    plan_iter2 = iter(autonomous_agent.ActionPlan(thought="", action="click", candidate_index=0,
                                                   caption="c", voiceover="v") for _ in range(50))

    async def fake_decide2(goal, url, title, history, candidates, shot):
        return next(plan_iter2)

    _patch_mechanics(monkeypatch, decide=fake_decide2, body="constant")
    steps2 = asyncio.run(autonomous_agent.explore_goal_steps(
        page2, "https://app.example.com/", "goal", max_steps=20, min_scenes=10))
    # walked the full way to the 10-scene baseline despite dead ends, then stopped
    assert len(steps2) == 10


def test_scroll_steps_get_a_focus_hotspot(monkeypatch):
    page = FakePage()

    async def fake_decide(goal, url, title, history, candidates, shot):
        return autonomous_agent.ActionPlan(thought="", action="scroll", scroll_amount=700,
                                            caption="The dashboard", voiceover="Everything at a glance.")

    _patch_mechanics(monkeypatch, decide=fake_decide, body=lambda p: "scroll " + p.body)

    steps = asyncio.run(autonomous_agent.explore_goal_steps(
        page, "https://app.example.com/", "overview", max_steps=1, min_scenes=1))
    scrolls = [s for s in steps if s["action"] == "scroll"]
    assert scrolls and scrolls[0]["hotspot"] == {"x": 100, "y": 200, "width": 900, "height": 160}
    assert scrolls[0]["amount"] == 700


def test_goal_walk_cancellation_raises(monkeypatch):
    page = FakePage()

    async def stopped():
        return True

    _patch_mechanics(monkeypatch)
    try:
        asyncio.run(autonomous_agent.explore_goal_steps(
            page, "https://app.example.com/", "goal", max_steps=5, should_stop=stopped))
        assert False, "should have raised"
    except autonomous_agent.ExplorationCancelled:
        pass


def test_password_fields_marked_sensitive(monkeypatch):
    page = FakePage()
    cands = [{"index": 0, "tag": "input", "label": "Password", "selector": "#pw",
              "fallbacks": [], "input_type": "password",
              "hotspot": {"x": 1, "y": 1, "width": 10, "height": 10}}]

    async def fake_decide(goal, url, title, history, candidates, shot):
        return autonomous_agent.ActionPlan(thought="", action="type", candidate_index=0,
                                            text="hunter2", caption="Sign in", voiceover="Credentials go here.")

    _patch_mechanics(monkeypatch, decide=fake_decide, body="login", collect=lambda: cands)

    steps = asyncio.run(autonomous_agent.explore_goal_steps(
        page, "https://app.example.com/login", "log in", max_steps=1, min_scenes=1))
    typed = [s for s in steps if s["action"] == "type"]
    assert typed and typed[0]["sensitive"] is True and typed[0]["text"] == "hunter2"
