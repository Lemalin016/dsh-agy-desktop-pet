# -*- coding: utf-8 -*-
"""托盘设置 vs 桌宠右键设置：自言自语作用域分流与按角色全局持久化回归。"""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pet import __main__ as entry
from pet import catalog, self_talk
from pet.config import Config, normalize_pet_profile_snapshot
from pet.settings_slot_config import route_settings_config


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _slot_cfg(tmp_path: Path, slot_id: int = 0):
    return route_settings_config(Config(base=tmp_path, instance_id=f"slot-{slot_id}"))


def _seed_slot(base: Path, slot: int, character: str, texts=None) -> None:
    cfg = _slot_cfg(base, slot)
    cfg.set("character", character)
    if texts is not None:
        cfg.set("self_talk_texts", texts)
    assert cfg.save() is True


def _patch_catalog(monkeypatch, tmp_path: Path) -> Path:
    from pet import character_packs_page as packs_page

    monkeypatch.setattr(packs_page._RegistryLoader, "start", lambda self: None)
    user_dir = tmp_path / "user_characters"
    ext_dir = tmp_path / "external_characters"
    pack_root = user_dir / "custom1"
    pack = pack_root / "1.0.0-demo"
    pack.mkdir(parents=True, exist_ok=True)
    _write_json(pack / "character.json", {"id": "custom1", "name": "本地导入一号"})
    monkeypatch.setattr(catalog, "user_characters_dir", lambda: user_dir)
    monkeypatch.setattr(catalog, "external_character_dirs", lambda: [ext_dir])
    monkeypatch.setattr(catalog, "list_available_characters", lambda: ["dsh1", "gemini"])
    monkeypatch.setattr(
        catalog, "character_display_name",
        lambda cid: {"custom1": "本地导入一号", "dsh1": "大肥鱼", "gemini": "Gemini"}.get(cid, cid))
    monkeypatch.setattr(catalog, "character_pack_active", lambda cid: None)
    monkeypatch.setattr(catalog, "load_character_manifest", lambda cid, asset_dir=None: None)
    monkeypatch.setattr(
        catalog, "resolve_character_video_dir",
        lambda cid: tmp_path / "missing_assets" / cid / "videos")
    return pack_root


def _qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 1. 启动参数透传
def test_settings_scope_parsing_and_launch_settings_process_arguments(
        tmp_path: Path, monkeypatch):
    assert entry._settings_scope(["pet", "--settings"]) == "tray"
    assert entry._settings_scope(["pet", "--settings", "--instance", "slot-2"]) == "pet"
    assert entry._settings_scope(
        ["pet", "--settings", "--settings-scope", "tray", "--instance", "slot-2"]) == "tray"
    assert entry._settings_scope(["pet", "--settings", "--settings-scope", "pet"]) == "pet"
    assert entry._settings_scope(["pet", "--settings", "--settings-scope", "weird"]) == "tray"

    import pet.app as app_mod
    from pet.app import AppShell

    calls: list[list[str]] = []
    monkeypatch.setattr(app_mod.sys, "frozen", False, raising=False)
    monkeypatch.setattr(
        AppShell, "_spawn_settings_process",
        staticmethod(
            lambda program, arguments, workdir, environment:
                calls.append(list(arguments)) or True))

    shell = AppShell.__new__(AppShell)
    shell.config = Config(base=tmp_path)
    assert shell._launch_settings_process() is True
    assert calls[-1][-2:] == ["--settings-scope", "tray"]

    pet_instance = SimpleNamespace(config=Config(base=tmp_path, instance_id="slot-2"))
    assert shell._launch_settings_process(pet_instance) is True
    args = calls[-1]
    assert args[-2:] == ["--settings-scope", "pet"]
    assert args[args.index("--instance") + 1] == "slot-2"

    tray_instance = SimpleNamespace(
        config=Config(base=tmp_path, instance_id="slot-2"), settings_scope="tray")
    assert shell._launch_settings_process(tray_instance, page="互动") is True
    assert calls[-1][-2:] == ["--settings-scope", "tray"]
    assert "--settings-page" in calls[-1]

    assert shell._launch_settings_process(tray_instance, scope="pet") is True
    assert calls[-1][-2:] == ["--settings-scope", "pet"]


def test_run_settings_passes_parsed_scope_to_dialog(tmp_path: Path, monkeypatch):
    import pet.__main__ as entry_mod
    import pet.feature_activation as fa_mod
    import pet.modern_settings_dialog as settings_mod
    from PySide6.QtWidgets import QDialog

    app = _qapp()
    captured: dict = {}
    created_dialogs = []

    class _CaptureDialog(QDialog):
        def __init__(self, config, parent=None, *, include_ai=True, standalone=False,
                     chat_build_capable=None, settings_scope="pet"):
            super().__init__(parent)
            captured.update(
                config=config,
                include_ai=include_ai,
                standalone=standalone,
                chat_build_capable=chat_build_capable,
                settings_scope=settings_scope,
            )
            created_dialogs.append(self)

        def show(self) -> None:
            pass

    monkeypatch.setattr(settings_mod, "ModernSettingsDialog", _CaptureDialog)
    monkeypatch.setattr(entry_mod, "_chat_available", lambda: True)
    monkeypatch.setattr(app, "exec", lambda: 0)
    monkeypatch.setattr(
        entry_mod.sys, "argv",
        ["pet", "--settings", "--settings-scope", "tray", "--instance", "slot-1"])
    previous = app.quitOnLastWindowClosed()
    try:
        assert entry_mod._run_settings(Config(base=tmp_path)) == 0
    finally:
        app.setQuitOnLastWindowClosed(False)
        for dialog in created_dialogs:
            dialog.deleteLater()
        app.processEvents()
        app.setQuitOnLastWindowClosed(previous)
        fa_mod.reset_snapshot_for_tests()
    assert captured.get("settings_scope") == "tray"


# ---------------------------------------------------------------- 2. 四级优先级
def test_resolve_effective_self_talk_four_level_priority(tmp_path: Path, monkeypatch):
    pack = tmp_path / "custom1" / "1.0.0-demo"
    auto_dir = pack / "self_talk_images"
    auto_dir.mkdir(parents=True)
    (auto_dir / "a.png").write_bytes(b"fake-png")
    _write_json(pack / "character.json", {
        "id": "custom1",
        "name": "自定义一号",
        "self_talk": {"texts": ["角色包台词一", "角色包台词二"]},
    })
    monkeypatch.setattr(
        catalog, "character_pack_active", lambda cid: pack if cid == "custom1" else None)
    monkeypatch.setattr(catalog, "load_character_manifest", lambda cid, asset_dir=None: None)
    monkeypatch.setattr(catalog, "resolve_character_video_dir", lambda cid: pack)

    preset = self_talk.preset_for_character("custom1")
    assert preset["texts"] == ["角色包台词一", "角色包台词二"]
    assert Path(preset["image_dir"]) == auto_dir.resolve()

    single_map = {"custom1": {"texts": ["单宠自定义"]}}
    global_map = {"custom1": {"texts": ["全局角色自定义"]}}

    texts, _img, texts_custom, _img_custom = self_talk.resolve_effective_self_talk(
        "custom1", single_map, global_map)
    assert texts == ["单宠自定义"] and texts_custom is True

    texts, _img, texts_custom, _img_custom = self_talk.resolve_effective_self_talk(
        "custom1", {}, global_by_character=global_map)
    assert texts == ["全局角色自定义"] and texts_custom is True

    texts, _img, texts_custom, _img_custom = self_talk.resolve_effective_self_talk(
        "custom1", {}, {})
    assert texts == ["角色包台词一", "角色包台词二"] and texts_custom is False

    monkeypatch.setattr(catalog, "character_pack_active", lambda cid: None)
    monkeypatch.setattr(catalog, "resolve_character_video_dir",
                        lambda cid: tmp_path / "missing" / cid / "videos")
    builtin = self_talk.load_builtin_presets()["gemini"]
    texts, image_dir, texts_custom, image_custom = self_talk.resolve_effective_self_talk(
        "gemini", {}, {})
    assert texts == builtin["texts"] and texts_custom is False
    assert image_dir == builtin["image_dir"] and image_custom is False

    updated, _eff_texts, _eff_img = self_talk.update_global_character_override(
        {}, "gemini", texts=["全局自定义"])
    assert updated == {"gemini": {"texts": ["全局自定义"]}}
    assert self_talk.has_character_override(updated, "gemini") is True
    cleaned, eff_texts, _eff_img = self_talk.update_global_character_override(
        updated, "gemini", texts=builtin["texts"])
    assert "gemini" not in cleaned
    assert self_talk.has_character_override(cleaned, "gemini") is False
    assert eff_texts == builtin["texts"]
    assert self_talk.normalize_self_talk_map(updated) == updated


# ---------------------------------------------------------------- 3. 托盘模式多角色
def test_tray_scope_multi_character_drafts_save_and_slot_projection(
        tmp_path: Path, monkeypatch):
    import pet.modern_settings_dialog as settings_mod
    from pet.settings_widgets import ModernSelect

    _patch_catalog(monkeypatch, tmp_path)
    app = _qapp()
    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)

    config_dir = Config(base=tmp_path).dir
    main = Config(base=tmp_path)
    main.set("character", "dsh1")
    assert main.save() is True
    _seed_slot(tmp_path, 0, "dsh1")
    _seed_slot(tmp_path, 1, "gemini", ["旧单宠双子"])
    _seed_slot(tmp_path, 2, "gemini")
    _seed_slot(tmp_path, 3, "dsh1", ["大肥鱼单宠独享"])

    cfg = _slot_cfg(tmp_path, 0)
    dlg = settings_mod.ModernSettingsDialog(cfg, include_ai=True, settings_scope="tray")
    try:
        select = dlg.findChild(ModernSelect, "selfTalkCharacterSelect")
        assert select is not None
        assert select.objectName() == "selfTalkCharacterSelect"
        assert select.accessibleName() == "选择要编辑自言自语的角色"
        cids = [select.itemData(i) for i in range(select.count())]
        assert cids == sorted(cids)
        assert {"dsh1", "gemini", "custom1"}.issubset(set(cids))
        assert select.currentData() == "dsh1"
        assert dlg.texts_edit.toPlainText().splitlines() == self_talk.default_texts_for("dsh1")

        select.setCurrentData("gemini")
        assert dlg._self_talk_character_id == "gemini"
        assert dlg.texts_edit.toPlainText().splitlines() == self_talk.default_texts_for("gemini")
        dlg.texts_edit.setPlainText("托盘双子一句\n托盘双子二句")
        assert dlg._tray_self_talk_drafts["gemini"][0] == ["托盘双子一句", "托盘双子二句"]
        assert "gemini" in dlg._tray_self_talk_dirty
        assert dlg.self_talk_preset_hint_label.text() == "当前状态：已自定义"
        assert dlg.self_talk_reset_preset_btn.isEnabled() is True

        select.setCurrentData("custom1")
        assert dlg.texts_edit.toPlainText().splitlines() == self_talk.default_texts_for("custom1")
        dlg.texts_edit.setPlainText("本地角色托盘台词")
        assert "custom1" in dlg._tray_self_talk_dirty

        select.setCurrentData("gemini")
        assert dlg.texts_edit.toPlainText().splitlines() == ["托盘双子一句", "托盘双子二句"]
        select.setCurrentData("custom1")
        assert dlg.texts_edit.toPlainText().splitlines() == ["本地角色托盘台词"]

        assert dlg._write_config() is True
    finally:
        dlg.close()
        app.processEvents()

    saved_main = Config(base=tmp_path)
    global_map = saved_main.get("global_self_talk_by_character")
    assert global_map == {
        "custom1": {"texts": ["本地角色托盘台词"]},
        "gemini": {"texts": ["托盘双子一句", "托盘双子二句"]},
    }

    data1 = json.loads((config_dir / "config-slot-1.json").read_text(encoding="utf-8"))
    assert "gemini" not in (data1.get("self_talk_by_character") or {})
    assert data1["self_talk_texts"] == ["托盘双子一句", "托盘双子二句"]
    assert data1["self_talk_image_dir"] == ""

    data2 = json.loads((config_dir / "config-slot-2.json").read_text(encoding="utf-8"))
    assert "gemini" not in (data2.get("self_talk_by_character") or {})
    assert data2["self_talk_texts"] == ["托盘双子一句", "托盘双子二句"]

    data3 = json.loads((config_dir / "config-slot-3.json").read_text(encoding="utf-8"))
    assert data3["self_talk_by_character"]["dsh1"]["texts"] == ["大肥鱼单宠独享"]

    slot1 = _slot_cfg(tmp_path, 1)
    assert slot1.get("self_talk_texts") == ["托盘双子一句", "托盘双子二句"]
    assert slot1.get("self_talk_by_character") == {}
    snapshot = normalize_pet_profile_snapshot(data1, global_by_character=global_map)
    assert snapshot["self_talk_texts"] == ["托盘双子一句", "托盘双子二句"]
    assert snapshot["self_talk_by_character"] == {}


def test_tray_reset_removes_global_override_and_refreshes_slots(
        tmp_path: Path, monkeypatch):
    import pet.modern_settings_dialog as settings_mod
    from pet.settings_widgets import ModernSelect

    _patch_catalog(monkeypatch, tmp_path)
    app = _qapp()
    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)

    config_dir = Config(base=tmp_path).dir
    main = Config(base=tmp_path)
    main.set("character", "dsh1")
    assert main.save() is True
    _seed_slot(tmp_path, 0, "dsh1")
    _seed_slot(tmp_path, 1, "gemini", ["旧单宠双子"])

    goto = self_talk.default_texts_for("gemini")
    cfg = _slot_cfg(tmp_path, 0)
    dlg = settings_mod.ModernSettingsDialog(cfg, include_ai=True, settings_scope="tray")
    try:
        select = dlg.findChild(ModernSelect, "selfTalkCharacterSelect")
        select.setCurrentData("gemini")
        dlg.texts_edit.setPlainText("准备被恢复的全局台词")
        assert dlg._write_config() is True
    finally:
        dlg.close()
        app.processEvents()

    saved_main = Config(base=tmp_path)
    assert saved_main.get("global_self_talk_by_character")["gemini"]["texts"] == ["准备被恢复的全局台词"]

    dlg2 = settings_mod.ModernSettingsDialog(
        _slot_cfg(tmp_path, 0), include_ai=True, settings_scope="tray")
    try:
        select = dlg2.findChild(ModernSelect, "selfTalkCharacterSelect")
        select.setCurrentData("gemini")
        assert dlg2.texts_edit.toPlainText().splitlines() == ["准备被恢复的全局台词"]
        assert dlg2.self_talk_reset_preset_btn.isEnabled() is True
        dlg2.self_talk_reset_preset_btn.click()
        assert dlg2.texts_edit.toPlainText().splitlines() == goto
        assert dlg2.self_talk_preset_hint_label.text() == "当前状态：跟随该角色默认预设"
        assert dlg2.self_talk_reset_preset_btn.isEnabled() is False
        assert dlg2._write_config() is True
    finally:
        dlg2.close()
        app.processEvents()

    final_main = Config(base=tmp_path)
    assert "gemini" not in final_main.get("global_self_talk_by_character")
    data1 = json.loads((config_dir / "config-slot-1.json").read_text(encoding="utf-8"))
    assert "gemini" not in (data1.get("self_talk_by_character") or {})
    assert data1["self_talk_texts"] == goto
    assert data1["self_talk_image_dir"] == self_talk.default_image_dir_for("gemini")


# ---------------------------------------------------------------- 4. 单宠模式隔离
def test_pet_scope_only_changes_own_pet_and_shows_guidance(
        tmp_path: Path, monkeypatch):
    import pet.modern_settings_dialog as settings_mod
    from PySide6.QtWidgets import QLabel

    _patch_catalog(monkeypatch, tmp_path)
    app = _qapp()
    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)

    config_dir = Config(base=tmp_path).dir
    main = Config(base=tmp_path)
    main.set("global_self_talk_by_character", {
        "dsh1": {"texts": ["全局大肥鱼"]},
        "gemini": {"texts": ["全局双子"]},
    })
    main.set("character", "dsh1")
    assert main.save() is True
    _seed_slot(tmp_path, 1, "gemini")
    _seed_slot(tmp_path, 2, "gemini", ["二号机独享"])

    dlg = settings_mod.ModernSettingsDialog(
        _slot_cfg(tmp_path, 1), include_ai=True, settings_scope="pet")
    try:
        labels = [w.text() for w in dlg.findChildren(QLabel)]
        assert any("单宠设置 · 当前桌宠角色：" in text for text in labels)
        assert any("Gemini (gemini)" in text and "slot-1" in text for text in labels)
        guide = ("仅对当前这只桌宠生效；如需分别管理全部已安装/导入角色的自言自语，"
                 "请从系统托盘打开设置。")
        hint = dlg.self_talk_preset_hint_label.text()
        assert guide in hint
        assert "跟随默认预设" in hint
        assert dlg.texts_edit.toPlainText().splitlines() == ["全局双子"]

        dlg.texts_edit.setPlainText("一号机本宠独享")
        hint = dlg.self_talk_preset_hint_label.text()
        assert "已为本宠自定义" in hint and guide in hint
        assert dlg._write_config() is True
    finally:
        dlg.close()
        app.processEvents()

    data1 = json.loads((config_dir / "config-slot-1.json").read_text(encoding="utf-8"))
    assert data1["self_talk_by_character"]["gemini"]["texts"] == ["一号机本宠独享"]
    data2 = json.loads((config_dir / "config-slot-2.json").read_text(encoding="utf-8"))
    assert data2["self_talk_by_character"]["gemini"]["texts"] == ["二号机独享"]
    reloaded_main = Config(base=tmp_path)
    assert reloaded_main.get("global_self_talk_by_character") == {
        "dsh1": {"texts": ["全局大肥鱼"]},
        "gemini": {"texts": ["全局双子"]},
    }


# ---------------------------------------------------------------- 5. 卸载重装闭环
def test_global_override_survives_uninstall_and_same_id_reinstall(
        tmp_path: Path, monkeypatch):
    pack_root = _patch_catalog(monkeypatch, tmp_path)
    custom_img = tmp_path / "custom_talk_images"
    custom_img.mkdir()
    (custom_img / "one.png").write_bytes(b"fake-png")

    global_map, _, _ = self_talk.update_global_character_override(
        {}, "custom1", texts=["卸载重装也不丢的台词"], image_dir=str(custom_img))
    main = Config(base=tmp_path)
    main.set("global_self_talk_by_character", global_map)
    assert main.save() is True
    assert Config(base=tmp_path).get("global_self_talk_by_character") == global_map

    shutil.rmtree(pack_root)
    assert not pack_root.exists()
    disk_map = Config(base=tmp_path).get("global_self_talk_by_character")
    texts, image_dir, _, _ = self_talk.resolve_effective_self_talk(
        "custom1", None, global_by_character=disk_map)
    assert texts == ["卸载重装也不丢的台词"]
    assert image_dir == str(custom_img)

    rebuilt = pack_root / "2.0.0-demo"
    rebuilt.mkdir(parents=True)
    _write_json(rebuilt / "character.json", {
        "id": "custom1",
        "name": "本地导入一号",
        "self_talk": {"texts": ["重装后的包默认"]},
    })
    disk_map = Config(base=tmp_path).get("global_self_talk_by_character")
    texts, image_dir, _, _ = self_talk.resolve_effective_self_talk(
        "custom1", None, global_by_character=disk_map)
    assert texts == ["卸载重装也不丢的台词"]
    assert image_dir == str(custom_img)

    cfg4 = _slot_cfg(tmp_path, 4)
    cfg4.set("character", "custom1")
    assert cfg4.save() is True
    data4 = json.loads((Config(base=tmp_path).dir / "config-slot-4.json").read_text(encoding="utf-8"))
    snapshot = normalize_pet_profile_snapshot(data4, global_by_character=disk_map)
    assert snapshot["self_talk_texts"] == ["卸载重装也不丢的台词"]
    assert snapshot["self_talk_image_dir"] == str(custom_img)
    summon_view = _slot_cfg(tmp_path, 4)
    assert summon_view.get("self_talk_texts") == ["卸载重装也不丢的台词"]
    assert summon_view.get("self_talk_image_dir") == str(custom_img)


# ---------------------------------------------------------------- 6. 宽度布局
def test_tray_self_talk_card_fits_720_and_1100(tmp_path: Path, monkeypatch):
    import pet.modern_settings_dialog as settings_mod
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QLabel, QPushButton
    from pet.settings_widgets import ModernSelect, SettingsTabContainer

    _patch_catalog(monkeypatch, tmp_path)
    app = _qapp()
    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)

    main = Config(base=tmp_path)
    main.set("character", "dsh1")
    assert main.save() is True
    _seed_slot(tmp_path, 0, "dsh1")

    dlg = settings_mod.ModernSettingsDialog(
        _slot_cfg(tmp_path, 0), include_ai=True, settings_scope="tray")
    try:
        select = dlg.findChild(ModernSelect, "selfTalkCharacterSelect")
        reset_btn = dlg.findChild(QPushButton, "resetSelfTalkPresetButton")
        assert select is not None and reset_btn is not None
        card = select.parentWidget()
        assert card.objectName() == "settingsCard"
        assert select.accessibleName() == "选择要编辑自言自语的角色"
        title_labels = [w for w in card.findChildren(QLabel)
                        if w.text() == "托盘设置 · 按角色管理自言自语"]
        assert title_labels and title_labels[0].wordWrap() is True
        guide_labels = [w for w in card.findChildren(QLabel)
                        if "可在此分别编辑所有已下载/导入角色的自言自语" in w.text()]
        assert guide_labels and guide_labels[0].wordWrap() is True
        assert dlg.self_talk_preset_hint_label.wordWrap() is True

        idx = next(i for i in range(dlg.sidebar.count())
                   if dlg.sidebar.item(i).text() == "互动")
        dlg.sidebar.setCurrentRow(idx)
        tabs = dlg.pages.widget(idx).findChild(SettingsTabContainer, "settingsTaskTabs")
        tabs.setCurrentKey("self_talk")
        for width in (720, 1100):
            dlg.resize(width, 600)
            dlg.show()
            app.processEvents()
            assert select.isVisible()
            assert reset_btn.isVisible()
            assert reset_btn.width() >= 80
            for widget in (select, reset_btn):
                corner = widget.mapTo(card, QPoint(widget.width(), widget.height()))
                assert corner.x() <= card.width() + 1, (width, widget, card.width())
                assert corner.y() <= card.height() + 1, (width, widget, card.height())
    finally:
        dlg.close()
        app.processEvents()
