#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Antigravity (AGY) → 桌宠事件桥接钩子脚本（仅标准库，零外部依赖）。

用法：
    # 1) 作为 AGY Hook：从 stdin 读取 hook JSON
    agy_hook.py < hook.json
    # 2) 命令行事件
    agy_hook.py --event PreToolUse --tool run_command --message "读取配置"
    # 3) 可选 --path 覆盖事件文件（否则读 DSH_PET_AGY_EVENTS 或默认路径）

行为：
    - 向 agy-events.jsonl 追加一行紧凑 UTF-8 JSON（带 ``agent="agy"`` 与 ``ts``）；
    - 文件超过 2MB 时自动截断，只保留最近 200 行（原子替换）；
    - 任何异常都吞掉并退出 0，绝不阻断 AGY。
"""

from __future__ import annotations

import datetime as _datetime
import json
import os
import sys
import tempfile
import time
from pathlib import Path

AGY_AGENT = "agy"
APP_DIR_NAME = "dsh-agy-desktop-pet-webm-chat"
EVENTS_FILE_NAME = "agy-events.jsonl"
ENV_EVENTS_PATH = "DSH_PET_AGY_EVENTS"
MAX_BYTES = 2 * 1024 * 1024
KEEP_LINES = 200


def default_config_dir() -> Path:
    """跨平台用户配置目录下的桌宠数据目录（与 agy_monitor.py 保持一致）。"""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_DIR_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_DIR_NAME


def resolve_events_path(
    override: str | os.PathLike[str] | None = None,
    env: dict[str, str] | None = None,
) -> Path:
    """事件文件路径：显式覆盖 > DSH_PET_AGY_EVENTS > 跨平台默认路径。"""
    if override:
        return Path(override).expanduser()
    environ = os.environ if env is None else env
    raw = str(environ.get(ENV_EVENTS_PATH) or "").strip()
    if raw:
        return Path(raw).expanduser()
    return default_config_dir() / EVENTS_FILE_NAME


def _parse_cli(argv: list[str]) -> dict[str, str]:
    """轻量解析 --event/--tool/--message/--path，忽略未知参数，不抛异常。"""
    options: dict[str, str] = {}
    names = ("event", "tool", "message", "path")
    index = 0
    while index < len(argv):
        arg = str(argv[index])
        for name in names:
            flag = "--" + name
            if arg == flag:
                if index + 1 < len(argv):
                    options[name] = str(argv[index + 1])
                    index += 1
                break
            if arg.startswith(flag + "="):
                options[name] = arg[len(flag) + 1:]
                break
        index += 1
    return options


def _first_text(payload: dict, fields: tuple[str, ...]) -> str:
    for field in fields:
        value = payload.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def build_payload(stdin_text: str, options: dict[str, str]) -> dict | None:
    """合并 stdin JSON 与 CLI 参数（CLI 覆盖同名字段）；无有效事件返回 None。"""
    payload: dict = {}
    if stdin_text and stdin_text.strip():
        try:
            parsed = json.loads(stdin_text)
        except Exception:
            parsed = None
        if isinstance(parsed, dict):
            payload = dict(parsed)
    for key in ("event", "tool", "message"):
        value = options.get(key)
        if value not in (None, ""):
            payload[key] = value
    if not _first_text(payload, ("event",)):
        derived = _first_text(
            payload, ("hook_event_name", "hookEventName", "event_name", "eventName", "type"),
        )
        if derived:
            payload["event"] = derived
    if not _first_text(payload, ("tool",)):
        derived_tool = _first_text(payload, ("tool_name", "toolName"))
        if derived_tool:
            payload["tool"] = derived_tool
    if not _first_text(payload, ("event",)) and payload.get("state") in (None, ""):
        return None
    # 统一带上桌宠 Agent 标识（即使上游 hook JSON 里没有）。
    payload["agent"] = AGY_AGENT
    if not payload.get("ts"):
        try:
            payload["ts"] = _datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        except Exception:
            payload["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return payload


def _compact_line(payload: dict) -> bytes:
    text = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":"), default=str,
    )
    # json.dumps 已转义字符串内换行；这里再兜底，保证一条事件永远只占一行。
    text = text.replace("\r", " ").replace("\n", " ")
    return (text + "\n").encode("utf-8")


def truncate_file(path: Path, max_bytes: int = MAX_BYTES, keep_lines: int = KEEP_LINES) -> bool:
    """文件超过 max_bytes 时原子替换为最后 keep_lines 行；返回是否发生截断。"""
    try:
        target = Path(path)
        if target.stat().st_size <= max_bytes:
            return False
        data = target.read_bytes()
        lines = data.splitlines(keepends=True)
        kept = lines[-keep_lines:]
        output = b"".join(
            line if line.endswith(b"\n") else line + b"\n" for line in kept
        )
        fd, tmp_name = tempfile.mkstemp(
            prefix=target.name + ".", suffix=".tmp", dir=str(target.parent),
        )
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(output)
                handle.flush()
            os.replace(tmp_name, target)
        except Exception:
            try:
                os.unlink(tmp_name)
            except Exception:
                pass
            raise
        return True
    except Exception:
        return False


def append_event(
    payload: dict,
    path: str | os.PathLike[str] | None = None,
    *,
    max_bytes: int = MAX_BYTES,
    keep_lines: int = KEEP_LINES,
) -> bool:
    """追加一行紧凑 JSON；超限时截断保留最近 keep_lines 行。异常返回 False。"""
    try:
        target = Path(path) if path is not None else resolve_events_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        line = _compact_line(payload)
        with open(target, "ab") as handle:
            handle.write(line)
            handle.flush()
        try:
            if target.stat().st_size > max_bytes:
                truncate_file(target, max_bytes=max_bytes, keep_lines=keep_lines)
        except Exception:
            pass
        return True
    except Exception:
        return False


def main(
    argv: list[str] | None = None,
    stdin=None,
    env: dict[str, str] | None = None,
) -> int:
    """Hook 入口：无论发生什么都返回 0（不阻断 AGY）。"""
    try:
        args = list(sys.argv[1:] if argv is None else argv)
        options = _parse_cli(args)
        stdin_text = ""
        force_stdin = any(
            arg == "--stdin" or arg.startswith("--stdin=") for arg in args
        )
        # 显式 --event（且未强制 --stdin）时绝不读 sys.stdin：非交互 shell /
        # PowerShell 后台任务的 stdin 可能一直不关闭，read() 会永久阻塞。
        should_read_stdin = force_stdin or not options.get("event")
        if should_read_stdin:
            stream = sys.stdin if stdin is None else stdin
            if stream is not None:
                try:
                    is_tty = bool(getattr(stream, "isatty", lambda: False)())
                except Exception:
                    is_tty = True
                if force_stdin or not is_tty:
                    try:
                        stdin_text = stream.read()
                    except Exception:
                        stdin_text = ""
        payload = build_payload(stdin_text, options)
        if payload is None:
            return 0
        target = resolve_events_path(env=env, override=options.get("path"))
        append_event(payload, target)
        return 0
    except BaseException:
        return 0


if __name__ == "__main__":
    try:
        _rc = main()
    except BaseException:
        _rc = 0
    sys.exit(0)
