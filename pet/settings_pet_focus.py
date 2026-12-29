# -*- coding: utf-8 -*-
"""右键本宠设置（Wave C 方案 1）：精简 3 聚焦标签页 + 侧栏「前往总体设置…」。

当用户从某只桌宠右键打开「设置」（``settings_scope == "pet"``）时：
- 窗口标题明确标示 ``正在设置：<角色显示名>（<slot-N 或 slot-N-M>）``；
- 仅展示 3 个聚焦页，隐藏常规启动、功能模块、菜单编排、灵动岛、天气、抽签、
  语音报时、节日、AI API 列表、角色包下载、更新等全部程序级/全局服务域：
  1. **外观与物理**：大小 / 倍速 / 气泡字号 / 拖拽与下落 / 碰撞开关与音效
  2. **点击与自言自语**：点击反馈与台词绑定 / 自言自语整套参数
  3. **扮演与联动**：AI 场景扮演 / Agent 联动来源（``agent_source``）
- 侧栏保留「保存并退出」「重置本宠设置…」，隐藏「重置全局设置…」，并新增
  快捷入口「前往总体设置…」：先保存当前本宠设置 → 写 ``overlay-settings-request.json``
  交接请求 → 关闭本窗释放 ``settings.lock``，由主进程自动拉起总体设置窗。
"""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from . import catalog
from . import overlay_settings_command as _cmd
from . import settings_close_flow
from . import settings_interaction
from . import settings_pet_controls
from .settings_widgets import ModernSelect, SettingRow, SettingsSection
from .slot_id import parse_slot_id, slot_instance_id

logger = logging.getLogger(__name__)

PET_FOCUS_NAV: tuple[tuple[str, str], ...] = (
    ("外观与物理", "pet"),
    ("点击与自言自语", "interaction"),
    ("扮演与联动", "ai"),
)

AGENT_SOURCE_CHOICES: tuple[tuple[str, str], ...] = (
    ("自动（按角色识别官方工具）", "auto"),
    ("仅监听 DSH（DeepSeek Harness）", "dsh"),
    ("仅监听 AGY（Antigravity）", "agy"),
    ("仅监听 Claude Code", "claude"),
    ("不联动（关闭助手反应）", "none"),
)
_VALID_AGENT_SOURCES = {value for _label, value in AGENT_SOURCE_CHOICES}

_AUTO_TOOL_LABELS: dict[str, str] = {
    "dsh": "DSH · DeepSeek Harness",
    "agy": "AGY · Antigravity",
    "claude": "Claude Code",
}


def auto_agent_source_label(character_id: str) -> str:
    """按当前角色 ID 返回「自动」选项的精确官方工具匹配文案。"""
    from .dual_pet_interaction import resolve_slot_agent_source

    resolved = resolve_slot_agent_source(character_id, "auto")
    tool = _AUTO_TOOL_LABELS.get(resolved)
    if tool:
        return f"自动（当前匹配：{tool}）"
    return "自动（暂无对应官方监听器，跟随已启用助手）"


def resolve_pet_slot_id(dialog):
    """获取当前本宠设置窗口对应的规范 ``SlotId``（默认 0）。"""
    cfg = getattr(dialog, "config", None)
    sid = getattr(cfg, "_slot_id", None)
    if sid is not None:
        parsed = parse_slot_id(sid)
        if parsed is not None:
            return parsed
    inst = getattr(cfg, "instance_id", "") if cfg is not None else ""
    parsed = parse_slot_id(inst)
    return 0 if parsed is None else parsed


def pet_window_title(dialog) -> str:
    """本宠设置窗口标题：``正在设置：<角色显示名>（<slot-N 或 slot-N-M>）``。"""
    cfg = getattr(dialog, "config", None)
    cid = str(
        (cfg.get("character", catalog.DEFAULT_CHARACTER) if cfg is not None else "")
        or catalog.DEFAULT_CHARACTER
    ).strip()
    display_name = (catalog.character_display_name(cid) or cid).strip()
    sid = resolve_pet_slot_id(dialog)
    return f"正在设置：{display_name}（{slot_instance_id(sid)}）"


def create_agent_source_control(dialog) -> ModernSelect:
    """构造并初始化单宠 ``agent_source`` 下拉控件（幂等）。"""
    existing = getattr(dialog, "agent_source_select", None)
    if existing is not None:
        return existing
    select = ModernSelect(dialog, width=260)
    select.setObjectName("agentSourceSelect")
    select.setAccessibleName("监听的编程助手")
    cid = str(
        dialog.config.get("character", catalog.DEFAULT_CHARACTER)
        or catalog.DEFAULT_CHARACTER
    ).strip()
    select.addItem(auto_agent_source_label(cid), "auto")
    for label, value in AGENT_SOURCE_CHOICES[1:]:
        select.addItem(label, value)
    raw = str(dialog.config.get("agent_source", "auto") or "auto").strip().lower()
    select.setCurrentData(raw if raw in _VALID_AGENT_SOURCES else "auto")
    dialog.agent_source_select = select
    return select


def build_agent_source_row(dialog) -> SettingRow:
    """返回「监听的编程助手」设置行（``settingRow_agent_source``）。"""
    select = create_agent_source_control(dialog)
    return SettingRow(
        "agent_source",
        "监听的编程助手",
        "决定这只桌宠在哪个编程助手干活、完成或报错时做出联动反应："
        "选「自动」会按角色识别对应官方工具；多宠同屏时也可手动指定。",
        select,
    )


def save_agent_source(dialog) -> None:
    """把单宠 ``agent_source`` 控件值写回当前槽配置面。"""
    select = getattr(dialog, "agent_source_select", None)
    if select is None:
        return
    value = str(select.currentData() or "auto").strip().lower()
    if value not in _VALID_AGENT_SOURCES:
        value = "auto"
    dialog.config.set("agent_source", value)


def notify_pet_slot_applied(dialog) -> None:
    """单宠保存后发一条精确指向当前槽的 ``CMD_APPLY_PET_SETTINGS`` 热重载指令。"""
    cfg = getattr(dialog, "config", None)
    config_dir = getattr(cfg, "dir", None)
    if config_dir is None:
        return
    sid = resolve_pet_slot_id(dialog)
    try:
        _cmd.write_command(config_dir, _cmd.CMD_APPLY_PET_SETTINGS, targets=[sid])
    except Exception:
        logger.debug("本宠设置：写热重载指令失败", exc_info=True)


def write_pet_focused_config(dialog) -> bool:
    """单宠 3 聚焦页专用落盘：仅写回本宠所属键，绝不触碰未挂载的全局服务控件。"""
    from . import feature_activation as _fa
    from . import settings_default_marks
    from .click_sound import warm_click_sound_effects

    dialog._write_failure = None
    dialog.config.reload()
    minimum = min(dialog.min_spin.value(), dialog.max_spin.value())
    maximum = max(dialog.min_spin.value(), dialog.max_spin.value())
    dialog.config.set("scale", float(dialog.scale_combo.currentData()))
    dialog.config.set("playback_speed", float(dialog.speed_select.currentData()))
    dialog.config.set("bubble_text_scale", int(dialog.bubble_text_scale_spin.value()))
    dialog.config.set("drag_physics", dialog.drag_physics_check.isChecked())
    dialog.config.set("drop_gravity", dialog.drop_gravity_check.isChecked())
    dialog.config.set(
        "throw_strength", str(dialog.throw_strength_select.currentData() or "standard")
    )
    dialog.config.set("collision_enabled", dialog.collision_enabled_check.isChecked())
    dialog.config.set("collision_sound_enabled", dialog.collision_sound_check.isChecked())
    dialog.config.set(
        "collision_sound_volume", float(dialog.collision_sound_volume_spin.value()) / 100.0
    )
    click_sound_enabled = dialog.click_sound_check.isChecked()
    click_sound_pack = dialog.click_sound_picker.value()
    click_sound_volume = float(dialog.click_sound_volume_spin.value()) / 100.0
    click_pack_changed = dialog.config.get("click_sound_pack") != click_sound_pack
    click_enabled_changed = dialog.config.get("click_sound_enabled") != click_sound_enabled
    dialog.config.set("click_sound_enabled", click_sound_enabled)
    dialog.config.set("click_sound_pack", click_sound_pack)
    dialog.config.set("click_sound_volume", click_sound_volume)
    if click_sound_enabled and (click_enabled_changed or click_pack_changed):
        warm_click_sound_effects(click_sound_pack, data_dir=dialog.config.dir)
    if getattr(dialog, "click_balance_check", None) is not None and _fa.is_active("dynamic_island"):
        dialog.config.set("click_show_balance", dialog.click_balance_check.isChecked())
    dialog.config.set("click_show_self_talk", dialog.click_self_talk_check.isChecked())
    if _fa.is_active("voice") and getattr(dialog, "click_self_talk_speak_check", None) is not None:
        dialog.config.set("self_talk_speak_enabled", dialog.click_self_talk_speak_check.isChecked())
    dialog.config.set("self_talk_enabled", dialog.self_talk_check.isChecked())
    dialog.config.set("self_talk_bubble_style", dialog.bubble_style_select.currentData())
    dialog.config.set("self_talk_min_interval", minimum)
    dialog.config.set("self_talk_max_interval", maximum)
    dialog.config.set("self_talk_duration_seconds", dialog.self_talk_duration_spin.value())
    settings_pet_controls.save_self_talk_settings(dialog)
    dialog.config.set("self_talk_image_scale", int(dialog.self_talk_image_scale_spin.value()))
    dialog.config.set("self_talk_image_chance", int(dialog.self_talk_image_chance_spin.value()))
    if getattr(dialog, "ai_page", None) is not None:
        collector = getattr(dialog.ai_page, "collect_roleplay_values", None)
        if callable(collector):
            for key, value in collector().items():
                dialog.config.set(key, value)
    save_agent_source(dialog)
    if dialog.config.instance_id:
        dialog.config.set("user_customized", True)
    ok = dialog.config.save()
    if not ok:
        dialog._write_failure = settings_close_flow.failure_of(dialog)
    else:
        notify_pet_slot_applied(dialog)
    settings_default_marks.refresh(dialog)
    return ok


def open_tray_settings(dialog) -> bool:
    """「前往总体设置…」：先保存当前本宠设置 → 写交接请求 → 关闭本窗释放锁。"""
    decision = settings_close_flow.go_to_general_settings(dialog, scope="tray")
    if decision == settings_close_flow.CLOSE_KEEP_EDITING:
        return False
    callback = getattr(dialog, "_on_open_tray_settings", None)
    dialog.accept()
    if callable(callback):
        try:
            callback()
        except Exception:
            logger.exception("本宠设置：进程内切换到总体设置回调失败")
    return True


def install_pet_sidebar_controls(dialog, sidebar_layout) -> QPushButton | None:
    """调整单宠聚焦模式的侧栏：保留重置本宠、隐藏重置全局、增加「前往总体设置…」。"""
    if not getattr(dialog, "_is_pet_focused_mode", False):
        return None
    reset_global = getattr(dialog, "reset_global_defaults_btn", None)
    if reset_global is not None:
        reset_global.setVisible(False)
    existing = getattr(dialog, "open_tray_settings_button", None)
    if existing is not None:
        return existing
    btn = QPushButton("前往总体设置…", dialog)
    btn.setObjectName("openTraySettingsBtn")
    btn.setProperty("secondaryButton", True)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.setAccessibleName("前往总体设置")
    btn.setToolTip("保存本宠设置并打开桌宠总体设置（管理全局服务、功能模块与全体角色）")
    btn.clicked.connect(lambda: open_tray_settings(dialog))
    # 放在版本页脚之前，紧跟重置本宠按钮
    insert_at = max(0, sidebar_layout.count() - 1)
    sidebar_layout.insertWidget(insert_at, btn)
    dialog.open_tray_settings_button = btn
    return btn


def build_pet_focused_navigation(dialog, *, claim, page_content, old_pages=None) -> None:
    """为右键本宠设置装配精简 3 聚焦标签页（彻底隐藏程序级/全局服务域）。"""
    dialog.setWindowTitle(pet_window_title(dialog))

    # 1) 外观与物理
    appearance_physics = page_content(
        [
            ("外观", claim("scale", "playback_speed", "bubble_text_scale")),
            ("拖拽与下落", claim("drag_physics", "drop_gravity", "throw_strength")),
            (
                "碰撞开关与音效",
                claim("collision_enabled", "collision_sound_enabled", "collision_sound_volume"),
            ),
        ]
    )

    # 2) 点击与自言自语
    click_self_talk = QWidget(dialog)
    cst_layout = QVBoxLayout(click_self_talk)
    cst_layout.setContentsMargins(0, 0, 0, 0)
    cst_layout.setSpacing(18)
    cst_layout.addWidget(
        settings_pet_controls.build_self_talk_preset_banner(dialog, click_self_talk)
    )
    click_rows = settings_interaction.build_pet_click_rows(dialog)
    if click_rows:
        cst_layout.addWidget(SettingsSection("点击反馈", click_rows, click_self_talk))
    self_talk_rows = settings_interaction.build_self_talk_rows(dialog)
    if self_talk_rows:
        cst_layout.addWidget(SettingsSection("自言自语", self_talk_rows, click_self_talk))
    cst_layout.addStretch(1)

    # 3) 扮演与联动
    roleplay_rows: list[SettingRow] = []
    if getattr(dialog, "ai_page", None) is not None:
        getter = getattr(dialog.ai_page, "roleplay_rows", None)
        if callable(getter):
            roleplay_rows = list(getter())
        else:
            roleplay_rows = claim("roleplay_enabled", "roleplay_scene")
    roleplay_and_link = page_content(
        [
            *([("场景扮演", roleplay_rows)] if roleplay_rows else []),
            ("编程助手联动", [build_agent_source_row(dialog)]),
        ]
    )

    while dialog.pages.count():
        dialog.pages.removeWidget(dialog.pages.widget(0))
    dialog.sidebar.clear()

    domain_map = {
        "外观与物理": appearance_physics,
        "点击与自言自语": click_self_talk,
        "扮演与联动": roleplay_and_link,
    }
    for label, icon in PET_FOCUS_NAV:
        dialog._add_page(label, icon, dialog._page_shell(label, domain_map[label]))

    if isinstance(old_pages, dict):
        for page in old_pages.values():
            page.deleteLater()
    from . import settings_page_guide
    from .settings_about import AuthorRow

    live_pages = [dialog.pages.widget(i) for i in range(dialog.pages.count())]
    dialog._search_rows = [
        row for row in dialog.findChildren(SettingRow) + dialog.findChildren(AuthorRow)
        if any(page.isAncestorOf(row) for page in live_pages)
    ]
    nav_host = dialog.sidebar
    while nav_host.parentWidget() is not None and nav_host.parentWidget() is not dialog:
        nav_host = nav_host.parentWidget()
    chrome = {nav_host, dialog.pages}
    for w in dialog.findChildren(QWidget):
        if w in chrome or w.parentWidget() is not dialog:
            continue
        if not any(page.isAncestorOf(w) for page in live_pages):
            w.setVisible(False)
    settings_page_guide.install(dialog)
