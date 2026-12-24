# -*- coding: utf-8 -*-
"""托盘总体设置（Wave C 方案 1）：作用域徽章 + 统一作用对象选择器控制器。

把托盘总体设置里的双作用域编排从 ``modern_settings_dialog.py`` 外移到独立模块，
既守住上帝对话框的行数预算（2722 行），又让 4+1 类双作用域板块共享同一套对象
切换与落盘语义：

1. 动作与拖拽（``drag_physics`` / ``drop_gravity`` / ``throw_strength``）
2. 碰撞开关与音效（``collision_enabled`` / ``collision_sound_enabled`` / ``collision_sound_volume``）
3. 点击与音效（``click_sound_*`` / ``click_show_balance`` / ``click_show_self_talk`` / ``self_talk_speak_enabled``）
4. 自言自语整页（开关 / 气泡方案 / 时长 / 间隔 / 配图大小与概率 / 气泡字号 / 候选内容 / 图片目录）
5. AI 场景扮演（``roleplay_enabled`` / ``roleplay_scene`` / ``roleplay_cast``）

核心契约：
- 托盘总体设置绝不偷偷把 ``slot-0`` 当成隐藏写入目标；
- 默认选中 ``default``（写入 ``config.json`` 全体默认模板）；
- 可切换为 ``sync_all``（默认 + 一键同步全部活跃主/子槽）、具体活宠 ``slot:<token>``
  或按角色预设 ``character:<cid>``；
- 保存时把全部受影响的 ``SlotId`` 通过 ``CMD_APPLY_PET_SETTINGS`` 通知主进程热重载。
"""
from __future__ import annotations

import logging
from typing import Any

from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import catalog
from . import feature_activation as _fa
from . import overlay_settings_command as _cmd
from . import self_talk as _self_talk
from . import settings_targets as _targets
from .settings_scope_bar import ScopeBadge, TargetSelectorBar
from .settings_slot_config import global_config_of
from .settings_widgets import CollapsibleGroup, SettingsSection, SettingsTabContainer

logger = logging.getLogger(__name__)

#: 托盘总体设置各分组的作用域徽章语义映射（标题 → program / all_pets / per_target）。
SECTION_SCOPE_BADGES: dict[str, str] = {
    # 程序全局
    "应用启动": "program",
    "窗口与系统": "program",
    "直播捕获（高级）": "program",
    "启动项（高级）": "program",
    "多宠召唤": "program",
    "输入": "program",
    "内容与布局": "program",
    "已配置应用": "program",
    "菜单外观": "program",
    "高级配色": "program",
    "彩蛋入口": "program",
    "桌面胶囊（灵动岛）": "program",
    "网络延迟检测（高级）": "program",
    "快捷键": "program",
    "系统通知": "program",
    "对话窗口": "program",
    "更新": "program",
    # 全体角色
    "音乐关联": "all_pets",
    "音乐播放器（高级）": "all_pets",
    "播放器路径与标题（高级）": "all_pets",
    "动画与移动": "all_pets",
    "随机动画概率": "all_pets",
    "碰撞互动概率": "all_pets",
    "全体碰撞物理与互动概率": "all_pets",
    "碰撞参数（高级）": "all_pets",
    "全体碰撞物理（高级）": "all_pets",
    "边缘探头": "all_pets",
    "天气": "all_pets",
    "抽签": "all_pets",
    "API 列表": "all_pets",
    "模型与连接": "all_pets",
    "深度思考与联网": "all_pets",
    "助手回复朗读": "all_pets",
    "视觉能力": "all_pets",
    "生成参数（高级）": "all_pets",
    "记忆": "all_pets",
    "余额与服务状态": "all_pets",
    "待办提醒": "all_pets",
    "免打扰": "all_pets",
    "主动识屏": "all_pets",
    "消费统计": "all_pets",
    "Agent 联动音效": "all_pets",
    "表达风格与事件气泡": "all_pets",
    "语音报时": "all_pets",
    "节日提醒": "all_pets",
    "文件识别": "all_pets",
    "角色与素材": "all_pets",
    # 按所选对象（双作用域）
    "显示": "per_target",
    "拖拽与弹射": "per_target",
    "拖拽与下落": "per_target",
    "多开碰撞": "per_target",
    "碰撞开关与音效": "per_target",
    "点击反馈": "per_target",
    "自言自语": "per_target",
    "场景扮演": "per_target",
}

#: 由统一作用对象选择器接管的每宠键集合（与 ``pet_profiles.PER_PET_SETTING_KEYS`` 对齐）。
MANAGED_PER_PET_KEYS: tuple[str, ...] = (
    "scale",
    "playback_speed",
    "bubble_text_scale",
    "drag_physics",
    "drop_gravity",
    "throw_strength",
    "collision_enabled",
    "collision_sound_enabled",
    "collision_sound_volume",
    "click_sound_enabled",
    "click_sound_pack",
    "click_sound_volume",
    "click_show_balance",
    "click_show_self_talk",
    "self_talk_speak_enabled",
    "self_talk_enabled",
    "self_talk_bubble_style",
    "self_talk_duration_seconds",
    "self_talk_min_interval",
    "self_talk_max_interval",
    "self_talk_image_scale",
    "self_talk_image_chance",
    "self_talk_texts",
    "self_talk_image_dir",
    "roleplay_enabled",
    "roleplay_scene",
    "roleplay_cast",
)

#: 仅当用户在托盘自言自语里经由目标选择器（而非角色下拉框）编辑时覆盖文本与图库。
_SELF_TALK_CONTENT_KEYS = ("self_talk_texts", "self_talk_image_dir")


def _section_title_text(section: QWidget) -> str:
    toggle = getattr(section, "toggle", None)
    if toggle is not None:
        return str(toggle.text() or "").strip()
    label = section.findChild(QLabel, "sectionTitle")
    return str(label.text() or "").strip() if label is not None else ""


def _badge_kind_for_title(title: str) -> str:
    if not title:
        return ""
    if title in SECTION_SCOPE_BADGES:
        return SECTION_SCOPE_BADGES[title]
    if "音乐" in title or "播放器" in title:
        return "all_pets"
    if "碰撞" in title and ("物理" in title or "概率" in title):
        return "all_pets"
    if "碰撞" in title:
        return "per_target"
    if "节日" in title or "语音" in title:
        return "all_pets"
    return "program"


def attach_scope_badges(dialog) -> int:
    """在托盘总体设置窗口中为所有分组头部标注作用域徽章（幂等）。"""
    if getattr(dialog, "_is_pet_focused_mode", False):
        return 0
    attached = 0
    for index in range(dialog.pages.count()):
        page = dialog.pages.widget(index)
        if page is None:
            continue
        sections = list(page.findChildren(SettingsSection)) + list(
            page.findChildren(CollapsibleGroup)
        )
        for section in sections:
            if section.findChild(ScopeBadge) is not None:
                continue
            title = _section_title_text(section)
            kind = _badge_kind_for_title(title)
            if not kind:
                continue
            layout = section.layout()
            if not isinstance(layout, QVBoxLayout) or layout.count() == 0:
                continue
            header_widget = layout.itemAt(0).widget()
            if header_widget is None:
                continue
            layout.removeWidget(header_widget)
            hbox = QHBoxLayout()
            hbox.setContentsMargins(0, 0, 0, 0)
            hbox.setSpacing(8)
            hbox.addWidget(header_widget)
            badge = ScopeBadge(kind, section)
            hbox.addWidget(badge)
            hbox.addStretch(1)
            layout.insertLayout(0, hbox)
            attached += 1
    return attached


def _set_combo_value(combo, value) -> None:
    if combo is None:
        return
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        fval = float(value)
        for idx in range(combo.count()):
            item = combo.itemData(idx)
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                if abs(float(item) - fval) < 1e-4:
                    combo.setCurrentIndex(idx)
                    return
    setter = getattr(combo, "setCurrentData", None)
    if callable(setter):
        setter(value)
        return
    for idx in range(combo.count()):
        if combo.itemData(idx) == value:
            combo.setCurrentIndex(idx)
            return


def _set_scale_combo(combo, scale_value: float) -> None:
    if combo is None:
        return
    fval = float(scale_value)
    for idx in range(combo.count()):
        item = combo.itemData(idx)
        if isinstance(item, (int, float)) and abs(float(item) - fval) < 1e-4:
            combo.setCurrentIndex(idx)
            return
    combo.addItem(f"{int(round(catalog.CANVAS_W * fval))} px", fval)
    combo.setCurrentIndex(combo.count() - 1)


def _set_speed_combo(combo, speed_value: float) -> None:
    if combo is None:
        return
    fval = float(speed_value)
    for idx in range(combo.count()):
        item = combo.itemData(idx)
        if isinstance(item, (int, float)) and abs(float(item) - fval) < 1e-4:
            combo.setCurrentIndex(idx)
            return
    combo.addItem(f"{fval:g}x", fval)
    combo.setCurrentIndex(combo.count() - 1)


def _collect_dialog_per_pet_values(dialog) -> dict[str, Any]:
    """从当前设置窗控件收集由统一对象选择器管理的全部每宠键。"""
    minimum = min(dialog.min_spin.value(), dialog.max_spin.value())
    maximum = max(dialog.min_spin.value(), dialog.max_spin.value())
    values: dict[str, Any] = {
        "scale": float(dialog.scale_combo.currentData()),
        "playback_speed": float(dialog.speed_select.currentData()),
        "bubble_text_scale": int(dialog.bubble_text_scale_spin.value()),
        "drag_physics": bool(dialog.drag_physics_check.isChecked()),
        "drop_gravity": bool(dialog.drop_gravity_check.isChecked()),
        "throw_strength": str(dialog.throw_strength_select.currentData() or "standard"),
        "collision_enabled": bool(dialog.collision_enabled_check.isChecked()),
        "collision_sound_enabled": bool(dialog.collision_sound_check.isChecked()),
        "collision_sound_volume": float(dialog.collision_sound_volume_spin.value()) / 100.0,
        "click_sound_enabled": bool(dialog.click_sound_check.isChecked()),
        "click_sound_pack": dialog.click_sound_picker.value(),
        "click_sound_volume": float(dialog.click_sound_volume_spin.value()) / 100.0,
        "click_show_self_talk": bool(dialog.click_self_talk_check.isChecked()),
        "self_talk_enabled": bool(dialog.self_talk_check.isChecked()),
        "self_talk_bubble_style": dialog.bubble_style_select.currentData(),
        "self_talk_duration_seconds": float(dialog.self_talk_duration_spin.value()),
        "self_talk_min_interval": float(minimum),
        "self_talk_max_interval": float(maximum),
        "self_talk_image_scale": int(dialog.self_talk_image_scale_spin.value()),
        "self_talk_image_chance": int(dialog.self_talk_image_chance_spin.value()),
        "self_talk_texts": _self_talk.clean_texts(
            dialog.texts_edit.toPlainText().splitlines()
        ),
        "self_talk_image_dir": _self_talk.normalize_image_dir(
            dialog.self_talk_image_dir_picker.text()
        ),
    }
    if getattr(dialog, "click_balance_check", None) is not None and _fa.is_active("dynamic_island"):
        values["click_show_balance"] = bool(dialog.click_balance_check.isChecked())
    if _fa.is_active("voice") and getattr(dialog, "click_self_talk_speak_check", None) is not None:
        values["self_talk_speak_enabled"] = bool(dialog.click_self_talk_speak_check.isChecked())
    if getattr(dialog, "ai_page", None) is not None:
        collector = getattr(dialog.ai_page, "collect_roleplay_values", None)
        if callable(collector):
            values.update(collector())
    return values


def _apply_values_to_dialog(dialog, values: dict[str, Any], *, include_self_talk_content: bool) -> None:
    """把某目标的每宠配置回填到设置窗控件（静默回填，不误触发脏状态）。"""
    _set_scale_combo(dialog.scale_combo, float(values.get("scale", catalog.DEFAULT_SCALE)))
    _set_speed_combo(dialog.speed_select, float(values.get("playback_speed", 1.0)))
    dialog.bubble_text_scale_spin.setValue(int(values.get("bubble_text_scale", 100)))
    dialog.drag_physics_check.setChecked(bool(values.get("drag_physics", False)))
    dialog.drop_gravity_check.setChecked(bool(values.get("drop_gravity", True)))
    _set_combo_value(
        dialog.throw_strength_select,
        str(values.get("throw_strength", "standard") or "standard"),
    )
    dialog.collision_enabled_check.setChecked(bool(values.get("collision_enabled", True)))
    dialog.collision_sound_check.setChecked(bool(values.get("collision_sound_enabled", True)))
    dialog.collision_sound_volume_spin.setValue(
        int(round(float(values.get("collision_sound_volume", 0.70)) * 100))
    )
    dialog.click_sound_check.setChecked(bool(values.get("click_sound_enabled", True)))
    raw_pack = values.get("click_sound_pack")
    dialog.click_sound_picker.set_pack(raw_pack if isinstance(raw_pack, dict) else {})
    dialog.click_sound_volume_spin.setValue(
        int(round(float(values.get("click_sound_volume", 0.8)) * 100))
    )
    if getattr(dialog, "click_balance_check", None) is not None and "click_show_balance" in values:
        dialog.click_balance_check.setChecked(bool(values.get("click_show_balance", False)))
    dialog.click_self_talk_check.setChecked(bool(values.get("click_show_self_talk", True)))
    if (
        getattr(dialog, "click_self_talk_speak_check", None) is not None
        and "self_talk_speak_enabled" in values
    ):
        dialog.click_self_talk_speak_check.setChecked(
            bool(values.get("self_talk_speak_enabled", False))
        )
    dialog.self_talk_check.setChecked(bool(values.get("self_talk_enabled", True)))
    _set_combo_value(dialog.bubble_style_select, values.get("self_talk_bubble_style"))
    dialog.self_talk_duration_spin.setValue(float(values.get("self_talk_duration_seconds", 4.0)))
    dialog.min_spin.setValue(float(values.get("self_talk_min_interval", 25.0)))
    dialog.max_spin.setValue(float(values.get("self_talk_max_interval", 60.0)))
    dialog.self_talk_image_scale_spin.setValue(int(values.get("self_talk_image_scale", 100)))
    dialog.self_talk_image_chance_spin.setValue(int(values.get("self_talk_image_chance", 30)))
    if include_self_talk_content:
        dialog._tray_self_talk_loading = True
        try:
            texts = values.get("self_talk_texts")
            if isinstance(texts, list):
                dialog.texts_edit.setPlainText("\n".join(str(x) for x in texts))
            img_dir = values.get("self_talk_image_dir")
            if isinstance(img_dir, str):
                dialog.self_talk_image_dir_picker.setText(img_dir)
        finally:
            dialog._tray_self_talk_loading = False
    if getattr(dialog, "ai_page", None) is not None:
        loader = getattr(dialog.ai_page, "load_roleplay_values", None)
        if callable(loader):
            loader(
                {
                    "roleplay_enabled": values.get("roleplay_enabled", False),
                    "roleplay_scene": values.get("roleplay_scene", ""),
                    "roleplay_cast": values.get("roleplay_cast", ""),
                }
            )


class TrayTargetController:
    """托盘总体设置的统一作用对象选择器控制器（多板块同步 + 草稿隔离 + 精准热重载）。"""

    def __init__(self, dialog, *, explicit_tray: bool) -> None:
        self.dialog = dialog
        self.explicit_tray = bool(explicit_tray)
        self.main_config = global_config_of(dialog.config)
        self.config_dir = self.main_config.dir
        self.targets: list[_targets.SettingsTarget] = _targets.enumerate_settings_targets(
            self.config_dir
        )
        self._by_id: dict[str, _targets.SettingsTarget] = {
            t.target_id: t for t in self.targets
        }
        self.current_target_id: str = _targets.TARGET_DEFAULT
        self._bars: list[TargetSelectorBar] = []
        self._baselines: dict[str, dict[str, Any]] = {}
        self._drafts: dict[str, dict[str, Any]] = {}
        self._dirty_targets: set[str] = set()
        self._switching = False
        self._user_switched = False

    def target_items(self) -> list[tuple[str, str, str]]:
        return [(t.target_id, t.label, t.detail) for t in self.targets]

    def current_target(self) -> _targets.SettingsTarget:
        return self._by_id.get(self.current_target_id, self.targets[0])

    def create_bar(self, parent: QWidget | None = None) -> TargetSelectorBar:
        bar = TargetSelectorBar(parent)
        bar.set_targets(self.target_items(), current_id=self.current_target_id)
        bar.target_changed.connect(self._on_bar_target_changed)
        self._bars.append(bar)
        return bar

    def bars(self) -> list[TargetSelectorBar]:
        return list(self._bars)

    def _read_target_values(self, target_id: str) -> dict[str, Any]:
        target = self._by_id.get(target_id)
        if target is None:
            return {}
        return _targets.read_target_per_pet_values(
            self.config_dir, self.main_config, target, MANAGED_PER_PET_KEYS
        )

    def initialize_from_current_target(self) -> None:
        """在显式托盘总体设置模式下，按默认目标回填双作用域控件（绝不读 slot-0）。"""
        if not self.explicit_tray:
            baseline = _collect_dialog_per_pet_values(self.dialog)
            self._baselines[self.current_target_id] = dict(baseline)
            return
        values = self._read_target_values(self.current_target_id)
        self._switching = True
        try:
            # 保留自言自语角色预设下拉框自己的首屏内容（兼容 test_self_talk_scope_and_persistence）
            _apply_values_to_dialog(self.dialog, values, include_self_talk_content=False)
        finally:
            self._switching = False
        self._baselines[self.current_target_id] = _collect_dialog_per_pet_values(self.dialog)

    def _capture_current_draft(self) -> None:
        current = _collect_dialog_per_pet_values(self.dialog)
        self._drafts[self.current_target_id] = current
        baseline = self._baselines.get(self.current_target_id)
        if baseline is None or current != baseline:
            self._dirty_targets.add(self.current_target_id)

    def _on_bar_target_changed(self, target_id: str) -> None:
        if self._switching:
            return
        self.select_target(target_id)

    def select_target(self, target_id: str) -> bool:
        if target_id not in self._by_id:
            return False
        if target_id == self.current_target_id:
            return True
        self._capture_current_draft()
        self._user_switched = True
        self._switching = True
        try:
            self.current_target_id = target_id
            for bar in self._bars:
                bar.set_current_target_id(target_id, emit=False)
            if target_id in self._drafts:
                values = dict(self._drafts[target_id])
            else:
                values = self._read_target_values(target_id)
                self._baselines[target_id] = dict(values)
            target = self._by_id[target_id]
            include_content = target.kind in (_targets.TARGET_SLOT, _targets.TARGET_CHARACTER)
            _apply_values_to_dialog(
                self.dialog, values, include_self_talk_content=include_content
            )
            if target_id not in self._drafts:
                self._baselines[target_id] = _collect_dialog_per_pet_values(self.dialog)
        finally:
            self._switching = False
        return True

    def should_route_per_pet_writes(self) -> bool:
        """显式托盘总体设置或用户主动切换过目标时，每宠键改由本控制器定向落盘。"""
        return self.explicit_tray or self._user_switched

    def _filtered_values_for_write(
        self, target: _targets.SettingsTarget, values: dict[str, Any]
    ) -> dict[str, Any]:
        out = dict(values)
        # 若用户通过角色下拉框（selfTalkCharacterSelect）改动了全局按角色自言自语，
        # 不让 default/sync_all 覆盖掉角色下拉框的结果。
        tray_dirty = getattr(self.dialog, "_tray_self_talk_dirty", None)
        if target.kind in (_targets.TARGET_DEFAULT, _targets.TARGET_SYNC_ALL):
            if tray_dirty:
                for key in _SELF_TALK_CONTENT_KEYS:
                    out.pop(key, None)
        if not _fa.is_active("dynamic_island"):
            out.pop("click_show_balance", None)
        if not _fa.is_active("voice"):
            out.pop("self_talk_speak_enabled", None)
        if getattr(self.dialog, "ai_page", None) is None:
            for key in ("roleplay_enabled", "roleplay_scene", "roleplay_cast"):
                out.pop(key, None)
        return out

    def apply_on_save(self) -> list:
        """按已编辑的作用对象写盘，并向主进程发出 ``CMD_APPLY_PET_SETTINGS`` 热重载。"""
        self._capture_current_draft()
        affected: list = []
        seen: set = set()
        targets_to_apply = list(self._dirty_targets)
        # 即使当前目标没有对比出差异，若用户显式选了 sync_all 也允许一次性同步全部活跃桌宠
        if (
            self.current_target_id == _targets.TARGET_SYNC_ALL
            and self.current_target_id not in targets_to_apply
        ):
            targets_to_apply.append(self.current_target_id)
        for tid in targets_to_apply:
            target = self._by_id.get(tid)
            if target is None:
                continue
            values = self._drafts.get(tid)
            if values is None:
                continue
            filtered = self._filtered_values_for_write(target, values)
            try:
                slots = _targets.apply_target_per_pet_values(
                    self.config_dir, self.main_config, target, filtered
                )
            except Exception:
                logger.exception("托盘总体设置：写入目标 %s 失败", tid)
                continue
            for sid in slots:
                if sid not in seen:
                    seen.add(sid)
                    affected.append(sid)
        if affected:
            try:
                _cmd.write_command(
                    self.config_dir, _cmd.CMD_APPLY_PET_SETTINGS, targets=affected
                )
            except Exception:
                logger.exception("托盘总体设置：发出热重载指令失败")
        return affected


def snapshot_main_per_pet(dialog) -> dict[str, Any] | None:
    """保存前快照主配置里由对象选择器接管的每宠键（用于避免把当前所选槽的值污染进 config.json）。"""
    controller = getattr(dialog, "_tray_targets", None)
    if controller is None or not controller.should_route_per_pet_writes():
        return None
    main_data = getattr(controller.main_config, "data", None)
    if not isinstance(main_data, dict):
        return {}
    return {k: main_data[k] for k in MANAGED_PER_PET_KEYS if k in main_data}


def commit_tray_targets(dialog, snapshot: dict[str, Any] | None) -> list:
    """恢复被临时写过的每宠默认键，再按已编辑的目标精准写盘并通知主进程热重载。"""
    controller = getattr(dialog, "_tray_targets", None)
    if controller is None or not controller.should_route_per_pet_writes():
        return []
    if snapshot is not None:
        main_data = getattr(controller.main_config, "data", None)
        if isinstance(main_data, dict):
            for key in MANAGED_PER_PET_KEYS:
                if key in snapshot:
                    main_data[key] = snapshot[key]
                else:
                    main_data.pop(key, None)
    return controller.apply_on_save()


def sync_dialog_per_pet_keys_for_save(dialog) -> bool:
    """托盘总体设置保存前分流：返回 True 表示每宠键已由对象选择器接管，跳过对 self.config 的默认每宠写回。"""
    controller = getattr(dialog, "_tray_targets", None)
    if controller is None or not controller.should_route_per_pet_writes():
        return False
    controller.apply_on_save()
    return True


def _insert_bar_at_top(container: QWidget | None, bar: TargetSelectorBar) -> bool:
    if container is None:
        return False
    layout = container.layout()
    if layout is None:
        return False
    if isinstance(layout, QVBoxLayout):
        layout.insertWidget(0, bar)
        return True
    return False


def _domain_page_by_label(dialog, label: str) -> QWidget | None:
    for idx in range(dialog.sidebar.count()):
        item = dialog.sidebar.item(idx)
        if item is not None and item.text() == label:
            return dialog.pages.widget(idx)
    return None


def _tab_page_by_key(page: QWidget | None, tab_key: str) -> QWidget | None:
    if page is None:
        return None
    tabs = page.findChild(SettingsTabContainer)
    if tabs is None:
        return None
    keys = getattr(tabs, "_keys", None) or getattr(tabs, "tab_keys", None)
    if isinstance(keys, (list, tuple)) and tab_key in keys:
        return tabs.stack.widget(keys.index(tab_key))
    # 回退：遍历 tabs._buttons 或 stack 顺序
    for idx in range(tabs.stack.count()):
        btn = tabs.buttons[idx] if hasattr(tabs, "buttons") and idx < len(tabs.buttons) else None
        if btn is not None and btn.property("tabKey") == tab_key:
            return tabs.stack.widget(idx)
    return None


def install_tray_targets(dialog, *, explicit_tray: bool) -> TrayTargetController | None:
    """在托盘总体设置窗口中安装作用域徽章与统一对象选择器栏。"""
    if getattr(dialog, "_is_pet_focused_mode", False):
        return None
    if explicit_tray:
        dialog.setWindowTitle("桌宠总体设置")
    attach_scope_badges(dialog)
    controller = TrayTargetController(dialog, explicit_tray=explicit_tray)

    # 1) 桌宠域：显示与音乐 + 动作与碰撞
    pet_page = _domain_page_by_label(dialog, "桌宠")
    for tab_key in ("display_music", "motion_collision"):
        tab_widget = _tab_page_by_key(pet_page, tab_key)
        if tab_widget is not None:
            _insert_bar_at_top(tab_widget, controller.create_bar(tab_widget))

    # 2) 互动域：点击与音效 + 自言自语
    inter_page = _domain_page_by_label(dialog, "互动")
    for tab_key in ("click", "self_talk"):
        tab_widget = _tab_page_by_key(inter_page, tab_key)
        if tab_widget is not None:
            _insert_bar_at_top(tab_widget, controller.create_bar(tab_widget))

    # 3) AI 与对话域：场景扮演卡片顶部
    ai_page = _domain_page_by_label(dialog, "AI 与对话")
    if ai_page is not None:
        for section in ai_page.findChildren(SettingsSection):
            if _section_title_text(section) == "场景扮演":
                layout = section.layout()
                if isinstance(layout, QVBoxLayout):
                    insert_idx = max(0, layout.indexOf(section.card))
                    layout.insertWidget(insert_idx, controller.create_bar(section))
                break

    controller.initialize_from_current_target()
    dialog._tray_targets = controller
    return controller


def _primary_character_display(dialog) -> str:
    cid = str(dialog.config.get("character", "") or catalog.DEFAULT_CHARACTER)
    return catalog.character_display_name(cid)
