# -*- coding: utf-8 -*-
"""DualPetInteractionEngine 纯单进程单测（零 Qt、零网络、零 sleep）。"""

from __future__ import annotations

import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pet import catalog
from pet import dual_pet_interaction as dpi
from pet.dual_pet_interaction import (
    COLLISION_BUBBLE_DELAY_MS,
    COLLISION_BICKER_CHASE_PROB,
    COLLISION_BICKER_HIGH_J,
    COLLISION_BICKER_HIGH_PROB,
    COLLISION_BICKER_LOW_J,
    COLLISION_BICKER_LOW_PROB,
    DEFAULT_COLLISION_COOLDOWN_SECS,
    DualPetInteractionEngine,
    bicker_probability,
    pick_collision_mood,
    resolve_slot_agent_source,
)


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now


def _both_bindings(fish_source: str = "auto", cat_source: str = "auto"):
    """槽位 0 = 大肥鱼，槽位 1 = 极其猫。"""
    return {0: ("dsh1", fish_source), 1: ("gemini", cat_source)}


class ResolveSlotAgentSourceTests(unittest.TestCase):
    def test_explicit_sources_returned_unchanged(self) -> None:
        for configured in ("dsh", "agy", "claude", "none"):
            for cid in ("dsh1", "gemini", "claude", "anything", ""):
                self.assertEqual(resolve_slot_agent_source(cid, configured), configured)

    def test_explicit_source_normalizes_case_and_whitespace(self) -> None:
        self.assertEqual(resolve_slot_agent_source("gemini", " DSH "), "dsh")
        self.assertEqual(resolve_slot_agent_source("dsh1", "AGY"), "agy")
        self.assertEqual(resolve_slot_agent_source("gemini", " None "), "none")

    def test_auto_gemini_maps_to_agy(self) -> None:
        for cid in ("gemini", "Gemini", " GEMINI "):
            self.assertEqual(resolve_slot_agent_source(cid, "auto"), "agy", cid)
        self.assertEqual(resolve_slot_agent_source("gemini"), "agy")

    def test_auto_fish_ids_map_to_dsh(self) -> None:
        for cid in ("dsh1", "dsh", "DSH", " DSH1 "):
            self.assertEqual(resolve_slot_agent_source(cid, "auto"), "dsh", cid)

    def test_auto_others_map_to_any(self) -> None:
        for cid in (
            "", "other", "dsh2", "dsh12", "cat", "fish",
            "gemini2", "cat_gemini", "GEMINI-pro", "gemini_cat",
        ):
            self.assertEqual(resolve_slot_agent_source(cid, "auto"), "any", cid)

    def test_auto_claude_maps_to_claude(self) -> None:
        for cid in ("claude", "Claude", " CLAUDE "):
            self.assertEqual(resolve_slot_agent_source(cid, "auto"), "claude", cid)

    def test_unknown_configured_source_maps_to_any(self) -> None:
        self.assertEqual(resolve_slot_agent_source("gemini", "unknown_agent"), "any")
        self.assertEqual(resolve_slot_agent_source("dsh1", ""), "any")

    def test_class_static_method_matches_module_function(self) -> None:
        self.assertEqual(
            DualPetInteractionEngine.resolve_slot_agent_source("gemini", "auto"), "agy"
        )
        self.assertEqual(
            DualPetInteractionEngine.resolve_slot_agent_source("dsh1", "auto"), "dsh"
        )


class CollisionInteractionTests(unittest.TestCase):
    def test_default_collision_cooldown_is_short_debounce(self) -> None:
        self.assertEqual(DEFAULT_COLLISION_COOLDOWN_SECS, 0.8)
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(engine.collision_cooldown, 0.8)
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.0)), 2)
        self.assertEqual(engine.on_collision(0, "a", 1, "b", now=0.799), [])
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.8)), 2)

    def test_returns_two_ordered_instructions_for_fish_and_cat(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        out = engine.on_collision(0, "dsh1", 1, "gemini", now=0.0)
        self.assertEqual(len(out), 2)
        self.assertEqual([item["slot"] for item in out], [0, 1])
        self.assertEqual([item["delay_ms"] for item in out], [0, COLLISION_BUBBLE_DELAY_MS])
        self.assertEqual(COLLISION_BUBBLE_DELAY_MS, 900)
        for item in out:
            self.assertEqual(set(item.keys()), {"slot", "text", "delay_ms"})
            self.assertIsInstance(item["text"], str)
            self.assertTrue(item["text"].strip())
        self.assertNotEqual(out[0]["text"], out[1]["text"])

    def test_fish_cat_lines_follow_the_role_not_the_slot_position(self) -> None:
        forward = DualPetInteractionEngine(clock=_FakeClock())
        pair = forward.on_collision(0, "dsh1", 1, "gemini", now=0.0)

        reverse = DualPetInteractionEngine(clock=_FakeClock())
        swapped = reverse.on_collision(5, "gemini", 9, "dsh1", now=0.0)

        self.assertEqual([item["slot"] for item in swapped], [5, 9])
        self.assertEqual(swapped[0]["text"], pair[1]["text"])  # 猫的台词给猫槽位
        self.assertEqual(swapped[1]["text"], pair[0]["text"])  # 鱼的台词给鱼槽位

    def test_fish_aliases_are_all_recognized_against_gemini(self) -> None:
        for index, fish_id in enumerate(("dsh1", "dsh", "dsh1")):
            engine = DualPetInteractionEngine(clock=_FakeClock())
            out = engine.on_collision(0, fish_id, 1, "gemini", now=0.0)
            self.assertIn("极其猫", out[0]["text"])
            self.assertIn("本喵", out[1]["text"])
            self.assertNotEqual(out[0]["text"], out[1]["text"], index)

    def test_fish_cat_has_at_least_ten_distinct_exchanges_and_rotates(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        exchanges = []
        for i in range(14):
            out = engine.on_collision(0, "dsh1", 1, "gemini", now=i * 10.0)
            self.assertEqual(len(out), 2)
            exchanges.append((out[0]["text"], out[1]["text"]))
        self.assertGreaterEqual(len(set(exchanges)), 10)
        self.assertEqual(len(set(exchanges)), 14)
        # 14 组用完后回到第一组，轮换不是随机/一次性
        wrapped = engine.on_collision(0, "dsh1", 1, "gemini", now=140.0)
        self.assertEqual((wrapped[0]["text"], wrapped[1]["text"]), exchanges[0])

    def test_generic_pairs_get_generic_lines_not_fish_cat_lines(self) -> None:
        fish_engine = DualPetInteractionEngine(clock=_FakeClock())
        fish_cat_texts = set()
        for i in range(14):
            out = fish_engine.on_collision(0, "dsh1", 1, "gemini", now=i * 10.0)
            fish_cat_texts.update(item["text"] for item in out)

        for chars in (("alpha", "beta"), ("dsh1", "dsh1"), ("gemini", "gemini")):
            engine = DualPetInteractionEngine(clock=_FakeClock())
            out = engine.on_collision(2, chars[0], 4, chars[1], now=0.0)
            self.assertEqual([item["slot"] for item in out], [2, 4])
            self.assertEqual(len(out), 2)
            for item in out:
                self.assertTrue(item["text"].strip())
                self.assertNotIn(item["text"], fish_cat_texts)

    def test_generic_lines_rotate_over_multiple_exchanges(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        pairs = set()
        for i in range(6):
            out = engine.on_collision(0, "alpha", 1, "beta", now=i * 10.0)
            pairs.add((out[0]["text"], out[1]["text"]))
        self.assertEqual(len(pairs), 6)

    def test_cooldown_is_keyed_by_unordered_slot_pair(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(len(engine.on_collision(0, "dsh1", 1, "gemini", now=0.0)), 2)
        # 反向 (1, 0) 与同向都落在同一个无序对里
        self.assertEqual(engine.on_collision(1, "gemini", 0, "dsh1", now=0.0), [])
        self.assertEqual(engine.on_collision(0, "dsh1", 1, "gemini", now=0.799), [])
        # 换角色但槽位对相同，仍被节流
        self.assertEqual(engine.on_collision(1, "alpha", 0, "beta", now=0.4), [])
        # 不同槽位对独立计时
        out = engine.on_collision(0, "dsh1", 2, "gemini", now=0.4)
        self.assertEqual([item["slot"] for item in out], [0, 2])
        # 到点（elapsed == cooldown）恢复
        self.assertEqual(len(engine.on_collision(1, "gemini", 0, "dsh1", now=0.8)), 2)

    def test_collision_cooldown_is_configurable(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock(), collision_cooldown=2.5)
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.0)), 2)
        self.assertEqual(engine.on_collision(0, "a", 1, "b", now=2.49), [])
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=2.5)), 2)

    def test_zero_collision_cooldown_never_throttles(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock(), collision_cooldown=0.0)
        for _ in range(3):
            self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=5.0)), 2)

    def test_commit_false_skips_cooldown_until_commit_collision(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        first = engine.on_collision(0, "a", 1, "b", now=0.0, commit=False)
        self.assertEqual(len(first), 2)
        # 未记账：立即重试仍放行
        second = engine.on_collision(0, "a", 1, "b", now=0.1, commit=False)
        self.assertEqual(len(second), 2)
        self.assertNotEqual(first[0]["text"], second[0]["text"])
        # 确认上屏后记账，冷却窗从 commit 时刻开始
        engine.commit_collision(1, 0, now=0.1)
        self.assertEqual(engine.on_collision(0, "a", 1, "b", now=0.5, commit=False), [])
        self.assertEqual(engine.on_collision(0, "a", 1, "b", now=0.85, commit=False), [])
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.95)), 2)

    def test_commit_false_still_respects_existing_cooldown(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.0)), 2)
        self.assertEqual(engine.on_collision(0, "a", 1, "b", now=0.4, commit=False), [])
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.8, commit=False)), 2)

    def test_commit_collision_uses_injected_clock_when_now_omitted(self) -> None:
        clock = _FakeClock(10.0)
        engine = DualPetInteractionEngine(clock=clock)
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", commit=False)), 2)
        engine.commit_collision(0, 1)
        clock.now = 10.5
        self.assertEqual(engine.on_collision(0, "a", 1, "b"), [])
        clock.now = 11.0
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b")), 2)

    def test_injected_clock_used_when_now_omitted(self) -> None:
        clock = _FakeClock(100.0)
        engine = DualPetInteractionEngine(clock=clock)
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b")), 2)
        clock.now = 100.5
        self.assertEqual(engine.on_collision(0, "a", 1, "b"), [])
        clock.now = 101.0
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b")), 2)

    def test_explicit_now_overrides_injected_clock(self) -> None:
        clock = _FakeClock(0.0)
        engine = DualPetInteractionEngine(clock=clock)
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=50.0)), 2)
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=50.5)), 0)
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=51.0)), 2)

    def test_clock_rollback_does_not_deadlock_cooldown(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=100.0)), 2)
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=50.0)), 2)
        self.assertEqual(engine.on_collision(0, "a", 1, "b", now=50.5), [])

    def test_same_slot_is_ignored_without_consuming_cooldown(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(engine.on_collision(0, "dsh1", 0, "gemini", now=0.0), [])
        self.assertEqual(len(engine.on_collision(0, "dsh1", 1, "gemini", now=0.0)), 2)


class AgentEventInteractionTests(unittest.TestCase):
    def test_dsh_approval_lets_only_agy_bound_partner_respond(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        out = engine.on_agent_event("dsh", "approval", _both_bindings(), now=0.0)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["slot"], 1)
        self.assertEqual(set(out[0].keys()), {"slot", "text", "delay_ms"})
        self.assertEqual(out[0]["delay_ms"], 0)
        text = out[0]["text"]
        self.assertIn("审批", text)
        self.assertIn("主人", text)
        self.assertIn("大肥鱼", text)  # 状态源伙伴
        self.assertIn("极其猫", text)  # 响应伙伴自己的称呼

    def test_agy_error_lets_dsh_partner_comfort_or_gossip(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        out = engine.on_agent_event("agy", "error", _both_bindings(), now=0.0)
        self.assertEqual([item["slot"] for item in out], [0])
        text = out[0]["text"]
        self.assertIn("极其猫", text)
        self.assertIn("大肥鱼", text)
        self.assertIn("主人", text)
        self.assertTrue("报错" in text or "瓜" in text)

    def test_all_six_source_state_combinations_respond(self) -> None:
        for source, expected_slot, src_label in (("dsh", 1, "大肥鱼"), ("agy", 0, "极其猫")):
            for state in ("approval", "error", "done"):
                engine = DualPetInteractionEngine(clock=_FakeClock())
                out = engine.on_agent_event(source, state, _both_bindings(), now=0.0)
                self.assertEqual(len(out), 1, (source, state))
                self.assertEqual(out[0]["slot"], expected_slot, (source, state))
                self.assertTrue(out[0]["text"].strip())
                self.assertIn(src_label, out[0]["text"], (source, state))

    def test_response_lines_rotate_for_repeated_events(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        texts = []
        for i in range(4):
            out = engine.on_agent_event("dsh", "approval", _both_bindings(), now=i * 15.0)
            self.assertEqual(len(out), 1)
            texts.append(out[0]["text"])
        self.assertEqual(len(set(texts)), 4)
        wrapped = engine.on_agent_event("dsh", "approval", _both_bindings(), now=60.0)
        self.assertEqual(wrapped[0]["text"], texts[0])

    def test_cooldown_blocks_same_source_state_within_fifteen_seconds(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(len(engine.on_agent_event("dsh", "approval", _both_bindings(), now=0.0)), 1)
        self.assertEqual(engine.on_agent_event("dsh", "approval", _both_bindings(), now=14.999), [])
        self.assertEqual(len(engine.on_agent_event("dsh", "approval", _both_bindings(), now=15.0)), 1)

    def test_cooldown_is_scoped_per_source_and_state(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(len(engine.on_agent_event("dsh", "approval", _both_bindings(), now=0.0)), 1)
        # 同源不同状态：不被 approval 的冷却挡住
        self.assertEqual(len(engine.on_agent_event("dsh", "error", _both_bindings(), now=1.0)), 1)
        self.assertEqual(len(engine.on_agent_event("dsh", "done", _both_bindings(), now=2.0)), 1)
        self.assertEqual(len(engine.on_agent_event("agy", "approval", _both_bindings(), now=3.0)), 1)
        # 同源同状态仍被挡
        self.assertEqual(engine.on_agent_event("dsh", "approval", _both_bindings(), now=5.0), [])
        # 回到各自到点后可再次触发
        self.assertEqual(len(engine.on_agent_event("dsh", "approval", _both_bindings(), now=15.0)), 1)
        self.assertEqual(len(engine.on_agent_event("agy", "approval", _both_bindings(), now=18.0)), 1)

    def test_agent_cooldown_is_configurable(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock(), agent_cooldown=3.0)
        self.assertEqual(len(engine.on_agent_event("dsh", "done", _both_bindings(), now=0.0)), 1)
        self.assertEqual(engine.on_agent_event("dsh", "done", _both_bindings(), now=2.99), [])
        self.assertEqual(len(engine.on_agent_event("dsh", "done", _both_bindings(), now=3.0)), 1)

    def test_same_source_or_unbound_partners_do_not_respond(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        slots = {
            0: ("dsh1", "auto"),   # dsh：与 dsh 事件同源
            1: ("gemini", "dsh"),      # 显式绑定 dsh：覆盖 auto 推断
            2: ("gemini", "none"),     # 关闭绑定
            3: ("unknown", "auto"),    # any：未绑定到另一个源
        }
        self.assertEqual(engine.on_agent_event("dsh", "approval", slots, now=0.0), [])
        # 没有响应者时不应消耗冷却
        out = engine.on_agent_event("dsh", "approval", _both_bindings(), now=0.0)
        self.assertEqual([item["slot"] for item in out], [1])

    def test_explicit_other_source_binding_works_for_any_character(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        slots = {
            0: ("dsh1", "auto"),
            5: ("mystery", "agy"),
        }
        out = engine.on_agent_event("dsh", "error", slots, now=0.0)
        self.assertEqual([item["slot"] for item in out], [5])
        self.assertIn("小伙伴", out[0]["text"])
        self.assertIn("大肥鱼", out[0]["text"])

    def test_explicit_binding_overrides_character_inference(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        slots = {0: ("gemini", "dsh")}
        # 对 dsh 事件：gemini 被显式绑到 dsh（同源，覆盖 auto 推断出的 agy）→ 无人响应
        self.assertEqual(engine.on_agent_event("dsh", "approval", slots, now=0.0), [])
        # 对 agy 事件：gemini 的显式 dsh 绑定正好是另一个源 → 响应，且用猫的称呼
        out = engine.on_agent_event("agy", "done", slots, now=0.0)
        self.assertEqual([item["slot"] for item in out], [0])
        self.assertIn("极其猫", out[0]["text"])
        # 同为 dsh 绑定的鱼对 agy 事件也会作为“另一个源”响应
        out_fish = engine.on_agent_event("agy", "approval", {1: ("dsh", "auto")}, now=0.0)
        self.assertEqual([item["slot"] for item in out_fish], [1])

        # 显式 agy 绑定对 dsh 事件响应，哪怕角色是任意 id
        other = DualPetInteractionEngine(clock=_FakeClock())
        out2 = other.on_agent_event("dsh", "done", {2: ("totally-unknown", "agy")}, now=0.0)
        self.assertEqual([item["slot"] for item in out2], [2])

    def test_multiple_matching_slots_are_sorted_and_staggered(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        slots = {
            7: ("whatever", "agy"),
            0: ("gemini", "auto"),
            3: ("gemini", "agy"),
            1: ("dsh1", "dsh"),
        }
        out = engine.on_agent_event("dsh", "approval", slots, now=0.0)
        self.assertEqual([item["slot"] for item in out], [0, 3, 7])
        self.assertEqual([item["delay_ms"] for item in out], [0, 300, 600])
        self.assertEqual(len({item["text"] for item in out}), 3)

    def test_active_slots_insertion_order_does_not_change_output_order(self) -> None:
        slots_a = {9: ("gemini", "agy"), 2: ("gemini", "agy")}
        slots_b = {2: ("gemini", "agy"), 9: ("gemini", "agy")}
        engine_a = DualPetInteractionEngine(clock=_FakeClock())
        engine_b = DualPetInteractionEngine(clock=_FakeClock())
        out_a = engine_a.on_agent_event("dsh", "done", slots_a, now=0.0)
        out_b = engine_b.on_agent_event("dsh", "done", slots_b, now=0.0)
        self.assertEqual([item["slot"] for item in out_a], [2, 9])
        self.assertEqual(out_a, out_b)

    def test_unknown_source_or_state_is_ignored(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        for source, state in (
            ("dsh", "running"),
            ("dsh", "idle"),
            ("claude", "done"),
            ("", "approval"),
            ("any", "error"),
        ):
            self.assertEqual(engine.on_agent_event(source, state, _both_bindings(), now=0.0), [])
        # 以上都不消耗冷却
        self.assertEqual(len(engine.on_agent_event("dsh", "done", _both_bindings(), now=0.0)), 1)

    def test_source_and_state_are_case_normalized(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        out = engine.on_agent_event(" DSH ", " Approval ", _both_bindings(), now=0.0)
        self.assertEqual([item["slot"] for item in out], [1])
        self.assertEqual(engine.on_agent_event("dsh", "approval", _both_bindings(), now=1.0), [])

    def test_malformed_active_slot_entries_are_skipped(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        slots = {
            0: ("gemini",),
            1: "gemini",
            2: None,
            3: ("gemini", "agy"),
            4: [],
        }
        out = engine.on_agent_event("dsh", "approval", slots, now=0.0)
        self.assertEqual([item["slot"] for item in out], [3])

    def test_empty_or_non_mapping_active_slots_returns_empty(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(engine.on_agent_event("dsh", "approval", {}, now=0.0), [])
        self.assertEqual(engine.on_agent_event("dsh", "approval", None, now=0.0), [])  # type: ignore[arg-type]
        self.assertEqual(engine.on_agent_event("dsh", "approval", [1, 2], now=0.0), [])  # type: ignore[arg-type]

    def test_injected_clock_used_when_now_omitted(self) -> None:
        clock = _FakeClock(10.0)
        engine = DualPetInteractionEngine(clock=clock)
        self.assertEqual(len(engine.on_agent_event("agy", "done", _both_bindings())), 1)
        clock.now = 24.0
        self.assertEqual(engine.on_agent_event("agy", "done", _both_bindings()), [])
        clock.now = 25.0
        self.assertEqual(len(engine.on_agent_event("agy", "done", _both_bindings())), 1)


class EnabledSwitchTests(unittest.TestCase):
    def test_disabled_collision_is_silent_and_does_not_consume_cooldown(self) -> None:
        engine = DualPetInteractionEngine(enabled=False, clock=_FakeClock())
        self.assertEqual(engine.on_collision(0, "dsh1", 1, "gemini", now=0.0), [])
        engine.enabled = True
        self.assertEqual(len(engine.on_collision(0, "dsh1", 1, "gemini", now=0.0)), 2)

    def test_disabled_agent_event_is_silent_and_does_not_consume_cooldown(self) -> None:
        engine = DualPetInteractionEngine(enabled=False, clock=_FakeClock())
        self.assertEqual(engine.on_agent_event("dsh", "approval", _both_bindings(), now=0.0), [])
        engine.set_enabled(True)
        out = engine.on_agent_event("dsh", "approval", _both_bindings(), now=0.0)
        self.assertEqual([item["slot"] for item in out], [1])

    def test_runtime_disable_stops_subsequent_interactions(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(len(engine.on_collision(0, "dsh1", 1, "gemini", now=0.0)), 2)
        self.assertEqual(len(engine.on_agent_event("dsh", "done", _both_bindings(), now=0.0)), 1)
        engine.set_enabled(False)
        self.assertEqual(engine.on_collision(2, "dsh1", 3, "gemini", now=100.0), [])
        self.assertEqual(engine.on_agent_event("agy", "error", _both_bindings(), now=100.0), [])
        # 重新打开后仍可工作（新槽位对 / 新事件不受影响）
        engine.enabled = True
        self.assertEqual(len(engine.on_collision(2, "dsh1", 3, "gemini", now=100.0)), 2)
        self.assertEqual(len(engine.on_agent_event("agy", "error", _both_bindings(), now=100.0)), 1)

    def test_reset_clears_cooldown_and_rotation(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        engine.on_collision(0, "dsh1", 1, "gemini", now=0.0)
        engine.on_agent_event("dsh", "done", _both_bindings(), now=0.0)
        engine.reset()
        first = engine.on_collision(0, "dsh1", 1, "gemini", now=1.0)
        self.assertEqual(len(first), 2)
        self.assertEqual(len(engine.on_agent_event("dsh", "done", _both_bindings(), now=1.0)), 1)

    def test_negative_cooldowns_are_clamped_to_zero(self) -> None:
        engine = DualPetInteractionEngine(
            collision_cooldown=-5.0, agent_cooldown=-1.0, clock=_FakeClock()
        )
        self.assertEqual(engine.collision_cooldown, 0.0)
        self.assertEqual(engine.agent_cooldown, 0.0)
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.0)), 2)
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.0)), 2)
        self.assertEqual(len(engine.on_agent_event("dsh", "done", _both_bindings(), now=0.0)), 1)
        self.assertEqual(len(engine.on_agent_event("dsh", "done", _both_bindings(), now=0.0)), 1)


class _StubRng:
    """固定返回值的随机源桩：可断言是否被消费。"""

    def __init__(self, value: float = 0.0) -> None:
        self.value = float(value)
        self.calls = 0

    def random(self) -> float:
        self.calls += 1
        return self.value


def _fish_cat_pair(out):
    return (out[0]["text"], out[1]["text"])


class CollisionMoodPoolTests(unittest.TestCase):
    def test_explicit_pools_have_required_sizes_and_unique_exchanges(self) -> None:
        self.assertGreaterEqual(len(dpi._FISH_CAT_CUDDLE_EXCHANGES), 8)
        self.assertGreaterEqual(len(dpi._FISH_CAT_BICKER_EXCHANGES), 8)
        self.assertGreaterEqual(len(dpi._FISH_CAT_CURSOR_CHASE_EXCHANGES), 6)
        for pool in (
            dpi._FISH_CAT_CUDDLE_EXCHANGES,
            dpi._FISH_CAT_BICKER_EXCHANGES,
            dpi._FISH_CAT_CURSOR_CHASE_EXCHANGES,
            dpi._GENERIC_CUDDLE_EXCHANGES,
            dpi._GENERIC_BICKER_EXCHANGES,
            dpi._GENERIC_CURSOR_CHASE_EXCHANGES,
        ):
            self.assertTrue(pool)
            self.assertEqual(len(pool), len(set(pool)))
        self.assertGreaterEqual(len(dpi._GENERIC_CUDDLE_EXCHANGES), 1)
        self.assertGreaterEqual(len(dpi._GENERIC_BICKER_EXCHANGES), 1)
        self.assertGreaterEqual(len(dpi._GENERIC_CURSOR_CHASE_EXCHANGES), 1)
        # 三套鱼猫池互不串词，避免“贴贴池里混入互怼词”这类假分池。
        cuddle = set(dpi._FISH_CAT_CUDDLE_EXCHANGES)
        bicker = set(dpi._FISH_CAT_BICKER_EXCHANGES)
        cursor = set(dpi._FISH_CAT_CURSOR_CHASE_EXCHANGES)
        self.assertFalse(cuddle & bicker)
        self.assertFalse(cuddle & cursor)
        self.assertFalse(bicker & cursor)

    def test_bicker_probability_cursor_chase_is_always_one(self) -> None:
        for speed in (0.0, 30.0, 660.0, 1200.0, 5000.0, -10.0):
            self.assertEqual(
                bicker_probability(speed, context="cursor_chase"), 1.0, speed
            )

    def test_bicker_probability_normal_piecewise_linear(self) -> None:
        self.assertAlmostEqual(
            bicker_probability(0.0, context="normal"), COLLISION_BICKER_LOW_PROB
        )
        self.assertAlmostEqual(
            bicker_probability(COLLISION_BICKER_LOW_J), COLLISION_BICKER_LOW_PROB
        )
        self.assertAlmostEqual(
            bicker_probability(COLLISION_BICKER_HIGH_J), COLLISION_BICKER_HIGH_PROB
        )
        self.assertAlmostEqual(
            bicker_probability(5000.0), COLLISION_BICKER_HIGH_PROB
        )
        self.assertAlmostEqual(
            bicker_probability(0.0, context="normal"), 0.15
        )
        self.assertAlmostEqual(
            bicker_probability(COLLISION_BICKER_HIGH_J), 0.85
        )
        mid = (COLLISION_BICKER_LOW_J + COLLISION_BICKER_HIGH_J) / 2.0
        self.assertAlmostEqual(bicker_probability(mid), 0.5)
        # 中段斜率恒定、两端夹住中间值，整体单调不减。
        quarter = (COLLISION_BICKER_LOW_J + mid) / 2.0
        three_quarter = (mid + COLLISION_BICKER_HIGH_J) / 2.0
        self.assertAlmostEqual(
            bicker_probability(mid) - bicker_probability(quarter),
            bicker_probability(three_quarter) - bicker_probability(mid),
        )
        speeds = (0.0, 60.0, 120.0, 300.0, 660.0, 900.0, 1200.0, 2000.0)
        values = [bicker_probability(speed) for speed in speeds]
        self.assertEqual(values, sorted(values))
        self.assertLess(values[0], values[4])
        self.assertLess(values[4], values[-1])

    def test_pick_collision_mood_cursor_chase_never_consumes_random(self) -> None:
        for speed in (0.0, 660.0, 5000.0):
            rng = _StubRng(0.999999)
            self.assertEqual(
                pick_collision_mood(speed, context="cursor_chase", rng=rng),
                "bicker",
            )
            self.assertEqual(rng.calls, 0)

    def test_pick_collision_mood_uses_injected_rng_at_boundaries(self) -> None:
        self.assertEqual(
            pick_collision_mood(0.0, rng=_StubRng(0.149999)), "bicker"
        )
        self.assertEqual(
            pick_collision_mood(0.0, rng=_StubRng(0.150001)), "cuddle"
        )
        self.assertEqual(
            pick_collision_mood(5000.0, rng=_StubRng(0.849999)), "bicker"
        )
        self.assertEqual(
            pick_collision_mood(5000.0, rng=_StubRng(0.850001)), "cuddle"
        )
        mid = (COLLISION_BICKER_LOW_J + COLLISION_BICKER_HIGH_J) / 2.0
        self.assertEqual(
            pick_collision_mood(mid, rng=_StubRng(0.499999)), "bicker"
        )
        self.assertEqual(
            pick_collision_mood(mid, rng=_StubRng(0.500001)), "cuddle"
        )

    def test_engine_cursor_chase_always_hits_fish_cat_cursor_pool(self) -> None:
        rng = _StubRng(0.999999)  # 普通碰撞会抽到贴贴；追逐必须无视它
        engine = DualPetInteractionEngine(
            clock=_FakeClock(), collision_cooldown=0.0, rng=rng
        )
        cursor_pairs = set(dpi._FISH_CAT_CURSOR_CHASE_EXCHANGES)
        seen = set()
        for speed in (0.0, 660.0, 5000.0):
            for _ in range(len(cursor_pairs) + 2):
                out = engine.on_collision(
                    0, "dsh1", 1, "gemini",
                    impact_speed=speed, context="cursor_chase",
                )
                self.assertEqual(len(out), 2)
                pair = _fish_cat_pair(out)
                self.assertIn(pair, cursor_pairs, speed)
                seen.add(pair)
        self.assertEqual(seen, cursor_pairs)
        self.assertEqual(rng.calls, 0)

    def test_engine_cursor_chase_generic_uses_dedicated_cursor_pool(self) -> None:
        rng = _StubRng(0.999999)
        engine = DualPetInteractionEngine(
            clock=_FakeClock(), collision_cooldown=0.0, rng=rng
        )
        cursor_pairs = set(dpi._GENERIC_CURSOR_CHASE_EXCHANGES)
        for speed in (0.0, 660.0, 5000.0):
            for _ in range(len(cursor_pairs)):
                out = engine.on_collision(
                    0, "alpha", 1, "beta",
                    impact_speed=speed, context="cursor_chase",
                )
                self.assertIn(_fish_cat_pair(out), cursor_pairs, speed)
        self.assertEqual(rng.calls, 0)

    def test_engine_normal_speed_selects_mood_pool_by_fixed_seed_rate(self) -> None:
        sample_count = 2000
        low_speed = 0.0
        mid_speed = (COLLISION_BICKER_LOW_J + COLLISION_BICKER_HIGH_J) / 2.0
        high_speed = 5000.0
        cuddle_pairs = set(dpi._FISH_CAT_CUDDLE_EXCHANGES)
        bicker_pairs = set(dpi._FISH_CAT_BICKER_EXCHANGES)

        def bicker_rate(speed: float) -> float:
            engine = DualPetInteractionEngine(
                clock=_FakeClock(),
                collision_cooldown=0.0,
                rng=random.Random(20261222),
            )
            bicker_count = 0
            for _ in range(sample_count):
                out = engine.on_collision(
                    0, "dsh1", 1, "gemini",
                    impact_speed=speed, context="normal",
                )
                pair = _fish_cat_pair(out)
                if pair in bicker_pairs:
                    bicker_count += 1
                else:
                    self.assertIn(pair, cuddle_pairs, speed)
            return bicker_count / float(sample_count)

        low_rate = bicker_rate(low_speed)
        mid_rate = bicker_rate(mid_speed)
        high_rate = bicker_rate(high_speed)
        self.assertAlmostEqual(low_rate, 0.15, delta=0.05)
        self.assertAlmostEqual(mid_rate, 0.50, delta=0.05)
        self.assertAlmostEqual(high_rate, 0.85, delta=0.05)
        self.assertLess(low_rate, mid_rate)
        self.assertLess(mid_rate, high_rate)

    def test_engine_generic_pools_follow_mood_and_cursor_context(self) -> None:
        cuddle_pairs = set(dpi._GENERIC_CUDDLE_EXCHANGES)
        bicker_pairs = set(dpi._GENERIC_BICKER_EXCHANGES)
        cursor_pairs = set(dpi._GENERIC_CURSOR_CHASE_EXCHANGES)
        low_engine = DualPetInteractionEngine(
            clock=_FakeClock(), collision_cooldown=0.0, rng=_StubRng(0.99)
        )
        low_out = low_engine.on_collision(
            0, "alpha", 1, "beta", impact_speed=0.0, context="normal"
        )
        self.assertIn(_fish_cat_pair(low_out), cuddle_pairs)
        high_engine = DualPetInteractionEngine(
            clock=_FakeClock(), collision_cooldown=0.0, rng=_StubRng(0.01)
        )
        high_out = high_engine.on_collision(
            0, "alpha", 1, "beta", impact_speed=5000.0, context="normal"
        )
        self.assertIn(_fish_cat_pair(high_out), bicker_pairs)
        cursor_out = high_engine.on_collision(
            0, "alpha", 1, "beta", impact_speed=0.0, context="cursor_chase"
        )
        self.assertIn(_fish_cat_pair(cursor_out), cursor_pairs)

    def test_default_arguments_keep_legacy_rotation_and_instruction_shape(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        out = engine.on_collision(0, "dsh1", 1, "gemini", now=0.0)
        self.assertEqual(len(out), 2)
        for item in out:
            self.assertEqual(set(item.keys()), {"slot", "text", "delay_ms"})
        self.assertEqual(
            _fish_cat_pair(out), dpi._FISH_CAT_LEGACY_EXCHANGES[0]
        )
        # 显式传默认值（impact_speed=0.0, context="normal"）与缺省调用等价：
        # 不注入 rng 时继续走旧版确定性轮换，而不是随机换池。
        explicit = engine.on_collision(
            0, "dsh1", 1, "gemini", now=10.0,
            impact_speed=0.0, context="normal",
        )
        self.assertEqual(
            _fish_cat_pair(explicit), dpi._FISH_CAT_LEGACY_EXCHANGES[1]
        )
        fresh = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(
            fresh.on_collision(0, "dsh1", 1, "gemini", now=0.0),
            out,
        )
        generic_pairs = set()
        for i in range(6):
            generic_out = engine.on_collision(
                2, "alpha", 3, "beta", now=20.0 + i,
                impact_speed=0.0, context="normal",
            )
            generic_pairs.add(_fish_cat_pair(generic_out))
        self.assertEqual(len(generic_pairs), 6)


class DynamicSettingsTests(unittest.TestCase):
    def test_default_probability_constants_and_engine_attributes(self) -> None:
        self.assertEqual(COLLISION_BICKER_LOW_PROB, 0.15)
        self.assertEqual(COLLISION_BICKER_HIGH_PROB, 0.85)
        self.assertEqual(COLLISION_BICKER_CHASE_PROB, 1.0)
        self.assertAlmostEqual(bicker_probability(0.0), 0.15)
        self.assertAlmostEqual(bicker_probability(5000.0), 0.85)
        self.assertEqual(bicker_probability(0.0, context="cursor_chase"), 1.0)
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertAlmostEqual(engine.low_bicker_prob, 0.15)
        self.assertAlmostEqual(engine.high_bicker_prob, 0.85)
        self.assertAlmostEqual(engine.chase_bicker_prob, 1.0)

    def test_bicker_probability_custom_low_high_and_inverted_slope(self) -> None:
        low_j = COLLISION_BICKER_LOW_J
        high_j = COLLISION_BICKER_HIGH_J
        mid_j = (low_j + high_j) / 2.0
        quarter_j = low_j + (high_j - low_j) * 0.25
        self.assertAlmostEqual(bicker_probability(0.0, low_prob=0.3), 0.3)
        self.assertAlmostEqual(
            bicker_probability(0.0, low_prob=0.3, high_prob=0.9), 0.3
        )
        self.assertAlmostEqual(
            bicker_probability(5000.0, low_prob=0.3, high_prob=0.9), 0.9
        )
        self.assertAlmostEqual(
            bicker_probability(mid_j, low_prob=0.3, high_prob=0.9), 0.6
        )
        self.assertAlmostEqual(
            bicker_probability(quarter_j, low_prob=0.2, high_prob=0.8), 0.35
        )
        # low_prob > high_prob 时同样线性插值（斜率反转为递减）
        self.assertAlmostEqual(
            bicker_probability(0.0, low_prob=0.9, high_prob=0.1), 0.9
        )
        self.assertAlmostEqual(
            bicker_probability(mid_j, low_prob=0.9, high_prob=0.1), 0.5
        )
        self.assertAlmostEqual(
            bicker_probability(high_j, low_prob=0.9, high_prob=0.1), 0.1
        )
        # 两端之外保持夹持，不外推
        self.assertAlmostEqual(
            bicker_probability(-100.0, low_prob=0.9, high_prob=0.1), 0.9
        )
        self.assertAlmostEqual(
            bicker_probability(99999.0, low_prob=0.9, high_prob=0.1), 0.1
        )

    def test_bicker_probability_accepts_chase_prob_and_clamps_all(self) -> None:
        for speed in (0.0, 660.0, 5000.0, -10.0):
            self.assertAlmostEqual(
                bicker_probability(speed, context="cursor_chase", chase_prob=0.4),
                0.4,
            )
            self.assertEqual(
                bicker_probability(speed, context="cursor_chase", chase_prob=-3.0),
                0.0,
            )
            self.assertEqual(
                bicker_probability(speed, context="cursor_chase", chase_prob=9.0),
                1.0,
            )
        self.assertEqual(
            bicker_probability(0.0, low_prob=-1.0, high_prob=0.5), 0.0
        )
        self.assertEqual(
            bicker_probability(0.0, low_prob=0.5, high_prob=2.0), 0.5
        )
        self.assertEqual(
            bicker_probability(5000.0, low_prob=2.0, high_prob=-1.0), 0.0
        )
        # 非法 / NaN 值回退缺省
        self.assertAlmostEqual(bicker_probability(0.0, low_prob="bad"), 0.15)
        self.assertAlmostEqual(
            bicker_probability(0.0, low_prob=float("nan")), 0.15
        )
        self.assertEqual(
            bicker_probability(
                0.0, context="cursor_chase", chase_prob=float("nan")
            ),
            1.0,
        )

    def test_pick_collision_mood_uses_custom_probabilities_and_chase_fallback(self) -> None:
        self.assertEqual(
            pick_collision_mood(
                0.0, low_prob=0.6, high_prob=0.8, rng=_StubRng(0.5)
            ),
            "bicker",
        )
        self.assertEqual(
            pick_collision_mood(
                0.0, low_prob=0.6, high_prob=0.8, rng=_StubRng(0.7)
            ),
            "cuddle",
        )
        self.assertEqual(
            pick_collision_mood(
                0.0, context="cursor_chase", chase_prob=0.4, rng=_StubRng(0.3)
            ),
            "bicker",
        )
        self.assertEqual(
            pick_collision_mood(
                0.0, context="cursor_chase", chase_prob=0.4, rng=_StubRng(0.5)
            ),
            "cuddle",
        )
        # probability == 0 / 1 短路且不消耗随机数
        rng = _StubRng(0.0)
        self.assertEqual(
            pick_collision_mood(
                0.0, context="cursor_chase", chase_prob=0.0, rng=rng
            ),
            "cuddle",
        )
        self.assertEqual(
            pick_collision_mood(
                0.0, context="cursor_chase", chase_prob=1.0, rng=rng
            ),
            "bicker",
        )
        self.assertEqual(rng.calls, 0)

    def test_constructor_accepts_and_clamps_custom_settings(self) -> None:
        engine = DualPetInteractionEngine(
            clock=_FakeClock(),
            low_bicker_prob=0.4,
            high_bicker_prob=0.6,
            chase_bicker_prob=0.25,
            collision_cooldown=-1.0,
        )
        self.assertAlmostEqual(engine.low_bicker_prob, 0.4)
        self.assertAlmostEqual(engine.high_bicker_prob, 0.6)
        self.assertAlmostEqual(engine.chase_bicker_prob, 0.25)
        self.assertEqual(engine.collision_cooldown, 0.0)

        clamped = DualPetInteractionEngine(
            clock=_FakeClock(),
            low_bicker_prob=5.0,
            high_bicker_prob=-2.0,
            chase_bicker_prob=3.0,
            collision_cooldown=1.5,
        )
        self.assertEqual(clamped.low_bicker_prob, 1.0)
        self.assertEqual(clamped.high_bicker_prob, 0.0)
        self.assertEqual(clamped.chase_bicker_prob, 1.0)
        self.assertEqual(clamped.collision_cooldown, 1.5)

    def test_update_settings_hot_updates_and_clamps(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        engine.update_settings(
            collision_cooldown=0.25,
            low_bicker_prob=0.4,
            high_bicker_prob=0.6,
            chase_bicker_prob=0.5,
        )
        self.assertEqual(engine.collision_cooldown, 0.25)
        self.assertAlmostEqual(engine.low_bicker_prob, 0.4)
        self.assertAlmostEqual(engine.high_bicker_prob, 0.6)
        self.assertAlmostEqual(engine.chase_bicker_prob, 0.5)
        # 部分更新只动显式传入项
        engine.update_settings(low_bicker_prob=0.9)
        self.assertAlmostEqual(engine.low_bicker_prob, 0.9)
        self.assertAlmostEqual(engine.high_bicker_prob, 0.6)
        self.assertAlmostEqual(engine.chase_bicker_prob, 0.5)
        self.assertEqual(engine.collision_cooldown, 0.25)
        # 越界钳制
        engine.update_settings(
            collision_cooldown=-3.0,
            low_bicker_prob=-1.0,
            high_bicker_prob=7.0,
            chase_bicker_prob=2.0,
        )
        self.assertEqual(engine.collision_cooldown, 0.0)
        self.assertEqual(engine.low_bicker_prob, 0.0)
        self.assertEqual(engine.high_bicker_prob, 1.0)
        self.assertEqual(engine.chase_bicker_prob, 1.0)

    def test_update_settings_enabled_toggle_preserves_probability_settings(self) -> None:
        engine = DualPetInteractionEngine(
            clock=_FakeClock(), low_bicker_prob=0.3, chase_bicker_prob=0.4
        )
        engine.update_settings(enabled=False)
        self.assertFalse(engine.enabled)
        self.assertAlmostEqual(engine.low_bicker_prob, 0.3)
        self.assertAlmostEqual(engine.chase_bicker_prob, 0.4)
        self.assertEqual(engine.on_collision(0, "a", 1, "b", now=0.0), [])
        self.assertEqual(
            engine.on_agent_event("dsh", "done", _both_bindings(), now=0.0), []
        )
        engine.update_settings(enabled=True)
        self.assertTrue(engine.enabled)
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.0)), 2)

    def test_update_settings_invalid_values_keep_current_settings(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        engine.update_settings(
            collision_cooldown=1.5, low_bicker_prob=0.3, chase_bicker_prob=0.6
        )
        engine.update_settings(
            collision_cooldown="oops",  # type: ignore[arg-type]
            low_bicker_prob=float("nan"),
            high_bicker_prob=None,
            chase_bicker_prob=float("nan"),
        )
        self.assertEqual(engine.collision_cooldown, 1.5)
        self.assertAlmostEqual(engine.low_bicker_prob, 0.3)
        self.assertAlmostEqual(engine.high_bicker_prob, 0.85)
        self.assertAlmostEqual(engine.chase_bicker_prob, 0.6)

    def test_update_settings_changes_collision_cooldown_dynamically(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.0)), 2)
        self.assertEqual(engine.on_collision(0, "a", 1, "b", now=0.5), [])
        engine.update_settings(collision_cooldown=0.2)
        self.assertEqual(engine.collision_cooldown, 0.2)
        # 缩短防抖立即生效，且不重置已记账的碰撞时间戳
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.5)), 2)
        self.assertEqual(engine.on_collision(0, "a", 1, "b", now=0.6), [])
        self.assertEqual(len(engine.on_collision(0, "a", 1, "b", now=0.75)), 2)
        # 调大防抖也能立即收紧
        engine.update_settings(collision_cooldown=2.0)
        self.assertEqual(len(engine.on_collision(2, "x", 3, "y", now=10.0)), 2)
        self.assertEqual(engine.on_collision(2, "x", 3, "y", now=11.5), [])
        self.assertEqual(len(engine.on_collision(2, "x", 3, "y", now=12.0)), 2)

    def test_update_settings_preserves_rotation_cursor(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        first = engine.on_collision(0, "dsh1", 1, "gemini", now=0.0)
        engine.update_settings(collision_cooldown=0.5)
        self.assertEqual(
            engine.on_collision(0, "dsh1", 1, "gemini", now=0.25), []
        )
        second = engine.on_collision(0, "dsh1", 1, "gemini", now=0.5)
        self.assertEqual(len(second), 2)
        self.assertNotEqual(_fish_cat_pair(first), _fish_cat_pair(second))
        self.assertEqual(
            _fish_cat_pair(first), dpi._FISH_CAT_LEGACY_EXCHANGES[0]
        )
        self.assertEqual(
            _fish_cat_pair(second), dpi._FISH_CAT_LEGACY_EXCHANGES[1]
        )

    def test_low_high_probability_hot_update_changes_mood_pool(self) -> None:
        rng = _StubRng(0.5)
        engine = DualPetInteractionEngine(
            clock=_FakeClock(), collision_cooldown=0.0, rng=rng
        )
        cuddle_pairs = set(dpi._FISH_CAT_CUDDLE_EXCHANGES)
        bicker_pairs = set(dpi._FISH_CAT_BICKER_EXCHANGES)
        # 默认低速概率 0.15，抽到 0.5 → 贴贴池
        low_out = engine.on_collision(
            0, "dsh1", 1, "gemini", impact_speed=0.0, context="normal"
        )
        self.assertIn(_fish_cat_pair(low_out), cuddle_pairs)
        # 热更新 low_prob=0.9 后同一随机数 0.5 → 互怼池
        engine.update_settings(low_bicker_prob=0.9)
        updated_out = engine.on_collision(
            0, "dsh1", 1, "gemini", impact_speed=0.0, context="normal"
        )
        self.assertIn(_fish_cat_pair(updated_out), bicker_pairs)
        self.assertNotIn(_fish_cat_pair(updated_out), cuddle_pairs)
        # 反转斜率（low=0.9, high=0.1）：高速处抽到 0.5 → 贴贴池
        engine.update_settings(low_bicker_prob=0.9, high_bicker_prob=0.1)
        high_out = engine.on_collision(
            0, "dsh1", 1, "gemini", impact_speed=5000.0, context="normal"
        )
        self.assertIn(_fish_cat_pair(high_out), cuddle_pairs)
        # 中点概率正好 0.5：draw 0.5 不小于概率 → 贴贴
        mid_j = (COLLISION_BICKER_LOW_J + COLLISION_BICKER_HIGH_J) / 2.0
        self.assertAlmostEqual(
            bicker_probability(mid_j, low_prob=0.9, high_prob=0.1), 0.5
        )
        mid_out = engine.on_collision(
            0, "dsh1", 1, "gemini", impact_speed=mid_j, context="normal"
        )
        self.assertIn(_fish_cat_pair(mid_out), cuddle_pairs)
        # 同样影响通用角色池
        generic_out = engine.on_collision(
            2, "alpha", 3, "beta", impact_speed=5000.0, context="normal"
        )
        self.assertIn(_fish_cat_pair(generic_out), set(dpi._GENERIC_CUDDLE_EXCHANGES))

    def test_lowered_chase_probability_uses_cuddle_pool_when_cuddle_wins(self) -> None:
        rng = _StubRng(0.99)
        engine = DualPetInteractionEngine(
            clock=_FakeClock(), collision_cooldown=0.0, rng=rng
        )
        fish_cat_cuddle = set(dpi._FISH_CAT_CUDDLE_EXCHANGES)
        fish_cat_cursor = set(dpi._FISH_CAT_CURSOR_CHASE_EXCHANGES)
        generic_cuddle = set(dpi._GENERIC_CUDDLE_EXCHANGES)
        generic_cursor = set(dpi._GENERIC_CURSOR_CHASE_EXCHANGES)
        # 默认 chase=1.0：追逐恒互怼，走抢鼠标专属池且不消耗随机数
        default_out = engine.on_collision(
            0, "dsh1", 1, "gemini", context="cursor_chase"
        )
        self.assertIn(_fish_cat_pair(default_out), fish_cat_cursor)
        self.assertEqual(rng.calls, 0)
        # 调低 chase_bicker_prob 后抽到贴贴：必须走贴贴池，不能再用互怼池
        engine.update_settings(chase_bicker_prob=0.5)
        cuddle_out = engine.on_collision(
            0, "dsh1", 1, "gemini", context="cursor_chase"
        )
        self.assertIn(_fish_cat_pair(cuddle_out), fish_cat_cuddle)
        self.assertNotIn(_fish_cat_pair(cuddle_out), fish_cat_cursor)
        self.assertEqual(rng.calls, 1)
        generic_out = engine.on_collision(
            2, "alpha", 3, "beta", context="cursor_chase"
        )
        self.assertIn(_fish_cat_pair(generic_out), generic_cuddle)
        self.assertNotIn(_fish_cat_pair(generic_out), generic_cursor)
        # 调到 0：追逐也恒贴贴且短路不消耗随机数
        engine.update_settings(chase_bicker_prob=0.0)
        calls_before = rng.calls
        forced_cuddle = engine.on_collision(
            0, "dsh1", 1, "gemini", context="cursor_chase"
        )
        self.assertIn(_fish_cat_pair(forced_cuddle), fish_cat_cuddle)
        self.assertEqual(rng.calls, calls_before)

    def test_lowered_chase_probability_still_uses_cursor_pool_when_bicker_wins(self) -> None:
        rng = _StubRng(0.1)
        engine = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=rng,
            chase_bicker_prob=0.5,
        )
        fish_cat_out = engine.on_collision(
            0, "dsh1", 1, "gemini", context="cursor_chase"
        )
        self.assertIn(
            _fish_cat_pair(fish_cat_out), set(dpi._FISH_CAT_CURSOR_CHASE_EXCHANGES)
        )
        generic_out = engine.on_collision(
            2, "alpha", 3, "beta", context="cursor_chase"
        )
        self.assertIn(
            _fish_cat_pair(generic_out), set(dpi._GENERIC_CURSOR_CHASE_EXCHANGES)
        )
        self.assertEqual(rng.calls, 2)

    def test_updated_probabilities_apply_without_explicit_rng(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock(), collision_cooldown=0.0)
        engine.update_settings(low_bicker_prob=1.0, high_bicker_prob=1.0)
        for _ in range(5):
            out = engine.on_collision(0, "alpha", 1, "beta", impact_speed=0.0)
            self.assertIn(
                _fish_cat_pair(out), set(dpi._GENERIC_BICKER_EXCHANGES)
            )
        engine.update_settings(low_bicker_prob=0.0, high_bicker_prob=0.0)
        for _ in range(5):
            out = engine.on_collision(0, "alpha", 1, "beta", impact_speed=0.0)
            self.assertIn(
                _fish_cat_pair(out), set(dpi._GENERIC_CUDDLE_EXCHANGES)
            )


def _make_character_pack(
    root: Path,
    character_id: str,
    manifest: dict | None = None,
    phrases: dict | None = None,
) -> Path:
    """在临时 external_character_dirs 下建一个旧布局角色包并写入 manifest/台词。"""
    pack_root = root / character_id
    (pack_root / "videos").mkdir(parents=True, exist_ok=True)
    payload = dict(manifest or {})
    (pack_root / "manifest.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    if phrases is not None:
        (pack_root / "interaction_phrases.json").write_text(
            json.dumps(phrases, ensure_ascii=False), encoding="utf-8"
        )
    return pack_root


class ManifestAgentSourceTests(unittest.TestCase):
    def test_manifest_default_agent_source_wins_over_legacy_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "characters"
            root.mkdir()
            _make_character_pack(root, "glm", {"default_agent_source": "claude"})
            _make_character_pack(root, "gpt", {"default_agent_source": "none"})
            _make_character_pack(root, "grok", {"default_agent_source": "any"})
            _make_character_pack(root, "kimi", {"default_agent_source": "agy"})
            _make_character_pack(root, "gemini", {"default_agent_source": "none"})
            _make_character_pack(
                root, "qwen", {"default_agent_source": "not-a-valid-source"}
            )
            with patch.object(catalog, "external_character_dirs", return_value=[root]):
                self.assertEqual(resolve_slot_agent_source("glm", "auto"), "claude")
                self.assertEqual(resolve_slot_agent_source("gpt", "auto"), "none")
                self.assertEqual(resolve_slot_agent_source("grok", "auto"), "any")
                self.assertEqual(resolve_slot_agent_source("kimi", "auto"), "agy")
                # manifest 优先于旧包 gemini→agy 兼容映射
                self.assertEqual(resolve_slot_agent_source("gemini", "auto"), "none")
                # manifest 值非法 → 回落旧包兼容映射（qwen 旧映射为 any）
                self.assertEqual(resolve_slot_agent_source("qwen", "auto"), "any")

    def test_legacy_mapping_unchanged_without_manifests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "characters"
            empty.mkdir()
            with patch.object(catalog, "external_character_dirs", return_value=[empty]):
                for cid in ("dsh1", "dsh", " DSH "):
                    self.assertEqual(resolve_slot_agent_source(cid, "auto"), "dsh", cid)
                for cid in ("gemini", "Gemini", " GEMINI "):
                    self.assertEqual(resolve_slot_agent_source(cid, "auto"), "agy", cid)
                for cid in ("claude", "Claude"):
                    self.assertEqual(resolve_slot_agent_source(cid, "auto"), "claude", cid)
                for cid in ("unknown", "gpt", "glm", ""):
                    self.assertEqual(resolve_slot_agent_source(cid, "auto"), "any", cid)

    def test_manifest_source_keyword_priority_and_explicit_configured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "characters"
            empty.mkdir()
            with patch.object(catalog, "external_character_dirs", return_value=[empty]):
                # 显式 manifest_source 优先于旧映射/磁盘 manifest
                self.assertEqual(
                    resolve_slot_agent_source("gemini", "auto", manifest_source="claude"),
                    "claude",
                )
                self.assertEqual(
                    resolve_slot_agent_source("unknown", "auto", manifest_source=" AGY "),
                    "agy",
                )
                self.assertEqual(
                    resolve_slot_agent_source("unknown", "auto", manifest_source="none"),
                    "none",
                )
                # 非法 manifest_source 被忽略 → 继续旧映射
                self.assertEqual(
                    resolve_slot_agent_source("gemini", "auto", manifest_source="bogus"),
                    "agy",
                )
                # configured_source 显式值优先级最高
                self.assertEqual(
                    resolve_slot_agent_source("gemini", "dsh", manifest_source="claude"),
                    "dsh",
                )
                self.assertEqual(
                    resolve_slot_agent_source("glm", "none", manifest_source="agy"),
                    "none",
                )
                # 未知 configured_source 仍按 any 处理
                self.assertEqual(
                    resolve_slot_agent_source("glm", "weird", manifest_source="agy"),
                    "any",
                )

    def test_manifest_source_overrides_package_manifest_too(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "characters"
            root.mkdir()
            _make_character_pack(root, "glm", {"default_agent_source": "claude"})
            with patch.object(catalog, "external_character_dirs", return_value=[root]):
                self.assertEqual(resolve_slot_agent_source("glm", "auto"), "claude")
                self.assertEqual(
                    resolve_slot_agent_source("glm", "auto", manifest_source="agy"),
                    "agy",
                )
                # 非法 manifest_source → 使用角色包 manifest
                self.assertEqual(
                    resolve_slot_agent_source("glm", "auto", manifest_source="bad"),
                    "claude",
                )


class PackageCollisionPhrasesTests(unittest.TestCase):
    def test_pair_lines_from_provider_package_and_role_orientation(self) -> None:
        packages = {
            "glm": {
                "collision": {
                    "cuddle": ["GLM不该被用到的单人"],
                    "pairs": {
                        "gpt": {
                            "bicker": [["狐耳本角色", "GPT对方"]],
                        },
                    },
                },
            },
            "gpt": {
                "collision": {
                    "cuddle": ["GPT不该被用到的单人"],
                    "pairs": {
                        "glm": {
                            "cuddle": [["GPT本角色", "狐耳对方"]],
                        },
                    },
                },
            },
        }
        engine = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=_StubRng(0.01),
            phrases_loader=packages.get,
        )
        # glm 在 slot0：其包里的 (本角色, 对方) 直接对应 (slot0, slot1)
        out = engine.on_collision(0, "glm", 1, "gpt", impact_speed=5000.0)
        self.assertEqual((out[0]["text"], out[1]["text"]), ("狐耳本角色", "GPT对方"))

        swapped_engine = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=_StubRng(0.01),
            phrases_loader=packages.get,
        )
        swapped = swapped_engine.on_collision(0, "gpt", 1, "glm", impact_speed=5000.0)
        self.assertEqual(
            (swapped[0]["text"], swapped[1]["text"]), ("GPT对方", "狐耳本角色")
        )

        # 只有 B 侧包声明成对贴贴台词：方向必须按角色归属重新定向
        cuddle_engine = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=_StubRng(0.99),
            phrases_loader=packages.get,
        )
        cuddle = cuddle_engine.on_collision(
            0, "glm", 1, "gpt", impact_speed=0.0
        )
        self.assertEqual(
            (cuddle[0]["text"], cuddle[1]["text"]), ("狐耳对方", "GPT本角色")
        )

    def test_single_side_pools_are_combined_and_rotated(self) -> None:
        packages = {
            "glm": {"collision": {"cuddle": ["GLM一", "GLM二"]}},
            "gpt": {"collision": {"cuddle": ["GPT甲"]}},
        }
        engine = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=_StubRng(0.99),
            phrases_loader=packages.get,
        )
        pairs = []
        for _ in range(3):
            out = engine.on_collision(0, "glm", 1, "gpt", impact_speed=0.0)
            pairs.append((out[0]["text"], out[1]["text"]))
        self.assertEqual(
            pairs,
            [("GLM一", "GPT甲"), ("GLM二", "GPT甲"), ("GLM一", "GPT甲")],
        )
        swapped = engine.on_collision(0, "gpt", 1, "glm", impact_speed=0.0)
        self.assertEqual(
            (swapped[0]["text"], swapped[1]["text"]), ("GPT甲", "GLM二")
        )

    def test_pairs_take_priority_over_singles_and_fall_back_when_mood_missing(
        self,
    ) -> None:
        packages = {
            "glm": {
                "collision": {
                    "cuddle": ["GLM单人贴贴"],
                    "pairs": {
                        "gpt": {
                            "bicker": [["GLM互怼本角色", "GPT互怼对方"]],
                        },
                    },
                },
            },
            "gpt": {"collision": {"cuddle": ["GPT单人贴贴"]}},
        }
        cuddle_engine = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=_StubRng(0.99),
            phrases_loader=packages.get,
        )
        # cuddle 语气无成对台词 → 回落双方单人贴贴池
        cuddle = cuddle_engine.on_collision(
            0, "glm", 1, "gpt", impact_speed=0.0
        )
        self.assertEqual(
            (cuddle[0]["text"], cuddle[1]["text"]), ("GLM单人贴贴", "GPT单人贴贴")
        )
        bicker_engine = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=_StubRng(0.01),
            phrases_loader=packages.get,
        )
        # bicker 语气成对台词优先于双方单人池（即使双方另有 bicker 单人也不混）
        bicker = bicker_engine.on_collision(
            0, "glm", 1, "gpt", impact_speed=5000.0
        )
        self.assertEqual(
            (bicker[0]["text"], bicker[1]["text"]), ("GLM互怼本角色", "GPT互怼对方")
        )

    def test_single_side_only_or_missing_mood_falls_back_to_generic(self) -> None:
        one_side = {
            "glm": {"collision": {"cuddle": ["只有GLM有贴贴"]}},
        }
        engine = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=_StubRng(0.99),
            phrases_loader=one_side.get,
        )
        out = engine.on_collision(0, "glm", 1, "gpt", impact_speed=0.0)
        self.assertIn(
            (out[0]["text"], out[1]["text"]), set(dpi._GENERIC_CUDDLE_EXCHANGES)
        )

        wrong_mood = {
            "glm": {"collision": {"bicker": ["GLM互怼"]}},
            "gpt": {"collision": {"bicker": ["GPT互怼"]}},
        }
        engine2 = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=_StubRng(0.99),
            phrases_loader=wrong_mood.get,
        )
        out2 = engine2.on_collision(0, "glm", 1, "gpt", impact_speed=0.0)
        self.assertIn(
            (out2[0]["text"], out2[1]["text"]), set(dpi._GENERIC_CUDDLE_EXCHANGES)
        )

    def test_malformed_or_raising_loader_falls_back_safely(self) -> None:
        def raising(_cid):
            raise RuntimeError("坏角色包")

        engine = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=_StubRng(0.99),
            phrases_loader=raising,
        )
        out = engine.on_collision(0, "alpha", 1, "beta", impact_speed=0.0)
        self.assertIn(
            (out[0]["text"], out[1]["text"]), set(dpi._GENERIC_CUDDLE_EXCHANGES)
        )

        malformed = {
            "glm": {
                "collision": {
                    "cuddle": [1, "", None, "   "],
                    "pairs": {"gpt": {"cuddle": [["只有一条"], "坏", [1, "x"]]}},
                },
            },
            "gpt": {"collision": {"cuddle": ["GPT好台词"]}},
        }
        engine2 = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=_StubRng(0.99),
            phrases_loader=malformed.get,
        )
        out2 = engine2.on_collision(0, "glm", 1, "gpt", impact_speed=0.0)
        self.assertIn(
            (out2[0]["text"], out2[1]["text"]), set(dpi._GENERIC_CUDDLE_EXCHANGES)
        )

    def test_no_phrase_loader_preserves_legacy_fish_cat_and_generic_pools(self) -> None:
        no_phrases = lambda _cid: None  # noqa: E731
        engine = DualPetInteractionEngine(
            clock=_FakeClock(), phrases_loader=no_phrases
        )
        out = engine.on_collision(0, "dsh1", 1, "gemini", now=0.0)
        self.assertEqual(
            (out[0]["text"], out[1]["text"]), dpi._FISH_CAT_LEGACY_EXCHANGES[0]
        )
        generic = engine.on_collision(0, "alpha", 1, "beta", now=2.0)
        self.assertEqual(
            (generic[0]["text"], generic[1]["text"]), dpi._GENERIC_LEGACY_EXCHANGES[0]
        )
        # 角色包台词缺失时，显式随机/高速路径仍落到旧鱼猫 bicker 池
        explicit = DualPetInteractionEngine(
            clock=_FakeClock(),
            collision_cooldown=0.0,
            rng=_StubRng(0.01),
            phrases_loader=no_phrases,
        )
        bicker = explicit.on_collision(
            0, "dsh1", 1, "gemini", impact_speed=5000.0
        )
        self.assertIn(
            (bicker[0]["text"], bicker[1]["text"]), set(dpi._FISH_CAT_BICKER_EXCHANGES)
        )

    def test_default_loader_is_lazy_and_reads_new_role_packages_from_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "characters"
            root.mkdir()
            role_sources = {
                "glm": "claude",
                "gpt": "none",
                "grok": "agy",
                "kimi": "any",
                "qwen": "dsh",
            }
            for cid, source in role_sources.items():
                _make_character_pack(
                    root,
                    cid,
                    {
                        "name": cid,
                        "default_agent_source": source,
                        "interaction_phrases_file": "interaction_phrases.json",
                    },
                    {
                        "schema": 1,
                        "collision": {
                            "cuddle": [f"{cid}单人贴贴"],
                            "pairs": {
                                "dsh1": {
                                    "cuddle": [[f"{cid}专属本角色", "DSH1专属对方"]],
                                },
                            },
                        },
                    },
                )
            calls = []

            def counting_loader(cid: str):
                calls.append(cid)
                return original_loader(cid)

            original_loader = catalog.character_interaction_phrases
            with patch.object(
                catalog, "external_character_dirs", return_value=[root]
            ), patch.object(
                catalog, "character_interaction_phrases", side_effect=counting_loader
            ):
                # 构造引擎不得提前读取台词（延迟调用）
                engine = DualPetInteractionEngine(
                    clock=_FakeClock(),
                    collision_cooldown=0.0,
                    rng=_StubRng(0.99),
                )
                self.assertEqual(calls, [])
                for cid, source in role_sources.items():
                    self.assertEqual(
                        resolve_slot_agent_source(cid, "auto"), source, cid
                    )
                    out = engine.on_collision(
                        0, cid, 1, "dsh1", impact_speed=0.0
                    )
                    self.assertEqual(
                        (out[0]["text"], out[1]["text"]),
                        (f"{cid}专属本角色", "DSH1专属对方"),
                        cid,
                    )
                self.assertIn("glm", calls)
                self.assertIn("qwen", calls)
                # 新角色包之间也能用单人台词组合（零硬编码）
                pair = engine.on_collision(0, "glm", 1, "gpt", impact_speed=0.0)
                self.assertEqual(
                    (pair[0]["text"], pair[1]["text"]),
                    ("glm单人贴贴", "gpt单人贴贴"),
                )


if __name__ == "__main__":
    unittest.main()
