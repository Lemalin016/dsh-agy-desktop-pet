# -*- coding: utf-8 -*-
"""右键菜单角色彩蛋解析契约（SPEC §3.2）：零角色硬编码 + 扩展优先级 + dsh1 兼容。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pet import catalog, character_easter_egg as cee

_NEW_ROLE_IDS = ("gemini", "claude", "gpt", "grok", "kimi", "qwen", "glm")


def test_builtin_registry_is_empty_and_has_no_hardcoded_role_ids():
    assert cee.BUILTIN_CHARACTER_EASTER_EGGS == {}
    source = Path(cee.__file__).read_text(encoding="utf-8")
    for cid in _NEW_ROLE_IDS:
        assert f'"{cid}"' not in source
        assert f"'{cid}'" not in source


@pytest.mark.parametrize("cid", _NEW_ROLE_IDS)
def test_new_roles_have_no_easter_egg_until_configured(monkeypatch, cid):
    monkeypatch.setattr(cee, "manifest_easter_egg_for", lambda _cid: None)
    assert cee.resolve_character_easter_egg({}, cid) is None
    assert cee.has_character_easter_egg({}, cid) is False
    assert cee.easter_egg_enabled_for({}, cid) is False


def test_explicit_builtin_registration_enables_role(monkeypatch):
    monkeypatch.setattr(cee, "manifest_easter_egg_for", lambda _cid: None)
    monkeypatch.setitem(
        cee.BUILTIN_CHARACTER_EASTER_EGGS,
        "glm",
        {"enabled": True, "title": "狐耳彩蛋", "hint": "摸尾巴"},
    )
    assert cee.BUILTIN_CHARACTER_EASTER_EGGS["glm"]["title"] == "狐耳彩蛋"
    egg = cee.resolve_character_easter_egg({}, "glm")
    assert egg is not None
    assert egg["title"] == "狐耳彩蛋"
    assert egg["hint"] == "摸尾巴"
    assert cee.has_character_easter_egg({}, "glm") is True
    assert cee.easter_egg_enabled_for({}, "glm") is True
    # 角色 id 大小写不敏感（沿用旧 get(cid.lower()) 口径）
    assert cee.resolve_character_easter_egg({}, " GLM ")["title"] == "狐耳彩蛋"


def test_builtin_registration_can_disable_entry(monkeypatch):
    monkeypatch.setattr(cee, "manifest_easter_egg_for", lambda _cid: None)
    monkeypatch.setitem(
        cee.BUILTIN_CHARACTER_EASTER_EGGS,
        "kimi",
        {"enabled": False, "title": "关闭的彩蛋"},
    )
    egg = cee.resolve_character_easter_egg({}, "kimi")
    assert egg is not None and egg["enabled"] is False
    assert cee.has_character_easter_egg({}, "kimi") is True
    assert cee.easter_egg_enabled_for({}, "kimi") is False


def test_priority_profile_then_manifest_then_builtin_then_none(monkeypatch):
    monkeypatch.setitem(
        cee.BUILTIN_CHARACTER_EASTER_EGGS, "gpt", {"title": "内置注册"}
    )
    monkeypatch.setattr(
        cee, "manifest_easter_egg_for", lambda _cid: {"title": "角色包 manifest"}
    )
    cfg = {
        "character_profiles": {
            "gpt": {"menu_easter_egg": {"title": "档案覆盖"}},
        }
    }
    # 1. character_profiles 最高优先
    assert cee.resolve_character_easter_egg(cfg, "gpt")["title"] == "档案覆盖"
    # 2. 去掉档案 → 角色包 manifest
    cfg = {"character_profiles": {"gpt": {}}}
    assert cee.resolve_character_easter_egg(cfg, "gpt")["title"] == "角色包 manifest"
    # 3. manifest 未配置 → BUILTIN 显式注册
    monkeypatch.setattr(cee, "manifest_easter_egg_for", lambda _cid: None)
    assert cee.resolve_character_easter_egg(cfg, "gpt")["title"] == "内置注册"
    # 4. 都未配置 → None（新角色不继承 dsh1 彩蛋）
    monkeypatch.delitem(cee.BUILTIN_CHARACTER_EASTER_EGGS, "gpt")
    assert cee.resolve_character_easter_egg(cfg, "gpt") is None


def test_profile_menu_easter_egg_works_for_any_new_role(monkeypatch):
    monkeypatch.setattr(cee, "manifest_easter_egg_for", lambda _cid: None)
    cfg = {
        "character_profiles": {
            "kimi": {"menu_easter_egg": {"title": "星芒女仆彩蛋", "hint": "点一下"}},
        }
    }
    for cid in ("kimi", "claude", "qwen", "grok"):
        egg = cee.resolve_character_easter_egg(cfg, cid)
        if cid == "kimi":
            assert egg is not None and egg["title"] == "星芒女仆彩蛋"
        else:
            assert egg is None


def test_pack_manifest_menu_easter_egg_works_without_hardcoding(tmp_path, monkeypatch):
    root = tmp_path / "characters"
    pack_root = root / "qwen"
    (pack_root / "videos").mkdir(parents=True)
    (pack_root / "manifest.json").write_text(
        json.dumps({
            "name": "Qwen 娘",
            "menu_easter_egg": {
                "enabled": True,
                "title": "千问小彩蛋",
                "hint": "戳戳",
            },
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(catalog, "external_character_dirs", lambda: [root])
    monkeypatch.setattr(catalog, "character_pack_active", lambda _cid: None)
    egg = cee.resolve_character_easter_egg({}, "qwen")
    assert egg is not None
    assert egg["title"] == "千问小彩蛋"
    assert egg["hint"] == "戳戳"
    assert egg["enabled"] is True


def test_dsh1_default_easter_egg_backcompat(monkeypatch):
    from pet.config import DEFAULT_MENU_EASTER_EGG, _clean_menu_easter_egg

    monkeypatch.setattr(cee, "manifest_easter_egg_for", lambda _cid: None)
    assert cee.BUILTIN_CHARACTER_EASTER_EGGS == {}
    assert cee.resolve_character_easter_egg({}, "dsh1") == _clean_menu_easter_egg(
        DEFAULT_MENU_EASTER_EGG
    )
    # 缺省 character_id 仍落到 dsh1
    assert cee.resolve_character_easter_egg({}) == _clean_menu_easter_egg(
        DEFAULT_MENU_EASTER_EGG
    )
    # 显式 cfg.menu_easter_egg 覆盖仍生效
    custom = {"enabled": True, "title": "自定义大肥鱼彩蛋", "hint": "点我"}
    assert cee.resolve_character_easter_egg(
        {"menu_easter_egg": custom}, "dsh1"
    )["title"] == "自定义大肥鱼彩蛋"
