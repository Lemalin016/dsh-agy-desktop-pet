# -*- coding: utf-8 -*-
"""堆堆乐 Qt 桥接控制器：把零 Qt 的 ``pet/sprite_stack.py`` 接入 ``ScreenHost`` / ``PetSprite``。

职责边界：
- 全部物理/状态机/质量/偏心度/疲劳概率都在 ``pet/sprite_stack.py``；
- 本模块只做薄桥接：
  1. 维护 ``collision_id -> PetSprite`` 映射与 ``_pre_release_hook`` 挂接；
  2. 把 ``StackEvent`` 翻译为动画绑定（走 ``catalog.resolve_stack_anim``）、
     Q 弹挤压、角色专属→通用台词气泡、以及塌方解散转 ``INTERACTION_THROWN``；
  3. 每 tick 按 ``StackWorld.member_layout`` 写回 ``set_pos`` / ``set_stack_rotation``
     并维持同塔成员在 ``overlay.sprites`` 中的底→顶 z-order。
"""

from __future__ import annotations

import logging
import math
import random
import time
import weakref
from typing import Callable

from PySide6.QtCore import QPointF, QRect, QRectF

from . import catalog
from .pet_sprite import (
    INTERACTION_DRAG,
    INTERACTION_NORMAL,
    INTERACTION_STACKED,
    INTERACTION_THROWN,
)
from .sprite_stack import (
    DEFAULT_STACK_PHRASES,
    PetTower,
    Rect,
    StackCandidate,
    StackEvent,
    StackWorld,
)

logger = logging.getLogger(__name__)

# 堆叠成员状态 → 默认逻辑动画名
_STATE_TO_ANIM: dict[str, str] = {
    "lie_down": "stack_lie_down",
    "lie": "stack_lie",
    "squish": "stack_squish",
    "wobble": "stack_wobble",
    "top": "stack_top",
    "collapsing": "stack_collapse",
    "tired_leaving": "stack_wobble",
}

# 游荡宠路过塔底时的轻量晃动冲量（rad/s）
_WANDER_NUDGE_OMEGA = 0.28
# 高速抛掷宠撞击塔身时的附加冲量系数
_THROWN_NUDGE_SCALE = 0.0018
_THROWN_NUDGE_MAX = 1.6


class SpriteStackController:
    """挂在 ``ScreenHost.extras`` 内的堆堆乐桥接控制器。"""

    def __init__(
        self,
        bounds: QRect | QRectF,
        *,
        overlay=None,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
        bubble_cb: Callable[[object, str], None] | None = None,
        character_id_getter: Callable[[object], str] | None = None,
        phrases_loader: Callable[[str], dict | None] | None = None,
        sound_cb: Callable[[str, object | None], None] | None = None,
        enabled_getter: Callable[[], bool] | None = None,
    ) -> None:
        self._bounds = QRectF(bounds)
        self._overlay = overlay
        self._clock = clock
        self._rng = rng if rng is not None else random.Random()
        self._bubble_cb = bubble_cb
        self._character_id_getter = character_id_getter
        self._phrases_loader = (
            phrases_loader
            if phrases_loader is not None
            else catalog.character_interaction_phrases
        )
        self._sound_cb = sound_cb
        self._enabled_getter = enabled_getter
        self.world = StackWorld(
            bounds_top=float(self._bounds.top()),
            rng=self._rng,
        )
        self._sprites_by_id: dict[str, object] = {}
        self._bound_anim_by_id: dict[str, str] = {}
        self._categories_cache: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()

    @property
    def bounds(self) -> QRectF:
        return QRectF(self._bounds)

    def set_bounds(self, bounds: QRect | QRectF) -> None:
        self._bounds = QRectF(bounds)
        self.world.set_bounds_top(float(self._bounds.top()))

    def set_overlay(self, overlay) -> None:
        self._overlay = overlay

    # ---------------------------------------------------------------- 查询与注册
    def _sprite_id(self, sprite) -> str:
        cid = getattr(sprite, "collision_id", None)
        if cid:
            return str(cid)
        return f"sprite-{id(sprite)}"

    def _character_id(self, sprite) -> str:
        if callable(self._character_id_getter):
            try:
                cid = self._character_id_getter(sprite)
                if cid:
                    return str(cid)
            except Exception:
                logger.debug("读取 sprite character_id 失败", exc_info=True)
        lib = getattr(sprite, "library", None)
        return str(getattr(lib, "character_id", "") or catalog.DEFAULT_CHARACTER)

    def is_enabled(self) -> bool:
        if not callable(self._enabled_getter):
            return True
        try:
            return bool(self._enabled_getter())
        except Exception:
            return True

    def is_stacked(self, sprite) -> bool:
        if sprite is None:
            return False
        return self.world.is_stacked(self._sprite_id(sprite))

    def attach_sprite(self, sprite) -> None:
        if sprite is None:
            return
        sid = self._sprite_id(sprite)
        self._sprites_by_id[sid] = sprite
        if getattr(sprite, "_pre_release_hook", None) is None:
            sprite._pre_release_hook = self._on_sprite_pre_release

    def _sync_registry(self, sprites) -> None:
        live_ids: set[str] = set()
        for sprite in sprites:
            sid = self._sprite_id(sprite)
            live_ids.add(sid)
            self.attach_sprite(sprite)
        for stale in list(self._sprites_by_id):
            if stale not in live_ids:
                self._sprites_by_id.pop(stale, None)
                self._bound_anim_by_id.pop(stale, None)

    def _make_candidate(self, sprite) -> StackCandidate:
        sid = self._sprite_id(sprite)
        cid = self._character_id(sprite)
        scale = float(getattr(sprite, "scale", 1.0))
        lib = getattr(sprite, "library", None)
        asset_dir = getattr(lib, "_asset_dir", None) if lib is not None else None
        mass = catalog.character_stack_mass(cid, asset_dir=asset_dir)
        srect = (
            sprite.stack_rect()
            if hasattr(sprite, "stack_rect")
            else (
                sprite.body_rect()
                if hasattr(sprite, "body_rect")
                else sprite.rect()
            )
        )
        rect = Rect(
            x=float(srect.x()),
            y=float(srect.y()),
            w=max(1.0, float(srect.width())),
            h=max(1.0, float(srect.height())),
        )
        istate = str(getattr(sprite, "interaction_state", INTERACTION_NORMAL))
        return StackCandidate(
            sprite_id=sid,
            character_id=cid,
            scale=scale,
            stack_mass=mass,
            rect=rect,
            interaction_state=istate,
        )

    def _collect_candidates(self, exclude_sprite=None) -> list[StackCandidate]:
        exclude_id = self._sprite_id(exclude_sprite) if exclude_sprite is not None else None
        candidates: list[StackCandidate] = []
        for other_id, other in list(self._sprites_by_id.items()):
            if other is exclude_sprite or (exclude_id is not None and other_id == exclude_id):
                continue
            if not getattr(other, "visible", True):
                continue
            istate = str(getattr(other, "interaction_state", INTERACTION_NORMAL))
            if istate == INTERACTION_THROWN:
                vel = getattr(other, "velocity", None)
                vx = float(vel.x()) if vel is not None else 0.0
                vy = float(vel.y()) if vel is not None else 0.0
                # 仅放行因拖拽擦碰产生低速滑动的底座候选，排除高速抛飞中的宠
                if (vx * vx + vy * vy) >= 180.0 * 180.0:
                    continue
            candidates.append(self._make_candidate(other))
        return candidates

    # ---------------------------------------------------------------- 交互入口
    def _on_sprite_pre_release(self, sprite, rvx: float, rvy: float) -> bool:
        """``PetSprite.on_release`` 前置拦截：悬停低速松手即建塔/叠塔。"""
        if not self.is_enabled():
            return False
        if not getattr(sprite, "visible", True):
            return False
        self.attach_sprite(sprite)
        drag_cand = self._make_candidate(sprite)
        candidates = self._collect_candidates(exclude_sprite=sprite)
        events = self.world.try_stack_drop(
            drag_cand,
            float(rvx),
            float(rvy),
            candidates,
            now=float(self._clock()),
        )
        if not events:
            return False
        sprite.set_velocity(QPointF(0.0, 0.0))
        sprite.interaction_state = INTERACTION_STACKED
        self._apply_events(events)
        self._sync_all_towers()
        return True

    def on_drag_started(self, sprite) -> list[StackEvent]:
        """玩家拖走塔内某只宠：触发抽积木（选 A）。"""
        if sprite is None:
            return []
        sid = self._sprite_id(sprite)
        if not self.world.is_stacked(sid):
            return []
        self._clear_sprite_stack_visuals(sprite, sid)
        events = self.world.pull_out(sid, now=float(self._clock()))
        self._apply_events(events)
        self._sync_all_towers()
        return events

    def on_sprite_clicked(self, sprite) -> bool:
        """左键单击堆叠中的宠：播 poke 气泡 + 注入小幅可控晃动冲量。"""
        if sprite is None:
            return False
        sid = self._sprite_id(sprite)
        if not self.world.is_stacked(sid):
            return False
        events = self.world.poke(sid)
        self._apply_events(events)
        return True

    def disband_for_sprite(self, sprite, *, reason: str = "manual") -> bool:
        """右键菜单「拆散叠叠乐」入口。"""
        if sprite is None:
            return False
        sid = self._sprite_id(sprite)
        tower = self.world.tower_of(sid)
        if tower is None:
            return False
        events = self.world.disband_tower(tower.tower_id, reason=reason)
        self._apply_events(events)
        self._sync_all_towers()
        return True

    def on_collision_event(self, event) -> None:
        """监听碰撞事件：游荡宠路过塔底轻撞晃动，高速抛砸宠给更大冲量。"""
        id_a = getattr(event, "a", None)
        id_b = getattr(event, "b", None)
        if not id_a or not id_b:
            return
        tower_a = self.world.tower_of(str(id_a))
        tower_b = self.world.tower_of(str(id_b))
        if (tower_a is None) == (tower_b is None):
            return  # 双方都不在塔内，或双方都在塔内
        tower = tower_a if tower_a is not None else tower_b
        other_id = str(id_b if tower_a is not None else id_a)
        other = self._sprites_by_id.get(other_id)
        if other is None:
            return
        istate = getattr(other, "interaction_state", INTERACTION_NORMAL)
        if istate == INTERACTION_DRAG:
            return
        nx = float(getattr(event, "nx", 1.0))
        sign = 1.0 if nx >= 0.0 else -1.0
        if tower_a is not None:
            sign = -sign
        if istate == INTERACTION_THROWN:
            vel = getattr(other, "velocity", None)
            speed = (
                math.hypot(float(vel.x()), float(vel.y()))
                if vel is not None
                else 0.0
            )
            mag = min(_THROWN_NUDGE_MAX, max(_WANDER_NUDGE_OMEGA, speed * _THROWN_NUDGE_SCALE))
        else:
            mag = _WANDER_NUDGE_OMEGA
        events = self.world.nudge_tower(tower.tower_id, sign * mag)
        if events:
            self._apply_events(events)

    def forget(self, sprite) -> None:
        """sprite 被移除/关闭时清理其在塔内的簿记。"""
        if sprite is None:
            return
        sid = self._sprite_id(sprite)
        self._clear_sprite_stack_visuals(sprite, sid)
        if self.world.is_stacked(sid):
            events = self.world.forget(sid, now=float(self._clock()))
            self._apply_events(events)
            self._sync_all_towers()
        self._sprites_by_id.pop(sid, None)
        self._bound_anim_by_id.pop(sid, None)
        if getattr(sprite, "_pre_release_hook", None) == self._on_sprite_pre_release:
            sprite._pre_release_hook = None

    def disband_all(self, *, reason: str = "disabled") -> int:
        """温和解散当前全部叠塔并恢复成员至 ``INTERACTION_NORMAL``。"""
        towers = list(self.world.towers())
        count = 0
        for tower in towers:
            events = self.world.disband_tower(tower.tower_id, reason=reason)
            if events:
                self._apply_events(events)
                count += 1
        return count

    # ---------------------------------------------------------------- 每 tick 推进
    def tick(self, sprites, dt: float) -> None:
        self._sync_registry(sprites)
        if not self.is_enabled():
            if self.world.towers():
                self.disband_all(reason="disabled")
            return
        now = float(self._clock())
        # 自由落体落背接管：从高处松手掉到另一只宠或塔顶背上时平滑成塔，避免落底碰撞抖动
        if len(self._sprites_by_id) >= 2:
            for sp in sprites:
                if not getattr(sp, "visible", True):
                    continue
                if getattr(sp, "interaction_state", INTERACTION_NORMAL) != INTERACTION_THROWN:
                    continue
                vel = getattr(sp, "velocity", None)
                vx = float(vel.x()) if vel is not None else 0.0
                vy = float(vel.y()) if vel is not None else 0.0
                if vy <= 0.0:
                    continue
                falling_cand = self._make_candidate(sp)
                candidates = self._collect_candidates(exclude_sprite=sp)
                catch_events = self.world.try_catch_falling(
                    falling_cand, vx, vy, candidates, now=now
                )
                if catch_events:
                    sp.set_velocity(QPointF(0.0, 0.0))
                    sp.interaction_state = INTERACTION_STACKED
                    self._apply_events(catch_events)
                    self._sync_all_towers()
        if not self.world.towers():
            return
        events = self.world.tick(float(dt), now=now)
        if events:
            self._apply_events(events)
        self._sync_all_towers()

    # ---------------------------------------------------------------- 内部：事件与渲染同步
    def _clear_sprite_stack_visuals(self, sprite, sid: str) -> None:
        clear_rot = getattr(sprite, "clear_stack_rotation", None)
        if callable(clear_rot):
            clear_rot()
        self._bound_anim_by_id.pop(sid, None)

    def _apply_events(self, events: list[StackEvent]) -> None:
        for ev in events:
            if ev.kind == "base_brake":
                base = self._sprites_by_id.get(ev.sprite_id or "")
                if base is not None:
                    base.set_velocity(QPointF(0.0, 0.0))
                    base.interaction_state = INTERACTION_STACKED
                    self._bind_stack_anim(base, ev.anim or "stack_lie_down")
            elif ev.kind == "squish":
                sp = self._sprites_by_id.get(ev.sprite_id or "")
                if sp is not None:
                    self._bind_stack_anim(sp, ev.anim or "stack_squish", force=True)
            elif ev.kind == "scatter":
                for mid in ev.member_ids:
                    sp = self._sprites_by_id.get(mid)
                    if sp is None:
                        continue
                    self._clear_sprite_stack_visuals(sp, mid)
                    vx, vy = ev.velocities.get(mid, (0.0, -240.0))
                    sp.set_velocity(QPointF(float(vx), float(vy)))
                    sp.interaction_state = INTERACTION_THROWN
                    self._bind_stack_anim(sp, ev.anim or "stack_scatter", force=True)
            elif ev.kind == "disband":
                for mid in ev.member_ids:
                    sp = self._sprites_by_id.get(mid)
                    if sp is None:
                        continue
                    self._clear_sprite_stack_visuals(sp, mid)
                    sp.set_velocity(QPointF(0.0, 0.0))
                    sp.interaction_state = INTERACTION_NORMAL

            if ev.phrase_kind:
                target_id = ev.sprite_id or (ev.member_ids[0] if ev.member_ids else None)
                if target_id:
                    sp = self._sprites_by_id.get(target_id)
                    if sp is not None:
                        self._emit_bubble(sp, ev.phrase_kind)
            if callable(self._sound_cb):
                target = self._sprites_by_id.get(ev.sprite_id or "")
                try:
                    self._sound_cb(ev.kind, target)
                except Exception:
                    logger.debug("堆堆乐音效回调失败 kind=%s", ev.kind, exc_info=True)

    def _sync_all_towers(self) -> None:
        towers = self.world.towers()
        if not towers:
            return
        for tower in towers:
            self._sync_tower_sprites(tower)
            self._sync_tower_z_order(tower)

    def _sync_tower_sprites(self, tower: PetTower) -> None:
        layout = self.world.member_layout(tower)
        member_by_id = {m.sprite_id: m for m in tower.members}
        for sid, center_x, bottom_y, angle_deg in layout:
            sp = self._sprites_by_id.get(sid)
            if sp is None:
                continue
            sp.interaction_state = INTERACTION_STACKED
            sp.set_velocity(QPointF(0.0, 0.0))
            local_box = (
                sp.stack_box_local()
                if hasattr(sp, "stack_box_local")
                else QRectF(0.0, 0.0, float(sp.rect().width()), float(sp.rect().height()))
            )
            pos_x = center_x - (local_box.x() + local_box.width() * 0.5)
            pos_y = bottom_y - (local_box.y() + local_box.height())
            cur_pos = getattr(sp, "pos", None)
            if (
                cur_pos is None
                or abs(pos_x - float(cur_pos.x())) >= 0.5
                or abs(pos_y - float(cur_pos.y())) >= 0.5
            ):
                sp.set_pos(QPointF(pos_x, pos_y))
            set_rot = getattr(sp, "set_stack_rotation", None)
            if callable(set_rot):
                set_rot(angle_deg)
            member = member_by_id.get(sid)
            if member is not None:
                target_anim = _STATE_TO_ANIM.get(member.state, "stack_lie")
                self._bind_stack_anim(sp, target_anim)

    def _sync_tower_z_order(self, tower: PetTower) -> None:
        """确保同塔成员在 ``overlay.sprites`` 中保持底→顶顺序（高层盖在底层上）。"""
        overlay = self._overlay
        if overlay is None:
            return
        sprites = getattr(overlay, "sprites", None)
        if not isinstance(sprites, list) or len(sprites) < 2:
            return
        tower_sprites = [
            self._sprites_by_id[m.sprite_id]
            for m in tower.members
            if m.sprite_id in self._sprites_by_id
        ]
        if len(tower_sprites) < 2:
            return
        indices = []
        for sp in tower_sprites:
            try:
                indices.append(sprites.index(sp))
            except ValueError:
                return
        if indices == sorted(indices):
            return
        sorted_slots = sorted(indices)
        for slot_idx, sp in zip(sorted_slots, tower_sprites):
            sprites[slot_idx] = sp

    def _categories_for(self, library) -> dict:
        try:
            cached = self._categories_cache.get(library)
        except TypeError:
            cached = None
        if cached is not None:
            return cached
        names = library.names() if hasattr(library, "names") else ()
        cats = catalog.build_categories(
            names,
            manifest=getattr(library, "manifest", None),
            folder_map=getattr(library, "folder_map", None),
            folder_files=getattr(library, "folder_files", None),
        )
        try:
            self._categories_cache[library] = cats
        except TypeError:
            pass
        return cats

    def _bind_stack_anim(self, sprite, target_name: str, *, force: bool = False) -> None:
        sid = self._sprite_id(sprite)
        if not force and self._bound_anim_by_id.get(sid) == target_name:
            return
        lib = getattr(sprite, "library", None)
        if lib is None or not hasattr(lib, "movie"):
            self._bound_anim_by_id[sid] = target_name
            return
        available = lib.names() if hasattr(lib, "names") else ()
        cats = self._categories_for(lib)
        resolved, fallback_mode = catalog.resolve_stack_anim(
            available, target_name, cats
        )
        self._bound_anim_by_id[sid] = target_name
        if resolved is not None and hasattr(sprite, "bind_clip"):
            try:
                sprite.bind_clip(resolved)
            except Exception:
                logger.debug("绑定堆叠动画失败 anim=%s", resolved, exc_info=True)
        if fallback_mode in ("squash", "idle_squash"):
            squash = getattr(sprite, "squash", None)
            if callable(squash):
                squash()

    def _pick_phrase(self, sprite, phrase_kind: str) -> str | None:
        cid = self._character_id(sprite)
        pool: list[str] = []
        if callable(self._phrases_loader):
            try:
                data = self._phrases_loader(cid)
                if isinstance(data, dict):
                    stack_map = data.get("stack")
                    if isinstance(stack_map, dict):
                        raw = stack_map.get(phrase_kind)
                        if isinstance(raw, list):
                            pool = [str(s) for s in raw if isinstance(s, str) and s.strip()]
            except Exception:
                logger.debug("读取堆叠台词失败 cid=%s", cid, exc_info=True)
        if not pool:
            pool = list(DEFAULT_STACK_PHRASES.get(phrase_kind, ()))
        if not pool:
            return None
        return self._rng.choice(pool)

    def _emit_bubble(self, sprite, phrase_kind: str) -> None:
        if not callable(self._bubble_cb):
            return
        text = self._pick_phrase(sprite, phrase_kind)
        if not text:
            return
        try:
            self._bubble_cb(sprite, text)
        except Exception:
            logger.debug("发送堆叠气泡失败 kind=%s", phrase_kind, exc_info=True)
