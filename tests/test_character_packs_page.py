# -*- coding: utf-8 -*-
"""「角色与素材」页（`pet/character_packs_page.py`）的回归测试。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from pet import character_packs_page as page


def _write_pack(root: Path, cid: str, folder: str, *, clips=3, broken=False,
                origin=None, materialize=False, parts=None,
                categories=None, source=None) -> Path:
    d = root / cid / folder
    d.mkdir(parents=True)
    if broken:
        (d / "character.json").write_text("{ not json", encoding="utf-8")
        return d
    if categories is not None:
        specs = [(f"c{i}", str(cat), f"anim/{cat}/c{i}")
                 for i, cat in enumerate(categories)]
    else:
        specs = [(f"c{i}", "idle", f"anim/idle/c{i}") for i in range(clips)]
    doc = {
        "schema": 1, "id": cid, "name": "大肥鱼", "canvas": [640, 360], "fps": 24.0,
        "pipeline": "unblend-white-v6", "format": "lossless-frame-v1",
        "parts": list(parts or ["core"]),
        "clips": [{"name": name, "category": category, "dir": rel,
                   "frames": 4, "key_every": 12, "part": "core",
                   "content_sha": "a" * 64, "bytes": 1000}
                  for name, category, rel in specs],
    }
    if origin:
        doc["origin"] = origin
    if source:
        doc["source"] = source
    (d / "character.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    if materialize:
        for clip in doc["clips"]:
            (d / clip["dir"]).mkdir(parents=True, exist_ok=True)
    return d


def _make_pack(cid="dsh1", name="大肥鱼", version="2.0.0", *, variant="base",
               parts=None, canvas=(640, 360)):
    from pet import pack_download as pd
    pack_parts = tuple(parts or (
        pd.Part(name="core", urls=("https://cdn.jsdelivr.net/x",),
                bytes=1024, sha256="a" * 64),
    ))
    return pd.Pack(
        id=cid, name=name, variant=variant, version=version, canvas=canvas,
        pipeline="unblend-white-v6", format="lossless-frame-v1",
        app_min="0", parts=pack_parts,
    )


def _wait_until(app, predicate, timeout=5.0):
    import time

    from PySide6.QtCore import QEventLoop

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 50)
        if predicate():
            return True
        time.sleep(0.01)
    app.processEvents()
    return bool(predicate())


def _sections(widget):
    layout = widget.layout()
    out = []
    for index in range(layout.count()):
        item = layout.itemAt(index).widget()
        if isinstance(item, page.SettingsSection):
            out.append(item)
    return out


def _section_title(section) -> str:
    from PySide6.QtWidgets import QLabel

    label = section.findChild(QLabel, "sectionTitle")
    return label.text() if label is not None else ""


def _loaded_page(tmp_path, monkeypatch, qapp, entries=(), *, fail=False):
    monkeypatch.setenv("PET_PACK_DIR", str(tmp_path))
    monkeypatch.setattr(page._RegistryLoader, "start", lambda self: None)
    widget = page.build_content(None)
    controller = widget._packs_page
    if fail:
        controller._on_registry_failed("offline")
    else:
        controller._on_registry_loaded(list(entries))
    qapp.processEvents()
    return widget, controller


def test_installed_packs_empty(tmp_path):
    assert page.installed_packs(tmp_path) == []


def test_installed_packs_reads_summary(tmp_path):
    _write_pack(tmp_path, "dsh1", "2.0.0-base-640x360", clips=3)
    rows = page.installed_packs(tmp_path)
    assert len(rows) == 1
    r = rows[0]
    assert r["id"] == "dsh1"
    assert r["name"] == "大肥鱼"
    assert r["canvas"] == [640, 360]
    assert r["clips"] == 3
    assert r["parts"] == {"core": 3}
    assert r["bytes"] == 3000


def test_installed_packs_skips_broken_index(tmp_path):
    _write_pack(tmp_path, "dsh1", "1.0.0-base-640x360", broken=True)
    _write_pack(tmp_path, "other", "1.0.0-base-640x360", clips=2)
    rows = page.installed_packs(tmp_path)
    assert [r["id"] for r in rows] == ["other"], "坏包只跳过自己，不掀翻列表"


def test_installed_packs_sorts_by_id_then_folder(tmp_path):
    _write_pack(tmp_path, "b", "2.0.0-base-640x360")
    _write_pack(tmp_path, "a", "3.0.0-base-640x360")
    _write_pack(tmp_path, "a", "1.0.0-base-640x360")
    assert [(r["id"], r["folder"]) for r in page.installed_packs(tmp_path)] == [
        ("a", "1.0.0-base-640x360"), ("a", "3.0.0-base-640x360"),
        ("b", "2.0.0-base-640x360")]


def test_characters_root_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("PET_PACK_DIR", str(tmp_path))
    assert page.characters_root() == tmp_path


@pytest.fixture()
def qapp():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    return app


def test_build_content_without_registry_shows_hint(tmp_path, monkeypatch, qapp):
    """默认清单地址始终存在（jsdelivr 镜像组），页面先显示后台拉取占位，不许空白。"""
    monkeypatch.setenv("PET_PACK_DIR", str(tmp_path))
    monkeypatch.delenv("PET_PACK_REGISTRY", raising=False)
    _write_pack(tmp_path, "dsh1", "2.0.0-base-640x360")
    from PySide6.QtWidgets import QLabel

    w = page.build_content(None)
    try:
        texts = [lb.text() for lb in w.findChildren(QLabel)]
        # 文案按用户视角写（不含 JSON/环境变量名这类实现术语，见设置页文案检查）
        assert any("正在拉取角色包列表" in t for t in texts), texts[:10]
    finally:
        w.deleteLater()
        qapp.processEvents()


def test_registry_fetch_is_size_capped(monkeypatch):
    """注册表拉取必须有体积上限（终审 B12：无上限 read 会被坏源拖死）。"""
    import io

    from pet import character_packs_page as page
    from pet import pack_download as pd

    ok_url = "https://cdn.jsdelivr.net/gh/x/y@main/packs-index.json"

    class _Resp:
        def __init__(self, body):
            self._body = body

        def read(self, n=None):
            return self._body if n is None else self._body[:n]

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    big = b"{" + b"0" * (page.MAX_REGISTRY_BYTES + 10)
    monkeypatch.setattr(pd, "trusted_urlopen", lambda *a, **k: _Resp(big))
    try:
        page._fetch_registry_text(ok_url)
    except ValueError as exc:
        assert "上限" in str(exc)
    else:
        raise AssertionError("超限的注册表必须被拒")

    monkeypatch.setattr(pd, "trusted_urlopen", lambda *a, **k: _Resp(b'{"schema": 1, "packs": []}'))
    assert page._fetch_registry_text(ok_url).startswith("{")


def test_registry_fetch_rejects_untrusted_url():
    """清单是整个信任链的根：非 https / 非白名单主机的地址不许 urlopen（终审）。"""
    from pet import character_packs_page as page

    for bad in ("https://example.invalid/reg.json", "http://cdn.jsdelivr.net/x"):
        try:
            page._fetch_registry_text(bad)
        except ValueError as exc:
            assert "白名单" in str(exc)
        else:
            raise AssertionError(f"不可信地址必须被拒: {bad}")


def test_build_content_never_blocks_gui_on_registry(monkeypatch):
    """构造设置页不许同步联网（终审 B12）：慢源只能影响"可下载"区块。"""
    import time

    from pet import character_packs_page as page

    monkeypatch.setenv(page.ENV_REGISTRY, "https://example.invalid/reg.json")

    def slow(url):
        time.sleep(1.5)
        return []

    monkeypatch.setattr(page, "_registry_parts", slow)
    started = time.perf_counter()
    widget = page.build_content(None)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.5, f"构造时被网络阻塞了 {elapsed:.2f}s"
    widget.deleteLater()


def test_use_pack_activates_restart_scoped(tmp_path, monkeypatch):
    """「使用这套」= 写 active.json（重启后生效，无跨进程通知）；core 不闭环的版本被拒。"""
    from pet import character_pack as cp
    from pet import character_packs_page as page

    chars = tmp_path / "chars"
    good = chars / "dsh1" / "1.0.0-base-640x360"
    # core 闭包五类各一段（激活闸门要求必需动作闭包）
    clips = []
    for name, cat in (("待机", "idle"), ("走路", "move"), ("转身", "turn"),
                      ("点击", "click"), ("拖拽", "drag")):
        d = good / "anim" / cat / name
        d.mkdir(parents=True)
        (d / "f_0001.webp").write_bytes(b"x")
        (d / "meta.json").write_text(
            __import__('json').dumps({'fps': 24.0, 'frames': 1, 'content_sha': 'a' * 64,
                                      'encoder': __import__('pet.frameseq_provision', fromlist=['x']).ENCODER_DESC}),
            encoding="utf-8")
        clips.append({"name": name, "category": cat, "dir": f"anim/{cat}/{name}",
                      "frames": 1, "key_every": 12, "part": "core",
                      "content_sha": "a" * 64, "bytes": 1})
    (good / "character.json").write_text(json.dumps({
        "schema": 1, "id": "dsh1", "name": "大肥鱼", "canvas": [640, 360],
        "fps": 24.0, "pipeline": "unblend-white-v6", "format": "lossless-frame-v1",
        "parts": ["core"], "clips": clips}, ensure_ascii=False), encoding="utf-8")

    assert page.use_pack(good) is True, "完整包应可激活"
    assert (good.parent / "active.json").is_file(), "指针必须写出来"

    bad = chars / "dsh1" / "2.0.0-base-640x360"
    bd = bad / "anim" / "random" / "新段"
    bd.mkdir(parents=True)
    (bd / "f_0001.webp").write_bytes(b"x")
    (bd / "meta.json").write_text('{"fps": 24.0, "frames": 1}', encoding="utf-8")
    (bad / "character.json").write_text(json.dumps({
        "schema": 1, "id": "dsh1", "name": "大肥鱼", "canvas": [640, 360],
        "fps": 24.0, "pipeline": "unblend-white-v6", "format": "lossless-frame-v1",
        "parts": ["extra"],
        "clips": [{"name": "新段", "category": "random", "dir": "anim/random/新段",
                   "frames": 1, "key_every": 12, "part": "extra",
                   "content_sha": "e" * 64, "bytes": 1}]}, ensure_ascii=False), encoding="utf-8")
    assert page.use_pack(bad) is False, "只装 extra 的版本不许被激活"


def test_installed_packs_marks_active_one(tmp_path):
    """列表要能指出"当前使用"的那套——由 active.json 指针决定，不是版本号。"""
    import json as _json

    from pet import character_pack as cp
    from pet import character_packs_page as page

    root = tmp_path / "characters"
    for ver, name in (("1.0.0-base-640x360", "旧"), ("2.0.0-base-640x360", "新")):
        # core 闭包五类各一段（激活闸门要求必需动作闭包）
        clips = []
        for cname, cat in (("待机", "idle"), ("走路", "move"), ("转身", "turn"),
                           ("点击", "click"), ("拖拽", "drag")):
            d = root / "dsh1" / ver / "anim" / cat / cname
            d.mkdir(parents=True)
            (d / "f_0001.webp").write_bytes(b"x")
            (d / "meta.json").write_text(_json.dumps(
                {"fps": 24.0, "frames": 1, "content_sha": "a" * 64,
                 "encoder": __import__('pet.frameseq_provision', fromlist=['x']).ENCODER_DESC}),
                encoding="utf-8")
            clips.append({"name": cname, "category": cat, "dir": f"anim/{cat}/{cname}",
                          "frames": 1, "key_every": 12, "part": "core",
                          "content_sha": "a" * 64, "bytes": 1})
        (root / "dsh1" / ver / "character.json").write_text(_json.dumps({
            "schema": 1, "id": "dsh1", "name": name, "canvas": [640, 360],
            "fps": 24.0, "pipeline": "unblend-white-v6",
            "format": "lossless-frame-v1", "parts": ["core"],
            "clips": clips}), encoding="utf-8")

    rows = page.installed_packs(root)
    assert all(r["active"] is False for r in rows), "没有指针时谁都不是活动包"
    assert cp.set_active(root / "dsh1" / "1.0.0-base-640x360") is True
    rows = page.installed_packs(root)
    active = [r["folder"] for r in rows if r["active"]]
    assert active == ["1.0.0-base-640x360"], "活动包应是指针指向的旧版本，不是最高版"


def test_registry_loaded_builds_merged_cards_and_offline_fallback(
        tmp_path, monkeypatch, qapp):
    """清单拉取成功后铺出合并卡，离线降级保留本地官方卡与提示。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    from pet.settings_widgets import CollapsibleGroup

    pack = _make_pack("dsh1", "大肥鱼", "2.0.0")
    widget, controller = _loaded_page(
        tmp_path, monkeypatch, qapp, [(pack, pack.parts[0])])
    try:
        texts = [lb.text() for lb in widget.findChildren(QLabel)]
        assert any("dsh1" in t and "标清" in t and "2.0.0" in t for t in texts), texts[:8]
        groups = widget.findChildren(CollapsibleGroup)
        assert any(g.toggle.text().startswith("分件明细") for g in groups), [
            g.toggle.text() for g in groups]
        buttons = [b.text() for b in widget.findChildren(QPushButton)]
        assert "一键下载全部" in buttons, buttons[:8]
        controller._on_registry_failed("boom")
        qapp.processEvents()
        texts = [lb.text() for lb in widget.findChildren(QLabel)]
        assert any("暂时拉不到在线清单" in t for t in texts), texts[:8]
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_installed_part_names_requires_clips_on_disk(tmp_path):
    """索引 parts 还在、素材目录被删 → 按未安装处理（重下入口不许被封死，六轮）。"""
    import json as _json

    from pet import character_packs_page as page

    target = tmp_path / "pack"
    d = target / "anim" / "idle" / "c"
    d.mkdir(parents=True)
    (target / "character.json").write_text(_json.dumps({
        "schema": 1, "id": "dsh1", "canvas": [640, 360], "fps": 24.0,
        "pipeline": "unblend-white-v6", "format": "lossless-frame-v1",
        "parts": ["core"],
        "clips": [{"name": "c", "category": "idle", "dir": "anim/idle/c",
                   "frames": 1, "part": "core", "content_sha": "a" * 64}]}),
        encoding="utf-8")
    assert page._installed_part_names(target) == {"core"}
    import shutil
    shutil.rmtree(d)
    assert page._installed_part_names(target) == set(), "缺素材不许再显示已安装"


def test_parse_part_filename():
    from pet.character_packs_page import _parse_part_filename
    from pathlib import Path as _P

    assert _parse_part_filename(_P("dsh1-2.0.0-base-640x360.extra3.zip")) == \
        ("dsh1", "2.0.0-base-640x360")
    assert _parse_part_filename(_P("dsh1-3.1.0-winter-1280x720.core.zip")) == \
        ("dsh1", "3.1.0-winter-1280x720")
    for bad in ("random.zip", "dsh1.zip", "a-b-c.zip.part",
                "dsh1-2.0.0-base-640x360.extra3.zip.bak"):
        assert _parse_part_filename(_P(bad)) is None, bad


def test_registry_falls_through_on_structurally_invalid_json(monkeypatch):
    """第一个源返回合法 JSON 但清单结构不合法 → 必须继续试下一个源（P2）。"""
    from pet import character_packs_page as page

    calls = []

    def fake_fetch(url):
        calls.append(url)
        if "bad" in url:
            return '{"schema": 99, "packs": []}'          # 合法 JSON，结构不合法
        return json.dumps({"schema": 1, "packs": [{
            "id": "dsh1", "variant": "base", "version": "2.0.0",
            "canvas": [640, 360], "pipeline": "unblend-white-v6",
            "format": "lossless-frame-v1",
            "parts": [{"name": "core", "urls": ["https://cdn.jsdelivr.net/x"],
                       "bytes": 10, "sha256": "a" * 64}]}]})

    monkeypatch.setattr(page, "_fetch_registry_text", fake_fetch)
    out = page._registry_parts(["https://cdn.jsdelivr.net/bad",
                                "https://cdn.jsdelivr.net/good"])
    assert len(out) == 1, "好源必须被用到"
    assert len(calls) == 2, "结构不合法不许就此放弃镜像组"


def test_default_registry_points_to_hunmer_aboutme_pets():
    urls = page.registry_urls()
    assert urls
    assert all("hunmer/aboutme-pets" in u and u.endswith("/pets.json") for u in urls)


def test_registry_parts_parses_aboutme_pets_json(monkeypatch):
    from pet import aboutme_download as aboutme

    payload = json.dumps({
        "schemaVersion": 1,
        "pets": [{
            "id": "claude-pet",
            "name": "Claude 动作包",
            "manifest": "pets/claude/manifest.json",
            "actions": "pets/claude/actions.json",
        }],
    })
    monkeypatch.setattr(page, "_fetch_registry_text", lambda _url: payload)
    out = page._registry_parts(["https://cdn.jsdelivr.net/gh/hunmer/aboutme-pets@main/pets.json"])
    assert len(out) == 2
    (pack0, part0), (pack1, part1) = out
    assert pack0.id == "claude" and pack0.variant == "aboutme"
    assert pack0.folder_name() == "1.0.0-aboutme-640x360"
    assert part0.name == "core" and part1.name == "extra1"
    assert aboutme.is_aboutme_part(part0) and aboutme.is_aboutme_part(part1)
    assert any("raw.githubusercontent.com/hunmer/aboutme-pets/main/pets/claude/manifest.json" in u for u in part0.urls)


# ------------------------------------------------------------------ 两栏合并界面
def test_two_sections_are_direct_children_and_single_merged_card(
        tmp_path, monkeypatch, qapp):
    """第一栏与第二栏都是 layout 直接子块；官方角色只渲染一张卡，不再重复。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    from pet import pack_download as pd

    _write_pack(tmp_path, "dsh1", "2.0.0-base-640x360", materialize=True)
    pack = _make_pack("dsh1", "大肥鱼", "2.0.0", parts=(
        pd.Part("core", ("https://cdn.jsdelivr.net/x",), 1024, "a" * 64),
        pd.Part("extra1", ("https://cdn.jsdelivr.net/y",), 2048, "b" * 64),
    ))
    widget, _controller = _loaded_page(
        tmp_path, monkeypatch, qapp, [(pack, part) for part in pack.parts])
    try:
        layout = widget.layout()
        sections = _sections(widget)
        assert [_section_title(s) for s in sections] == [
            "角色包（在线与已安装）", "本地导入的角色包"]
        for section in sections:
            index = layout.indexOf(section)
            assert index >= 0 and layout.itemAt(index).widget() is section, (
                "外壳必须是 layout 的直接子块")
        online = sections[0]
        cards = [c for c in online.findChildren(page._PackCard)
                 if any("dsh1" in lb.text()
                        for lb in c.findChildren(QLabel, "settingLabel"))]
        assert len(cards) == 1, "官方角色（在线+已安装）只允许渲染 1 张卡"
        texts = [lb.text() for lb in widget.findChildren(QLabel)]
        assert "已安装的角色包" not in texts and "可下载" not in texts
        # 部分安装（core 已装、extra1 未装）：补齐剩余分件 + 使用这套 + 卸载清理
        buttons = [b.text() for b in cards[0].findChildren(QPushButton)]
        assert "补齐剩余分件" in buttons, buttons
        assert "使用这套" in buttons and "卸载清理" in buttons
        assert any("已装 1/2 个分件" in t for t in texts), texts[:12]
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_full_installed_card_hides_download_all_button(tmp_path, monkeypatch, qapp):
    """完整安装后不再显示无意义的「一键下载全部」，只留使用/卸载与明细。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    _write_pack(tmp_path, "dsh1", "2.0.0-base-640x360", materialize=True)
    pack = _make_pack("dsh1", "大肥鱼", "2.0.0")
    widget, _controller = _loaded_page(
        tmp_path, monkeypatch, qapp, [(pack, pack.parts[0])])
    try:
        card = next(c for c in widget.findChildren(page._PackCard)
                    if any("dsh1" in lb.text()
                           for lb in c.findChildren(QLabel, "settingLabel")))
        buttons = [b.text() for b in card.findChildren(QPushButton)]
        assert "一键下载全部" not in buttons
        assert "补齐剩余分件" not in buttons
        assert "卸载清理" in buttons
        assert any("3 段动画 · 约" in lb.text() for lb in card.findChildren(QLabel))
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_pack_display_title_always_shows_material_id(monkeypatch):
    """标题始终带素材 ID（dsh1/gemini/claude/dsh），角色名不同则附在前面。"""
    from pet import catalog

    names = {"dsh1": "大肥鱼", "gemini": "gemini", "claude": "Claude",
             "dsh": "", "aboutme": "aboutme"}
    monkeypatch.setattr(catalog, "character_display_name",
                        lambda cid: names.get(cid, cid))
    assert page._pack_display_title("dsh1", "大肥鱼", "标清", "2.0.0") == \
        "大肥鱼 (dsh1) · 标清 2.0.0"
    assert page._pack_display_title("gemini", "Gemini", "标清", "1.0.0") == \
        "gemini · 标清 1.0.0"
    assert page._pack_display_title(
        "claude", "Claude 动作包", "标清", "1.0.0", " · aboutme"
    ) == "Claude 动作包 (claude) · 标清 1.0.0 · aboutme"
    assert page._pack_display_title("dsh", "dsh", "标清", "1.0.0") == \
        "dsh · 标清 1.0.0"
    assert page._pack_display_title("aboutme", "猫", "标清", "1.0.0") == \
        "猫 (aboutme) · 标清 1.0.0"


def test_uninstalled_card_fills_remote_preview_async(
        tmp_path, monkeypatch, qapp):
    """未安装角色（如 dsh）也显示预览图：异步拉远程、主线程缩放回填卡片。"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QLabel

    monkeypatch.setenv("PET_PACK_DIR", str(tmp_path / "chars"))
    monkeypatch.setattr(page._RegistryLoader, "start", lambda self: None)
    png = tmp_path / "preview.png"
    source = QPixmap(192, 108)
    source.fill(Qt.GlobalColor.blue)
    assert source.save(str(png), "PNG")
    import threading

    calls = []
    release_preview = threading.Event()

    def fake_preview(pack, cache_dir=None, timeout=15.0):
        calls.append((pack.id, cache_dir))
        release_preview.wait(timeout=5.0)
        return png

    monkeypatch.setattr(page.aboutme, "fetch_remote_preview", fake_preview)
    pack = _make_pack("dsh", "dsh", "1.0.0")
    widget = page.build_content(None)
    try:
        controller = widget._packs_page
        controller._on_registry_loaded([(pack, pack.parts[0])])
        qapp.processEvents()
        card = next(c for c in widget.findChildren(page._PackCard)
                    if any("dsh" in lb.text()
                           for lb in c.findChildren(QLabel, "settingLabel")))
        assert not card.has_preview()
        release_preview.set()
        assert _wait_until(qapp, card.has_preview), "远程预览图未回填"
        assert calls == [("dsh", None)]
        size = card._preview_label.pixmap().size()
        assert size.width() <= 96 and size.height() <= 54
        # 卡片销毁后迟到的预览图不许崩
        card.set_preview(None)
        controller._on_remote_preview("dsh|1.0.0-base-640x360", str(png))
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_official_installed_and_local_imports_land_in_separate_sections(
        tmp_path, monkeypatch, qapp):
    """官方在线包（非 local）归第一栏；本地导入包独立归第二栏，卡片格式一致。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    from pet import pack_download as pd

    _write_pack(tmp_path, "aboutme", "1.0.0-aboutme-640x360", materialize=True)
    _write_pack(tmp_path, "mycat", "1.0.0-custom-640x360",
                materialize=True, origin="local")
    official = _make_pack("aboutme", "AboutMe", "1.0.0", variant="aboutme", parts=(
        pd.Part("core", ("https://cdn.jsdelivr.net/x",), 1024, "a" * 64),
        pd.Part("extra1", ("https://cdn.jsdelivr.net/y",), 2048, "b" * 64),
    ))
    other = _make_pack("gemini", "Gemini", "1.0.0")
    widget, _controller = _loaded_page(
        tmp_path, monkeypatch, qapp,
        [(official, part) for part in official.parts] + [(other, other.parts[0])])
    try:
        sections = _sections(widget)

        def titles(section):
            return "\n".join(
                lb.text() for card in section.findChildren(page._PackCard)
                for lb in card.findChildren(QLabel, "settingLabel"))

        online_titles = titles(sections[0])
        local_titles = titles(sections[1])
        assert "aboutme" in online_titles and "gemini" in online_titles
        assert "mycat" not in online_titles
        assert "mycat" in local_titles
        assert "aboutme" not in local_titles and "gemini" not in local_titles
        local_card = sections[1].findChildren(page._PackCard)[0]
        buttons = [b.text() for b in local_card.findChildren(QPushButton)]
        assert "使用这套" in buttons and "卸载清理" in buttons
        assert not any("下载" in text for text in buttons)
        uninstall = local_card.findChild(QPushButton, "uninstallPackButton")
        assert uninstall is not None
        assert uninstall.accessibleName() == "卸载清理 mycat 角色包"
        assert any("3 段动画 · 约" in lb.text()
                   for lb in local_card.findChildren(QLabel))
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_offline_fallback_keeps_installed_official_cards_in_first_section(
        tmp_path, monkeypatch, qapp):
    """离线降级：第一栏顶部轻提示，仍显示本地已安装官方卡（使用/卸载保留）。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    _write_pack(tmp_path, "dsh1", "2.0.0-base-640x360", materialize=True)
    _write_pack(tmp_path, "mycat", "1.0.0-custom-640x360",
                materialize=True, origin="local")
    widget, _controller = _loaded_page(tmp_path, monkeypatch, qapp, fail=True)
    try:
        sections = _sections(widget)
        texts = [lb.text() for lb in sections[0].findChildren(QLabel)]
        assert any("暂时拉不到在线清单" in t for t in texts)
        assert any("以下仅显示本地已安装的角色包；网络恢复后可下载更多角色。" in t
                   for t in texts)
        cards = sections[0].findChildren(page._PackCard)
        assert len(cards) == 1
        title = cards[0].findChild(QLabel, "settingLabel").text()
        assert "dsh1" in title
        buttons = [b.text() for b in cards[0].findChildren(QPushButton)]
        assert "使用这套" in buttons and "卸载清理" in buttons
        local_titles = "\n".join(
            lb.text() for card in sections[1].findChildren(page._PackCard)
            for lb in card.findChildren(QLabel, "settingLabel"))
        assert "mycat" in local_titles
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_local_installer_rejects_official_impersonation_without_disk_write(
        tmp_path, monkeypatch, qapp):
    """冒用官方目录的本地 zip：直接显示拒绝原因，绝不调用安装落盘。"""
    from PySide6.QtWidgets import QFileDialog

    from pet import pack_download as pd

    archive = tmp_path / "aboutme-1.0.0-aboutme-640x360.core.zip"
    archive.write_bytes(b"zip")
    monkeypatch.setattr(
        QFileDialog, "getOpenFileName",
        staticmethod(lambda *a, **k: (str(archive), "zip")))
    reason = "文件 SHA-256 校验与官方分件不符，拒绝覆盖官方目录"
    monkeypatch.setattr(pd, "validate_local_import_against_registry",
                        lambda *a, **k: ("rejected", reason))
    install_calls = []
    monkeypatch.setattr(pd, "install_part",
                        lambda *a, **k: install_calls.append((a, k)) or {"clips": 0})
    done = []
    installer = page._LocalInstaller(registry_packs=[])
    installer.done.connect(lambda text, ok: done.append((text, ok)))
    try:
        installer.button().click()
        assert _wait_until(
            qapp, lambda: bool(done) and installer.status().text() == reason)
        assert installer.status().text() == reason
        assert done[-1][1] is False
        assert install_calls == []
        assert installer.button().isEnabled()
    finally:
        installer.deleteLater()
        qapp.processEvents()


def test_local_installer_routes_official_and_custom_origins(
        tmp_path, monkeypatch, qapp):
    """校验通过后：官方一致包 origin=official，其余 origin=local，并触发刷新。"""
    from PySide6.QtWidgets import QFileDialog

    from pet import pack_download as pd

    monkeypatch.setenv("PET_PACK_DIR", str(tmp_path / "chars"))
    statuses = iter([("official", None), ("local", None)])
    monkeypatch.setattr(pd, "validate_local_import_against_registry",
                        lambda *a, **k: next(statuses))
    install_calls = []

    def fake_install(archive, target, *, verify=True, origin=None):
        install_calls.append((Path(target), origin))
        return {"clips": 1}

    monkeypatch.setattr(pd, "install_part", fake_install)
    refreshed = []
    installer = page._LocalInstaller(
        on_installed=lambda: refreshed.append("installed"),
        on_changed=lambda: refreshed.append("changed"),
        registry_packs=[])
    try:
        for archive_name in (
                "aboutme-1.0.0-aboutme-640x360.core.zip",
                "aboutme-1.0.0-custom-640x360.core.zip"):
            archive = tmp_path / archive_name
            archive.write_bytes(b"zip")
            monkeypatch.setattr(
                QFileDialog, "getOpenFileName",
                staticmethod(lambda *a, _p=archive, **k: (str(_p), "zip")))
            done = []
            installer.done.connect(lambda text, ok, d=done: d.append((text, ok)))
            installer.button().click()
            assert _wait_until(
                qapp, lambda: bool(done) and installer.button().isEnabled())
            qapp.processEvents()
        assert [origin for _target, origin in install_calls] == ["official", "local"]
        assert install_calls[0][0] == \
            tmp_path / "chars" / "aboutme" / "1.0.0-aboutme-640x360"
        assert install_calls[1][0] == \
            tmp_path / "chars" / "aboutme" / "1.0.0-custom-640x360"
        assert "installed" in refreshed and "changed" in refreshed
    finally:
        installer.deleteLater()
        qapp.processEvents()


def test_uninstall_confirm_mentions_summoned_and_refreshes_to_uninstalled(
        tmp_path, monkeypatch, qapp):
    """已召唤时确认框说明会自动退出；确认后后台卸载，第一栏退回未安装。"""
    import shutil
    from types import SimpleNamespace

    from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton

    from pet import character_pack as cp

    _write_pack(tmp_path, "dsh1", "2.0.0-base-640x360", materialize=True)
    pack = _make_pack("dsh1", "大肥鱼", "2.0.0")
    monkeypatch.setenv("PET_PACK_DIR", str(tmp_path))
    monkeypatch.setattr(page._RegistryLoader, "start", lambda self: None)
    config_dir = tmp_path / "cfg"
    config_dir.mkdir()
    dialog = SimpleNamespace(
        config=SimpleNamespace(path=str(config_dir / "config.json")))
    widget = page.build_content(dialog)
    try:
        controller = widget._packs_page
        controller._on_registry_loaded([(pack, pack.parts[0])])
        qapp.processEvents()
        monkeypatch.setattr(cp, "summoned_slots_for_character",
                            lambda config_dir, cid: [0])
        asked = []

        def fake_question(parent, title, text, *args, **kwargs):
            asked.append(text)
            return QMessageBox.StandardButton.Yes

        monkeypatch.setattr(QMessageBox, "question", staticmethod(fake_question))
        uninstalled = []

        def fake_uninstall(version_dir, *, config_dir=None, wait_exit_s=1.5):
            uninstalled.append((Path(version_dir), config_dir))
            shutil.rmtree(Path(version_dir), ignore_errors=True)
            return {"id": "dsh1", "folder": "2.0.0-base-640x360",
                    "freed_bytes": 1, "exited_slots": [0]}

        monkeypatch.setattr(cp, "uninstall_pack", fake_uninstall)
        card = _sections(widget)[0].findChildren(page._PackCard)[0]
        button = card.findChild(QPushButton, "uninstallPackButton")
        assert button is not None
        assert button.accessibleName() == "卸载清理 dsh1 角色包"
        button.click()
        assert asked, "必须先弹二次确认"
        assert "该角色已召唤，卸载将自动退出该角色" in asked[0]
        assert "自定义的自言自语配置将会保留，重新下载或导入后自动恢复" in asked[0]
        assert "约" in asked[0] and ("MB" in asked[0] or "KB" in asked[0])
        assert _wait_until(
            qapp,
            lambda: any("未安装" in lb.text()
                        for lb in _sections(widget)[0].findChildren(QLabel)))
        assert uninstalled
        assert uninstalled[0][0] == tmp_path / "dsh1" / "2.0.0-base-640x360"
        assert uninstalled[0][1] == config_dir
        buttons = [b.text() for b in _sections(widget)[0].findChildren(QPushButton)]
        assert "一键下载全部" in buttons
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_uninstall_non_summoned_wording_and_local_card_removed(
        tmp_path, monkeypatch, qapp):
    """无召唤时提示只保留体积与配置说明；本地包卸载后第二栏移除卡片并回落空态。"""
    import shutil

    from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton

    from pet import character_pack as cp

    _write_pack(tmp_path, "mycat", "1.0.0-custom-640x360",
                materialize=True, origin="local")
    widget, controller = _loaded_page(tmp_path, monkeypatch, qapp)
    try:
        monkeypatch.setattr(cp, "summoned_slots_for_character", lambda *a: [])
        asked = []

        def fake_question(parent, title, text, *args, **kwargs):
            asked.append(text)
            return QMessageBox.StandardButton.Yes

        monkeypatch.setattr(QMessageBox, "question", staticmethod(fake_question))

        def fake_uninstall(version_dir, *, config_dir=None, wait_exit_s=1.5):
            shutil.rmtree(Path(version_dir), ignore_errors=True)
            return {"id": "mycat"}

        monkeypatch.setattr(cp, "uninstall_pack", fake_uninstall)
        card = _sections(widget)[1].findChildren(page._PackCard)[0]
        card.findChild(QPushButton, "uninstallPackButton").click()
        assert asked and "该角色已召唤" not in asked[0]
        assert "自定义的自言自语配置将会保留" in asked[0]
        assert _wait_until(
            qapp,
            lambda: not _sections(widget)[1].findChildren(page._PackCard))
        assert any("暂无本地导入的角色包" in lb.text()
                   for lb in _sections(widget)[1].findChildren(QLabel))
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_uninstall_failure_restores_button_and_shows_friendly_error(
        tmp_path, monkeypatch, qapp):
    """卸载失败：按钮恢复可点，卡片状态行给出人话错误。"""
    from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton

    from pet import character_pack as cp

    _write_pack(tmp_path, "dsh1", "2.0.0-base-640x360", materialize=True)
    pack = _make_pack("dsh1", "大肥鱼", "2.0.0")
    widget, controller = _loaded_page(
        tmp_path, monkeypatch, qapp, [(pack, pack.parts[0])])
    try:
        monkeypatch.setattr(cp, "summoned_slots_for_character", lambda *a: [])
        monkeypatch.setattr(QMessageBox, "question",
                            staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes))

        def fail_uninstall(version_dir, *, config_dir=None, wait_exit_s=1.5):
            raise RuntimeError("拒绝卸载：目录被占用")

        monkeypatch.setattr(cp, "uninstall_pack", fail_uninstall)
        card = _sections(widget)[0].findChildren(page._PackCard)[0]
        button = card.findChild(QPushButton, "uninstallPackButton")
        button.click()
        assert _wait_until(
            qapp,
            lambda: any("卸载失败" in lb.text()
                        for lb in card.findChildren(QLabel)))
        assert button.isEnabled()
        assert button.accessibleName() == "卸载清理 dsh1 角色包"
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_pack_cards_fit_720_and_1100_widths(tmp_path, monkeypatch, qapp):
    """720px / 1100px 宽度下卡片、按钮都在边界内，不出现横向裁切。"""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QPushButton

    from pet import pack_download as pd

    _write_pack(tmp_path, "aboutme", "1.0.0-aboutme-640x360", materialize=True)
    first = _make_pack("aboutme", "AboutMe", "1.0.0", variant="aboutme", parts=(
        pd.Part("core", ("https://cdn.jsdelivr.net/x",), 1024, "a" * 64),
        pd.Part("extra1", ("https://cdn.jsdelivr.net/y",), 2048, "b" * 64),
    ))
    second = _make_pack("dsh", "dsh", "1.0.0", parts=(
        pd.Part("core", ("https://cdn.jsdelivr.net/z",), 1024, "c" * 64),
        pd.Part("extra1", ("https://cdn.jsdelivr.net/w",), 2048, "d" * 64),
    ))
    widget, _controller = _loaded_page(
        tmp_path, monkeypatch, qapp,
        [(first, part) for part in first.parts]
        + [(second, part) for part in second.parts])
    try:
        for width in (720, 1100):
            widget.resize(width, 900)
            widget.show()
            for _turn in range(3):
                qapp.processEvents()
            assert widget.minimumSizeHint().width() <= width
            for card in widget.findChildren(page._PackCard):
                if not card.isVisible():
                    continue
                assert card.minimumSizeHint().width() <= width
                assert card.width() <= width
                for button in card.findChildren(QPushButton):
                    if not button.isVisible():
                        continue
                    right = button.mapTo(
                        card, QPoint(button.width(), 0)).x()
                    assert right <= card.width(), (
                        f"{width}px 下按钮「{button.text()}」超出卡片："
                        f"{right} > {card.width()}")
                    assert button.height() >= button.minimumSizeHint().height()
    finally:
        widget.deleteLater()
        qapp.processEvents()


# ------------------------------------------------------------------ 性能回归（首开禁止同步 os.walk）
def test_packs_page_gui_thread_never_walks_disk(tmp_path, monkeypatch, qapp):
    """构造与刷新期间 GUI 线程绝不调用 pack_disk_usage_bytes（首开卡顿回归）。"""
    import threading

    from pet import character_pack as cp

    monkeypatch.setenv("PET_PACK_DIR", str(tmp_path))
    monkeypatch.setattr(page._RegistryLoader, "start", lambda self: None)
    _write_pack(tmp_path, "dsh1", "2.0.0-base-640x360", materialize=True)
    gui_thread = threading.get_ident()
    calls = []

    def fake_usage(version_dir):
        calls.append(threading.get_ident())
        return 12345

    monkeypatch.setattr(cp, "pack_disk_usage_bytes", fake_usage)
    page._DISK_USAGE_CACHE.clear()
    widget = page.build_content(None)
    try:
        controller = widget._packs_page
        controller._on_registry_loaded([])
        controller._rebuild_sections(rescan=True)
        controller._refresh_all()
        qapp.processEvents()
        assert not [tid for tid in calls if tid == gui_thread], (
            "GUI 线程不许同步调用 pack_disk_usage_bytes")
        assert calls == [], "页面还没显示，不应启动后台磁盘统计"
    finally:
        widget.deleteLater()
        qapp.processEvents()
        page._DISK_USAGE_CACHE.clear()


def test_packs_page_rebuild_scans_installed_snapshot_once(
        tmp_path, monkeypatch, qapp):
    """一次刷新只取 1 次已安装快照；目录未变时注册表回调复用快照。"""
    monkeypatch.setenv("PET_PACK_DIR", str(tmp_path))
    monkeypatch.setattr(page._RegistryLoader, "start", lambda self: None)
    _write_pack(tmp_path, "dsh1", "2.0.0-base-640x360")
    calls = []
    real_installed = page.installed_packs

    def counting_installed(root=None):
        calls.append(root)
        return real_installed(root)

    monkeypatch.setattr(page, "installed_packs", counting_installed)
    widget = page.build_content(None)
    try:
        assert len(calls) == 1, "构造时两栏应共用同一份已安装快照"
        controller = widget._packs_page
        controller._rebuild_sections()
        assert len(calls) == 1, "目录未变动时复用已安装快照"
        controller._on_registry_failed("offline")
        assert len(calls) == 1, "注册表失败回调目录未变，不许重扫"
        controller._refresh_all()
        assert len(calls) == 2, "显式刷新重新读一次快照"
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_packs_page_disk_usage_worker_updates_card_in_place(
        tmp_path, monkeypatch, qapp):
    """后台实测体积只原地更新卡片信息文本，不触发全量重建。"""
    import threading

    from PySide6.QtWidgets import QLabel

    from pet import character_pack as cp

    monkeypatch.setenv("PET_PACK_DIR", str(tmp_path))
    monkeypatch.setattr(page._RegistryLoader, "start", lambda self: None)
    _write_pack(tmp_path, "dsh1", "2.0.0-base-640x360", materialize=True)
    page._DISK_USAGE_CACHE.clear()
    worker_threads = []

    def fake_usage(version_dir):
        worker_threads.append(threading.get_ident())
        return 12 * 1024 * 1024

    monkeypatch.setattr(cp, "pack_disk_usage_bytes", fake_usage)
    widget = page.build_content(None)
    widget.show()
    try:
        controller = widget._packs_page
        section_before = controller._online_section
        card = next(c for c in widget.findChildren(page._PackCard)
                    if any("dsh1" in lb.text()
                           for lb in c.findChildren(QLabel, "settingLabel")))
        assert _wait_until(
            qapp,
            lambda: any("约 12 MB" in lb.text()
                        for lb in card.findChildren(QLabel)))
        assert worker_threads, "后台线程应实测磁盘占用"
        assert threading.get_ident() not in worker_threads, "实测不许在 GUI 线程执行"
        assert controller._online_section is section_before, "回填不许重建分区"
        texts = [lb.text() for lb in card.findChildren(QLabel)]
        assert any("3 段动画 · 约 12 MB" in t for t in texts), texts
    finally:
        widget.deleteLater()
        qapp.processEvents()
        page._DISK_USAGE_CACHE.clear()


# ------------------------------------------------------------------ 设置页懒构造
def _make_modern_dialog(tmp_path, monkeypatch, **kwargs):
    import pet.modern_settings_dialog as settings_mod
    from pet.config import Config
    from pet.settings_slot_config import route_settings_config

    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)
    monkeypatch.setenv("PET_PACK_DIR", str(tmp_path / "chars"))
    monkeypatch.setattr(page._RegistryLoader, "start", lambda self: None)
    return settings_mod.ModernSettingsDialog(
        route_settings_config(Config(base=tmp_path, instance_id="slot-0")),
        include_ai=True, **kwargs)


def _pet_tabs(dialog):
    from pet.settings_widgets import SettingsTabContainer

    index = next(i for i in range(dialog.sidebar.count())
                 if dialog.sidebar.item(i).text() == "桌宠")
    page_widget = dialog.pages.widget(index)
    return page_widget.findChild(SettingsTabContainer, "settingsTaskTabs")


def test_modern_settings_dialog_constructs_packs_page_lazily(
        tmp_path, monkeypatch, qapp):
    """默认首屏不构造 _PacksPage；切到「角色与素材」才构造并挂到占位容器。"""
    dialog = _make_modern_dialog(tmp_path, monkeypatch)
    try:
        assert dialog.findChild(page._PacksPage) is None, (
            "默认打开设置不许立即构造角色包页")
        tabs = _pet_tabs(dialog)
        assert tabs is not None
        assert tabs.currentKey() == "display_music"
        tabs.setCurrentKey("character_packs")
        qapp.processEvents()
        packs_page = dialog.findChild(page._PacksPage)
        assert packs_page is not None, "切到角色与素材才构造 _PacksPage"
        placeholder = tabs.stack.widget(tabs.keys().index("character_packs"))
        assert placeholder._packs_page is packs_page
    finally:
        dialog.close()
        qapp.processEvents()


def test_modern_settings_dialog_initial_page_builds_packs_immediately(
        tmp_path, monkeypatch, qapp):
    """initial_page='character_packs' 时立即构造并激活对应标签。"""
    dialog = _make_modern_dialog(
        tmp_path, monkeypatch, initial_page="character_packs")
    try:
        assert dialog.findChild(page._PacksPage) is not None
        tabs = _pet_tabs(dialog)
        assert tabs.currentKey() == "character_packs"
    finally:
        dialog.close()
        qapp.processEvents()


# ------------------------------------------------------------------ aboutme 分件体积文案
def test_parse_aboutme_registry_reads_positive_part_sizes():
    """条目或分件携带有效正整数体积字段时读取；否则保持 bytes=0。"""
    from pet import aboutme_download as aboutme

    packs = aboutme.parse_aboutme_registry({
        "pets": [
            {"id": "a", "manifest": "pets/a/manifest.json", "bytes": 1200},
            {"id": "b",
             "manifest": {"path": "pets/b/manifest.json", "size_bytes": 3400},
             "actions": {"path": "pets/b/actions.json", "bytes": 5600}},
            {"id": "c", "manifest": "pets/c/manifest.json",
             "actions": "pets/c/actions.json",
             "parts": {"core": {"bytes": 700}, "extra1": {"size": 800}}},
            {"id": "d", "manifest": "pets/d/manifest.json",
             "bytes": 0, "size": -5},
        ]
    })
    assert [p.bytes for p in packs[0].parts] == [1200]
    assert [p.bytes for p in packs[1].parts] == [3400, 5600]
    assert [p.bytes for p in packs[2].parts] == [700, 800]
    assert [p.bytes for p in packs[3].parts] == [0]


def test_aboutme_unknown_part_bytes_never_render_zero_mb(
        tmp_path, monkeypatch, qapp):
    """bytes=0 的 aboutme 分件在卡片/分件行/按钮/进度文案里绝不出现 0 MB。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    from pet import aboutme_download as aboutme

    packs = aboutme.parse_aboutme_registry({
        "pets": [{
            "id": "cat", "name": "猫",
            "manifest": "pets/cat/manifest.json",
            "actions": "pets/cat/actions.json",
        }],
    })
    pack = packs[0]
    assert [p.bytes for p in pack.parts] == [0, 0]
    widget, _controller = _loaded_page(
        tmp_path, monkeypatch, qapp, [(pack, p) for p in pack.parts])
    try:
        texts = [lb.text() for lb in widget.findChildren(QLabel)]
        buttons = [b.text() for b in widget.findChildren(QPushButton)]
        assert any("未安装 · 2 个分件（体积待下载时确定）" in t for t in texts), texts
        assert "体积待下载时确定" in texts
        assert "下载 core" in buttons and "下载 extra1" in buttons, buttons
        assert not any("0 MB" in t for t in texts + buttons)
        progress = [page._batch_progress_text(p, i, 2)
                    for i, p in enumerate(pack.parts, 1)]
        assert progress == ["下载 core（1/2）…", "下载 extra1（2/2）…"]
        assert not any("0 MB" in t for t in progress)
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_aboutme_known_part_bytes_render_mb(tmp_path, monkeypatch, qapp):
    """bytes>0 的分件正常显示 MB（卡片摘要、分件行、按钮、进度）。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    from pet import aboutme_download as aboutme

    packs = aboutme.parse_aboutme_registry({
        "pets": [{
            "id": "cat", "name": "猫",
            "manifest": {"path": "pets/cat/manifest.json",
                         "bytes": 12 * 1024 * 1024},
            "actions": {"path": "pets/cat/actions.json",
                        "size_bytes": 2 * 1024 * 1024},
        }],
    })
    pack = packs[0]
    widget, _controller = _loaded_page(
        tmp_path, monkeypatch, qapp, [(pack, p) for p in pack.parts])
    try:
        texts = [lb.text() for lb in widget.findChildren(QLabel)]
        buttons = [b.text() for b in widget.findChildren(QPushButton)]
        assert any("未安装 · 2 个分件（共 14 MB）" in t for t in texts), texts
        assert "下载 core（12 MB）" in buttons, buttons
        assert "下载 extra1（2 MB）" in buttons, buttons
        assert "12 MB" in texts and "2 MB" in texts
        assert not any("0 MB" in t for t in texts + buttons)
        assert page._batch_progress_text(pack.parts[0], 1, 2) == \
            "下载 core（1/2，12 MB）…"
    finally:
        widget.deleteLater()
        qapp.processEvents()


# ------------------------------------------------------------------ 收口失败原因透传与 aboutme 温和提示
def test_friendly_error_preserves_core_gap_reason():
    """core_gaps 缺口必须原样显示（具体缺哪类/哪段），不能被通用「校验失败」吞掉。"""
    raw = ("角色包安装校验失败（core 缺口，未写入 active.json）："
           "（缺 drag 类动作）、坏段")
    out = page._friendly_error(raw)
    assert "core 缺口" in out
    assert "未写入 active.json" in out
    assert "缺 drag 类动作" in out
    assert "坏段" in out
    assert out != "下载内容校验失败，请重试"


def test_download_failure_shows_core_gap_reason_on_card(
        tmp_path, monkeypatch, qapp):
    """下载收口失败：明确缺口原因经 done 信号透传并展示到卡片信息行。"""
    from PySide6.QtWidgets import QLabel

    from pet import aboutme_download as aboutme
    from pet import pack_download as pd

    def boom(_part, _target, *, progress=None):
        raise pd.DownloadError(
            "角色包安装校验失败（core 缺口，未写入 active.json）："
            "（缺 drag 类动作）")

    monkeypatch.setattr(aboutme, "download_and_install_aboutme_part", boom)
    part = pd.Part(
        name="core", urls=aboutme._mirror_urls("pets/dsh1/manifest.json"),
        bytes=1024, sha256="a" * 64)
    card = page._PackCard("标题", "○ 未安装", "静态提示")
    downloader = page._Downloader(part, tmp_path / "target")
    done: list[tuple[str, bool]] = []
    downloader.done.connect(lambda text, ok: done.append((text, ok)))
    try:
        downloader.button().click()
        assert _wait_until(qapp, lambda: bool(done))
        assert "缺 drag 类动作" in done[0][0]
        assert done[0][1] is False
        page._safe_card_done(card, "静态提示", done[0][0], False)
        texts = [lb.text() for lb in card.findChildren(QLabel)]
        assert any("未写入 active.json" in text for text in texts)
        assert any("失败：" in text for text in texts)
    finally:
        card.deleteLater()
        downloader.deleteLater()
        qapp.processEvents()


def test_aboutme_cards_show_gentle_hint_when_click_turn_missing(
        tmp_path, monkeypatch, qapp):
    """在线/已安装 aboutme 缺 click/turn 时显示温和提示；标准包与齐全包不显示。"""
    from PySide6.QtWidgets import QLabel

    _write_pack(tmp_path, "aboutme", "1.0.0-aboutme-640x360",
                categories=("idle", "drag"), source="aboutme", materialize=True)
    _write_pack(tmp_path, "aboutmefull", "1.0.0-aboutme-640x360",
                categories=("idle", "drag", "click", "turn"),
                source="aboutme", materialize=True)
    _write_pack(tmp_path, "standard", "1.0.0-base-640x360",
                categories=("idle", "drag"), materialize=True)
    aboutme_pack = _make_pack("aboutme", "AboutMe", "1.0.0", variant="aboutme")
    full_pack = _make_pack("aboutmefull", "AboutMeFull", "1.0.0", variant="aboutme")
    standard_pack = _make_pack("standard", "Standard", "1.0.0")
    widget, controller = _loaded_page(
        tmp_path, monkeypatch, qapp,
        [(p, p.parts[0]) for p in (aboutme_pack, full_pack, standard_pack)])
    try:
        def _card_texts(cid, folder):
            card = controller._cards[controller._key(cid, folder)]
            return "\n".join(lb.text() for lb in card.findChildren(QLabel))

        hint = page.ABOUTME_ACTION_HINT
        assert hint == "不含专属点击/转向动作，将使用待机替代"
        aboutme_text = _card_texts("aboutme", "1.0.0-aboutme-640x360")
        assert hint in aboutme_text
        full_text = _card_texts("aboutmefull", "1.0.0-aboutme-640x360")
        assert hint not in full_text
        standard_text = _card_texts("standard", "1.0.0-base-640x360")
        assert hint not in standard_text
    finally:
        widget.deleteLater()
        qapp.processEvents()


def test_aboutme_installed_offline_card_shows_gentle_hint(
        tmp_path, monkeypatch, qapp):
    """离线回退的已安装 aboutme 卡（旧包无 source 字段按目录名识别）同样提示。"""
    from PySide6.QtWidgets import QLabel

    _write_pack(tmp_path, "aboutme", "1.0.0-aboutme-640x360",
                categories=("idle", "drag"), materialize=True)
    widget, controller = _loaded_page(tmp_path, monkeypatch, qapp, fail=True)
    try:
        card = controller._cards[controller._key("aboutme", "1.0.0-aboutme-640x360")]
        texts = "\n".join(lb.text() for lb in card.findChildren(QLabel))
        assert page.ABOUTME_ACTION_HINT in texts
    finally:
        widget.deleteLater()
        qapp.processEvents()
