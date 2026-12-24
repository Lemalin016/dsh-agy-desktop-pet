# -*- coding: utf-8 -*-
"""Wave 2a 共享媒体夹具模块（非 autouse，仅显式请求的用例使用）。

提供三块能力：
- ``make_frameseq_clip``：在目录里生成真实可解码的透明 WebP 帧序列与 meta.json；
- ``build_frameseq_character_pack``：按现行 ``lossless-frame-v1`` 外置角色包
  布局（``<root>/<id>/active.json`` + ``<id>/<version>/character.json``）造夹具包；
- ``build_synthetic_webm``：用 imageio_ffmpeg 自带 ffmpeg 生成真实可解 WebM 样例。

所有产物都写在调用方给出的临时目录里；模块不在 import 时启动子进程或构造 Qt 对象。
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

#: 与 catalog.ANIM_FILES 对齐的默认动作名（供后续 3 路重构 D 组 18 个测试文件复用）。
DEFAULT_PACK_CLIPS: tuple[tuple[str, str, str], ...] = (
    ("待机呼吸休闲", "idle", "core"),
    ("左转奔跑", "move", "core"),
    ("漂浮踏步", "move", "core"),
    ("螃蟹走路", "move", "core"),
    ("转向", "turn", "core"),
    ("点击回应", "click", "core"),
    ("被鼠标拖拽悬空反馈", "drag", "core"),
    ("优雅女仆舞", "random", "extra"),
    ("写代码", "random", "extra"),
    ("吃Token", "random", "extra"),
)


def make_frameseq_clip(
    dir_path: Path,
    *,
    frames: int = 4,
    size: tuple[int, int] = (32, 24),
    fps: float = 24.0,
) -> str:
    """在 ``dir_path`` 写 ``frames`` 张真实透明 WebP 帧与 meta.json，返回 ``content_sha``。

    与 ``tests/test_library_sourceless.py::_make_frames`` 同一写法：纯 QImage 无需
    QApplication/事件循环即可编解码；Format_ARGB32、透明底 + 至少一个不透明像素，
    quality=100。meta 字段与 ``character_pack.admissible`` / ``core_gaps`` 采纳闸门对齐。
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage

    from pet import frameseq_provision, pack_download

    dir_path = Path(dir_path)
    dir_path.mkdir(parents=True, exist_ok=True)
    w, h = size
    for i in range(frames):
        img = QImage(w, h, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        img.setPixel(0, 0, (0xFF << 24) | ((i * 40) << 8) | 0x33)
        out = dir_path / f"f_{i + 1:04d}.webp"
        if not img.save(str(out), "webp", 100):
            raise RuntimeError(f"QImage 保存 WebP 失败: {out}")
    content_sha = pack_download.frame_digest(dir_path)
    meta = {
        "fps": fps,
        "frames": frames,
        "encoder": frameseq_provision.ENCODER_DESC,
        "content_sha": content_sha,
    }
    (dir_path / "meta.json").write_text(
        json.dumps(meta, ensure_ascii=False), encoding="utf-8"
    )
    return content_sha


def build_frameseq_character_pack(
    external_root: Path,
    *,
    character_id: str = "dsh1",
    version: str = "1.0.0-test-640x360",
    frames: int = 4,
    clips: list[dict] | None = None,
    manifest: dict | None = None,
    text_clips: list[str] | None = None,
    move_strides: dict | None = None,
) -> Path:
    """按现行 ``lossless-frame-v1`` 外置角色包布局造一个可发现/可播放夹具包。

    返回版本目录 Path（``<external_root>/<character_id>/<version>``）。
    ``active.json`` 写 ``{"use": version}`` 指向该版本；默认 ``character.json`` 的
    ``name`` 用 ``character_id``（避免覆盖托盘 ``"dsh1 [slot-0]"`` 标签断言），
    默认不写 manifest.json（仅调用方显式传 ``manifest`` 时落盘）。
    """
    from pet import frameseq_provision

    external_root = Path(external_root)
    pack_dir = external_root / character_id / version
    pack_dir.mkdir(parents=True, exist_ok=True)

    if clips is None:
        raw_clips = [
            {"name": name, "category": category, "part": part}
            for name, category, part in DEFAULT_PACK_CLIPS
        ]
    else:
        raw_clips = [dict(c) for c in clips]

    entries: list[dict] = []
    for raw in raw_clips:
        name = str(raw["name"])
        category = str(raw.get("category", "random"))
        part = str(raw.get("part", "core"))
        rel_dir = str(raw.get("dir") or f"anim/{category}/{name}").replace("\\", "/")
        rel_dir = rel_dir.strip("/")
        clip_frames = int(raw.get("frames", frames))
        clip_dir = pack_dir / rel_dir
        content_sha = make_frameseq_clip(clip_dir, frames=clip_frames)
        clip_bytes = sum(p.stat().st_size for p in clip_dir.glob("f_*.webp"))
        entry = dict(raw)
        entry.update({
            "name": name,
            "category": category,
            "dir": rel_dir,
            "frames": clip_frames,
            "key_every": int(raw.get("key_every", 12)),
            "part": part,
            "content_sha": content_sha,
            "bytes": clip_bytes,
        })
        entries.append(entry)

    index = {
        "schema": 1,
        "id": character_id,
        "name": character_id,
        "canvas": [640, 360],
        "fps": 24.0,
        "pipeline": frameseq_provision.UNBLEND_MARK,
        "format": "lossless-frame-v1",
        "parts": ["core", "extra"],
        "clips": entries,
    }
    (pack_dir / "character.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if manifest is not None:
        (pack_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if text_clips is not None:
        (pack_dir / "text_clips.json").write_text(
            json.dumps({"no_mirror": list(text_clips)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    if move_strides is not None:
        (pack_dir / "move_strides.json").write_text(
            json.dumps(move_strides, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    active_path = external_root / character_id / "active.json"
    active_path.write_text(
        json.dumps({"use": version}, ensure_ascii=False), encoding="utf-8"
    )
    return pack_dir


def build_synthetic_webm(
    out_path: Path,
    *,
    width: int = 640,
    height: int = 360,
    frames: int = 240,
    fps: int = 24,
) -> Path:
    """用 imageio_ffmpeg 的 ffmpeg 生成真实可解 VP9+alpha WebM，返回 ``out_path``。

    已存在直接复用；失败抛带 stderr 的 RuntimeError。仅在显式调用时才启动 ffmpeg。
    """
    out_path = Path(out_path)
    if out_path.exists():
        return out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # noqa: BLE001 - 统一收口成带上下文 RuntimeError
        raise RuntimeError(
            f"无法定位 imageio_ffmpeg 的 ffmpeg 可执行文件: {exc}"
        ) from exc

    duration = frames / float(fps)
    argv = [
        ffmpeg,
        "-nostdin", "-v", "error", "-y",
        "-f", "lavfi",
        "-i", f"color=c=0x336699:s={width}x{height}:d={duration:g}:r={fps}",
        "-frames:v", str(frames),
        "-c:v", "libvpx-vp9",
        "-pix_fmt", "yuva420p",
        "-auto-alt-ref", "0",
        "-deadline", "realtime",
        "-cpu-used", "8",
        "-b:v", "150k",
        str(out_path),
    ]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True)
    except OSError as exc:
        raise RuntimeError(f"启动 ffmpeg 失败: {exc}") from exc
    stderr = (proc.stderr or "").strip()
    if proc.returncode != 0:
        raise RuntimeError(
            f"ffmpeg 生成合成 webm 失败 (exit={proc.returncode}): {stderr[-2000:]}"
        )
    if not out_path.is_file():
        raise RuntimeError(
            f"ffmpeg 未产出预期文件 {out_path}: {stderr[-2000:]}"
        )
    return out_path
