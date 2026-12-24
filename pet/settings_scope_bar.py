# -*- coding: utf-8 -*-
"""共享作用域徽章与统一作用对象选择器栏。

Wave C 的托盘「总体设置」与单宠聚焦页共用这里的两个基础件：

- :class:`ScopeBadge` —— 紧凑圆角胶囊，标明一块设置的作用域
  （``program`` 程序全局 / ``all_pets`` 全体角色 / ``per_target`` 按所选对象 / ``pet`` 仅本宠）。
  视觉 token 对齐 ``pet/modern_settings_dialog.py`` 的卡片表面、说明文字与圆角层级；
  颜色在 ``paintEvent`` 里按 ``_widget_dark(self)`` 现取，所以主题切换后自动跟着变。
- :class:`TargetSelectorBar` —— 4+1 类双作用域板块顶部的统一「作用对象选择器」条。
  仅做展示与选择，不依赖 ``settings_targets.py``：调用方把
  ``(target_id, label, detail)`` 列表灌进来即可，业务口径（默认模板、同步全部……）
  由 ``detail`` 文案表达，本模块不持有任何配置状态。

窄宽纪律：选择条内部只有标签 + 可扩展的 ``QComboBox`` + 自动换行的说明行，
不设固定宽度、不按平台分叉；720px 设置窗（侧栏 200px）下选择器吃掉剩余宽度，
说明文字按 ``wordWrap`` 自然增高，不裁切也不撑出横向滚动。
"""
from __future__ import annotations

from typing import Sequence

from PySide6.QtCore import QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .settings_widgets import _widget_dark

#: 四种预设作用域的默认徽章文案（调用方可传 ``badge_text``/``text`` 覆盖显示字，
#: 但 ``kind`` 仍是 semantic 身份，决定 ``objectName ``scopeBadge_<kind>`` 与默认文案）。
SCOPE_BADGE_LABELS: dict[str, str] = {
    "program": "程序全局",
    "all_pets": "全体角色",
    "per_target": "按所选对象",
    "pet": "仅本宠",
}
SCOPE_BADGE_KINDS: tuple[str, ...] = tuple(SCOPE_BADGE_LABELS)

#: 明暗两档的胶囊配色。都刻意保持低饱和中性灰：蓝色只留给选中/焦点/勾选
#: （见 visual-system.md「Surfaces and color」），徽章不能和侧栏选中态抢层级。
#: 对比度：浅色 #4a5058 on #f1f3f5 ≈ 7.4:1；深色 #d6d6df on #33333c ≈ 8.4:1。
_BADGE_TOKENS: dict[bool, dict[str, str]] = {
    False: {"bg": "#f1f3f5", "border": "#d9dde2", "fg": "#4a5058"},
    True: {"bg": "#33333c", "border": "#4b4b57", "fg": "#d6d6df"},
}

#: 与 ``ModernSelect`` 字段同源的明暗两档颜色（字段圆角 7px、高度 32px）。
_COMBO_TOKENS: dict[bool, dict[str, str]] = {
    False: {
        "bg": "#ffffff",
        "fg": "#202124",
        "border": "#cfd4da",
        "hover": "#aeb6c0",
        "focus": "#0a84ff",
        "view_bg": "#ffffff",
        "view_border": "#d7d9dd",
        "selection_bg": "#edf2f7",
        "selection_fg": "#202020",
    },
    True: {
        "bg": "#2e2e35",
        "fg": "#e4e4e9",
        "border": "#4a4a54",
        "hover": "#56565f",
        "focus": "#0a84ff",
        "view_bg": "#2a2a30",
        "view_border": "#45454f",
        "selection_bg": "#3a3a46",
        "selection_fg": "#ffffff",
    },
}

_BAR_TOKENS: dict[bool, dict[str, str]] = {
    False: {"bg": "#ffffff", "border": "#e2e4e8"},
    True: {"bg": "#2a2a30", "border": "#3a3a42"},
}


class ScopeBadge(QLabel):
    """紧凑圆角胶囊作用域徽章。

    ``kind`` 取 ``program`` / ``all_pets`` / ``per_target`` / ``pet``；
    ``text`` 为空时使用对应预设文案。``objectName`` 恒为 ``scopeBadge_<kind>``，
    ``accessibleName`` 跟随显示文案，供读屏与测试定位。
    """

    def __init__(
        self,
        kind: str = "program",
        parent: QWidget | None = None,
        *,
        text: str = "",
    ):
        if kind not in SCOPE_BADGE_LABELS:
            raise ValueError(f"unknown scope badge kind: {kind!r}")
        super().__init__(parent)
        self._kind = kind
        self.setObjectName(f"scopeBadge_{kind}")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = QFont(self.font())
        font.setPixelSize(11)
        font.setWeight(QFont.Weight.Medium)
        self.setFont(font)
        self._apply_text(text or SCOPE_BADGE_LABELS[kind])

    def kind(self) -> str:
        return self._kind

    def _apply_text(self, text: str) -> None:
        text = str(text or SCOPE_BADGE_LABELS[self._kind])
        super().setText(text)
        self.setAccessibleName(text)
        self.setAccessibleDescription(f"作用域：{text}")
        self.updateGeometry()
        self.update()

    def setText(self, text: str) -> None:  # noqa: N802 - Qt API
        self._apply_text(text)

    def _metrics(self) -> tuple[int, int]:
        fm = self.fontMetrics()
        return max(26, fm.horizontalAdvance(self.text()) + 18), max(20, fm.height() + 4)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt API
        width, height = self._metrics()
        return QSize(width, height)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt API
        return self.sizeHint()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.StyleChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.FontChange,
        ):
            self.updateGeometry()
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        del event
        tokens = _BADGE_TOKENS[_widget_dark(self)]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, max(0.0, self.width() - 1.0), max(0.0, self.height() - 1.0))
        painter.setBrush(QColor(tokens["bg"]))
        painter.setPen(QPen(QColor(tokens["border"]), 1.0))
        painter.drawRoundedRect(rect, rect.height() / 2.0, rect.height() / 2.0)
        painter.setPen(QColor(tokens["fg"]))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())
        painter.end()


class ScopeSectionHeader(QWidget):
    """``make_section_header`` 的返回类型；暴露 ``title_label`` 与 ``badge``。"""

    def __init__(self, title: str, badge: ScopeBadge | None, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("settingsScopeSectionHeader")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.title_label = QLabel(str(title), self)
        self.title_label.setObjectName("sectionTitle")
        self.title_label.setWordWrap(True)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.title_label, 1, Qt.AlignmentFlag.AlignVCenter)
        self.badge = badge
        if badge is not None:
            # 徽章是短语义胶囊：固定自身宽度，长标题让位换行，不反压 720px 最小宽度。
            layout.addWidget(
                badge, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )


def make_section_header(
    title: str,
    *,
    badge_kind: str = "",
    badge_text: str = "",
    parent: QWidget | None = None,
) -> ScopeSectionHeader:
    """返回带标题与右侧/行内徽章的紧凑头部；无 badge 时只有纯文本标题。"""
    badge: ScopeBadge | None = None
    if badge_kind or badge_text:
        kind = badge_kind or "program"
        badge = ScopeBadge(kind, parent, text=badge_text)
    return ScopeSectionHeader(title, badge, parent)


class TargetSelectorBar(QFrame):
    """统一「作用对象」选择器条：标签 + ``QComboBox`` + 动态说明行。

    公开 API（不依赖 ``settings_targets.py``）：

    - ``set_targets(items, *, current_id=None)``：灌入 ``(target_id, label, detail)``，
      重建下拉项；程序化重建**不发** ``target_changed``。
    - ``current_target_id()``：当前选中的 target id（无项时为空串）。
    - ``set_current_target_id(target_id, *, emit=False) -> bool``：程序化切到指定项，
      找不到返回 False；``emit=True`` 且确实发生切换时才发 ``target_changed``。
    - ``target_changed(str)``：仅用户切换下拉项（或 ``emit=True`` 的程序化切换）时发出。
    """

    target_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("targetSelectorBar")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._targets: list[tuple[str, str, str]] = []
        self._syncing_theme = False

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(10)
        self.label = QLabel("作用对象：", self)
        self.label.setObjectName("settingLabel")
        self.combo = QComboBox(self)
        self.combo.setObjectName("settingsTargetSelectorCombo")
        self.combo.setAccessibleName("作用对象选择器")
        self.combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.combo.setMinimumHeight(32)
        self.combo.setMaximumHeight(32)
        # 不让某个超长选项把整个设置页的最小宽度撑破；正常长度选项仍完整显示。
        self.combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.combo.setMinimumContentsLength(10)
        self.label.setBuddy(self.combo)
        top.addWidget(self.label, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addWidget(self.combo, 1)
        root.addLayout(top)

        self.detail_label = QLabel("", self)
        self.detail_label.setObjectName("targetSelectorDetail")
        self.detail_label.setWordWrap(True)
        self.detail_label.setMinimumWidth(0)
        self.detail_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        # 复用说明小字 token：12px / 弱化前景色，不另造一套字号。
        self.detail_label.setProperty("settingsHint", True)
        self.description_label = self.detail_label
        self.detail_label.setStyleSheet("")
        root.addWidget(self.detail_label)

        self.combo.currentIndexChanged.connect(self._on_index_changed)
        self._sync_theme()

    # ------------------------------------------------------------------ API
    def set_targets(
        self,
        items: Sequence[tuple[str, str, str]],
        *,
        current_id: str | None = None,
    ) -> None:
        merged: dict[str, tuple[str, str, str]] = {}
        for item in items:
            target_id, label, detail = item
            key = str(target_id)
            merged[key] = (key, str(label), str(detail))
        self._targets = list(merged.values())

        self.combo.blockSignals(True)
        try:
            self.combo.clear()
            for target_id, label, _detail in self._targets:
                self.combo.addItem(label, target_id)
            if self._targets:
                ids = [target_id for target_id, _label, _detail in self._targets]
                wanted = str(current_id) if current_id is not None else ""
                index = ids.index(wanted) if wanted in ids else 0
                self.combo.setCurrentIndex(index)
            else:
                self.combo.setCurrentIndex(-1)
        finally:
            self.combo.blockSignals(False)
        self._sync_detail()

    def current_target_id(self) -> str:
        if self.combo.currentIndex() < 0:
            return ""
        data = self.combo.currentData()
        return str(data) if data is not None else ""

    def set_current_target_id(self, target_id: str, *, emit: bool = False) -> bool:
        wanted = str(target_id)
        index = self.combo.findData(wanted)
        if index < 0:
            return False
        changed = index != self.combo.currentIndex()
        if changed:
            self.combo.blockSignals(True)
            try:
                self.combo.setCurrentIndex(index)
            finally:
                self.combo.blockSignals(False)
        self._sync_detail()
        if changed and emit:
            self.target_changed.emit(self.current_target_id())
        return True

    # -------------------------------------------------------------- internal
    def _entry_for(self, target_id: str) -> tuple[str, str, str] | None:
        for entry in self._targets:
            if entry[0] == target_id:
                return entry
        return None

    def _on_index_changed(self, _index: int) -> None:
        self._sync_detail()
        target_id = self.current_target_id()
        if target_id:
            self.target_changed.emit(target_id)

    def _sync_detail(self) -> None:
        entry = self._entry_for(self.current_target_id())
        detail = entry[2] if entry is not None else ""
        self.detail_label.setText(detail)
        self.detail_label.setVisible(bool(detail))
        self.combo.setAccessibleDescription(detail)
        self.detail_label.updateGeometry()

    def event(self, event) -> bool:
        handled = super().event(event)
        if event.type() in (
            QEvent.Type.StyleChange,
            QEvent.Type.PaletteChange,
            QEvent.Type.Polish,
        ):
            self._sync_theme()
        return handled

    def _sync_theme(self) -> None:
        if self._syncing_theme:
            return
        self._syncing_theme = True
        try:
            dark = _widget_dark(self)
            c = _COMBO_TOKENS[dark]
            self.combo.setStyleSheet(
                "QComboBox {"
                f" background: {c['bg']}; color: {c['fg']};"
                f" border: 1px solid {c['border']}; border-radius: 7px;"
                " padding: 0 10px; min-height: 30px;"
                "}"
                f"QComboBox:hover {{ border-color: {c['hover']}; }}"
                f"QComboBox:focus {{ border: 2px solid {c['focus']}; padding: 0 9px; }}"
                f"QComboBox QAbstractItemView {{ background: {c['view_bg']}; color: {c['fg']};"
                f" border: 1px solid {c['view_border']}; outline: none;"
                f" selection-background-color: {c['selection_bg']};"
                f" selection-color: {c['selection_fg']}; }}"
            )
            # 说明行沿用说明小字前景与字号（与 settingHint 同值），不跟随对话框
            # 的泛化 QLabel 规则，独立挂载到单宠聚焦页时也保持同一可读性。
            hint_fg = "#9a9aa3" if dark else "#777777"
            self.detail_label.setStyleSheet(
                f"color: {hint_fg}; font-size: 12px; font-weight: 400;"
            )
            self.update()
        finally:
            self._syncing_theme = False

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt API
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self._sync_theme()
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt API
        tokens = _BAR_TOKENS[_widget_dark(self)]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, max(0.0, self.width() - 1.0), max(0.0, self.height() - 1.0))
        painter.setBrush(QColor(tokens["bg"]))
        painter.setPen(QPen(QColor(tokens["border"]), 1.0))
        painter.drawRoundedRect(rect, 12.0, 12.0)
        painter.end()
        super().paintEvent(event)
