"""Fallback identifiers: the same control under another label."""
import engine


def test_text_label_reads_quoted_and_bare_selectors():
    assert engine._text_label('text="Add first property"') == "Add first property"
    assert engine._text_label("text=Add first property") == "Add first property"
    assert engine._text_label('text=/add.*/i') is None
    assert engine._text_label('[data-testid="add"]') is None


def test_aliases_follow_the_primary_label():
    step = {"selector": 'text="Add first property"',
            "label_alternatives": ["Manage properties", "Add property"]}
    assert engine._candidates(step) == ['text="Add first property"', 'text="Manage properties"',
                                        'text="Add property"']


def test_alternatives_accept_a_full_selector_too():
    step = {"selector": 'text="Add first property"', "label_alternatives": ['text="Manage properties"']}
    assert engine._candidates(step)[1] == 'text="Manage properties"'


def test_explicit_fallbacks_come_last_and_duplicates_drop():
    step = {"selector": '[data-testid="add"]', "label_alternatives": ["Add"],
            "fallback_selectors": ['role=button[name="Add"i]', '[data-testid="add"]', ""]}
    assert engine._candidates(step) == ['[data-testid="add"]', 'text="Add"',
                                        'role=button[name="Add"i]']


def test_a_step_without_aliases_keeps_its_old_order():
    step = {"selector": "#save", "fallback_selectors": ["text=Save"]}
    assert engine._candidates(step) == ["#save", "text=Save"]
