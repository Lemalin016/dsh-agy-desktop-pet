# -*- coding: utf-8 -*-
"""按角色自言自语预设（方案 A）与菜单彩蛋按角色门控的聚焦回归。"""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pet import catalog, character_easter_egg, self_talk
from pet.config import Config, DEFAULT_SELF_TALK_TEXTS
from pet.settings_slot_config import route_settings_config

EXPECTED_PRESETS = ("_default", "claude", "dsh1", "gemini", "glm", "gpt", "grok", "kimi", "qwen")


def _slot_cfg(tmp_path: Path, slot_id: int = 0):
    return route_settings_config(Config(base=tmp_path, instance_id=f"slot-{slot_id}"))


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- 1. 内置预设与打包契约
def test_builtin_presets_files_and_packaging_contract():
    presets_dir = Path("pet/self_talk_presets")
    assert presets_dir.is_dir()
    files = sorted(p.stem for p in presets_dir.glob("*.json"))
    assert files == list(EXPECTED_PRESETS)

    loaded = self_talk.reload_builtin_presets()
    assert tuple(sorted(loaded)) == EXPECTED_PRESETS

    dsh = loaded["dsh1"]
    assert dsh["texts"] == list(self_talk.LEGACY_DEFAULT_SELF_TALK_TEXTS)
    assert dsh["texts"] == list(DEFAULT_SELF_TALK_TEXTS)
    assert dsh["image_dir"] == "assets/big_blue_fat_fish"

    for cid in EXPECTED_PRESETS:
        preset = loaded[cid]
        assert preset["texts"], cid
        assert all(isinstance(t, str) and 0 < len(t) <= 120 for t in preset["texts"])
        if cid != "dsh1":
            assert preset["image_dir"] == "", f"{cid} 不应默认带大肥鱼配图"
            assert preset["texts"] != dsh["texts"], f"{cid} 文案不应与大肥鱼相同"

    # 未知角色回落 _default（纯文本）
    unknown = self_talk.preset_for_character("unknown_char_xyz")
    assert unknown["texts"] == loaded["_default"]["texts"]
    assert unknown["image_dir"] == ""

    # 三端构建脚本均打入 pet/self_talk_presets
    assert r'pet\self_talk_presets;pet\self_talk_presets' in Path("scripts/build_onedir.ps1").read_text(encoding="utf-8")
    assert "pet/self_talk_presets:pet/self_talk_presets" in Path("scripts/build_macos.sh").read_text(encoding="utf-8")
    assert "pet/self_talk_presets:pet/self_talk_presets" in Path("scripts/build_linux.sh").read_text(encoding="utf-8")


# ---------------------------------------------------------------- 2. 角色包 manifest & 自动发现
def test_character_pack_manifest_override_and_self_talk_images_discovery(tmp_path: Path, monkeypatch):
    pack_dir = tmp_path / "custom_cat" / "1.0.0-demo-640x360"
    img_dir = pack_dir / "stickers"
    img_dir.mkdir(parents=True)
    (img_dir / "hi.png").write_bytes(b"fake-png")
    _write_json(pack_dir / "character.json", {
        "id": "custom_cat",
        "name": "自定义猫",
        "self_talk": {
            "texts": ["喵喵定制台词一", "喵喵定制台词二"],
            "image_dir": "stickers",
        },
    })

    monkeypatch.setattr(catalog, "character_pack_active", lambda cid: pack_dir if cid == "custom_cat" else None)
    monkeypatch.setattr(catalog, "load_character_manifest", lambda cid, asset_dir=None: None)
    monkeypatch.setattr(catalog, "resolve_character_video_dir", lambda cid: pack_dir)

    preset = self_talk.preset_for_character("custom_cat")
    assert preset["texts"] == ["喵喵定制台词一", "喵喵定制台词二"]
    assert preset["image_dir"] == str(img_dir.resolve())

    # 拒绝跳出角色根目录的相对路径
    _write_json(pack_dir / "character.json", {
        "id": "custom_cat",
        "self_talk": {"image_dir": "../../outside"},
    })
    preset_escape = self_talk.preset_for_character("custom_cat")
    assert preset_escape["image_dir"] == ""

    # 未声明 image_dir 时自动发现 <char_dir>/self_talk_images/
    auto_dir = pack_dir / "self_talk_images"
    auto_dir.mkdir()
    (auto_dir / "a.webp").write_bytes(b"fake-webp")
    _write_json(pack_dir / "character.json", {"id": "custom_cat"})
    preset_auto = self_talk.preset_for_character("custom_cat")
    assert preset_auto["image_dir"] == str(auto_dir.resolve())


# ---------------------------------------------------------------- 3. 方案 A：每宠独立 + 切角色切换
def test_scheme_a_per_pet_isolation_and_character_switch(tmp_path: Path):
    slot1 = _slot_cfg(tmp_path, 1)
    slot2 = _slot_cfg(tmp_path, 2)

    slot1.set("character", "gemini")
    assert slot1.save() is True
    slot2.set("character", "gemini")
    slot2.set("self_talk_texts", ["二号机独享台词"])
    assert slot2.save() is True

    r1 = _slot_cfg(tmp_path, 1)
    r2 = _slot_cfg(tmp_path, 2)
    assert r1.get("self_talk_texts") == self_talk.default_texts_for("gemini")
    assert r1.get("self_talk_image_dir") == ""
    assert r1.get("self_talk_by_character") == {}

    assert r2.get("self_talk_texts") == ["二号机独享台词"]
    assert r2.get("self_talk_by_character") == {"gemini": {"texts": ["二号机独享台词"]}}

    # 单宠切换：dsh1 -> gemini -> dsh1，自定义各按角色记忆
    s0 = _slot_cfg(tmp_path, 0)
    s0.set("character", "dsh1")
    s0.set("self_talk_texts", ["大肥鱼专属句子"])
    s0.set("self_talk_image_dir", "")  # 显式纯文本覆写必须保留
    assert s0.save() is True

    s0.set("character", "gemini")
    assert s0.save() is True
    assert s0.get("self_talk_texts") == self_talk.default_texts_for("gemini")
    assert s0.get("self_talk_image_dir") == ""

    s0.set("character", "dsh1")
    assert s0.save() is True
    assert s0.get("self_talk_texts") == ["大肥鱼专属句子"]
    assert s0.get("self_talk_image_dir") == ""


# ---------------------------------------------------------------- 4. 老配置迁移（口径 #3）
def test_legacy_migration_keeps_manual_edits_on_dsh1_only(tmp_path: Path):
    base = Config(base=tmp_path).dir
    # 场景 1：老 dsh1 槽位手改了文案与图目录
    _write_json(base / "config-slot-1.json", {
        "version": 4,
        "character": "dsh1",
        "self_talk_texts": ["老用户大肥鱼台词"],
        "self_talk_image_dir": "/custom/fish",
    })
    s1 = _slot_cfg(tmp_path, 1)
    assert s1.get("self_talk_texts") == ["老用户大肥鱼台词"]
    assert s1.get("self_talk_image_dir") == "/custom/fish"
    assert s1.get("self_talk_by_character") == {
        "dsh1": {"texts": ["老用户大肥鱼台词"], "image_dir": "/custom/fish"}
    }

    # 场景 2：老 gemini 槽位残留手改的平铺值 → 仅归入 dsh1，gemini 用新预设
    _write_json(base / "config-slot-2.json", {
        "version": 4,
        "character": "gemini",
        "self_talk_texts": ["旧全局手改台词"],
        "self_talk_image_dir": "/custom/old_dir",
    })
    s2 = _slot_cfg(tmp_path, 2)
    assert s2.get("self_talk_texts") == self_talk.default_texts_for("gemini")
    assert s2.get("self_talk_image_dir") == ""
    assert s2.get("self_talk_by_character") == {
        "dsh1": {"texts": ["旧全局手改台词"], "image_dir": "/custom/old_dir"}
    }
    # 切回 dsh1 时可找回老用户手改
    s2.set("character", "dsh1")
    assert s2.get("self_talk_texts") == ["旧全局手改台词"]
    assert s2.get("self_talk_image_dir") == "/custom/old_dir"

    # 场景 3：老 gemini 槽位原封不动躺着旧大肥鱼默认文案与图目录 → 自动升级为 gemini 预设
    _write_json(base / "config-slot-3.json", {
        "version": 4,
        "character": "gemini",
        "self_talk_texts": list(self_talk.LEGACY_DEFAULT_SELF_TALK_TEXTS),
        "self_talk_image_dir": "assets/big_blue_fat_fish",
    })
    s3 = _slot_cfg(tmp_path, 3)
    assert s3.get("self_talk_texts") == self_talk.default_texts_for("gemini")
    assert s3.get("self_talk_image_dir") == ""
    assert s3.get("self_talk_by_character") == {}


# ---------------------------------------------------------------- 5. 运行时语音预缓存 & 切角色热重载
def test_voice_collect_lines_uses_character_preset(tmp_path: Path):
    from pet.voice import self_talk as voice_self_talk

    slot = _slot_cfg(tmp_path, 0)
    slot.set("character", "gemini")
    assert slot.save() is True
    lines = [text for text, _src in voice_self_talk.collect_lines(_slot_cfg(tmp_path, 0))]
    assert lines == self_talk.default_texts_for("gemini")
    assert "欧鲸鲸……" not in lines


def test_overlay_shell_switch_character_reloads_self_talk(tmp_path: Path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    from tests import test_overlay_self_talk as talk_t

    app = QApplication.instance() or QApplication([])
    shell, cfg = talk_t._make_shell(tmp_path, {
        "self_talk_enabled": True,
        "self_talk_min_interval": 10.0,
        "self_talk_max_interval": 10.0,
    })
    try:
        assert shell._self_talk_texts == self_talk.default_texts_for("dsh1")
        monkeypatch.setattr(shell._instance, "_create_library", lambda cid: talk_t.fac.RichLibrary())
        monkeypatch.setattr(shell, "persist_sprite_setting", lambda target, k, v: (cfg.set(k, v), True)[1])
        shell.switch_character("gemini")
        app.processEvents()
        assert shell._self_talk_texts == self_talk.default_texts_for("gemini")
        assert shell._self_talk_image_dir == ""
        assert shell._self_talk_images == []
    finally:
        talk_t._cleanup(shell)


# ---------------------------------------------------------------- 6. 设置页 UI
def test_settings_dialog_self_talk_preset_banner_reset_and_save(tmp_path: Path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QPushButton
    import pet.modern_settings_dialog as settings_mod
    from pet.settings_widgets import SettingsTabContainer

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)

    cfg = _slot_cfg(tmp_path, 0)
    cfg.set("character", "gemini")
    assert cfg.save() is True

    dlg = settings_mod.ModernSettingsDialog(cfg, include_ai=True)
    try:
        assert dlg.texts_edit.toPlainText().splitlines() == self_talk.default_texts_for("gemini")
        assert dlg.self_talk_image_dir_picker.text() == ""
        reset_btn = dlg.findChild(QPushButton, "resetSelfTalkPresetButton")
        assert reset_btn is not None
        assert reset_btn.isEnabled() is False

        # 未改文案/配图直接保存 → 不固化覆写
        dlg.self_talk_check.setChecked(True)
        assert dlg._write_config() is True
        reloaded = _slot_cfg(tmp_path, 0)
        assert reloaded.get("self_talk_by_character") == {}

        # 编辑文案 → 启用恢复按钮 → 点击恢复
        dlg.texts_edit.setPlainText("我的临时台词")
        assert reset_btn.isEnabled() is True
        reset_btn.click()
        assert dlg.texts_edit.toPlainText().splitlines() == self_talk.default_texts_for("gemini")
        assert reset_btn.isEnabled() is False

        # 再次自定义并保存 → 写入 self_talk_by_character["gemini"]
        dlg.texts_edit.setPlainText("哈基米专属一句\n哈基米专属两句")
        assert dlg._write_config() is True
        saved = _slot_cfg(tmp_path, 0)
        assert saved.get("self_talk_by_character") == {
            "gemini": {"texts": ["哈基米专属一句", "哈基米专属两句"]}
        }
        assert saved.get("self_talk_texts") == ["哈基米专属一句", "哈基米专属两句"]

        # 宽度布局回归：720px / 1100px 下「自言自语」标签可达且按钮不裁切
        idx = next(i for i in range(dlg.sidebar.count()) if dlg.sidebar.item(i).text() == "互动")
        dlg.sidebar.setCurrentRow(idx)
        tabs = dlg.pages.widget(idx).findChild(SettingsTabContainer, "settingsTaskTabs")
        tabs.setCurrentKey("self_talk")
        for width in (720, 1100):
            dlg.resize(width, 600)
            dlg.show()
            app.processEvents()
            assert reset_btn.isVisible()
            assert reset_btn.width() >= 80
    finally:
        dlg.close()
        app.processEvents()


# ---------------------------------------------------------------- 7. 右键菜单彩蛋按角色门控与扩展接口
def test_context_menu_easter_egg_only_for_dsh1_and_extension_interfaces(tmp_path: Path, monkeypatch):
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QApplication, QMenu
    from pet.context_menu import populate_context_menu
    from pet.context_menus.registry import MENU_ACTIONS

    class _Cfg(dict):
        def get(self, key, default=None):
            return super().get(key, default)

    class _Pet:
        def __init__(self, cid: str, **extra):
            self.cfg = _Cfg(character=cid, on_top=False, **extra)
            self.on_open_chat = self.on_open_modern_settings = None
            self.idles = self.turns = self.moves = self.clicks = self.acts = []
            self.playback_speed = self.scale = 1.0
            self.drag_physics = self.no_move = False
            self.on_spawn_pet = lambda: None

        def icon_pixmap(self, size=64):
            pm = QPixmap(size, size)
            pm.fill()
            return pm

        def __getattr__(self, _name):
            return lambda *_args, **_kwargs: None

    app = QApplication.instance() or QApplication([])

    # 大肥鱼保留彩蛋
    dsh_pet = _Pet("dsh1")
    assert "ojingjing" in MENU_ACTIONS.available_ids(dsh_pet)
    menu_dsh = QMenu()
    populate_context_menu(menu_dsh, dsh_pet)
    assert menu_dsh.actions()[0].text() == "厉害了我的鲸"
    menu_dsh.close()

    # 其他角色默认无彩蛋（留接口、内容为空）
    for cid in ("gemini", "claude", "gpt", "grok", "kimi", "qwen", "glm", "unknown_pet"):
        other_pet = _Pet(cid)
        assert "ojingjing" not in MENU_ACTIONS.available_ids(other_pet)
        assert character_easter_egg.resolve_character_easter_egg(other_pet.cfg, cid) is None
        menu_other = QMenu()
        populate_context_menu(menu_other, other_pet)
        assert menu_other.actions(), cid
        assert not menu_other.actions()[0].isSeparator()
        assert menu_other.actions()[0].text() != "厉害了我的鲸"
        menu_other.close()

    # 扩展接口 1：character_profiles[cid]["menu_easter_egg"]
    gemini_profile_pet = _Pet("gemini", character_profiles={
        "gemini": {
            "menu_easter_egg": {
                "enabled": True,
                "title": "哈基米小彩蛋",
                "hint": "喵一下",
            }
        }
    })
    assert "ojingjing" in MENU_ACTIONS.available_ids(gemini_profile_pet)
    menu_profile = QMenu()
    populate_context_menu(menu_profile, gemini_profile_pet)
    assert menu_profile.actions()[0].text() == "哈基米小彩蛋"
    menu_profile.close()

    # 扩展接口 2：角色包 manifest.json / character.json 声明 menu_easter_egg
    pack_dir = tmp_path / "claude" / "1.0.0-demo"
    _write_json(pack_dir / "character.json", {
        "id": "claude",
        "menu_easter_egg": {
            "enabled": True,
            "title": "Claude 彩蛋",
            "hint": "点我",
        },
    })
    monkeypatch.setattr(catalog, "character_pack_active", lambda cid: pack_dir if cid == "claude" else None)
    monkeypatch.setattr(catalog, "load_character_manifest", lambda cid, asset_dir=None: None)
    monkeypatch.setattr(catalog, "resolve_character_video_dir", lambda cid: pack_dir)
    claude_manifest_pet = _Pet("claude")
    assert "ojingjing" in MENU_ACTIONS.available_ids(claude_manifest_pet)
    menu_manifest = QMenu()
    populate_context_menu(menu_manifest, claude_manifest_pet)
    assert menu_manifest.actions()[0].text() == "Claude 彩蛋"
    menu_manifest.close()
    app.processEvents()
