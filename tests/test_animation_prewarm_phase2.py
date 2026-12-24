# -*- coding: utf-8 -*-
"""Phase 2：动画预热门控测试（预热由省电模式联动，见 app._create_library）。"""
from __future__ import annotations

from PySide6.QtWidgets import QApplication

import pet.library as library_mod
from pet.library import MovieLibrary


def _qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def _stage_source_video_dir(tmp_path, sample_webm):
    """把合成 WebM 放进 tmp_path 的最小有源素材目录（不依赖仓库内置素材）。"""
    import shutil

    videos_dir = tmp_path / "videos"
    clip = videos_dir / "idle" / "待机呼吸休闲.webm"
    clip.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(sample_webm, clip)
    return videos_dir


def test_disabled_prewarm_does_not_schedule_low_or_high(
    tmp_path, monkeypatch, synthetic_sample_webm
):
    app = _qapp()

    class BoomThread:
        def __init__(self, *a, **kw):
            raise AssertionError("动画预热关闭时不应创建预热线程")

    monkeypatch.setattr(library_mod.threading, "Thread", BoomThread)
    videos_dir = _stage_source_video_dir(tmp_path, synthetic_sample_webm)
    lib = MovieLibrary(
        character_id="dsh1", asset_dir=videos_dir, prewarm_enabled=False
    )
    try:
        assert lib._paths, "前提：有源视频目录必须解析出源文件路径"
        lib.schedule_high_priority_warm()  # 不应创建线程
        lib.schedule_low_priority_warm()   # 不应启动 2s 定时器
        assert lib._low_warm_timer.isActive() is False
        assert lib._prewarm_enabled is False
    finally:
        lib.shutdown()
        lib.deleteLater()
        app.processEvents()


def test_enable_prewarm_reschedules_when_visible(
    tmp_path, monkeypatch, synthetic_sample_webm
):
    app = _qapp()
    started_threads = []
    monkeypatch.setattr(
        library_mod.threading,
        "Thread",
        lambda *a, **kw: _CaptureThread(started_threads, *a, **kw),
    )
    videos_dir = _stage_source_video_dir(tmp_path, synthetic_sample_webm)
    lib = MovieLibrary(
        character_id="dsh1", asset_dir=videos_dir, prewarm_enabled=False
    )
    try:
        assert lib._paths, "前提：有源视频目录必须解析出源文件路径"
        lib.set_prewarm_enabled(True, visible=True)
        assert lib._prewarm_enabled is True
        assert lib._low_warm_timer.isActive() is True
        assert started_threads, "开启预热后应重新发起高优先级预热线程"
    finally:
        lib.shutdown()
        lib.deleteLater()
        app.processEvents()


def test_sourceless_frameseq_pack_skips_high_warm_keeps_low_schedule(
    synthetic_dsh1_env, monkeypatch
):
    """无源 lossless-frame-v1 包不拉起旧 ffmpeg 高优线程，但低优排期照常。"""
    app = _qapp()
    started_threads = []
    monkeypatch.setattr(
        library_mod.threading,
        "Thread",
        lambda *a, **kw: _CaptureThread(started_threads, *a, **kw),
    )
    lib = MovieLibrary(character_id="dsh1", prewarm_enabled=False)
    try:
        assert lib.media_type == "frameseq"
        assert lib._paths == {}, "无源帧序列包的 _paths 必须为空"
        assert lib.names(), "合成帧序列包必须提供可播放 clip"

        lib.schedule_high_priority_warm()
        lib.schedule_low_priority_warm()
        assert started_threads == []
        assert lib._low_warm_timer.isActive() is False
        assert lib._prewarm_enabled is False

        lib.set_prewarm_enabled(True, visible=True)
        assert lib._prewarm_enabled is True
        assert started_threads == [], "无源包开启预热不得拉起旧 ffmpeg 高优线程"
        assert lib._low_warm_timer.isActive() is True, "低优先级定时器排期必须正常"
    finally:
        lib.shutdown()
        lib.deleteLater()
        app.processEvents()


class _CaptureThread:
    def __init__(self, sink, *args, **kwargs):
        self.sink = sink
        self.args = args
        self.kwargs = kwargs
        self.daemon = kwargs.get("daemon", False)
        sink.append(self)

    def start(self):
        # 测试不真正拉起 ffmpeg 解码线程。
        return None
