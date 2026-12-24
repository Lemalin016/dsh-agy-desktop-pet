# -*- coding: utf-8 -*-
"""Wave B2：永久主槽 ``slot-N`` + 临时子槽 ``slot-N-M`` 生命周期回归。

覆盖六组契约：
1. 托盘召唤唯一永久主槽、退出保留主档、再召复活继承、同角色活跃时不另开第二个；
2. 启动清理历史同角色重复非活跃主槽旧档（保留最小编号，删多余旧档）；
3. 主宠/子宠右键「再来一只」都分配所属主槽最小空号子槽（无子子槽），
   且一律克隆所属主槽当前设置（子宠改过自己的设置也不影响新子宠继承主宠）；
4. 程序正常重启保留并恢复活跃子槽及其独立设置/几何；
5. 显式退出单只子宠 / 退出其他同类 / 退出全部桌宠 / clear_spawned_pets /
   设置指令退出均立即删除临时档案并释放子槽号复用；
6. 退出主宠及角色卸载（``_exit_character_sprites``）均连带退出全部
   ``slot-N-*`` 子槽并删除其子档，保留主档、不晋升其它主槽。

纪律：offscreen，真 ``OverlayShell`` + 真 ``Config`` 落盘；不 sleep、不赌目录顺序。
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication

import pet.catalog as catalog
import tests.test_sprite_menu_facade as fac
from pet import overlay_settings_command as cmd
from pet import pet_profiles
from pet.config import APP_DIR_NAME, Config
from pet.sprite_menu_facade import SpriteMenuFacade, build_sprite_full_menu
from tests.test_overlay_spawn import _make_persistent_shell

app = QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 通用工具
def _iter_actions(container):
    for action in container.actions():
        if action.isSeparator():
            continue
        yield action
        submenu = action.menu()
        if submenu is not None:
            yield from _iter_actions(submenu)


def _find_action(container, label: str):
    for action in _iter_actions(container):
        if action.text() == label:
            return action
    labels = [action.text() for action in _iter_actions(container)]
    raise AssertionError(f"菜单缺项 {label!r}；实际 = {labels}")


def _prepare_shell_libraries(shell) -> None:
    """子宠/新主槽建库走真实 RichLibrary 轻工厂（异角色也有完整素材面）。"""
    shell._instance._create_library = lambda _character_id: fac.RichLibrary()


def _teardown(shell) -> None:
    try:
        shell._teardown_settings_command_watch()
    finally:
        try:
            shell._delete_runtime_marker()
        except Exception:
            pass
        tray = getattr(shell, "tray", None)
        if tray is not None:
            tray.hide()


# ================================================================ 1. 永久主槽
def test_tray_summon_unique_main_slot_resurrects_and_same_active_role_not_duplicated(
        tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "list_available_characters", lambda: ["dsh1", "cat"])
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    directory = shell._spawn_config_dir()
    try:
        # slot0 已是活跃的 dsh1；从未召唤过的 cat 按次序分配最小空主槽 slot-1。
        cat = shell.spawn_pet(character_id="cat")
        assert cat is not None
        assert shell._sprite_for_slot(1) is cat
        assert shell._spawned_slots[cat] == 1
        profile = pet_profiles.read_slot_profile(directory, 1)
        assert profile.status == "ok" and profile.data.get("character") == "cat"
        assert pet_profiles.load_active_set(directory).slots == (0, 1)

        # 同角色主槽已活跃：不得分配第二个同角色主槽，直接返回已活跃主宠。
        again = shell.spawn_pet(character_id="cat")
        assert again is cat
        assert shell._active_slots() == [0, 1]
        assert len(shell._all_sprites()) == 2
        assert not pet_profiles.slot_profile_exists(directory, 2)

        # 记下该主槽自己的设置，退出主角色后永久档应保留。
        assert shell.persist_sprite_setting(cat, "playback_speed", 1.7) is True
        assert shell.exit_pet(cat) is True
        assert shell._active_slots() == [0]
        assert shell._sprite_for_slot(1) is None
        kept = pet_profiles.read_slot_profile(directory, 1)
        assert kept.exists and kept.status == "ok", "退出主角色保留永久主档"
        assert kept.data.get("character") == "cat"

        # 再次召唤：复活原永久主槽 slot-1（不另开 slot-2）并继承其设置。
        reborn = shell.spawn_pet(character_id="cat")
        assert reborn is not None and reborn is not cat
        assert shell._sprite_for_slot(1) is reborn
        assert shell._sprite_for_slot(2) is None
        assert reborn.playback_speed == pytest.approx(1.7)
        assert shell._sprite_character_id(reborn) == "cat"
        assert pet_profiles.load_active_set(directory).slots == (0, 1)
    finally:
        _teardown(shell)


def test_retired_switch_character_menu_actions_are_dropped_from_layout():
    """下线的「切换角色」动作 id 会被菜单布局清洗丢弃，不再回写磁盘。"""
    from pet import config as config_mod

    assert "character" in config_mod._MENU_LAYOUT_DROPPED_ACTIONS
    assert "switch_character" in config_mod._MENU_LAYOUT_DROPPED_ACTIONS
    cleaned = config_mod._clean_menu_layout_override({"nodes": [
        {"type": "action", "id": "switch_character"},
        {"type": "action", "id": "character"},
        {"type": "action", "id": "rename_character"},
    ]})
    assert [node["id"] for node in cleaned["nodes"]] == ["rename_character"]


# ================================================================ 2. 启动清理重复主槽
def test_overlay_startup_reconciles_duplicate_inactive_main_profiles(tmp_path):
    directory = tmp_path / APP_DIR_NAME
    directory.mkdir(parents=True, exist_ok=True)
    assert pet_profiles.write_profile_settings(
        directory, 0, {"character": "dsh1"}).status == "ok"
    assert pet_profiles.write_profile_settings(
        directory, 1, {"character": "cat"}).status == "ok"
    assert pet_profiles.write_profile_settings(
        directory, 3, {"character": "dsh1"}).status == "ok"
    assert pet_profiles.write_profile_settings(
        directory, 4, {"character": "dsh1"}).status == "ok"
    # 活跃只有 0（dsh1）与 1（cat）；3、4 是同角色非活跃重复旧档。
    assert pet_profiles.save_active_set(directory, [0, 1]).status == "ok"

    shell, _ = _make_persistent_shell(tmp_path)
    try:
        assert pet_profiles.read_slot_profile(directory, 0).exists, "最小编号主槽保留"
        assert pet_profiles.read_slot_profile(directory, 1).exists, "别角色主档不动"
        assert not pet_profiles.slot_profile_path(directory, 3).exists()
        assert not pet_profiles.slot_profile_path(directory, 4).exists()
        assert shell._active_slots() == [0, 1]
        # 清理后 cat 仍唯一占 slot-1；再召唤 cat 不会新建重复主槽。
        assert shell._sprite_for_slot(1) is not None
    finally:
        _teardown(shell)


def test_app_shell_startup_reconciles_duplicate_main_profiles(tmp_path, monkeypatch):
    from pet import overlay_settings_command as cmd_mod
    from pet.app import AppShell

    monkeypatch.setenv("PET_RENDER_TOPOLOGY", "legacy")
    cmd_mod.reset_topology_snapshot()
    cfg = Config(base=tmp_path, instance_id="")
    directory = cfg.dir
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "config.json").write_text('{"version": 4}', encoding="utf-8")
    assert pet_profiles.write_profile_settings(
        directory, 0, {"character": "dsh1"}).status == "ok"
    assert pet_profiles.write_profile_settings(
        directory, 2, {"character": "dsh1"}).status == "ok"
    assert pet_profiles.write_profile_settings(
        directory, 3, {"character": "cat"}).status == "ok"
    assert pet_profiles.save_active_set(directory, [0, 3]).status == "ok"

    shell = AppShell(app, cfg, enable_chat=False)
    try:
        assert pet_profiles.slot_profile_path(directory, 0).is_file()
        assert pet_profiles.slot_profile_path(directory, 3).is_file(), "别角色主档保留"
        assert not pet_profiles.slot_profile_path(directory, 2).exists(), (
            "同角色非活跃重复主档在 AppShell 启动期必须被清理")
        assert 0 in shell._active_pet_slots and 3 in shell._active_pet_slots
        assert 2 not in shell._active_pet_slots
    finally:
        shell._shared.stop_all()
        cmd_mod.reset_topology_snapshot()


# ================================================================ 3. 右键「再来一只」子槽
def test_right_click_spawn_allocates_child_slot_under_parent_and_clones_main_settings(
        tmp_path):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    directory = shell._spawn_config_dir()
    try:
        main = shell.sprite
        # 所属主宠当前设置（与默认值明确区分）。
        assert shell.persist_sprite_setting(main, "playback_speed", 1.6) is True
        assert shell.persist_sprite_setting(main, "drag_physics", True) is True
        assert shell.persist_sprite_setting(main, "roleplay_enabled", True) is True
        assert shell.persist_sprite_setting(main, "collision_enabled", False) is True
        assert shell.persist_sprite_setting(main, "agent_source", "dsh") is True

        # 主宠右键「再来一只」→ slot-0-0，克隆主宠当前设置。
        menu = build_sprite_full_menu(shell, main)
        _find_action(menu, "再来一只dsh1").trigger()
        child_a = shell._sprite_for_slot("0-0")
        assert child_a is not None and child_a is not main
        assert shell._spawned_slots[child_a] == "0-0"
        assert pet_profiles.slot_profile_exists(directory, "0-0")
        assert shell._sprite_character_id(child_a) == "dsh1"
        assert child_a.playback_speed == pytest.approx(1.6)
        assert child_a.drag_physics is True
        assert child_a.collision_enabled is False
        view_a = shell._sprite_config(child_a)
        assert view_a.get("roleplay_enabled") is True
        assert view_a.get("agent_source") == "dsh"

        # 子宠把自己的设置改成与主宠不同的值。
        facade_a = SpriteMenuFacade(shell, child_a)
        assert facade_a.set_playback_speed(2.5) is True
        assert facade_a.set_drag_physics(False) is True
        assert shell.persist_sprite_setting(child_a, "roleplay_enabled", False) is True
        shell._refresh_slot_settings_if_changed()
        assert shell._sprite_config(child_a).get("playback_speed") == pytest.approx(2.5)

        # 在子宠上右键「再来一只」：仍归所属主槽 0，分配下一个最小空号 0-1（无子子槽）；
        # 且一律继承所属主宠当前设置，不继承刚改过设置的子宠。
        menu_child = build_sprite_full_menu(shell, child_a)
        _find_action(menu_child, "再来一只dsh1").trigger()
        child_b = shell._sprite_for_slot("0-1")
        assert child_b is not None and child_b is not child_a
        assert shell._spawned_slots[child_b] == "0-1"
        assert pet_profiles.slot_profile_exists(directory, "0-1")
        assert shell._sprite_character_id(child_b) == "dsh1"
        assert child_b.playback_speed == pytest.approx(1.6)
        assert child_b.drag_physics is True
        view_b = shell._sprite_config(child_b)
        assert view_b.get("roleplay_enabled") is True
        assert view_b.get("collision_enabled") is False
        assert view_b.get("agent_source") == "dsh"
        assert shell._active_slots() == [0, "0-0", "0-1"]
        assert "0-0-0" not in pet_profiles.scan_slot_profiles(directory)
        assert shell._sprite_for_slot("0-0-0") is None
    finally:
        _teardown(shell)


# ================================================================ 4. 重启保留活跃子槽
def test_restart_keeps_active_child_slot_with_its_own_settings(tmp_path):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    directory = shell._spawn_config_dir()
    try:
        assert shell.persist_sprite_setting(shell.sprite, "playback_speed", 1.4) is True
        child = shell.spawn_pet(source_sprite=shell.sprite)
        assert child is not None
        assert shell._spawned_slots[child] == "0-0"
        assert shell.persist_sprite_setting(child, "playback_speed", 2.25) is True
        assert shell.persist_sprite_setting(child, "scale", 0.65) is True
        shell._refresh_slot_settings_if_changed()
        assert child.playback_speed == pytest.approx(2.25)
        assert child.scale == pytest.approx(0.65)
        child.set_pos(QPointF(320, 240))
        shell.save_spawned_positions()

        assert pet_profiles.slot_profile_exists(directory, "0-0"), (
            "正常退出/重启收口绝不删除活跃子槽的临时档案")
        assert pet_profiles.load_active_set(directory).slots == (0, "0-0")
        saved = pet_profiles.read_slot_profile(directory, "0-0")
        assert saved.data.get("rx") is not None and saved.data.get("ry") is not None
        assert saved.data.get("playback_speed") == pytest.approx(2.25)
    finally:
        _teardown(shell)

    restored, _ = _make_persistent_shell(tmp_path)
    try:
        assert restored._active_slots() == [0, "0-0"]
        reborn = restored._sprite_for_slot("0-0")
        assert reborn is not None, "重启必须恢复活跃子槽"
        assert restored._sprite_config(reborn).get("character") == "dsh1"
        assert reborn.playback_speed == pytest.approx(2.25)
        assert reborn.scale == pytest.approx(0.65)
        assert restored.sprite.playback_speed == pytest.approx(1.4)
        assert pet_profiles.read_slot_profile(
            restored._spawn_config_dir(), "0-0").status == "ok"
    finally:
        _teardown(restored)


# ================================================================ 5. 显式退出子槽
def test_explicit_child_exit_deletes_temp_profile_and_releases_slot_number(tmp_path):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    directory = shell._spawn_config_dir()
    try:
        main = shell.sprite
        first = shell.spawn_pet(source_sprite=main)
        second = shell.spawn_pet(source_sprite=main)
        assert shell._spawned_slots[first] == "0-0"
        assert shell._spawned_slots[second] == "0-1"
        assert pet_profiles.slot_profile_exists(directory, "0-0")
        assert pet_profiles.slot_profile_exists(directory, "0-1")

        # 右键「退出这只」单只子宠 → 立即删临时档并释放槽位号。
        assert shell.exit_pet(first) is True
        assert not pet_profiles.slot_profile_exists(directory, "0-0")
        assert shell._active_slots() == [0, "0-1"]
        again = shell.spawn_pet(source_sprite=main)
        assert shell._spawned_slots[again] == "0-0", "释放的槽位号必须复用"
        assert pet_profiles.slot_profile_exists(directory, "0-0")

        # 「退出其他同类」：退掉同角色全部子宠并删子档，保留主宠。
        assert shell.exit_other_same_character_pets(main) == 2
        assert shell._spawned == []
        assert shell._active_slots() == [0]
        assert not pet_profiles.slot_profile_exists(directory, "0-0")
        assert not pet_profiles.slot_profile_exists(directory, "0-1")
        assert pet_profiles.read_slot_profile(directory, 0).exists, "主档保留"

        # 「退出全部桌宠」：子档删除、主档保留、不退出应用。
        c1 = shell.spawn_pet(source_sprite=main)
        c2 = shell.spawn_pet(source_sprite=main)
        assert shell._spawned_slots[c1] == "0-0"
        assert shell._spawned_slots[c2] == "0-1"
        assert shell.exit_all_pets() >= 1
        assert shell.sprite is None and shell._spawned == []
        assert shell._active_slots() == []
        assert not pet_profiles.slot_profile_exists(directory, "0-0")
        assert not pet_profiles.slot_profile_exists(directory, "0-1")
        assert pet_profiles.read_slot_profile(directory, 0).exists
    finally:
        _teardown(shell)


def test_clear_spawned_pets_deletes_child_profiles_and_keeps_main_profile(tmp_path):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    directory = shell._spawn_config_dir()
    try:
        main = shell.sprite
        c1 = shell.spawn_pet(source_sprite=main)
        c2 = shell.spawn_pet(source_sprite=main)
        assert shell._spawned_slots[c1] == "0-0"
        assert shell._spawned_slots[c2] == "0-1"
        assert shell._active_slots() == [0, "0-0", "0-1"]

        shell.clear_spawned_pets()
        assert shell._spawned == []
        assert shell.sprite is main, "slot0 主宠保留"
        assert shell._active_slots() == [0]
        assert not pet_profiles.slot_profile_exists(directory, "0-0")
        assert not pet_profiles.slot_profile_exists(directory, "0-1")
        assert pet_profiles.read_slot_profile(directory, 0).exists
        assert pet_profiles.load_active_set(directory).slots == (0,)
    finally:
        _teardown(shell)


def test_settings_commands_exit_child_and_all_delete_temp_profiles(tmp_path):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    directory = shell._spawn_config_dir()
    try:
        main = shell.sprite
        child = shell.spawn_pet(source_sprite=main)
        assert shell._spawned_slots[child] == "0-0"
        assert cmd.write_command(
            directory, cmd.CMD_EXIT_SPAWNED_PETS, target="slot-0-0") is True
        shell._consume_settings_command()
        assert child not in shell._spawned
        assert shell._active_slots() == [0]
        assert not pet_profiles.slot_profile_exists(directory, "0-0")
        assert pet_profiles.read_slot_profile(directory, 0).exists

        # target=None → clear_spawned_pets 语义（子槽全退、子档全删）。
        c1 = shell.spawn_pet(source_sprite=main)
        c2 = shell.spawn_pet(source_sprite=main)
        assert shell._spawned_slots[c1] == "0-0"
        assert shell._spawned_slots[c2] == "0-1"
        assert cmd.write_command(
            directory, cmd.CMD_EXIT_SPAWNED_PETS, target=None) is True
        shell._consume_settings_command()
        assert shell._spawned == []
        assert shell._active_slots() == [0]
        assert not pet_profiles.slot_profile_exists(directory, "0-0")
        assert not pet_profiles.slot_profile_exists(directory, "0-1")

        # CMD_EXIT_ALL_PETS：子档删除、主档保留、不退出应用。
        c3 = shell.spawn_pet(source_sprite=main)
        assert shell._spawned_slots[c3] == "0-0"
        assert cmd.write_command(
            directory, cmd.CMD_EXIT_ALL_PETS, target=None) is True
        shell._consume_settings_command()
        assert shell.sprite is None and shell._spawned == []
        assert shell._active_slots() == []
        assert not pet_profiles.slot_profile_exists(directory, "0-0")
        assert pet_profiles.read_slot_profile(directory, 0).exists
    finally:
        _teardown(shell)


def test_settings_command_target_main_slot_cascades_its_children(tmp_path):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    directory = shell._spawn_config_dir()
    try:
        cat = shell.spawn_pet(character_id="cat")
        assert cat is not None and shell._spawned_slots[cat] == 1
        cat_child = shell.spawn_pet(source_sprite=cat)
        assert shell._spawned_slots[cat_child] == "1-0"
        assert cmd.write_command(
            directory, cmd.CMD_EXIT_SPAWNED_PETS, target=1) is True
        shell._consume_settings_command()
        assert cat not in shell._spawned and cat_child not in shell._spawned
        assert shell._active_slots() == [0]
        assert pet_profiles.read_slot_profile(directory, 1).exists, "主槽永久档保留"
        assert not pet_profiles.slot_profile_exists(directory, "1-0")
        assert shell.sprite is not None, "slot0 不受影响"
    finally:
        _teardown(shell)


# ================================================================ 6. 主宠退出 / 角色卸载连带清理
def test_exit_main_pet_cascades_children_deletes_temp_profiles_and_keeps_main(tmp_path):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    directory = shell._spawn_config_dir()
    try:
        main = shell.sprite
        c1 = shell.spawn_pet(source_sprite=main)
        c2 = shell.spawn_pet(source_sprite=main)
        cat = shell.spawn_pet(character_id="cat")
        cat_child = shell.spawn_pet(source_sprite=cat)
        assert shell._spawned_slots[c1] == "0-0"
        assert shell._spawned_slots[c2] == "0-1"
        assert shell._spawned_slots[cat] == 1
        assert shell._spawned_slots[cat_child] == "1-0"
        # 磁盘孤儿子档（非活跃）也归主槽 0。
        assert pet_profiles.write_profile_settings(
            directory, "0-9", {"character": "dsh1"}).status == "ok"

        assert shell.exit_pet(main) is True
        assert shell.sprite is None, "退出 slot0 主宠不把别的主槽晋升为 slot0"
        assert shell._sprite_for_slot(1) is cat
        assert shell._sprite_for_slot("1-0") is cat_child
        assert shell._active_slots() == [1, "1-0"]
        assert pet_profiles.read_slot_profile(directory, 0).exists, "主档保留"
        assert pet_profiles.read_slot_profile(directory, 1).exists
        assert pet_profiles.slot_profile_exists(directory, "1-0")
        for sid in ("0-0", "0-1", "0-9"):
            assert not pet_profiles.slot_profile_exists(directory, sid), sid
        assert pet_profiles.load_active_set(directory).slots == (1, "1-0")
    finally:
        _teardown(shell)


def test_uninstall_character_exit_cascades_children_and_preserves_main_profiles(tmp_path):
    shell, _ = _make_persistent_shell(tmp_path)
    _prepare_shell_libraries(shell)
    directory = shell._spawn_config_dir()
    try:
        main = shell.sprite
        c1 = shell.spawn_pet(source_sprite=main)
        c2 = shell.spawn_pet(source_sprite=main)
        cat = shell.spawn_pet(character_id="cat")
        cat_child = shell.spawn_pet(source_sprite=cat)
        assert shell._spawned_slots[c1] == "0-0"
        assert shell._spawned_slots[c2] == "0-1"
        assert shell._spawned_slots[cat_child] == "1-0"
        # 磁盘孤儿子档（非活跃）也在角色卸载连带清理范围。
        assert pet_profiles.write_profile_settings(
            directory, "0-7", {"character": "dsh1"}).status == "ok"

        exited = shell._exit_character_sprites("dsh1")
        assert exited >= 1
        assert shell.sprite is None
        assert c1 not in shell._spawned and c2 not in shell._spawned
        assert shell._sprite_for_slot(1) is cat
        assert shell._sprite_for_slot("1-0") is cat_child
        assert shell._active_slots() == [1, "1-0"]
        assert pet_profiles.read_slot_profile(directory, 0).exists
        assert pet_profiles.read_slot_profile(directory, 1).exists
        assert pet_profiles.slot_profile_exists(directory, "1-0")
        for sid in ("0-0", "0-1", "0-7"):
            assert not pet_profiles.slot_profile_exists(directory, sid), sid
    finally:
        _teardown(shell)
