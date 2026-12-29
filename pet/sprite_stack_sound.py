# -*- coding: utf-8 -*-
"""堆堆乐轻量音效适配器。

设计约束：
- 复用 ``pet.click_sound.play_sound``（Windows 下 16-bit PCM WAV 走 winmm，
  全程不 import ``QtMultimedia``，避免 40MB 常驻内存）；
- 参照 ``pet.sprite_sound``，通过 ``QTimer.singleShot(0, ...)`` 把播放推迟到
  下一轮事件循环，确保绝不阻塞堆堆乐物理 tick；
- 遵循 ``collision_sound_enabled`` 与 ``collision_sound_volume`` 门禁，不增加
  多余音效设置项。
"""

from __future__ import annotations

import logging
import sys
import time
from pathlib import Path
from typing import Callable

from . import click_sound

logger = logging.getLogger(__name__)

# StackEvent.kind -> (节流桶名, 音频文件名, 节流冷却秒数)
_EVENT_SOUND_MAP: dict[str, tuple[str, str, float]] = {
    "base_hit": ("land", "land.wav", 0.14),
    "landed": ("land", "land.wav", 0.14),
    "stacked": ("land", "land.wav", 0.14),
    "wobble": ("wobble", "wobble.wav", 0.90),
    "tired_leave": ("wobble", "wobble.wav", 0.90),
    "collapse": ("collapse", "collapse.wav", 0.45),
    "scatter": ("collapse", "collapse.wav", 0.45),
    "pull_out": ("pull", "pull.wav", 0.15),
    "poke": ("poke", "poke.wav", 0.15),
}

_DEFAULT_VOLUME = 0.70


def stack_sounds_dir() -> Path:
    """返回堆堆乐内置 WAV 音效目录（源码与 PyInstaller 打包路径同源）。"""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "assets" / "sounds" / "stack"
        if candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent.parent / "assets" / "sounds" / "stack"


def resolve_stack_sound(filename: str) -> Path | None:
    """解析单个堆堆乐内置音效路径，缺失时返回 None。"""
    path = stack_sounds_dir() / filename
    return path if path.is_file() else None


def _default_defer(fn: Callable[[], None]) -> None:
    """推迟到下一轮 Qt 事件循环执行；无 QApplication 时直接同步兜底。"""
    try:
        from PySide6.QtCore import QCoreApplication, QTimer

        if QCoreApplication.instance() is not None:
            QTimer.singleShot(0, fn)
            return
    except Exception:
        pass
    fn()


class StackSoundPlayer:
    """可调用对象，直接传入 ``SpriteStackController(sound_cb=...)``。"""

    def __init__(
        self,
        config,
        *,
        play_fn: Callable[[Path | str, float], object] | None = None,
        clock: Callable[[], float] = time.monotonic,
        defer_fn: Callable[[Callable[[], None]], None] | None = None,
        resolver: Callable[[str], Path | None] = resolve_stack_sound,
    ) -> None:
        self._config = config
        self._play_fn = play_fn if play_fn is not None else click_sound.play_sound
        self._clock = clock
        self._defer_fn = defer_fn if defer_fn is not None else _default_defer
        self._resolver = resolver
        self._last_played_at: dict[str, float] = {}

    def _sound_enabled(self) -> bool:
        cfg = self._config
        if cfg is None:
            return True
        try:
            return bool(cfg.get("collision_sound_enabled", True))
        except Exception:
            return True

    def _sound_volume(self) -> float:
        cfg = self._config
        if cfg is None:
            return _DEFAULT_VOLUME
        try:
            raw = float(cfg.get("collision_sound_volume", _DEFAULT_VOLUME))
        except (TypeError, ValueError):
            return _DEFAULT_VOLUME
        return max(0.0, min(1.0, raw))

    def __call__(self, event_kind: str, sprite=None) -> bool:
        spec = _EVENT_SOUND_MAP.get(str(event_kind or ""))
        if spec is None:
            return False
        if not self._sound_enabled():
            return False
        volume = self._sound_volume()
        if volume <= 0.0:
            return False

        bucket, filename, cooldown = spec
        now = float(self._clock())
        last = self._last_played_at.get(bucket, float("-inf"))
        if now - last < cooldown:
            return False

        path = self._resolver(filename)
        if path is None:
            return False

        self._last_played_at[bucket] = now

        def _dispatch() -> None:
            if not self._sound_enabled():
                return
            vol = self._sound_volume()
            if vol <= 0.0:
                return
            try:
                self._play_fn(path, vol)
            except Exception:
                logger.debug("堆堆乐音效播放失败 path=%s", path, exc_info=True)

        self._defer_fn(_dispatch)
        return True
