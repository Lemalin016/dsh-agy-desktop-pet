# -*- coding: utf-8 -*-
"""共享作用域徽章与统一作用对象选择器条（Wave C Stage 1b）回归。"""
from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


PRESET_CASES = [
    ("program", "程序全局"),
    ("all_pets", "全体角色"),
    ("per_target", "按所选对象"),
    ("pet", "仅本宠"),
]

TARGETS = [
    ("all_pets_default", "全体角色默认", "写入全体角色默认模板，供后续新召唤桌宠使用"),
    ("sync_all", "一键同步全部活跃桌宠", "写入默认模板并一键同步到全部已召唤桌宠"),
    ("slot-0", "slot-0 · 大肥鱼", "仅修改 `slot-0 · 大肥鱼` 的独立档案"),
]


@pytest.mark.parametrize("kind,label", PRESET_CASES)
def test_scope_badge_presets_names_and_kind(qapp, kind, label):
    from pet.settings_scope_bar import ScopeBadge

    badge = ScopeBadge(kind)
    assert badge.text() == label
    assert badge.objectName() == f"scopeBadge_{kind}"
    assert badge.accessibleName() == label
    assert label in badge.accessibleDescription()
    assert badge.kind() == kind


def test_scope_badge_custom_text_and_invalid_kind(qapp):
    from pet.settings_scope_bar import ScopeBadge

    badge = ScopeBadge("per_target", text="按所选角色")
    assert badge.text() == "按所选角色"
    assert badge.accessibleName() == "按所选角色"
    assert badge.objectName() == "scopeBadge_per_target"
    assert "按所选角色" in badge.accessibleDescription()

    badge.setText("按所选桌宠")
    assert badge.text() == "按所选桌宠"
    assert badge.accessibleName() == "按所选桌宠"
    assert badge.objectName() == "scopeBadge_per_target"

    with pytest.raises(ValueError):
        ScopeBadge("unknown")


def _relative_luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    channels = [int(value[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    linear = [
        c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
        for c in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(fg: str, bg: str) -> float:
    a, b = _relative_luminance(fg), _relative_luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def test_scope_badge_light_dark_tokens_have_contrast_and_soft_border(qapp):
    from pet.settings_scope_bar import _BADGE_TOKENS

    for dark in (False, True):
        tokens = _BADGE_TOKENS[dark]
        assert _contrast(tokens["fg"], tokens["bg"]) >= 4.5
        assert tokens["border"] != tokens["fg"]
        assert tokens["bg"] != tokens["fg"]
    assert _BADGE_TOKENS[False]["bg"] != _BADGE_TOKENS[True]["bg"]
    assert _BADGE_TOKENS[False]["fg"] != _BADGE_TOKENS[True]["fg"]


def test_scope_badge_size_fits_text_and_renders_in_both_themes(qapp):
    from pet.settings_scope_bar import ScopeBadge

    host = QWidget()
    host.resize(200, 60)
    badge = ScopeBadge("all_pets", parent=host)
    host.show()
    qapp.processEvents()
    fm = badge.fontMetrics()
    assert badge.sizeHint().width() >= fm.horizontalAdvance(badge.text()) + 10
    assert 18 <= badge.sizeHint().height() <= 28
    for dark in (False, True):
        host.setProperty("settingsDark", dark)
        QApplication.sendEvent(badge, QEvent(QEvent.Type.StyleChange))
        qapp.processEvents()
        pixmap = badge.grab()
        assert not pixmap.isNull()
        assert pixmap.width() == badge.width()
    host.deleteLater()


def test_make_section_header_with_badge_and_plain(qapp):
    from pet.settings_scope_bar import ScopeBadge, make_section_header

    header = make_section_header("动作与拖拽", badge_kind="per_target")
    title = header.findChild(QLabel, "sectionTitle")
    assert title is not None and title.text() == "动作与拖拽"
    badge = header.findChild(ScopeBadge)
    assert badge is not None and header.badge is badge
    assert badge.kind() == "per_target"
    assert badge.text() == "按所选对象"
    assert badge.objectName() == "scopeBadge_per_target"

    custom = make_section_header("碰撞", badge_kind="all_pets", badge_text="全体碰撞")
    custom_badge = custom.findChild(ScopeBadge)
    assert custom_badge is not None
    assert custom_badge.text() == "全体碰撞"
    assert custom_badge.accessibleName() == "全体碰撞"
    assert custom_badge.objectName() == "scopeBadge_all_pets"

    plain = make_section_header("系统通知")
    assert plain.findChild(ScopeBadge) is None
    assert plain.findChild(QLabel, "sectionTitle").text() == "系统通知"


def test_target_selector_bar_populates_and_switches_without_signal_on_programmatic(qapp):
    from pet.settings_scope_bar import TargetSelectorBar
    from pet.settings_widgets import ModernSelect

    bar = TargetSelectorBar()
    combo = bar.findChild(ModernSelect, "settingsTargetSelectorCombo")
    assert combo is bar.combo
    assert combo.accessibleName() == "作用对象选择器"
    assert bar.label.text() == "作用对象："
    assert bar.detail_label.wordWrap() is True

    seen: list[str] = []
    bar.target_changed.connect(seen.append)
    bar.set_targets(TARGETS)
    assert combo.count() == 3
    assert [combo.itemText(i) for i in range(3)] == [t[1] for t in TARGETS]
    assert bar.current_target_id() == "all_pets_default"
    assert bar.detail_label.text() == TARGETS[0][2]
    assert seen == []

    bar.set_targets(TARGETS, current_id="slot-0")
    assert bar.current_target_id() == "slot-0"
    assert bar.detail_label.text() == TARGETS[2][2]
    assert seen == []

    bar.set_targets(TARGETS, current_id="not-exist")
    assert bar.current_target_id() == "all_pets_default"
    assert bar.detail_label.text() == TARGETS[0][2]
    assert seen == []

    assert bar.set_current_target_id("sync_all") is True
    assert bar.current_target_id() == "sync_all"
    assert bar.detail_label.text() == TARGETS[1][2]
    assert seen == []

    assert bar.set_current_target_id("not-exist") is False
    assert bar.current_target_id() == "sync_all"
    assert bar.set_current_target_id("sync_all", emit=True) is True
    assert seen == []

    assert bar.set_current_target_id("slot-0", emit=True) is True
    assert seen == ["slot-0"]
    assert bar.current_target_id() == "slot-0"
    assert bar.detail_label.text() == TARGETS[2][2]


def test_target_selector_bar_user_switch_emits_and_updates_detail(qapp):
    from pet.settings_scope_bar import TargetSelectorBar

    bar = TargetSelectorBar()
    bar.set_targets(TARGETS)
    seen: list[str] = []
    bar.target_changed.connect(seen.append)
    bar.combo.setCurrentIndex(1)
    assert seen == ["sync_all"]
    assert bar.current_target_id() == "sync_all"
    assert bar.detail_label.text() == TARGETS[1][2]
    bar.combo.setCurrentIndex(2)
    assert seen == ["sync_all", "slot-0"]
    assert bar.current_target_id() == "slot-0"
    assert bar.detail_label.text() == TARGETS[2][2]


def test_target_selector_bar_empty_and_duplicate_targets(qapp):
    from pet.settings_scope_bar import TargetSelectorBar

    bar = TargetSelectorBar()
    seen: list[str] = []
    bar.target_changed.connect(seen.append)
    bar.set_targets([])
    assert bar.current_target_id() == ""
    assert bar.detail_label.text() == ""
    assert bar.set_current_target_id("slot-0") is False
    assert seen == []

    bar.set_targets(
        [
            ("a", "旧标签", "旧说明"),
            ("b", "乙", "乙说明"),
            ("a", "新标签", "新说明"),
        ],
        current_id="a",
    )
    assert bar.combo.count() == 2
    assert bar.current_target_id() == "a"
    assert bar.combo.currentText() == "新标签"
    assert bar.detail_label.text() == "新说明"
    assert seen == []


def test_target_selector_bar_720px_narrow_no_clip_and_detail_wraps(qapp):
    from pet.settings_scope_bar import TargetSelectorBar

    long_detail = (
        "写入全体角色默认模板，供后续新召唤桌宠使用；已召唤桌宠保持各自档案不动，"
        "可稍后一键同步到全部活跃桌宠。切换作用对象只会从目标档案重读这一组设置，"
        "不会改动其它角色或其它板块的草稿。"
    )
    items = [
        ("all_pets_default", "全体角色默认", long_detail),
        ("sync_all", "一键同步全部活跃桌宠", "写入默认模板并一键同步到全部已召唤桌宠"),
        ("slot-0", "slot-0 · 大肥鱼", "仅修改 `slot-0 · 大肥鱼` 的独立档案"),
    ]
    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    bar = TargetSelectorBar(host)
    layout.addWidget(bar)
    bar.set_targets(items, current_id="all_pets_default")
    # 720px 设置窗：200px 侧栏 + 页面壳左右 30/28 边距 → 正文可用 462px。
    host.resize(462, 260)
    host.show()
    qapp.processEvents()

    assert bar.width() == host.width() == 462
    assert bar.combo.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Expanding
    assert bar.combo.sizePolicy().verticalPolicy() == QSizePolicy.Policy.Fixed
    combo_text_width = bar.combo.fontMetrics().horizontalAdvance(
        bar.combo.currentText()
    )
    assert bar.combo.width() >= combo_text_width + 24
    assert bar.combo.geometry().left() >= 12
    assert bar.combo.geometry().right() <= bar.width() - 12
    assert bar.label.width() >= bar.label.sizeHint().width()

    detail = bar.detail_label
    assert detail.wordWrap() is True
    assert detail.width() <= bar.width() - 24
    needed_height = detail.heightForWidth(detail.width())
    assert needed_height >= detail.fontMetrics().lineSpacing() * 2
    assert detail.height() >= needed_height
    assert detail.geometry().bottom() < bar.height()
    assert bar.height() >= bar.sizeHint().height()
    assert bar.minimumSizeHint().width() <= 462
    host.deleteLater()


def test_target_selector_bar_follows_dark_theme(qapp):
    from pet.settings_scope_bar import TargetSelectorBar
    from pet.settings_widgets import ModernSelect

    host = QWidget()
    host.setProperty("settingsDark", False)
    layout = QVBoxLayout(host)
    bar = TargetSelectorBar(host)
    layout.addWidget(bar)
    bar.show()
    qapp.processEvents()
    assert isinstance(bar.combo, ModernSelect)
    assert "#777777" in bar.detail_label.styleSheet()

    host.setProperty("settingsDark", True)
    QApplication.sendEvent(bar, QEvent(QEvent.Type.StyleChange))
    qapp.processEvents()
    assert "#9a9aa3" in bar.detail_label.styleSheet()
    host.deleteLater()
