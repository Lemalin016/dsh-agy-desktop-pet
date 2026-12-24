# -*- coding: utf-8 -*-
"""主槽 ``slot-N`` / 子槽 ``slot-N-M`` 标识的零 Qt 纯逻辑单测。"""
from __future__ import annotations

import pytest

from pet import slot_id


def test_constants_and_slot_alias_contract():
    assert slot_id.SLOT_MIN == 0
    assert slot_id.SLOT_MAX == 128
    assert slot_id.CHILD_MAX == 128
    assert slot_id.SlotId == (int | str)


@pytest.mark.parametrize("raw,expected", [
    (0, 0),
    (1, 1),
    (128, 128),
    ("0", 0),
    ("128", 128),
    ("slot-0", 0),
    ("slot-128", 128),
    ("0-0", "0-0"),
    ("0-128", "0-128"),
    ("128-128", "128-128"),
    ("slot-0-0", "0-0"),
    ("slot-12-34", "12-34"),
])
def test_normalize_slot_id_accepts_main_and_child(raw, expected):
    assert slot_id.normalize_slot_id(raw) == expected


@pytest.mark.parametrize("raw", [
    None, True, False, -1, 129, 1.0, "", " ", "slot-", "-1", "-0",
    "0-", "0-0-0", "slot-0-0-0", "slot-x", "0-129", "129-0", "129-129",
    "0-1.0", "0 0", "slot-0-", "slot--1",
])
def test_normalize_slot_id_rejects_invalid_values(raw):
    with pytest.raises(ValueError):
        slot_id.normalize_slot_id(raw)
    assert slot_id.parse_slot_id(raw) is None


def test_parse_slot_id_is_non_throwing_but_normalizes():
    assert slot_id.parse_slot_id("slot-2") == 2
    assert slot_id.parse_slot_id("slot-2-3") == "2-3"
    assert slot_id.parse_slot_id("bad") is None


def test_child_and_main_predicates():
    assert slot_id.is_main_slot(0) is True
    assert slot_id.is_main_slot("slot-3") is True
    assert slot_id.is_main_slot("0-0") is False
    assert slot_id.is_main_slot("bad") is False
    assert slot_id.is_child_slot("0-0") is True
    assert slot_id.is_child_slot("slot-2-0") is True
    assert slot_id.is_child_slot(3) is False
    assert slot_id.is_child_slot("bad") is False


def test_parent_and_child_index():
    assert slot_id.parent_slot_of(7) == 7
    assert slot_id.parent_slot_of("7-12") == 7
    assert slot_id.parent_slot_of("slot-7-12") == 7
    assert slot_id.child_index_of("7-12") == 12
    assert slot_id.child_index_of(7) is None


def test_child_slot_id_never_creates_a_grandchild():
    assert slot_id.child_slot_id(0, 0) == "0-0"
    assert slot_id.child_slot_id("slot-2", 3) == "2-3"
    assert slot_id.child_slot_id("2-5", 1) == "2-1"
    with pytest.raises(ValueError):
        slot_id.child_slot_id("0-0-0", 0)
    with pytest.raises(ValueError):
        slot_id.child_slot_id(0, True)
    with pytest.raises(ValueError):
        slot_id.child_slot_id(0, -1)
    with pytest.raises(ValueError):
        slot_id.child_slot_id(0, 129)
    with pytest.raises(ValueError):
        slot_id.child_slot_id(0, "1")


def test_token_instance_id_and_profile_filename_are_canonical():
    assert slot_id.slot_token(0) == "0"
    assert slot_id.slot_token("slot-0-1") == "0-1"
    assert slot_id.slot_instance_id(0) == "slot-0"
    assert slot_id.slot_instance_id("0-2") == "slot-0-2"
    assert slot_id.slot_profile_filename(0) == "config-slot-0.json"
    assert slot_id.slot_profile_filename("2-3") == "config-slot-2-3.json"


def test_sort_key_puts_main_before_children_in_numeric_order():
    assert slot_id.slot_sort_key(0) == (0, -1)
    assert slot_id.slot_sort_key("0-0") == (0, 0)
    assert slot_id.slot_sort_key("0-10") == (0, 10)
    assert slot_id.slot_sort_key("2-1") == (2, 1)
    values = [2, "0-10", 0, "1-0", "0-2", "0-0"]
    assert sorted(values, key=slot_id.slot_sort_key) == [
        0, "0-0", "0-2", "0-10", "1-0", 2]


@pytest.mark.parametrize("name,expected", [
    ("config-slot-0.json", 0),
    ("config-slot-128.json", 128),
    ("config-slot-0-0.json", "0-0"),
    ("config-slot-12-34.json", "12-34"),
    ("config-slot-0-0-0.json", None),
    ("config-slot-129.json", None),
    ("config-slot-0-129.json", None),
    ("config-slot-x.json", None),
    ("config-slot--1.json", None),
    ("config.json", None),
    ("config-slot-0.json.bak", None),
    ("other-config-slot-0.json", None),
])
def test_parse_profile_filename(name, expected):
    assert slot_id.parse_profile_filename(name) == expected


def test_parse_profile_filename_rejects_non_string():
    assert slot_id.parse_profile_filename(None) is None
    assert slot_id.parse_profile_filename(0) is None
