# -*- coding: utf-8 -*-
"""Wave C 设置菜单双入口重构（方案 1）回归测试。

覆盖：
1. 托盘总体设置（``settings_scope="tray"``）：标题「桌宠总体设置」、11 域完整保留、
   作用域徽章（程序全局 / 全体角色 / 按所选对象）、统一对象选择器 ``TargetSelectorBar``
   切换与落盘（default / sync_all / slot:N / slot:N-M）且绝不偷偷写入 slot-0、
   关闭碰撞开关绝不隐藏全局碰撞物理 4 参。
2. 右键本宠设置（``settings_scope="pet"``）：标题「正在设置：<角色名>（<slot-N / slot-N-M>）」、
   仅展示 3 个聚焦标签页（外观与物理 / 点击与自言自语 / 扮演与联动）、隐藏全部全局服务域、
   保存每宠项（含 ``agent_source`` 与 ``roleplay``）只写该槽并下发 ``CMD_APPLY_PET_SETTINGS``、
   侧栏「前往总体设置…」先保存再写 ``overlay-settings-request.json`` 并关闭。
3. 720px 与 1100px 窗口宽度下双入口均无异常与不可达裁切。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QPushButton

from pet import overlay_settings_command as cmd
from pet import pet_profiles
from pet import settings_targets
from pet.config import Config
from pet.settings_scope_bar import ScopeBadge, TargetSelectorBar
from pet.settings_widgets import SettingRow


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _slot_cfg(tmp_path: Path, slot_id) -> Config:
    from pet.slot_id import slot_instance_id

    return Config(base=tmp_path, instance_id=slot_instance_id(slot_id))


def _seed_profiles(tmp_path: Path) -> Path:
    main = Config(base=tmp_path)
    main.set("character", "dsh1")
    main.set("scale", 1.15)
    main.set("drop_gravity", True)
    assert main.save() is True
    config_dir = main.dir
    assert pet_profiles.write_profile_settings(
        config_dir, 0,
        {"character": "dsh1", "scale": 0.8, "drop_gravity": False, "collision_enabled": True},
        user_customized=True,
    ).status == "ok"
    assert pet_profiles.write_profile_settings(
        config_dir, "0-0",
        {"character": "dsh1", "scale": 0.9, "drop_gravity": True, "collision_enabled": True},
        user_customized=True,
    ).status == "ok"
    assert pet_profiles.write_profile_settings(
        config_dir, 1,
        {"character": "cat", "scale": 1.25, "drop_gravity": False, "collision_enabled": False},
        user_customized=True,
    ).status == "ok"
    assert pet_profiles.save_active_set(config_dir, [0, "0-0", 1]).ok
    return config_dir


def test_tray_overall_settings_title_domains_badges_and_never_stealth_writes_slot0(
    tmp_path: Path, monkeypatch
):
    import pet.modern_settings_dialog as settings_mod

    app = _qapp()
    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)
    config_dir = _seed_profiles(tmp_path)
    slot0_before = json.loads((config_dir / "config-slot-0.json").read_text(encoding="utf-8"))

    dlg = settings_mod.ModernSettingsDialog(
        _slot_cfg(tmp_path, 0), include_ai=True, settings_scope="tray"
    )
    try:
        assert dlg.windowTitle() == "桌宠总体设置"
        nav_labels = [dlg.sidebar.item(i).text() for i in range(dlg.sidebar.count())]
        assert "常规" in nav_labels
        assert "桌宠" in nav_labels
        assert "互动" in nav_labels
        assert "AI 与对话" in nav_labels
        assert "更新" in nav_labels
        assert len(nav_labels) >= 10

        badges = dlg.findChildren(ScopeBadge)
        badge_texts = {b.text() for b in badges}
        assert "程序全局" in badge_texts
        assert "全体角色" in badge_texts
        assert "按所选对象" in badge_texts

        bars = dlg.findChildren(TargetSelectorBar)
        assert len(bars) >= 4
        from pet.settings_widgets import ModernSelect

        assert isinstance(bars[0].combo, ModernSelect), "作用对象下拉框必须统一使用 ModernSelect"
        assert bars[0].current_target_id() == settings_targets.TARGET_SYNC_ALL
        # 精简两层列表：无冗余 default / character:* 重复项
        tids = [t.target_id for t in dlg._tray_targets.targets]
        assert settings_targets.TARGET_DEFAULT not in tids
        assert not any(tid.startswith("character:") for tid in tids)
        assert tids == [settings_targets.TARGET_SYNC_ALL, "slot:0", "slot:0-0", "slot:1"]
        # 默认读取 config.json 默认值（0.72），而不是 slot-0 的 0.8
        assert dlg.scale_combo.currentData() == pytest.approx(Config(base=tmp_path).get("scale"))
        assert dlg.scale_combo.currentData() != pytest.approx(0.8)
        assert dlg.drop_gravity_check.isChecked() is True

        # 仅改全局项（pet_opacity）不碰每宠控件：保存绝不误覆盖 slot-0！
        dlg.pet_opacity_spin.setValue(88)
        assert dlg._write_config() is True
    finally:
        dlg.close()
        app.processEvents()

    assert Config(base=tmp_path).get("pet_opacity") == 88
    slot0_after = json.loads((config_dir / "config-slot-0.json").read_text(encoding="utf-8"))
    assert slot0_after["scale"] == slot0_before["scale"] == pytest.approx(0.8)
    assert slot0_after["drop_gravity"] == slot0_before["drop_gravity"] is False

    # 在「全体角色」下主动修改 drop_gravity -> False：同时更新全体默认并同步活跃桌宠
    dlg_sync = settings_mod.ModernSettingsDialog(
        _slot_cfg(tmp_path, 0), include_ai=True, settings_scope="tray"
    )
    try:
        dlg_sync.drop_gravity_check.setChecked(False)
        assert dlg_sync._write_config() is True
    finally:
        dlg_sync.close()
        app.processEvents()

    saved_defaults = Config(base=tmp_path).get("default_pet_settings")
    assert isinstance(saved_defaults, dict)
    assert saved_defaults["drop_gravity"] is False
    for sid in (0, "0-0", 1):
        assert pet_profiles.read_slot_profile(config_dir, sid).data["drop_gravity"] is False

    # 重开托盘总体设置：读回已持久化的全体默认 drop_gravity=False
    dlg_reopen = settings_mod.ModernSettingsDialog(
        _slot_cfg(tmp_path, 0), include_ai=True, settings_scope="tray"
    )
    try:
        assert dlg_reopen.drop_gravity_check.isChecked() is False
    finally:
        dlg_reopen.close()
        app.processEvents()


def test_tray_target_selector_switches_slot_and_syncs_all_with_hot_reload_cmd(
    tmp_path: Path, monkeypatch
):
    import pet.modern_settings_dialog as settings_mod

    app = _qapp()
    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)
    config_dir = _seed_profiles(tmp_path)

    dlg = settings_mod.ModernSettingsDialog(
        Config(base=tmp_path), include_ai=True, settings_scope="tray"
    )
    try:
        ctrl = dlg._tray_targets
        assert ctrl is not None
        # 切到具体子槽 slot:0-0：只读 0-0，并改 0-0 的 collision_enabled=False
        assert ctrl.select_target("slot:0-0") is True
        assert dlg.scale_combo.currentData() == pytest.approx(0.9)
        dlg.collision_enabled_check.setChecked(False)
        # 所有条同步切到 slot:0-0
        assert all(bar.current_target_id() == "slot:0-0" for bar in ctrl.bars())

        # 再切到 slot:1：读出 1 的 scale=1.25
        assert ctrl.select_target("slot:1") is True
        assert dlg.scale_combo.currentData() == pytest.approx(1.25)

        # 保存：仅 slot-0-0 被写入，slot-0 与 config.json 默认不受污染
        assert dlg._write_config() is True
    finally:
        dlg.close()
        app.processEvents()

    p0 = pet_profiles.read_slot_profile(config_dir, 0)
    p00 = pet_profiles.read_slot_profile(config_dir, "0-0")
    assert p0.data["collision_enabled"] is True
    assert p00.data["collision_enabled"] is False
    assert Config(base=tmp_path).get("scale") != pytest.approx(1.25)
    assert Config(base=tmp_path).get("scale") != pytest.approx(0.9)
    pending = cmd.read_pending_command(config_dir)
    assert pending is not None
    assert pending["command"] == cmd.CMD_APPLY_PET_SETTINGS
    assert "0-0" in (pending.get("targets") or ())

    # 再验一键同步全部活跃桌宠（sync_all）
    dlg2 = settings_mod.ModernSettingsDialog(
        Config(base=tmp_path), include_ai=True, settings_scope="tray"
    )
    try:
        assert dlg2._tray_targets.select_target(settings_targets.TARGET_SYNC_ALL) is True
        dlg2.throw_strength_select.setCurrentData("crazy")
        assert dlg2._write_config() is True
    finally:
        dlg2.close()
        app.processEvents()

    for sid in (0, "0-0", 1):
        assert pet_profiles.read_slot_profile(config_dir, sid).data["throw_strength"] == "crazy"


def test_tray_collision_toggle_off_never_hides_global_physics_four_params(
    tmp_path: Path, monkeypatch
):
    import pet.modern_settings_dialog as settings_mod

    app = _qapp()
    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)
    _seed_profiles(tmp_path)

    dlg = settings_mod.ModernSettingsDialog(
        Config(base=tmp_path), include_ai=True, settings_scope="tray"
    )
    try:
        dlg.collision_enabled_check.setChecked(False)
        for key in (
            "collision_restitution",
            "collision_friction",
            "collision_mass_scale",
            "collision_impulse_cap",
        ):
            r = dlg.findChild(SettingRow, f"settingRow_{key}")
            assert r is not None
            assert not r.isHidden(), f"关闭碰撞开关不应隐藏全局物理参数 {key}"
        for key in ("collision_sound_enabled", "collision_sound_volume"):
            r = dlg.findChild(SettingRow, f"settingRow_{key}")
            assert r is not None and r.isHidden()
    finally:
        dlg.close()
        app.processEvents()


def test_pet_focused_settings_shows_three_tabs_agent_source_and_handoff_to_tray(
    tmp_path: Path, monkeypatch
):
    import pet.modern_settings_dialog as settings_mod

    app = _qapp()
    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)
    config_dir = _seed_profiles(tmp_path)

    dlg = settings_mod.ModernSettingsDialog(
        _slot_cfg(tmp_path, "0-0"), include_ai=True, settings_scope="pet"
    )
    try:
        assert dlg.windowTitle().startswith("正在设置：")
        assert "slot-0-0" in dlg.windowTitle()

        nav_labels = [dlg.sidebar.item(i).text() for i in range(dlg.sidebar.count())]
        assert nav_labels == ["外观与物理", "点击与自言自语", "扮演与联动"]

        # 外观与物理页绝不能为空，必须完整包含全部 9 行每宠外观与物理控件
        appearance_page = dlg.pages.widget(0)
        appearance_row_names = {
            r.objectName() for r in appearance_page.findChildren(SettingRow)
        }
        expected_appearance = {
            "settingRow_scale",
            "settingRow_playback_speed",
            "settingRow_bubble_text_scale",
            "settingRow_drag_physics",
            "settingRow_drop_gravity",
            "settingRow_throw_strength",
            "settingRow_collision_enabled",
            "settingRow_collision_sound_enabled",
            "settingRow_collision_sound_volume",
        }
        assert expected_appearance.issubset(appearance_row_names)

        # 侧栏：保留重置本宠、隐藏重置全局、新增前往总体设置…
        assert dlg.reset_defaults_btn is not None
        assert getattr(dlg, "reset_global_defaults_btn", None) is None or dlg.reset_global_defaults_btn.isHidden()
        goto_btn = dlg.findChild(QPushButton, "openTraySettingsBtn")
        assert goto_btn is not None
        assert goto_btn.text() == "前往总体设置…"

        # 扮演与联动页含 agent_source 与 roleplay，且自动档动态显示对应官方工具
        from pet.settings_pet_focus import auto_agent_source_label

        assert dlg.findChild(SettingRow, "settingRow_agent_source") is not None
        assert dlg.findChild(SettingRow, "settingRow_roleplay_enabled") is not None
        assert dlg.agent_source_select is not None
        assert "DSH" in dlg.agent_source_select.itemText(0)
        assert "AGY" in auto_agent_source_label("gemini")
        assert "Claude Code" in auto_agent_source_label("claude")
        assert "暂无对应官方监听器" in auto_agent_source_label("custom_pet")
        dlg.agent_source_select.setCurrentData("agy")
        dlg.drop_gravity_check.setChecked(False)

        # 窄宽与标准宽下都能正常 layout
        for w in (720, 1100):
            dlg.resize(w, 560)
            dlg.show()
            app.processEvents()
            assert goto_btn.isVisible()

        # 点击「前往总体设置…」：先保存本宠设置 → 写 handoff → 关闭窗口
        goto_btn.click()
        app.processEvents()
    finally:
        try:
            if dlg.isVisible():
                dlg.close()
                app.processEvents()
        except RuntimeError:
            pass

    p00 = pet_profiles.read_slot_profile(config_dir, "0-0")
    assert p00.data["agent_source"] == "agy"
    assert p00.data["drop_gravity"] is False
    # 不影响主槽 slot-0（保持默认 auto，未被改为 agy）
    assert pet_profiles.read_slot_profile(config_dir, 0).data.get("agent_source", "auto") == "auto"

    handoff = settings_targets.consume_settings_handoff(config_dir)
    assert handoff is not None
    assert handoff["scope"] == "tray"

    pending = cmd.read_pending_command(config_dir)
    assert pending is not None
    assert pending["command"] == cmd.CMD_APPLY_PET_SETTINGS
    assert "0-0" in (pending.get("targets") or ())


def test_pet_focused_close_skips_globals_autostart_and_saves_pet_config_quietly(
    tmp_path: Path, monkeypatch
):
    """回归：本宠聚焦模式点 × 关窗不得读写全局开机自启，更不许误弹错误框。

    本宠聚焦模式未挂载 autostart 行，旧页 deleteLater 后 ``autostart_check`` 的 C++ 对象
    已销毁；落盘成功后关闭闸门调用 ``_apply_autostart`` 去读它会抛 RuntimeError，被闸门
    兜成「开机自启设置失败」弹窗。守卫后应跳过自启、返回 CLOSE_SAVED、零弹窗、本宠改动落盘。
    """
    import pet.modern_settings_dialog as settings_mod
    from pet import settings_close_flow

    app = _qapp()
    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)
    config_dir = _seed_profiles(tmp_path)

    popups: list[str] = []

    class _RecordingMessageBox:
        class Icon:
            Warning = 0

        class ButtonRole:
            AcceptRole = 0
            DestructiveRole = 1

        def __init__(self, *args, **kwargs):
            popups.append("ctor")

        def setIcon(self, *args, **kwargs):
            pass

        def setWindowTitle(self, *args, **kwargs):
            pass

        def setText(self, *args, **kwargs):
            pass

        def setInformativeText(self, *args, **kwargs):
            pass

        def addButton(self, *args, **kwargs):
            return object()

        def setDefaultButton(self, *args, **kwargs):
            pass

        def setEscapeButton(self, *args, **kwargs):
            pass

        def exec(self):
            popups.append("exec")
            return 0

        def clickedButton(self):
            return None

        def deleteLater(self):
            pass

        @staticmethod
        def warning(*args, **kwargs):
            popups.append("warning")

    monkeypatch.setattr(settings_close_flow, "QMessageBox", _RecordingMessageBox)
    monkeypatch.setattr(settings_mod, "QMessageBox", _RecordingMessageBox)
    set_enabled_calls: list[bool] = []
    monkeypatch.setattr(
        settings_mod.autostart_mod,
        "set_enabled",
        lambda enabled: set_enabled_calls.append(enabled) or True,
    )

    from PySide6.QtCore import QCoreApplication, QEvent

    dlg = settings_mod.ModernSettingsDialog(
        _slot_cfg(tmp_path, "0-0"), include_ai=True, settings_scope="pet"
    )
    try:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
        with pytest.raises(RuntimeError):
            dlg.autostart_check.isChecked()  # 未挂载页的自启开关已被 deleteLater 真正销毁

        dlg.agent_source_select.setCurrentData("agy")
        dlg.drop_gravity_check.setChecked(False)

        assert settings_close_flow.save_before_close(dlg) == settings_close_flow.CLOSE_SAVED
        assert popups == [], f"本宠关窗不应弹出任何错误/警告框：{popups}"
        assert set_enabled_calls == [], "本宠聚焦模式关窗不得读写全局开机自启"
    finally:
        dlg.close()
        app.processEvents()

    p00 = pet_profiles.read_slot_profile(config_dir, "0-0")
    assert p00.data["agent_source"] == "agy"
    assert p00.data["drop_gravity"] is False
