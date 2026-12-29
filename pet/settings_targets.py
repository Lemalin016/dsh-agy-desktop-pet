# -*- coding: utf-8 -*-
"""设置对象选择器目标模型与跨进程「前往总体设置…」交接（零 Qt 纯逻辑）。

本模块是 Wave C 设置双入口重构的纯逻辑落点：UI 只负责呈现
:class:`SettingsTarget` 列表并在切换对象时调用 ``read_target_per_pet_values`` /
``apply_target_per_pet_values``；这里不导入任何 Qt 模块，也不构造 Config / 窗口。

四类目标：

- ``default``：全体角色默认模板（写主配置 ``config.json`` 的每宠键，不改活宠档案）；
- ``sync_all``：全体默认 + 一键同步全部活跃主槽/子槽（逐槽保留位置/朝向/身份）；
- ``slot:<token>``：指定活跃桌宠（主槽 ``0`` 或子槽 ``0-0``）；
- ``character:<cid>``：按角色预设（自言自语按角色表、点击台词绑定、角色每宠预设，
  并扇出到该角色当前活跃的全部主槽/子槽）。

跨进程交接：设置子进程先保存再原子写出 ``overlay-settings-request.json`` 并正常
关闭释放 ``settings.lock``；主进程巡检到文件且确认锁已释放后才消费并拉起总体设置
窗口，消费即删避免重复拉起。
"""
from __future__ import annotations

import copy
import logging
import math
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from . import config_write_lock as cwl
from . import pet_profiles
from .slot_id import (
    SlotId,
    is_main_slot,
    parse_slot_id,
    slot_instance_id,
    slot_sort_key,
    slot_token,
)

logger = logging.getLogger(__name__)

TARGET_DEFAULT = "default"
TARGET_SYNC_ALL = "sync_all"
TARGET_SLOT = "slot"
TARGET_CHARACTER = "character"

#: 作用域徽章常量（托盘总体设置窗口顶部/分组标注用）。
SCOPE_BADGE_APP = "程序全局"
SCOPE_BADGE_ALL_PETS = "全体角色"
SCOPE_BADGE_PER_TARGET = "按所选对象"

#: 「前往总体设置…」跨进程交接请求文件名（与 settings.lock 同目录）。
SETTINGS_HANDOFF_FILENAME = "overlay-settings-request.json"
HANDOFF_VERSION = 1
#: 交接请求最长保鲜时间（秒）；更早的请求视为设置窗当时已不在 / 过期丢弃。
HANDOFF_MAX_AGE_S = 120.0
#: 主进程检测到请求但 settings.lock 始终未释放的等待上限（秒）；超时丢弃。
HANDOFF_LOCK_TIMEOUT_S = 30.0

_MISSING = object()
_SELF_TALK_PRESET_KEYS = ("self_talk_by_character", "self_talk_texts", "self_talk_image_dir")


@dataclass(frozen=True)
class SettingsTarget:
    """统一对象选择器的一个可选目标。"""

    kind: str
    target_id: str
    label: str
    detail: str
    slot_id: SlotId | None = None
    character_id: str = ""


# ------------------------------------------------------------------ 基础清洗 / 读
def _normalize_keys(keys: Iterable[str] | str) -> list[str]:
    if isinstance(keys, str):
        return [keys]
    seen: set[str] = set()
    out: list[str] = []
    for key in keys or ():
        text = str(key or "")
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def _default_character() -> str:
    from . import catalog

    return str(getattr(catalog, "DEFAULT_CHARACTER", "dsh1") or "dsh1")


def _normalize_character_id(character_id) -> str:
    text = str(character_id or "").strip()
    return text or _default_character()


def _character_name(character_id: str, character_names=None) -> str:
    if isinstance(character_names, Mapping):
        raw = character_names.get(character_id)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    try:
        from . import catalog

        name = str(catalog.character_display_name(character_id) or "").strip()
        if name:
            return name
    except Exception:  # noqa: BLE001 - 显示名绝不阻断目标枚举
        logger.debug("设置对象：读取角色显示名失败: %s", character_id, exc_info=True)
    return character_id


def _normalize_active_slots(config_dir, active_slots=None) -> list[SlotId]:
    if active_slots is None:
        try:
            active = pet_profiles.load_active_set(config_dir)
            raw_slots = active.slots if active.ok else ()
        except Exception:  # noqa: BLE001
            logger.debug("设置对象：读取活跃集合失败", exc_info=True)
            raw_slots = ()
    else:
        raw_slots = active_slots
    seen: set[SlotId] = set()
    slots: list[SlotId] = []
    for raw in raw_slots or ():
        sid = parse_slot_id(raw)
        if sid is None or sid in seen:
            continue
        seen.add(sid)
        slots.append(sid)
    slots.sort(key=slot_sort_key)
    return slots


def _slot_character(config_dir, slot_id: SlotId) -> str:
    try:
        profile = pet_profiles.read_slot_profile(config_dir, slot_id)
    except Exception:  # noqa: BLE001
        logger.debug("设置对象：读取槽 %s 档案失败", slot_id, exc_info=True)
        return _default_character()
    if profile.exists and profile.status == "ok":
        return _normalize_character_id(
            profile.data.get("character") if isinstance(profile.data, Mapping) else None)
    return _default_character()


def _main_data(main_config) -> dict:
    if isinstance(main_config, Mapping):
        return dict(main_config)
    data = getattr(main_config, "data", None)
    if isinstance(data, Mapping):
        return dict(data)
    return {}


def _config_get(main_config, key: str, default=None):
    if isinstance(main_config, Mapping):
        return main_config.get(key, default)
    data = getattr(main_config, "data", None)
    if isinstance(data, Mapping):
        return data.get(key, default)
    getter = getattr(main_config, "get", None)
    if callable(getter):
        try:
            return getter(key, default)
        except TypeError:
            return getter(key)
    return default


def _config_set(main_config, key: str, value) -> None:
    if isinstance(main_config, dict):
        main_config[key] = value
        return
    setter = getattr(main_config, "set", None)
    if callable(setter):
        setter(key, value)
        return
    if isinstance(main_config, Mapping):
        raise TypeError("只读映射不能写入设置")


def _normalize_snapshot(raw: Mapping[str, Any], *, global_map=None) -> dict:
    from .config import normalize_pet_profile_snapshot

    data = dict(raw or {})
    data.setdefault("version", 4)
    return normalize_pet_profile_snapshot(
        data, global_by_character=global_map if isinstance(global_map, Mapping) else None)


def _global_self_talk_map(main_config) -> dict:
    from . import self_talk as self_talk_mod

    raw = _config_get(main_config, "global_self_talk_by_character", {})
    return self_talk_mod.normalize_self_talk_map(raw)


def _character_from_target(target: SettingsTarget) -> str:
    cid = str(target.character_id or "").strip()
    if cid:
        return cid
    target_id = str(target.target_id or "")
    if target_id.startswith(f"{TARGET_CHARACTER}:"):
        return _normalize_character_id(target_id.split(":", 1)[1])
    return ""


def _slot_from_target(target: SettingsTarget) -> SlotId | None:
    if target.slot_id is not None:
        return parse_slot_id(target.slot_id)
    target_id = str(target.target_id or "")
    if target_id.startswith(f"{TARGET_SLOT}:"):
        return parse_slot_id(target_id.split(":", 1)[1])
    if target.kind == TARGET_SLOT:
        return parse_slot_id(target_id)
    return None


# ------------------------------------------------------------------ 目标枚举
def enumerate_settings_targets(
    config_dir: Path | str,
    *,
    active_slots: Iterable | None = None,
    character_names: Mapping[str, str] | None = None,
) -> list[SettingsTarget]:
    """枚举统一对象选择器目标：``default`` → ``sync_all`` → 活跃槽 → 按角色。"""
    config_dir = Path(config_dir)
    slots = _normalize_active_slots(config_dir, active_slots)
    targets: list[SettingsTarget] = [
        SettingsTarget(
            kind=TARGET_DEFAULT,
            target_id=TARGET_DEFAULT,
            label="全体角色默认（新召唤桌宠的默认配置）",
            detail="写入 config.json 全体默认模板；不修改现有桌宠档案。",
        ),
        SettingsTarget(
            kind=TARGET_SYNC_ALL,
            target_id=TARGET_SYNC_ALL,
            label="全体角色（默认 + 一键同步全部活跃桌宠）",
            detail="写入全局默认并同步全部活跃主槽/子槽；保留各自位置、朝向与身份。",
        ),
    ]
    for sid in slots:
        cid = _slot_character(config_dir, sid)
        display_name = _character_name(cid, character_names)
        targets.append(SettingsTarget(
            kind=TARGET_SLOT,
            target_id=f"{TARGET_SLOT}:{slot_token(sid)}",
            label=f"{display_name}（{slot_instance_id(sid)}）",
            detail="仅修改这一只桌宠的每宠设置。",
            slot_id=sid,
        ))

    character_ids: set[str] = {_slot_character(config_dir, sid) for sid in slots}
    try:
        profile_slots = pet_profiles.scan_slot_profiles(config_dir)
    except Exception:  # noqa: BLE001
        profile_slots = set()
    for sid in sorted((s for s in profile_slots if is_main_slot(s)), key=slot_sort_key):
        try:
            profile = pet_profiles.read_slot_profile(config_dir, sid)
        except Exception:  # noqa: BLE001
            continue
        if not profile.exists or profile.status != "ok":
            continue
        raw_cid = (profile.data.get("character")
                   if isinstance(profile.data, Mapping) else None)
        if raw_cid:
            character_ids.add(_normalize_character_id(raw_cid))

    for cid in sorted(cid for cid in character_ids if cid):
        display_name = _character_name(cid, character_names)
        targets.append(SettingsTarget(
            kind=TARGET_CHARACTER,
            target_id=f"{TARGET_CHARACTER}:{cid}",
            label=f"{display_name}（按角色预设）",
            detail="更新该角色预设（自言自语/点击台词/每宠预设）并同步其全部活跃桌宠。",
            character_id=cid,
        ))
    return targets


def enumerate_tray_ui_targets(
    config_dir: Path | str,
    *,
    active_slots: Iterable | None = None,
    character_names: Mapping[str, str] | None = None,
) -> list[SettingsTarget]:
    """托盘总体设置精简两层作用对象列表（去重，无冗余拆项）。

    1. ``sync_all``：全体角色（同步全部桌宠，并作为新召唤默认）；
    2. 各主角色唯一主槽 ``slot:N``（按槽号排序，含在屏与已退出但保留档案的主角色）；
       若某主角色下存在在屏临时分身 ``slot:N-M``，紧跟其主角色缩进列出。
    """
    from .slot_id import child_index_of, parent_slot_of

    config_dir = Path(config_dir)
    active = _normalize_active_slots(config_dir, active_slots)
    active_set = set(active)
    all_disk_slots = sorted(pet_profiles.scan_slot_profiles(config_dir), key=slot_sort_key)

    main_slots: list[int] = []
    seen_main: set[int] = set()
    for sid in (*active, *all_disk_slots):
        if is_main_slot(sid) and sid not in seen_main:
            seen_main.add(sid)
            main_slots.append(sid)
    main_slots.sort()

    children_by_parent: dict[int, list[SlotId]] = {}
    for sid in active:
        if not is_main_slot(sid):
            children_by_parent.setdefault(parent_slot_of(sid), []).append(sid)
    for children in children_by_parent.values():
        children.sort(key=slot_sort_key)

    targets: list[SettingsTarget] = [
        SettingsTarget(
            kind=TARGET_SYNC_ALL,
            target_id=TARGET_SYNC_ALL,
            label="全体角色（同步全部桌宠，并作为新召唤默认）",
            detail="修改后立即同步到当前所有桌宠，并作为后续新召唤桌宠的默认设置。",
        ),
    ]
    for main_sid in main_slots:
        cid = _slot_character(config_dir, main_sid)
        display_name = _character_name(cid, character_names)
        status = "" if main_sid in active_set else " · 未召唤"
        targets.append(SettingsTarget(
            kind=TARGET_SLOT,
            target_id=f"{TARGET_SLOT}:{slot_token(main_sid)}",
            label=f"{display_name}（主角色 · {slot_instance_id(main_sid)}{status}）",
            detail="仅修改该主角色的独立设置（含自言自语与点击台词）。",
            slot_id=main_sid,
            character_id=cid,
        ))
        for child_sid in children_by_parent.get(main_sid, ()):
            cidx = child_index_of(child_sid)
            clone_num = (cidx + 1) if cidx is not None else 1
            targets.append(SettingsTarget(
                kind=TARGET_SLOT,
                target_id=f"{TARGET_SLOT}:{slot_token(child_sid)}",
                label=f"  └ {display_name} · 分身 {clone_num}（{slot_instance_id(child_sid)}）",
                detail="仅修改这一只临时分身的设置，不影响主角色与其他分身。",
                slot_id=child_sid,
                character_id=cid,
            ))
    return targets


# ------------------------------------------------------------------ 读目标值
def _read_main_defaults(main_config, keys: list[str]) -> dict[str, Any]:
    main_data = _main_data(main_config)
    raw = dict(main_data)
    saved_defaults = main_data.get("default_pet_settings")
    if isinstance(saved_defaults, Mapping):
        for key, value in saved_defaults.items():
            if key in pet_profiles.PER_PET_KEYS:
                raw[key] = copy.deepcopy(value)
    raw.setdefault("version", 4)
    normalized = _normalize_snapshot(raw, global_map=main_data.get("global_self_talk_by_character"))
    result: dict[str, Any] = {}
    for key in keys:
        if key in pet_profiles.PER_PET_KEYS:
            result[key] = copy.deepcopy(normalized.get(key))
        elif key in main_data:
            result[key] = copy.deepcopy(main_data.get(key))
        else:
            value = _config_get(main_config, key, None)
            if value is not None:
                result[key] = copy.deepcopy(value)
            elif key in normalized:
                result[key] = copy.deepcopy(normalized.get(key))
            elif key == "click_talk_bindings":
                result[key] = {}
            else:
                result[key] = None
    return result


def _read_slot_values(config_dir: Path, main_config, slot_id: SlotId,
                      keys: list[str]) -> dict[str, Any]:
    try:
        profile = pet_profiles.read_slot_profile(config_dir, slot_id)
    except Exception:  # noqa: BLE001
        logger.debug("设置对象：读取槽 %s 档案失败", slot_id, exc_info=True)
        profile = None
    data = (dict(profile.data)
            if profile is not None and isinstance(profile.data, Mapping) else {})
    normalized = _normalize_snapshot(
        data, global_map=_config_get(main_config, "global_self_talk_by_character", {}))
    main_data = _main_data(main_config)
    result: dict[str, Any] = {}
    for key in keys:
        if key in pet_profiles.PER_PET_KEYS:
            result[key] = copy.deepcopy(normalized.get(key))
        elif key in main_data:
            result[key] = copy.deepcopy(main_data.get(key))
        else:
            result[key] = (copy.deepcopy(normalized.get(key))
                           if key in normalized else ({} if key == "click_talk_bindings" else None))
    return result


def _read_character_values(config_dir: Path, main_config, cid: str,
                           keys: list[str]) -> dict[str, Any]:
    main_data = _main_data(main_config)
    global_map = _global_self_talk_map(main_config)
    raw: dict[str, Any] = {}
    # 1) 该角色已有主槽档案（取编号最小的主槽）作为底稿
    try:
        main_slots = sorted(
            (sid for sid in pet_profiles.scan_slot_profiles(config_dir)
             if is_main_slot(sid)), key=slot_sort_key)
    except Exception:  # noqa: BLE001
        main_slots = []
    for sid in main_slots:
        try:
            profile = pet_profiles.read_slot_profile(config_dir, sid)
        except Exception:  # noqa: BLE001
            continue
        if not profile.exists or profile.status != "ok":
            continue
        data = dict(profile.data) if isinstance(profile.data, Mapping) else {}
        if _normalize_character_id(data.get("character")) != cid:
            continue
        raw.update({k: copy.deepcopy(v) for k, v in data.items()
                    if k in pet_profiles.PER_PET_KEYS and v is not None})
        break

    # 2) character_profiles[cid]：点击台词绑定 + 角色每宠预设
    profiles = _config_get(main_config, "character_profiles", {})
    profile_entry = (profiles.get(cid)
                     if isinstance(profiles, Mapping) else None)
    if isinstance(profile_entry, Mapping):
        preset = profile_entry.get("pet_preset")
        if isinstance(preset, Mapping):
            raw.update({k: copy.deepcopy(v) for k, v in preset.items()
                        if k in pet_profiles.PER_PET_KEYS and v is not None})
        for key in keys:
            if key in pet_profiles.PER_PET_KEYS and key in profile_entry:
                raw[key] = copy.deepcopy(profile_entry[key])

    # 3) global_self_talk_by_character[cid]：角色级自言自语预设
    entry = global_map.get(cid)
    if isinstance(entry, Mapping) and entry:
        by_char = raw.get("self_talk_by_character")
        by_char = dict(by_char) if isinstance(by_char, Mapping) else {}
        by_char[cid] = dict(entry)
        raw["self_talk_by_character"] = by_char

    raw["character"] = cid
    normalized = _normalize_snapshot(raw, global_map=global_map)
    bindings: dict = {}
    if isinstance(profile_entry, Mapping):
        raw_bindings = profile_entry.get("click_talk_bindings")
        if isinstance(raw_bindings, Mapping):
            bindings = copy.deepcopy(dict(raw_bindings))
    result: dict[str, Any] = {}
    for key in keys:
        if key in pet_profiles.PER_PET_KEYS:
            result[key] = copy.deepcopy(normalized.get(key))
        elif key == "click_talk_bindings":
            result[key] = bindings
        elif key in main_data:
            result[key] = copy.deepcopy(main_data.get(key))
        else:
            result[key] = (copy.deepcopy(normalized.get(key))
                           if key in normalized else None)
    return result


def read_target_per_pet_values(
    config_dir: Path | str,
    main_config,
    target: SettingsTarget,
    keys: Iterable[str],
) -> dict[str, Any]:
    """读取目标对象的每宠键当前值（缺键回退同源默认，slot 绝不回落 slot-0）。"""
    key_list = _normalize_keys(keys)
    if not key_list:
        return {}
    kind = str(getattr(target, "kind", "") or "")
    if kind in (TARGET_DEFAULT, TARGET_SYNC_ALL):
        return _read_main_defaults(main_config, key_list)
    if kind == TARGET_SLOT:
        sid = _slot_from_target(target)
        if sid is None:
            return {key: None for key in key_list}
        return _read_slot_values(Path(config_dir), main_config, sid, key_list)
    if kind == TARGET_CHARACTER:
        cid = _character_from_target(target)
        if not cid:
            return {key: None for key in key_list}
        return _read_character_values(Path(config_dir), main_config, cid, key_list)
    return _read_main_defaults(main_config, key_list)


# ------------------------------------------------------------------ 写目标值
def _write_main_defaults(main_config, values: Mapping[str, Any]) -> None:
    existing = _config_get(main_config, "default_pet_settings", {})
    merged = dict(existing) if isinstance(existing, Mapping) else {}
    changed = False
    for key, value in values.items():
        if key in pet_profiles.PER_PET_KEYS:
            val_copy = copy.deepcopy(value)
            merged[key] = val_copy
            changed = True
            _config_set(main_config, key, copy.deepcopy(value))
    if changed:
        _config_set(main_config, "default_pet_settings", merged)


def _profile_values(values: Mapping[str, Any], *, keep_character: bool = False) -> dict[str, Any]:
    allowed = set(pet_profiles.PER_PET_SETTING_KEYS)
    if not keep_character:
        allowed.discard("character")
    return {key: copy.deepcopy(value) for key, value in values.items()
            if key in allowed}


def _write_slot_profile(config_dir: Path, slot_id: SlotId,
                        values: Mapping[str, Any]) -> bool:
    result = pet_profiles.write_profile_settings(
        config_dir, slot_id, values, user_customized=True)
    if not result.ok:
        logger.warning("设置对象：槽 %s 写入失败：%s（%s）",
                       slot_instance_id(slot_id), result.status, result.reason)
    return bool(result.ok)


def _apply_sync_all(config_dir: Path, main_config, values: Mapping[str, Any],
                    active_slots=None) -> list[SlotId]:
    _write_main_defaults(main_config, values)
    slots = _normalize_active_slots(config_dir, active_slots)
    profile_values = _profile_values(values)
    affected: list[SlotId] = []
    for sid in slots:
        if _write_slot_profile(config_dir, sid, profile_values):
            affected.append(sid)
    return affected


def _update_character_tables(main_config, cid: str,
                             values: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """更新主配置里按角色的自言自语表 / 点击台词绑定 / 每宠预设，返回 (global_map, profiles)。"""
    from . import self_talk as self_talk_mod

    global_map = _global_self_talk_map(main_config)
    texts_marker = _MISSING
    image_marker = _MISSING
    if "self_talk_by_character" in values and isinstance(values["self_talk_by_character"], Mapping):
        raw_entry = values["self_talk_by_character"].get(cid)
        if isinstance(raw_entry, Mapping):
            if "texts" in raw_entry:
                texts_marker = raw_entry.get("texts")
            if "image_dir" in raw_entry:
                image_marker = raw_entry.get("image_dir")
    if "self_talk_texts" in values:
        texts_marker = values.get("self_talk_texts")
    if "self_talk_image_dir" in values:
        image_marker = values.get("self_talk_image_dir")
    if texts_marker is not _MISSING or image_marker is not _MISSING:
        kwargs: dict[str, Any] = {}
        if texts_marker is not _MISSING:
            kwargs["texts"] = texts_marker
        if image_marker is not _MISSING:
            kwargs["image_dir"] = image_marker
        global_map, _, _ = self_talk_mod.update_global_character_override(
            global_map, cid, **kwargs)
        _config_set(main_config, "global_self_talk_by_character", global_map)

    if "click_talk_bindings" in values:
        bindings = values.get("click_talk_bindings")
        bindings = dict(bindings) if isinstance(bindings, Mapping) else {}
        setter = getattr(main_config, "set_click_talk_bindings", None)
        if callable(setter):
            setter(cid, bindings)
        else:
            profiles = _config_get(main_config, "character_profiles", {})
            profiles = copy.deepcopy(profiles) if isinstance(profiles, Mapping) else {}
            entry = profiles.get(cid)
            entry = dict(entry) if isinstance(entry, Mapping) else {}
            entry["click_talk_bindings"] = bindings
            profiles[cid] = entry
            _config_set(main_config, "character_profiles", profiles)

    preset_values = {
        key: copy.deepcopy(value) for key, value in values.items()
        if key in pet_profiles.PER_PET_SETTING_KEYS
        and key != "character"
        and key not in _SELF_TALK_PRESET_KEYS
    }
    profiles = _config_get(main_config, "character_profiles", {})
    profiles = copy.deepcopy(profiles) if isinstance(profiles, Mapping) else {}
    if preset_values:
        entry = profiles.get(cid)
        entry = dict(entry) if isinstance(entry, Mapping) else {}
        preset = entry.get("pet_preset")
        preset = dict(preset) if isinstance(preset, Mapping) else {}
        preset.update(preset_values)
        entry["pet_preset"] = preset
        profiles[cid] = entry
        _config_set(main_config, "character_profiles", profiles)
    elif not isinstance(profiles.get(cid), Mapping):
        profiles = dict(profiles)
    return global_map, profiles


def _character_slot_values(config_dir: Path, slot_id: SlotId, cid: str,
                           values: Mapping[str, Any], global_map: Mapping[str, Any]) -> dict[str, Any]:
    from . import self_talk as self_talk_mod

    out = {
        key: copy.deepcopy(value) for key, value in values.items()
        if key in pet_profiles.PER_PET_SETTING_KEYS
        and key not in {"character", *_SELF_TALK_PRESET_KEYS}
    }
    st_texts = values.get("self_talk_texts", _MISSING)
    st_image = values.get("self_talk_image_dir", _MISSING)
    if "self_talk_by_character" in values:
        raw_map = values.get("self_talk_by_character")
        if isinstance(raw_map, Mapping):
            raw_entry = raw_map.get(cid)
            if isinstance(raw_entry, Mapping):
                if "texts" in raw_entry and st_texts is _MISSING:
                    st_texts = raw_entry.get("texts")
                if "image_dir" in raw_entry and st_image is _MISSING:
                    st_image = raw_entry.get("image_dir")
    if st_texts is not _MISSING or st_image is not _MISSING:
        try:
            profile = pet_profiles.read_slot_profile(config_dir, slot_id)
            data = dict(profile.data) if isinstance(profile.data, Mapping) else {}
        except Exception:  # noqa: BLE001
            data = {}
        by_char = self_talk_mod.clean_self_talk_by_character(data.get("self_talk_by_character"))
        entry = dict(by_char.get(cid, {}))
        if st_texts is not _MISSING and st_texts is not None:
            entry["texts"] = list(st_texts) if not isinstance(st_texts, str) else [st_texts]
        if st_image is not _MISSING and st_image is not None:
            entry["image_dir"] = str(st_image)
        if entry:
            by_char[cid] = entry
        else:
            by_char.pop(cid, None)
        eff_texts, eff_image, _, _ = self_talk_mod.resolve_effective_self_talk(
            cid, by_char, global_by_character=global_map)
        out["self_talk_by_character"] = by_char
        out["self_talk_texts"] = eff_texts
        out["self_talk_image_dir"] = eff_image
    return out


def apply_target_per_pet_values(
    config_dir: Path | str,
    main_config,
    target: SettingsTarget,
    values: Mapping[str, Any],
    *,
    active_slots: Iterable | None = None,
) -> list[SlotId]:
    """把每宠键值应用到目标对象，返回受影响的活跃槽列表（主槽 int / 子槽 ``N-M``）。"""
    config_dir = Path(config_dir)
    clean_values = dict(values or {})
    kind = str(getattr(target, "kind", "") or "")
    if kind == TARGET_DEFAULT:
        _write_main_defaults(main_config, clean_values)
        return []
    if kind == TARGET_SYNC_ALL:
        return _apply_sync_all(config_dir, main_config, clean_values, active_slots)
    if kind == TARGET_SLOT:
        sid = _slot_from_target(target)
        if sid is None:
            return []
        profile_values = _profile_values(clean_values)
        _write_slot_profile(config_dir, sid, profile_values)
        return [sid]
    if kind == TARGET_CHARACTER:
        cid = _character_from_target(target)
        if not cid:
            return []
        global_map, _profiles = _update_character_tables(main_config, cid, clean_values)
        slots = [
            sid for sid in _normalize_active_slots(config_dir, active_slots)
            if _slot_character(config_dir, sid) == cid
        ]
        affected: list[SlotId] = []
        for sid in slots:
            slot_values = _character_slot_values(
                config_dir, sid, cid, clean_values, global_map)
            if not slot_values:
                continue
            if _write_slot_profile(config_dir, sid, slot_values):
                affected.append(sid)
        return affected
    return []


# ------------------------------------------------------------------ 跨进程交接文件
def settings_handoff_path(config_dir: Path | str) -> Path:
    """交接请求文件路径：``<config_dir>/overlay-settings-request.json``。"""
    return Path(config_dir) / SETTINGS_HANDOFF_FILENAME


def write_settings_handoff(
    config_dir: Path | str,
    *,
    scope: str = "tray",
    initial_page: str = "",
) -> Path:
    """原子写入「前往总体设置…」请求并返回路径（锁内 tmp + replace）。"""
    path = settings_handoff_path(config_dir)
    normalized_scope = "pet" if str(scope or "").strip().lower() == "pet" else "tray"
    payload = {
        "version": HANDOFF_VERSION,
        "scope": normalized_scope,
        "initial_page": str(initial_page or "").strip(),
        "requested_at": time.time(),
        "issuer_pid": os.getpid(),
    }
    with cwl.config_write_lock(config_dir):
        cwl.atomic_write_json(path, payload)
    return path


def consume_settings_handoff(config_dir: Path | str) -> dict | None:
    """锁内读取并原子删除交接请求；缺失/损坏/陈旧返回 ``None``（损坏文件顺手清理）。"""
    directory = Path(config_dir)
    path = settings_handoff_path(directory)
    try:
        with cwl.config_write_lock(directory):
            data, status = cwl.read_json_dict(path)
            if status == "missing":
                return None
            if status == "unreadable":
                logger.warning("设置交接：请求文件不可读，留给下一拍重试: %s", path)
                return None
            if status != "ok" or not isinstance(data, dict):
                logger.warning("设置交接：请求文件损坏（%s），已清理: %s", status, path)
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    logger.warning("设置交接：清理损坏请求失败: %s", path, exc_info=True)
                return None
            raw_requested = data.get("requested_at")
            if raw_requested is None:
                requested_at = time.time()
            else:
                try:
                    requested_at = float(raw_requested)
                except (TypeError, ValueError):
                    requested_at = float("nan")
            if not math.isfinite(requested_at) or time.time() - requested_at > HANDOFF_MAX_AGE_S:
                logger.warning("设置交接：请求已过期或时间戳非法，已丢弃: %s", path)
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    logger.warning("设置交接：清理过期请求失败: %s", path, exc_info=True)
                return None
            scope = "pet" if str(data.get("scope") or "").strip().lower() == "pet" else "tray"
            request = {
                "version": HANDOFF_VERSION,
                "scope": scope,
                "initial_page": str(data.get("initial_page") or "").strip(),
                "requested_at": requested_at,
                "issuer_pid": data.get("issuer_pid"),
            }
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.warning("设置交接：消费后删除请求失败，保留重试: %s", path,
                               exc_info=True)
                return None
            return request
    except (OSError, cwl.ConfigWriteError):
        logger.warning("设置交接：读取/消费请求失败: %s", path, exc_info=True)
        return None


__all__ = [
    "HANDOFF_LOCK_TIMEOUT_S",
    "HANDOFF_MAX_AGE_S",
    "HANDOFF_VERSION",
    "SCOPE_BADGE_ALL_PETS",
    "SCOPE_BADGE_APP",
    "SCOPE_BADGE_PER_TARGET",
    "SETTINGS_HANDOFF_FILENAME",
    "SettingsTarget",
    "TARGET_CHARACTER",
    "TARGET_DEFAULT",
    "TARGET_SLOT",
    "TARGET_SYNC_ALL",
    "apply_target_per_pet_values",
    "consume_settings_handoff",
    "enumerate_settings_targets",
    "read_target_per_pet_values",
    "settings_handoff_path",
    "write_settings_handoff",
]
