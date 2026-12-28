# -*- coding: utf-8 -*-
"""堆堆乐 Qt 桥接与控制器协作集成测试（offscreen）。"""

from __future__ import annotations

import os
import random

import pytest
from PySide6.QtCore import QObject, QPointF, QRect, QRectF, Signal
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import QApplication

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pet.pet_sprite import (  # noqa: E402
    INTERACTION_DRAG,
    INTERACTION_NORMAL,
    INTERACTION_STACKED,
    INTERACTION_THROWN,
    PetSprite,
)
from pet.screen_host import ScreenHost  # noqa: E402
from pet.sprite_behavior import BehaviorController  # noqa: E402
from pet.sprite_collision import CollisionEvent, SpriteCollisionWorld  # noqa: E402
from pet.sprite_menu import build_sprite_menu  # noqa: E402
from pet.sprite_stack_bridge import SpriteStackController  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class _FakeClock:
    def __init__(self, start: float = 10.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


class _FakeClip(QObject):
    frameChanged = Signal(int)
    finished = Signal()

    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name
        self._img = QImage(640, 360, QImage.Format.Format_ARGB32)
        self._img.fill(QColor(120, 180, 240, 255))
        self._pix = QPixmap.fromImage(self._img)

    def currentPixmap(self):
        return self._pix

    def currentImage(self):
        return self._img

    def start(self):
        pass

    def stop(self):
        pass

    def duration(self):
        return 1.0

    def frameCount(self):
        return 10

    def currentFrameNumber(self):
        return 0


class _FakeLibrary:
    def __init__(self, character_id: str = "dsh1", extra_names: tuple[str, ...] = ()) -> None:
        self.character_id = character_id
        self.no_mirror: set[str] = set()
        self.manifest = None
        self.folder_map: dict[str, str] = {}
        self.folder_files: dict[str, list[str]] = {"idle": ["idle_a"], "drag": ["drag_a"]}
        if extra_names:
            self.folder_files["stack"] = list(extra_names)
        self._names = ["idle_a", "drag_a", *extra_names]
        self._clips = {n: _FakeClip(n) for n in self._names}
        self.geometry_root = None

    def names(self):
        return list(self._names)

    def movie(self, name: str, allow_swap: bool = False):
        del allow_swap
        return self._clips.get(name)


def _make_sprite(
    pos: tuple[float, float],
    *,
    scale: float = 0.5,
    character_id: str = "dsh1",
    stack_anims: tuple[str, ...] = (),
) -> PetSprite:
    lib = _FakeLibrary(character_id=character_id, extra_names=stack_anims)
    sp = PetSprite(lib, pos=QPointF(*pos), scale=scale)
    sp.bind_clip("idle_a")
    return sp


class _FakeOverlay:
    def __init__(self, sprites: list[PetSprite]) -> None:
        self.sprites = list(sprites)
        self.mouse_through = False
        self.stack = None
        self.host = None
        self.behavior = None


def test_hover_drop_stacks_brakes_base_and_intercepts_drop_gravity():
    clock = _FakeClock(10.0)
    bubbles: list[tuple[object, str]] = []
    base = _make_sprite((200.0, 400.0), scale=0.5, stack_anims=("stack_lie_down", "stack_lie", "stack_top"))
    top = _make_sprite((200.0, 290.0), scale=0.5, stack_anims=("stack_lie", "stack_top"))
    base.set_velocity(QPointF(80.0, 0.0))
    top.drop_gravity = True
    top._clock = clock

    overlay = _FakeOverlay([top, base])  # 刻意把 top 放在底层，验证 z-order 修正
    ctrl = SpriteStackController(
        QRect(0, 0, 1280, 720),
        overlay=overlay,
        clock=clock,
        rng=random.Random(1),
        bubble_cb=lambda sp, txt: bubbles.append((sp, txt)),
        phrases_loader=lambda _cid: {"stack": {"base_hit": ["别压我啦！"]}},
    )
    ctrl.tick(overlay.sprites, 0.016)

    # 拖拽并低速悬停松手
    top.on_press(QPointF(260.0, 340.0))
    top.begin_drag()
    clock.now = 10.05
    # 对齐到 base 承重框正上方 20px
    base_sr = base.stack_rect()
    top_local = top.stack_box_local()
    target_pos_x = base_sr.center().x() - (top_local.x() + top_local.width() * 0.5)
    target_pos_y = base_sr.top() - 20.0 - (top_local.y() + top_local.height())
    top.set_pos(QPointF(target_pos_x, target_pos_y))
    top.on_release(QPointF(260.0, 340.0))

    assert ctrl.is_stacked(base)
    assert ctrl.is_stacked(top)
    assert base.interaction_state == INTERACTION_STACKED
    assert top.interaction_state == INTERACTION_STACKED
    assert base.velocity == QPointF(0.0, 0.0)
    assert any(txt == "别压我啦！" for _sp, txt in bubbles)
    # z-order：base 必须在 top 下方
    assert overlay.sprites.index(base) < overlay.sprites.index(top)


def test_poke_pull_out_disband_and_menu_action():
    clock = _FakeClock(20.0)
    bubbles: list[tuple[object, str]] = []
    base = _make_sprite((200.0, 400.0), scale=0.5)
    top = _make_sprite((200.0, 300.0), scale=0.5)
    top._clock = clock
    overlay = _FakeOverlay([base, top])
    ctrl = SpriteStackController(
        QRect(0, 0, 1280, 720),
        overlay=overlay,
        clock=clock,
        rng=random.Random(2),
        bubble_cb=lambda sp, txt: bubbles.append((sp, txt)),
        phrases_loader=lambda _cid: {"stack": {"poke": ["别戳要塌了！"]}},
    )
    overlay.stack = ctrl
    ctrl.tick(overlay.sprites, 0.016)

    base_sr = base.stack_rect()
    top_local = top.stack_box_local()
    top.on_press(QPointF(260.0, 340.0))
    top.begin_drag()
    top.set_pos(QPointF(
        base_sr.center().x() - (top_local.x() + top_local.width() * 0.5),
        base_sr.top() - 5.0 - (top_local.y() + top_local.height()),
    ))
    top.on_release(QPointF(260.0, 340.0))

    # 左键轻戳
    assert ctrl.on_sprite_clicked(top) is True
    assert any(txt == "别戳要塌了！" for _sp, txt in bubbles)

    # 右键菜单含「拆散叠叠乐」且可触发
    menu = build_sprite_menu(overlay, top)
    disband_actions = [a for a in menu.actions() if a.text() == "拆散叠叠乐"]
    assert len(disband_actions) == 1
    disband_actions[0].trigger()
    assert not ctrl.is_stacked(base)
    assert not ctrl.is_stacked(top)
    assert base.interaction_state == INTERACTION_NORMAL
    assert top.interaction_state == INTERACTION_NORMAL


def test_behavior_and_collision_respect_stacked_state():
    base = _make_sprite((200.0, 400.0), scale=0.5, stack_anims=("stack_lie",))
    top = _make_sprite((200.0, 360.0), scale=0.5, stack_anims=("stack_top",))
    base.interaction_state = INTERACTION_STACKED
    top.interaction_state = INTERACTION_STACKED
    base.bind_clip("stack_lie")
    top.bind_clip("stack_top")

    behavior = BehaviorController(QRect(0, 0, 1280, 720))
    behavior.tick([base, top], 0.016)
    behavior.on_drag_released(top)
    assert base._clip.name == "stack_lie"
    assert top._clip.name == "stack_top"

    world = SpriteCollisionWorld()
    pos_before_base = QPointF(base.pos)
    pos_before_top = QPointF(top.pos)
    results = world.tick([base, top], 0.016)
    assert results == []
    assert base.pos == pos_before_base
    assert top.pos == pos_before_top


def test_wander_nudge_and_ceiling_collapse_scatter():
    clock = _FakeClock(30.0)
    base = _make_sprite((200.0, 120.0), scale=0.5)
    top = _make_sprite((200.0, 60.0), scale=0.5)
    wanderer = _make_sprite((100.0, 120.0), scale=0.5)
    top._clock = clock
    overlay = _FakeOverlay([base, top, wanderer])
    ctrl = SpriteStackController(
        QRect(0, 150, 1280, 720),  # bounds.top = 150，叠上去立刻撞顶塌方
        overlay=overlay,
        clock=clock,
        rng=random.Random(3),
    )
    ctrl.tick(overlay.sprites, 0.016)

    base_sr = base.stack_rect()
    top_local = top.stack_box_local()
    target_x = base_sr.center().x() - (top_local.x() + top_local.width() * 0.5)
    target_y = base_sr.top() - 5.0 - (top_local.y() + top_local.height())
    top.on_press(QPointF(260.0, 100.0))
    top.begin_drag()
    top.on_move(QPointF(target_x + 60.0, target_y + 40.0))
    top.on_release(QPointF(target_x + 60.0, target_y + 40.0))

    # 撞顶后进入 0.3s 塌方演出，推进 0.35s 结算为 THROWN 散落
    clock.now = 30.35
    ctrl.tick(overlay.sprites, 0.35)
    assert not ctrl.is_stacked(base)
    assert not ctrl.is_stacked(top)
    assert base.interaction_state == INTERACTION_THROWN
    assert top.interaction_state == INTERACTION_THROWN

    # 额外验证 ScreenHost.set_bounds 同步 stack.bounds
    host = ScreenHost(None, overlay, QRect(0, 0, 1280, 720))
    host.stack = ctrl
    host.set_bounds(QRect(0, 40, 1280, 680))
    assert ctrl.bounds.top() == 40.0
    assert ctrl.world.bounds_top == 40.0

    # 验证碰撞事件回调对非堆叠成员安全 no-op
    ctrl.on_collision_event(CollisionEvent(
        tick=1, pair="a|b", a=base.collision_id, b=wanderer.collision_id,
        j=10.0, nx=1.0, ny=0.0, contact_x=200.0, contact_y=120.0,
    ))
    assert base.interaction_state == INTERACTION_THROWN
    assert INTERACTION_DRAG != INTERACTION_STACKED
