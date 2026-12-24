# -*- coding: utf-8 -*-
"""Wave 0 Chunk A：AgyMonitor / agy_hook.py 单元测试。

纯单进程 unittest，不启动子进程；使用临时目录隔离事件文件。
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_hook_module():
    path = ROOT / "integrations" / "agy-pet-bridge" / "agy_hook.py"
    spec = importlib.util.spec_from_file_location("agy_hook_under_test", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _make_temp_dir() -> Path:
    """在系统临时根下创建唯一目录（用普通 mkdir，避免 mkdtemp 的严格 ACL）。"""
    root = (
        Path(tempfile.gettempdir())
        / f"dsh-agy-test-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    )
    root.mkdir(parents=True, exist_ok=True)
    return root


try:
    from pet.agent_link import agy_monitor
    from pet.agent_link.agy_monitor import AgyMonitor, map_agy_event_to_state
    _MONITOR_IMPORT_ERROR = None
except ModuleNotFoundError as exc:
    _missing = str(getattr(exc, "name", "") or "").split(".")[0]
    if _missing not in ("PySide6", "shiboken6"):
        raise
    agy_monitor = None
    AgyMonitor = None
    map_agy_event_to_state = None
    _MONITOR_IMPORT_ERROR = exc

_MONITOR_SKIP_REASON = (
    "PySide6/shiboken6 未安装，跳过依赖 pet.agent_link 的监视器用例"
    if _MONITOR_IMPORT_ERROR is not None else ""
)


@unittest.skipIf(map_agy_event_to_state is None, _MONITOR_SKIP_REASON)
class MapAgyEventToStateTest(unittest.TestCase):
    def test_required_event_mappings_and_agent_tag(self):
        cases = {
            "PreToolUse": "working",
            "thinking": "working",
            "tool": "working",
            "approval": "attention",
            "waiting_approval": "attention",
            "ask": "attention",
            "error": "error",
            "failed": "error",
            "Stop": "success",
            "completed": "success",
            "done": "success",
            "idle": "idle",
        }
        for event_name, expected in cases.items():
            with self.subTest(event=event_name):
                mapped = map_agy_event_to_state({"event": event_name})
                self.assertIsInstance(mapped, dict)
                self.assertEqual(mapped["state"], expected)
                self.assertEqual(mapped["agent"], "agy")
                self.assertEqual(mapped["event"], event_name)

    def test_explicit_state_field_and_name_aliases(self):
        self.assertEqual(
            map_agy_event_to_state({"state": "waiting_approval"})["state"],
            "attention",
        )
        self.assertEqual(
            map_agy_event_to_state({"state": "working"})["state"], "working"
        )
        self.assertEqual(
            map_agy_event_to_state({"hook_event_name": "PreToolUse"})["state"],
            "working",
        )
        # 大小写与分隔符不敏感
        self.assertEqual(
            map_agy_event_to_state({"event": "pre-tool-use"})["state"], "working"
        )
        self.assertEqual(
            map_agy_event_to_state({"event": "WAITING_APPROVAL"})["state"],
            "attention",
        )
        # 显式 state 优先于事件名
        self.assertEqual(
            map_agy_event_to_state(
                {"event": "PreToolUse", "state": "completed"}
            )["state"],
            "success",
        )

    def test_tool_message_and_ts_passthrough(self):
        mapped = map_agy_event_to_state({
            "event": "tool",
            "tool": "run_command",
            "message": "运行命令",
            "ts": "2026-01-01T00:00:00+08:00",
        })
        self.assertEqual(mapped["tool"], "run_command")
        self.assertEqual(mapped["message"], "运行命令")
        self.assertEqual(mapped["ts"], "2026-01-01T00:00:00+08:00")
        self.assertEqual(mapped["agent"], "agy")
        # 别名字段
        mapped_alias = map_agy_event_to_state({
            "hook_event_name": "PreToolUse",
            "tool_name": "read_file",
        })
        self.assertEqual(mapped_alias["tool"], "read_file")

    def test_unknown_or_invalid_returns_none(self):
        self.assertIsNone(map_agy_event_to_state({"event": "unknown_event"}))
        self.assertIsNone(map_agy_event_to_state({}))
        self.assertIsNone(map_agy_event_to_state("PreToolUse"))
        self.assertIsNone(map_agy_event_to_state(None))
        self.assertIsNone(map_agy_event_to_state([{"event": "PreToolUse"}]))

    def test_input_dict_is_not_mutated(self):
        raw = {"event": "thinking", "state": "thinking"}
        map_agy_event_to_state(raw)
        self.assertEqual(raw, {"event": "thinking", "state": "thinking"})


@unittest.skipIf(AgyMonitor is None, _MONITOR_SKIP_REASON)
class AgyMonitorIncrementalTest(unittest.TestCase):
    def setUp(self):
        self.root = _make_temp_dir()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.events_path = self.root / "agy-events.jsonl"
        self.monitor = AgyMonitor(
            "agy", self.root / "config", None,
            events_path=str(self.events_path),
        )
        self.addCleanup(self.monitor.stop)
        self.states = []
        self.tools = []
        self.monitor.state_changed.connect(
            lambda agent, state: self.states.append((agent, state))
        )
        self.monitor.activity.connect(
            lambda agent, tool: self.tools.append((agent, tool))
        )

    def _append(self, payload: dict):
        with open(self.events_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def test_constructor_override_creates_tailer_at_events_path(self):
        self.assertEqual(self.monitor.events_file, self.events_path)
        self.assertEqual(self.monitor.events_dir, self.events_path.parent)
        self.assertEqual(self.monitor.agent_key, "agy")

    def test_incremental_read_skips_history_then_emits_only_new_lines(self):
        # 首轮之前已存在的内容属于历史，backfill 防护跳过不重放。
        self.events_path.write_text(
            json.dumps({"event": "PreToolUse", "tool": "old_tool"}) + "\n",
            encoding="utf-8",
        )
        self.assertEqual(self.monitor.poll(), [])
        self.assertEqual(self.states, [])
        self.assertEqual(self.tools, [])

        # 之后追加的行应被增量读取，且每行只处理一次。
        self._append({"event": "error", "message": "boom"})
        self.assertEqual(self.monitor.poll(), ["error"])
        self.assertEqual(self.monitor.poll(), [])
        self._append({"event": "approval", "message": "等待确认"})
        self._append({"event": "Stop"})
        self._append({"event": "idle"})
        self.assertEqual(self.monitor.poll(), ["attention", "success", "idle"])
        self.assertEqual(self.monitor.poll(), [])
        self.assertEqual(
            self.states,
            [("agy", "error"), ("agy", "attention"), ("agy", "success"), ("agy", "idle")],
        )
        # 旧行的工具名从未被回放
        self.assertEqual(self.tools, [])

    def test_tool_event_emits_activity_and_working_state(self):
        self.events_path.touch()
        self.monitor.poll()  # 完成首次 backfill 定位
        self._append({"event": "PreToolUse", "tool": "run_command"})
        self.assertEqual(self.monitor.poll(), ["working"])
        self.assertEqual(self.tools, [("agy", "run_command")])
        self.assertEqual(self.states, [("agy", "working")])

    def test_invalid_json_line_is_ignored_and_following_line_still_read(self):
        self.events_path.touch()
        self.monitor.poll()
        with open(self.events_path, "a", encoding="utf-8") as handle:
            handle.write("{not valid json\n")
            handle.write("\n")
            handle.write(json.dumps({"event": "Stop"}) + "\n")
        self.assertEqual(self.monitor.poll(), ["success"])
        self.assertEqual(self.states, [("agy", "success")])

    def test_lifecycle_start_stop(self):
        self.assertTrue(self.monitor.start())
        self.assertTrue(self.monitor.is_running())
        self.monitor.stop()
        self.assertFalse(self.monitor.is_running())

    def test_default_path_consumes_legacy_events_alongside_new(self):
        root = _make_temp_dir()
        self.addCleanup(shutil.rmtree, root, True)
        if os.name == "nt":
            base = root
            env = {"APPDATA": str(root)}
        elif sys.platform == "darwin":
            base = root / "Library" / "Application Support"
            env = {"HOME": str(root)}
        else:
            base = root
            env = {"XDG_CONFIG_HOME": str(root)}
        env["DSH_PET_AGY_EVENTS"] = ""
        new_path = base / agy_monitor.APP_DIR_NAME / agy_monitor.EVENTS_FILE_NAME
        legacy_path = base / "dsh-pet-standalone-webm-chat" / agy_monitor.EVENTS_FILE_NAME
        new_path.parent.mkdir(parents=True)
        legacy_path.parent.mkdir(parents=True)
        new_path.touch()
        legacy_path.touch()
        with mock.patch.dict(os.environ, env, clear=False):
            monitor = AgyMonitor("agy", base / agy_monitor.APP_DIR_NAME, None)
            self.addCleanup(monitor.stop)
            states = []
            monitor.state_changed.connect(
                lambda agent, state: states.append((agent, state))
            )
            self.assertEqual(monitor.poll(), [])
            with open(legacy_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"event": "error"}) + "\n")
            self.assertEqual(monitor.poll(), ["error"])
            with open(new_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"event": "Stop"}) + "\n")
            self.assertEqual(monitor.poll(), ["success"])
        self.assertIn(("agy", "error"), states)
        self.assertIn(("agy", "success"), states)


class AgyHookTest(unittest.TestCase):
    def setUp(self):
        self.hook = _load_hook_module()
        self.root = _make_temp_dir()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.events_path = self.root / "agy-events.jsonl"

    def _run(self, argv, stdin_text=""):
        return self.hook.main(
            argv,
            stdin=io.StringIO(stdin_text),
            env={"DSH_PET_AGY_EVENTS": str(self.events_path)},
        )

    def _lines(self):
        return self.events_path.read_text(encoding="utf-8").splitlines()

    def test_reads_stdin_json_and_writes_compact_line(self):
        rc = self._run(
            [],
            '{"event":"PreToolUse","tool":"run_command","extra":{"a":1}}',
        )
        self.assertEqual(rc, 0)
        raw = self.events_path.read_text(encoding="utf-8")
        self.assertTrue(raw.endswith("\n"))
        self.assertEqual(raw.count("\n"), 1)
        line = raw.rstrip("\n")
        self.assertNotIn(": ", line)
        self.assertNotIn(", ", line)
        data = json.loads(line)
        self.assertEqual(data["agent"], "agy")
        self.assertEqual(data["event"], "PreToolUse")
        self.assertEqual(data["tool"], "run_command")
        self.assertEqual(data["extra"], {"a": 1})
        self.assertTrue(data.get("ts"))

    def test_stdin_aliases_and_cli_arguments(self):
        rc = self._run(
            [],
            '{"hook_event_name":"PreToolUse","tool_name":"read_file","session_id":"s1"}',
        )
        self.assertEqual(rc, 0)
        data = json.loads(self._lines()[0])
        self.assertEqual(data["event"], "PreToolUse")
        self.assertEqual(data["tool"], "read_file")
        self.assertEqual(data["session_id"], "s1")
        self.assertEqual(data["agent"], "agy")

        rc = self._run(["--event", "Stop", "--message", "完成"])
        self.assertEqual(rc, 0)
        self.assertEqual(self._run([], ""), 0)
        lines = self._lines()
        self.assertEqual(len(lines), 2)
        self.assertNotIn("完成", lines[0])
        data = json.loads(lines[1])
        self.assertEqual(data["event"], "Stop")
        self.assertEqual(data["message"], "完成")
        self.assertEqual(data["agent"], "agy")
        # ensure_ascii=False：中文按 UTF-8 原样写入
        self.assertIn("完成", lines[1])

    def test_stdin_json_plus_cli_overrides_same_fields(self):
        rc = self._run(["--tool", "cli_tool"], '{"event":"tool","tool":"stdin_tool"}')
        self.assertEqual(rc, 0)
        data = json.loads(self._lines()[0])
        self.assertEqual(data["event"], "tool")
        self.assertEqual(data["tool"], "cli_tool")

    def test_cli_event_skips_stdin_read_even_when_not_a_tty(self):
        class _OpenStdin(io.StringIO):
            def __init__(self):
                super().__init__('{"event":"PreToolUse"}')
                self.read_calls = 0

            def isatty(self):
                return False

            def read(self, *args, **kwargs):
                self.read_calls += 1
                return super().read(*args, **kwargs)

        stream = _OpenStdin()
        rc = self.hook.main(
            ["--event", "Stop", "--message", "done"],
            stdin=stream,
            env={"DSH_PET_AGY_EVENTS": str(self.events_path)},
        )
        self.assertEqual(rc, 0)
        self.assertEqual(stream.read_calls, 0)
        data = json.loads(self._lines()[0])
        self.assertEqual(data["event"], "Stop")
        self.assertEqual(data["message"], "done")

    def test_explicit_stdin_flag_still_reads_with_cli_event(self):
        rc = self._run(
            ["--stdin", "--event", "Stop"],
            '{"event":"PreToolUse","session_id":"from-stdin"}',
        )
        self.assertEqual(rc, 0)
        data = json.loads(self._lines()[0])
        self.assertEqual(data["event"], "Stop")
        self.assertEqual(data["session_id"], "from-stdin")

    def test_truncates_over_2mb_keeping_last_200_lines(self):
        self.events_path.parent.mkdir(parents=True, exist_ok=True)
        pad = "x" * 9000
        with open(self.events_path, "w", encoding="utf-8") as handle:
            for seq in range(250):
                handle.write(
                    json.dumps(
                        {"event": "tool", "seq": seq, "pad": pad},
                        separators=(",", ":"),
                    ) + "\n"
                )
        before = self.events_path.stat().st_size
        self.assertGreater(before, 2 * 1024 * 1024)

        rc = self._run(["--event", "idle"])
        self.assertEqual(rc, 0)
        after = self.events_path.stat().st_size
        self.assertLessEqual(after, 2 * 1024 * 1024)
        lines = self._lines()
        self.assertEqual(len(lines), 200)
        parsed = [json.loads(line) for line in lines]
        self.assertEqual(parsed[0]["seq"], 51)   # 250 - 200 + 1
        self.assertEqual(parsed[-2]["seq"], 249)
        self.assertEqual(parsed[-1]["event"], "idle")
        self.assertEqual(parsed[-1]["agent"], "agy")

    def test_under_2mb_is_not_truncated(self):
        rc = self._run(["--event", "tool", "--message", "a"])
        self.assertEqual(rc, 0)
        rc = self._run(["--event", "idle"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(self._lines()), 2)
        self.assertFalse(
            self.hook.truncate_file(self.events_path, max_bytes=2 * 1024 * 1024)
        )
        self.assertEqual(len(self._lines()), 2)

    def test_exceptions_are_swallowed_and_exit_code_is_zero(self):
        # 事件路径是一个目录：写入必然失败，但仍应返回 0 且不抛异常。
        directory_target = self.root / "as_directory.jsonl"
        directory_target.mkdir()
        rc = self.hook.main(
            ["--event", "idle"],
            stdin=io.StringIO(""),
            env={"DSH_PET_AGY_EVENTS": str(directory_target)},
        )
        self.assertEqual(rc, 0)

        # 非法 stdin 且无有效事件：返回 0，不写文件。
        rc = self._run([], "{not json")
        self.assertEqual(rc, 0)
        self.assertFalse(self.events_path.exists())

        # 未知参数被忽略，不抛异常。
        rc = self._run(["--unknown-flag", "value"], "")
        self.assertEqual(rc, 0)

    def test_events_path_resolution_and_env_override(self):
        env = {"DSH_PET_AGY_EVENTS": str(self.events_path)}
        self.assertEqual(
            self.hook.resolve_events_path(env=env), self.events_path
        )
        override = self.root / "override.jsonl"
        self.assertEqual(
            self.hook.resolve_events_path(override=str(override), env=env),
            override,
        )
        default = self.hook.resolve_events_path(env={})
        self.assertTrue(default.is_absolute())
        self.assertEqual(default.name, "agy-events.jsonl")
        self.assertEqual(default.parent.name, "dsh-agy-desktop-pet-webm-chat")
        if agy_monitor is not None:
            self.assertEqual(
                agy_monitor.resolve_events_path(env={}), default
            )
            self.assertEqual(
                agy_monitor.resolve_events_path(env=env), self.events_path
            )


if __name__ == "__main__":
    unittest.main()
