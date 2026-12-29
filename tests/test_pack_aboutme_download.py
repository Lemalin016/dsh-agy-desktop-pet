# -*- coding: utf-8 -*-
"""``pet/aboutme_download.py`` 在线精灵切片安装的回归测试。"""
from __future__ import annotations

import io
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from pet import aboutme_download as aboutme
from pet import character_pack as cp
from pet import frameseq_provision as fp
from pet import pack_download as pd


def _sprite_webp(tiles=2, size=(32, 24)) -> bytes:
    from PIL import Image

    w, h = size
    image = Image.new("RGBA", (w * tiles, h), (0, 0, 0, 0))
    for i in range(tiles):
        tile = Image.new("RGBA", (w, h), ((i * 80) % 256, 40, 200, 255))
        image.paste(tile, (i * w, 0))
    buf = io.BytesIO()
    image.save(buf, format="WEBP", lossless=True)
    return buf.getvalue()


def _anim(name, category, *, webp="sheet.webp", **sheet_over):
    sheet = {"frameWidth": 32, "frameHeight": 24, "columns": 2,
             "rows": 1, "frameCount": 2}
    sheet.update(sheet_over)
    return {
        "name": name,
        "category": category,
        "sources": {"webp": webp},
        "spritesheet": sheet,
    }


def _install(monkeypatch, tmp_path, animations, *, cid="dsh1",
             folder="1.0.0-aboutme-640x360", part_name="core",
             sprite: bytes | None = None):
    doc = {
        "id": cid,
        "name": "大肥鱼",
        "canvasWidth": 640,
        "canvasHeight": 360,
        "animations": animations,
    }
    sprite_bytes = sprite if sprite is not None else _sprite_webp()

    def fake_fetch(urls, **_kwargs):
        first = str(urls[0])
        if first.endswith("manifest.json"):
            return json.dumps(doc, ensure_ascii=False).encode("utf-8")
        return sprite_bytes

    monkeypatch.setattr(aboutme, "_fetch_bytes", fake_fetch)
    part = pd.Part(
        name=part_name,
        urls=aboutme._mirror_urls(f"pets/{cid}/manifest.json"),
        bytes=10,
        sha256="",
    )
    target = tmp_path / "characters" / cid / folder
    info = aboutme.download_and_install_aboutme_part(part, target)
    return target, info


def test_aboutme_install_writes_meta_and_source_and_passes_closure(
        monkeypatch, tmp_path):
    target, info = _install(monkeypatch, tmp_path, [
        _anim("待机呼吸休闲", "日常起居"),
        _anim("点击回应 - 开心跃动", "日常起居"),
        _anim("被鼠标拖拽悬空反馈", "未分类"),
    ])
    assert info == {"clips": 3, "part": "core"}
    active = json.loads((target.parent / "active.json").read_text(encoding="utf-8"))
    assert active == {"use": target.name}

    raw = json.loads((target / "character.json").read_text(encoding="utf-8"))
    assert raw["source"] == "aboutme"
    index = cp.load_index(target)
    assert index is not None
    assert index.source == "aboutme"
    assert cp.core_gaps(target, index) == []
    cats = index.categories()
    assert cats["idle"] == ["待机呼吸休闲"]
    assert cats["click"] == ["点击回应 - 开心跃动"]
    assert cats["drag"] == ["被鼠标拖拽悬空反馈"]

    for clip in index.clips:
        meta = json.loads(
            (target / clip.dir / "meta.json").read_text(encoding="utf-8"))
        assert meta["encoder"] == fp.ENCODER_DESC
        assert meta["content_sha"] == clip.content_sha
        assert meta["fps"] == index.fps
        assert meta["frames"] == clip.frames == 2
        frames = sorted(p.name for p in (target / clip.dir).glob("f_*.webp"))
        assert frames == ["f_0001.webp", "f_0002.webp"]


def test_dsh1_daily_and_uncategorized_map_by_name_and_fallback_first_idle(
        monkeypatch, tmp_path):
    target, _info = _install(monkeypatch, tmp_path, [
        _anim("完全未知的动作", "日常起居"),
        _anim("东张西望", "未分类"),
        _anim("被鼠标拖拽悬空反馈", "日常起居"),
    ])
    index = cp.load_index(target)
    assert index is not None
    cats = index.categories()
    assert cats["idle"] == ["完全未知的动作"], "无 idle 时首个可用动画必须兜底归入 idle"
    assert cats["turn"] == ["东张西望"]
    assert cats["drag"] == ["被鼠标拖拽悬空反馈"]
    assert cp.core_gaps(target, index) == []


@pytest.mark.parametrize("category", ("日常起居", "未分类"))
def test_single_unknown_daily_or_uncategorized_installs_as_idle(
        monkeypatch, tmp_path, category):
    target, info = _install(monkeypatch, tmp_path, [_anim("神秘动作", category)])
    assert info == {"clips": 1, "part": "core"}
    index = cp.load_index(target)
    assert index is not None
    assert index.source == "aboutme"
    assert index.categories()["idle"] == ["神秘动作"]
    assert cp.core_gaps(target, index) == []
    active = json.loads(
        (target.parent / "active.json").read_text(encoding="utf-8"))
    assert active == {"use": target.name}


def test_aboutme_closure_failure_cleans_new_target_and_never_writes_active(
        monkeypatch, tmp_path):
    """收口 core_gaps 拒绝：新建目录彻底清理且绝不写 active.json。"""
    monkeypatch.setattr(cp, "core_gaps",
                        lambda *_a, **_k: ["（缺 idle 类动作）"])
    with pytest.raises(pd.DownloadError) as exc_info:
        _install(monkeypatch, tmp_path, [_anim("神秘动作", "未分类")])
    text = str(exc_info.value)
    assert "core 缺口" in text
    assert "未写入 active.json" in text
    assert "idle" in text
    target = tmp_path / "characters" / "dsh1" / "1.0.0-aboutme-640x360"
    assert not target.exists(), "失败后本次新建的半成品目录必须清理"
    assert not (target.parent / "active.json").exists(), "失败绝不写 active.json"


def test_aboutme_closure_failure_rolls_back_existing_target_and_active(
        monkeypatch, tmp_path):
    target = tmp_path / "characters" / "dsh1" / "1.0.0-aboutme-640x360"
    target.mkdir(parents=True)
    old_index = b'{"sentinel": "old-index"}'
    (target / "character.json").write_bytes(old_index)
    old_clip = target / "anim" / "idle" / "旧动作"
    old_clip.mkdir(parents=True)
    (old_clip / "f_0001.webp").write_bytes(b"OLD")
    active_path = target.parent / "active.json"
    active_path.write_text('{"use": "other"}', encoding="utf-8")

    monkeypatch.setattr(cp, "core_gaps",
                        lambda *_a, **_k: ["（缺 turn 类动作）"])
    with pytest.raises(pd.DownloadError) as exc_info:
        _install(monkeypatch, tmp_path, [
            _anim("待机呼吸休闲", "待机"),
            _anim("被鼠标拖拽悬空反馈", "拖拽"),
        ])
    assert "缺 turn" in str(exc_info.value)
    assert (target / "character.json").read_bytes() == old_index
    assert (old_clip / "f_0001.webp").read_bytes() == b"OLD"
    assert not (target / "anim" / "idle" / "待机呼吸休闲").exists()
    assert not (target / "anim" / "drag").exists()
    assert active_path.read_text(encoding="utf-8") == '{"use": "other"}'
