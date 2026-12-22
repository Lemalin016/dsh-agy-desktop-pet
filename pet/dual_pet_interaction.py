# -*- coding: utf-8 -*-
"""双宠全桌面零 Token 互动引擎（Wave 0 Chunk B）。

纯 Python、零 Qt、零网络、零模型调用：只产出「哪只宠物、说什么、延迟多久」
的本地互动指令，由 ``OverlayShell`` 等宿主直接消费并弹出气泡。

两类本地互动：
1. :meth:`DualPetInteractionEngine.on_collision` —— 两只桌宠真碰撞时，
   按无序槽位对 ``(min(slot_a, slot_b), max(slot_a, slot_b))`` 冷却节流，
   返回两条有序气泡指令（第二只延迟 900ms）。其中大肥鱼
   （``shenshen`` / ``dsh`` / ``dsh1``）↔ 极其猫（``gemini``）使用内置的
   14 组专属互怼/贴贴对话；其余角色对使用通用趣味对话。
2. :meth:`DualPetInteractionEngine.on_agent_event` —— DSH / AGY 任一状态源
   进入 ``approval`` / ``error`` / ``done`` 时，按 ``(source_agent, state)``
   冷却节流，让绑定到**另一个**状态源的伙伴宠弹出一条响应气泡。槽位绑定源
   经 :func:`resolve_slot_agent_source` 解析（``"auto"`` 按角色 id 推断）。

本模块刻意保持零 Qt（不 import ``pet_sprite`` / 任何 PySide6 模块），所有
时间判断走可注入的 ``clock`` 或显式 ``now``，便于单测不 sleep 地推进冷却窗。
"""

from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

__all__ = [
    "DualPetInteractionEngine",
    "resolve_slot_agent_source",
    "FISH_CHARACTER_IDS",
    "CAT_MARKER",
    "COLLISION_BUBBLE_DELAY_MS",
    "DEFAULT_COLLISION_COOLDOWN_SECS",
    "DEFAULT_AGENT_COOLDOWN_SECS",
]

# 角色归类（与 resolve_slot_agent_source 的 auto 规则同源）
FISH_CHARACTER_IDS = frozenset({"shenshen", "dsh", "dsh1"})
CAT_MARKER = "gemini"

# 冷却与气泡时序默认值
DEFAULT_COLLISION_COOLDOWN_SECS = 0.8
DEFAULT_AGENT_COOLDOWN_SECS = 15.0
COLLISION_BUBBLE_DELAY_MS = 900

_AGENT_SOURCES = frozenset({"dsh", "agy"})
_AGENT_EVENT_STATES = frozenset({"approval", "error", "done"})
_AGENT_SOURCE_LABELS = {"dsh": "大肥鱼", "agy": "极其猫"}

# 大肥鱼 ↔ 极其猫专属对话：(大肥鱼台词, 极其猫台词)，共 14 组（>10）
_FISH_CAT_EXCHANGES: Tuple[Tuple[str, str], ...] = (
    ("哎呀！极其猫，你又踩着本鱼的尾巴啦！",
     "明明是你在本喵的领地里横着漂，撞上来还怪我？"),
    ("让让让让，本鱼赶着去干饭！",
     "干饭？你刚才撞得本喵差点把毛都吓直了，赔罐头！"),
    ("嗨呀，这不是缘分让我们撞了个满怀嘛～",
     "缘分？本喵只看见一条胖鱼在碰瓷。"),
    ("哇！极其猫，你是不是偷偷又胖了一圈？",
     "是毛蓬松！还有，你肚子上的肉先收一收再说话。"),
    ("贴贴！今天的鱼腥味限定抱抱，不收钱～",
     "走开走开！本喵的毛要被你蹭湿了啦！"),
    ("报告！本鱼申请在猫猫旁边躺平三分钟。",
     "申请驳回——除非你先把刚才撞乱的本喵的胡须扶正。"),
    ("你这一撞，把本鱼脑子里的摸鱼计划都撞出来了！",
     "哦？说来听听，本喵考虑要不要一起摸。"),
    ("咕噜咕噜……撞得本鱼肚子都叫了。",
     "正好，本喵也饿了，你说这算不算碰撞出的一顿饭？"),
    ("极其猫！你走路不看路的吗，本鱼差点被你撞飞！",
     "本喵是优雅地路过，是你自己游得太圆了。"),
    ("嘿嘿，撞一下代表友好，再来一下代表特别喜欢！",
     "停！本喵只允许一下——最多一下半！"),
    ("本鱼宣布，这里从今天起改名叫鱼猫相撞角！",
     "谁要跟你组什么相撞角，本喵只是路过顺便撞了你一下。"),
    ("哎哟喂，闪着本鱼的腰了，补偿补偿！",
     "碰瓷鱼……行吧，本喵分你半块小鱼干，不许再撞了。"),
    ("检测到毛茸茸障碍物一枚，本鱼决定就地蹭一蹭。",
     "检测到油腻障碍物一枚，本喵决定……算了，就让你蹭一下吧。"),
    ("今天的碰撞能量已送达，请极其猫签收～",
     "签收完毕，回礼一爪子，请大肥鱼查收。"),
)

# 通用角色对对话：(槽位角色 A 台词, 槽位角色 B 台词)
_GENERIC_EXCHANGES: Tuple[Tuple[str, str], ...] = (
    ("咦？撞到啦！", "嘿嘿，撞一下就当打过招呼啦～"),
    ("哎呀，站稳站稳，差点滚成一团！", "没事没事，我扶着……不对，你怎么更重了！"),
    ("这位朋友，你是不是偷偷跟着我？", "才没有！明明是缘分把我们挤到一块儿了。"),
    ("嘘——你听，这是不是友谊的碰撞声？", "我只听见啪的一声，还有你肚子在叫。"),
    ("让一让让一让……哎，来不及了！", "来不及就一起弹开呗，一二三——"),
    ("碰到你啦，今天的运气是不是要变好？", "那必须的，撞一下算是互相沾沾喜气！"),
)

# 跨 Agent 状态联动台词：键 (source_agent, state)，占位符 {src}=状态源伙伴，
# {me}=响应伙伴。全部为本地静态文案，不调用任何模型。
_AGENT_RESPONSE_LINES: Dict[Tuple[str, str], Tuple[str, ...]] = {
    ("dsh", "approval"): (
        "主人快批！{src}还卡在审批队列里呢，{me}先替它催一催～",
        "叮咚！{src}举着小牌子等主人点同意啦，{me}在旁边陪你一起等！",
        "主人主人，{src}的审批条要凉啦，快看一眼嘛～{me}都替它着急了！",
        "审批！审批！{me}喊三声：主人快点点允许，{src}等着开工呢！",
    ),
    ("agy", "approval"): (
        "主人看这里！{src}在等审批呢，{me}帮你把提醒送到眼前啦～",
        "喂喂主人，{src}卡在审批这一步啦，{me}先给你腾个手，快点一下～",
        "{src}的审批灯闪呀闪，{me}也跟着眨眼睛：主人快批嘛！",
        "主人，{src}递来一张审批小纸条，{me}替它念出来：请、点、允、许～",
    ),
    ("dsh", "error"): (
        "{src}报错啦……别慌，{me}先给你顺顺毛，咱们一起看看日志。",
        "滴——{src}亮红灯了！{me}揣着小板凳来围观……顺便陪你一起修。",
        "哎呀，{src}出错啦。{me}递上热茶一杯：先深呼吸，再看报错那一行～",
        "{src}今天也有小情绪了，{me}决定先安慰，再吃瓜：主人，咱们能搞定的！",
    ),
    ("agy", "error"): (
        "{src}报错啦……{me}先抱抱主人，再看看日志，不急不急～",
        "滴——{src}又闹脾气了！{me}端着瓜坐过来：说吧，这次是哪里不对？",
        "主人别皱眉！{src}出错只是小插曲，{me}陪你一起把它捋顺。",
        "{src}的信号变红啦，{me}替它小声说：对不起嘛，主人帮我看看日志好不好～",
    ),
    ("dsh", "done"): (
        "{src}收工啦！{me}宣布：现在开始是贴贴和干饭时间～",
        "叮！{src}说它搞定啦，{me}先替主人鼓个掌！",
        "做得好呀{src}！{me}决定奖它……一个不撞它的抱抱！",
        "{src}任务完成，{me}申请原地打滚三圈庆祝一下！",
    ),
    ("agy", "done"): (
        "{src}顺利完成！{me}给它记一功，也给主人记一大功～",
        "叮咚，{src}收工啦！{me}凑过来问问：接下来是不是可以摸鱼了？",
        "耶！{src}搞定啦，{me}已经替它把庆祝的小旗子挥起来了！",
        "{src}漂亮收尾，{me}批准自己蹭到主人身边休息五分钟～",
    ),
}

_AGENT_OTHER_SOURCE = {"dsh": "agy", "agy": "dsh"}


def _normalize_id(value: Any) -> str:
    return str(value or "").strip().lower()


def _is_fish_character(character_id: Any) -> bool:
    return _normalize_id(character_id) in FISH_CHARACTER_IDS


def _is_cat_character(character_id: Any) -> bool:
    return CAT_MARKER in _normalize_id(character_id)


def _character_label(character_id: Any) -> str:
    """响应气泡里的说话者称呼（{me}）：认得出的角色用本名，否则用通用称呼。"""
    if _is_fish_character(character_id):
        return "大肥鱼"
    if _is_cat_character(character_id):
        return "极其猫"
    return "小伙伴"


def resolve_slot_agent_source(character_id: str, configured_source: str = "auto") -> str:
    """解析某个槽位绑定的 Agent 状态源。

    - ``configured_source`` 为 ``"dsh"`` / ``"agy"`` / ``"none"`` 时直接返回
      （做去空白、小写归一，但返回值一定是这三个规范字面量）；
    - 为 ``"auto"`` 时按角色 id 推断：含 ``gemini`` → ``"agy"``；
      ``shenshen`` / ``dsh`` / ``dsh1`` → ``"dsh"``；其余 → ``"any"``；
    - 其余未知配置值按 ``"any"`` 处理（不绑定到任何状态源）。
    """
    configured = _normalize_id(configured_source)
    if configured in ("dsh", "agy", "none"):
        return configured
    if configured != "auto":
        return "any"
    cid = _normalize_id(character_id)
    if CAT_MARKER in cid:
        return "agy"
    if cid in FISH_CHARACTER_IDS:
        return "dsh"
    return "any"


class DualPetInteractionEngine:
    """本地双宠互动引擎：碰撞互怼 + 跨 Agent 状态联动，零 Token。

    Parameters
    ----------
    enabled:
        总开关；为 ``False`` 时两个入口都立即返回 ``[]``，不推进轮换也不记冷却。
        collision_cooldown:
            同一无序槽位对两次碰撞互动的冷却秒数（默认 0.8s，仅防单次接触
            多帧连发，不制造用户感知的长冷却）。
    agent_cooldown:
        同一 ``(source_agent, state)`` 两次联动响应的冷却秒数（默认 15s）。
    clock:
        单调时钟（默认 ``time.monotonic``），单测可注入假钟。
    """

    def __init__(
        self,
        *,
        enabled: bool = True,
        collision_cooldown: float = DEFAULT_COLLISION_COOLDOWN_SECS,
        agent_cooldown: float = DEFAULT_AGENT_COOLDOWN_SECS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.enabled = bool(enabled)
        self.collision_cooldown = max(0.0, float(collision_cooldown))
        self.agent_cooldown = max(0.0, float(agent_cooldown))
        self._clock = clock if callable(clock) else time.monotonic
        # 冷却记账
        self._collision_last: Dict[Tuple[int, int], float] = {}
        self._agent_last: Dict[Tuple[str, str], float] = {}
        # 台词轮换游标（key -> 下一次要用的下标）
        self._cursor: Dict[str, int] = {}

    # ------------------------------------------------------------ 公共工具
    resolve_slot_agent_source = staticmethod(resolve_slot_agent_source)

    def set_enabled(self, enabled: bool) -> None:
        """运行时热切总开关（不改动既有冷却记账）。"""
        self.enabled = bool(enabled)

    def reset(self) -> None:
        """清空冷却与轮换状态（供开关重开 / 测试复位使用）。"""
        self._collision_last.clear()
        self._agent_last.clear()
        self._cursor.clear()

    # ------------------------------------------------------------ 冷却判定
    def _now(self, now: Optional[float]) -> float:
        return float(self._clock() if now is None else now)

    @staticmethod
    def _in_cooldown(last: Optional[float], now: float, cooldown: float) -> bool:
        if last is None or cooldown <= 0.0:
            return False
        elapsed = now - last
        # 时钟回拨（elapsed < 0）不视为冷却中，按新事件处理并重置时间戳
        return 0.0 <= elapsed < cooldown

    def _next_line(self, key: str, lines: Tuple[Any, ...]) -> Any:
        if not lines:
            return None
        index = self._cursor.get(key, 0) % len(lines)
        self._cursor[key] = (index + 1) % len(lines)
        return lines[index]

    @staticmethod
    def _collision_pair_key(slot_a: int, slot_b: int) -> Tuple[int, int]:
        try:
            return (min(int(slot_a), int(slot_b)), max(int(slot_a), int(slot_b)))
        except (TypeError, ValueError):
            return (id(slot_a), id(slot_b))

    # ------------------------------------------------------------ 碰撞互动
    def on_collision(
        self,
        slot_a: int,
        char_a: str,
        slot_b: int,
        char_b: str,
        now: Optional[float] = None,
        commit: bool = True,
    ) -> List[Dict[str, Any]]:
        """一次宠物碰撞 → 两条有序气泡指令；冷却中 / 关闭 / 同槽位返回 ``[]``。

        冷却键是无序槽位对 ``(min(slot_a, slot_b), max(slot_a, slot_b))``：
        A 撞 B 与 B 撞 A 共享同一个冷却窗。返回顺序固定为先 ``slot_a``
        （``delay_ms=0``）再 ``slot_b``（``delay_ms=900``），台词按角色归属
        分配（大肥鱼↔极其猫交换时，哪怕大肥鱼在 slot_b，它的台词也发给它）。

        ``commit=False`` 时只按当前冷却判断是否放行并返回指令，不写入冷却
        时间戳；调用方确认气泡成功上屏后再调用 :meth:`commit_collision`
        记账，避免气泡被遮挡丢弃时白白吃掉防抖/冷却。
        """
        if not self.enabled or slot_a == slot_b:
            return []
        now_ts = self._now(now)
        pair_key = self._collision_pair_key(slot_a, slot_b)
        last = self._collision_last.get(pair_key)
        if self._in_cooldown(last, now_ts, self.collision_cooldown):
            return []

        fish_a = _is_fish_character(char_a)
        fish_b = _is_fish_character(char_b)
        cat_a = _is_cat_character(char_a) and not fish_a
        cat_b = _is_cat_character(char_b) and not fish_b

        if (fish_a and cat_b) or (fish_b and cat_a):
            fish_line, cat_line = self._next_line("fish_cat", _FISH_CAT_EXCHANGES)
            if fish_a:
                text_a, text_b = fish_line, cat_line
            else:
                text_a, text_b = cat_line, fish_line
        else:
            text_a, text_b = self._next_line("generic", _GENERIC_EXCHANGES)

        if commit:
            self._collision_last[pair_key] = now_ts
        return [
            {"slot": slot_a, "text": text_a, "delay_ms": 0},
            {"slot": slot_b, "text": text_b, "delay_ms": COLLISION_BUBBLE_DELAY_MS},
        ]

    def commit_collision(
        self, slot_a: int, slot_b: int, now: Optional[float] = None,
    ) -> None:
        """确认某对槽位的碰撞气泡已成功上屏，记录其冷却时间戳。"""
        pair_key = self._collision_pair_key(slot_a, slot_b)
        self._collision_last[pair_key] = self._now(now)

    # ------------------------------------------------------------ 跨 Agent 状态联动
    def on_agent_event(
        self,
        source_agent: str,
        state: str,
        active_slots: Mapping[int, Tuple[str, str]],
        now: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """某状态源进入 ``approval`` / ``error`` / ``done`` → 另一个源的伙伴响应。

        ``active_slots``：``{slot: (character_id, configured_source)}``，
        ``configured_source`` 可以是显式 ``"dsh"/"agy"/"none"``、``"auto"``
        （经 :func:`resolve_slot_agent_source` 推断）或 ``"any"``。只有解析结果
        等于「另一个状态源」（DSH 事件 → AGY，AGY 事件 → DSH）的槽位会响应；
        同源、``"none"``、``"any"`` 和格式不合法的条目都跳过。

        冷却键为 ``(source_agent, state)``（默认 15s）：同一状态源同一状态的
        重复事件在窗口内静默，不同状态/不同状态源互不占用冷却。返回的指令
        按槽位号升序排列，``delay_ms`` 以 0 起步、每条递增 300ms 便于错峰。
        """
        if not self.enabled:
            return []
        source = _normalize_id(source_agent)
        event_state = _normalize_id(state)
        if source not in _AGENT_SOURCES or event_state not in _AGENT_EVENT_STATES:
            return []
        if not isinstance(active_slots, Mapping):
            return []

        now_ts = self._now(now)
        event_key = (source, event_state)
        last = self._agent_last.get(event_key)
        if self._in_cooldown(last, now_ts, self.agent_cooldown):
            return []

        expected_source = _AGENT_OTHER_SOURCE[source]
        lines = _AGENT_RESPONSE_LINES.get(event_key)
        if not lines:
            return []

        instructions: List[Dict[str, Any]] = []
        # 排序保证输出顺序稳定（槽位号可能混杂不可比较类型时退回 repr 排序）
        try:
            slot_items = sorted(active_slots.items(), key=lambda item: (0, int(item[0])))
        except (TypeError, ValueError):
            slot_items = sorted(active_slots.items(), key=lambda item: str(item[0]))

        src_label = _AGENT_SOURCE_LABELS.get(source, source)
        for slot, binding in slot_items:
            if not isinstance(binding, (tuple, list)) or len(binding) < 2:
                continue
            char_id, configured_source = binding[0], binding[1]
            resolved = self.resolve_slot_agent_source(char_id, configured_source)
            if resolved != expected_source:
                continue
            template = self._next_line(
                "agent:%s:%s" % (source, event_state), lines
            )
            text = str(template).format(src=src_label, me=_character_label(char_id))
            instructions.append({
                "slot": slot,
                "text": text,
                "delay_ms": len(instructions) * 300,
            })
        if not instructions:
            return []
        self._agent_last[event_key] = now_ts
        return instructions
