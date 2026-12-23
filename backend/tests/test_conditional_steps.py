"""Optional steps and if/else steps: skip what does not apply, run the alternative when it does."""
import asyncio

import pytest

import engine
import server


class _Loc:
    def __init__(self, page, sel):
        self.page, self.sel = page, sel

    @property
    def first(self):
        return self

    async def wait_for(self, state=None, timeout=None):
        if self.sel not in self.page.present:
            raise RuntimeError(f"Timeout {timeout}ms exceeded.")

    async def scroll_into_view_if_needed(self, timeout=None):
        return None

    async def bounding_box(self):
        return {"x": 0, "y": 0, "width": 10, "height": 10}


class _Page:
    def __init__(self, present=(), content="", url="https://app.test/"):
        self.present = set(present)
        self.body = content
        self.url = url

    def locator(self, sel):
        return _Loc(self, sel)

    async def content(self):
        return self.body

    async def wait_for_timeout(self, ms=None):
        return None


def test_step_accepts_optional_and_condition_fields():
    s = server.Step(action="click", selector='text="Add first property"', optional=True,
                    condition_selector='text="Empty"', else_action="click",
                    else_selector='text="Manage properties"')
    assert s.optional is True
    assert s.else_action == "click"
    assert s.else_selector == 'text="Manage properties"'
    assert s.branch_taken == ""


def test_else_action_must_be_a_known_action():
    with pytest.raises(ValueError):
        server.Step(action="click", else_action="explode")


def test_condition_is_met_only_when_the_control_is_visible():
    step = {"condition_selector": 'text="Skip tour"'}
    assert asyncio.run(engine.condition_met(_Page(['text="Skip tour"']), step)) is True
    assert asyncio.run(engine.condition_met(_Page([]), step)) is False


def test_no_condition_means_the_step_always_runs():
    assert asyncio.run(engine.condition_met(_Page([]), {"action": "wait"})) is True


def test_condition_not_met_without_else_skips_the_step():
    step = {"action": "wait", "condition_selector": 'text="Empty"'}
    assert asyncio.run(engine._perform(_Page([]), step, False, "fast")) == (None, None)
    assert step["branch_taken"] == "skip"


def test_condition_not_met_runs_the_else_action():
    page = _Page([], content="Manage properties")
    step = {"action": "wait", "condition_selector": 'text="Add first property"',
            "else_action": "assert", "else_text": "Properties"}
    asyncio.run(engine._perform(page, step, False, "fast"))
    assert step["branch_taken"] == "else"


def test_condition_met_runs_the_step_itself():
    page = _Page(['text="Add first property"'], content="Nothing to see")
    step = {"action": "wait", "condition_selector": 'text="Add first property"',
            "else_action": "assert", "else_text": "Properties"}
    asyncio.run(engine._perform(page, step, False, "fast"))
    assert step["branch_taken"] == "then"


def test_else_click_needs_a_selector():
    step = {"action": "wait", "condition_selector": 'text="Empty"', "else_action": "click"}
    with pytest.raises(ValueError):
        asyncio.run(engine._perform(_Page([]), step, False, "fast"))


def test_a_missing_control_raises_control_not_found():
    with pytest.raises(engine.ControlNotFound):
        asyncio.run(engine._locate(_Page([]), {"selector": 'text="Add first property"'}, quick=True))


def test_a_missing_control_is_skipped_only_when_the_step_is_optional():
    err = 'Couldn\'t find \'text="Add first property"\' on https://app.test/ — try Fix with AI'
    assert engine.settle_state(err, {"optional": True}, missing=True) == ("skipped", None)
    assert engine.settle_state(err, {"optional": False}, missing=True) == ("failed", err)
    # A click that times out after the control was found is a real failure.
    assert engine.settle_state(err, {"optional": True}, missing=False) == ("failed", err)


def test_a_condition_skip_and_a_done_step():
    assert engine.settle_state(None, {"branch_taken": "skip"}) == ("skipped", None)
    assert engine.settle_state(None, {"branch_taken": "then"}) == ("done", None)


def test_describe_names_the_condition():
    text = engine.describe({"action": "click", "selector": 'text="Skip"',
                            "condition_selector": 'text="Tour"', "else_action": "wait"})
    assert "Tour" in text and "else wait" in text
    plain = engine.describe({"action": "click", "selector": 'text="Skip"', "condition_selector": 'text="Tour"'})
    assert plain.endswith("else skip")
    assert engine.describe({"action": "click", "selector": 'text="Skip"'}) == 'Clicking text="Skip"'
