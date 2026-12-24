# -*- coding: utf-8 -*-
"""Antigravity (AGY) 状态监视器（Wave 0 Chunk A）。

主数据源：本地 JSONL 事件文件
    - Windows 默认：``%APPDATA%/dsh-agy-desktop-pet-webm-chat/agy-events.jsonl``
    - macOS 默认：``~/Library/Application Support/dsh-agy-desktop-pet-webm-chat/agy-events.jsonl``
    - 其他平台默认：``$XDG_CONFIG_HOME``（缺省 ``~/.config``）
      ``/dsh-agy-desktop-pet-webm-chat/agy-events.jsonl``
    - 未显式覆盖事件路径时，同时只读消费旧版
      ``dsh-pet-standalone-webm-chat/agy-events.jsonl`` 以兼容旧 hook。
    - 可用构造参数 ``events_path`` 或环境变量 ``DSH_PET_AGY_EVENTS`` 覆盖。
文件由 ``integrations/agy-pet-bridge/agy_hook.py`` 每行一条紧凑 JSON 追加写入。

可选辅助源：``~/.gemini/config/plugins/agy-dsh-pet/runtime_server.json``
存在且端口可达时，在 worker 线程内低频（≥5s）只读探测 ``/api/state``；
失败静默降级，绝不在 GUI 主线程做网络 IO。

状态映射（见 :func:`map_agy_event_to_state`）：
    working   ← ``PreToolUse`` / ``thinking`` / ``tool``
    attention ← ``approval`` / ``waiting_approval`` / ``ask``（待确认）
    error     ← ``error`` / ``failed``
    success   ← ``Stop`` / ``completed`` / ``done``（完成）
    idle      ← ``idle``（待机）
映射结果统一带 ``agent="agy"``。

生命周期沿用 :class:`pet.agent_link.BaseAgentMonitor`：
``start()`` / ``stop()`` / ``pause()`` / ``resume()``；worker 线程按
``_POLL_INTERVAL_S`` 驱动 ``_poll()``。另提供同步 ``poll()``（返回本轮映射出的
状态列表）供外部调度/测试使用。Qt 信号继承自基类：``state_changed(agent, state)``、
``state_event(AgentEvent)``、``activity(agent, tool)``、``activity_event(AgentEvent)``、
``raw_record(agent, record)``。
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Optional

from . import BaseAgentMonitor, ByteOffsetTailer

log = logging.getLogger("dsh-pet-standalone")

AGY_AGENT = "agy"
APP_DIR_NAME = "dsh-agy-desktop-pet-webm-chat"
LEGACY_APP_DIR_NAME = "dsh-pet-standalone-webm-chat"
EVENTS_FILE_NAME = "agy-events.jsonl"
ENV_EVENTS_PATH = "DSH_PET_AGY_EVENTS"
ENV_STATE_URL = "DSH_PET_AGY_STATE_URL"

#: 可选辅助源配置文件的默认位置（相对用户主目录）。
RUNTIME_SERVER_RELPATH = (
    Path(".gemini") / "config" / "plugins" / "agy-dsh-pet" / "runtime_server.json"
)
#: 辅助源探测的最小间隔（秒）：任何配置都不允许低于 5 秒。
AUX_PROBE_MIN_INTERVAL_S = 5.0
#: 辅助源单次 HTTP 探测超时（秒）：只读、短超时、失败静默降级。
AUX_PROBE_TIMEOUT_S = 0.5
#: 单次读取 /api/state 响应体的字节上界。
AUX_PROBE_MAX_BYTES = 65536


# ----------------------------------------------------------------------
# 默认事件路径（与 integrations/agy-pet-bridge/agy_hook.py 保持一致）
# ----------------------------------------------------------------------
def default_config_dir() -> Path:
    """跨平台用户配置目录下的桌宠数据目录。"""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / APP_DIR_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_DIR_NAME


def legacy_events_path() -> Path:
    """旧版默认事件文件路径（未显式覆盖时兼容只读消费）。"""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / LEGACY_APP_DIR_NAME / EVENTS_FILE_NAME
    if sys.platform == "darwin":
        return (
            Path.home()
            / "Library"
            / "Application Support"
            / LEGACY_APP_DIR_NAME
            / EVENTS_FILE_NAME
        )
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / LEGACY_APP_DIR_NAME / EVENTS_FILE_NAME


def resolve_events_path(
    override: str | os.PathLike[str] | None = None,
    env: dict[str, str] | None = None,
) -> Path:
    """事件文件路径：显式覆盖 > ``DSH_PET_AGY_EVENTS`` > 跨平台默认路径。"""
    if override:
        return Path(override).expanduser()
    environ = os.environ if env is None else env
    raw = str(environ.get(ENV_EVENTS_PATH) or "").strip()
    if raw:
        return Path(raw).expanduser()
    return default_config_dir() / EVENTS_FILE_NAME


# ----------------------------------------------------------------------
# AGY 事件 → 统一状态映射
# ----------------------------------------------------------------------
AGY_STATE_WORKING = "working"
AGY_STATE_ATTENTION = "attention"
AGY_STATE_ERROR = "error"
AGY_STATE_SUCCESS = "success"
AGY_STATE_IDLE = "idle"

_CANON_SEPARATORS_RE = re.compile(r"[\s\-_/]+")

# 键统一去掉空白/下划线/连字符/斜杠并小写：PreToolUse、pre_tool_use、pre-tool-use
# 都归一到 "pretooluse"；waiting_approval 归一到 "waitingapproval"。
_AGY_STATE_BY_KEY: dict[str, str] = {
    # 工作中
    "pretooluse": AGY_STATE_WORKING,
    "posttooluse": AGY_STATE_WORKING,
    "beforetool": AGY_STATE_WORKING,
    "aftertool": AGY_STATE_WORKING,
    "thinking": AGY_STATE_WORKING,
    "tool": AGY_STATE_WORKING,
    "working": AGY_STATE_WORKING,
    "running": AGY_STATE_WORKING,
    "userpromptsubmit": AGY_STATE_WORKING,
    # 待确认
    "approval": AGY_STATE_ATTENTION,
    "waitingapproval": AGY_STATE_ATTENTION,
    "ask": AGY_STATE_ATTENTION,
    "attention": AGY_STATE_ATTENTION,
    "question": AGY_STATE_ATTENTION,
    # 报错
    "error": AGY_STATE_ERROR,
    "failed": AGY_STATE_ERROR,
    "failure": AGY_STATE_ERROR,
    # 完成
    "stop": AGY_STATE_SUCCESS,
    "completed": AGY_STATE_SUCCESS,
    "complete": AGY_STATE_SUCCESS,
    "done": AGY_STATE_SUCCESS,
    "success": AGY_STATE_SUCCESS,
    # 待机
    "idle": AGY_STATE_IDLE,
    "sleeping": AGY_STATE_IDLE,
    "sessionstart": AGY_STATE_IDLE,
    "sessionend": AGY_STATE_IDLE,
}

# 事件名可能出现在这些字段里（agy_hook 写 event；AGY 原生 hook JSON 可能是
# hook_event_name / type）。
_EVENT_NAME_FIELDS = (
    "event", "hook_event_name", "hookEventName", "event_name", "eventName", "type", "name",
)
_TOOL_FIELDS = ("tool", "tool_name", "toolName")
_MESSAGE_FIELDS = ("message", "text", "summary", "reason")


def _canonical_key(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return _CANON_SEPARATORS_RE.sub("", value.strip().lower())


def _first_text(event: dict, fields: tuple[str, ...]) -> str:
    for field in fields:
        value = event.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def map_agy_event_to_state(event: dict) -> Optional[dict[str, Any]]:
    """把一条 AGY 事件映射为统一状态字典；无法识别返回 ``None``。

    识别顺序：显式 ``state`` 字段优先，其次事件名（``event`` /
    ``hook_event_name`` / ``type`` 等）。事件名大小写与分隔符不敏感。
    返回::

        {"agent": "agy", "state": "working|attention|error|success|idle",
         "event": "<原始事件名>", "tool": "<工具名或空串>",
         "message": "<消息或空串>", ["ts": ...]}

    ``success`` 虽是 AGY 的「完成」口径（不在通用 ``VALID_STATES`` 里），但
    ``AgentLinkManager._on_agent_state`` 的原始状态流明确接收 ``success`` 并
    排定完成确认，因此这里沿用 ``success`` 而不是 ``attention``。
    """
    if not isinstance(event, dict):
        return None
    event_name = _first_text(event, _EVENT_NAME_FIELDS)
    raw_state = event.get("state")
    mapped_state = _AGY_STATE_BY_KEY.get(_canonical_key(raw_state))
    if mapped_state is None:
        mapped_state = _AGY_STATE_BY_KEY.get(_canonical_key(event_name))
    if mapped_state is None:
        return None
    tool = _first_text(event, _TOOL_FIELDS)
    message = _first_text(event, _MESSAGE_FIELDS)
    result: dict[str, Any] = {
        "agent": AGY_AGENT,
        "state": mapped_state,
        "event": event_name or str(raw_state or "").strip(),
        "tool": tool,
        "message": message,
    }
    ts = event.get("ts")
    if ts in (None, ""):
        ts = event.get("timestamp")
    if ts not in (None, ""):
        result["ts"] = ts
    return result


# ----------------------------------------------------------------------
# 可选辅助源：runtime_server.json → /api/state
# ----------------------------------------------------------------------
def runtime_server_file() -> Path:
    return Path.home() / RUNTIME_SERVER_RELPATH


def _normalize_state_url(raw: Any) -> str:
    url = str(raw or "").strip()
    if not url:
        return ""
    if url.isdigit():
        return f"http://127.0.0.1:{int(url)}/api/state"
    if not url.startswith(("http://", "https://")):
        return ""
    if url.rstrip("/").endswith("/api/state"):
        return url
    return url.rstrip("/") + "/api/state"


def _url_from_runtime_server(path: Path) -> str:
    """从 runtime_server.json 解析 ``/api/state`` 地址；缺失/非法返回空串。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return ""
    if not isinstance(data, dict):
        return ""
    for field in ("url", "state_url", "endpoint"):
        value = data.get(field)
        if isinstance(value, str) and value.strip():
            normalized = _normalize_state_url(value)
            if normalized:
                return normalized
    port = data.get("port") or data.get("http_port") or data.get("state_port")
    if port is None and isinstance(data.get("server"), dict):
        port = data["server"].get("port")
    try:
        port_num = int(port)
    except (TypeError, ValueError):
        return ""
    if not 0 < port_num < 65536:
        return ""
    host = data.get("host") or data.get("bind") or "127.0.0.1"
    if not isinstance(host, str) or not host.strip():
        host = "127.0.0.1"
    host = host.strip()
    if host in ("0.0.0.0", "::", "[::]"):
        host = "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port_num}/api/state"


_LOCAL_HTTP_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


# ----------------------------------------------------------------------
# AgyMonitor
# ----------------------------------------------------------------------
class AgyMonitor(BaseAgentMonitor):
    """Antigravity (AGY) 监视器。

    主数据源为本地 JSONL 事件文件（``ByteOffsetTailer`` 有界增量读取，启动首轮
    跳过历史内容防止重放）；可选辅助源为 runtime_server 的 ``/api/state``。
    ``agent_key`` 默认 ``"agy"``，可由 ``AgentLinkManager`` 按
    ``AgyMonitor("agy", config_dir, parent)`` 直接构造。
    """

    def __init__(
        self,
        agent_key: str = AGY_AGENT,
        config_dir: Path | str | None = None,
        parent=None,
        *,
        events_path: str | os.PathLike[str] | None = None,
        state_url: str | None = None,
        aux_probe_interval_s: float = AUX_PROBE_MIN_INTERVAL_S,
    ) -> None:
        key = agent_key or AGY_AGENT
        cfg_dir = Path(config_dir) if config_dir is not None else default_config_dir()
        super().__init__(key, cfg_dir, parent)
        # 覆盖基类默认的 config_dir/agent-events/<agent>.jsonl 位置。
        self.events_file = resolve_events_path(events_path)
        self.events_dir = self.events_file.parent
        self._tailer = ByteOffsetTailer(self.events_file)
        self._legacy_tailer = None
        if not events_path and not str(os.environ.get(ENV_EVENTS_PATH) or "").strip():
            self._legacy_tailer = ByteOffsetTailer(legacy_events_path())
        # 事件目录是桌宠自己的数据目录（与钩子写入位置一致），启动时创建。
        self._mkdir_on_start = True
        self._poll_lock = threading.RLock()
        self._state_url = str(
            state_url or os.environ.get(ENV_STATE_URL) or ""
        ).strip()
        try:
            interval = float(aux_probe_interval_s)
        except (TypeError, ValueError):
            interval = AUX_PROBE_MIN_INTERVAL_S
        if interval != interval:  # NaN
            interval = AUX_PROBE_MIN_INTERVAL_S
        # 低频下限硬约束：任何配置都不得低于 5 秒。
        self._aux_interval_s = max(AUX_PROBE_MIN_INTERVAL_S, interval)
        self._aux_last_probe: float | None = None
        self._last_state = ""
        self._last_jsonl_event_at = 0.0

    # ------------------------------------------------------------ 生命周期
    def start(self) -> bool:
        self._aux_last_probe = None
        self._last_state = ""
        self._last_jsonl_event_at = 0.0
        if (
            self._legacy_tailer is not None
            and not (self._worker is not None and self._worker.is_alive())
        ):
            self._legacy_tailer.reset()
        try:
            ok = super().start()
        except Exception:
            log.exception("AGY 监视器启动失败 (%s)", self.events_file)
            return False
        if ok:
            log.info("Agent 监视器 [%s] 已启动 (%s)", self.agent_key, self.events_file)
        return ok

    # ------------------------------------------------------------ 轮询
    def poll(self) -> list[str]:
        """同步读取一轮，返回本轮映射出的状态列表（测试/外部调度入口）。"""
        return self._poll()

    def _poll(self, gen: int | None = None) -> list[str]:
        emit_gen = self._emit_gen if gen is None else gen
        emitted: list[str] = []
        with self._poll_lock:
            lines = self._tailer.read_new_lines_with_cursors()
            if self._legacy_tailer is not None:
                lines.extend(self._legacy_tailer.read_new_lines_with_cursors())
            for line, cursor in lines:
                try:
                    data = json.loads(line)
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                nested = data.get("data")
                if isinstance(nested, dict):
                    flattened = dict(data)
                    flattened.update(nested)
                    data = flattened
                try:
                    if self._is_duplicate_delivery(data, cursor):
                        continue
                    state = self._handle_record(data, emit_gen)
                except Exception:
                    log.debug("AGY 事件处理失败，跳过该行", exc_info=True)
                    continue
                if state:
                    emitted.append(state)
        # 辅助源探测在锁外执行，且绝不在 GUI 主线程发起（见 _maybe_probe_aux）。
        aux_state = self._maybe_probe_aux()
        if aux_state and aux_state != self._last_state:
            self._last_state = aux_state
            try:
                self._emit_state(aux_state, emit_gen)
                emitted.append(aux_state)
            except Exception:
                log.debug("AGY 辅助状态发射失败", exc_info=True)
        return emitted

    def _handle_record(self, data: dict, emit_gen: int) -> str:
        mapped = map_agy_event_to_state(data)
        if not mapped:
            return ""
        state = str(mapped["state"])
        self._last_jsonl_event_at = time.monotonic()
        self._last_state = state
        try:
            self._emit(self.raw_record, (self.agent_key, data))
        except Exception:
            log.debug("AGY raw_record 发射失败", exc_info=True)
        tool = str(mapped.get("tool") or "")
        if tool:
            try:
                self._emit_tool(tool, emit_gen)
            except Exception:
                log.debug("AGY activity 发射失败", exc_info=True)
        self._emit_state(state, emit_gen)
        return state

    # ------------------------------------------------------------ 可选辅助源
    def _aux_state_url(self) -> str:
        if self._state_url:
            override = _normalize_state_url(self._state_url)
            if override:
                return override
        return _url_from_runtime_server(runtime_server_file())

    def _maybe_probe_aux(self) -> str:
        """worker 线程内低频只读探测 ``/api/state``；任何异常静默降级为空串。"""
        if threading.current_thread() is threading.main_thread():
            # 手动 poll() 可能跑在 Qt 主线程：绝不在这里做网络 IO。
            return ""
        now = time.monotonic()
        if (
            self._aux_last_probe is not None
            and now - self._aux_last_probe < self._aux_interval_s
        ):
            return ""
        self._aux_last_probe = now
        try:
            url = self._aux_state_url()
            if not url:
                return ""
            request = urllib.request.Request(
                url, headers={"Accept": "application/json"}, method="GET",
            )
            with _LOCAL_HTTP_OPENER.open(request, timeout=AUX_PROBE_TIMEOUT_S) as response:
                status = getattr(response, "status", None)
                if status is None:
                    getcode = getattr(response, "getcode", None)
                    status = getcode() if callable(getcode) else 200
                if status != 200:
                    return ""
                raw = response.read(AUX_PROBE_MAX_BYTES)
            payload = json.loads(raw.decode("utf-8", errors="replace"))
            if not isinstance(payload, dict):
                return ""
            if not payload.get("state") and payload.get("status") is not None:
                payload = dict(payload)
                payload["state"] = payload.get("status")
            mapped = map_agy_event_to_state(payload)
            if not mapped:
                return ""
            # 主数据源优先：最近一个探测周期内 JSONL 有新事件时不覆盖其状态。
            if now - self._last_jsonl_event_at < self._aux_interval_s:
                return ""
            return str(mapped["state"])
        except Exception:
            log.debug("AGY /api/state 辅助探测失败（静默降级）", exc_info=True)
            return ""
