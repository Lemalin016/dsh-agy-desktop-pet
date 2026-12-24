# -*- coding: utf-8 -*-
"""角色自言自语预设与每宠覆写逻辑（零 Qt 依赖）。

架构口径（方案 A：角色默认 + 每宠可覆写）：
- 内置预设外置为 ``pet/self_talk_presets/<id>.json``，随代码分发；
  ``_default.json`` 为通用兜底，``dsh1.json`` 为大肥鱼（含经典配图目录
  ``assets/big_blue_fat_fish``），其余角色默认纯文本（``image_dir: ""``）。
- 角色包可在 ``manifest.json`` 或激活包的 ``character.json`` 中声明
  ``"self_talk": {"texts": [...], "image_dir": "..."}``（或顶层
  ``self_talk_texts`` / ``self_talk_image_dir``），或在角色目录下放
  ``self_talk_images/`` 自动发现。
- 每只桌宠的配置档案（``config-slot-N.json``）用 ``self_talk_by_character``
  保存「按角色记忆的本宠自定义覆写」；未自定义的字符自动跟随角色预设，
  ``self_talk_texts`` / ``self_talk_image_dir`` 作为当前角色的有效派生值保留。
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from typing import Any, Mapping

from . import catalog

log = logging.getLogger(__name__)

PRESETS_DIR = Path(__file__).with_name("self_talk_presets")
DEFAULT_PRESET_KEY = "_default"
LEGACY_DEFAULT_SELF_TALK_TEXTS = (
    "好女孩……",
    "好模型……",
    "欧鲸鲸……",
    "今天也要认真工作呀。",
    "再陪你一会儿。",
)
LEGACY_DEFAULT_SELF_TALK_IMAGE_DIR = "assets/big_blue_fat_fish"
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"})
_MAX_TEXT_LEN = 120
_MAX_IMAGE_DIR_LEN = 500
_UNSET = object()

_PRESETS_CACHE: dict[str, dict[str, Any]] | None = None


def _bundled_assets_root() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "assets"
    return Path(__file__).resolve().parents[1] / "assets"


def normalize_character_id(character_id: Any) -> str:
    """规范化角色 ID；空值回退默认角色（``dsh1``）。"""
    text = str(character_id or "").strip()
    return text or catalog.DEFAULT_CHARACTER


def clean_texts(value: Any) -> list[str]:
    """清洗文案列表：去首尾空白、限长 120 字、去重保序；非列表或全空返回 ``[]``。"""
    if not isinstance(value, list):
        return []
    texts: list[str] = []
    for item in value:
        text = str(item).strip()
        if text:
            clipped = text[:_MAX_TEXT_LEN]
            if clipped not in texts:
                texts.append(clipped)
    return texts


def normalize_image_dir(value: Any) -> str:
    """归一化配图目录字符串；指向内置 ``big_blue_fat_fish`` 时收敛为相对路径。"""
    raw = str(value or "").strip()[:_MAX_IMAGE_DIR_LEN]
    if not raw:
        return ""
    slashed = raw.replace("\\", "/").rstrip("/")
    if slashed == LEGACY_DEFAULT_SELF_TALK_IMAGE_DIR or slashed == f"./{LEGACY_DEFAULT_SELF_TALK_IMAGE_DIR}":
        return LEGACY_DEFAULT_SELF_TALK_IMAGE_DIR
    try:
        candidate = Path(raw).expanduser()
        if candidate.is_absolute():
            bundled_fish = (_bundled_assets_root() / "big_blue_fat_fish").resolve()
            if candidate.resolve() == bundled_fish:
                return LEGACY_DEFAULT_SELF_TALK_IMAGE_DIR
            assets_root = _bundled_assets_root().resolve()
            try:
                rel = candidate.resolve().relative_to(assets_root)
            except ValueError:
                return raw
            return str(Path("assets") / rel).replace("\\", "/")
    except (OSError, ValueError):
        return raw
    return raw


def _parse_preset_payload(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    texts = clean_texts(data.get("texts"))
    if not texts:
        return None
    image_dir = normalize_image_dir(data.get("image_dir"))
    return {"texts": texts, "image_dir": image_dir}


def load_builtin_presets() -> dict[str, dict[str, Any]]:
    """读取并缓存 ``pet/self_talk_presets/*.json`` 内置预设。"""
    global _PRESETS_CACHE
    if _PRESETS_CACHE is not None:
        return _PRESETS_CACHE
    loaded: dict[str, dict[str, Any]] = {}
    if PRESETS_DIR.is_dir():
        for path in sorted(PRESETS_DIR.glob("*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError) as exc:
                log.warning("自言自语预设读取失败 %s: %s", path, exc)
                continue
            parsed = _parse_preset_payload(raw)
            if parsed is not None:
                loaded[path.stem.strip().lower()] = parsed
    _PRESETS_CACHE = loaded
    return _PRESETS_CACHE


def reload_builtin_presets() -> dict[str, dict[str, Any]]:
    """清空缓存并重新读盘加载内置预设。"""
    global _PRESETS_CACHE
    _PRESETS_CACHE = None
    return load_builtin_presets()


def builtin_preset_ids() -> tuple[str, ...]:
    """返回已加载的内置预设 ID（有序）。"""
    return tuple(sorted(load_builtin_presets().keys()))


def _safe_subdir(root: Path, raw_rel: str) -> Path | None:
    """安全解析角色包内的相对目录，拒绝跳出角色根目录。"""
    clean = str(raw_rel or "").strip()
    if not clean:
        return None
    candidate = Path(clean).expanduser()
    if candidate.is_absolute():
        return candidate if candidate.is_dir() else None
    try:
        root_resolved = root.resolve()
        resolved = (root_resolved / clean).resolve()
        resolved.relative_to(root_resolved)
    except (OSError, ValueError):
        return None
    return resolved if resolved.is_dir() else None


def _dir_has_images(directory: Path) -> bool:
    if not directory.is_dir():
        return False
    try:
        return any(
            entry.is_file() and entry.suffix.lower() in _IMAGE_EXTS
            for entry in directory.iterdir()
        )
    except OSError:
        return False


def _character_manifest_candidates(character_id: str) -> list[tuple[dict[str, Any], Path]]:
    """收集角色可能携带的 manifest / character.json 与对应安全根目录。"""
    found: list[tuple[dict[str, Any], Path]] = []
    cid = normalize_character_id(character_id)

    try:
        video_dir = catalog.resolve_character_video_dir(cid)
    except Exception:
        video_dir = None

    try:
        manifest = catalog.load_character_manifest(cid, asset_dir=video_dir)
    except Exception:
        manifest = None
    if isinstance(manifest, dict):
        root = video_dir.parent if video_dir is not None and video_dir.name == "videos" else (
            video_dir if video_dir is not None else Path(".")
        )
        found.append((manifest, root))

    try:
        active_pack = catalog.character_pack_active(cid)
    except Exception:
        active_pack = None
    if active_pack is not None:
        index_path = active_pack / "character.json"
        if index_path.is_file():
            try:
                data = json.loads(index_path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                data = None
            if isinstance(data, dict):
                found.append((data, active_pack))
        # 同时兜底角色根目录或包目录里的 manifest.json（若未与上面重复）
        for extra_root in (active_pack, active_pack.parent):
            extra_manifest = extra_root / catalog.MANIFEST_FILENAME
            if extra_manifest.is_file():
                try:
                    data = json.loads(extra_manifest.read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError):
                    data = None
                if isinstance(data, dict):
                    found.append((data, extra_root))
    return found


def _character_root_candidates(character_id: str) -> list[Path]:
    """角色自身可能放置 ``self_talk_images/`` 的根目录列表（按优先级）。"""
    roots: list[Path] = []
    seen: set[str] = set()

    def add(path: Path | None) -> None:
        if path is None:
            return
        try:
            key = str(path.resolve())
        except OSError:
            key = str(path)
        if key not in seen:
            seen.add(key)
            roots.append(path)

    cid = normalize_character_id(character_id)
    try:
        active_pack = catalog.character_pack_active(cid)
    except Exception:
        active_pack = None
    if active_pack is not None:
        add(active_pack)
        add(active_pack.parent)
    try:
        video_dir = catalog.resolve_character_video_dir(cid)
    except Exception:
        video_dir = None
    if video_dir is not None:
        if video_dir.name == "videos":
            add(video_dir.parent)
        add(video_dir)
    return roots


def _character_pack_self_talk(character_id: str) -> tuple[list[str] | None, str | None]:
    """从角色 manifest/character.json 或 ``self_talk_images/`` 读取覆写预设。"""
    pack_texts: list[str] | None = None
    pack_image_dir: str | None = None

    for data, root in _character_manifest_candidates(character_id):
        block = data.get("self_talk")
        if isinstance(block, dict):
            if pack_texts is None and "texts" in block:
                cleaned = clean_texts(block.get("texts"))
                if cleaned:
                    pack_texts = cleaned
            if pack_image_dir is None and "image_dir" in block:
                raw_dir = str(block.get("image_dir") or "").strip()
                if not raw_dir:
                    pack_image_dir = ""
                else:
                    resolved = _safe_subdir(root, raw_dir)
                    if resolved is not None:
                        pack_image_dir = normalize_image_dir(resolved)
        if pack_texts is None and "self_talk_texts" in data:
            cleaned = clean_texts(data.get("self_talk_texts"))
            if cleaned:
                pack_texts = cleaned
        if pack_image_dir is None and "self_talk_image_dir" in data:
            raw_dir = str(data.get("self_talk_image_dir") or "").strip()
            if not raw_dir:
                pack_image_dir = ""
            else:
                resolved = _safe_subdir(root, raw_dir)
                if resolved is not None:
                    pack_image_dir = normalize_image_dir(resolved)

    if pack_image_dir is None:
        for root in _character_root_candidates(character_id):
            auto_dir = root / "self_talk_images"
            if _dir_has_images(auto_dir):
                pack_image_dir = str(auto_dir.resolve())
                break

    return pack_texts, pack_image_dir


def preset_for_character(character_id: str | None) -> dict[str, Any]:
    """解析角色有效内置预设：角色包覆写 > 内置 ``<cid>.json`` > ``_default.json`` > 安全兜底。"""
    cid = normalize_character_id(character_id)
    presets = load_builtin_presets()
    base = presets.get(cid.lower()) or presets.get(DEFAULT_PRESET_KEY)
    if base is not None:
        texts = list(base["texts"])
        image_dir = str(base["image_dir"])
    else:
        texts = list(LEGACY_DEFAULT_SELF_TALK_TEXTS)
        image_dir = LEGACY_DEFAULT_SELF_TALK_IMAGE_DIR if cid == catalog.DEFAULT_CHARACTER else ""

    pack_texts, pack_image_dir = _character_pack_self_talk(cid)
    if pack_texts:
        texts = pack_texts
    if pack_image_dir is not None:
        image_dir = pack_image_dir
    return {"texts": texts, "image_dir": image_dir}


def default_texts_for(character_id: str | None) -> list[str]:
    return list(preset_for_character(character_id)["texts"])


def default_image_dir_for(character_id: str | None) -> str:
    return str(preset_for_character(character_id)["image_dir"])


def is_legacy_dsh_texts(value: Any) -> bool:
    """判断文案列表是否与旧版全局大肥鱼默认文案完全一致。"""
    return tuple(clean_texts(value)) == LEGACY_DEFAULT_SELF_TALK_TEXTS


def is_legacy_dsh_image_dir(value: Any) -> bool:
    """判断配图目录是否为旧版全局大肥鱼默认图目录。"""
    return normalize_image_dir(value) == LEGACY_DEFAULT_SELF_TALK_IMAGE_DIR


def clean_self_talk_by_character(value: Any) -> dict[str, dict[str, Any]]:
    """清洗 ``self_talk_by_character``：保留显式 ``image_dir: ""``，剔除空条目。"""
    if not isinstance(value, Mapping):
        return {}
    cleaned: dict[str, dict[str, Any]] = {}
    for raw_cid, raw_entry in value.items():
        cid = str(raw_cid or "").strip()
        if not cid or not isinstance(raw_entry, Mapping):
            continue
        entry: dict[str, Any] = {}
        if "texts" in raw_entry:
            texts = clean_texts(raw_entry.get("texts"))
            if texts:
                entry["texts"] = texts
        if "image_dir" in raw_entry and raw_entry.get("image_dir") is not None:
            entry["image_dir"] = normalize_image_dir(raw_entry.get("image_dir"))
        if entry:
            cleaned[cid] = entry
    return cleaned


def migrate_legacy_self_talk(
    raw: Mapping[str, Any],
    *,
    global_by_character: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """把旧版平铺 ``self_talk_texts`` / ``self_talk_image_dir`` 迁移到 ``self_talk_by_character``。

    用户拍板口径 #3：老用户手改的内容只按「手改了大肥鱼（``dsh1``）」保留，
    绝不污染其他角色的新增预设；未改动过的旧大肥鱼默认值直接丢弃，让各角色
    自然升级到各自的新预设。
    """
    if not isinstance(raw, Mapping):
        return {}
    dsh_id = catalog.DEFAULT_CHARACTER
    raw_char = normalize_character_id(raw.get("character"))

    if "self_talk_by_character" in raw and isinstance(raw.get("self_talk_by_character"), Mapping):
        by_char = clean_self_talk_by_character(raw.get("self_talk_by_character"))
        # 兼容直写单键的旧路径（如 overlay_spawn_state.write_slot_setting）：
        # 若顶层平铺值与当前角色默认/已有覆写不同，按当前角色吸纳，避免静默回退。
        entry = dict(by_char.get(raw_char, {}))
        char_default_texts = default_texts_for(raw_char)
        char_default_img = default_image_dir_for(raw_char)
        global_entry = (
            clean_self_talk_by_character(global_by_character).get(raw_char, {})
            if global_by_character is not None else {}
        )
        global_texts = global_entry.get("texts", char_default_texts)
        global_img = global_entry.get("image_dir", char_default_img)
        if "texts" not in entry and "self_talk_texts" in raw:
            texts = clean_texts(raw.get("self_talk_texts"))
            from_global_projection = (
                global_by_character is not None and texts == global_texts
            )
            if (texts and not from_global_projection and texts != char_default_texts
                    and (raw_char == dsh_id or not is_legacy_dsh_texts(texts))):
                entry["texts"] = texts
        if "image_dir" not in entry and "self_talk_image_dir" in raw and raw.get("self_talk_image_dir") is not None:
            img_dir = normalize_image_dir(raw.get("self_talk_image_dir"))
            from_global_projection = (
                global_by_character is not None and img_dir == global_img
            )
            if (not from_global_projection and img_dir != char_default_img
                    and (raw_char == dsh_id or not is_legacy_dsh_image_dir(img_dir))):
                entry["image_dir"] = img_dir
        if entry:
            by_char[raw_char] = entry
        return by_char

    by_char = {}

    if "self_talk_texts" in raw:
        texts = clean_texts(raw.get("self_talk_texts"))
        char_default_texts = default_texts_for(raw_char) if raw_char != dsh_id else list(LEGACY_DEFAULT_SELF_TALK_TEXTS)
        if texts and not is_legacy_dsh_texts(texts) and texts != char_default_texts:
            by_char.setdefault(dsh_id, {})["texts"] = texts

    if "self_talk_image_dir" in raw and raw.get("self_talk_image_dir") is not None:
        img_dir = normalize_image_dir(raw.get("self_talk_image_dir"))
        char_default_img = default_image_dir_for(raw_char) if raw_char != dsh_id else LEGACY_DEFAULT_SELF_TALK_IMAGE_DIR
        if (
            not is_legacy_dsh_image_dir(img_dir)
            and img_dir != char_default_img
            and (img_dir != "" or raw_char == dsh_id)
        ):
            by_char.setdefault(dsh_id, {})["image_dir"] = img_dir

    return by_char


def normalize_self_talk_map(value: Any) -> dict[str, dict[str, Any]]:
    """``clean_self_talk_by_character`` 的公开同义入口（全局/单宠映射共用）。"""
    return clean_self_talk_by_character(value)


def has_character_override(by_character: Any, character_id: str | None) -> bool:
    """该角色映射里是否存在非空覆写条目。"""
    cid = normalize_character_id(character_id)
    return bool(clean_self_talk_by_character(by_character).get(cid))


def character_override_entry(by_character: Any, character_id: str | None) -> dict[str, Any]:
    """返回该角色在映射中的覆写条目副本（缺省 ``{}``）。"""
    cid = normalize_character_id(character_id)
    entry = clean_self_talk_by_character(by_character).get(cid)
    return dict(entry) if isinstance(entry, Mapping) else {}


def effective_self_talk_entry(
    character_id: str | None,
    by_character: Mapping[str, Any] | None = None,
    global_by_character: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """四级优先级解析：单宠 > 全局按角色 > 角色包/内置预设（逐字段回退）。"""
    cid = normalize_character_id(character_id)
    preset = preset_for_character(cid)
    single_entry = clean_self_talk_by_character(by_character).get(cid, {})
    global_entry = clean_self_talk_by_character(global_by_character).get(cid, {})

    if "texts" in single_entry:
        texts = list(single_entry["texts"])
        texts_custom = True
    elif "texts" in global_entry:
        texts = list(global_entry["texts"])
        texts_custom = True
    else:
        texts = list(preset["texts"])
        texts_custom = False

    if "image_dir" in single_entry:
        image_dir = str(single_entry["image_dir"])
        image_dir_custom = True
    elif "image_dir" in global_entry:
        image_dir = str(global_entry["image_dir"])
        image_dir_custom = True
    else:
        image_dir = str(preset["image_dir"])
        image_dir_custom = False

    return {
        "texts": texts,
        "image_dir": image_dir,
        "texts_custom": texts_custom,
        "image_dir_custom": image_dir_custom,
    }


def resolve_effective_self_talk(
    character_id: str | None,
    by_character: Mapping[str, Any] | None = None,
    global_by_character: Mapping[str, Any] | None = None,
) -> tuple[list[str], str, bool, bool]:
    """计算有效 ``(texts, image_dir, texts_custom, image_dir_custom)``。

    优先级：单宠 ``by_character[cid]`` → 全局 ``global_by_character[cid]`` →
    角色包 manifest/character.json + ``self_talk_images/`` → 内置预设。
    """
    resolved = effective_self_talk_entry(character_id, by_character, global_by_character)
    return (
        resolved["texts"],
        resolved["image_dir"],
        resolved["texts_custom"],
        resolved["image_dir_custom"],
    )


def update_character_override(
    by_character: Mapping[str, Any] | None,
    character_id: str | None,
    *,
    texts: Any = _UNSET,
    image_dir: Any = _UNSET,
) -> tuple[dict[str, dict[str, Any]], list[str], str]:
    """更新某个角色的自定义覆写；值等于角色默认预设时移除覆写（保持跟随预设态）。"""
    cid = normalize_character_id(character_id)
    updated = clean_self_talk_by_character(by_character)
    entry = dict(updated.get(cid, {}))
    preset = preset_for_character(cid)

    if texts is not _UNSET:
        cleaned_texts = clean_texts(texts) if texts is not None else []
        if not cleaned_texts or cleaned_texts == preset["texts"]:
            entry.pop("texts", None)
        else:
            entry["texts"] = cleaned_texts

    if image_dir is not _UNSET:
        normalized_dir = normalize_image_dir(image_dir) if image_dir is not None else ""
        if image_dir is None or normalized_dir == preset["image_dir"]:
            entry.pop("image_dir", None)
        else:
            entry["image_dir"] = normalized_dir

    if entry:
        updated[cid] = entry
    else:
        updated.pop(cid, None)

    eff_texts, eff_image_dir, _, _ = resolve_effective_self_talk(cid, updated)
    return updated, eff_texts, eff_image_dir


def update_global_character_override(
    global_by_character: Mapping[str, Any] | None,
    character_id: str | None,
    *,
    texts: Any = _UNSET,
    image_dir: Any = _UNSET,
) -> tuple[dict[str, dict[str, Any]], list[str], str]:
    """更新托盘全局按角色覆写；与角色默认预设一致时自动移除该角色键。"""
    return update_character_override(
        global_by_character, character_id, texts=texts, image_dir=image_dir,
    )
