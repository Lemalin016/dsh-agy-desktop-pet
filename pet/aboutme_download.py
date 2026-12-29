# -*- coding: utf-8 -*-
"""hunmer/aboutme-pets（Q 版 AI 娘透明精灵图库）注册表解析与在线切片安装。

将 ``pets.json`` 转换为 ``pack_download.Pack`` / ``Part`` 供设置页「角色与素材」
直接展示与按分件（``core`` = ``manifest.json``、``extra1`` = ``actions.json``）下载。
下载时通过 ``updater.trusted_urlopen`` 拉取精灵图 WebP 并用 Pillow 切片为
``lossless-frame-v1`` 帧序列目录，合并写入 ``character.json`` 与 ``active.json``。
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import shutil
import threading
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from . import pack_download as pd
from .frameseq_provision import ENCODER_DESC
from .updater import trusted_urlopen

ABOUTME_REPO = "hunmer/aboutme-pets"
ABOUTME_BASES: tuple[str, ...] = (
    f"https://cdn.jsdelivr.net/gh/{ABOUTME_REPO}@main",
    f"https://fastly.jsdelivr.net/gh/{ABOUTME_REPO}@main",
    f"https://gcore.jsdelivr.net/gh/{ABOUTME_REPO}@main",
    f"https://raw.githubusercontent.com/{ABOUTME_REPO}/main",
)
ABOUTME_REGISTRY_URLS: tuple[str, ...] = tuple(f"{b}/pets.json" for b in ABOUTME_BASES)

_CATEGORY_MAP = {
    "待机": "idle",
    "移动": "move",
    "转向": "turn",
    "点击": "click",
    "拖拽": "drag",
}

#: 索引 ``source`` 标记：在线 aboutme 精灵图切片源（``core_gaps`` 据此放宽
#: 缺失专属 click/turn/move 的校验，并保留 idle/drag 硬要求）。
ABOUTME_SOURCE = "aboutme"
_BACKUP_SUFFIX = ".__aboutme_old__"

_CATEGORY_ALIASES = {
    "待机": "idle", "待機": "idle", "idle": "idle",
    "移动": "move", "move": "move",
    "转向": "turn", "turn": "turn",
    "点击": "click", "click": "click",
    "拖拽": "drag", "drag": "drag",
}

#: 类别名与动画名共用的关键词表（按优先级：idle → click → drag → turn → move）。
_CATEGORY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("idle", ("待机", "待機", "idle", "呼吸", "休息", "发呆", "站立")),
    ("click", ("点击", "点按", "click", "回应", "触摸")),
    ("drag", ("拖拽", "拖动", "悬空", "drag")),
    ("turn", ("转向", "转身", "回头", "turn", "东张西望", "张望", "旋转")),
    ("move", ("移动", "走路", "行走", "奔跑", "move", "walk", "run", "踏步", "巡游")),
)


def _classify_animation(name: str, raw_category) -> str:
    """把 aboutme 条目的中文/英文类别或动画名映射到标准动作类。

    ``aboutme-pets`` 的角色类别并不统一（如 ``dsh1-pet`` 用「日常起居 / 未分类」，
    其余角色混用中英文）。先按类别名精确/关键词匹配，再退回动画名关键词；
    都不命中归入 ``random``（由调用方在整包无 idle 时做首段兜底）。
    """
    category = str(raw_category or "").strip()
    low_category = category.lower()
    if category in _CATEGORY_ALIASES:
        return _CATEGORY_ALIASES[category]
    if low_category in _CATEGORY_ALIASES:
        return _CATEGORY_ALIASES[low_category]
    for target, keywords in _CATEGORY_KEYWORDS:
        if any(word in low_category for word in keywords):
            return target
    low_name = str(name or "").strip().lower()
    for target, keywords in _CATEGORY_KEYWORDS:
        if any(word in low_name for word in keywords):
            return target
    return "random"


def _plan_animations(animations: list) -> list[dict]:
    """预计算每个可用动画的目标类别；全包无 idle 时把首个可用动画补为 idle。"""
    plan: list[dict] = []
    for idx, anim in enumerate(animations, start=1):
        if not isinstance(anim, dict):
            continue
        sources = anim.get("sources")
        webp_rel = (str(sources.get("webp") or "").strip()
                    if isinstance(sources, dict) else "")
        sheet = anim.get("spritesheet")
        if not webp_rel or not isinstance(sheet, dict) or not sheet:
            continue
        anim_name = str(anim.get("name") or anim.get("id") or f"clip_{idx}").strip()
        plan.append({
            "idx": idx,
            "name": anim_name,
            "webp_rel": webp_rel,
            "sheet": sheet,
            "category": _classify_animation(anim_name, anim.get("category")),
        })
    if plan and not any(item["category"] == "idle" for item in plan):
        plan[0]["category"] = "idle"
    return plan


def is_aboutme_registry(data) -> bool:
    """判断 JSON 载荷是否为 ``hunmer/aboutme-pets`` 的 ``pets.json`` 格式。"""
    return isinstance(data, dict) and isinstance(data.get("pets"), list)


def is_aboutme_part(part: pd.Part) -> bool:
    """判断分件是否来自 ``hunmer/aboutme-pets``。"""
    return any(ABOUTME_REPO in str(u) for u in getattr(part, "urls", ()))


def _mirror_urls(rel_path: str) -> tuple[str, ...]:
    clean = str(rel_path).lstrip("/").replace("\\", "/")
    encoded = quote(clean, safe="/-_.~")
    return tuple(f"{base}/{encoded}" for base in ABOUTME_BASES)


def _entry_preview_urls(entry: dict) -> tuple[str, ...]:
    """从 aboutme 条目取预览图镜像地址（preview/avatar/icon/thumbnail）。"""
    out: list[str] = []
    for key in ("preview", "avatar", "icon", "thumbnail"):
        value = entry.get(key)
        candidates: list[str] = []
        if isinstance(value, str):
            candidates = [value]
        elif isinstance(value, (list, tuple)):
            candidates = [item for item in value if isinstance(item, str)]
        elif isinstance(value, dict):
            for sub in ("url", "path", "src", "file"):
                raw = value.get(sub)
                if isinstance(raw, str) and raw.strip():
                    candidates = [raw]
                    break
        for rel in candidates:
            rel = str(rel).strip()
            if not rel:
                continue
            if rel.startswith(("http://", "https://")):
                out.append(rel)
            else:
                out.extend(_mirror_urls(rel))
    return tuple(dict.fromkeys(out))


def _norm_char_id(raw_id: str) -> str:
    text = str(raw_id).strip()
    if text.endswith("-pet"):
        text = text[:-4]
    return pd._safe_component(text, "id")


_BYTE_FIELDS = ("bytes", "size", "size_bytes")


def _positive_bytes(value) -> int:
    """读取来源给的正整数字节数；非法 / 非正 / 未提供一律返回 0。"""
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, str):
        text = value.strip()
        if not text.isdigit():
            return 0
        number = int(text)
    elif isinstance(value, (int, float)):
        number = int(value)
    else:
        return 0
    return number if number > 0 else 0


def _meta_bytes(value) -> int:
    """从元数据对象/数值取体积（bytes → size → size_bytes）。"""
    if isinstance(value, dict):
        for field in _BYTE_FIELDS:
            number = _positive_bytes(value.get(field))
            if number > 0:
                return number
        return 0
    return _positive_bytes(value)


def _descriptor_path(value) -> str:
    """分件描述既可以是路径字符串，也可以是带路径与体积的对象。"""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        for key in ("path", "file", "url", "src", "href"):
            raw = value.get(key)
            if isinstance(raw, str) and raw.strip():
                return raw.strip()
    return ""


def _part_bytes(entry: dict, part_name: str, source_key: str, descriptor) -> int:
    """分件体积：分件对象 → 条目内分件表 → 条目级字段；都没有返回 0。"""
    direct = _meta_bytes(descriptor)
    if direct > 0:
        return direct
    for container_key in ("parts", "sizes", "byte_sizes"):
        container = entry.get(container_key)
        if isinstance(container, dict):
            for key in (part_name, source_key):
                if key in container:
                    value = _meta_bytes(container.get(key))
                    if value > 0:
                        return value
        elif container_key == "parts" and isinstance(container, (list, tuple)):
            for item in container:
                if not isinstance(item, dict):
                    continue
                names = [str(item.get(k) or "") for k in ("name", "part", "id", "key")]
                if part_name in names or source_key in names:
                    value = _meta_bytes(item)
                    if value > 0:
                        return value
    for key in (f"{source_key}_bytes", f"{part_name}_bytes",
                f"{source_key}_size", f"{part_name}_size"):
        value = _positive_bytes(entry.get(key))
        if value > 0:
            return value
    if part_name == "core":
        return _meta_bytes(entry)
    return 0


def parse_aboutme_registry(data) -> list[pd.Pack]:
    """将 ``pets.json`` 解析为 ``Pack`` 列表（非法条目跳过，空列表抛 ``RegistryError``）。"""
    if not is_aboutme_registry(data):
        raise pd.RegistryError("aboutme-pets 注册表缺少 pets 数组")
    packs: list[pd.Pack] = []
    for entry in data.get("pets") or []:
        if not isinstance(entry, dict):
            continue
        raw_id = str(entry.get("id") or "").strip()
        manifest_raw = entry.get("manifest")
        manifest_rel = _descriptor_path(manifest_raw)
        if not raw_id or not manifest_rel:
            continue
        cid = _norm_char_id(raw_id)
        name = str(entry.get("name") or cid).strip() or cid
        parts = [
            pd.Part(name="core", urls=_mirror_urls(manifest_rel),
                    bytes=_part_bytes(entry, "core", "manifest", manifest_raw), sha256=""),
        ]
        actions_raw = entry.get("actions")
        actions_rel = _descriptor_path(actions_raw)
        if actions_rel:
            parts.append(
                pd.Part(name="extra1", urls=_mirror_urls(actions_rel),
                        bytes=_part_bytes(entry, "extra1", "actions", actions_raw),
                        sha256=""),
            )
        packs.append(pd.Pack(
            id=cid,
            name=name,
            variant="aboutme",
            version="1.0.0",
            canvas=(640, 360),
            pipeline="white-v6",
            format="lossless-frame-v1",
            app_min="4.4.0",
            parts=tuple(parts),
            preview_urls=_entry_preview_urls(entry),
        ))
    if not packs:
        raise pd.RegistryError("aboutme-pets 注册表没有有效角色条目")
    return packs


def _fetch_bytes(urls: tuple[str, ...], *, timeout: float = 30.0) -> bytes:
    last: Exception | None = None
    for url in urls:
        try:
            with trusted_urlopen(url, timeout=timeout) as resp:
                return resp.read()
        except Exception as exc:  # noqa: BLE001 - 换下一个镜像
            last = exc
    raise pd.DownloadError(f"下载失败：{last}" if last else "没有可用下载地址")


def _default_preview_cache_dir() -> Path:
    """默认预览图缓存：用户数据目录下的 ``characters/.preview-cache``。"""
    from . import catalog

    return catalog.user_characters_dir() / ".preview-cache"


def _preview_cache_path(pack: pd.Pack, cache_dir: Path | str | None) -> Path:
    root = (Path(cache_dir) if cache_dir is not None
            else _default_preview_cache_dir())
    safe_id = pd._safe_component(pack.id, "id")
    safe_version = pd._safe_component(pack.version, "version")
    return root / f"{safe_id}-{safe_version}.png"


def _write_preview_png(image, cache_path: Path) -> None:
    """原子写 PNG（``.tmp`` + ``os.replace``，失败清 tmp 不碰正式缓存）。"""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_name(
        f"{cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        image.save(tmp, format="PNG")
        os.replace(tmp, cache_path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _preview_from_aboutme_manifest(part: pd.Part, *,
                                   timeout: float) -> object | None:
    """拉 aboutme manifest → 选待机/idle 动画 → 精灵图裁第 1 帧（RGBA）。"""
    from PIL import Image

    raw_doc = _fetch_bytes(tuple(part.urls), timeout=timeout)
    doc = json.loads(raw_doc.decode("utf-8"))
    if not isinstance(doc, dict):
        return None
    animations = doc.get("animations")
    if not isinstance(animations, list):
        return None
    candidates: list[tuple[dict, str, dict]] = []
    for anim in animations:
        if not isinstance(anim, dict):
            continue
        sources = anim.get("sources")
        sheet = anim.get("spritesheet")
        if not isinstance(sources, dict) or not isinstance(sheet, dict) or not sheet:
            continue
        webp_rel = str(sources.get("webp") or "").strip()
        if not webp_rel:
            continue
        candidates.append((anim, webp_rel, sheet))
    if not candidates:
        return None
    chosen = next(
        (item for item in candidates
         if str(item[0].get("category") or "").strip().lower() in ("待机", "idle")),
        candidates[0],
    )
    _anim, webp_rel, sheet = chosen
    urls = tuple(getattr(part, "urls", ()) or ())
    if webp_rel.startswith(("http://", "https://")):
        sprite_urls = (webp_rel,)
    else:
        pet_root = _extract_pet_root(urls[0]) if urls else ""
        if not pet_root:
            return None
        sprite_urls = _mirror_urls(f"{pet_root}/{webp_rel}")
    try:
        fw = int(sheet.get("frameWidth") or 640)
        fh = int(sheet.get("frameHeight") or 360)
    except (TypeError, ValueError):
        return None
    if fw <= 0 or fh <= 0:
        return None
    blob = _fetch_bytes(sprite_urls, timeout=timeout)
    with Image.open(io.BytesIO(blob)) as im:
        rgba = im.convert("RGBA")
        return rgba.crop((0, 0, fw, fh))


def fetch_remote_preview(pack: pd.Pack, cache_dir: Path | str | None = None,
                         *, timeout: float = 15.0) -> Path | None:
    """取角色远程预览图（异步后台线程可调，纯逻辑无 Qt）。

    - 缓存目录默认用户数据目录下 ``characters/.preview-cache``；
      文件名 ``<safe_id>-<safe_version>.png``；
    - 命中已有非空缓存文件直接返回（零网络请求）；
    - 未命中：优先 ``pack.preview_urls``；失败/为空且首分件是 aboutme 时，
      拉 manifest → 选待机/idle（否则第一段可用的）→ 拉精灵图 → 裁
      ``(0, 0, frameWidth, frameHeight)`` 第 1 帧 → 缩至 ≤192×108 → 原子写；
    - 任何网络/解析异常安全返回 ``None``（不抛给 UI 线程）。
    """
    try:
        from PIL import Image

        cache_path = _preview_cache_path(pack, cache_dir)
        try:
            if cache_path.is_file() and cache_path.stat().st_size > 0:
                return cache_path
        except OSError:
            pass

        image = None
        preview_urls = tuple(getattr(pack, "preview_urls", ()) or ())
        if preview_urls:
            try:
                blob = _fetch_bytes(preview_urls, timeout=timeout)
                with Image.open(io.BytesIO(blob)) as im:
                    image = im.convert("RGBA")
            except Exception:  # noqa: BLE001 - 直连失败回退 manifest
                image = None
                logging.getLogger(__name__).debug(
                    "远程预览图直连失败，尝试 manifest 回退: %s", pack.id,
                    exc_info=True)

        if image is None:
            parts = tuple(getattr(pack, "parts", ()) or ())
            if parts and is_aboutme_part(parts[0]):
                image = _preview_from_aboutme_manifest(parts[0], timeout=timeout)

        if image is None:
            return None
        image.thumbnail((192, 108))
        _write_preview_png(image, cache_path)
        if cache_path.is_file() and cache_path.stat().st_size > 0:
            return cache_path
        return None
    except Exception:  # noqa: BLE001 - 预览图失败绝不影响主流程
        logging.getLogger(__name__).debug(
            "远程预览图拉取失败: %s", getattr(pack, "id", "?"), exc_info=True)
        return None


def _extract_pet_root(url: str) -> str:
    """从 manifest/actions URL 提取角色目录相对路径，例如 ``pets/claude``。"""
    for base in ABOUTME_BASES:
        prefix = base + "/"
        if url.startswith(prefix):
            rel = url[len(prefix):].split("?", 1)[0]
            if "/" in rel:
                return rel.rsplit("/", 1)[0]
    return ""


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def download_and_install_aboutme_part(
    part: pd.Part,
    target_dir: Path,
    *,
    progress: Callable[[int, int], None] | None = None,
) -> dict:
    """下载 ``hunmer/aboutme-pets`` 单个分件并切片写入 ``target_dir``。"""
    from PIL import Image

    raw_doc = _fetch_bytes(part.urls, timeout=20.0)
    doc = json.loads(raw_doc.decode("utf-8"))
    animations = list(doc.get("animations") or [])
    if not animations:
        raise pd.DownloadError(f"分件 {part.name} 没有动画条目")

    pet_root = _extract_pet_root(part.urls[0]) if part.urls else ""
    if not pet_root:
        raise pd.DownloadError(f"无法解析分件根路径: {part.urls}")

    plan = _plan_animations(animations)
    if not plan:
        raise pd.DownloadError(f"分件 {part.name} 没有可切片的动画")

    target_dir = Path(target_dir)
    target_existed = target_dir.is_dir()
    parent_existed = target_dir.parent.is_dir()
    index_path = target_dir / "character.json"
    existing_clips: dict[str, dict] = {}
    existing_meta: dict = {}
    if index_path.is_file():
        try:
            existing_meta = json.loads(index_path.read_text(encoding="utf-8"))
            for clip in existing_meta.get("clips") or []:
                if isinstance(clip, dict) and clip.get("dir"):
                    existing_clips[str(clip["dir"])] = clip
        except (OSError, ValueError):
            existing_meta = {}

    char_id = str(doc.get("id") or doc.get("petId") or target_dir.parent.name)
    if char_id.endswith("-pet"):
        char_id = char_id[:-4]
    canvas_w = int(doc.get("canvasWidth") or 640)
    canvas_h = int(doc.get("canvasHeight") or 360)
    index_fps = float(existing_meta.get("fps") or doc.get("fps") or 12.0)
    total = len(animations)
    installed_count = 0
    old_index_bytes: bytes | None = None
    if index_path.is_file():
        try:
            old_index_bytes = index_path.read_bytes()
        except OSError:
            old_index_bytes = None
    backups: list[tuple[Path, Path | None]] = []
    target_dir.mkdir(parents=True, exist_ok=True)

    def _rollback() -> None:
        """撤销本次切片写入：新目录整删；旧目录只恢复本次备份的 clip 与索引。"""
        if not target_existed:
            shutil.rmtree(target_dir, ignore_errors=True)
            if not parent_existed:
                try:
                    target_dir.parent.rmdir()
                except OSError:
                    pass
            return
        for out_dir, backup in reversed(backups):
            try:
                if out_dir.is_dir():
                    shutil.rmtree(out_dir, ignore_errors=True)
                elif out_dir.exists():
                    out_dir.unlink(missing_ok=True)
                if backup is not None and backup.exists():
                    backup.rename(out_dir)
            except OSError:
                pass
        try:
            if old_index_bytes is not None:
                index_path.write_bytes(old_index_bytes)
            else:
                index_path.unlink(missing_ok=True)
        except OSError:
            pass
        for sub in sorted((p for p in target_dir.rglob("*") if p.is_dir()),
                          key=lambda p: len(p.parts), reverse=True):
            try:
                sub.rmdir()
            except OSError:
                pass

    try:
        for item in plan:
            idx = item["idx"]
            anim_name = item["name"]
            webp_rel = item["webp_rel"]
            sheet = item["sheet"]
            cat = item["category"]
            rel_dir = f"anim/{cat}/{anim_name}"
            out_dir = target_dir / rel_dir
            backup: Path | None = None
            if out_dir.exists():
                backup = out_dir.with_name(out_dir.name + _BACKUP_SUFFIX)
                if backup.exists():
                    shutil.rmtree(backup, ignore_errors=True)
                out_dir.rename(backup)
            backups.append((out_dir, backup))
            out_dir.mkdir(parents=True, exist_ok=True)

            blob = _fetch_bytes(_mirror_urls(f"{pet_root}/{webp_rel}"), timeout=60.0)
            fw = int(sheet.get("frameWidth") or 640)
            fh = int(sheet.get("frameHeight") or 360)
            cols = max(1, int(sheet.get("columns") or 1))
            rows = max(1, int(sheet.get("rows") or 1))
            count = max(1, min(cols * rows, int(sheet.get("frameCount") or cols * rows)))

            clip_bytes = 0
            digest = hashlib.sha256()
            with Image.open(io.BytesIO(blob)) as im:
                im_rgba = im.convert("RGBA")
                for f_idx in range(count):
                    r, c = divmod(f_idx, cols)
                    box = (c * fw, r * fh, (c + 1) * fw, (r + 1) * fh)
                    frame = im_rgba.crop(box)
                    frame_path = out_dir / f"f_{f_idx + 1:04d}.webp"
                    frame.save(frame_path, format="WEBP", lossless=True, exact=True, method=2)
                    raw_frame = frame_path.read_bytes()
                    clip_bytes += len(raw_frame)
                    digest.update(raw_frame)

            content_sha = digest.hexdigest()
            # 帧落盘后立即写规范 meta.json（与 core_gaps/admissible 同尺：
            # content_sha / encoder / fps / frames 缺一不可）。
            _write_json_atomic(out_dir / "meta.json", {
                "content_sha": content_sha,
                "encoder": ENCODER_DESC,
                "fps": index_fps,
                "frames": count,
            })
            existing_clips[rel_dir] = {
                "name": anim_name,
                "category": cat,
                "dir": rel_dir,
                "frames": count,
                "key_every": 12,
                "part": part.name,
                "content_sha": content_sha,
                "bytes": clip_bytes,
            }
            installed_count += 1
            if progress is not None:
                progress(idx, total)

        parts_present = sorted({str(c.get("part") or "core") for c in existing_clips.values()})
        disk_bytes = 0
        for clip in existing_clips.values():
            try:
                disk_bytes += max(0, int(clip.get("bytes") or 0))
            except (AttributeError, TypeError, ValueError):
                pass
        merged = {
            "schema": 1,
            "id": str(existing_meta.get("id") or char_id),
            "name": str(existing_meta.get("name") or doc.get("name") or char_id),
            "canvas": [canvas_w, canvas_h],
            "fps": index_fps,
            "pipeline": "white-v6",
            "format": "lossless-frame-v1",
            "source": ABOUTME_SOURCE,
            "parts": parts_present,
            "disk_bytes": disk_bytes,
            "clips": list(existing_clips.values()),
        }
        _write_json_atomic(index_path, merged)

        # 收口复核：任何缺口都在写 active.json 之前拦下并回滚，绝不静默激活。
        from . import character_pack as cp
        try:
            verified = cp.load_index(target_dir)
        except cp.IndexError_ as exc:
            verified = None
            detail = f"character.json 无法解析: {exc}"
        else:
            detail = ""
        if verified is not None:
            gaps = cp.core_gaps(target_dir, verified)
            if gaps:
                detail = "、".join(str(g) for g in gaps)
        elif not detail:
            detail = "character.json 缺失"
        if verified is None or detail:
            raise pd.DownloadError(
                f"角色包安装校验失败（core 缺口，未写入 active.json）：{detail}")
    except Exception:
        _rollback()
        raise

    for _out_dir, backup in backups:
        if backup is not None and backup.exists():
            shutil.rmtree(backup, ignore_errors=True)

    active_path = target_dir.parent / "active.json"
    if not active_path.is_file():
        _write_json_atomic(active_path, {"use": target_dir.name})

    return {"clips": installed_count, "part": part.name}
