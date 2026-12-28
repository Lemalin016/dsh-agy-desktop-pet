# -*- coding: utf-8 -*-
"""堆堆乐 WAV 音效、异步播放器与 pet_stacking_enabled 设置开关回归测试。"""

from __future__ import annotations

import wave
from pathlib import Path

from PySide6.QtCore import QPointF, QRect, QRectF
from PySide6.QtWidgets import QApplication

from pet.config import Config
from pet.pet_sprite import INTERACTION_DRAG, INTERACTION_NORMAL, INTERACTION_STACKED
from pet.sprite_stack_bridge import SpriteStackController
from pet.sprite_stack_sound import StackSoundPlayer, stack_sounds_dir


class _FakeClock:
    def __init__(self, t: float = 10.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


class _FakeSprite:
    def __init__(self, cid: str, x: float, y: float, w: float = 120.0, h: float = 120.0) -> None:
        self.collision_id = cid
        self.visible = True
        self.scale = 1.0
        self.interaction_state = INTERACTION_NORMAL
        self._pos = QPointF(x, y)
        self._w = w
        self._h = h
        self._vel = QPointF(0.0, 0.0)
        self._angle = 0.0
        self._pre_release_hook = None
        self.library = None

    def rect(self) -> QRectF:
        return QRectF(self._pos.x(), self._pos.y(), self._w, self._h)

    def stack_box_local(self) -> QRectF:
        return QRectF(0.0, 0.0, self._w, self._h)

    def stack_rect(self) -> QRectF:
        return self.rect()

    def set_pos(self, pos: QPointF) -> None:
        self._pos = QPointF(pos)

    def set_velocity(self, vel: QPointF) -> None:
        self._vel = QPointF(vel)

    def set_stack_rotation(self, deg: float) -> None:
        self._angle = float(deg)

    def clear_stack_rotation(self) -> None:
        self._angle = 0.0


def test_five_stack_wav_assets_are_valid_pcm16():
    sdir = stack_sounds_dir()
    expected = ("land.wav", "wobble.wav", "collapse.wav", "pull.wav", "poke.wav")
    for name in expected:
        p = sdir / name
        assert p.is_file(), f"缺少堆堆乐音效文件：{p}"
        with wave.open(str(p), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() == 22050
            assert wf.getnframes() > 500


def test_stack_sound_player_mapping_throttle_and_gate():
    clock = _FakeClock(100.0)
    played: list[tuple[str, float]] = []
    cfg = {"collision_sound_enabled": True, "collision_sound_volume": 0.65}

    player = StackSoundPlayer(
        cfg,
        play_fn=lambda path, vol: played.append((Path(path).name, vol)),
        clock=clock,
        defer_fn=lambda fn: fn(),
    )

    # base_hit + landed 同帧合并进 land 节流桶，只播 1 次
    assert player("base_hit") is True
    assert player("landed") is False
    assert played == [("land.wav", 0.65)]

    # 过了冷却时间后可再播
    clock.t += 0.2
    assert player("landed") is True
    assert len(played) == 2

    # 未知或静音事件不发声
    assert player("disband") is False
    assert player("base_brake") is False

    # poke / pull_out / wobble / collapse 各自命中正确 WAV
    assert player("poke") is True
    assert player("pull_out") is True
    assert player("wobble") is True
    assert player("collapse") is True
    assert [name for name, _ in played[-4:]] == ["poke.wav", "pull.wav", "wobble.wav", "collapse.wav"]

    # 关闭 collision_sound_enabled 后静音
    cfg["collision_sound_enabled"] = False
    clock.t += 2.0
    assert player("poke") is False
    assert len(played) == 6


def test_config_pet_stacking_enabled_default_roundtrip_and_normalize(tmp_path: Path):
    cfg = Config(tmp_path)
    assert cfg.get("pet_stacking_enabled") is True

    cfg.set("pet_stacking_enabled", False)
    cfg.save()

    reloaded = Config(tmp_path)
    assert reloaded.get("pet_stacking_enabled") is False

    # 字符串布尔 "false" 必须归一化为 False，不能被 bool("false") 误开
    cfg_file = cfg.path
    raw = cfg_file.read_text(encoding="utf-8").replace(
        '"pet_stacking_enabled": false', '"pet_stacking_enabled": "false"'
    )
    cfg_file.write_text(raw, encoding="utf-8")
    normalized = Config(tmp_path)
    assert normalized.get("pet_stacking_enabled") is False


def test_controller_enabled_toggle_blocks_drop_and_disbands_existing_tower():
    enabled = {"flag": False}
    ctrl = SpriteStackController(
        QRect(0, 0, 1920, 1080),
        enabled_getter=lambda: enabled["flag"],
    )
    base = _FakeSprite("s0", 300.0, 500.0)
    top = _FakeSprite("s1", 305.0, 360.0)
    top.interaction_state = INTERACTION_DRAG
    ctrl.attach_sprite(base)
    ctrl.attach_sprite(top)

    # 开关关闭时悬停松手被拒绝
    assert ctrl._on_sprite_pre_release(top, 0.0, 0.0) is False
    assert ctrl.world.towers() == []

    # 开启后成功建塔
    enabled["flag"] = True
    top.interaction_state = INTERACTION_DRAG
    assert ctrl._on_sprite_pre_release(top, 0.0, 0.0) is True
    assert len(ctrl.world.towers()) == 1
    assert base.interaction_state == INTERACTION_STACKED
    assert top.interaction_state == INTERACTION_STACKED

    # 切回关闭后下一次 tick 自动温和解散现有叠塔
    enabled["flag"] = False
    ctrl.tick([base, top], 1 / 60.0)
    assert ctrl.world.towers() == []
    assert base.interaction_state == INTERACTION_NORMAL
    assert top.interaction_state == INTERACTION_NORMAL


def test_modern_settings_dialog_roundtrips_pet_stacking_enabled(tmp_path: Path):
    from pet.modern_settings_dialog import ModernSettingsDialog

    _app = QApplication.instance() or QApplication([])
    cfg = Config(tmp_path)
    dlg = ModernSettingsDialog(cfg, settings_scope="tray")
    try:
        assert hasattr(dlg, "pet_stacking_check")
        assert dlg.pet_stacking_check.isChecked() is True
        dlg.pet_stacking_check.setChecked(False)
        saved = dlg._write_config()
        assert saved is True, getattr(dlg, "_write_failure", None)
        assert dlg.config.get("pet_stacking_enabled") is False
        assert Config(tmp_path).get("pet_stacking_enabled") is False
    finally:
        dlg.close()
