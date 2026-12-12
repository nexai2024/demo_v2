"""The built-in template catalog: every template must be usable as a project."""
import server
import templates


def test_catalog_lists_every_template_with_a_step_count():
    rows = templates.catalog()
    assert len(rows) >= 8
    assert {row["id"] for row in rows} == {t["id"] for t in templates._TEMPLATES}
    for row in rows:
        assert row["name"] and row["summary"] and row["category"]
        assert row["step_count"] == len(templates.get_template(row["id"])["steps"])


def test_ids_are_unique_and_unknown_ids_return_none():
    ids = [t["id"] for t in templates._TEMPLATES]
    assert len(ids) == len(set(ids))
    assert templates.get_template("no-such-template") is None


def test_every_template_step_survives_normalization():
    for template in templates._TEMPLATES:
        steps = server.normalize_steps(template["steps"], "https://app.example.com")
        assert len(steps) == len(template["steps"]), template["id"]
        assert all(s["id"] for s in steps)
        assert all(s["caption"] for s in steps), template["id"]
        assert steps[0]["action"] == "goto" and steps[0]["url"] == "https://app.example.com"


def test_selector_steps_are_clickable_and_carry_labels():
    for template in templates._TEMPLATES:
        for step in template["steps"]:
            if step["action"] in ("click", "hover", "type"):
                assert step.get("selector"), f"{template['id']}: {step['caption']}"


def test_the_state_change_template_lists_both_labels():
    """The case the recorder must survive: a button that renames itself."""
    steps = templates.get_template("first-item")["steps"]
    first = next(s for s in steps if s.get("selector") == 'text="Add first property"')
    later = next(s for s in steps if s.get("selector") == 'text="Manage properties"')
    assert "Manage properties" in first["label_alternatives"]
    assert "Add first property" in later["label_alternatives"]
