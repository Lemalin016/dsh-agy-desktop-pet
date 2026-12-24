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
import os
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from . import pack_download as pd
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


def _norm_char_id(raw_id: str) -> str:
    text = str(raw_id).strip()
    if text.endswith("-pet"):
        text = text[:-4]
    return pd._safe_component(text, "id")


def parse_aboutme_registry(data) -> list[pd.Pack]:
    """将 ``pets.json`` 解析为 ``Pack`` 列表（非法条目跳过，空列表抛 ``RegistryError``）。"""
    if not is_aboutme_registry(data):
        raise pd.RegistryError("aboutme-pets 注册表缺少 pets 数组")
    packs: list[pd.Pack] = []
    for entry in data.get("pets") or []:
        if not isinstance(entry, dict):
            continue
        raw_id = str(entry.get("id") or "").strip()
        manifest_rel = str(entry.get("manifest") or "").strip()
        if not raw_id or not manifest_rel:
            continue
        cid = _norm_char_id(raw_id)
        name = str(entry.get("name") or cid).strip() or cid
        parts = [
            pd.Part(name="core", urls=_mirror_urls(manifest_rel), bytes=0, sha256=""),
        ]
        actions_rel = str(entry.get("actions") or "").strip()
        if actions_rel:
            parts.append(
                pd.Part(name="extra1", urls=_mirror_urls(actions_rel), bytes=0, sha256=""),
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

    target_dir = Path(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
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
    total = len(animations)
    installed_count = 0

    for idx, anim in enumerate(animations, start=1):
        if not isinstance(anim, dict):
            continue
        webp_rel = str((anim.get("sources") or {}).get("webp") or "").strip()
        sheet = anim.get("spritesheet") or {}
        if not webp_rel or not sheet:
            continue
        anim_name = str(anim.get("name") or anim.get("id") or f"clip_{idx}").strip()
        cat = _CATEGORY_MAP.get(str(anim.get("category") or "").strip(), "random")
        rel_dir = f"anim/{cat}/{anim_name}"
        out_dir = target_dir / rel_dir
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

        existing_clips[rel_dir] = {
            "name": anim_name,
            "category": cat,
            "dir": rel_dir,
            "frames": count,
            "key_every": 12,
            "part": part.name,
            "content_sha": digest.hexdigest(),
            "bytes": clip_bytes,
        }
        installed_count += 1
        if progress is not None:
            progress(idx, total)

    parts_present = sorted({str(c.get("part") or "core") for c in existing_clips.values()})
    merged = {
        "schema": 1,
        "id": str(existing_meta.get("id") or char_id),
        "name": str(existing_meta.get("name") or doc.get("name") or char_id),
        "canvas": [int(doc.get("canvasWidth") or 640), int(doc.get("canvasHeight") or 360)],
        "fps": float(existing_meta.get("fps") or 12.0),
        "pipeline": "white-v6",
        "format": "lossless-frame-v1",
        "parts": parts_present,
        "clips": list(existing_clips.values()),
    }
    _write_json_atomic(index_path, merged)

    active_path = target_dir.parent / "active.json"
    if not active_path.is_file():
        _write_json_atomic(active_path, {"use": target_dir.name})

    return {"clips": installed_count, "part": part.name}
