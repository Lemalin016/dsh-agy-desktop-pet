# -*- coding: utf-8 -*-
"""开箱默认双宠（dsh1 + gemini）资源声明与首次启动回归测试。"""

import json

from PySide6.QtWidgets import QApplication

from pet import catalog, pet_profiles as profiles
from pet.config import APP_DIR_NAME, Config
from pet.overlay_shell import OverlayShell
from tests.test_overlay_window_capabilities import CapInstance, FakeScreen

app = QApplication.instance() or QApplication([])


def _make_shell(tmp_path, *, available_characters, monkeypatch):
    monkeypatch.setattr(
        catalog, "list_available_characters", lambda: list(available_characters)
    )
    cfg = Config(base=tmp_path, instance_id="")
    shell = OverlayShell(
        app,
        CapInstance(cfg),
        screen=FakeScreen((0, 0, 1920, 1080), (0, 0, 1920, 1040)),
    )
    return shell, cfg


def _sprite_character(shell, sprite) -> str:
    return str(shell._sprite_config(sprite).get("character", ""))


def test_catalog_declares_dsh1_and_gemini_as_starter_characters(tmp_path, monkeypatch):
    assert catalog.DEFAULT_CHARACTER == "dsh1"
    assert catalog.DEFAULT_STARTER_CHARACTERS == ("dsh1", "gemini")
    assert catalog.CHARACTERS == ("dsh1", "gemini")

    ext_root = tmp_path / "characters"
    for cid in ("claude", "gemini", "dsh1"):
        vdir = ext_root / cid / "videos"
        vdir.mkdir(parents=True)
        (vdir / "idle.webm").write_bytes(b"fake")

    monkeypatch.setattr(catalog, "characters_dir", lambda: tmp_path / "none_webm")
    monkeypatch.setattr(catalog, "characters_gif_dir", lambda: tmp_path / "none_gif")
    monkeypatch.setattr(catalog, "external_character_dirs", lambda: [ext_root])

    assert catalog.list_available_characters() == ["dsh1", "gemini", "claude"]


def test_fresh_install_opens_dsh1_and_gemini_side_by_side(tmp_path, monkeypatch):
    shell, _ = _make_shell(
        tmp_path, available_characters=["dsh1", "gemini"], monkeypatch=monkeypatch
    )
    try:
        assert shell._active_slots() == [0, 1]
        sprites = shell._all_sprites()
        assert len(sprites) == 2

        by_slot = {shell._slot_for_sprite(s): s for s in sprites}
        assert _sprite_character(shell, by_slot[0]) == "dsh1"
        assert _sprite_character(shell, by_slot[1]) == "gemini"

        b0 = by_slot[0].body_rect()
        b1 = by_slot[1].body_rect()
        assert not b0.intersects(b1), f"开箱双宠不应重叠: {b0} vs {b1}"
        assert shell._bounds.contains(b1), f"第二只宠应在屏内: {b1}"
    finally:
        shell.stop()


def test_fresh_install_without_gemini_resource_opens_only_dsh1(tmp_path, monkeypatch):
    shell, _ = _make_shell(
        tmp_path, available_characters=["dsh1"], monkeypatch=monkeypatch
    )
    try:
        assert shell._active_slots() == [0]
        assert len(shell._all_sprites()) == 1
        assert _sprite_character(shell, shell.sprite) == "dsh1"
    finally:
        shell.stop()


def test_closing_starter_gemini_persists_and_does_not_reopen(tmp_path, monkeypatch):
    shell, _ = _make_shell(
        tmp_path, available_characters=["dsh1", "gemini"], monkeypatch=monkeypatch
    )
    try:
        assert shell._active_slots() == [0, 1]
        gemini_sprite = shell._sprite_for_slot(1)
        assert gemini_sprite is not None
        shell.exit_pet(gemini_sprite)
        assert shell._active_slots() == [0]
        assert profiles.load_active_set(tmp_path / APP_DIR_NAME).slots == (0,)
    finally:
        shell.stop()

    shell2, _ = _make_shell(
        tmp_path, available_characters=["dsh1", "gemini"], monkeypatch=monkeypatch
    )
    try:
        assert shell2._active_slots() == [0]
        assert len(shell2._all_sprites()) == 1
        assert _sprite_character(shell2, shell2.sprite) == "dsh1"
    finally:
        shell2.stop()


def test_existing_empty_active_set_does_not_spawn_starter_pets(tmp_path, monkeypatch):
    directory = tmp_path / APP_DIR_NAME
    directory.mkdir(parents=True, exist_ok=True)
    (directory / profiles.ACTIVE_SET_FILENAME).write_text(
        json.dumps({"version": 3, "slots": []}), encoding="utf-8"
    )
    shell, _ = _make_shell(
        tmp_path, available_characters=["dsh1", "gemini"], monkeypatch=monkeypatch
    )
    try:
        assert shell._active_slots() == []
        assert shell._all_sprites() == []
    finally:
        shell.stop()
