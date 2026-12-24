# -*- coding: utf-8 -*-
"""角色包后端 Wave 0 纯逻辑回归：远程预览缓存、导入校验、退出角色 IPC 与安全卸载。"""
from __future__ import annotations

import hashlib
import inspect
import io
import json
import os
import shutil
import time
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image, ImageDraw

from pet import aboutme_download as aboutme
from pet import character_pack as cp
from pet import overlay_settings_command as cmd
from pet import pack_download as pd

NOW = 1_800_000_000.0


# ------------------------------------------------------------------ helpers
def _pack(*, id="dsh1", name="测试角色", variant="base", version="1.0.0",
          canvas=(640, 360), preview_urls=(), parts=()):
    return pd.Pack(
        id=id, name=name, variant=variant, version=version, canvas=canvas,
        pipeline="unblend-white-v6", format="lossless-frame-v1",
        app_min="4.4.0", parts=tuple(parts), preview_urls=tuple(preview_urls),
    )


def _png_bytes(size=(640, 360), color=(10, 20, 30, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _build_pack_zip(tmp_path, archive_name, *, clip_name="clip0"):
    src = tmp_path / ("src_" + archive_name)
    clip_dir = src / "anim" / "idle" / clip_name
    clip_dir.mkdir(parents=True)
    for idx in range(1, 3):
        Image.new("RGBA", (16, 12), (idx * 40, 10, 10, 255)).save(
            clip_dir / f"f_{idx:04d}.webp", format="WEBP", lossless=True)
    digest = pd.frame_digest(clip_dir)
    (clip_dir / "meta.json").write_text(json.dumps({
        "fps": 24.0, "frames": 2, "content_sha": digest,
    }), encoding="utf-8")
    clip = {
        "name": clip_name, "category": "idle", "dir": f"anim/idle/{clip_name}",
        "frames": 2, "key_every": 12, "part": "core",
        "content_sha": digest, "bytes": 100,
    }
    part_doc = {
        "schema": 1, "id": "dsh1", "name": "大肥鱼", "canvas": [16, 12],
        "fps": 24.0, "pipeline": "unblend-white-v6",
        "format": "lossless-frame-v1", "parts": ["core"], "clips": [clip],
    }
    archive = tmp_path / archive_name
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as zf:
        for item in sorted(clip_dir.iterdir()):
            zf.write(item, f"anim/idle/{clip_name}/{item.name}")
        zf.writestr("part.json", json.dumps(part_doc, ensure_ascii=False))
        zf.writestr("manifest.json", json.dumps({"body_box": [1, 2, 3, 4]}))
    return archive


def _write_slot_profile(cfg, slot, character, extra=None):
    data = {
        "character": character,
        "self_talk_by_character": {
            "dsh1": ["主宠自言自语"],
            "aboutme": ["自定义自言自语"],
        },
    }
    if character is None:
        data.pop("character")
    if extra:
        data.update(extra)
    path = cfg / f"config-slot-{slot}.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _make_version(char_dir, folder, *, cid="aboutme", files=(("payload.bin", 100),)):
    version = char_dir / folder
    version.mkdir(parents=True, exist_ok=True)
    (version / "character.json").write_text(
        json.dumps({"id": cid}), encoding="utf-8")
    for rel, size in files:
        target = version / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x" * int(size))
    return version


def _dir_total(path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


# ------------------------------------------------------------------ 预览图
def test_fetch_remote_preview_cache_hit_skips_network(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    pack = _pack(preview_urls=(
        "https://cdn.jsdelivr.net/gh/x/y@main/preview.png",))
    expected = cache / "dsh1-1.0.0.png"
    expected.write_bytes(b"cached-preview")
    calls = []

    def fail_fetch(urls, **kwargs):
        calls.append(urls)
        raise AssertionError("缓存命中时不得发起网络请求")

    monkeypatch.setattr(aboutme, "_fetch_bytes", fail_fetch)
    got = aboutme.fetch_remote_preview(pack, cache)
    assert got == expected
    assert got.read_bytes() == b"cached-preview"
    assert calls == []


def test_fetch_remote_preview_uses_preview_url_and_scales(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    pack = _pack(preview_urls=(
        "https://cdn.jsdelivr.net/gh/x/y@main/preview.png",))
    calls = []
    png = _png_bytes((640, 360), (10, 20, 30, 255))

    def fake_fetch(urls, *, timeout=30.0):
        calls.append((tuple(urls), timeout))
        return png

    monkeypatch.setattr(aboutme, "_fetch_bytes", fake_fetch)
    got = aboutme.fetch_remote_preview(pack, cache, timeout=2.5)
    assert got is not None
    assert got.parent == cache and got.name == "dsh1-1.0.0.png"
    assert calls == [(pack.preview_urls, 2.5)]
    assert not list(cache.glob("*.tmp"))
    with Image.open(got) as im:
        assert im.format == "PNG"
        assert im.size == (192, 108)
        assert im.convert("RGBA").getpixel((0, 0))[:3] == (10, 20, 30)


def test_fetch_remote_preview_falls_back_to_aboutme_manifest_first_idle_frame(
        tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    part = pd.Part(
        name="core",
        urls=aboutme._mirror_urls("pets/cat/manifest.json"),
        bytes=0, sha256="",
    )
    pack = _pack(id="cat", variant="aboutme", version="1.0.0",
                 preview_urls=(), parts=(part,))
    manifest = {
        "animations": [
            {"name": "walk", "category": "移动",
             "sources": {"webp": "walk.webp"},
             "spritesheet": {"frameWidth": 320, "frameHeight": 180}},
            {"name": "idle", "category": "待机",
             "sources": {"webp": "idle.webp"},
             "spritesheet": {"frameWidth": 320, "frameHeight": 180}},
        ],
    }
    sheet = Image.new("RGBA", (640, 360), (0, 255, 0, 255))
    ImageDraw.Draw(sheet).rectangle((0, 0, 319, 179), fill=(255, 0, 0, 255))
    buf = io.BytesIO()
    sheet.save(buf, format="PNG")
    sheet_bytes = buf.getvalue()
    calls = []

    def fake_fetch(urls, *, timeout=30.0):
        primary = tuple(urls)[0]
        calls.append(primary)
        if primary.endswith("/manifest.json"):
            return json.dumps(manifest).encode("utf-8")
        if primary.endswith("/idle.webp"):
            return sheet_bytes
        raise AssertionError(f"不应拉取: {primary}")

    monkeypatch.setattr(aboutme, "_fetch_bytes", fake_fetch)
    got = aboutme.fetch_remote_preview(pack, cache)
    assert got is not None and got.name == "cat-1.0.0.png"
    assert any(u.endswith("/manifest.json") for u in calls)
    assert any(u.endswith("/idle.webp") for u in calls)
    assert not any("walk.webp" in u for u in calls)
    with Image.open(got) as im:
        rgba = im.convert("RGBA")
        assert rgba.size == (192, 108)
        r, g, _b, _a = rgba.getpixel((96, 54))
        assert r > 200 and g < 80, "必须裁出待机精灵图第 1 帧（红色）而不是第 2 帧"


def test_fetch_remote_preview_falls_back_when_preview_url_fails(
        tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    part = pd.Part(
        name="core",
        urls=aboutme._mirror_urls("pets/cat/manifest.json"),
        bytes=0, sha256="",
    )
    pack = _pack(id="cat", variant="aboutme", version="1.0.0",
                 preview_urls=("https://cdn.jsdelivr.net/gh/x/y@main/broken.png",),
                 parts=(part,))
    manifest = {
        "animations": [{
            "name": "idle", "category": "待机",
            "sources": {"webp": "idle.webp"},
            "spritesheet": {"frameWidth": 640, "frameHeight": 360},
        }],
    }

    def fake_fetch(urls, *, timeout=30.0):
        primary = tuple(urls)[0]
        if primary.endswith("/broken.png"):
            raise pd.DownloadError("404")
        if primary.endswith("/manifest.json"):
            return json.dumps(manifest).encode("utf-8")
        if primary.endswith("/idle.webp"):
            return _png_bytes((640, 360), (0, 0, 255, 255))
        raise AssertionError(f"不应拉取: {primary}")

    monkeypatch.setattr(aboutme, "_fetch_bytes", fake_fetch)
    got = aboutme.fetch_remote_preview(pack, cache)
    assert got is not None and got.name == "cat-1.0.0.png"
    with Image.open(got) as im:
        assert im.convert("RGBA").getpixel((0, 0))[:3] == (0, 0, 255)


def test_fetch_remote_preview_returns_none_on_network_failure(
        tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    pack = _pack(preview_urls=(
        "https://cdn.jsdelivr.net/gh/x/y@main/missing.png",))

    def fake_fetch(urls, *, timeout=30.0):
        raise pd.DownloadError("网络不可用")

    monkeypatch.setattr(aboutme, "_fetch_bytes", fake_fetch)
    assert aboutme.fetch_remote_preview(pack, cache) is None
    assert not (cache / "dsh1-1.0.0.png").exists()
    if cache.exists():
        assert not list(cache.glob("*.tmp"))


def test_parse_aboutme_registry_fills_preview_urls():
    packs = aboutme.parse_aboutme_registry({
        "pets": [{
            "id": "cat-pet", "name": "猫",
            "manifest": "pets/cat/manifest.json",
            "preview": "pets/cat/preview.png",
        }],
    })
    assert packs[0].id == "cat"
    assert packs[0].preview_urls == aboutme._mirror_urls("pets/cat/preview.png")
    # 默认字段向后兼容：旧 Pack 构造方式无需提供 preview_urls
    legacy = _pack(parts=(pd.Part(name="core", urls=(
        "https://cdn.jsdelivr.net/gh/x/y@main/core.zip",), bytes=1,
        sha256="a" * 64),))
    assert legacy.preview_urls == ()


# ------------------------------------------------------------------ 导入校验
def _official_pack(*, sha256, part_name="core", variant="aboutme",
                   version="1.0.0", cid="aboutme"):
    part = pd.Part(
        name=part_name,
        urls=("https://cdn.jsdelivr.net/gh/hunmer/aboutme-pets@main/pets/cat/manifest.json",),
        bytes=10, sha256=sha256,
    )
    return _pack(id=cid, variant=variant, version=version, parts=(part,))


def test_validate_local_import_rejects_aboutme_official_placeholder(tmp_path):
    archive = tmp_path / "aboutme-1.0.0-aboutme-640x360.core.zip"
    archive.write_bytes(b"local-zip")
    official = _official_pack(sha256="")
    status, reason = pd.validate_local_import_against_registry(
        archive, "aboutme", "1.0.0-aboutme-640x360", [official])
    assert status == "rejected"
    assert reason and "官方" in reason
    assert "变体" in reason or "角色 ID" in reason


def test_validate_local_import_rejects_unknown_official_part(tmp_path):
    archive = tmp_path / "aboutme-1.0.0-aboutme-640x360.bonus.zip"
    archive.write_bytes(b"local-zip")
    official = _official_pack(sha256="a" * 64, part_name="core")
    status, reason = pd.validate_local_import_against_registry(
        archive, "aboutme", "1.0.0-aboutme-640x360", [official])
    assert status == "rejected"
    assert reason and "不包含分件" in reason


def test_validate_local_import_rejects_official_sha_mismatch(tmp_path):
    archive = tmp_path / "aboutme-1.0.0-aboutme-640x360.core.zip"
    archive.write_bytes(b"not-the-official-bytes")
    official = _official_pack(sha256="a" * 64, part_name="core")
    assert hashlib.sha256(archive.read_bytes()).hexdigest() != "a" * 64
    status, reason = pd.validate_local_import_against_registry(
        archive, "aboutme", "1.0.0-aboutme-640x360", [official])
    assert status == "rejected"
    assert reason == "文件 SHA-256 校验与官方分件不符，拒绝覆盖官方目录"


def test_validate_local_import_accepts_matching_official_sha(tmp_path):
    archive = tmp_path / "aboutme-1.0.0-aboutme-640x360.core.zip"
    payload = b"official-core-bytes"
    archive.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    official = _official_pack(sha256=digest, part_name="core")
    assert pd.validate_local_import_against_registry(
        archive, "aboutme", "1.0.0-aboutme-640x360", [official]
    ) == ("official", None)


def test_validate_local_import_allows_custom_variant_as_local(tmp_path):
    archive = tmp_path / "aboutme-1.0.0-custom-640x360.core.zip"
    archive.write_bytes(b"local-zip")
    official = _official_pack(sha256="", variant="aboutme")
    assert pd.validate_local_import_against_registry(
        archive, "aboutme", "1.0.0-custom-640x360", [official]
    ) == ("local", None)
    assert pd.validate_local_import_against_registry(
        archive, "someone-else", "1.0.0-aboutme-640x360", [official]
    ) == ("local", None)


# ------------------------------------------------------------------ install origin
def test_install_part_persists_origin_and_keeps_existing(tmp_path):
    archive = _build_pack_zip(tmp_path, "dsh1-1.0.0-base-16x12.core.zip")
    target = tmp_path / "characters" / "dsh1" / "1.0.0-base-16x12"
    pd.install_part(archive, target, origin="local")
    index = json.loads((target / "character.json").read_text(encoding="utf-8"))
    assert index["origin"] == "local"

    # 再次安装未显式给 origin：保留已有值
    pd.install_part(archive, target)
    index = json.loads((target / "character.json").read_text(encoding="utf-8"))
    assert index["origin"] == "local"

    # 从未传过 origin 的普通安装不凭空写入字段
    plain_target = tmp_path / "characters" / "dsh1" / "2.0.0-base-16x12"
    pd.install_part(archive, plain_target)
    plain = json.loads(
        (plain_target / "character.json").read_text(encoding="utf-8"))
    assert "origin" not in plain


# ------------------------------------------------------------------ exit_character IPC
def test_exit_character_command_roundtrip_read_and_claim(tmp_path):
    assert cmd.CMD_EXIT_CHARACTER in cmd.KNOWN_COMMANDS
    assert cmd.write_command(
        tmp_path, cmd.CMD_EXIT_CHARACTER, character="aboutme", now=NOW) is True
    read = cmd.read_command(tmp_path, now=NOW)
    assert read is not None
    assert read["command"] == cmd.CMD_EXIT_CHARACTER
    assert read["character"] == "aboutme"
    assert read["target"] is None

    claimed = cmd.claim_command(tmp_path, now=NOW)
    assert claimed is not None
    assert claimed["command"] == cmd.CMD_EXIT_CHARACTER
    assert claimed["character"] == "aboutme"
    assert cmd.claim_command(tmp_path, now=NOW + 1) is None  # 租期内不可重复领取
    assert cmd.finish_command(tmp_path, claimed) is True
    assert not cmd.command_path(tmp_path).exists()
    assert cmd.read_command(tmp_path, now=NOW + 2) is None


@pytest.mark.parametrize("bad", [None, "", "   "])
def test_exit_character_command_requires_character(tmp_path, bad):
    kwargs = {} if bad is None else {"character": bad}
    assert cmd.write_command(
        tmp_path, cmd.CMD_EXIT_CHARACTER, now=NOW, **kwargs) is False
    assert not cmd.command_path(tmp_path).exists()


def test_exit_character_command_without_character_is_skipped(tmp_path):
    cmd.command_path(tmp_path).write_text(json.dumps({
        "version": cmd.COMMAND_VERSION,
        "command": cmd.CMD_EXIT_CHARACTER,
        "target": None,
        "issued_at": NOW,
    }), encoding="utf-8")
    assert cmd.claim_command(tmp_path, now=NOW) is None
    assert not cmd.command_path(tmp_path).exists()


def test_legacy_command_format_without_character_still_supported(tmp_path):
    cmd.command_path(tmp_path).write_text(json.dumps({
        "version": cmd.COMMAND_VERSION,
        "command": cmd.CMD_EXIT_SPAWNED_PETS,
        "target": 2,
        "issued_at": NOW,
    }), encoding="utf-8")
    got = cmd.claim_command(tmp_path, now=NOW)
    assert got is not None
    assert got["command"] == cmd.CMD_EXIT_SPAWNED_PETS
    assert got["target"] == 2
    assert got.get("character") is None
    assert cmd.finish_command(tmp_path, got) is True


# ------------------------------------------------------------------ 卸载
def test_summoned_slots_for_character_only_active_slots_in_order(tmp_path):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "overlay-active-pets.json").write_text(json.dumps({
        "version": 2, "slots": [0, 2, 3, 4],
    }), encoding="utf-8")
    _write_slot_profile(cfg, 0, "dsh1")
    _write_slot_profile(cfg, 1, "aboutme")     # 未活跃，不算
    _write_slot_profile(cfg, 2, "aboutme")
    _write_slot_profile(cfg, 3, "other")
    _write_slot_profile(cfg, 4, None)          # 缺 character 键 = 默认角色 dsh1
    assert cp.summoned_slots_for_character(cfg, "aboutme") == [2]
    assert cp.summoned_slots_for_character(cfg, "dsh1") == [0, 4]
    assert cp.summoned_slots_for_character(cfg, "nope") == []
    assert cp.summoned_slots_for_character(None, "aboutme") == []
    assert cp.summoned_slots_for_character(
        cfg, [" aboutme ", "other", "aboutme"]) == [2, 3]


def test_uninstall_default_wait_covers_main_fallback_polling():
    default = inspect.signature(cp.uninstall_pack).parameters["wait_exit_s"].default
    assert default == 5.0


def test_is_main_pet_running_checks_lock_pid(tmp_path):
    assert cp._is_main_pet_running(tmp_path) is False
    lock = tmp_path / cp.INSTANCE_LOCK_NAME
    lock.write_text(f"{os.getpid()}\nhost\npet\n", encoding="utf-8")
    assert cp._is_main_pet_running(tmp_path) is True
    lock.write_text("999999999\nhost\npet\n", encoding="utf-8")
    assert cp._is_main_pet_running(tmp_path) is False
    lock.write_text("not-a-pid\n", encoding="utf-8")
    assert cp._is_main_pet_running(tmp_path) is False


def test_pack_disk_usage_includes_frameseq_only_for_last_version(tmp_path):
    char_dir = tmp_path / "characters" / "aboutme"
    v1 = _make_version(char_dir, "1.0.0-aboutme-640x360")
    frameseq = char_dir / "frameseq" / "gen"
    frameseq.mkdir(parents=True)
    (frameseq / "f_0001.webp").write_bytes(b"z" * 250)
    v2 = _make_version(char_dir, "2.0.0-aboutme-640x360")
    v1_bytes = _dir_total(v1)

    assert cp.pack_disk_usage_bytes(v1) == v1_bytes
    shutil.rmtree(v2)
    assert cp.pack_disk_usage_bytes(v1) == v1_bytes + 250


def test_uninstall_sends_exit_command_and_preserves_slot_configs(tmp_path):
    char_dir = tmp_path / "characters" / "aboutme"
    cfg = tmp_path / "config"
    cfg.mkdir()
    version = _make_version(char_dir, "1.0.0-aboutme-640x360")
    (char_dir / "active.json").write_text(
        json.dumps({"use": version.name}), encoding="utf-8")
    frameseq = char_dir / "frameseq" / "gen"
    frameseq.mkdir(parents=True)
    (frameseq / "f_0001.webp").write_bytes(b"z" * 300)
    (cfg / "overlay-active-pets.json").write_text(json.dumps({
        "version": 2, "slots": [0, 1],
    }), encoding="utf-8")
    slot0 = _write_slot_profile(cfg, 0, "dsh1")
    slot1 = _write_slot_profile(cfg, 1, "aboutme")
    global_cfg = cfg / "config.json"
    global_cfg.write_text(
        json.dumps({"character": "dsh1"}, ensure_ascii=False),
        encoding="utf-8")
    before0 = slot0.read_bytes()
    before1 = slot1.read_bytes()
    before_global = global_cfg.read_bytes()
    expected_freed = cp.pack_disk_usage_bytes(version)

    result = cp.uninstall_pack(version, config_dir=cfg, wait_exit_s=0.0)

    assert result["id"] == "aboutme"
    assert result["folder"] == "1.0.0-aboutme-640x360"
    assert result["freed_bytes"] == expected_freed
    # wait_exit_s=0 且没有活体主进程：槽位未被确认清空，不允许乐观记为已退出
    assert result["exited_slots"] == []
    assert not version.exists()
    assert not (char_dir / "active.json").exists()
    assert not (char_dir / "frameseq").exists()
    assert not char_dir.exists()
    # 配置文件一字不动（自定义自言自语保留）
    assert slot0.read_bytes() == before0
    assert slot1.read_bytes() == before1
    assert global_cfg.read_bytes() == before_global
    assert "self_talk_by_character" in json.loads(
        slot1.read_text(encoding="utf-8"))
    claimed = cmd.claim_command(cfg)
    assert claimed is not None
    assert claimed["command"] == cmd.CMD_EXIT_CHARACTER
    assert claimed["character"] == "aboutme"
    assert claimed["target"] is None


def test_uninstall_polls_until_summoned_slots_clear(tmp_path, monkeypatch):
    char_dir = tmp_path / "characters" / "aboutme"
    cfg = tmp_path / "config"
    cfg.mkdir()
    version = _make_version(char_dir, "1.0.0-aboutme-640x360")
    (char_dir / "active.json").write_text(
        json.dumps({"use": version.name}), encoding="utf-8")
    (cfg / "overlay-active-pets.json").write_text(json.dumps({
        "version": 2, "slots": [0, 1],
    }), encoding="utf-8")
    _write_slot_profile(cfg, 0, "aboutme")
    _write_slot_profile(cfg, 1, "aboutme")
    calls = []
    sequence = [[0, 1], [0, 1], [0], []]

    def fake_summoned(config_dir, cid):
        calls.append((str(config_dir), cid))
        return sequence.pop(0) if sequence else []

    monkeypatch.setattr(cp, "summoned_slots_for_character", fake_summoned)
    started = time.monotonic()
    result = cp.uninstall_pack(version, config_dir=cfg, wait_exit_s=1.5)
    elapsed = time.monotonic() - started
    assert result["exited_slots"] == [0, 1]
    assert len(calls) >= 4
    assert elapsed >= 0.15, "必须轮询等待已召唤槽位清空（每次步长 0.1s）"
    assert cmd.command_path(cfg).is_file()


def test_uninstall_switches_active_to_remaining_latest_valid_version(tmp_path):
    char_dir = tmp_path / "characters" / "aboutme"
    old = _make_version(char_dir, "1.0.0-aboutme-640x360")
    mid = _make_version(char_dir, "1.5.0-aboutme-640x360")
    newer = _make_version(char_dir, "2.0.0-aboutme-640x360")
    (char_dir / "active.json").write_text(
        json.dumps({"use": old.name}), encoding="utf-8")
    frameseq = char_dir / "frameseq"
    frameseq.mkdir()
    (frameseq / "keep.webp").write_bytes(b"k" * 55)
    expected_freed = _dir_total(old)

    result = cp.uninstall_pack(old, config_dir=None, wait_exit_s=0.0)

    assert result["freed_bytes"] == expected_freed
    assert result["exited_slots"] == []
    assert result["active_switched_to"] == newer.name
    assert not old.exists()
    assert mid.is_dir() and newer.is_dir()
    assert json.loads((char_dir / "active.json").read_text(encoding="utf-8")) \
        == {"use": newer.name}
    assert (frameseq / "keep.webp").is_file()


def test_uninstall_non_active_middle_version_keeps_active_pointer(tmp_path):
    char_dir = tmp_path / "characters" / "aboutme"
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "overlay-active-pets.json").write_text(json.dumps({
        "version": 2, "slots": [1],
    }), encoding="utf-8")
    _write_slot_profile(cfg, 1, "aboutme")
    v1 = _make_version(char_dir, "1.0.0-aboutme-640x360")
    v2 = _make_version(char_dir, "2.0.0-aboutme-640x360")
    (char_dir / "active.json").write_text(
        json.dumps({"use": v2.name}), encoding="utf-8")

    result = cp.uninstall_pack(v1, config_dir=cfg, wait_exit_s=0.0)

    assert result["exited_slots"] == []
    assert not v1.exists() and v2.is_dir()
    assert json.loads((char_dir / "active.json").read_text(encoding="utf-8")) \
        == {"use": v2.name}
    assert not cmd.command_path(cfg).exists()


def test_uninstall_rejects_directory_without_character_json(tmp_path):
    folder = tmp_path / "characters" / "aboutme" / "1.0.0-aboutme-640x360"
    folder.mkdir(parents=True)
    (folder / "payload.bin").write_bytes(b"keep")
    with pytest.raises(FileNotFoundError):
        cp.uninstall_pack(folder)
    assert folder.is_dir()
    assert (folder / "payload.bin").read_bytes() == b"keep"


# ------------------------------------------------------------------ 闭环：实际消费 CMD_EXIT_CHARACTER
def _make_overlay_shell(tmp_path):
    from PySide6.QtWidgets import QApplication
    from tests import test_overlay_collision_toggle as toggle

    if QApplication.instance() is None:
        QApplication([])
    shell, cfg = toggle._make_slot_shell(tmp_path)
    return shell, cfg, toggle


def test_overlay_consume_exit_character_exits_main_and_same_child_only(
        tmp_path):
    from pet import pet_profiles

    shell, _cfg, toggle = _make_overlay_shell(tmp_path)
    try:
        assert shell._sprite_character_id(shell.sprite) == "dsh1"
        shell.spawn_pet(character_id="dsh1", source_sprite=shell.sprite)
        shell.spawn_pet(character_id="aboutme")
        assert len(shell._spawned) == 2
        same_child = shell._spawned[0]
        other_child = shell._spawned[1]
        assert shell._sprite_character_id(same_child) == "dsh1"
        assert shell._sprite_character_id(other_child) == "aboutme"
        directory = shell._spawn_config_dir()

        assert cmd.write_command(
            directory, cmd.CMD_EXIT_CHARACTER, character="dsh1") is True
        shell._consume_settings_command()

        assert shell.sprite is None, "slot0 主宠必须一起退出"
        assert shell._spawned == [other_child], "同角色子宠退出，非同角色主宠保留"
        assert shell._sprite_for_slot("0-0") is None
        assert shell._sprite_character_id(other_child) == "aboutme"
        assert shell._active_slots() == [1]
        assert not cmd.command_path(directory).exists()
        assert pet_profiles.read_slot_profile(directory, 0).status == "ok"
        assert not pet_profiles.slot_profile_path(directory, "0-0").exists()
        assert pet_profiles.read_slot_profile(directory, 1).status == "ok"
    finally:
        toggle._teardown(shell)


def test_overlay_exit_character_matches_library_bound_character_id(tmp_path):
    shell, _cfg, toggle = _make_overlay_shell(tmp_path)
    try:
        shell.spawn_pet(character_id="aboutme")
        child = shell._spawned[-1]
        assert shell._sprite_character_id(child) == "aboutme"
        lib = shell._spawned_libs.get(child) or getattr(child, "library", None)
        assert lib is not None
        lib.character_id = "cat"  # 配置写 aboutme，实际素材库绑定 cat
        directory = shell._spawn_config_dir()

        assert cmd.write_command(
            directory, cmd.CMD_EXIT_CHARACTER, character="cat") is True
        shell._consume_settings_command()

        assert child not in shell._spawned, "素材库实际绑定角色命中时也必须退出"
        assert shell.sprite is not None, "dsh1 主宠不受 cat 指令影响"
    finally:
        toggle._teardown(shell)


def test_appshell_consume_exit_character_exits_all_matching_instances(tmp_path):
    from pet import app as app_mod
    from pet.config import Config

    base = tmp_path / "cfgbase"
    global_cfg = Config(base=base)
    global_cfg.dir.mkdir(parents=True, exist_ok=True)
    shell = app_mod.AppShell.__new__(app_mod.AppShell)
    shell._overlay_shell = None
    shell.config = global_cfg
    instances = []
    for index, character in enumerate(("dsh1", "dsh1", "aboutme")):
        cfg = Config(base=base, instance_id=f"slot-{index}")
        cfg.set("character", character)
        instances.append(app_mod.PetInstance(
            shell, cfg, enable_chat=False, slot_id=index))
    shell._instances = instances
    shell.instance = instances[0]
    calls = []
    shell._on_window_exit_requested = (
        lambda inst, defer_heavy_teardown=False:
        calls.append((inst, defer_heavy_teardown)))

    assert cmd.write_command(
        global_cfg.dir, cmd.CMD_EXIT_CHARACTER, character="dsh1") is True
    shell._consume_settings_command()

    assert calls == [(instances[0], True), (instances[1], True)]
    assert instances[2] not in [item[0] for item in calls]
    assert not cmd.command_path(global_cfg.dir).exists()


# ------------------------------------------------------------------ 闭环：id 漂移 / 存活主进程 / 离线态
@pytest.mark.parametrize("active_character", ["aboutme", "aboutme-legacy"])
def test_uninstall_matches_character_id_drift_between_dir_and_manifest(
        tmp_path, active_character):
    char_dir = tmp_path / "characters" / "aboutme"
    cfg = tmp_path / "config"
    cfg.mkdir()
    version = _make_version(
        char_dir, "1.0.0-aboutme-640x360", cid="aboutme-legacy")
    (char_dir / "active.json").write_text(
        json.dumps({"use": version.name}), encoding="utf-8")
    (cfg / "overlay-active-pets.json").write_text(json.dumps({
        "version": 2, "slots": [1],
    }), encoding="utf-8")
    _write_slot_profile(cfg, 1, active_character)

    result = cp.uninstall_pack(version, config_dir=cfg, wait_exit_s=0.0)

    assert result["id"] == "aboutme-legacy"
    assert not version.exists()
    claimed = cmd.claim_command(cfg)
    assert claimed is not None
    assert claimed["command"] == cmd.CMD_EXIT_CHARACTER
    assert claimed["character"] == active_character


def test_uninstall_aborts_when_main_alive_and_character_slots_not_cleared(
        tmp_path, monkeypatch):
    char_dir = tmp_path / "characters" / "aboutme"
    cfg = tmp_path / "config"
    cfg.mkdir()
    version = _make_version(char_dir, "1.0.0-aboutme-640x360")
    (char_dir / "active.json").write_text(
        json.dumps({"use": version.name}), encoding="utf-8")
    (cfg / "overlay-active-pets.json").write_text(json.dumps({
        "version": 2, "slots": [1],
    }), encoding="utf-8")
    _write_slot_profile(cfg, 1, "aboutme")
    monkeypatch.setattr(cp, "_is_main_pet_running", lambda _config_dir: True)

    with pytest.raises(RuntimeError, match="未能在限定时间内退出该角色"):
        cp.uninstall_pack(version, config_dir=cfg, wait_exit_s=0.05)

    assert version.is_dir(), "中止卸载必须保留角色目录（绝不先删目录留活宠）"
    assert (version / "character.json").is_file()
    assert (char_dir / "active.json").is_file()


def test_uninstall_aborts_when_write_command_fails_with_main_alive(
        tmp_path, monkeypatch):
    char_dir = tmp_path / "characters" / "aboutme"
    cfg = tmp_path / "config"
    cfg.mkdir()
    version = _make_version(char_dir, "1.0.0-aboutme-640x360")
    (char_dir / "active.json").write_text(
        json.dumps({"use": version.name}), encoding="utf-8")
    (cfg / "overlay-active-pets.json").write_text(json.dumps({
        "version": 2, "slots": [1],
    }), encoding="utf-8")
    _write_slot_profile(cfg, 1, "aboutme")
    monkeypatch.setattr(cp, "_is_main_pet_running", lambda _config_dir: True)
    monkeypatch.setattr(cmd, "write_command", lambda *a, **k: False)

    with pytest.raises(RuntimeError, match="无法通知运行中的桌宠退出该角色"):
        cp.uninstall_pack(version, config_dir=cfg, wait_exit_s=0.0)

    assert version.is_dir(), "通知失败且主进程存活时绝不删除角色目录"
    assert (char_dir / "active.json").is_file()


@pytest.mark.parametrize("write_ok", [True, False])
def test_uninstall_offline_allows_delete_with_active_slots(
        tmp_path, monkeypatch, write_ok):
    char_dir = tmp_path / "characters" / "aboutme"
    cfg = tmp_path / "config"
    cfg.mkdir()
    version = _make_version(char_dir, "1.0.0-aboutme-640x360")
    (char_dir / "active.json").write_text(
        json.dumps({"use": version.name}), encoding="utf-8")
    (cfg / "overlay-active-pets.json").write_text(json.dumps({
        "version": 2, "slots": [1],
    }), encoding="utf-8")
    _write_slot_profile(cfg, 1, "aboutme")
    monkeypatch.setattr(cp, "_is_main_pet_running", lambda _config_dir: False)
    if not write_ok:
        monkeypatch.setattr(cmd, "write_command", lambda *a, **k: False)

    result = cp.uninstall_pack(version, config_dir=cfg, wait_exit_s=0.0)

    assert not version.exists(), "离线态允许正常删除目录"
    assert result["exited_slots"] == []
