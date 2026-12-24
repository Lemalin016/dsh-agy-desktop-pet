# -*- coding: utf-8 -*-
"""主槽 ``slot-N`` / 子槽 ``slot-N-M`` 的纯逻辑标识（零 Qt）。

规范表示：主槽是 ``int``（0..128），子槽是字符串 ``"N-M"``（N/M 均为 0..128）。
本模块只负责解析、校验、命名与排序，不读写档案、不依赖配置层。
"""
from __future__ import annotations

import re
from typing import TypeAlias

SlotId: TypeAlias = int | str

SLOT_MIN = 0
SLOT_MAX = 128
CHILD_MAX = 128

_SLOT_INPUT_RE = re.compile(r"^(?:slot-)?(\d+)(?:-(\d+))?$")
_PROFILE_FILENAME_RE = re.compile(r"^config-slot-(\d+(?:-\d+)?)\.json$")

__all__ = [
    "CHILD_MAX",
    "SLOT_MAX",
    "SLOT_MIN",
    "SlotId",
    "child_index_of",
    "child_slot_id",
    "is_child_slot",
    "is_main_slot",
    "normalize_slot_id",
    "parent_slot_of",
    "parse_profile_filename",
    "parse_slot_id",
    "slot_instance_id",
    "slot_profile_filename",
    "slot_sort_key",
    "slot_token",
]


def normalize_slot_id(value) -> SlotId:
    """把合法表示规范化为 ``int`` 主槽或 ``"N-M"`` 子槽；非法抛 ``ValueError``。"""
    if isinstance(value, bool):
        raise ValueError(f"非法槽位标识: {value!r}")
    if isinstance(value, int):
        if not SLOT_MIN <= value <= SLOT_MAX:
            raise ValueError(f"槽位号超出范围: {value!r}")
        return value
    if not isinstance(value, str):
        raise ValueError(f"非法槽位标识类型: {type(value).__name__}")
    match = _SLOT_INPUT_RE.fullmatch(value.strip())
    if match is None:
        raise ValueError(f"非法槽位标识: {value!r}")
    parent = int(match.group(1))
    if not SLOT_MIN <= parent <= SLOT_MAX:
        raise ValueError(f"主槽号超出范围: {value!r}")
    raw_child = match.group(2)
    if raw_child is None:
        return parent
    child = int(raw_child)
    if not 0 <= child <= CHILD_MAX:
        raise ValueError(f"子槽号超出范围: {value!r}")
    return f"{parent}-{child}"


def parse_slot_id(value) -> SlotId | None:
    """不抛异常版本：合法返回规范化标识，非法返回 ``None``。"""
    try:
        return normalize_slot_id(value)
    except (TypeError, ValueError):
        return None


def is_child_slot(sid) -> bool:
    """是否是合法子槽（``"N-M"``）；非法输入按否处理。"""
    parsed = parse_slot_id(sid)
    return isinstance(parsed, str)


def is_main_slot(sid) -> bool:
    """是否是合法主槽（``int``）；非法输入按否处理。"""
    parsed = parse_slot_id(sid)
    return isinstance(parsed, int)


def parent_slot_of(sid) -> int:
    """主槽或子槽所属的主槽号（总是 ``int``）。"""
    normalized = normalize_slot_id(sid)
    if isinstance(normalized, int):
        return normalized
    return int(normalized.split("-", 1)[0])


def child_index_of(sid) -> int | None:
    """子槽返回 M，主槽返回 ``None``。"""
    normalized = normalize_slot_id(sid)
    if isinstance(normalized, int):
        return None
    return int(normalized.split("-", 1)[1])


def child_slot_id(parent: SlotId, child_index: int) -> str:
    """在所属主槽下生成子槽标识；即使传入子槽也绝不产生子子槽。"""
    if isinstance(child_index, bool) or not isinstance(child_index, int):
        raise ValueError(f"非法子槽号: {child_index!r}")
    if not 0 <= child_index <= CHILD_MAX:
        raise ValueError(f"子槽号超出范围: {child_index!r}")
    return f"{parent_slot_of(parent)}-{child_index}"


def slot_token(sid) -> str:
    """槽位文件名/JSON 键令牌：``0`` / ``0-0``。"""
    normalized = normalize_slot_id(sid)
    return str(normalized)


def slot_instance_id(sid) -> str:
    """实例标识：``slot-0`` / ``slot-0-0``。"""
    return f"slot-{slot_token(sid)}"


def slot_profile_filename(sid) -> str:
    """档案文件名：``config-slot-0.json`` / ``config-slot-0-0.json``。"""
    return f"config-slot-{slot_token(sid)}.json"


def slot_sort_key(sid) -> tuple[int, int]:
    """排序键：主槽 ``(N, -1)``，子槽 ``(N, M)``，同主槽下主槽永远在前。"""
    normalized = normalize_slot_id(sid)
    if isinstance(normalized, int):
        return normalized, -1
    parent, child = normalized.split("-", 1)
    return int(parent), int(child)


def parse_profile_filename(name: str) -> SlotId | None:
    """解析 ``config-slot-N.json`` / ``config-slot-N-M.json``；其它名字返回 ``None``。"""
    if not isinstance(name, str):
        return None
    match = _PROFILE_FILENAME_RE.fullmatch(name)
    if match is None:
        return None
    return parse_slot_id(match.group(1))
