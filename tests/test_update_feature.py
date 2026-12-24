# -*- coding: utf-8 -*-
"""自动更新功能的 UI/进程接线回归。"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")


def _qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_settings_has_version_footer_and_update_page(tmp_path, monkeypatch):
    import pet.modern_settings_dialog as settings_mod
    from pet.config import Config

    _qapp()
    monkeypatch.setattr(settings_mod.autostart_mod, "is_enabled", lambda: False)
    dialog = settings_mod.ModernSettingsDialog(Config(tmp_path), include_ai=False)
    try:
        labels = [dialog.sidebar.item(i).text() for i in range(dialog.sidebar.count())]
        assert labels[-1] == "更新"
        assert dialog.version_footer.objectName() == "settingsVersion"
        assert dialog.version_footer.text().startswith("版本 v")
        assert dialog.update_page.findChild(settings_mod.QPushButton, "checkUpdateButton") is not None
        assert dialog.update_page.findChild(settings_mod.QPushButton, "installUpdateButton") is not None
        assert dialog.select_page("更新") is True
        assert dialog.sidebar.currentItem().text() == "更新"
    finally:
        dialog.close()


def test_settings_update_page_does_not_write_config(tmp_path, monkeypatch):
    from pet import updater
    from pet.config import Config
    from pet.update_settings import UpdatePage

    _qapp()
    config = Config(tmp_path)
    before = config.path.read_bytes() if config.path.exists() else None
    page = UpdatePage(config, include_chat=False)
    # 模拟版本必须比当前 __version__ 新（版本号会随发布上涨，写死必腐坏）
    from pet import __version__ as _cur
    _parts = [int(x) for x in _cur.split(".")]
    _parts[-1] += 1
    newer = ".".join(str(x) for x in _parts)
    release = {
        "version": newer,
        "notes": "notes",
        "assets": {},
        "asset_details": {},
        "html_url": "https://github.com/Lemalin016/dsh-agy-desktop-pet/releases",
    }
    page._on_check_finished(release)
    assert page.status_label.text().startswith(f"发现 v{newer}")
    after = config.path.read_bytes() if config.path.exists() else None
    assert after == before
    page.close()


def test_update_page_intro_and_manual_download_fallbacks(tmp_path, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QLabel

    from pet import updater
    from pet.config import Config
    from pet.update_settings import UpdatePage

    _qapp()
    opened = []
    monkeypatch.setattr(
        QDesktopServices,
        "openUrl",
        lambda url: opened.append(url.toString()) or True,
    )
    page = UpdatePage(Config(tmp_path), include_chat=False)
    try:
        intro = page.findChild(QLabel, "updateIntro")
        assert intro is not None
        assert "Lemalin016/dsh-agy-desktop-pet" in intro.text()
        assert page.manual_button.isEnabled() is True
        # 尚未检查更新时「打开下载页」回退到本项目 GitHub Releases。
        page.open_download_page()
        assert opened[-1] == updater.RELEASES_URL
        # 已检查到版本但缺少 html_url 时同样回退到 Releases。
        page.release = {"version": "9.9.9"}
        page.open_download_page()
        assert opened[-1] == updater.RELEASES_URL
        # 有 html_url 时优先打开该版本发布页。
        page.release = {"version": "9.9.9", "html_url": "https://github.com/Lemalin016/dsh-agy-desktop-pet/releases/tag/v9.9.9"}
        page.open_download_page()
        assert opened[-1] == "https://github.com/Lemalin016/dsh-agy-desktop-pet/releases/tag/v9.9.9"
        assert all(url for url in opened)
    finally:
        page.close()


def test_settings_process_page_deep_link_is_passed(tmp_path, monkeypatch):
    from pet.app import AppShell
    from pet.config import Config

    shell = AppShell.__new__(AppShell)
    shell.config = Config(tmp_path)
    shell._settings_process_running = lambda: False
    shell._settings_launch_pending = lambda: False
    shell._install_config_watcher = lambda: None
    shell._mark_settings_child = lambda active: None
    calls = []
    monkeypatch.setattr(
        shell,
        "_launch_settings_process",
        lambda instance=None, *, page=None: calls.append((instance, page)) or True,
    )
    instance = object()
    assert shell.open_settings_process(instance, page="更新") is True
    assert calls == [(instance, "更新")]
