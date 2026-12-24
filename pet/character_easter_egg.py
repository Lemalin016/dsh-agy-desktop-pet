# -*- coding: utf-8 -*-
"""右键菜单彩蛋入口的按角色解析与扩展接口（零 Qt 依赖）。

口径（用户拍板）：
- 大肥鱼（``dsh1``）保留原有 ``menu_easter_egg``（「厉害了我的鲸」）配置与行为；
- 其余角色预留好统一接口（``character_profiles[cid]["menu_easter_egg"]``、
  角色包 ``manifest.json`` / ``character.json`` 的 ``"menu_easter_egg"`` 字段、
  以及本模块的 ``BUILTIN_CHARACTER_EASTER_EGGS`` 注册槽位），但内容先留空（``None``），
  留空时右键菜单自动隐藏 ``ojingjing`` 入口，不把大肥鱼彩蛋串到其他角色身上。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Mapping

from . import catalog

#: 内置角色彩蛋注册槽位；除 ``dsh1`` 走 ``DEFAULT_MENU_EASTER_EGG`` 外，其余角色先留空。
BUILTIN_CHARACTER_EASTER_EGGS: dict[str, dict[str, Any] | None] = {
    "gemini": None,
    "claude": None,
    "gpt": None,
    "grok": None,
    "kimi": None,
    "qwen": None,
    "glm": None,
}

_MAX_TITLE_LEN = 40
_MAX_HINT_LEN = 20
_MAX_PATH_LEN = 500


def _bundled_assets_root() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "assets"
    return Path(__file__).resolve().parents[1] / "assets"


def _normalize_character_id(character_id: Any) -> str:
    text = str(character_id or "").strip()
    return text or catalog.DEFAULT_CHARACTER


def _normalize_asset_path(raw_value: Any, *, base_dir: Path | None = None) -> str:
    raw = str(raw_value or "").strip()[:_MAX_PATH_LEN]
    if not raw:
        return ""
    candidate = Path(raw).expanduser()
    if candidate.is_absolute():
        assets_root = _bundled_assets_root().resolve()
        try:
            rel = candidate.resolve().relative_to(assets_root)
            return str(Path("assets") / rel).replace("\\", "/")
        except (OSError, ValueError):
            return raw
    if base_dir is not None:
        try:
            base_resolved = base_dir.resolve()
            resolved = (base_resolved / raw).resolve()
            resolved.relative_to(base_resolved)
            return str(resolved)
        except (OSError, ValueError):
            return ""
    return raw.replace("\\", "/")


def clean_character_easter_egg(value: Any, *, base_dir: Path | None = None) -> dict[str, Any] | None:
    """清洗单个角色的彩蛋配置；内容全空或非 dict 返回 ``None``（表示未配置彩蛋）。"""
    if not isinstance(value, Mapping):
        return None
    title = str(value.get("title") or "").strip()[:_MAX_TITLE_LEN]
    hint = str(value.get("hint") or "").strip()[:_MAX_HINT_LEN]
    avatar = _normalize_asset_path(value.get("avatar"), base_dir=base_dir)
    image_dir = _normalize_asset_path(value.get("image_dir"), base_dir=base_dir)
    if not (title or avatar or image_dir):
        return None
    return {
        "enabled": bool(value.get("enabled", True)),
        "title": title,
        "hint": hint,
        "avatar": avatar,
        "image_dir": image_dir,
    }


def _manifest_candidates(character_id: str) -> list[tuple[dict[str, Any], Path]]:
    found: list[tuple[dict[str, Any], Path]] = []
    cid = _normalize_character_id(character_id)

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
        for path in (
            active_pack / "character.json",
            active_pack / catalog.MANIFEST_FILENAME,
            active_pack.parent / catalog.MANIFEST_FILENAME,
        ):
            if not path.is_file():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if isinstance(data, dict):
                found.append((data, path.parent))
    return found


def manifest_easter_egg_for(character_id: str) -> dict[str, Any] | None:
    """读取角色包 ``manifest.json`` / ``character.json`` 中的 ``menu_easter_egg``。"""
    for data, root in _manifest_candidates(character_id):
        if "menu_easter_egg" in data:
            cleaned = clean_character_easter_egg(data.get("menu_easter_egg"), base_dir=root)
            if cleaned is not None:
                return cleaned
    return None


def _cfg_get(cfg: Any, key: str, default: Any = None) -> Any:
    if cfg is None:
        return default
    getter = getattr(cfg, "get", None)
    if callable(getter):
        try:
            return getter(key, default)
        except Exception:
            return default
    return default


def resolve_character_easter_egg(cfg: Any, character_id: str | None = None) -> dict[str, Any] | None:
    """解析指定角色的菜单彩蛋配置；无配置时返回 ``None``。"""
    from .config import DEFAULT_MENU_EASTER_EGG, _clean_menu_easter_egg

    cid = _normalize_character_id(
        character_id if character_id is not None else _cfg_get(cfg, "character")
    )
    if cid == catalog.DEFAULT_CHARACTER:
        raw = _cfg_get(cfg, "menu_easter_egg", DEFAULT_MENU_EASTER_EGG)
        return _clean_menu_easter_egg(raw)

    profiles = _cfg_get(cfg, "character_profiles", {})
    if isinstance(profiles, Mapping):
        profile = profiles.get(cid)
        if isinstance(profile, Mapping) and "menu_easter_egg" in profile:
            cleaned = clean_character_easter_egg(profile.get("menu_easter_egg"))
            if cleaned is not None:
                return cleaned

    from_manifest = manifest_easter_egg_for(cid)
    if from_manifest is not None:
        return from_manifest

    builtin = BUILTIN_CHARACTER_EASTER_EGGS.get(cid.lower())
    if builtin is not None:
        return clean_character_easter_egg(builtin)
    return None


def has_character_easter_egg(cfg: Any, character_id: str | None = None) -> bool:
    """该角色是否已配置可用的菜单彩蛋入口。"""
    return resolve_character_easter_egg(cfg, character_id) is not None


def easter_egg_enabled_for(cfg: Any, character_id: str | None = None) -> bool:
    """该角色的菜单彩蛋入口当前是否处于启用态。"""
    egg = resolve_character_easter_egg(cfg, character_id)
    return bool(egg and egg.get("enabled", True))
