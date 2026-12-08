"""Prompt payloads stay parseable when the page has more elements than budget.

The element list used to be ``json.dumps(elements)[:9000]``, which ends in the
middle of a token: the model received invalid JSON exactly when it had to pick a
selector, and it kept whichever elements sorted first rather than the ones the
step needed.
"""
import json

from ai import BRIEF_BUDGET, ELEMENT_BUDGET, _json_excerpt


def test_small_payload_is_unchanged():
    elements = [{"tag": "button", "text": "Save"}]
    assert json.loads(_json_excerpt(elements, ELEMENT_BUDGET, "elements")) == elements


def test_oversized_element_list_keeps_whole_elements():
    elements = [{"tag": "button", "text": "B" * 400, "n": i} for i in range(200)]
    text = _json_excerpt(elements, ELEMENT_BUDGET, "elements")
    assert len(text) <= ELEMENT_BUDGET
    payload = json.loads(text)
    kept = payload["elements"]
    assert kept and kept[0] == elements[0]
    assert payload["omitted"] == len(elements) - len(kept)


def test_a_single_oversized_element_is_dropped_not_cut():
    text = _json_excerpt([{"text": "B" * (ELEMENT_BUDGET * 2)}], ELEMENT_BUDGET, "elements")
    payload = json.loads(text)
    assert payload["elements"] == [] and payload["omitted"] == 1
    assert len(text) <= ELEMENT_BUDGET


def test_oversized_brief_drops_whole_members():
    brief = {"title": "T" * 3000, "description": "D" * 3000, "headings": ["h"]}
    text = _json_excerpt(brief, BRIEF_BUDGET, "brief")
    payload = json.loads(text)
    assert len(text) <= BRIEF_BUDGET
    assert payload["omitted_keys"] == list(brief)
