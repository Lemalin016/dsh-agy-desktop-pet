# -*- coding: utf-8 -*-
"""角色显示名回退（manifest -> 活动/单一版本 character.json -> id）与
dual_pet_interaction 角色归类精确匹配的回归测试。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from pet import catalog
from pet import dual_pet_interaction as dpi


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _isolate_roots(monkeypatch, root: Path) -> None:
    """只让 catalog 看到测试的角色根（含用户目录），内置根指向空目录。"""
    empty_a = root.parent / "_empty_builtin_a"
    empty_b = root.parent / "_empty_builtin_b"
    empty_a.mkdir(exist_ok=True)
    empty_b.mkdir(exist_ok=True)
    monkeypatch.setattr(catalog, "external_character_dirs", lambda: [root])
    monkeypatch.setattr(catalog, "user_characters_dir", lambda: root)
    monkeypatch.setattr(catalog, "characters_dir", lambda: empty_a)
    monkeypatch.setattr(catalog, "characters_gif_dir", lambda: empty_b)


def _make_pack(root: Path, *, version: str = "1.0.0-base-640x360",
               character_name=None, manifest=None,
               active_name: str | None = None) -> Path:
    char_dir = root / "dsh1"
    pack_dir = char_dir / version
    pack_dir.mkdir(parents=True, exist_ok=True)
    if character_name is not None:
        _write_json(pack_dir / "character.json", {"name": character_name})
    if manifest is not None:
        _write_json(pack_dir / "manifest.json", manifest)
    if active_name is not None:
        _write_json(char_dir / "active.json", {"use": active_name})
    return pack_dir


def _forbid_core_gaps(monkeypatch) -> None:
    """显示名读取绝不允许触发 core_gaps 全目录素材校验。"""
    from pet import character_pack

    def _boom(*args, **kwargs):
        raise AssertionError("character_display_name 不得调用 core_gaps")

    monkeypatch.setattr(character_pack, "core_gaps", _boom)


class _FakeSignal:
    def __init__(self) -> None:
        self._slots = []

    def connect(self, slot) -> None:
        self._slots.append(slot)


class _FakeAction:
    def __init__(self, text: str) -> None:
        self._text = text
        self._props = {}
        self.triggered = _FakeSignal()

    def setProperty(self, key, value) -> None:
        self._props[key] = value

    def property(self, key):
        return self._props.get(key)

    def text(self) -> str:
        return self._text

    def parent(self):
        return None


class _FakeMenu:
    def __init__(self) -> None:
        self._props = {}
        self.actions = []

    def property(self, key):
        return self._props.get(key, "")

    def addAction(self, icon, text=None):
        if text is None:
            text = icon
        action = _FakeAction(text)
        self.actions.append(action)
        return action


class _FakeCfg:
    def get(self, key, default=None):
        if key == "character":
            return "dsh1"
        return default

    def character_display_name(self, character_id: str) -> str:
        return catalog.character_display_name(character_id)


class _FakePet:
    def __init__(self) -> None:
        self.cfg = _FakeCfg()
        self.on_spawn_pet = lambda: None


def test_display_name_falls_back_to_active_character_json(tmp_path, monkeypatch):
    root = tmp_path / "characters"
    _isolate_roots(monkeypatch, root)
    _forbid_core_gaps(monkeypatch)
    pack_dir = _make_pack(root, character_name="大肥鱼·新动作",
                          active_name="1.0.0-base-640x360")
    # manifest.json 缺失：回退活动版本 character.json 的顶层 name
    assert catalog.character_display_name("dsh1") == "大肥鱼·新动作"

    # manifest.json 存在但没有 name：同样回退 character.json
    _write_json(pack_dir / "manifest.json", {"body_box": [1, 2, 3, 4]})
    assert catalog.character_display_name("dsh1") == "大肥鱼·新动作"

    # 右键「再来一只…」文案使用同一显示名
    from pet.context_menus import shared

    monkeypatch.setattr(shared, "QIcon", lambda *a, **k: object(), raising=False)
    menu = _FakeMenu()
    shared.add_spawn_pet(menu, _FakePet())
    assert [action.text() for action in menu.actions] == ["再来一只大肥鱼·新动作"]


def test_display_name_supports_user_characters_dir_only(tmp_path, monkeypatch):
    root = tmp_path / "user_characters"
    _make_pack(root, character_name="用户目录里的鱼",
               active_name="1.0.0-base-640x360")
    empty_a = tmp_path / "empty_a"
    empty_b = tmp_path / "empty_b"
    empty_a.mkdir()
    empty_b.mkdir()
    monkeypatch.setattr(catalog, "external_character_dirs", lambda: [])
    monkeypatch.setattr(catalog, "user_characters_dir", lambda: root)
    monkeypatch.setattr(catalog, "characters_dir", lambda: empty_a)
    monkeypatch.setattr(catalog, "characters_gif_dir", lambda: empty_b)
    _forbid_core_gaps(monkeypatch)
    assert catalog.character_display_name("dsh1") == "用户目录里的鱼"


def test_manifest_name_still_wins_over_character_json(tmp_path, monkeypatch):
    root = tmp_path / "characters"
    _isolate_roots(monkeypatch, root)
    _forbid_core_gaps(monkeypatch)
    _make_pack(root, character_name="索引里的名字",
               manifest={"name": "清单里的名字"},
               active_name="1.0.0-base-640x360")
    assert catalog.character_display_name("dsh1") == "清单里的名字"


def test_display_name_uses_single_version_dir_without_active_pointer(tmp_path, monkeypatch):
    root = tmp_path / "characters"
    _isolate_roots(monkeypatch, root)
    _forbid_core_gaps(monkeypatch)
    _make_pack(root, character_name="单一版本的名字")
    assert catalog.character_display_name("dsh1") == "单一版本的名字"


def test_active_pointer_selects_version_among_multiple(tmp_path, monkeypatch):
    root = tmp_path / "characters"
    _isolate_roots(monkeypatch, root)
    _forbid_core_gaps(monkeypatch)
    _make_pack(root, version="1.0.0-base-640x360", character_name="旧版本")
    _make_pack(root, version="2.0.0-base-640x360", character_name="新版本")
    # 没有指针且多版本：不按版本号猜
    assert catalog.character_display_name("dsh1") == "dsh1"
    # 指针明确指向旧版本：用旧版本的 name
    _write_json(root / "dsh1" / "active.json", {"use": "1.0.0-base-640x360"})
    assert catalog.character_display_name("dsh1") == "旧版本"


def test_display_name_falls_back_to_id_on_missing_or_corrupt_json(tmp_path, monkeypatch):
    root = tmp_path / "characters"
    _isolate_roots(monkeypatch, root)
    _forbid_core_gaps(monkeypatch)
    pack_dir = _make_pack(root, active_name="1.0.0-base-640x360",
                          character_name=None)
    char_json = pack_dir / "character.json"
    manifest = pack_dir / "manifest.json"

    # character.json 缺失、manifest.json 也缺失
    assert catalog.character_display_name("dsh1") == "dsh1"

    # character.json 有结构但没有非空 name
    _write_json(char_json, {"id": "dsh1", "name": "   "})
    assert catalog.character_display_name("dsh1") == "dsh1"

    # character.json 是损坏 JSON，manifest.json 也损坏
    _write_text(char_json, "{not valid json")
    _write_text(manifest, "{also broken")
    assert catalog.character_display_name("dsh1") == "dsh1"

    # manifest.json 损坏且 character.json 缺失
    char_json.unlink()
    _write_text(manifest, "{broken")
    assert catalog.character_display_name("dsh1") == "dsh1"

    # active.json 损坏且只有一个版本目录：仍可安全地读该单一版本
    _write_text(char_json, json.dumps({"name": "单一版本兜底"}, ensure_ascii=False))
    _write_text(root / "dsh1" / "active.json", "{broken pointer")
    assert catalog.character_display_name("dsh1") == "单一版本兜底"


def test_display_name_never_raises_on_bad_pointer_or_dirs(tmp_path, monkeypatch):
    root = tmp_path / "characters"
    _isolate_roots(monkeypatch, root)
    _forbid_core_gaps(monkeypatch)
    char_dir = root / "dsh1"
    _write_json(char_dir / "active.json", {"use": "../../escape"})
    assert catalog.character_display_name("dsh1") == "dsh1"
    assert catalog.character_display_name("") == ""
    assert catalog.character_display_name("no-such-character") == "no-such-character"


class TestPreciseCharacterIdMatching:
    def test_id_sets_are_exact(self):
        assert dpi.FISH_CHARACTER_IDS == frozenset({"dsh", "dsh1"})
        assert dpi.CAT_CHARACTER_IDS == frozenset({"gemini"})

    @pytest.mark.parametrize("cid", ["dsh", "dsh1", "DSH", " DSH1 "])
    def test_fish_ids_match_only_fish(self, cid):
        assert dpi._is_fish_character(cid) is True
        assert dpi._is_cat_character(cid) is False
        assert dpi.resolve_slot_agent_source(cid, "auto") == "dsh"
        assert dpi._character_label(cid) == "大肥鱼"

    @pytest.mark.parametrize("cid", ["gemini", "Gemini", " GEMINI "])
    def test_gemini_exact_matches_only_cat(self, cid):
        assert dpi._is_cat_character(cid) is True
        assert dpi._is_fish_character(cid) is False
        assert dpi.resolve_slot_agent_source(cid, "auto") == "agy"
        assert dpi._character_label(cid) == "极其猫"

    @pytest.mark.parametrize("cid", ["gemini2", "my-gemini", "dsh2", "dsh10"])
    def test_similar_ids_do_not_false_match(self, cid):
        assert dpi._is_fish_character(cid) is False
        assert dpi._is_cat_character(cid) is False
        assert dpi.resolve_slot_agent_source(cid, "auto") == "any"
        assert dpi._character_label(cid) == "小伙伴"

    def test_similar_ids_fall_back_to_generic_collision_pool(self):
        engine = dpi.DualPetInteractionEngine()
        out = engine.on_collision(0, "dsh2", 1, "gemini2", now=0.0)
        assert len(out) == 2
        assert all("极其猫" not in item["text"] for item in out)
        assert all("本喵" not in item["text"] for item in out)
