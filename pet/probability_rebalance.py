# -*- coding: utf-8 -*-
"""概率随动纯算法模块（Wave 0 Chunk A）。

纯 Python 标准库、零 Qt、零网络、零 I/O：提供行为占比归一化、分组百分比
再平衡（锁定项保护 + 按最久未调整顺序吸收）、二选一百分比钳制，以及给 UI
复用的小巧 LRU 调整顺序追踪器。

口径约定：
- 所有百分比均为 ``0..100`` 的整数，同一组内总和恒为 ``100``；
- 所有函数都不修改入参，返回新对象；
- 概率输入可为 ``int`` / ``float`` / 可转浮点的数值字符串，非法输入回退缺省。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

__all__ = [
    "DEFAULT_BEHAVIOR_PROBS",
    "DEFAULT_ABSORB_ORDER",
    "normalize_behavior_probs",
    "rebalance_group_percent",
    "rebalance_binary_percent",
    "LruOrderTracker",
]

# 桌宠行为占比缺省值（总和 = 100）
DEFAULT_BEHAVIOR_PROBS: Dict[str, int] = {
    "idle": 10,
    "turn": 8,
    "acts": 48,
    "move": 34,
}

# 缺省吸收顺序：越靠前 = 越久未手动调整，优先从它身上扣/加
DEFAULT_ABSORB_ORDER: Tuple[str, ...] = ("idle", "turn", "acts", "move")

_BEHAVIOR_KEYS: Tuple[str, ...] = tuple(DEFAULT_BEHAVIOR_PROBS.keys())
_TOTAL = 100


def _coerce_finite(value: Any) -> Optional[float]:
    """把数值转成有限 float；非数值 / NaN / 无穷返回 ``None``。"""
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number):
        return None
    return number


def _coerce_int(value: Any, default: int = 0) -> int:
    """把数值转成整数（四舍五入）；非法值返回 ``default``。"""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    number = _coerce_finite(value)
    if number is None:
        return int(default)
    return int(round(number))


def _clamp_percent(value: Any, default: int = 0) -> int:
    number = _coerce_int(value, default)
    if number < 0:
        return 0
    if number > _TOTAL:
        return _TOTAL
    return number


def _apportion(total_amount: int, weights: Sequence[float]) -> List[int]:
    """最大余额法把 ``total_amount`` 按权重分成整数份额，总和恒等于目标值。"""
    weight_sum = sum(float(weight) for weight in weights)
    if weight_sum <= 0.0 or not math.isfinite(weight_sum):
        raise ValueError("weights must have a positive finite sum")
    exact = [
        (float(weight) / weight_sum) * float(total_amount) for weight in weights
    ]
    shares = [int(math.floor(value)) for value in exact]
    leftover = total_amount - sum(shares)
    if leftover > 0:
        order = sorted(
            range(len(weights)),
            key=lambda index: (-(exact[index] - shares[index]), index),
        )
        for index in order[:leftover]:
            shares[index] += 1
    elif leftover < 0:
        # 仅防御浮点误差导致的负数余量
        order = sorted(
            range(len(weights)),
            key=lambda index: (exact[index] - shares[index], -index),
        )
        for index in order[: -leftover]:
            shares[index] -= 1
    return shares


def normalize_behavior_probs(probs: Mapping[str, Any]) -> Dict[str, int]:
    """把行为占比清洗成整数且总和恒为 100（每项 ``0..100``）。

    - 只认 :data:`DEFAULT_BEHAVIOR_PROBS` 的四个键，多余键忽略；
    - 缺键、非映射、非数值、NaN/无穷、负数或总和为 0 等无效输入，整体回退
      :data:`DEFAULT_BEHAVIOR_PROBS` 的副本；
    - 有效但总和不为 100 的权重按比例缩放，并用最大余额法取整，保证整数
      总和精确等于 100。
    """
    if not isinstance(probs, Mapping):
        return dict(DEFAULT_BEHAVIOR_PROBS)
    weights: List[float] = []
    for key in _BEHAVIOR_KEYS:
        if key not in probs:
            return dict(DEFAULT_BEHAVIOR_PROBS)
        numeric = _coerce_finite(probs[key])
        if numeric is None or numeric < 0.0:
            return dict(DEFAULT_BEHAVIOR_PROBS)
        weights.append(numeric)
    if sum(weights) <= 0.0:
        return dict(DEFAULT_BEHAVIOR_PROBS)
    try:
        shares = _apportion(_TOTAL, weights)
    except ValueError:
        return dict(DEFAULT_BEHAVIOR_PROBS)
    return {
        key: max(0, min(_TOTAL, share))
        for key, share in zip(_BEHAVIOR_KEYS, shares)
    }


def _sanitize_group(values: Mapping[str, Any]) -> Dict[str, int]:
    """清洗任意百分比分组：钳制每项到 0..100 并归一到总和 100。"""
    keys = list(values.keys())
    if not keys:
        return {}
    clamped = [_clamp_percent(values[key], 0) for key in keys]
    total = sum(clamped)
    if total == _TOTAL:
        return {key: value for key, value in zip(keys, clamped)}
    if total <= 0:
        shares = _apportion(_TOTAL, [1.0] * len(keys))
    else:
        shares = _apportion(_TOTAL, [float(value) for value in clamped])
    return {
        key: max(0, min(_TOTAL, share))
        for key, share in zip(keys, shares)
    }


def _resolve_absorb_order(
    result: Mapping[str, int],
    unlocked_others: Sequence[str],
    absorb_order: Optional[Sequence[str]],
) -> List[str]:
    """把吸收顺序规范化为「只含未锁定的其他项、每项一次」的列表。

    传入 ``absorb_order`` 中未覆盖到的未锁项按原字典顺序补在末尾；传 ``None``
    时优先使用 :data:`DEFAULT_ABSORB_ORDER`，其余键按原字典顺序补上。
    """
    available = set(unlocked_others)
    if absorb_order is not None:
        candidates = list(absorb_order)
    else:
        candidates = [key for key in DEFAULT_ABSORB_ORDER if key in available]
        candidates.extend(key for key in result if key not in candidates)
    ordered: List[str] = []
    seen = set()
    for key in candidates:
        if key in available and key not in seen:
            ordered.append(key)
            seen.add(key)
    for key in unlocked_others:
        if key not in seen:
            ordered.append(key)
            seen.add(key)
    return ordered


def rebalance_group_percent(
    values: Mapping[str, int],
    changed_key: str,
    new_value: int,
    *,
    locked: set[str] | frozenset[str] = frozenset(),
    absorb_order: Optional[Sequence[str]] = None,
) -> Dict[str, int]:
    """把组内 ``changed_key`` 调到 ``new_value``，组内其余项按规则随动。

    规则：
    1. 其他已锁定项（``k in locked and k != changed_key``）保持绝对不变；
    2. ``changed_key`` 的合法上限为
       ``max_allowed = 100 - sum(values[k] for k in other_locked)``；若其他项
       全部被锁定，则 ``changed_key`` 只能等于 ``max_allowed``；
    3. 先把 ``new_value`` 钳制到 ``[0, max_allowed]``，算 ``delta = clamped - old``；
    4. ``delta > 0``（当前项增大）：按 ``absorb_order``（最久未手动动过的在前）
       依次从当前排最前的未锁定项扣减；只有该项扣到 0 仍不够时，余量才顺延到
       下一项；
    5. ``delta < 0``（当前项减小）：按 ``absorb_order`` 依次把余量加给最靠前的
       未锁定项；只有该项加到 100 仍装不下时才顺延到下一项；
    6. 返回新字典，值均为 ``0..100`` 整数、总和恒为 100，且不修改入参。

    输入分组若本就不合法（越界 / 总和非 100），先按 :func:`_sanitize_group`
    清洗归一后再执行上述规则，以始终满足返回值不变量。
    """
    if not isinstance(values, Mapping) or not values:
        return {}
    result = _sanitize_group(values)
    if changed_key not in result:
        return result

    locked_keys = set(locked) if locked else set()
    other_keys = [key for key in result if key != changed_key]
    locked_others = [key for key in other_keys if key in locked_keys]
    unlocked_others = [key for key in other_keys if key not in locked_keys]

    max_allowed = _TOTAL - sum(result[key] for key in locked_others)
    max_allowed = max(0, min(_TOTAL, max_allowed))

    old_value = result[changed_key]
    if not unlocked_others:
        # 其他项全被锁定：当前项只能是剩余的全部份额
        result[changed_key] = max_allowed
        return result

    requested = _coerce_int(new_value, old_value)
    clamped = max(0, min(requested, max_allowed))
    delta = clamped - old_value
    result[changed_key] = clamped
    if delta == 0:
        return result

    ordered = _resolve_absorb_order(result, unlocked_others, absorb_order)
    if delta > 0:
        remaining = delta
        for key in ordered:
            if remaining <= 0:
                break
            take = min(result[key], remaining)
            if take > 0:
                result[key] -= take
                remaining -= take
    else:
        remaining = -delta
        for key in ordered:
            if remaining <= 0:
                break
            capacity = _TOTAL - result[key]
            give = min(capacity, remaining)
            if give > 0:
                result[key] += give
                remaining -= give
    return result


def rebalance_binary_percent(primary_value: int) -> Tuple[int, int]:
    """二选一百分比：钳制主项到 ``0..100``，返回 ``(v, 100 - v)``。"""
    primary = _clamp_percent(primary_value, 0)
    return primary, _TOTAL - primary


class LruOrderTracker:
    """小巧的手动调整顺序追踪器。

    - 内部顺序从「最久未动」到「最近动过」；
    - :meth:`touch` 把已有键移到队尾（最近动过）；未知键忽略；
    - :meth:`absorb_order` 返回最久未动在前、最近动过在后的列表，可排除
      当前正在调整的键，便于 UI 直接交给 :func:`rebalance_group_percent`。
    """

    def __init__(self, keys: Tuple[str, ...]) -> None:
        self._order: List[str] = []
        for key in keys:
            if key not in self._order:
                self._order.append(key)

    @property
    def order(self) -> List[str]:
        """当前顺序（最久未动 → 最近动过）的副本。"""
        return list(self._order)

    def touch(self, key: str) -> None:
        """标记 ``key`` 刚被手动调整，移到队尾（最近动过）。"""
        if key not in self._order:
            return
        self._order.remove(key)
        self._order.append(key)

    def absorb_order(self, exclude: Optional[str] = None) -> List[str]:
        """返回最久未动 → 最近动过的键列表，可排除 ``exclude``。"""
        return [key for key in self._order if key != exclude]
