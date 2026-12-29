# -*- coding: utf-8 -*-
"""8 位 AI 娘内置 interaction_phrases 预置与数据驱动回退契约测试。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pet import catalog
from pet.sprite_stack import DEFAULT_STACK_PHRASES

EXPECTED_PRESET_IDS = ("dsh1", "gemini", "claude", "gpt", "grok", "kimi", "qwen", "glm")
COLLISION_MOODS = ("cuddle", "bicker", "cursor_chase")
STACK_PHRASE_KINDS = tuple(sorted(DEFAULT_STACK_PHRASES.keys()))


def test_all_eight_builtin_presets_exist_and_conform_to_schema():
    preset_dir = catalog._builtin_interaction_phrases_dir()
    assert preset_dir.is_dir(), f"缺少内置预置目录：{preset_dir}"

    for cid in EXPECTED_PRESET_IDS:
        path = preset_dir / f"{cid}.json"
        assert path.is_file(), f"缺少内置角色台词预置：{path}"
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert raw.get("schema") == 1

        collision = raw.get("collision")
        assert isinstance(collision, dict), f"{cid}: collision 必须是 dict"
        for mood in COLLISION_MOODS:
            lines = collision.get(mood)
            assert isinstance(lines, list) and len(lines) >= 3, f"{cid}: collision.{mood} 至少 3 条"
            assert all(isinstance(x, str) and x.strip() for x in lines)
        pairs = collision.get("pairs")
        assert isinstance(pairs, dict) and len(pairs) >= 2, f"{cid}: collision.pairs 至少 2 个搭档"

        stack = raw.get("stack")
        assert isinstance(stack, dict), f"{cid}: stack 必须是 dict"
        for kind in STACK_PHRASE_KINDS:
            lines = stack.get(kind)
            assert isinstance(lines, list) and len(lines) >= 2, f"{cid}: stack.{kind} 至少 2 条"
            assert all(isinstance(x, str) and x.strip() for x in lines)


@pytest.mark.parametrize("cid", EXPECTED_PRESET_IDS)
def test_catalog_loads_builtin_preset_without_external_pack(cid: str):
    loaded = catalog.character_interaction_phrases(cid)
    assert isinstance(loaded, dict)
    assert set(STACK_PHRASE_KINDS).issubset(loaded["stack"].keys())
    assert set(COLLISION_MOODS).issubset(loaded["collision"].keys())


def test_external_character_pack_overrides_builtin_preset(tmp_path: Path):
    char_root = tmp_path / "gemini"
    (char_root / "videos").mkdir(parents=True)
    (char_root / "manifest.json").write_text(
        json.dumps({"name": "Custom Gemini"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (char_root / "interaction_phrases.json").write_text(
        json.dumps(
            {
                "schema": 1,
                "stack": {"poke": ["外部角色包专属覆盖台词"]},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    loaded = catalog.character_interaction_phrases("gemini", asset_dir=char_root)
    assert loaded is not None
    assert loaded["stack"]["poke"] == ["外部角色包专属覆盖台词"]


@pytest.mark.parametrize("bad_id", ["../dsh1", "..\\dsh1", "a/b", "dsh1.json", "", "   "])
def test_path_traversal_and_invalid_ids_return_none(bad_id: str, tmp_path: Path):
    assert catalog.character_interaction_phrases(bad_id, asset_dir=tmp_path) is None


def test_catalog_source_has_no_hardcoded_character_phrase_table():
    src = Path(catalog.__file__).read_text(encoding="utf-8")
    for cid in ("grok", "kimi", "qwen", "glm"):
        assert f'"{cid}"' not in src and f"'{cid}'" not in src, (
            f"pet/catalog.py 不应硬编码角色 ID：{cid}"
        )
