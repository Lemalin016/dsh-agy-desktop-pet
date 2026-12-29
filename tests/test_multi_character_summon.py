# -*- coding: utf-8 -*-
"""方案 B 多角色召唤 / 同类守护回归（TDD）。

覆盖四组契约：
1. ``allocate_slot_for_character``：复活同角色旧档、空白槽、损坏槽跳过、
   不覆盖别角色、满容量报错、无配置目录回退；
2. ``OverlayShell`` 托盘：动态角色列表（含别名）、0 宠指定角色召唤、
   坏 slot0 降级提示、逐只标题按显示名、退出全部清场保档且不退出应用；
3. overlay + ``SpriteMenuFacade``：无「切换角色」子菜单、保留重命名并刷新托盘、
   同类召唤克隆同角色并处理继承/独立尺寸、只退出同角色其他只；
4. ``CMD_EXIT_ALL_PETS`` 消费与设置页子宠身份按钮；旧 ``CMD_EXIT_SPAWNED_PETS``
   指令保持兼容。

时序纪律：菜单延迟派发用真实 Qt 事件循环 + 有界谓词轮询，不使用固定 sleep。
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

import pet.catalog as catalog
import pet.sprite_menu_facade as facade_mod
import tests.test_sprite_menu_facade as fac
from pet import overlay_settings_command as cmd
from pet import pet_profiles
from pet.config import APP_DIR_NAME, Config
from pet.modern_settings_dialog import ModernSettingsDialog
from pet.sprite_menu_facade import SpriteMenuFacade, build_sprite_full_menu
from tests.test_overlay_spawn import _make_persistent_shell

app = QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 通用工具
def _iter_menu_actions(container):
    for action in container.actions():
        if action.isSeparator():
            continue
        yield action
        submenu = action.menu()
        if submenu is not None:
            yield from _iter_menu_actions(submenu)


def _menu_labels(container) -> list[str]:
    return [action.text() for action in _iter_menu_actions(container)]


def _menu_find(container, label: str):
    for action in _iter_menu_actions(container):
        if action.text() == label:
            return action
    raise AssertionError(
        f"菜单缺项 {label!r}；实际 = {_menu_labels(container)}")


def _tray_menu(shell):
    assert shell.tray is not None, "测试环境应能建出托盘对象"
    menu = shell.tray.contextMenu()
    assert menu is not None
    return menu


def _wait_until(predicate, *, timeout_ms: int = 5000) -> bool:
    """在真实 Qt 事件循环里轮询谓词，直到成立或超时（不固定 sleep）。"""
    if predicate():
        return True
    loop = QEventLoop()
    poll = QTimer()
    poll.setInterval(10)
    poll.timeout.connect(lambda: loop.quit() if predicate() else None)
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(loop.quit)
    poll.start()
    deadline.start(timeout_ms)
    loop.exec()
    poll.stop()
    deadline.stop()
    return bool(predicate())


def _teardown(shell) -> None:
    try:
        shell._teardown_settings_command_watch()
    finally:
        shell._delete_runtime_marker()
        tray = getattr(shell, "tray", None)
        if tray is not None:
            tray.hide()


def _prepare_shell_libraries(shell) -> None:
    """子宠建库走真实 RichLibrary 轻工厂（异角色也拿到完整 sprite 素材面）。"""
    shell._instance._create_library = lambda _character_id: fac.RichLibrary()


# ================================================================ 1. 槽位分配
def test_allocate_reuses_smallest_same_character_profile_even_if_active(tmp_path):
    config_dir = tmp_path / "cfg"
    config_dir.mkdir()
    assert pet_profiles.write_profile_settings(
        config_dir, 0, {"character": "dsh1"}).ok
    assert pet_profiles.write_profile_settings(
        config_dir, 1, {"character": "cat"}).ok
    assert pet_profiles.write_profile_settings(
        config_dir, 4, {"character": "cat"}).ok

    # cat 的唯一永久主槽是编号最小的 slot 1（即便已活跃也不另开第二主槽）；
    # 历史重复旧档 slot 4 只在启动 reconcile 时清理，这里永不优先选它。
    slot = pet_profiles.allocate_slot_for_character(
        config_dir, "cat", active_slots=(0, 1))
    assert slot == 1


def test_allocate_falls_back_to_smallest_blank_without_same_character_profile(tmp_path):
    config_dir = tmp_path / "cfg"
    config_dir.mkdir()
    assert pet_profiles.write_profile_settings(
        config_dir, 0, {"character": "dsh1"}).ok
    assert pet_profiles.write_profile_settings(
        config_dir, 1, {"character": "cat"}).ok

    slot = pet_profiles.allocate_slot_for_character(
        config_dir, "dog", active_slots=(0,))
    assert slot == 2, "无同角色旧档时取最小空白槽（跳过已有别角色档案的 slot 1）"
    assert pet_profiles.read_slot_profile(config_dir, 1).data.get("character") == "cat"


def test_allocate_skips_corrupt_profile_without_overwriting(tmp_path):
    config_dir = tmp_path / "cfg"
    config_dir.mkdir()
    assert pet_profiles.write_profile_settings(
        config_dir, 0, {"character": "dsh1"}).ok
    broken = pet_profiles.slot_profile_path(config_dir, 1)
    broken.write_bytes(b'{"version": 4, broken')
    before = broken.read_bytes()

    slot = pet_profiles.allocate_slot_for_character(
        config_dir, "cat", active_slots=(0,))
    assert slot == 2, "损坏槽既不复活也不覆盖，跳到下一个空白槽"
    assert broken.read_bytes() == before, "坏档一个字节都不许动"


def test_allocate_never_overwrites_inactive_other_character_profile(tmp_path):
    config_dir = tmp_path / "cfg"
    config_dir.mkdir()
    assert pet_profiles.write_profile_settings(
        config_dir, 0, {"character": "dsh1"}).ok
    assert pet_profiles.write_profile_settings(
        config_dir, 1, {"character": "cat"}).ok

    assert pet_profiles.allocate_slot_for_character(
        config_dir, "dog", active_slots=(0,)) == 2
    with pytest.raises(pet_profiles.CapacityFullError):
        pet_profiles.allocate_slot_for_character(
            config_dir, "dog", active_slots=(0,), max_slot=1)
    profile = pet_profiles.read_slot_profile(config_dir, 1)
    assert profile.status == "ok"
    assert profile.data.get("character") == "cat"
    assert pet_profiles.slot_profile_exists(config_dir, 2) is False


def test_allocate_raises_capacity_full_when_all_slots_are_active(tmp_path):
    config_dir = tmp_path / "cfg"
    config_dir.mkdir()
    with pytest.raises(pet_profiles.CapacityFullError):
        pet_profiles.allocate_slot_for_character(
            config_dir, "cat", active_slots=range(0, 4), max_slot=3)


def test_allocate_without_config_dir_falls_back_to_plain_active_slots():
    assert pet_profiles.allocate_slot_for_character(
        None, "cat", active_slots=(0, 2), max_slot=4) == 1
    assert pet_profiles.allocate_slot_for_character(
        "", "cat", active_slots=(0, 2), max_slot=4) == 1
    with pytest.raises(pet_profiles.CapacityFullError):
        pet_profiles.allocate_slot_for_character(
            None, "cat", active_slots=(0, 1), max_slot=1)


# ================================================================ 2. OverlayShell 托盘
def test_tray_summon_submenu_lists_all_available_characters_with_aliases(
        tmp_path, monkeypatch):
    monkeypatch.setattr(
        catalog, "list_available_characters", lambda: ["dsh1", "cat", "dog"])
    shell, _ = _make_persistent_shell(tmp_path)
    try:
        shell._config.set_character_alias("dsh1", "肥鱼")
        shell._config.set_character_alias("cat", "极其猫")
        shell._refresh_tray_menu()
        menu = _tray_menu(shell)
        assert "召唤桌宠" in [a.text() for a in menu.actions()]
        summon = _menu_find(menu, "召唤桌宠")
        assert summon.menu() is not None
        entries = [a for a in summon.menu().actions() if not a.isSeparator()]
        assert [a.text() for a in entries] == ["肥鱼", "极其猫", "dog"]
        assert all(a.isEnabled() for a in entries)
        assert "生小肥鱼" not in _menu_labels(menu), "旧召唤文案不得残留"
    finally:
        _teardown(shell)


def test_tray_zero_pets_can_summon_specific_character_and_exit_all_disabled(
        tmp_path, monkeypatch):
    directory = tmp_path / APP_DIR_NAME
    directory.mkdir(parents=True, exist_ok=True)
    assert pet_profiles.write_profile_settings(
        directory, 0, {"character": "dsh1"}).ok
    assert pet_profiles.save_active_set(directory, []).ok
    monkeypatch.setattr(
        catalog, "list_available_characters", lambda: ["dsh1", "cat"])

    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    try:
        assert shell.sprite is None and shell._spawned == []
        menu = _tray_menu(shell)
        assert _menu_find(menu, "退出全部桌宠").isEnabled() is False, "0 宠时禁用"
        summon = _menu_find(menu, "召唤桌宠").menu()
        cat = _menu_find(summon, "cat")
        assert cat.isEnabled() is True
        cat.trigger()
        assert shell._spawned == [], "托盘动作必须延后到菜单关闭后"
        assert _wait_until(lambda: len(shell._spawned) == 1)
        sprite = shell._spawned[0]
        assert shell._sprite_character_id(sprite) == "cat"
        assert shell._spawned_slots[sprite] == 1
        assert shell.sprite is None
    finally:
        _teardown(shell)


def test_tray_can_summon_other_character_when_slot0_is_corrupt_with_diagnosis(
        tmp_path, monkeypatch):
    directory = tmp_path / APP_DIR_NAME
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "config.json").write_text('{"version": 4}', encoding="utf-8")
    broken = pet_profiles.slot_profile_path(directory, 0)
    broken.write_bytes(b'{"version": 4, "character": "dsh1", broken')
    before = broken.read_bytes()
    monkeypatch.setattr(
        catalog, "list_available_characters", lambda: ["dsh1", "cat"])

    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    try:
        assert shell.sprite is None, "坏 slot0 只降级该槽"
        diagnosis = f"slot0 档案损坏，已跳过并保留原文件：{broken}"
        shell.announce_slot0_profile_problem(diagnosis)
        shell._refresh_tray_menu()
        menu = _tray_menu(shell)
        diag = _menu_find(menu, "slot0 档案损坏（见日志）")
        assert diag.isEnabled() is False
        assert diag.toolTip() == diagnosis
        assert str(broken) in diag.toolTip()

        cat = _menu_find(_menu_find(menu, "召唤桌宠").menu(), "cat")
        cat.trigger()
        assert _wait_until(lambda: len(shell._spawned) == 1)
        sprite = shell._spawned[0]
        assert shell._sprite_character_id(sprite) == "cat"
        assert shell._spawned_slots[sprite] == 1, "跳过损坏的 slot-0，不覆盖"
        assert broken.read_bytes() == before
        refreshed = _tray_menu(shell)
        assert str(broken) in _menu_find(
            refreshed, "slot0 档案损坏（见日志）").toolTip()
    finally:
        _teardown(shell)


def test_tray_per_pet_submenu_titles_use_character_display_names(tmp_path):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    try:
        shell._config.set_character_alias("dsh1", "肥鱼")
        shell._config.set_character_alias("cat", "极其猫")
        shell.spawn_pet(character_id="cat")
        child = shell._spawned[0]
        assert shell._spawned_slots[child] == 1

        menu = _tray_menu(shell)
        submenu_titles = [
            a.text() for a in menu.actions()
            if a.menu() is not None and "[" in a.text()
        ]
        assert "肥鱼 [slot-0]" in submenu_titles
        assert "极其猫 [slot-1]" in submenu_titles
        assert "小肥鱼 [slot-1]" not in submenu_titles
    finally:
        _teardown(shell)


def test_tray_exit_all_clears_every_pet_preserves_profiles_and_does_not_quit(
        tmp_path, monkeypatch):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    quits: list = []
    monkeypatch.setattr(shell.app, "quit", lambda *a, **k: quits.append(1))
    try:
        shell.spawn_pet(character_id="cat")
        assert shell.spawn_pet(character_id="dsh1") is shell.sprite, (
            "同角色主槽已活跃：不再分配第二个 dsh1 主槽，返回已有主宠")
        directory = shell._spawn_config_dir()
        expected = {0: "dsh1", 1: "cat"}
        assert len(shell._all_sprites()) == 2
        for slot, character in expected.items():
            assert pet_profiles.read_slot_profile(
                directory, slot).data.get("character") == character

        exit_all = _menu_find(_tray_menu(shell), "退出全部桌宠")
        assert exit_all.isEnabled() is True
        exit_all.trigger()
        assert len(shell._all_sprites()) == 2, "托盘动作必须延后到菜单关闭后"
        assert _wait_until(lambda: shell._all_sprites() == [])
        assert shell.sprite is None and shell._spawned == []
        assert shell._active_slots() == []
        assert pet_profiles.load_active_set(directory).slots == ()
        assert quits == [], "退出全部桌宠不等于退出应用"
        assert _menu_find(_tray_menu(shell), "退出全部桌宠").isEnabled() is False
        for slot, character in expected.items():
            profile = pet_profiles.read_slot_profile(directory, slot)
            assert profile.exists and profile.status == "ok", "档案必须保留"
            assert profile.data.get("character") == character
    finally:
        _teardown(shell)


# ================================================================ 3. overlay 菜单 + facade
@pytest.mark.usefixtures("synthetic_dsh1_env")
def test_overlay_context_menu_renames_character_and_refreshes_tray(
        tmp_path, monkeypatch):
    shell, _ = _make_persistent_shell(tmp_path)
    try:
        menu = build_sprite_full_menu(shell, shell.sprite)
        labels = _menu_labels(menu)
        assert "切换角色" not in labels, "overlay 不再出现「切换角色」子菜单"
        rename = _menu_find(menu, "重命名当前角色…")
        assert rename.menu() is None
        monkeypatch.setattr(
            facade_mod.QInputDialog, "getText", lambda *a, **k: ("肥鱼", True))
        rename.trigger()
        assert shell._config.character_alias("dsh1") == "肥鱼"

        tray = _tray_menu(shell)
        submenu_titles = [a.text() for a in tray.actions() if a.menu() is not None]
        assert "肥鱼 [slot-0]" in submenu_titles, "重命名后托盘逐只标题必须刷新"
        summon = _menu_find(tray, "召唤桌宠").menu()
        assert "肥鱼" in [
            a.text() for a in summon.actions() if not a.isSeparator()]

        rebuilt = build_sprite_full_menu(shell, shell.sprite)
        assert "再来一只肥鱼" in _menu_labels(rebuilt)
        assert "重命名当前角色…" in _menu_labels(rebuilt)
    finally:
        _teardown(shell)


def _make_cat_shell(tmp_path, *, inherit_size: bool, spawn_scale: float = 0.33,
                    cat_scale: float = 0.42):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    shell._config.set_character_alias("cat", "极其猫")
    shell._config.set("spawn_inherit_size", inherit_size)
    shell._config.set("spawn_scale", spawn_scale)
    shell._config.save()
    shell.spawn_pet(character_id="cat")
    cat = shell._spawned[0]
    assert shell._spawned_slots[cat] == 1
    assert shell._sprite_character_id(cat) == "cat"

    # 主宠和发起方 cat 设成三个互不相同的尺寸，区分继承的是谁。
    shell.persist_sprite_setting(shell.sprite, "scale", 0.8)
    shell.sprite.scale = 0.8
    assert SpriteMenuFacade(shell, cat).change_scale(cat_scale) is True
    assert cat.scale == pytest.approx(cat_scale)
    return shell, cat


def test_same_character_summon_allocates_child_slot_and_inherits_parent_scale(tmp_path):
    shell, cat = _make_cat_shell(tmp_path, inherit_size=True, cat_scale=0.42)
    try:
        menu = build_sprite_full_menu(shell, cat)
        action = _menu_find(menu, "再来一只极其猫")
        action.trigger()
        assert len(shell._spawned) == 2
        new = next(sprite for sprite in shell._spawned if sprite is not cat)
        assert shell._sprite_character_id(new) == "cat", "克隆的是发起方角色，不是主宠"
        assert shell._spawned_slots[new] == "1-0", "在所属主槽 1 下分配最小空子槽"
        assert new is not shell.sprite
        assert new.scale == pytest.approx(0.42), "继承所属主槽 cat 当前的 scale"
        assert new.scale != pytest.approx(shell.sprite.scale)
        assert shell._sprite_character_id(shell.sprite) == "dsh1"
        assert pet_profiles.slot_profile_exists(
            shell._spawn_config_dir(), "1-0")
    finally:
        _teardown(shell)


def test_same_character_summon_uses_spawn_scale_when_inherit_disabled(tmp_path):
    shell, cat = _make_cat_shell(
        tmp_path, inherit_size=False, spawn_scale=0.33, cat_scale=0.42)
    try:
        menu = build_sprite_full_menu(shell, cat)
        _menu_find(menu, "再来一只极其猫").trigger()
        assert len(shell._spawned) == 2
        new = next(sprite for sprite in shell._spawned if sprite is not cat)
        assert shell._sprite_character_id(new) == "cat"
        assert shell._spawned_slots[new] == "1-0"
        assert new.scale == pytest.approx(0.33), "关闭继承后使用 spawn_scale"
        assert new.scale != pytest.approx(cat.scale)
    finally:
        _teardown(shell)


def test_overlay_exit_other_same_character_only_removes_matching_siblings(tmp_path):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    try:
        shell._config.set_character_alias("cat", "极其猫")
        shell.spawn_pet(character_id="cat")
        directory = shell._spawn_config_dir()
        main_shen = shell.sprite
        cat_one = shell._sprite_for_slot(1)
        cat_two = shell.spawn_pet(source_sprite=cat_one)
        shen_child = shell.spawn_pet(source_sprite=main_shen)
        assert cat_one is not None and cat_two is not None
        assert shen_child is not None
        assert shell._sprite_character_id(cat_one) == "cat"
        assert shell._sprite_character_id(cat_two) == "cat"
        assert shell._sprite_character_id(shen_child) == "dsh1"
        assert shell._sprite_character_id(main_shen) == "dsh1"
        assert shell._spawned_slots[cat_two] == "1-0"
        assert shell._spawned_slots[shen_child] == "0-0"
        profiles_before = {
            slot: pet_profiles.read_slot_profile(directory, slot).data.get("character")
            for slot in (0, 1)
        }

        menu = build_sprite_full_menu(shell, cat_one)
        labels = _menu_labels(menu)
        assert "切换角色" not in labels
        assert "重命名当前角色…" in labels
        exit_other = _menu_find(menu, "退出其他极其猫")
        assert exit_other.isEnabled() is True
        exit_other.trigger()

        assert shell.sprite is main_shen
        assert shell._sprite_for_slot(1) is cat_one
        assert shell._sprite_for_slot("0-0") is shen_child
        assert shell._sprite_for_slot("1-0") is None, "只退出另一只极其猫"
        assert cat_two not in shell._spawned
        assert shell._active_slots() == [0, "0-0", 1]
        assert shell._sprite_character_id(main_shen) == "dsh1"
        assert shell._sprite_character_id(shen_child) == "dsh1"
        assert shell._sprite_character_id(cat_one) == "cat"
        for slot in (0, 1):
            data = pet_profiles.read_slot_profile(directory, slot).data
            assert data.get("character") == profiles_before[slot]
        removed_profile = pet_profiles.read_slot_profile(directory, "1-0")
        assert not removed_profile.exists, "显式退出子槽立即删除其临时档案"
        assert pet_profiles.read_slot_profile(directory, "0-0").exists, (
            "别的角色的子槽档案不受牵连")

        menu_after = build_sprite_full_menu(shell, cat_one)
        disabled = _menu_find(menu_after, "退出其他极其猫")
        assert disabled.isEnabled() is False, "只剩 1 只 cat 时禁用"
        assert disabled.toolTip(), "禁用项必须带 tooltip"
        assert "极其猫" in disabled.toolTip()
    finally:
        _teardown(shell)


# ================================================================ 4. 指令与设置页
def test_consume_exit_all_pets_clears_every_pet_and_preserves_profiles(
        tmp_path, monkeypatch):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    quits: list = []
    monkeypatch.setattr(shell.app, "quit", lambda *a, **k: quits.append(1))
    try:
        shell.spawn_pet(character_id="cat")
        shell.spawn_pet(character_id="dsh1")
        directory = shell._spawn_config_dir()
        expected = {0: "dsh1", 1: "cat"}
        assert len(shell._all_sprites()) == 2
        assert cmd.write_command(
            directory, cmd.CMD_EXIT_ALL_PETS, target=None) is True
        shell._consume_settings_command()

        assert shell.sprite is None
        assert shell._spawned == []
        assert shell._all_sprites() == []
        assert shell.overlay.sprites == []
        assert shell._active_slots() == []
        assert pet_profiles.load_active_set(directory).slots == ()
        assert not cmd.command_path(directory).exists()
        assert quits == []
        for slot, character in expected.items():
            profile = pet_profiles.read_slot_profile(directory, slot)
            assert profile.exists and profile.status == "ok"
            assert profile.data.get("character") == character
    finally:
        _teardown(shell)


def test_legacy_exit_spawned_pets_command_remains_compatible(tmp_path):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    try:
        shell.spawn_pet(character_id="cat")
        directory = shell._spawn_config_dir()
        assert cmd.write_command(
            directory, cmd.CMD_EXIT_SPAWNED_PETS, target=None) is True
        shell._consume_settings_command()
        assert shell.sprite is not None, "旧指令只退子宠，保留主宠"
        assert shell._sprite_character_id(shell.sprite) == "dsh1"
        assert shell._spawned == []
        assert shell._active_slots() == [0]
        assert pet_profiles.read_slot_profile(directory, 1).exists
        assert not cmd.command_path(directory).exists()
    finally:
        _teardown(shell)


def test_settings_exit_all_button_enabled_for_child_identity_and_writes_exit_all(
        tmp_path):
    for index, instance_id in enumerate(("slot-0", "slot-1")):
        cfg = Config(
            base=tmp_path / f"settings-{index}", instance_id=instance_id)
        dialog = ModernSettingsDialog(cfg, include_ai=False, standalone=True)
        try:
            assert dialog.clear_spawned_pets_btn.isEnabled() is True
            dialog.clear_spawned_pets_btn.click()
            assert cmd.command_path(cfg.dir).exists()
            command = cmd.read_command(cfg.dir)
            assert command is not None
            assert command["command"] == cmd.CMD_EXIT_ALL_PETS
            assert command["target"] is None
        finally:
            dialog.deleteLater()
            app.processEvents()
            cmd.command_path(cfg.dir).unlink(missing_ok=True)
