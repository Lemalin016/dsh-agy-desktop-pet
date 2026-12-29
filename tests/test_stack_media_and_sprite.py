# -*- coding: utf-8 -*-
"""堆堆乐媒体分类 / 降级矩阵与 PetSprite 倾角、承重框、松手拦截钩子单测。"""
from __future__ import annotations

import json
import math
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from pet import catalog
from pet.pet_sprite import (
    INTERACTION_DRAG,
    INTERACTION_NORMAL,
    INTERACTION_STACKED,
    INTERACTION_THROWN,
    PetSprite,
)
from pet.window_effects import rotated_region_bounds

app = QApplication.instance() or QApplication([])

IDLE = catalog.IDLE


# ---------------------------------------------------------------- 测试替身
class FakeClip(QObject):
    frameChanged = Signal(int)

    def __init__(self):
        super().__init__()
        self.frame = 0
        self.image = QImage(640, 360, QImage.Format.Format_ARGB32)
        self.image.fill(Qt.GlobalColor.transparent)

    def currentFrameNumber(self):
        return self.frame

    def currentImage(self):
        return self.image

    def start(self):
        return True

    def stop(self):
        pass


class FakeLibrary:
    def __init__(self, *, character_id="fake_char", geometry_root=None, clip=None):
        self.no_mirror: set[str] = set()
        self.character_id = character_id
        self.geometry_root = geometry_root
        self._clip = clip or FakeClip()

    def movie(self, name, **_kw):
        return self._clip


class FakeClock:
    def __init__(self, now=10.0):
        self.now = float(now)

    def __call__(self):
        return self.now


def _sprite(tmp_path, *, pos=(0.0, 0.0), scale=1.0, manifest=None, clip=None):
    root = tmp_path / "videos"
    root.mkdir(parents=True, exist_ok=True)
    if manifest is not None:
        (root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
        )
    lib = FakeLibrary(character_id="fake_char", geometry_root=str(root), clip=clip)
    sprite = PetSprite(lib, pos=QPointF(*pos), scale=scale)
    sprite.set_bounds(QRect(0, 0, 2000, 1200))
    sprite.bind_clip("idle")
    return sprite


def _forward_rotate(point: QPointF, rect: QRect, angle_deg: float) -> QPointF:
    center = rect.center()
    rad = math.radians(angle_deg)
    dx, dy = point.x() - center.x(), point.y() - center.y()
    return QPointF(
        center.x() + dx * math.cos(rad) - dy * math.sin(rad),
        center.y() + dx * math.sin(rad) + dy * math.cos(rad),
    )


# ---------------------------------------------------------------- catalog 分类隔离
def test_stack_constants_and_animation_pools_unchanged():
    assert catalog.DIR_STACK == "stack"
    assert catalog.STACK_ANIM_NAMES == (
        "stack_lie_down",
        "stack_lie",
        "stack_squish",
        "stack_wobble",
        "stack_top",
        "stack_collapse",
        "stack_scatter",
    )
    assert len(catalog.ANIM_FILES) == 51
    assert len(catalog.ACTS) == 42
    catalog._verify_animation_pools()


def test_build_categories_isolates_stack_folder_and_names():
    names = [
        IDLE,
        catalog.MOVES[0],
        "悠闲哼歌",
        "堆雪人",
        "stack_lie",
        "stack_top",
        "stack_squish",
        "stack_extra",
    ]
    folder_files = {
        catalog.DIR_IDLE: [IDLE],
        catalog.DIR_MOVE: [catalog.MOVES[0]],
        catalog.DIR_RANDOM: ["悠闲哼歌", "stack_lie"],
        catalog.DIR_STACK: ["stack_lie", "stack_top", "stack_lie", "stack_extra"],
        "misc": ["stack_squish", "堆雪人"],
    }
    cats = catalog.build_categories(names, folder_files=folder_files)

    assert cats["stack"] == ["stack_lie", "stack_top", "stack_extra", "stack_squish"]
    assert cats["idle"] == IDLE
    assert cats["moves"] == [catalog.MOVES[0]]
    assert set(cats["acts"]) == {"悠闲哼歌", "堆雪人"}
    assert not (set(cats["acts"]) & set(cats["stack"]))
    catalog._verify_animation_pools()


def test_build_categories_stack_names_excluded_without_folder_files():
    cats = catalog.build_categories(["stack_lie", "stack_wobble", IDLE])
    assert cats["stack"] == ["stack_lie", "stack_wobble"]
    assert cats["idle"] == IDLE
    assert cats["acts"] == []

    cats = catalog.build_categories(
        ["stack_lie", "stack_wobble", IDLE],
        folder_map={"stack_lie": "stack", "stack_wobble": "stack", IDLE: "idle"},
    )
    assert cats["stack"] == ["stack_lie", "stack_wobble"]
    assert cats["acts"] == []
    assert cats["idle"] == IDLE


def test_build_categories_stack_only_never_becomes_idle_or_act():
    cats = catalog.build_categories(["stack_lie", "stack_top"])
    assert cats["stack"] == ["stack_lie", "stack_top"]
    assert cats["idle"] is None
    assert cats["idles"] == []
    assert cats["acts"] == []


def test_build_categories_empty_names_includes_empty_stack():
    cats = catalog.build_categories([])
    assert cats["stack"] == []


# ---------------------------------------------------------------- catalog 降级矩阵
@pytest.mark.parametrize(
    ("available", "target", "expected"),
    [
        ({"stack_top", "stack_lie", IDLE}, "stack_top", ("stack_top", "native")),
        ({"stack_lie", IDLE}, "stack_top", ("stack_lie", "lie")),
        ({IDLE}, "stack_top", (IDLE, "idle")),
        (set(), "stack_top", (None, "none")),
        ({"stack_lie", IDLE}, "stack_lie_down", ("stack_lie", "squash")),
        ({"stack_lie", IDLE}, "stack_squish", ("stack_lie", "squash")),
        ({IDLE}, "stack_lie_down", (IDLE, "idle_squash")),
        ({IDLE}, "stack_squish", (IDLE, "idle_squash")),
        (set(), "stack_squish", (None, "none")),
        ({"stack_lie", IDLE}, "stack_wobble", ("stack_lie", "wobble")),
        ({IDLE}, "stack_wobble", (IDLE, "idle_wobble")),
        (set(), "stack_wobble", (None, "none")),
        ({"drag", IDLE}, "stack_collapse", ("drag", "drag_spin")),
        ({"drag", IDLE}, "stack_scatter", ("drag", "drag_spin")),
        ({"stack_lie", IDLE}, "stack_collapse", (IDLE, "idle_spin")),
        ({IDLE}, "stack_scatter", (IDLE, "idle_spin")),
        (set(), "stack_collapse", (None, "none")),
        ({"stack_lie", IDLE}, "stack_lie", ("stack_lie", "native")),
        ({IDLE}, "stack_lie", (IDLE, "idle")),
        (set(), "stack_lie", (None, "none")),
        ({"stack_lie", "stack_wobble"}, "stack_wobble", ("stack_wobble", "native")),
        ({IDLE}, "unknown_anim", (None, "none")),
    ],
)
def test_resolve_stack_anim_matrix(available, target, expected):
    assert catalog.resolve_stack_anim(available, target) == expected


def test_resolve_stack_anim_uses_categories_idle_and_drag():
    cats = {"idle": "custom_idle", "drag": "custom_drag"}
    assert catalog.resolve_stack_anim(
        {"custom_drag", "custom_idle"}, "stack_collapse", cats
    ) == ("custom_drag", "drag_spin")
    assert catalog.resolve_stack_anim(
        {"custom_idle"}, "stack_top", cats
    ) == ("custom_idle", "idle")
    assert catalog.resolve_stack_anim(
        {"custom_idle"}, "stack_collapse", cats
    ) == ("custom_idle", "idle_spin")


# ---------------------------------------------------------------- PetSprite
def test_interaction_stacked_constant():
    assert INTERACTION_STACKED == "stacked"
    assert len({INTERACTION_NORMAL, INTERACTION_DRAG, INTERACTION_THROWN,
                INTERACTION_STACKED}) == 4
    assert PetSprite._pre_release_hook is None


def test_stack_rotation_paint_bounds_alpha_and_dirty(tmp_path):
    clip = FakeClip()
    painter = QPainter(clip.image)
    painter.fillRect(QRect(0, 0, 40, 40), Qt.GlobalColor.red)
    painter.end()
    sprite = _sprite(tmp_path, pos=(0.0, 0.0), scale=1.0, clip=clip)
    events = []
    sprite._dirty_cb = lambda old, new: events.append((QRect(old), QRect(new)))
    canvas = QImage(640, 360, QImage.Format.Format_ARGB32)
    paint = QPainter(canvas)
    sprite.paint(paint)  # 建首帧（含命中图）
    paint.end()

    rect = sprite.rect()
    assert sprite.stack_rotation == 0.0
    assert sprite.paint_bounds() == rect
    assert sprite.alpha_at(QPointF(20, 20)) == 255

    sprite.set_stack_rotation(90.0)
    assert sprite.stack_rotation == 90.0
    expected_90 = rotated_region_bounds(rect, rect, 90.0).united(rect)
    assert sprite.paint_bounds() == expected_90
    assert len(events) == 1
    assert events[0][0] == rect
    assert events[0][1] == expected_90
    assert sprite.alpha_at(_forward_rotate(QPointF(20, 20), rect, 90.0)) == 255

    sprite.set_stack_rotation(90.0)
    assert len(events) == 1  # 同值 no-op

    sprite.clear_stack_rotation()
    assert sprite.stack_rotation == 0.0
    assert sprite.paint_bounds() == rect
    assert len(events) == 2
    assert events[1][0] == expected_90
    assert events[1][1] == rect

    # 180°：命中逆变换与绘制同轴；与探头 45° + 抛掷 135° 叠加成 360°
    sprite.set_stack_rotation(180.0)
    assert sprite.alpha_at(_forward_rotate(QPointF(20, 20), rect, 180.0)) == 255
    assert sprite.alpha_at(QPointF(20, 20)) == 0

    sprite.set_probe_pose(45.0, 0.55)
    sprite.set_throw_rotation(135.0)
    assert sprite.alpha_at(
        _forward_rotate(QPointF(20, 20), rect, 360.0)
    ) == 255
    assert sprite.paint_bounds() == rotated_region_bounds(
        rect, rect, 45.0 + 135.0 + 180.0
    ).united(rect)


def test_stack_box_local_and_rect_fallback_without_manifest(tmp_path):
    sprite = _sprite(tmp_path, pos=(10.0, 20.0), scale=0.5)
    local = sprite.stack_box_local()
    assert isinstance(local, QRectF)
    # 无 body_box：全画布 320×180 的下半 55% = y 81, h 99
    assert (local.x(), local.y(), local.width(), local.height()) == pytest.approx(
        (0.0, 81.0, 320.0, 99.0)
    )
    rect = sprite.stack_rect()
    assert isinstance(rect, QRectF)
    assert (rect.x(), rect.y(), rect.width(), rect.height()) == pytest.approx(
        (10.0, 101.0, 320.0, 99.0)
    )


def test_stack_box_local_uses_manifest_stack_box_scaled(tmp_path):
    sprite = _sprite(
        tmp_path,
        pos=(12.0, 34.0),
        scale=0.5,
        manifest={"stack_box": [160, 190, 480, 330]},
    )
    local = sprite.stack_box_local()
    assert (local.x(), local.y(), local.width(), local.height()) == pytest.approx(
        (80.0, 95.0, 160.0, 70.0)
    )
    rect = sprite.stack_rect()
    assert (rect.x(), rect.y(), rect.width(), rect.height()) == pytest.approx(
        (92.0, 129.0, 160.0, 70.0)
    )


def test_stack_box_local_fallback_respects_body_box(tmp_path):
    sprite = _sprite(
        tmp_path,
        scale=0.5,
        manifest={"body_box": [100, 40, 400, 280]},
    )
    local = sprite.stack_box_local()
    # body_box 缩放后 QRect(50, 20, 150, 120)；下半 55% = y 74, h 66
    assert (local.x(), local.y(), local.width(), local.height()) == pytest.approx(
        (50.0, 74.0, 150.0, 66.0)
    )


def test_pre_release_hook_intercepts_release(tmp_path):
    sprite = _sprite(tmp_path, pos=(100.0, 100.0), scale=0.5)
    clock = FakeClock(10.0)
    sprite._clock = clock
    sprite.drag_physics = True
    sprite.drop_gravity = True
    calls = []

    def hook(owner, rvx, rvy):
        calls.append((owner, rvx, rvy))
        return "handled"

    sprite._pre_release_hook = hook
    sprite.on_press(QPointF(110.0, 110.0))
    sprite.begin_drag()
    clock.now = 10.05
    sprite.on_move(QPointF(130.0, 110.0))
    assert sprite.interaction_state == INTERACTION_DRAG
    sprite.on_release(QPointF(130.0, 110.0))

    assert len(calls) == 1
    assert calls[0][0] is sprite
    assert calls[0][1] > 0.0
    assert sprite.dragging is False
    # 被拦截：不写入 NORMAL/THROWN，不走 drop_gravity
    assert sprite.interaction_state == INTERACTION_DRAG


def test_pre_release_hook_falsy_falls_through(tmp_path):
    sprite = _sprite(tmp_path, pos=(100.0, 100.0), scale=0.5)
    clock = FakeClock(10.0)
    sprite._clock = clock
    sprite.drop_gravity = False
    seen = []
    sprite._pre_release_hook = lambda owner, rvx, rvy: seen.append(owner) or False
    sprite.on_press(QPointF(110.0, 110.0))
    sprite.begin_drag()
    clock.now = 10.02
    sprite.on_move(QPointF(120.0, 110.0))
    sprite.on_release(QPointF(120.0, 110.0))

    assert seen == [sprite]
    assert sprite.dragging is False
    assert sprite.interaction_state == INTERACTION_NORMAL
    assert sprite.velocity == QPointF(0.0, 0.0)
