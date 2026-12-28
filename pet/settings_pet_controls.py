"""Pet-page control builders for the modern settings dialog (host-based).

ModernSettingsDialog retains a thin delegation method of the same name, so
existing callers and test patches keep working unchanged.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import autostart as autostart_mod
from . import catalog
from . import persona_phrases
from . import self_talk as self_talk_mod
from .agent_link import AgentLinkManager
from .music.lyric_controller import (
    LEAD_MAX_SECONDS,
    LEAD_MIN_SECONDS,
    LYRIC_LEAD_SECONDS,
)
from .music.title import FOOBAR_FORMAT_MAX_CHARS
from .config import (
    DEFAULT_CONTEXT_MENU_APPEARANCE,
    DEFAULT_MENU_EASTER_EGG,
    DEFAULT_SELF_TALK_BUBBLE_STYLE,
    DEFAULT_SELF_TALK_DURATION_SECONDS,
    DEFAULT_SELF_TALK_IMAGE_CHANCE,
    DEFAULT_SELF_TALK_MAX_INTERVAL,
    DEFAULT_SELF_TALK_MIN_INTERVAL,
    DEFAULT_SELF_TALK_TEXTS,
    _float_or_default,
)
from .context_menus.icons import vector_widget_icon
from .fun_image_popup import oijingjing_image_path, resolve_fun_asset
from .persona_phrases import PUBLIC_DIALOGUE_EVENTS, phrase_keys
from .persona_template import build_persona_template
from .probability_rebalance import (
    LruOrderTracker,
    normalize_behavior_probs,
    rebalance_binary_percent,
    rebalance_group_percent,
)
from .settings_widgets import (
    AUDIO_NAME_FILTER,
    BrowserDoubleSpinBox,
    BrowserSpinBox,
    ClickSoundPackPicker,
    ColorPicker,
    ModernSelect,
    ResourcePathPicker,
    ResponsiveToggleActionRow,
    SettingRow,
    SettingsSection,
    ToggleSwitch,
    _line_edit,
)
from .speech_bubble import BUBBLE_STYLE_PRESETS


#: 全局键的作用域声明（措辞与设置门禁 2026-10-10 条目同源，规范 §五的原文也是「影响所有桌宠」）。
#:
#: 与 ``ALL_PETS_SCOPE_NOTE`` 分开：那条是**窗口级键**在子宠页的补充说明
#: （"这一行在一窗多宠里作用于整窗"），这条是**全局键**的作用域声明
#: （"改了影响所有桌宠"）。两句话的适用对象不同，不合并成一句。
GLOBAL_SCOPE_NOTE = "（影响所有桌宠）"

#: 「直播捕获兼容」基础文案（描述能力本身）；显式 env legacy（运行期即时切换）
#: 逐字用它。
STREAM_CAPTURE_HINT = "让 OBS 等工具能够枚举并捕获桌宠窗口；OBS 捕获方式请选 Windows 10（1903 及以上），BitBlt 会是黑屏。"
#: 默认（非显式 env legacy）路径的补充说明（T4：重启级切换）。
#:
#: 该键是**拓扑输入**（见 ``overlay_settings_command.is_overlay_topology``）：
#: 勾选后重启走 legacy 单窗 PetWindow 路径，overlay 单合成窗没有可枚举的窗口；
#: 重启时按 T4 口径多只桌宠先收拢为主宠物（活跃宠清单保留，不删档）。
#: 已勾选未重启、以及 overlay 未勾选两种状态共用这句：省略"勾选后"这类前提，
#: 免得用户在已勾选状态下看到「勾选后生效」而以为还要再勾一次。
#:
#: F03：末尾按规范 §五「任意宠可以编辑全局设置，但界面必须说明影响所有桌宠」
#: 补上范围声明——这个键在**每个**身份的设置页上都能编辑（``SlotRoutedConfig``
#: 把它路由进主配置），旧的"子宠页置灰只归主宠页"判据已被推翻。
STREAM_CAPTURE_RESTART_HINT = (
    STREAM_CAPTURE_HINT + "重启后生效；重启时多只桌宠会先收拢为主宠物。"
    + GLOBAL_SCOPE_NOTE
)

#: 子宠设置页对这些键的补充说明（窗口级键：一窗多宠里作用于整窗）。
ALL_PETS_SCOPE_NOTE = "（对所有桌宠生效）"

#: 全局键行里逐字写着的那句范围声明（原本拼在说明末尾）。拆成独立标注时**逐字保留**：
#: 措辞与规范 §五同源，改字就是改语义。
ALL_PETS_SCOPE_SENTENCE = "此设置影响所有桌宠。"

#: 「允许桌宠跨屏」基础文案。全局键、重启级（进程快照）——本行随时可改，但下一次
#: 启动才按新值建窗；关闭态下**屏归属与归属那块屏上的位置**都原样保留（临时承载在
#: 启动那块屏上的几何一个键都不写），所以关掉再开回来，各宠仍回到各自那块屏的
#: 原位置（见 ``overlay_shell._save_child_geometry`` 的分流）。
#:
#: 窗口数按**屏缩放**分流（v4.3.4）：多屏且任一屏 DPR ≠ 1 → 每屏一张合成窗（一张窗
#: 只能有一个 DPR，混合缩放下必有一侧被按错倍率画，issue #307 / #310）；多屏全是
#: 100% → 仍是一张窗铺满整个桌面。所以文案不能写成"永远每屏一张"。
CROSS_SCREEN_HINT = (
    "开启后，桌宠可以被直接拖到任意一块显示器上；默认关闭，重启后生效。"
    "有多块屏且任一块屏的缩放不是 100% 时，每块屏各自有一张合成窗，"
    "桌宠按它所在那块屏的缩放呈现；多块屏的缩放全是 100% 时，仍是一张合成窗铺满整个桌面。"
    "关闭时所有桌宠只留在启动时那块屏，拖不过去；"
    "各宠原来记着的屏与位置不会被清掉，重新开启后仍回到各自那块屏的原位置。"
    + GLOBAL_SCOPE_NOTE
)

#: 作用域标注的接线表：``(行键, 说明末尾那句原文)``——同一句既是"从说明里削掉什么"，
#: 也是"标注显示什么"。行本身照着这张表补标注（见 ``_apply_window_scope_rows``），
#: 因此文案仍然只有说明表一份来源，这里一个字的文案都不新写。
#:
#: - ``stream_capture`` 只 Windows 有行（非 Windows 找不到就跳过）；
#: - harness 两行在任何身份下都影响全局（dsh 服务与登录项都只有一份）；
#: - 全部行的说明末尾都逐字带着这句原文（``STREAM_CAPTURE_RESTART_HINT`` /
#:   ``HARNESS_TARGET_HINT_*`` / 主文件里「开机自启」那一行），所以削得掉、不用另抄。
GLOBAL_SCOPE_ROWS: tuple[tuple[str, str], ...] = (
    ("autostart", GLOBAL_SCOPE_NOTE),
    ("stream_capture", GLOBAL_SCOPE_NOTE),
    ("cross_screen", GLOBAL_SCOPE_NOTE),
    ("harness_autostart", ALL_PETS_SCOPE_SENTENCE),
    ("harness_launch_target", ALL_PETS_SCOPE_SENTENCE),
)

#: 「省电模式」（idle_low_fps_enabled）文案，按拓扑分流：
#: overlay 下该键唯一作用是关掉后台动画预热（``app.py`` 建库与
#: ``_sync_animation_prewarm``）；可见帧率由素材 clip 自持定时器按素材 fps
#: 驱动，与开关无关；legacy 的 PetWindow 仍按半帧率呈现。
IDLE_LOW_FPS_OVERLAY_HINT = (
    "开启后停止后台动画预热（降低待机占用，首次切换动画可能略慢）。"
    "动画帧率不受影响：闲置时的系统降载自动进行，与本开关无关。"
)
IDLE_LOW_FPS_LEGACY_HINT = (
    "一段时间不操作桌宠时，动画按半帧率呈现（24fps 素材 → 12fps 效果）"
    "并停止后台动画预热，任何交互立即恢复全帧率。"
)

#: 「自启目标」（harness_launch_target）说明文案，按桌面端能力分流（能力口径是
#: ``harness_launcher.DESKTOP_SUPPORTED``，设置页不另写一份平台判定）。
#:
#: 两句共用首句与末句，差别只在桌面端能不能自动拉起：支持时如实说可选
#: web / 桌面端；不支持时该项在设置页保留但置灰（"暂不可用 ≠ 永久不支持"），
#: 文案必须给出原因——不能留着「选桌面端界面」这种本平台做不到的话，也不能
#: 反过来说成「只有服务可选」（dsh web 界面在本平台仍可选，见下方分流函数）。
HARNESS_TARGET_HINT_DESKTOP = (
    "「自动」和「仅 dsh 服务」都会只拉起 dsh 后台服务（不打开界面）；"
    "也可以显式选择打开 web 界面或桌面端。右键菜单的手动启动不受此设置影响。"
    "此设置影响所有桌宠。"
)
HARNESS_TARGET_HINT_UNSUPPORTED = (
    "「自动」和「仅 dsh 服务」都会只拉起 dsh 后台服务（不打开界面）；"
    "本平台暂不支持自动拉起桌面端（本版本仅 Windows），「桌面端界面」置灰，"
    "想在自启时进界面只能显式选「dsh web 界面」。"
    "右键菜单的手动启动不受此设置影响。此设置影响所有桌宠。"
)

#: overlay 单合成窗下物理上只能整窗生效的窗口级键（一窗多宠）：一套窗旗标
#: （置顶 / 鼠标穿透 / 光标隐藏穿透 / 全屏隐藏）、一个窗口透明度、一份锁位与
#: 拖拽修饰钳制。
OVERLAY_WINDOW_SCOPE_IDS = (
    "on_top",
    "mouse_through",
    "pet_opacity",
    "lock_position",
    "shift_drag",
    "cursor_hidden_passthrough",
    "auto_hide_fullscreen",
)


def _is_overlay_topology() -> bool:
    """拓扑判定（懒 import：设置进程禁止导入重量级模块，见模块 docstring）。"""
    from . import overlay_settings_command

    return overlay_settings_command.is_overlay_topology()


def stream_capture_hint() -> str:
    """「直播捕获兼容」说明文案（T4 / PHASE4_DESIGN.md:80-82）。

    文案按**当前进程的拓扑输入**分流：

    - 显式 ``PET_RENDER_TOPOLOGY=legacy``（dev 逃生门）：本进程就是 legacy，
      PetWindow 运行期即时生效（``window_screen.py`` 的
      set_stream_capture_mode），逐字原提示、不提示重启；
    - 其余（默认 overlay，或已勾选捕获模式 = 重启后走 legacy）：该键是**重启级
      切换**——勾选只落配置，本进程不会翻拓扑，故如实说明重启与多宠收拢。

    文案落在本模块（控件本体也在这里）而不是 ``modern_settings_dialog``：
    后者的行数预算只随实测校准，能不加行就不加。
    """
    from . import overlay_settings_command

    if overlay_settings_command.env_forces_legacy():
        return STREAM_CAPTURE_HINT
    return STREAM_CAPTURE_RESTART_HINT


def idle_low_fps_hint() -> str:
    """「省电模式」说明文案（按渲染拓扑分流，同 ``stream_capture_hint``）。"""
    if _is_overlay_topology():
        return IDLE_LOW_FPS_OVERLAY_HINT
    return IDLE_LOW_FPS_LEGACY_HINT


def harness_target_hint(desktop_available: bool) -> str:
    """「自启目标」说明文案（按桌面端能力分流）。

    ``desktop_available`` 由调用方从 ``harness_launcher.DESKTOP_SUPPORTED`` 读入
    （该常量是桌面端能力的唯一平台口径，设置页不另写一份判定）：本函数只做文案
    选择，不自己探平台，两个分支都能脱离真实平台直接测。

    文案落在本模块（与 ``stream_capture_hint`` 同一先例）而不是
    ``modern_settings_dialog``：后者的行数预算只随实测校准，能不加行就不加。
    """
    if desktop_available:
        return HARNESS_TARGET_HINT_DESKTOP
    return HARNESS_TARGET_HINT_UNSUPPORTED


def _apply_window_scope_rows(host) -> None:
    """overlay 一窗多宠：slot 页给窗口级键补「对所有桌宠生效」。

    slot 页写的是自己的 ``config-slot-N.json``，但这些键在单合成窗里作用于整窗
    ——不提示的话用户会以为改的只是那一只。每个 slot 页都加（#271 起主宠页也是
    slot0 页，同口径标注），legacy 不加（每宠独立窗口，键确实只作用于自己）。

    行分散在多个模块构建（互动域的「鼠标穿透」在 ``settings_interaction``），
    故在所有行就位后按 objectName 统一补，与 ``_apply_dialogue_scope_rows`` 同
    一形态；行尚未构建时静默跳过。标注走 ``SettingRow.set_scope_note``：挂在标签那一行的
    右边（不再粘在灰说明末尾，也不独占一行），``accessibleDescription`` 仍是"说明 + 标注"全文。

    同时把**全局键**（``GLOBAL_SCOPE_ROWS``）的同类声明一并拆出来——两者都是
    "改了谁受影响"，同一处置、同一处调用，故合成一个 pass（主文件的行数预算不
    允许再接线一次）。
    """
    for setting_id, note in GLOBAL_SCOPE_ROWS:
        row = host.findChild(SettingRow, f"settingRow_{setting_id}")
        if row is None:
            continue
        if row.scope_note.text() != note:
            row.set_scope_note(note)
    if not getattr(getattr(host, "config", None), "instance_id", None):
        return
    if not _is_overlay_topology():
        return
    for setting_id in OVERLAY_WINDOW_SCOPE_IDS:
        row = host.findChild(SettingRow, f"settingRow_{setting_id}")
        if row is None or row.scope_note.text() == ALL_PETS_SCOPE_NOTE:
            continue
        row.set_scope_note(ALL_PETS_SCOPE_NOTE)


def build_pet_controls(host) -> None:
    from .modern_settings_dialog import dialogue_params_hint
    host.scale_combo = ModernSelect(host, width=132)
    current_scale = float(host.config.get("scale", catalog.DEFAULT_SCALE))
    scales = list(catalog.SCALE_STEPS)
    if not any(abs(current_scale - value) < 0.001 for value in scales):
        scales.append(current_scale)
        scales.sort()
    for scale in scales:
        host.scale_combo.addItem(f"{int(round(catalog.CANVAS_W * scale))} px", scale)
    host.scale_combo.setCurrentIndex(host.scale_combo.findData(current_scale))

    # 多宠召唤尺寸策略：默认继承当前桌宠大小；关闭后使用 spawn_scale 独立选择。
    host.spawn_inherit_size_check = ToggleSwitch(host)
    host.spawn_inherit_size_check.setChecked(bool(host.config.get("spawn_inherit_size", True)))
    host.spawn_scale_combo = ModernSelect(host, width=132)
    current_spawn_scale = float(host.config.get("spawn_scale", catalog.DEFAULT_SCALE))
    spawn_scales = list(catalog.SCALE_STEPS)
    if not any(abs(current_spawn_scale - value) < 0.001 for value in spawn_scales):
        spawn_scales.append(current_spawn_scale)
        spawn_scales.sort()
    for scale in spawn_scales:
        host.spawn_scale_combo.addItem(f"{int(round(catalog.CANVAS_W * scale))} px", scale)
    host.spawn_scale_combo.setCurrentIndex(host.spawn_scale_combo.findData(current_spawn_scale))
    host.clear_spawned_pets_btn = QPushButton("一键退出", host)
    host.clear_spawned_pets_btn.clicked.connect(host._on_clear_spawned_pets)

    host.on_top_check = ToggleSwitch(host)
    host.on_top_check.setChecked(bool(host.config.get("on_top", True)))
    # 允许桌宠跨屏（全局键、重启级）：唯一消费者是 overlay 壳的宿主化路径
    # （overlay_shell 的屏宿主分配/跨屏路由）。legacy 单窗 PetWindow 自己就是一个
    # 真窗口，本来就能跨显示器拖动，本开关对它没有第二个读点 ⇒ 非 overlay 拓扑下
    # 如实置灰 + 说明，不留"改了没反应"的活开关。
    host.cross_screen_check = ToggleSwitch(host)
    host.cross_screen_check.setChecked(bool(host.config.get("allow_cross_screen", False)))
    if not _is_overlay_topology():
        host.cross_screen_check.setEnabled(False)
        host.cross_screen_check.setToolTip("仅单合成窗（overlay）拓扑生效")
    host.no_move_check = ToggleSwitch(host)
    host.no_move_check.setChecked(bool(host.config.get("no_move", False)))
    host.mouse_through_check = ToggleSwitch(host)
    host.mouse_through_check.setChecked(bool(host.config.get("mouse_through", False)))
    # Windows 专属的光标隐藏穿透仅在 Windows 创建，避免非 Windows 未入布局时游离到窗口左上角。
    host.cursor_hidden_passthrough_check = None
    if sys.platform == "win32":
        host.cursor_hidden_passthrough_check = ToggleSwitch(host)
        host.cursor_hidden_passthrough_check.setChecked(bool(host.config.get("cursor_hidden_passthrough", True)))
    host.drag_physics_check = ToggleSwitch(host)
    host.drag_physics_check.setChecked(bool(host.config.get("drag_physics", False)))
    # 静止放手下落（#219）：低速松手零初速受重力落地。独立于「拖动物理」——
    # 拖动物理关时低速松手同样是「原地放下」，用户要的下落不该被那个开关挡住。
    host.drop_gravity_check = ToggleSwitch(host)
    host.drop_gravity_check.setChecked(bool(host.config.get("drop_gravity", True)))
    if not _is_overlay_topology():
        # 静止放手下落只被 sprite 路径消费（pet_sprite；legacy 的 PetWindow 没有
        # 对应行为）。捕获模式接通后 legacy 已是真实用户路径，开关摆在那里改了
        # 没反应 ⇒ 如实置灰 + 说明（同节其它行 legacy 真的消费，保持可用）。
        host.drop_gravity_check.setEnabled(False)
        host.drop_gravity_check.setToolTip("仅单合成窗（overlay）拓扑生效")
    # 「单进程多开」开关不再创建（拓扑收口 Phase A：设置页隐藏；
    # 游离 ToggleSwitch 会被孤儿开关测试拦截）。

    # 甩出力度四档：gentle (轻柔) / standard (标准) / strong (强力) / crazy (疯狂)
    host.throw_strength_select = ModernSelect(host, width=132)
    host.throw_strength_select.addItem("轻柔", "gentle")
    host.throw_strength_select.addItem("标准", "standard")
    host.throw_strength_select.addItem("强力", "strong")
    host.throw_strength_select.addItem("疯狂", "crazy")
    current_strength = str(host.config.get("throw_strength", "standard") or "standard")
    host.throw_strength_select.setCurrentData(current_strength if current_strength in {"gentle", "standard", "strong", "crazy"} else "standard")

    # 弹弓弹射开关
    host.slingshot_check = ToggleSwitch(host)
    host.slingshot_check.setChecked(bool(host.config.get("slingshot_enabled", True)))

    # 桌宠堆堆乐开关
    host.pet_stacking_check = ToggleSwitch(host)
    host.pet_stacking_check.setChecked(bool(host.config.get("pet_stacking_enabled", True)))

    # 多开碰撞设置
    host.collision_enabled_check = ToggleSwitch(host)
    host.collision_enabled_check.setChecked(bool(host.config.get("collision_enabled", True)))
    host.collision_restitution_spin = BrowserDoubleSpinBox(host)
    host.collision_restitution_spin.setRange(0.0, 1.0)
    host.collision_restitution_spin.setSingleStep(0.05)
    host.collision_restitution_spin.setDecimals(2)
    host.collision_restitution_spin.setValue(float(_float_or_default(host.config.get("collision_restitution", 0.82), 0.82, 0.0, 1.0)))
    host.collision_friction_spin = BrowserDoubleSpinBox(host)
    host.collision_friction_spin.setRange(0.0, 0.30)
    host.collision_friction_spin.setSingleStep(0.01)
    host.collision_friction_spin.setDecimals(2)
    host.collision_friction_spin.setValue(float(_float_or_default(host.config.get("collision_friction", 0.08), 0.08, 0.0, 0.30)))
    host.collision_mass_scale_spin = BrowserDoubleSpinBox(host)
    host.collision_mass_scale_spin.setRange(0.5, 2.0)
    host.collision_mass_scale_spin.setSingleStep(0.1)
    host.collision_mass_scale_spin.setDecimals(2)
    host.collision_mass_scale_spin.setValue(float(_float_or_default(host.config.get("collision_mass_scale", 1.0), 1.0, 0.5, 2.0)))
    host.collision_impulse_cap_spin = BrowserDoubleSpinBox(host)
    host.collision_impulse_cap_spin.setRange(1000.0, 12000.0)
    host.collision_impulse_cap_spin.setSingleStep(500.0)
    host.collision_impulse_cap_spin.setDecimals(0)
    host.collision_impulse_cap_spin.setValue(float(_float_or_default(host.config.get("collision_impulse_cap", 9000.0), 9000.0, 1000.0, 12000.0)))
    host.collision_sound_check = ToggleSwitch(host)
    host.collision_sound_check.setChecked(bool(host.config.get("collision_sound_enabled", True)))
    host.collision_sound_volume_spin = BrowserSpinBox(host)
    host.collision_sound_volume_spin.setRange(0, 100)
    host.collision_sound_volume_spin.setSuffix(" %")
    collision_sound_vol = float(host.config.get("collision_sound_volume", 0.70))
    host.collision_sound_volume_spin.setValue(int(round(collision_sound_vol * 100)))

    host.lock_position_check = ToggleSwitch(host)
    host.lock_position_check.setChecked(bool(host.config.get("lock_position", False)))
    host.shift_drag_check = ToggleSwitch(host)
    host.shift_drag_check.setChecked(bool(host.config.get("shift_drag", False)))
    host.pet_opacity_spin = BrowserSpinBox(host)
    host.pet_opacity_spin.setRange(10, 100)
    host.pet_opacity_spin.setSuffix(" %")
    host.pet_opacity_spin.setValue(int(_float_or_default(host.config.get("pet_opacity", 100), 100, 10, 100)))
    host.autostart_check = ToggleSwitch(host)
    host._autostart_initial = autostart_mod.is_enabled()
    host.autostart_check.setChecked(host._autostart_initial)
    # 开机自启是**全局**键（`autostart_wanted` 写在主配置，系统登录项只有一份），
    # 但**任意宠**都能改它——界面必须自己说清影响范围，而不是把自己置灰。旧判据
    # `if instance_id` 在 slot0 拿到显式身份后把主宠页也一起禁掉了，tooltip 却让人
    # "去主桌宠设置"，指向一个用户正站着的地方（2026-10-10 终审 A04-b）。
    host.autostart_check.setToolTip("影响所有桌宠：系统登录项只有一份。")
    host.dock_icon_check = None
    if sys.platform == "darwin":
        host.dock_icon_check = ToggleSwitch(host)
        host.dock_icon_check.setChecked(bool(host.config.get("show_dock_icon", True)))

    # 点击音效控件群
    host.click_sound_check = ToggleSwitch(host)
    host.click_sound_check.setChecked(bool(host.config.get("click_sound_enabled", True)))
    host.click_sound_picker = ClickSoundPackPicker(
        host.config.get("click_sound_pack"),
        parent=host,
    )
    host.click_sound_volume_spin = BrowserSpinBox(host)
    host.click_sound_volume_spin.setRange(0, 100)
    host.click_sound_volume_spin.setSuffix(" %")
    click_vol = float(host.config.get("click_sound_volume", 0.70))
    host.click_sound_volume_spin.setValue(int(round(click_vol * 100)))

    host.click_sound_preview_btn = QPushButton("试听", host)
    host.click_sound_preview_btn.setIcon(vector_widget_icon(host.click_sound_preview_btn, "sound", 14))
    host.click_sound_preview_btn.setFixedWidth(72)
    host.click_sound_preview_btn.clicked.connect(host._preview_click_sound)

    host.click_sound_check.toggled.connect(host._update_click_sound_controls)
    # 音效开关即时生效：对话框的批量写回发生在关闭时，但声音开关是即时
    # 听觉反馈——用户关掉后期望立刻静音，而不是等关对话框。
    host.click_sound_check.toggled.connect(host._apply_click_sound_enabled_now)
    host.click_balance_check = None
    if host.include_ai:
        host.click_balance_check = ToggleSwitch(host)
        host.click_balance_check.setChecked(bool(host.config.get("click_show_balance", False)))
    host.click_self_talk_check = ToggleSwitch(host)
    host.click_self_talk_check.setChecked(bool(host.config.get("click_show_self_talk", False)))
    host.click_self_talk_speak_check = ToggleSwitch(host)
    host.click_self_talk_speak_check.setChecked(bool(host.config.get("self_talk_speak_enabled", False)))
    host.self_talk_voice_precache_check = ToggleSwitch(host)
    host.self_talk_voice_precache_check.setChecked(
        bool(host.config.get("self_talk_voice_precache_enabled", False))
    )
    host.music_sing_check = ToggleSwitch(host)
    host.music_sing_check.setChecked(bool(host.config.get("music_sing_enabled", False)))
    host.music_lyric_check = ToggleSwitch(host)
    host.music_lyric_check.setChecked(bool(host.config.get("music_lyric_enabled", False)))
    # 浏览器媒体会话开关只在 Windows 创建：SMTC 是 Windows 专属能力，非 Windows
    # 建了也没效果（违反 settings 门禁「永久不支持的能力不创建控件」）。与
    # cursor_hidden_passthrough_check 同一处置——控件与设置行一起条件创建。
    host.music_browser_media_check = None
    if sys.platform == "win32":
        host.music_browser_media_check = ToggleSwitch(host)
        host.music_browser_media_check.setChecked(
            bool(host.config.get("music_browser_media_enabled", False))
        )
    # foobar2000 歌词（#228）同样只在 Windows 建控件：窗口标题源走 Win32 枚举，
    # 其它平台建了也没效果。格式串输入框是**高级**项——自动模式已经能工作，只有
    # 用户在 foobar 里改过「窗口标题」时才需要它把歌名/歌手切准。
    host.foobar_lyrics_check = None
    host.foobar_title_format_edit = None
    if sys.platform == "win32":
        host.foobar_lyrics_check = ToggleSwitch(host)
        host.foobar_lyrics_check.setChecked(
            bool(host.config.get("foobar_lyrics_enabled", False))
        )
        host.foobar_title_format_edit = _line_edit(
            str(host.config.get("foobar_title_format", "") or "")
        )
        host.foobar_title_format_edit.setMaxLength(FOOBAR_FORMAT_MAX_CHARS)
        host.foobar_title_format_edit.setPlaceholderText("留空 = 自动")
    host.agent_cost_check = ToggleSwitch(host)
    host.agent_cost_check.setChecked(bool(host.config.get("agent_cost_enabled", False)))
    host.music_lyric_lead_spin = BrowserDoubleSpinBox(host)
    host.music_lyric_lead_spin.setRange(LEAD_MIN_SECONDS, LEAD_MAX_SECONDS)
    host.music_lyric_lead_spin.setSingleStep(0.1)
    host.music_lyric_lead_spin.setDecimals(1)
    host.music_lyric_lead_spin.setSuffix(" 秒")
    host.music_lyric_lead_spin.setValue(
        float(host.config.get("music_lyric_lead_seconds", LYRIC_LEAD_SECONDS))
    )
    host.golden_spin_click_check = ToggleSwitch(host)
    host.golden_spin_click_check.setChecked(bool(host.config.get("golden_spin_on_click", False)))
    host.golden_spin_direct_check = ToggleSwitch(host)
    host.golden_spin_direct_check.setChecked(bool(host.config.get("golden_spin_direct", False)))
    host.edge_probe_check = ToggleSwitch(host)
    host.edge_probe_check.setChecked(bool(host.config.get("edge_probe_enabled", False)))
    host.balance_refresh_spin = None
    host.balance_tier_mode_select = None
    host.balance_tier_peak_edit = None
    host.balance_tier_idle_edit = None
    host.balance_tier_color_check = None
    if host.include_ai:
        host.balance_refresh_spin = BrowserSpinBox(host)
        host.balance_refresh_spin.setRange(0, 1440)
        host.balance_refresh_spin.setSuffix(" 分钟")
        host.balance_refresh_spin.setValue(int(host.config.get("balance_refresh_minutes", 0) or 0))
        host.balance_tier_mode_select = ModernSelect(host, width=180)
        host.balance_tier_mode_select.addItem("空闲 / 高峰（默认）", "default")
        host.balance_tier_mode_select.addItem("梁文谷 / 梁文峰", "liangwen")
        host.balance_tier_mode_select.addItem("自定义", "custom")
        host.balance_tier_mode_select.setCurrentData(
            str(host.config.get("balance_tier_labels_mode", "default") or "default")
        )
        host.balance_tier_peak_edit = QLineEdit(host)
        host.balance_tier_peak_edit.setPlaceholderText("高峰文本，例如：梁文峰")
        host.balance_tier_peak_edit.setText(str(host.config.get("balance_tier_label_peak", "") or ""))
        host.balance_tier_idle_edit = QLineEdit(host)
        host.balance_tier_idle_edit.setPlaceholderText("空闲文本，例如：梁文谷")
        host.balance_tier_idle_edit.setText(str(host.config.get("balance_tier_label_idle", "") or ""))
        host.balance_tier_color_check = ToggleSwitch(host)
        host.balance_tier_color_check.setChecked(bool(host.config.get("balance_tier_color_enabled", True)))
    host.auto_hide_fullscreen_check = None
    host.stream_capture_check = None
    if sys.platform == "win32":
        host.auto_hide_fullscreen_check = ToggleSwitch(host)
        host.auto_hide_fullscreen_check.setChecked(bool(host.config.get("auto_hide_fullscreen", True)))
        host.stream_capture_check = ToggleSwitch(host)
        host.stream_capture_check.setChecked(bool(host.config.get("stream_capture_mode", False)))
        # F03（2026-10-10 终审）：这里**不**按身份置灰。旧实现的理由是"子宠页保存只写
        # config-slot-N.json、拓扑判定只读主配置 ⇒ 点什么都不生效"，但这条理由已被
        # ``SlotRoutedConfig`` 的全局路由推翻：非每宠键一律落主 config.json，
        # 而正常 UI 入口**只有** slot 身份（``--instance slot-0`` / ``slot-N``），
        # 按"身份非空"判会把 slot0 自己的页面也拒掉，连已开捕获模式的用户都关不掉它。
        # 规范 §五：任意宠可以编辑全局设置，界面说清"影响所有桌宠"即可（文案在
        # ``stream_capture_hint``）。

    host.speed_select = ModernSelect(host, width=112)
    current_speed = float(host.config.get("playback_speed", 1.0))
    speeds = [0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0]
    if not any(abs(current_speed - value) < 0.001 for value in speeds):
        speeds.append(current_speed)
        speeds.sort()
    for speed in speeds:
        host.speed_select.addItem(f"{speed:g}x", speed)
    host.speed_select.setCurrentData(current_speed)
    host.gap_spin = BrowserDoubleSpinBox(host)
    host.gap_spin.setRange(0.0, 3600.0)
    host.gap_spin.setSingleStep(0.5)
    host.gap_spin.setDecimals(1)
    host.gap_spin.setSuffix(" 秒")
    host.gap_spin.setValue(float(host.config.get("animation_gap_seconds", 0.0)))

    host.self_talk_check = ToggleSwitch(host)
    host.self_talk_check.setChecked(bool(host.config.get("self_talk_enabled", False)))
    host.idle_low_fps_check = ToggleSwitch(host)
    host.idle_low_fps_check.setChecked(bool(host.config.get("idle_low_fps_enabled", False)))
    host.self_talk_duration_spin = BrowserDoubleSpinBox(host)
    host.self_talk_duration_spin.setRange(1.0, 300.0)
    host.self_talk_duration_spin.setSingleStep(0.5)
    host.self_talk_duration_spin.setDecimals(1)
    host.self_talk_duration_spin.setSuffix(" 秒")
    host.self_talk_duration_spin.setValue(float(host.config.get(
        "self_talk_duration_seconds", DEFAULT_SELF_TALK_DURATION_SECONDS
    )))
    host.bubble_style_select = ModernSelect(host, width=172)
    for value, preset in BUBBLE_STYLE_PRESETS.items():
        host.bubble_style_select.addItem(str(preset["label"]), value)
    host.bubble_style_select.setCurrentData(
        str(host.config.get("self_talk_bubble_style", DEFAULT_SELF_TALK_BUBBLE_STYLE))
    )
    host.min_spin = BrowserDoubleSpinBox(host)
    host.max_spin = BrowserDoubleSpinBox(host)
    for spin, value in (
        (host.min_spin, host.config.get("self_talk_min_interval", DEFAULT_SELF_TALK_MIN_INTERVAL)),
        (host.max_spin, host.config.get("self_talk_max_interval", DEFAULT_SELF_TALK_MAX_INTERVAL)),
    ):
        spin.setRange(5.0, 3600.0)
        spin.setDecimals(0)
        spin.setSuffix(" 秒")
        spin.setValue(float(value))
    host._self_talk_character_id = self_talk_mod.normalize_character_id(
        host.config.get("character", catalog.DEFAULT_CHARACTER)
    )
    host.texts_edit = QPlainTextEdit(host)
    host.texts_edit.setMinimumSize(240, 82)
    host.texts_edit.setMaximumHeight(170)
    texts = host.config.get("self_talk_texts", DEFAULT_SELF_TALK_TEXTS)
    host.texts_edit.setPlainText("\n".join(str(item) for item in texts))
    host.self_talk_image_dir_picker = ResourcePathPicker(
        str(host.config.get("self_talk_image_dir", "") or ""),
        directory=True,
        image_preview=True,
        parent=host,
    )
    host.self_talk_image_scale_spin = BrowserSpinBox(host)
    host.self_talk_image_scale_spin.setRange(50, 300)
    host.self_talk_image_scale_spin.setSuffix(" %")
    host.self_talk_image_scale_spin.setValue(int(host.config.get("self_talk_image_scale", 100)))
    host.self_talk_image_chance_spin = BrowserSpinBox(host)
    host.self_talk_image_chance_spin.setRange(0, 100)
    host.self_talk_image_chance_spin.setSuffix(" %")
    host.self_talk_image_chance_spin.setValue(
        int(host.config.get("self_talk_image_chance", DEFAULT_SELF_TALK_IMAGE_CHANCE))
    )
    # 气泡文字大小：与配图大小并列的独立系数（气泡与字号一起等比放大）
    host.bubble_text_scale_spin = BrowserSpinBox(host)
    host.bubble_text_scale_spin.setRange(50, 300)
    host.bubble_text_scale_spin.setSuffix(" %")
    host.bubble_text_scale_spin.setValue(int(host.config.get("bubble_text_scale", 100)))
    host.click_talk_bindings_btn = QPushButton("编辑…", host)
    host.click_talk_bindings_btn.setObjectName("clickTalkBindingsButton")
    host.click_talk_bindings_btn.clicked.connect(host._open_click_talk_bindings)
    host.self_talk_preset_hint_label = None
    host.self_talk_reset_preset_btn = None

    # Agent 联动：agent_link 配置（思考文案编辑已移除；后续音效/专属层共用此引用）
    agent_link_cfg = host.config.get("agent_link", {})

    host.dialogue_mode_select = ModernSelect(host, width=190)
    for mode in persona_phrases.available_builtin_modes():
        host.dialogue_mode_select.addItem(persona_phrases.builtin_mode_label(mode), mode)
    host.dialogue_mode_select.addItem("自定义台词", "custom")
    host.dialogue_mode_select.setCurrentData(str(host.config.get("dialogue_mode", "legacy") or "legacy"))
    # 统一预设：global 层是编辑区默认面（flat 旧结构 = global；双层取 global）
    configured_phrases = host.config.get("dialogue_phrases", {})
    if isinstance(configured_phrases, dict) and ("global" in configured_phrases or "agents" in configured_phrases):
        preset_global = configured_phrases.get("global")
        if not isinstance(preset_global, dict):
            preset_global = {}
        preset_agents = configured_phrases.get("agents")
        if not isinstance(preset_agents, dict):
            preset_agents = {}
    else:
        preset_global = configured_phrases if isinstance(configured_phrases, dict) else {}
        preset_agents = {}

    # 逐 Agent 覆盖层（delta）编辑缓冲：scope（""=global / agent_key）→ {事件: 文本}
    host.dialogue_scope_select = ModernSelect(host, width=190)
    host.dialogue_scope_select.addItem("默认（全局文案）", "")
    for agent_key, agent_name in AgentLinkManager.AGENT_NAMES.items():
        host.dialogue_scope_select.addItem(f"{agent_name} 专属文案", agent_key)
    # 自定义 Agent 也支持专属层（跟随 agent_link.custom_agents）
    for item in (agent_link_cfg.get("custom_agents") or []):
        if isinstance(item, dict) and str(item.get("key") or "").strip():
            host.dialogue_scope_select.addItem(
                f"{str(item.get('name') or item.get('key'))} 专属文案", str(item["key"]).strip())
    # 记住并恢复上次编辑层（设置页保存时写 dialogue_last_scope；未知值回落全局）
    initial_scope = str(host.config.get("dialogue_last_scope", "") or "")
    if host.dialogue_scope_select.findData(initial_scope) < 0:
        initial_scope = ""
    host.dialogue_scope_select.setCurrentData(initial_scope)
    host._dialogue_scope = initial_scope  # 当前编辑层（""=global）

    host.dialogue_phrase_edits: dict[str, QPlainTextEdit] = {}
    for key in phrase_keys():
        edit = QPlainTextEdit(host)
        raw_value = preset_global.get(key, "")
        if isinstance(raw_value, list):
            edit.setPlainText("\n".join(str(item) for item in raw_value if isinstance(item, str)))
        else:
            edit.setPlainText(str(raw_value or ""))
        edit.setMinimumHeight(48)
        edit.setMaximumHeight(120)
        hint = dialogue_params_hint(key)
        if hint:
            placeholder = "留空使用基础模式台词；本事件支持：" + hint
        else:
            placeholder = "留空使用基础模式台词；本事件无可替换参数"
        edit.setPlaceholderText(placeholder)
        host.dialogue_phrase_edits[key] = edit

    # 每个 scope 的编辑缓冲快照（切换时 flush/load）
    host._dialogue_scope_buffer: dict[str, dict[str, str]] = {}
    host._dialogue_scope_buffer[""] = {
        key: edit.toPlainText() for key, edit in host.dialogue_phrase_edits.items()
    }
    for agent_key, agent_events in preset_agents.items():
        if not isinstance(agent_events, dict):
            continue
        host._dialogue_scope_buffer[str(agent_key)] = {
            key: ("\n".join(str(i) for i in value) if isinstance(value, list) else str(value or ""))
            for key, value in agent_events.items()
        }
    if host._dialogue_scope:
        # 恢复上次编辑层：把该层缓冲载入编辑框（行可见性等对话框建完行后再收敛）
        _load_dialogue_scope_into_editors(host, host._dialogue_scope)
    host.dialogue_scope_select.currentIndexChanged.connect(host._on_dialogue_scope_changed)

    host.dialogue_template_import_edit = QPlainTextEdit(host)
    host.dialogue_template_import_edit.setObjectName("dialogueTemplateImportEdit")
    host.dialogue_template_import_edit.setPlaceholderText(
        "粘贴 persona-phrases/v1 JSON 模板到这里，然后点击“导入模板”"
    )
    host.dialogue_template_import_edit.setMinimumHeight(92)
    host.dialogue_template_import_edit.setMaximumHeight(180)
    host.dialogue_template_export_btn = QPushButton("一键复制模板", host)
    host.dialogue_template_export_btn.setObjectName("dialogueTemplateExportButton")
    host.dialogue_template_export_btn.clicked.connect(host._export_dialogue_template)
    host.dialogue_template_import_btn = QPushButton("导入模板", host)
    host.dialogue_template_import_btn.setObjectName("dialogueTemplateImportButton")
    host.dialogue_template_import_btn.clicked.connect(host._import_dialogue_template_json)
    host.dialogue_template_actions = QWidget(host)
    dialogue_template_actions_layout = QVBoxLayout(host.dialogue_template_actions)
    dialogue_template_actions_layout.setContentsMargins(0, 0, 0, 0)
    dialogue_template_actions_layout.setSpacing(6)
    dialogue_template_actions_layout.addWidget(host.dialogue_template_import_edit)
    dialogue_template_buttons = QHBoxLayout()
    dialogue_template_buttons.setContentsMargins(0, 0, 0, 0)
    dialogue_template_buttons.addWidget(host.dialogue_template_export_btn)
    dialogue_template_buttons.addWidget(host.dialogue_template_import_btn)
    dialogue_template_actions_layout.addLayout(dialogue_template_buttons)
    host.agent_sound_check = ToggleSwitch(host)
    host.agent_sound_check.setChecked(bool(agent_link_cfg.get("sound_enabled", False)))

    # 辅助构建包含“开关+路径选择+试听”的组合控件
    def _build_agent_event_row(evt_key: str, default_builtin: str) -> tuple[QWidget, ToggleSwitch, ResourcePathPicker, QPushButton]:
        toggle = ToggleSwitch(host)
        toggle.setChecked(bool(agent_link_cfg.get(f"sound_{evt_key}_enabled", True)))
        path_val = str(agent_link_cfg.get(f"sound_{evt_key}_path") or default_builtin)
        picker = ResourcePathPicker(path_val, name_filter=AUDIO_NAME_FILTER, parent=host)
        preview_btn = QPushButton("试听", host)
        preview_btn.setIcon(vector_widget_icon(preview_btn, "sound", 14))
        preview_btn.setFixedWidth(72)
        preview_btn.clicked.connect(lambda _, k=evt_key: host._preview_agent_sound(k))
        container = ResponsiveToggleActionRow(toggle, picker, preview_btn, host)
        return container, toggle, picker, preview_btn

    (host.agent_sound_start_widget, host.agent_sound_start_check,
     host.agent_sound_start_picker, host.agent_sound_start_preview) = _build_agent_event_row("start", "builtin:agent-start")

    (host.agent_sound_done_widget, host.agent_sound_done_check,
     host.agent_sound_done_picker, host.agent_sound_done_preview) = _build_agent_event_row("done", "builtin:agent-done")

    (host.agent_sound_error_widget, host.agent_sound_error_check,
     host.agent_sound_error_picker, host.agent_sound_error_preview) = _build_agent_event_row("error", "builtin:agent-error")

    host.agent_sound_volume_spin = BrowserSpinBox(host)
    host.agent_sound_volume_spin.setRange(0, 100)
    host.agent_sound_volume_spin.setSuffix(" %")
    agent_vol = float(agent_link_cfg.get("sound_volume", 0.65))
    host.agent_sound_volume_spin.setValue(int(round(agent_vol * 100)))

    host.agent_sound_cooldown_spin = BrowserDoubleSpinBox(host)
    host.agent_sound_cooldown_spin.setRange(0.0, 30.0)
    host.agent_sound_cooldown_spin.setSingleStep(0.5)
    host.agent_sound_cooldown_spin.setDecimals(1)
    host.agent_sound_cooldown_spin.setSuffix(" 秒")
    host.agent_sound_cooldown_spin.setValue(float(agent_link_cfg.get("sound_cooldown_seconds", 2.0)))

    host.agent_sound_check.toggled.connect(host._update_agent_sound_controls)
    host.agent_sound_check.toggled.connect(host._apply_agent_sound_enabled_now)
    host.agent_sound_start_check.toggled.connect(lambda: host._update_agent_sound_subcontrols())
    host.agent_sound_done_check.toggled.connect(lambda: host._update_agent_sound_subcontrols())
    host.agent_sound_error_check.toggled.connect(lambda: host._update_agent_sound_subcontrols())

    # 待办提醒：偏好三键（条目在右键菜单「待办提醒」面板中管理）
    host.todo_reminder_check = ToggleSwitch(host)
    host.todo_reminder_check.setChecked(bool(host.config.get("todo_reminder_enabled", True)))
    host.todo_reminder_lead_spin = BrowserSpinBox(host)
    host.todo_reminder_lead_spin.setRange(0, 60)
    host.todo_reminder_lead_spin.setSuffix(" 分钟")
    host.todo_reminder_lead_spin.setValue(int(host.config.get("todo_reminder_lead_minutes", 5) or 0))
    host.todo_reminder_speak_check = ToggleSwitch(host)
    host.todo_reminder_speak_check.setChecked(bool(host.config.get("todo_reminder_speak", False)))

    appearance = host.config.get("context_menu_appearance", DEFAULT_CONTEXT_MENU_APPEARANCE)
    host.menu_theme_select = ModernSelect(host, width=132)
    for label, value in (("跟随系统", "system"), ("浅色", "light"), ("深色", "dark")):
        host.menu_theme_select.addItem(label, value)
    host.menu_theme_select.setCurrentData(appearance.get("theme", "system"))
    host.menu_density_select = ModernSelect(host, width=132)
    for label, value in (("紧凑", "compact"), ("标准", "standard"), ("宽松", "spacious")):
        host.menu_density_select.addItem(label, value)
    host.menu_density_select.setCurrentData(appearance.get("density", "standard"))
    host.menu_radius_select = ModernSelect(host, width=112)
    for radius in (8, 12, 16, 18):
        host.menu_radius_select.addItem(f"{radius} px", radius)
    host.menu_radius_select.setCurrentData(int(appearance.get("corner_radius", 12)))
    host.menu_font_select = ModernSelect(host, width=172)
    host.menu_font_select.addItem("系统默认", "system")
    host._menu_fonts_populated = False
    current_font = str(appearance.get("ui_font") or "system")
    if current_font != "system":
        # 保留当前配置值无需枚举字体库，确保用户未展开选择器直接保存时
        # 不会把自定义字体静默重置为 system。
        host.menu_font_select.addItem(current_font, current_font)
    host.menu_font_select.setCurrentData(current_font)
    # Windows 字体较多时首次枚举可阻塞数秒。零延迟定时器仍会在
    # 设置窗口首帧绘制前运行，因此改为仅在用户真正展开字体选择器时加载。
    host.menu_font_select.aboutToShowPopup.connect(host._populate_menu_fonts)
    host.menu_font_size_select = ModernSelect(host, width=112)
    for size in range(10, 19):
        host.menu_font_size_select.addItem(f"{size} px", size)
    host.menu_font_size_select.setCurrentData(int(appearance.get("ui_font_size", 13)))
    host.menu_translucent_check = ToggleSwitch(host)
    host.menu_translucent_check.setChecked(bool(appearance.get("translucent", True)))
    host.menu_opacity_spin = BrowserDoubleSpinBox(host)
    host.menu_opacity_spin.setRange(0.72, 1.0)
    host.menu_opacity_spin.setSingleStep(0.02)
    host.menu_opacity_spin.setDecimals(2)
    host.menu_opacity_spin.setValue(float(appearance.get("opacity", 0.94)))

    def color_picker(key: str) -> ColorPicker:
        return ColorPicker(str(appearance.get(key) or DEFAULT_CONTEXT_MENU_APPEARANCE[key]), host)

    host.light_background_picker = color_picker("light_background")
    host.light_foreground_picker = color_picker("light_foreground")
    host.light_hover_picker = color_picker("light_hover")
    host.dark_background_picker = color_picker("dark_background")
    host.dark_foreground_picker = color_picker("dark_foreground")
    host.dark_hover_picker = color_picker("dark_hover")

    egg = host.config.get("menu_easter_egg", DEFAULT_MENU_EASTER_EGG)
    host.egg_enabled_check = ToggleSwitch(host)
    host.egg_enabled_check.setChecked(bool(egg.get("enabled", True)))
    host.egg_title_edit = _line_edit(str(egg.get("title") or "厉害了我的鲸"), width=240)
    host.egg_hint_edit = _line_edit(str(egg.get("hint") or "请点击"), width=160)
    avatar = resolve_fun_asset(egg.get("avatar"), oijingjing_image_path())
    image_dir = resolve_fun_asset(egg.get("image_dir"), oijingjing_image_path().parent)
    host.egg_avatar_picker = ResourcePathPicker(str(avatar.resolve()), parent=host)
    host.egg_image_dir_picker = ResourcePathPicker(
        str(image_dir.resolve()), directory=True, image_preview=True, parent=host,
    )

# ------------------------------------------------------------ 主动识屏
    if sys.platform == "win32" and host.include_ai:
        host._build_proactive_controls()

    _build_probability_controls(host)


def _current_self_talk_character_id(host) -> str:
    return self_talk_mod.normalize_character_id(
        getattr(host, "_self_talk_character_id", None)
        or host.config.get("character", catalog.DEFAULT_CHARACTER)
    )


def _current_editor_self_talk_values(host) -> tuple[list[str], str]:
    texts = self_talk_mod.clean_texts(host.texts_edit.toPlainText().splitlines())
    image_dir = self_talk_mod.normalize_image_dir(host.self_talk_image_dir_picker.text())
    return texts, image_dir


def _self_talk_scope(host) -> str:
    return "tray" if str(getattr(host, "settings_scope", "pet") or "pet") == "tray" else "pet"


def _global_self_talk_map(host) -> dict:
    return self_talk_mod.normalize_self_talk_map(
        host.config.get("global_self_talk_by_character", {}))


def _tray_self_talk_drafts(host) -> dict:
    drafts = getattr(host, "_tray_self_talk_drafts", None)
    if not isinstance(drafts, dict):
        drafts = {}
        host._tray_self_talk_drafts = drafts
    return drafts


def _tray_self_talk_dirty(host) -> set:
    dirty = getattr(host, "_tray_self_talk_dirty", None)
    if not isinstance(dirty, set):
        dirty = set()
        host._tray_self_talk_dirty = dirty
    return dirty


def _self_talk_character_ids(host) -> list[str]:
    """已安装/已导入角色 + 全局映射已有记录的角色，去重排序。"""
    ids: set[str] = set()
    try:
        ids.update(catalog.list_available_characters())
    except Exception:
        pass
    roots = [catalog.user_characters_dir(), *catalog.external_character_dirs()]
    for root in roots:
        try:
            if not root.is_dir():
                continue
            entries = sorted(root.iterdir())
        except OSError:
            continue
        for child in entries:
            if not child.is_dir():
                continue
            try:
                has_index = (child / "character.json").is_file()
                if not has_index:
                    has_index = any(
                        (pack / "character.json").is_file()
                        for pack in child.iterdir() if pack.is_dir()
                    )
            except OSError:
                continue
            if has_index and child.name.strip():
                ids.add(child.name.strip())
    ids.update(_global_self_talk_map(host).keys())
    current = self_talk_mod.normalize_character_id(
        host.config.get("character", catalog.DEFAULT_CHARACTER))
    if current:
        ids.add(current)
    return sorted(ids)


def _tray_character_label(char_id: str, global_map: dict) -> str:
    name = (catalog.character_display_name(char_id) or "").strip()
    label = char_id if (not name or name == char_id) else f"{name} ({char_id})"
    if global_map.get(char_id):
        label += " · 已自定义"
    return label


def _set_self_talk_editor(host, texts, image_dir: str) -> None:
    host._tray_self_talk_loading = True
    try:
        host.texts_edit.setPlainText("\n".join(str(item) for item in texts))
        host.self_talk_image_dir_picker.setText(str(image_dir or ""))
    finally:
        host._tray_self_talk_loading = False


def _tray_self_talk_values_for(host, char_id: str) -> tuple[list[str], str]:
    drafts = _tray_self_talk_drafts(host)
    if char_id in drafts:
        texts, image_dir = drafts[char_id]
        return list(texts), str(image_dir)
    texts, image_dir, _, _ = self_talk_mod.resolve_effective_self_talk(
        char_id, None, global_by_character=_global_self_talk_map(host))
    return texts, image_dir


def refresh_self_talk_preset_banner(host) -> None:
    """刷新「互动 · 自言自语」顶部角色预设状态提示与恢复按钮可用态。"""
    hint_label = getattr(host, "self_talk_preset_hint_label", None)
    reset_btn = getattr(host, "self_talk_reset_preset_btn", None)
    if hint_label is None or reset_btn is None:
        return
    char_id = _current_self_talk_character_id(host)
    preset = self_talk_mod.preset_for_character(char_id)
    cur_texts, cur_image_dir = _current_editor_self_talk_values(host)
    if _self_talk_scope(host) == "tray":
        custom = ((bool(cur_texts) and cur_texts != preset["texts"])
                  or cur_image_dir != preset["image_dir"])
        hint_label.setText(
            "当前状态：已自定义" if custom else "当前状态：跟随该角色默认预设")
        reset_btn.setEnabled(custom)
        return
    global_map = _global_self_talk_map(host)
    base_texts, base_image_dir, _, _ = self_talk_mod.resolve_effective_self_talk(
        char_id, None, global_by_character=global_map)
    inherited = bool(self_talk_mod.character_override_entry(global_map, char_id))
    texts_custom = bool(cur_texts) and cur_texts != preset["texts"]
    image_custom = cur_image_dir != preset["image_dir"]
    custom = ((bool(cur_texts) and cur_texts != base_texts)
              or cur_image_dir != base_image_dir)
    guide = ("仅对当前这只桌宠生效；如需分别管理全部已安装/导入角色的自言自语，"
             "请从系统托盘打开设置。")
    if custom:
        hint_label.setText(f"当前状态：已为本宠自定义。{guide}")
    elif inherited:
        hint_label.setText(f"当前状态：跟随默认预设（当前继承托盘按角色设置）。{guide}")
    else:
        hint_label.setText(f"当前状态：跟随默认预设。{guide}")
    reset_btn.setEnabled(bool(texts_custom or image_custom))


def reset_self_talk_to_character_preset(host) -> None:
    """把当前编辑区的文案与配图目录重置为该角色的默认预设。"""
    char_id = _current_self_talk_character_id(host)
    preset = self_talk_mod.preset_for_character(char_id)
    if _self_talk_scope(host) == "tray":
        _tray_self_talk_drafts(host)[char_id] = (
            list(preset["texts"]), str(preset["image_dir"]))
        _tray_self_talk_dirty(host).add(char_id)
    _set_self_talk_editor(host, preset["texts"], preset["image_dir"])
    refresh_self_talk_preset_banner(host)


def _on_self_talk_editor_changed(host) -> None:
    if getattr(host, "_tray_self_talk_loading", False):
        return
    if _self_talk_scope(host) == "tray":
        char_id = _current_self_talk_character_id(host)
        _tray_self_talk_drafts(host)[char_id] = _current_editor_self_talk_values(host)
        _tray_self_talk_dirty(host).add(char_id)
    refresh_self_talk_preset_banner(host)


def _on_tray_self_talk_character_changed(host, _index=None) -> None:
    select = getattr(host, "self_talk_character_select", None)
    if select is None:
        return
    new_cid = select.currentData()
    if not new_cid:
        return
    new_cid = self_talk_mod.normalize_character_id(new_cid)
    prev_cid = _current_self_talk_character_id(host)
    drafts = _tray_self_talk_drafts(host)
    if prev_cid and prev_cid != new_cid:
        drafts[prev_cid] = _current_editor_self_talk_values(host)
    host._self_talk_character_id = new_cid
    texts, image_dir = _tray_self_talk_values_for(host, new_cid)
    _set_self_talk_editor(host, texts, image_dir)
    refresh_self_talk_preset_banner(host)


def build_self_talk_preset_banner(host, parent: QWidget) -> QWidget:
    """构建「互动 · 自言自语」顶部的角色预设状态卡片（复用 settingsCard 令牌）。"""
    char_id = _current_self_talk_character_id(host)
    card = QFrame(parent)
    card.setObjectName("settingsCard")
    if _self_talk_scope(host) == "tray":
        global_map = _global_self_talk_map(host)
        chars = _self_talk_character_ids(host)
        current_char = self_talk_mod.normalize_character_id(
            host.config.get("character", catalog.DEFAULT_CHARACTER))
        initial_cid = current_char if current_char in chars else (chars[0] if chars else current_char)
        host._self_talk_character_id = initial_cid
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)

        title_label = QLabel("托盘设置 · 按角色管理自言自语", card)
        title_label.setObjectName("settingLabel")
        title_label.setWordWrap(True)
        guide_label = QLabel(
            "可在此分别编辑所有已下载/导入角色的自言自语；"
            "若只想单独调整某一只桌宠，请右键该桌宠打开设置。", card)
        guide_label.setObjectName("settingHint")
        guide_label.setWordWrap(True)
        layout.addWidget(title_label)
        layout.addWidget(guide_label)

        select = ModernSelect(card, width=300)
        select.setObjectName("selfTalkCharacterSelect")
        select.setAccessibleName("选择要编辑自言自语的角色")
        for cid in chars:
            select.addItem(_tray_character_label(cid, global_map), cid)
        select.setCurrentData(initial_cid)
        layout.addWidget(select, 0, Qt.AlignmentFlag.AlignLeft)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.setSpacing(10)
        hint_label = QLabel("", card)
        hint_label.setObjectName("settingHint")
        hint_label.setWordWrap(True)
        bottom.addWidget(hint_label, 1)
        reset_btn = QPushButton("恢复该角色默认", card)
        reset_btn.setObjectName("resetSelfTalkPresetButton")
        reset_btn.setAccessibleName("恢复该角色自言自语默认预设")
        reset_btn.clicked.connect(lambda: reset_self_talk_to_character_preset(host))
        bottom.addWidget(reset_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(bottom)

        host.self_talk_preset_hint_label = hint_label
        host.self_talk_reset_preset_btn = reset_btn
        host.self_talk_character_select = select
        host._tray_self_talk_drafts = {}
        host._tray_self_talk_dirty = set()
        host._tray_self_talk_loading = False
        select.currentIndexChanged.connect(
            lambda _index: _on_tray_self_talk_character_changed(host, _index))
        host.texts_edit.textChanged.connect(lambda: _on_self_talk_editor_changed(host))
        host.self_talk_image_dir_picker.edit.textChanged.connect(
            lambda _text: _on_self_talk_editor_changed(host))
        host._tray_self_talk_drafts[initial_cid] = _tray_self_talk_values_for(host, initial_cid)
        texts, image_dir = host._tray_self_talk_drafts[initial_cid]
        _set_self_talk_editor(host, texts, image_dir)
        refresh_self_talk_preset_banner(host)
        return card

    display_name = (catalog.character_display_name(char_id) or "").strip()
    char_label = char_id if (not display_name or display_name == char_id) else f"{display_name} ({char_id})"
    slot_id = str(getattr(host.config, "instance_id", "") or "")
    slot_suffix = f" · {slot_id}" if slot_id.startswith("slot-") else ""
    layout = QHBoxLayout(card)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(12)

    text_col = QVBoxLayout()
    text_col.setContentsMargins(0, 0, 0, 0)
    text_col.setSpacing(4)
    title_label = QLabel(
        f"单宠设置 · 当前桌宠角色：{char_label}{slot_suffix}", card)
    title_label.setObjectName("settingLabel")
    title_label.setWordWrap(True)
    hint_label = QLabel("", card)
    hint_label.setObjectName("settingHint")
    hint_label.setWordWrap(True)
    text_col.addWidget(title_label)
    text_col.addWidget(hint_label)
    layout.addLayout(text_col, 1)

    reset_btn = QPushButton("恢复当前角色默认", card)
    reset_btn.setObjectName("resetSelfTalkPresetButton")
    reset_btn.setAccessibleName("恢复当前角色自言自语默认预设")
    reset_btn.clicked.connect(lambda: reset_self_talk_to_character_preset(host))
    layout.addWidget(reset_btn, 0, Qt.AlignmentFlag.AlignVCenter)

    host.self_talk_preset_hint_label = hint_label
    host.self_talk_reset_preset_btn = reset_btn
    host.self_talk_character_select = None
    host._tray_self_talk_loading = False
    host.texts_edit.textChanged.connect(lambda: _on_self_talk_editor_changed(host))
    host.self_talk_image_dir_picker.edit.textChanged.connect(
        lambda _text: _on_self_talk_editor_changed(host)
    )
    refresh_self_talk_preset_banner(host)
    return card


_SLOT_FILE_RE = re.compile(r"^config-slot-(\d+)\.json$")


def _sync_slot_profiles_for_character(host, char_id: str, global_map: dict) -> None:
    """把托盘全局角色覆写投影进所有同角色已有 slot 档案（清旧单宠覆写）。"""
    from . import pet_profiles
    from .slot_id import parse_profile_filename

    config_dir = getattr(host.config, "dir", None)
    if config_dir is None:
        return
    try:
        paths = sorted(Path(config_dir).glob("config-slot-*.json"))
    except OSError:
        return
    for path in paths:
        slot = parse_profile_filename(path.name)
        if slot is None:
            continue
        try:
            profile = pet_profiles.read_slot_profile(config_dir, slot)
        except Exception:
            continue
        if not profile.exists or profile.status != "ok":
            continue
        data = profile.data if isinstance(profile.data, dict) else {}
        slot_char = self_talk_mod.normalize_character_id(
            data.get("character", catalog.DEFAULT_CHARACTER))
        if slot_char != char_id:
            continue
        by_char = self_talk_mod.normalize_self_talk_map(data.get("self_talk_by_character", {}))
        by_char.pop(char_id, None)
        eff_texts, eff_img_dir, _, _ = self_talk_mod.resolve_effective_self_talk(
            char_id, by_char, global_by_character=global_map)
        pet_profiles.write_profile_settings(
            config_dir, slot,
            {"self_talk_by_character": by_char,
             "self_talk_texts": eff_texts,
             "self_talk_image_dir": eff_img_dir})


def _tray_save_self_talk_settings(host) -> None:
    char_id = _current_self_talk_character_id(host)
    drafts = _tray_self_talk_drafts(host)
    dirty = _tray_self_talk_dirty(host)
    drafts[char_id] = _current_editor_self_talk_values(host)
    updated_global = _global_self_talk_map(host)
    for target in sorted(dirty):
        entry = drafts.get(target)
        if entry is None:
            if target != char_id:
                continue
            entry = drafts[char_id]
        texts, image_dir = entry
        updated_global, _, _ = self_talk_mod.update_global_character_override(
            updated_global, target, texts=list(texts), image_dir=image_dir)
    if dirty:
        host.config.set("global_self_talk_by_character", updated_global)
    main_global = self_talk_mod.normalize_self_talk_map(
        host.config.get("global_self_talk_by_character", updated_global))
    for target in sorted(dirty):
        _sync_slot_profiles_for_character(host, target, main_global)
    current_char = self_talk_mod.normalize_character_id(
        host.config.get("character", catalog.DEFAULT_CHARACTER))
    for target in sorted(dirty):
        if current_char != target:
            continue
        by_char = self_talk_mod.normalize_self_talk_map(
            host.config.get("self_talk_by_character", {}))
        by_char.pop(target, None)
        host.config.set("self_talk_by_character", by_char)


def save_self_talk_settings(host) -> None:
    """托盘写全局按角色并刷新同角色 slot；单宠只写当前宠的单宠覆写。"""
    if _self_talk_scope(host) == "tray":
        _tray_save_self_talk_settings(host)
        return
    char_id = _current_self_talk_character_id(host)
    texts, image_dir = _current_editor_self_talk_values(host)
    base_texts, base_image_dir, _, _ = self_talk_mod.resolve_effective_self_talk(
        char_id, None, global_by_character=_global_self_talk_map(host))
    by_char = self_talk_mod.normalize_self_talk_map(
        host.config.get("self_talk_by_character", {}))
    entry: dict = {}
    if texts and texts != base_texts:
        entry["texts"] = texts
    if image_dir != base_image_dir:
        entry["image_dir"] = image_dir
    if entry:
        by_char[char_id] = entry
    else:
        by_char.pop(char_id, None)
    host.config.set("self_talk_by_character", by_char)


# ------------------------------------------------------------ 概率设置（行为 / 碰撞）

_BEHAVIOR_PROB_KEYS = ("idle", "turn", "acts", "move")
_BEHAVIOR_PROB_DEFAULTS = {"idle": 10, "turn": 8, "acts": 48, "move": 34}
_BEHAVIOR_PROB_META = {
    "idle": ("待机发呆", "behavior_prob_idle", "待机发呆动画的占比。"),
    "turn": ("东张西望", "behavior_prob_turn", "东张西望动画的占比。"),
    "acts": ("随机动作", "behavior_prob_acts", "随机动作动画的占比。"),
    "move": ("随机移动", "behavior_prob_move", "随机移动的占比。"),
}
_BEHAVIOR_PROB_DESCRIPTION = (
    "四个子项合计始终保持 100%；调整某项时仅优先从最久未调的未锁定项补差，"
    "可点右侧锁头固定单一项。"
)
_COLLISION_PROB_META = (
    ("low", "低速轻碰", "collision_low_bicker_prob", "低速轻碰时偏贴贴还是偏互怼。"),
    ("high", "高速猛甩", "collision_high_bicker_prob", "高速猛甩时偏贴贴还是偏互怼。"),
    ("chase", "抢鼠标追逐期间", "collision_chase_bicker_prob", "抢鼠标追逐期间偏贴贴还是偏互怼。"),
)
_COLLISION_PROB_DEFAULTS = {"low": 15, "high": 85, "chase": 100}
_COLLISION_PROB_DESCRIPTION = (
    "每行滑块越靠右越偏互怼；中速走撞会自动在低速与高速之间平滑过渡。"
)
_PROBABILITY_SECTION_TITLES = ("随机动画与移动概率", "碰撞触发互动概率")


def probability_row_keys() -> tuple[str, ...]:
    """本组设置行键（供域重建 claim 使用；与 SettingRow objectName 对齐）。"""
    return (
        "behavior_prob_idle", "behavior_prob_turn", "behavior_prob_acts", "behavior_prob_move",
        "idle_early_exit_seconds",
        "collision_low_bicker_prob", "collision_high_bicker_prob", "collision_chase_bicker_prob",
        "collision_banter_cooldown_seconds", "cursor_chase_enabled", "cursor_chase_interval",
    )


def probability_sections(host, parent) -> list[SettingsSection]:
    """两张概率设置卡；复用同一批行对象，旧页/域重建都只搬控件不重建状态。"""
    return [
        SettingsSection(
            _PROBABILITY_SECTION_TITLES[0],
            host.behavior_probability_rows,
            parent,
            description=_BEHAVIOR_PROB_DESCRIPTION,
        ),
        SettingsSection(
            _PROBABILITY_SECTION_TITLES[1],
            host.collision_probability_rows,
            parent,
            description=_COLLISION_PROB_DESCRIPTION,
        ),
    ]


def restore_probability_descriptions(host) -> None:
    """settings_page_guide 会按 SECTION_GUIDE 重填描述，这里把本组自带描述写回。"""
    wanted = {
        _PROBABILITY_SECTION_TITLES[0]: _BEHAVIOR_PROB_DESCRIPTION,
        _PROBABILITY_SECTION_TITLES[1]: _COLLISION_PROB_DESCRIPTION,
    }
    for section in host.findChildren(SettingsSection):
        label = section.findChild(QLabel, "sectionTitle")
        if label is not None and label.text() in wanted:
            section.set_description(wanted[label.text()])


def _build_probability_controls(host) -> None:
    # ---- 随机动画与移动概率
    host._behavior_prob_syncing = False
    host.behavior_prob_tracker = LruOrderTracker(_BEHAVIOR_PROB_KEYS)
    raw_probs = {
        key: host.config.get(setting_key, _BEHAVIOR_PROB_DEFAULTS[key])
        for key, (_title, setting_key, _hint) in _BEHAVIOR_PROB_META.items()
    }
    probs = normalize_behavior_probs(raw_probs)
    host._behavior_prob_values = dict(probs)
    host.behavior_prob_sliders = {}
    host.behavior_prob_spins = {}
    host.behavior_prob_locks = {}
    behavior_rows: list[QWidget] = []
    for key in _BEHAVIOR_PROB_KEYS:
        title, setting_key, hint = _BEHAVIOR_PROB_META[key]
        slider = QSlider(Qt.Orientation.Horizontal, host)
        slider.setRange(0, 100)
        slider.setFixedWidth(140)
        slider.setValue(int(probs[key]))
        slider.setAccessibleName(f"{title}占比滑块")
        spin = BrowserSpinBox(host)
        spin.setRange(0, 100)
        spin.setSuffix("%")
        spin.setKeyboardTracking(False)
        spin.setValue(int(probs[key]))
        spin.setAccessibleName(f"{title}占比")
        lock = QToolButton(host)
        lock.setCheckable(True)
        lock.setChecked(False)
        lock.setText("🔓")
        lock.setToolTip("锁定后调整其他项不会改变本项")
        lock.setAutoRaise(True)
        lock.setFixedWidth(28)
        lock.setCursor(Qt.CursorShape.PointingHandCursor)
        lock.setAccessibleName(f"锁定{title}")
        lock.toggled.connect(
            lambda checked, k=key: _on_behavior_prob_lock_toggled(host, k, checked)
        )
        slider.valueChanged.connect(
            lambda value, k=key: _on_behavior_prob_changed(host, k, int(value))
        )
        spin.valueChanged.connect(
            lambda value, k=key: _on_behavior_prob_changed(host, k, int(value))
        )
        host.behavior_prob_sliders[key] = slider
        host.behavior_prob_spins[key] = spin
        host.behavior_prob_locks[key] = lock
        container = QWidget(host)
        line = QHBoxLayout(container)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        line.addWidget(slider)
        line.addWidget(spin)
        line.addWidget(lock)
        behavior_rows.append(SettingRow(setting_key, title, hint, container))

    host.idle_early_exit_spin = BrowserDoubleSpinBox(host)
    host.idle_early_exit_spin.setRange(0.0, 60.0)
    host.idle_early_exit_spin.setSingleStep(0.5)
    host.idle_early_exit_spin.setDecimals(1)
    host.idle_early_exit_spin.setSuffix(" 秒")
    host.idle_early_exit_spin.setValue(float(_float_or_default(
        host.config.get("idle_early_exit_seconds", 4.5), 4.5, 0.0, 60.0
    )))
    behavior_rows.append(SettingRow(
        "idle_early_exit_seconds",
        "长待机提前切换",
        "待机动画超过该时长后提前切换；0 秒表示播完再切。",
        host.idle_early_exit_spin,
    ))

    host.behavior_prob_total_label = QLabel("总计 100%", host)
    host.behavior_prob_total_label.setObjectName("settingHint")
    host.behavior_prob_defaults_btn = QPushButton("恢复默认", host)
    host.behavior_prob_defaults_btn.clicked.connect(lambda: _reset_behavior_probs(host))
    behavior_footer = QWidget(host)
    behavior_footer_layout = QHBoxLayout(behavior_footer)
    behavior_footer_layout.setContentsMargins(16, 10, 16, 10)
    behavior_footer_layout.setSpacing(8)
    behavior_footer_layout.addWidget(host.behavior_prob_total_label)
    behavior_footer_layout.addStretch(1)
    behavior_footer_layout.addWidget(host.behavior_prob_defaults_btn)
    behavior_rows.append(behavior_footer)
    host.behavior_probability_rows = behavior_rows

    # ---- 碰撞触发互动概率
    host._collision_prob_syncing = False
    host._cursor_chase_syncing = False
    host.cuddle_prob_spins = {}
    host.bicker_prob_spins = {}
    host.bicker_prob_sliders = {}
    collision_rows: list[QWidget] = []
    for group, title, setting_key, hint in _COLLISION_PROB_META:
        default_bicker = _COLLISION_PROB_DEFAULTS[group]
        bicker_raw = host.config.get(setting_key, default_bicker)
        bicker = int(round(_float_or_default(
            bicker_raw, float(default_bicker), 0.0, 100.0
        )))
        bicker_val, cuddle_val = rebalance_binary_percent(bicker)
        cuddle_spin = BrowserSpinBox(host)
        cuddle_spin.setRange(0, 100)
        cuddle_spin.setSuffix("%")
        cuddle_spin.setKeyboardTracking(False)
        cuddle_spin.setValue(cuddle_val)
        cuddle_spin.setAccessibleName(f"{title}贴贴比例")
        bicker_spin = BrowserSpinBox(host)
        bicker_spin.setRange(0, 100)
        bicker_spin.setSuffix("%")
        bicker_spin.setKeyboardTracking(False)
        bicker_spin.setValue(bicker_val)
        bicker_spin.setAccessibleName(f"{title}互怼比例")
        slider = QSlider(Qt.Orientation.Horizontal, host)
        slider.setRange(0, 100)
        slider.setFixedWidth(120)
        slider.setValue(bicker_val)
        slider.setAccessibleName(f"{title}互怼占比滑块")
        slider.valueChanged.connect(
            lambda value, g=group: _on_bicker_value_changed(host, g, int(value))
        )
        bicker_spin.valueChanged.connect(
            lambda value, g=group: _on_bicker_value_changed(host, g, int(value))
        )
        cuddle_spin.valueChanged.connect(
            lambda value, g=group: _on_cuddle_value_changed(host, g, int(value))
        )
        host.cuddle_prob_spins[group] = cuddle_spin
        host.bicker_prob_spins[group] = bicker_spin
        host.bicker_prob_sliders[group] = slider
        container = QWidget(host)
        line = QHBoxLayout(container)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        line.addWidget(QLabel("贴贴", container))
        line.addWidget(cuddle_spin)
        line.addWidget(slider)
        line.addWidget(bicker_spin)
        line.addWidget(QLabel("互怼", container))
        collision_rows.append(SettingRow(setting_key, title, hint, container))

    host.collision_banter_cooldown_spin = BrowserDoubleSpinBox(host)
    host.collision_banter_cooldown_spin.setRange(0.0, 30.0)
    host.collision_banter_cooldown_spin.setSingleStep(0.1)
    host.collision_banter_cooldown_spin.setDecimals(1)
    host.collision_banter_cooldown_spin.setSuffix(" 秒")
    host.collision_banter_cooldown_spin.setValue(float(_float_or_default(
        host.config.get("collision_banter_cooldown_seconds", 0.8), 0.8, 0.0, 30.0
    )))
    collision_rows.append(SettingRow(
        "collision_banter_cooldown_seconds",
        "碰撞气泡防抖",
        "两次碰撞气泡之间的最短间隔，避免连续碰撞刷屏。",
        host.collision_banter_cooldown_spin,
    ))

    host.cursor_chase_check = ToggleSwitch(host)
    host.cursor_chase_check.setChecked(bool(host.config.get("cursor_chase_enabled", True)))
    collision_rows.append(SettingRow(
        "cursor_chase_enabled",
        "偶尔追逐鼠标",
        "开启后桌宠会偶尔追着鼠标光标跑。",
        host.cursor_chase_check,
    ))

    host.cursor_chase_min_spin = BrowserDoubleSpinBox(host)
    host.cursor_chase_max_spin = BrowserDoubleSpinBox(host)
    for spin in (host.cursor_chase_min_spin, host.cursor_chase_max_spin):
        spin.setRange(5.0, 600.0)
        spin.setSingleStep(1.0)
        spin.setDecimals(0)
        spin.setSuffix(" 秒")
    chase_min = float(_float_or_default(
        host.config.get("cursor_chase_min_interval", 25.0), 25.0, 5.0, 600.0
    ))
    chase_max = float(_float_or_default(
        host.config.get("cursor_chase_max_interval", 45.0), 45.0, 5.0, 600.0
    ))
    if chase_max < chase_min:
        chase_max = chase_min
    host.cursor_chase_min_spin.setValue(chase_min)
    host.cursor_chase_max_spin.setValue(chase_max)
    host.cursor_chase_min_spin.setAccessibleName("追鼠标最短触发间隔")
    host.cursor_chase_max_spin.setAccessibleName("追鼠标最长触发间隔")
    host.cursor_chase_min_spin.valueChanged.connect(
        lambda value: _on_chase_min_changed(host, float(value))
    )
    host.cursor_chase_max_spin.valueChanged.connect(
        lambda value: _on_chase_max_changed(host, float(value))
    )
    chase_container = QWidget(host)
    chase_line = QHBoxLayout(chase_container)
    chase_line.setContentsMargins(0, 0, 0, 0)
    chase_line.setSpacing(6)
    chase_line.addWidget(QLabel("最短", chase_container))
    chase_line.addWidget(host.cursor_chase_min_spin)
    chase_line.addWidget(QLabel("~", chase_container))
    chase_line.addWidget(QLabel("最长", chase_container))
    chase_line.addWidget(host.cursor_chase_max_spin)
    collision_rows.append(SettingRow(
        "cursor_chase_interval",
        "追鼠标触发间隔",
        "两次追鼠标之间的随机间隔范围。",
        chase_container,
    ))

    host.collision_prob_defaults_btn = QPushButton("恢复默认", host)
    host.collision_prob_defaults_btn.clicked.connect(lambda: _reset_collision_probs(host))
    collision_footer = QWidget(host)
    collision_footer_layout = QHBoxLayout(collision_footer)
    collision_footer_layout.setContentsMargins(16, 10, 16, 10)
    collision_footer_layout.addStretch(1)
    collision_footer_layout.addWidget(host.collision_prob_defaults_btn)
    collision_rows.append(collision_footer)
    host.collision_probability_rows = collision_rows


def _on_behavior_prob_lock_toggled(host, key: str, checked: bool) -> None:
    host.behavior_prob_locks[key].setText("🔒" if checked else "🔓")


def _on_behavior_prob_changed(host, key: str, value: int) -> None:
    if host._behavior_prob_syncing:
        return
    locked = {k for k, button in host.behavior_prob_locks.items() if button.isChecked()}
    try:
        host._behavior_prob_syncing = True
        updated = rebalance_group_percent(
            host._behavior_prob_values,
            key,
            int(value),
            locked=locked,
            absorb_order=host.behavior_prob_tracker.absorb_order(exclude=key),
        )
        host._behavior_prob_values = dict(updated)
        total = 0
        for k in _BEHAVIOR_PROB_KEYS:
            item_value = int(updated.get(k, host._behavior_prob_values.get(k, 0)))
            total += item_value
            host.behavior_prob_spins[k].setValue(item_value)
            host.behavior_prob_sliders[k].setValue(item_value)
        host.behavior_prob_total_label.setText(f"总计 {total}%")
    finally:
        host._behavior_prob_syncing = False
    host.behavior_prob_tracker.touch(key)


def _reset_behavior_probs(host) -> None:
    host._behavior_prob_syncing = True
    try:
        host._behavior_prob_values = dict(_BEHAVIOR_PROB_DEFAULTS)
        for key in _BEHAVIOR_PROB_KEYS:
            value = _BEHAVIOR_PROB_DEFAULTS[key]
            host.behavior_prob_spins[key].setValue(value)
            host.behavior_prob_sliders[key].setValue(value)
            host.behavior_prob_locks[key].setChecked(False)
            host.behavior_prob_locks[key].setText("🔓")
        host.idle_early_exit_spin.setValue(4.5)
        host.behavior_prob_total_label.setText("总计 100%")
    finally:
        host._behavior_prob_syncing = False
    host.behavior_prob_tracker = LruOrderTracker(_BEHAVIOR_PROB_KEYS)


def _on_bicker_value_changed(host, group: str, value: int) -> None:
    if host._collision_prob_syncing:
        return
    bicker_val, cuddle_val = rebalance_binary_percent(int(value))
    host._collision_prob_syncing = True
    try:
        host.bicker_prob_spins[group].setValue(bicker_val)
        host.bicker_prob_sliders[group].setValue(bicker_val)
        host.cuddle_prob_spins[group].setValue(cuddle_val)
    finally:
        host._collision_prob_syncing = False


def _on_cuddle_value_changed(host, group: str, value: int) -> None:
    if host._collision_prob_syncing:
        return
    cuddle_val, bicker_val = rebalance_binary_percent(int(value))
    host._collision_prob_syncing = True
    try:
        host.cuddle_prob_spins[group].setValue(cuddle_val)
        host.bicker_prob_spins[group].setValue(bicker_val)
        host.bicker_prob_sliders[group].setValue(bicker_val)
    finally:
        host._collision_prob_syncing = False


def _on_chase_min_changed(host, value: float) -> None:
    if host._cursor_chase_syncing:
        return
    if host.cursor_chase_max_spin.value() < value:
        host._cursor_chase_syncing = True
        try:
            host.cursor_chase_max_spin.setValue(value)
        finally:
            host._cursor_chase_syncing = False


def _on_chase_max_changed(host, value: float) -> None:
    if host._cursor_chase_syncing:
        return
    if host.cursor_chase_min_spin.value() > value:
        host._cursor_chase_syncing = True
        try:
            host.cursor_chase_min_spin.setValue(value)
        finally:
            host._cursor_chase_syncing = False


def _reset_collision_probs(host) -> None:
    host._collision_prob_syncing = True
    try:
        for group, _title, _setting_key, _hint in _COLLISION_PROB_META:
            bicker_val, cuddle_val = rebalance_binary_percent(
                _COLLISION_PROB_DEFAULTS[group]
            )
            host.cuddle_prob_spins[group].setValue(cuddle_val)
            host.bicker_prob_spins[group].setValue(bicker_val)
            host.bicker_prob_sliders[group].setValue(bicker_val)
        host.collision_banter_cooldown_spin.setValue(0.8)
        host.cursor_chase_check.setChecked(True)
    finally:
        host._collision_prob_syncing = False
    host._cursor_chase_syncing = True
    try:
        host.cursor_chase_min_spin.setValue(25.0)
        host.cursor_chase_max_spin.setValue(45.0)
    finally:
        host._cursor_chase_syncing = False


def save_probability_settings(host) -> None:
    """把行为概率与碰撞互动 12 个配置键写回 host.config（联动键整组原子写入防中间态重归一化）。"""
    config = host.config
    target = getattr(config, "_main", config)
    target_data = getattr(target, "data", None)

    behavior_updates = [
        (_BEHAVIOR_PROB_META[key][1], int(host.behavior_prob_spins[key].value()))
        for key in _BEHAVIOR_PROB_KEYS
    ]
    if isinstance(target_data, dict) and len(behavior_updates) > 1:
        for setting_key, val in behavior_updates[:-1]:
            target_data[setting_key] = val
        config.set(behavior_updates[-1][0], behavior_updates[-1][1])
    else:
        for setting_key, val in behavior_updates:
            config.set(setting_key, val)

    config.set("idle_early_exit_seconds", float(host.idle_early_exit_spin.value()))
    for group, _title, setting_key, _hint in _COLLISION_PROB_META:
        config.set(setting_key, int(host.bicker_prob_spins[group].value()))
    config.set(
        "collision_banter_cooldown_seconds",
        float(host.collision_banter_cooldown_spin.value()),
    )
    config.set("cursor_chase_enabled", bool(host.cursor_chase_check.isChecked()))
    chase_min = float(host.cursor_chase_min_spin.value())
    chase_max = float(host.cursor_chase_max_spin.value())
    if chase_max < chase_min:
        chase_max = chase_min
    if isinstance(target_data, dict):
        target_data["cursor_chase_min_interval"] = chase_min
        config.set("cursor_chase_max_interval", chase_max)
    else:
        config.set("cursor_chase_min_interval", chase_min)
        config.set("cursor_chase_max_interval", chase_max)


# ------------------------------------------------------------ 灵动岛联动控制器


def _update_island_controls(host, enabled: bool) -> None:
    host._set_setting_rows_visible((
        "dynamic_island_icon", "dynamic_island_name", "dynamic_island_info",
        "dynamic_island_status", "dynamic_island_info_mode",
        "dynamic_island_style", "dynamic_island_opacity", "dynamic_island_accent",
        "dynamic_island_icon_value",
        "dynamic_island_custom_text", "dynamic_island_click_action",
        "dynamic_island_event_effects", "dynamic_island_edge_dock",
        "dynamic_island_collision", "dynamic_island_hidden_chat",
    ), enabled, dependency="island_enabled")
    _update_island_icon_controls(host, host.island_icon_check.isChecked())
    _update_island_info_controls(host, host.island_info_check.isChecked())


def _update_island_icon_controls(host, enabled: bool) -> None:
    host._set_setting_rows_visible(
        ("dynamic_island_icon_value",),
        enabled,
        dependency="island_show_icon",
    )


def _update_island_info_controls(host, enabled: bool) -> None:
    host._set_setting_rows_visible(
        ("dynamic_island_info_mode", "dynamic_island_custom_text"),
        enabled,
        dependency="island_show_info",
    )
    _update_island_custom_text(host)


def _update_island_custom_text(host, _index: int | None = None) -> None:
    host._set_setting_rows_visible(
        ("dynamic_island_custom_text",),
        host.island_info_mode_select.currentData() == "custom",
        dependency="island_info_mode",
    )


# ------------------------------------------------------------ 台词模板控制器
# 从 ModernSettingsDialog 外迁（host-based）：逻辑以 host 为参数驻留本模块，
# 对话框保留同名薄委托方法，兼容既有调用与测试 patch（tests 直接调
# dialog._import_dialogue_template_json / _current_dialogue_template 等）。


def _dialogue_flush_scope(host, scope: str | None = None) -> None:
    """把当前编辑区的文本快照写回 scope buffer（切换/保存前调用）。

    scope 缺省取内部追踪的当前层（host._dialogue_scope），而不是
    select.currentData()——切换信号触发时下拉已是新值，用它 flush 会把
    编辑内容误写进目标层。
    """
    if not hasattr(host, "dialogue_scope_select") or not hasattr(host, "dialogue_phrase_edits"):
        return
    scope = host._dialogue_scope if scope is None else scope
    host._dialogue_scope_buffer[str(scope)] = {
        key: edit.toPlainText() for key, edit in host.dialogue_phrase_edits.items()
    }


def _load_dialogue_scope_into_editors(host, scope: str) -> None:
    """把某层缓冲载入全部编辑框（未配置的事件留空 = 沿用 global/内置）。"""
    buf = host._dialogue_scope_buffer.get(scope) or {}
    for key, edit in host.dialogue_phrase_edits.items():
        edit.setPlainText(str(buf.get(key, "") or ""))


def _apply_dialogue_scope_rows(host) -> None:
    """Agent 专属层只显示该层可定制（Agent 路由）事件，公共事件行隐藏。

    global 层（""）显示全部事件。行尚未构建（对话框 __init__ 中途）时静默跳过。
    """
    scope = str(getattr(host, "_dialogue_scope", "") or "")
    if not hasattr(host, "dialogue_phrase_edits"):
        return
    show_all = scope == ""
    for key in host.dialogue_phrase_edits:
        row = host.findChild(SettingRow, f"settingRow_dialogue_{key}")
        if row is None:
            continue
        if show_all:
            row.setVisible(True)
            continue
        if key in PUBLIC_DIALOGUE_EVENTS:
            row.setVisible(False)


def _on_dialogue_scope_changed(host, index: int) -> None:
    """切换 global/某 Agent 专属文案编辑层：flush 当前层后载入目标层内容。"""
    if not hasattr(host, "dialogue_scope_select"):
        return
    _dialogue_flush_scope(host)
    target = str(host.dialogue_scope_select.currentData() or "")
    host._dialogue_scope = target
    _load_dialogue_scope_into_editors(host, target)
    _apply_dialogue_scope_rows(host)


def _dialogue_scope_values(host, scope: str) -> dict[str, list[str]]:
    """scope buffer 某层的非空事件 → list[str]（供保存/导出）。"""
    buf = host._dialogue_scope_buffer.get(scope) or {}
    return {
        key: [line.strip() for line in str(text).splitlines() if line.strip()]
        for key, text in buf.items()
        if str(text or "").strip()
    }


def _dialogue_phrase_values(host) -> dict[str, list[str]]:
    return _dialogue_scope_values(host, "")


def _current_dialogue_template(host) -> dict:
    # 导出 = 纯字段参考模板：phrases 一律留空（不携带当前已配置的台词），
    # 供 AI 依角色卡从零撰写；当前台词如需备份请直接复制编辑框内容。
    # agents：为「全部 Agent（含自定义）」各生成一层事件脚手架（值空 = 沿用
    # global/内置），让 AI 能逐个 Agent 单独配台词。
    agent_keys = [
        str(host.dialogue_scope_select.itemData(index) or "")
        for index in range(host.dialogue_scope_select.count())
    ]
    agent_keys = [key for key in agent_keys if key]
    return build_persona_template({
        "dialogue_mode": host.dialogue_mode_select.currentData() or "legacy",
        "dialogue_phrases": {},
    }, agent_keys=agent_keys or None)


def _export_dialogue_template(host) -> None:
    """Export the complete current template to the clipboard (no file dialog)."""
    try:
        clipboard = QApplication.clipboard()
        if clipboard is None:
            raise RuntimeError("系统剪贴板不可用")
        clipboard.setText(json.dumps(_current_dialogue_template(host), ensure_ascii=False, indent=2) + "\n")
    except Exception as exc:
        QMessageBox.warning(host, "导出失败", f"无法写入系统剪贴板：{exc}")
        return
    QMessageBox.information(
        host, "导出成功",
        "模板已复制到剪贴板：可直接粘贴给 AI 依角色卡改写，"
        "或粘贴回「导入模板」输入框一键导回。",
    )


def _import_dialogue_template_json(host) -> None:
    """Import a complete persona template from the inline JSON editor."""
    raw = host.dialogue_template_import_edit.toPlainText().strip()
    if not raw:
        QMessageBox.warning(host, "导入失败", "请先粘贴 JSON 模板。")
        return
    try:
        document = json.loads(raw)
        if not isinstance(document, dict):
            raise ValueError("模板根节点必须是 JSON 对象")
        template_name = str(document.get("template", "") or "")
        if template_name and not template_name.startswith("persona-phrases/"):
            raise ValueError("不是兼容的 persona-phrases 模板")
        phrases = document.get("phrases")
        if not isinstance(phrases, dict):
            phrases = document.get("dialogue_phrases")
        if not isinstance(phrases, dict):
            raise ValueError("模板缺少 phrases 对象")
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        QMessageBox.warning(host, "导入失败", f"JSON 模板无效：{exc}")
        return
    for key, edit in host.dialogue_phrase_edits.items():
        value = phrases.get(key, "")
        if isinstance(value, list):
            edit.setPlainText("\n".join(str(item) for item in value if isinstance(item, str)))
        elif value is not None:
            edit.setPlainText(str(value))
    # entries[].phrases 兜底：顶层 phrases 缺失/为空的 key 用 entries 补齐
    #（顶层有内容时以顶层为准，不被 entries 覆盖）。
    entries = document.get("entries")
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            edit = host.dialogue_phrase_edits.get(str(entry.get("key") or "").strip())
            if edit is None:
                continue
            current = phrases.get(entry["key"])
            has_top = (
                (isinstance(current, list) and any(isinstance(i, str) and i.strip() for i in current))
                or (isinstance(current, str) and current.strip())
            )
            if has_top or edit.toPlainText().strip():
                continue
            value = entry.get("phrases")
            if isinstance(value, list):
                text = "\n".join(str(item) for item in value if isinstance(item, str) and item.strip())
                if text:
                    edit.setPlainText(text)
    host.dialogue_mode_select.setCurrentData("custom")
    # agents delta（整体导入）：写入 scope buffer，供切换专属层编辑
    _dialogue_flush_scope(host)
    raw_agents = document.get("agents")
    if isinstance(raw_agents, dict):
        for agent_key, agent_events in raw_agents.items():
            if not isinstance(agent_events, dict):
                continue
            host._dialogue_scope_buffer[str(agent_key)] = {
                str(k): ("\n".join(str(i) for i in v) if isinstance(v, list) else str(v or ""))
                for k, v in agent_events.items()
            }
    host.dialogue_template_import_edit.clear()
    QMessageBox.information(host, "导入成功", "已导入全部弹窗内容模板；点击“保存并退出”后生效。")
