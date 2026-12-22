# -*- coding: utf-8 -*-
"""概率随动纯算法单测（零 Qt、零网络、零 I/O）。"""

from __future__ import annotations

import unittest

from pet.probability_rebalance import (
    DEFAULT_ABSORB_ORDER,
    DEFAULT_BEHAVIOR_PROBS,
    LruOrderTracker,
    normalize_behavior_probs,
    rebalance_binary_percent,
    rebalance_group_percent,
)


class DefaultsTests(unittest.TestCase):
    def test_default_constants(self) -> None:
        self.assertEqual(
            DEFAULT_BEHAVIOR_PROBS,
            {"idle": 10, "turn": 8, "acts": 48, "move": 34},
        )
        self.assertEqual(sum(DEFAULT_BEHAVIOR_PROBS.values()), 100)
        self.assertEqual(DEFAULT_ABSORB_ORDER, ("idle", "turn", "acts", "move"))
        self.assertEqual(set(DEFAULT_BEHAVIOR_PROBS), set(DEFAULT_ABSORB_ORDER))


class NormalizeBehaviorProbsTests(unittest.TestCase):
    def test_defaults_return_new_dict_each_time(self) -> None:
        first = normalize_behavior_probs(None)  # type: ignore[arg-type]
        second = normalize_behavior_probs(None)  # type: ignore[arg-type]
        self.assertEqual(first, DEFAULT_BEHAVIOR_PROBS)
        self.assertEqual(second, DEFAULT_BEHAVIOR_PROBS)
        self.assertIsNot(first, second)
        self.assertIsNot(first, DEFAULT_BEHAVIOR_PROBS)
        first["idle"] = 99
        self.assertEqual(DEFAULT_BEHAVIOR_PROBS["idle"], 10)
        self.assertEqual(normalize_behavior_probs(DEFAULT_BEHAVIOR_PROBS)["idle"], 10)

    def test_valid_integer_percentages_preserved_without_mutation(self) -> None:
        source = {"idle": 10, "turn": 8, "acts": 48, "move": 34}
        snapshot = dict(source)
        result = normalize_behavior_probs(source)
        self.assertEqual(result, source)
        self.assertEqual(source, snapshot)
        self.assertIsNot(result, source)
        for value in result.values():
            self.assertIsInstance(value, int)
            self.assertGreaterEqual(value, 0)
            self.assertLessEqual(value, 100)
        self.assertEqual(sum(result.values()), 100)

    def test_scales_proportional_weights_to_exactly_one_hundred(self) -> None:
        cases = (
            ({"idle": 1, "turn": 1, "acts": 1, "move": 1}, {"idle": 25, "turn": 25, "acts": 25, "move": 25}),
            ({"idle": 1, "turn": 2, "acts": 3, "move": 4}, {"idle": 10, "turn": 20, "acts": 30, "move": 40}),
            ({"idle": 1, "turn": 1, "acts": 1, "move": 2}, {"idle": 20, "turn": 20, "acts": 20, "move": 40}),
            ({"idle": 1.5, "turn": 2.5, "acts": 3.0, "move": 3.0}, {"idle": 15, "turn": 25, "acts": 30, "move": 30}),
            ({"idle": 50, "turn": 25, "acts": 25, "move": 0}, {"idle": 50, "turn": 25, "acts": 25, "move": 0}),
        )
        for source, expected in cases:
            result = normalize_behavior_probs(source)
            self.assertEqual(result, expected, source)
            self.assertEqual(sum(result.values()), 100)
            for value in result.values():
                self.assertIsInstance(value, int)
                self.assertGreaterEqual(value, 0)
                self.assertLessEqual(value, 100)

    def test_largest_remainder_breaks_ties_deterministically(self) -> None:
        result = normalize_behavior_probs({"idle": 1, "turn": 1, "acts": 1, "move": 0})
        self.assertEqual(result, {"idle": 34, "turn": 33, "acts": 33, "move": 0})
        self.assertEqual(sum(result.values()), 100)

    def test_largest_remainder_pushes_rounding_to_largest_fraction(self) -> None:
        result = normalize_behavior_probs({"idle": 1, "turn": 1, "acts": 1, "move": 1.2})
        # 精确份额 23.81 / 23.81 / 23.81 / 28.57 → 三个小数 .81 里按顺序补 1，
        # 取整后总和必须为 100。
        self.assertEqual(sum(result.values()), 100)
        self.assertTrue(all(isinstance(v, int) and 0 <= v <= 100 for v in result.values()))
        self.assertGreaterEqual(result["move"], result["acts"])

    def test_invalid_inputs_fall_back_to_defaults(self) -> None:
        invalid_inputs = (
            None,
            42,
            "not-a-dict",
            [10, 8, 48, 34],
            {},
            {"idle": 10, "turn": 8, "acts": 48},  # 缺 move
            {"idle": 10, "turn": 8, "acts": 48, "move": -1},
            {"idle": 10, "turn": 8, "acts": 48, "move": "oops"},
            {"idle": 10, "turn": 8, "acts": 48, "move": float("nan")},
            {"idle": 10, "turn": 8, "acts": 48, "move": float("inf")},
            {"idle": 0, "turn": 0, "acts": 0, "move": 0},
            {"idle": -1, "turn": -1, "acts": -1, "move": -1},
        )
        for source in invalid_inputs:
            self.assertEqual(
                normalize_behavior_probs(source),  # type: ignore[arg-type]
                DEFAULT_BEHAVIOR_PROBS,
                repr(source),
            )

    def test_extra_keys_are_ignored(self) -> None:
        source = {"idle": 10, "turn": 8, "acts": 48, "move": 34, "legacy": 77}
        result = normalize_behavior_probs(source)
        self.assertEqual(result, DEFAULT_BEHAVIOR_PROBS)
        self.assertNotIn("legacy", result)
        self.assertEqual(set(result), set(DEFAULT_BEHAVIOR_PROBS))
        self.assertEqual(source["legacy"], 77)


class RebalanceGroupPercentTests(unittest.TestCase):
    def assert_valid_group(self, result: dict, expected_keys=None) -> None:
        self.assertIsInstance(result, dict)
        if expected_keys is not None:
            self.assertEqual(set(result), set(expected_keys))
        for value in result.values():
            self.assertIsInstance(value, int)
            self.assertGreaterEqual(value, 0)
            self.assertLessEqual(value, 100)
        self.assertEqual(sum(result.values()), 100)

    def test_deducts_only_from_first_absorber(self) -> None:
        values = {"idle": 10, "turn": 8, "acts": 48, "move": 34}
        snapshot = dict(values)
        result = rebalance_group_percent(
            values, "move", 44, absorb_order=("idle", "turn", "acts")
        )
        # 只从最靠前的 idle 扣满 10，绝不平摊到 turn / acts
        self.assertEqual(result, {"idle": 0, "turn": 8, "acts": 48, "move": 44})
        self.assertEqual(values, snapshot)
        self.assert_valid_group(result, values)

    def test_partial_delta_leaves_first_absorber_positive_and_others_untouched(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "move", 38, absorb_order=("idle", "turn", "acts")
        )
        self.assertEqual(result, {"idle": 6, "turn": 8, "acts": 48, "move": 38})
        self.assert_valid_group(result, values)

    def test_overflow_only_after_first_absorber_hits_zero(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "move", 49, absorb_order=("idle", "turn", "acts")
        )
        # idle 扣到 0 只够 10，剩余 5 才顺延给 turn（8→3），acts 不动
        self.assertEqual(result, {"idle": 0, "turn": 3, "acts": 48, "move": 49})
        self.assert_valid_group(result)

    def test_overflow_continues_through_multiple_absorbers(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "move", 60, absorb_order=("idle", "turn", "acts")
        )
        self.assertEqual(result, {"idle": 0, "turn": 0, "acts": 40, "move": 60})
        self.assert_valid_group(result)

    def test_increase_is_clamped_at_one_hundred_and_drains_all_others(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "move", 200, absorb_order=("idle", "turn", "acts")
        )
        self.assertEqual(result, {"idle": 0, "turn": 0, "acts": 0, "move": 100})
        self.assert_valid_group(result)

    def test_decrease_gives_entire_delta_to_first_absorber(self) -> None:
        values = {"idle": 10, "turn": 8, "acts": 48, "move": 34}
        result = rebalance_group_percent(
            values, "move", 10, absorb_order=("acts", "turn", "idle")
        )
        # 减少 24：全部加给最靠前的 acts，不进 turn / idle
        self.assertEqual(result, {"idle": 10, "turn": 8, "acts": 72, "move": 10})
        self.assert_valid_group(result)

    def test_decrease_respects_locked_others(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "acts", 20, locked={"idle"}, absorb_order=("idle", "turn", "move")
        )
        # idle 锁定跳过；减少的 28 全部还给最靠前的未锁项 turn
        self.assertEqual(result, {"idle": 10, "turn": 36, "acts": 20, "move": 34})
        self.assert_valid_group(result)

    def test_negative_new_value_is_clamped_to_zero(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "move", -50, locked={"idle"},
            absorb_order=("idle", "turn", "acts"),
        )
        self.assertEqual(result, {"idle": 10, "turn": 42, "acts": 48, "move": 0})
        self.assert_valid_group(result)

    def test_lru_tracker_protects_recently_touched_items(self) -> None:
        tracker = LruOrderTracker(("idle", "turn", "acts", "move"))
        tracker.touch("idle")  # 刚调过 idle → 移到队尾
        self.assertEqual(
            tracker.absorb_order(exclude="move"),
            ["turn", "acts", "idle"],
        )
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "move", 44,
            absorb_order=tracker.absorb_order(exclude="move"),
        )
        # turn 最久未动先被扣到 0（8），再顺延 acts 2；刚调过的 idle 保持 10
        self.assertEqual(result, {"idle": 10, "turn": 0, "acts": 46, "move": 44})
        self.assert_valid_group(result)

    def test_lru_tracker_after_multiple_touches(self) -> None:
        tracker = LruOrderTracker(DEFAULT_ABSORB_ORDER)
        tracker.touch("idle")
        tracker.touch("turn")
        self.assertEqual(tracker.absorb_order(), ["acts", "move", "idle", "turn"])
        result = rebalance_group_percent(
            dict(DEFAULT_BEHAVIOR_PROBS), "move", 37,
            absorb_order=tracker.absorb_order(exclude="move"),
        )
        # 最久未动的 acts 独自吸收 3（48→45）
        self.assertEqual(result, {"idle": 10, "turn": 8, "acts": 45, "move": 37})
        self.assert_valid_group(result)

    def test_lock_one_item_keeps_it_unchanged_and_skips_it_when_absorbing(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "move", 46, locked={"idle"},
            absorb_order=("idle", "turn", "acts"),
        )
        self.assertEqual(result["idle"], 10)
        self.assertEqual(result, {"idle": 10, "turn": 0, "acts": 44, "move": 46})
        self.assert_valid_group(result)

    def test_lock_two_items_keeps_them_unchanged(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "move", 50, locked={"idle", "turn"},
            absorb_order=("idle", "turn", "acts"),
        )
        self.assertEqual(result["idle"], 10)
        self.assertEqual(result["turn"], 8)
        self.assertEqual(result, {"idle": 10, "turn": 8, "acts": 32, "move": 50})
        self.assert_valid_group(result)

    def test_lock_three_items_leaves_single_absorber(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "move", 50, locked={"idle", "turn", "acts"},
            absorb_order=DEFAULT_ABSORB_ORDER,
        )
        # 其他全锁：changed_key 只能等于剩余份额 100 - (10 + 8 + 48) = 34
        self.assertEqual(result, {"idle": 10, "turn": 8, "acts": 48, "move": 34})
        self.assert_valid_group(result)

    def test_all_items_locked_including_changed_key_is_clamped_to_remaining_share(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        for requested in (-100, 0, 34, 80, 999):
            result = rebalance_group_percent(
                values, "move", requested,
                locked={"idle", "turn", "acts", "move"},
            )
            self.assertEqual(result["idle"], 10)
            self.assertEqual(result["turn"], 8)
            self.assertEqual(result["acts"], 48)
            self.assertEqual(result["move"], 34, requested)
            self.assert_valid_group(result)

    def test_max_allowed_accounts_for_locked_sum(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "acts", 90, locked={"idle", "move"},
            absorb_order=("idle", "move", "turn"),
        )
        # max_allowed = 100 - 10 - 34 = 56；其余 8 由唯一未锁项 turn 吸收
        self.assertEqual(result["idle"], 10)
        self.assertEqual(result["move"], 34)
        self.assertEqual(result, {"idle": 10, "turn": 0, "acts": 56, "move": 34})
        self.assert_valid_group(result)

    def test_large_new_value_clamped_to_max_allowed_with_locked_item(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "move", 500, locked={"idle"},
            absorb_order=("idle", "turn", "acts"),
        )
        self.assertEqual(result, {"idle": 10, "turn": 0, "acts": 0, "move": 90})
        self.assert_valid_group(result)

    def test_absorb_order_none_uses_default_priority_then_dict_order(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(values, "move", 44)
        self.assertEqual(result, {"idle": 0, "turn": 8, "acts": 48, "move": 44})
        self.assert_valid_group(result)

        arbitrary = {"a": 20, "b": 30, "c": 50}
        result2 = rebalance_group_percent(arbitrary, "c", 60)
        self.assertEqual(result2, {"a": 10, "b": 30, "c": 60})
        self.assert_valid_group(result2, arbitrary)

    def test_absorb_order_skips_changed_unknown_and_appends_missing_keys(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(
            values, "move", 39, absorb_order=("move", "ghost", "idle")
        )
        # move 是当前项跳过、ghost 不存在跳过 → idle 先吸收 5
        self.assertEqual(result, {"idle": 5, "turn": 8, "acts": 48, "move": 39})
        self.assert_valid_group(result)

        result2 = rebalance_group_percent(
            values, "move", 39, absorb_order=("ghost",)
        )
        # 传入顺序里没有可用键时，按原字典顺序补上未锁项
        self.assertEqual(result2, {"idle": 5, "turn": 8, "acts": 48, "move": 39})
        self.assert_valid_group(result2)

    def test_delta_zero_returns_equal_copy_without_mutation(self) -> None:
        values = dict(DEFAULT_BEHAVIOR_PROBS)
        result = rebalance_group_percent(values, "move", 34)
        self.assertEqual(result, values)
        self.assertIsNot(result, values)
        result["idle"] = 99
        self.assertEqual(values["idle"], 10)

    def test_malformed_group_is_sanitized_to_valid_percentages(self) -> None:
        zero_group = {"a": 0, "b": 0}
        sanitized = rebalance_group_percent(zero_group, "a", 70)
        self.assertEqual(sanitized, {"a": 70, "b": 30})
        self.assert_valid_group(sanitized, zero_group)
        self.assertEqual(zero_group, {"a": 0, "b": 0})

        out_of_range = {"a": 120, "b": 0, "c": 0}
        result = rebalance_group_percent(out_of_range, "c", 999)
        self.assert_valid_group(result, out_of_range)
        self.assertEqual(result["c"], 100)
        self.assertEqual(out_of_range, {"a": 120, "b": 0, "c": 0})

        skewed = {"a": 50, "b": 20}
        result2 = rebalance_group_percent(skewed, "b", 10)
        self.assert_valid_group(result2, skewed)
        self.assertEqual(result2["b"], 10)
        self.assertEqual(skewed, {"a": 50, "b": 20})

    def test_missing_changed_key_returns_sanitized_copy(self) -> None:
        values = {"a": 40, "b": 60}
        result = rebalance_group_percent(values, "ghost", 10)
        self.assertEqual(result, values)
        self.assertIsNot(result, values)
        self.assert_valid_group(result, values)

    def test_empty_values_returns_empty_without_error(self) -> None:
        self.assertEqual(rebalance_group_percent({}, "idle", 10), {})
        self.assertEqual(
            rebalance_group_percent({}, "idle", 10, locked={"idle"}), {}
        )

    def test_all_returned_values_are_plain_ints(self) -> None:
        values = {"idle": 10, "turn": 8, "acts": 48, "move": 34}
        for changed, new_value in (("move", 44), ("idle", 0), ("acts", 56), ("turn", 37.6)):
            result = rebalance_group_percent(values, changed, new_value)
            for key, value in result.items():
                self.assertIs(type(value), int, (changed, key, value))
            self.assert_valid_group(result, values)


class LruOrderTrackerTests(unittest.TestCase):
    def test_initial_order_and_absorb_order(self) -> None:
        tracker = LruOrderTracker(("idle", "turn", "acts", "move"))
        self.assertEqual(tracker.order, ["idle", "turn", "acts", "move"])
        self.assertEqual(tracker.absorb_order(), ["idle", "turn", "acts", "move"])
        self.assertEqual(tracker.absorb_order(exclude="turn"), ["idle", "acts", "move"])
        self.assertEqual(tracker.absorb_order(exclude="unknown"), ["idle", "turn", "acts", "move"])

    def test_touch_moves_key_to_tail(self) -> None:
        tracker = LruOrderTracker(("idle", "turn", "acts", "move"))
        tracker.touch("idle")
        self.assertEqual(tracker.order, ["turn", "acts", "move", "idle"])
        tracker.touch("move")
        self.assertEqual(tracker.order, ["turn", "acts", "idle", "move"])
        # 已在队尾再 touch 保持不变
        tracker.touch("move")
        self.assertEqual(tracker.order, ["turn", "acts", "idle", "move"])
        # 排除当前 key 后按最久未动 → 最近动过排列
        self.assertEqual(
            tracker.absorb_order(exclude="move"), ["turn", "acts", "idle"]
        )

    def test_touch_unknown_key_is_ignored(self) -> None:
        tracker = LruOrderTracker(("a", "b"))
        tracker.touch("ghost")
        self.assertEqual(tracker.order, ["a", "b"])
        self.assertEqual(tracker.absorb_order(), ["a", "b"])

    def test_order_returns_copy_and_init_deduplicates(self) -> None:
        tracker = LruOrderTracker(("a", "b", "a", "c"))
        self.assertEqual(tracker.order, ["a", "b", "c"])
        snapshot = tracker.order
        snapshot.append("mutated")
        snapshot[0] = "changed"
        self.assertEqual(tracker.order, ["a", "b", "c"])
        exclude_list = tracker.absorb_order(exclude="b")
        exclude_list.append("mutated")
        self.assertEqual(tracker.absorb_order(exclude="b"), ["a", "c"])

    def test_empty_tracker(self) -> None:
        tracker = LruOrderTracker(())
        self.assertEqual(tracker.order, [])
        self.assertEqual(tracker.absorb_order(), [])
        tracker.touch("anything")
        self.assertEqual(tracker.order, [])

    def test_tracker_integrates_with_rebalance(self) -> None:
        tracker = LruOrderTracker(DEFAULT_ABSORB_ORDER)
        values = {"idle": 10, "turn": 8, "acts": 48, "move": 34}
        tracker.touch("idle")
        tracker.touch("acts")
        result = rebalance_group_percent(
            values, "move", 36,
            absorb_order=tracker.absorb_order(exclude="move"),
        )
        # turn 最久未动吸收 2（8→6），刚动过的 idle / acts 不动
        self.assertEqual(result, {"idle": 10, "turn": 6, "acts": 48, "move": 36})


class RebalanceBinaryPercentTests(unittest.TestCase):
    def test_returns_complementary_percentages(self) -> None:
        cases = (
            (0, (0, 100)),
            (1, (1, 99)),
            (37, (37, 63)),
            (50, (50, 50)),
            (99, (99, 1)),
            (100, (100, 0)),
        )
        for primary, expected in cases:
            result = rebalance_binary_percent(primary)
            self.assertEqual(result, expected, primary)
            self.assertEqual(sum(result), 100)
            self.assertIsInstance(result, tuple)
            self.assertIs(type(result[0]), int)
            self.assertIs(type(result[1]), int)

    def test_clamps_out_of_range_values(self) -> None:
        self.assertEqual(rebalance_binary_percent(-10), (0, 100))
        self.assertEqual(rebalance_binary_percent(-1), (0, 100))
        self.assertEqual(rebalance_binary_percent(101), (100, 0))
        self.assertEqual(rebalance_binary_percent(999), (100, 0))

    def test_accepts_float_and_bad_values(self) -> None:
        self.assertEqual(rebalance_binary_percent(33.6), (34, 66))
        self.assertEqual(rebalance_binary_percent("bad"), (0, 100))  # type: ignore[arg-type]
        self.assertEqual(rebalance_binary_percent(float("nan")), (0, 100))
        self.assertEqual(rebalance_binary_percent(float("inf")), (0, 100))
        self.assertEqual(rebalance_binary_percent(True), (1, 99))


if __name__ == "__main__":
    unittest.main()
