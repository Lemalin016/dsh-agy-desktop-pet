# -*- coding: utf-8 -*-
"""DualPetInteractionEngine 纯单进程单测（零 Qt、零网络、零 sleep）。"""

from __future__ import annotations

import unittest

from pet.dual_pet_interaction import (
    COLLISION_BUBBLE_DELAY_MS,
    DEFAULT_COLLISION_COOLDOWN_SECS,
    DualPetInteractionEngine,
    resolve_slot_agent_source,
)


class _FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now


def _both_bindings(fish_source: str = "auto", cat_source: str = "auto"):
    """槽位 0 = 大肥鱼，槽位 1 = 极其猫。"""
    return {0: ("shenshen", fish_source), 1: ("gemini", cat_source)}


class ResolveSlotAgentSourceTests(unittest.TestCase):
    def test_explicit_sources_returned_unchanged(self) -> None:
        for configured in ("dsh", "agy", "none"):
            for cid in ("shenshen", "gemini", "anything", ""):
                self.assertEqual(resolve_slot_agent_source(cid, configured), configured)

    def test_explicit_source_normalizes_case_and_whitespace(self) -> None:
        self.assertEqual(resolve_slot_agent_source("gemini", " DSH "), "dsh")
        self.assertEqual(resolve_slot_agent_source("shenshen", "AGY"), "agy")
        self.assertEqual(resolve_slot_agent_source("gemini", " None "), "none")

    def test_auto_gemini_maps_to_agy(self) -> None:
        for cid in ("gemini", "Gemini", "cat_gemini", "GEMINI-pro", "gemini_cat"):
            self.assertEqual(resolve_slot_agent_source(cid, "auto"), "agy", cid)
        self.assertEqual(resolve_slot_agent_source("gemini"), "agy")

    def test_auto_fish_ids_map_to_dsh(self) -> None:
        for cid in ("shenshen", "dsh", "dsh1", "ShenShen", "DSH", " DSH1 "):
            self.assertEqual(resolve_slot_agent_source(cid, "auto"), "dsh", cid)

    def test_auto_others_map_to_any(self) -> None:
        for cid in ("", "other", "dsh2", "shenshen2", "cat", "fish"):
            self.assertEqual(resolve_slot_agent_source(cid, "auto"), "any", cid)

    def test_unknown_configured_source_maps_to_any(self) -> None:
        self.assertEqual(resolve_slot_agent_source("gemini", "claude"), "any")
        self.assertEqual(resolve_slot_agent_source("shenshen", ""), "any")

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
        out = engine.on_collision(0, "shenshen", 1, "gemini", now=0.0)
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
        pair = forward.on_collision(0, "shenshen", 1, "gemini", now=0.0)

        reverse = DualPetInteractionEngine(clock=_FakeClock())
        swapped = reverse.on_collision(5, "gemini", 9, "shenshen", now=0.0)

        self.assertEqual([item["slot"] for item in swapped], [5, 9])
        self.assertEqual(swapped[0]["text"], pair[1]["text"])  # 猫的台词给猫槽位
        self.assertEqual(swapped[1]["text"], pair[0]["text"])  # 鱼的台词给鱼槽位

    def test_fish_aliases_are_all_recognized_against_gemini(self) -> None:
        for index, fish_id in enumerate(("shenshen", "dsh", "dsh1")):
            engine = DualPetInteractionEngine(clock=_FakeClock())
            out = engine.on_collision(0, fish_id, 1, "gemini", now=0.0)
            self.assertIn("极其猫", out[0]["text"])
            self.assertIn("本喵", out[1]["text"])
            self.assertNotEqual(out[0]["text"], out[1]["text"], index)

    def test_fish_cat_has_at_least_ten_distinct_exchanges_and_rotates(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        exchanges = []
        for i in range(14):
            out = engine.on_collision(0, "shenshen", 1, "gemini", now=i * 10.0)
            self.assertEqual(len(out), 2)
            exchanges.append((out[0]["text"], out[1]["text"]))
        self.assertGreaterEqual(len(set(exchanges)), 10)
        self.assertEqual(len(set(exchanges)), 14)
        # 14 组用完后回到第一组，轮换不是随机/一次性
        wrapped = engine.on_collision(0, "shenshen", 1, "gemini", now=140.0)
        self.assertEqual((wrapped[0]["text"], wrapped[1]["text"]), exchanges[0])

    def test_generic_pairs_get_generic_lines_not_fish_cat_lines(self) -> None:
        fish_engine = DualPetInteractionEngine(clock=_FakeClock())
        fish_cat_texts = set()
        for i in range(14):
            out = fish_engine.on_collision(0, "shenshen", 1, "gemini", now=i * 10.0)
            fish_cat_texts.update(item["text"] for item in out)

        for chars in (("alpha", "beta"), ("shenshen", "dsh1"), ("gemini", "gemini")):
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
        self.assertEqual(len(engine.on_collision(0, "shenshen", 1, "gemini", now=0.0)), 2)
        # 反向 (1, 0) 与同向都落在同一个无序对里
        self.assertEqual(engine.on_collision(1, "gemini", 0, "shenshen", now=0.0), [])
        self.assertEqual(engine.on_collision(0, "shenshen", 1, "gemini", now=0.799), [])
        # 换角色但槽位对相同，仍被节流
        self.assertEqual(engine.on_collision(1, "alpha", 0, "beta", now=0.4), [])
        # 不同槽位对独立计时
        out = engine.on_collision(0, "shenshen", 2, "gemini", now=0.4)
        self.assertEqual([item["slot"] for item in out], [0, 2])
        # 到点（elapsed == cooldown）恢复
        self.assertEqual(len(engine.on_collision(1, "gemini", 0, "shenshen", now=0.8)), 2)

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
        self.assertEqual(engine.on_collision(0, "shenshen", 0, "gemini", now=0.0), [])
        self.assertEqual(len(engine.on_collision(0, "shenshen", 1, "gemini", now=0.0)), 2)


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
            0: ("shenshen", "auto"),   # dsh：与 dsh 事件同源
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
            0: ("shenshen", "auto"),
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
            1: ("shenshen", "dsh"),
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
        self.assertEqual(engine.on_collision(0, "shenshen", 1, "gemini", now=0.0), [])
        engine.enabled = True
        self.assertEqual(len(engine.on_collision(0, "shenshen", 1, "gemini", now=0.0)), 2)

    def test_disabled_agent_event_is_silent_and_does_not_consume_cooldown(self) -> None:
        engine = DualPetInteractionEngine(enabled=False, clock=_FakeClock())
        self.assertEqual(engine.on_agent_event("dsh", "approval", _both_bindings(), now=0.0), [])
        engine.set_enabled(True)
        out = engine.on_agent_event("dsh", "approval", _both_bindings(), now=0.0)
        self.assertEqual([item["slot"] for item in out], [1])

    def test_runtime_disable_stops_subsequent_interactions(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        self.assertEqual(len(engine.on_collision(0, "shenshen", 1, "gemini", now=0.0)), 2)
        self.assertEqual(len(engine.on_agent_event("dsh", "done", _both_bindings(), now=0.0)), 1)
        engine.set_enabled(False)
        self.assertEqual(engine.on_collision(2, "shenshen", 3, "gemini", now=100.0), [])
        self.assertEqual(engine.on_agent_event("agy", "error", _both_bindings(), now=100.0), [])
        # 重新打开后仍可工作（新槽位对 / 新事件不受影响）
        engine.enabled = True
        self.assertEqual(len(engine.on_collision(2, "shenshen", 3, "gemini", now=100.0)), 2)
        self.assertEqual(len(engine.on_agent_event("agy", "error", _both_bindings(), now=100.0)), 1)

    def test_reset_clears_cooldown_and_rotation(self) -> None:
        engine = DualPetInteractionEngine(clock=_FakeClock())
        engine.on_collision(0, "shenshen", 1, "gemini", now=0.0)
        engine.on_agent_event("dsh", "done", _both_bindings(), now=0.0)
        engine.reset()
        first = engine.on_collision(0, "shenshen", 1, "gemini", now=1.0)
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


if __name__ == "__main__":
    unittest.main()
