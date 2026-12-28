# -*- coding: utf-8 -*-
"""双宠全桌面零 Token 互动引擎（Wave 0 Chunk B）。

纯 Python、零 Qt、零网络、零模型调用：只产出「哪只宠物、说什么、延迟多久」
的本地互动指令，由 ``OverlayShell`` 等宿主直接消费并弹出气泡。

两类本地互动：
1. :meth:`DualPetInteractionEngine.on_collision` —— 两只桌宠真碰撞时，
   按无序槽位对 ``(min(slot_a, slot_b), max(slot_a, slot_b))`` 冷却节流，
    返回两条有序气泡指令（第二只延迟 900ms）。其中大肥鱼
    （``dsh`` / ``dsh1``）↔ 哈基米（``gemini``）与通用角色对
    各自拆分为贴贴池、互怼池、抢鼠标专属互怼池；按 ``impact_speed``（真实
    口径为 ``CollisionEvent.j``）与 ``context`` 选择语气，追逐鼠标时恒为互怼。
2. :meth:`DualPetInteractionEngine.on_agent_event` —— DSH / AGY 任一状态源
   进入 ``approval`` / ``error`` / ``done`` 时，按 ``(source_agent, state)``
   冷却节流，让绑定到**另一个**状态源的伙伴宠弹出一条响应气泡。槽位绑定源
    经 :func:`resolve_slot_agent_source` 解析（``"auto"`` 优先采用角色包
    manifest 的 ``default_agent_source``，未配置时才按旧包兼容映射推断）。

本模块刻意保持零 Qt（不 import ``pet_sprite`` / 任何 PySide6 模块），所有
时间判断走可注入的 ``clock`` 或显式 ``now``，便于单测不 sleep 地推进冷却窗。
"""

from __future__ import annotations

import math
import random
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from . import catalog

__all__ = [
    "DualPetInteractionEngine",
    "resolve_slot_agent_source",
    "bicker_probability",
    "pick_collision_mood",
    "FISH_CHARACTER_IDS",
    "CAT_CHARACTER_IDS",
    "CAT_MARKER",
    "COLLISION_BUBBLE_DELAY_MS",
    "DEFAULT_COLLISION_COOLDOWN_SECS",
    "DEFAULT_AGENT_COOLDOWN_SECS",
    "COLLISION_BICKER_LOW_J",
    "COLLISION_BICKER_HIGH_J",
    "COLLISION_BICKER_LOW_PROB",
    "COLLISION_BICKER_HIGH_PROB",
    "COLLISION_BICKER_CHASE_PROB",
]

# 角色归类（与 resolve_slot_agent_source 的 auto 规则同源）
FISH_CHARACTER_IDS = frozenset({"dsh", "dsh1"})
CAT_CHARACTER_IDS = frozenset({"gemini"})
CLAUDE_CHARACTER_IDS = frozenset({"claude"})
CAT_MARKER = "gemini"

# 冷却与气泡时序默认值
DEFAULT_COLLISION_COOLDOWN_SECS = 0.8
DEFAULT_AGENT_COOLDOWN_SECS = 15.0
COLLISION_BUBBLE_DELAY_MS = 900

# 碰撞语气概率映射（impact_speed = CollisionEvent.j，单位 px/s 的冲量量纲）：
# 轻碰 / 低速：15% 互怼、85% 贴贴；j >= 1200（默认质量下相对接近速度约
# 1320px/s 的猛甩撞击）：85% 互怼、15% 贴贴；中间线性平滑过渡。
COLLISION_BICKER_LOW_J = 120.0
COLLISION_BICKER_HIGH_J = 1200.0
COLLISION_BICKER_LOW_PROB = 0.15
COLLISION_BICKER_HIGH_PROB = 0.85
COLLISION_BICKER_CHASE_PROB = 1.0

_AGENT_SOURCES = frozenset({"dsh", "agy"})
_AGENT_EVENT_STATES = frozenset({"approval", "error", "done"})
_AGENT_SOURCE_LABELS = {"dsh": "大肥鱼", "agy": "极其猫"}
_VALID_RESOLVED_SOURCES = frozenset({"dsh", "agy", "claude", "any", "none"})

# 大肥鱼 ↔ 极其猫贴贴池（温柔 / 贴贴 / 蹭蹭）：(大肥鱼台词, 极其猫台词)
_FISH_CAT_CUDDLE_EXCHANGES: Tuple[Tuple[str, str], ...] = (
    ("哎呀，极其猫～本鱼不是故意撞上来的，是鱼鳍自己游过来想蹭蹭你。",
     "本喵勉强信你一次……那就轻轻蹭一下，不许把本喵的毛弄乱。"),
    ("极其猫，你身上暖乎乎的，本鱼能靠着你歇一会儿吗？",
     "可以是可以，但只许安静地靠，本喵的胡须还要晒太阳呢。"),
    ("嘿，撞个满怀正好，本鱼把今天的抱抱额度分你一半～",
     "本喵才不缺抱抱……不过你这条鱼挤过来的样子还挺暖和。"),
    ("极其猫，你的耳朵软乎乎的，本鱼用脑袋轻轻碰一下可以吗？",
     "就碰一下哦……本喵的耳朵可不是给你当枕头用的。"),
    ("贴着贴着，本鱼都快忘了自己是在水里还是在猫猫的毛毛里了。",
     "那就多待一会儿吧，本喵今天心情好，不赶你走。"),
    ("报告极其猫，本鱼申请和你贴贴充电五分钟！",
     "申请通过，本喵也顺便充个电……不许乱动，痒。"),
    ("刚才那一下撞得不疼吧？本鱼给你吹吹毛，呼——呼——",
     "本喵没事啦，倒是你，别把鱼腥味吹得本喵满鼻子都是。"),
    ("极其猫，我们并排晒会儿太阳吧，尾巴碰着尾巴就算和好啦。",
     "谁要跟你的鱼尾巴碰尾巴……好吧，就碰一下下。"),
    ("轻一点轻一点，本鱼只是想蹭蹭你的胡须，不是要撞翻你。",
     "本喵知道啦，你这么小心，本喵都不好意思伸爪子了。"),
    ("哇，软绵绵的！极其猫，你这里可以贴贴吗？",
     "这里可以……但你要乖乖的，本喵的毛刚梳好呢。"),
    ("撞到一起就是缘分，本鱼请你吃一口刚出炉的鱼形饼干～",
     "算你有良心，本喵收下了，分你一半当回礼。"),
    ("极其猫，今天也谢谢你在这里，本鱼蹭蹭你，就当说晚安啦。",
     "晚安，笨鱼……本喵就让你多蹭一会儿。"),
)

# 大肥鱼 ↔ 极其猫互怼池（互怼 / 炸毛 / 斗嘴）
_FISH_CAT_BICKER_EXCHANGES: Tuple[Tuple[str, str], ...] = (
    ("哎呀！极其猫，你又踩着本鱼的尾巴啦！",
     "明明是你在本喵的领地里横着漂，撞上来还怪我？"),
    ("让让让让，本鱼赶着去干饭！",
     "干饭？你刚才撞得本喵差点把毛都吓直了，赔罐头！"),
    ("嗨呀，这不是缘分让我们撞了个满怀嘛～",
     "缘分？本喵只看见一条胖鱼在碰瓷。"),
    ("哇！极其猫，你是不是偷偷又胖了一圈？",
     "是毛蓬松！还有，你肚子上的肉先收一收再说话。"),
    ("你这一撞，把本鱼脑子里的摸鱼计划都撞出来了！",
     "哦？说来听听，本喵考虑要不要一起摸。"),
    ("极其猫！你走路不看路的吗，本鱼差点被你撞飞！",
     "本喵是优雅地路过，是你自己游得太圆了。"),
    ("哎哟喂，闪着本鱼的腰了，补偿补偿！",
     "碰瓷鱼……行吧，本喵分你半块小鱼干，不许再撞了。"),
    ("今天的碰撞能量已送达，请极其猫签收～",
     "签收完毕，回礼一爪子，请大肥鱼查收。"),
    ("大肥鱼！你撞得本喵的毛都炸起来了，站好别跑！",
     "本鱼才没跑，是极其猫你自己炸毛像一团蒲公英。"),
    ("本鱼警告你，再撞一下本鱼就要翻肚皮抗议了！",
     "翻肚皮？本喵正好看看你是不是在装死碰瓷。"),
    ("极其猫，你是不是把本鱼当保龄球了？撞得本鱼七荤八素！",
     "保龄球哪有这么圆，本喵看你是颗会游泳的汤圆。"),
    ("刚才那一下是宣战吗？本鱼可不会让着极其猫！",
     "宣战就宣战，本喵的爪子早就痒了——先让你三招。"),
)

# 大肥鱼 ↔ 极其猫抢鼠标专属互怼池（抢光标 / 逗猫棒 / 别挡路）
_FISH_CAT_CURSOR_CHASE_EXCHANGES: Tuple[Tuple[str, str], ...] = (
    ("极其猫！你挡在光标前面干嘛，本鱼要追不上了！",
     "本喵就爱趴在光标上，有本事你从本喵旁边绕过去呀。"),
    ("别抢别抢！那个跳来跳去的小点是本鱼的逗猫棒！",
     "什么你的逗猫棒，明明是主人给本喵准备的移动玩具，让开！"),
    ("极其猫你慢点跑，本鱼跟着光标都快游成陀螺了！",
     "追不上就认输嘛，本喵可是盯着那个小箭头长大的。"),
    ("喂喂，别挡路！本鱼要扑光标，你毛茸茸的一团卡在中间算怎么回事！",
     "本喵偏要挡，谁让你刚才撞得本喵差点从桌上滑下去。"),
    ("本鱼宣布，从现在起光标归本鱼管，极其猫去追别的！",
     "本喵否决！光标在哪里本喵就在哪里，你这胖鱼挤不进来的。"),
    ("你爪子别按着光标，本鱼点不到啦！",
     "本喵没按，本喵只是在帮主人试试鼠标灵不灵——顺便挡你一下。"),
    ("极其猫，我们这样撞来撞去，追鼠标追成了斗鸡场！",
     "还不是你非要跟本喵抢那根看不见的逗猫棒，快点让路！"),
    ("追光标就追光标，你突然刹住撞本鱼干嘛！",
     "本喵是在急转弯，是你这条胖鱼自己没刹住贴上来的。"),
)

# 通用角色贴贴池：(槽位角色 A 台词, 槽位角色 B 台词)
_GENERIC_CUDDLE_EXCHANGES: Tuple[Tuple[str, str], ...] = (
    ("轻轻撞了一下，就当互相打个招呼吧～", "好呀，那我也轻轻回碰一下，今天也要开开心心的。"),
    ("哎呀，撞到你啦，没撞疼吧？", "不疼不疼，正好靠一下，你的肩膀还挺暖的。"),
    ("贴贴一下，把今天的坏心情都撞走～", "那我可要多贴一会儿，把好运都蹭给你。"),
    ("这么巧在这里碰到你，蹭蹭～", "嘿嘿，我也正想找你待一会儿呢。"),
    ("撞一下，交换一个软乎乎的抱抱。", "成交！再附赠一个靠靠，不许推开我。"),
    ("慢点慢点，我们轻轻挨着就好，别弹开啦。", "好，那就挨着站一会儿，像两朵并排的小云。"),
)

# 通用角色互怼池
_GENERIC_BICKER_EXCHANGES: Tuple[Tuple[str, str], ...] = (
    ("喂喂，走路看着点，撞到我了！", "是你自己横冲直撞，还好意思怪我？"),
    ("哎呀，撞得我眼冒金星，你赔！", "赔什么赔，明明是你不看路，我这还疼着呢。"),
    ("别挤啦，这里明明是我先站的！", "先站到就算你的？我还说是你先撞过来的呢。"),
    ("你是不是故意的？撞完还装没事！", "谁装了，你自己站不稳还要赖我，哼。"),
    ("让一让让一让，别挡我路！", "路这么宽偏往我身上撞，你才该让一让。"),
    ("再撞一下我可要炸毛了！", "炸就炸，谁怕谁，刚才那下还没跟你算账呢。"),
)

# 通用角色抢鼠标专属互怼池
_GENERIC_CURSOR_CHASE_EXCHANGES: Tuple[Tuple[str, str], ...] = (
    ("让开让开，你挡住我追鼠标了！", "什么叫我挡路，是你在光标前面挤来挤去！"),
    ("别抢光标，那是我先看到的！", "先看到又怎样，有本事追上去别撞我呀。"),
    ("喂，你踩到鼠标指针了，快挪开！", "我是在帮主人按住它，你才别在旁边瞎扑腾。"),
    ("追光标就好好追，别横着挡道！", "路就这么点宽，你自己撞上来还怪我挡路？"),
    ("我宣布，这根逗猫棒归我了！", "谁同意了？光标明明在往我这边跑，你快让开！"),
    ("停停停，我们撞成一团还怎么抢光标！", "那还不快让路，再磨蹭光标都跑到屏幕边上了！"),
)

# 缺省参数兼容轮换池：仅在未显式注入 rng 且 impact_speed<=0 / normal 时使用，
# 由显式双池组合成原来的 14 组（鱼猫）与 6 组（通用）确定性轮换。
_FISH_CAT_LEGACY_EXCHANGES: Tuple[Tuple[str, str], ...] = (
    _FISH_CAT_CUDDLE_EXCHANGES[:7] + _FISH_CAT_BICKER_EXCHANGES[:7]
)
_GENERIC_LEGACY_EXCHANGES: Tuple[Tuple[str, str], ...] = (
    _GENERIC_CUDDLE_EXCHANGES[:3] + _GENERIC_BICKER_EXCHANGES[:3]
)

_FISH_CAT_POOLS: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "cuddle": _FISH_CAT_CUDDLE_EXCHANGES,
    "bicker": _FISH_CAT_BICKER_EXCHANGES,
    "cursor_chase": _FISH_CAT_CURSOR_CHASE_EXCHANGES,
}
_GENERIC_POOLS: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "cuddle": _GENERIC_CUDDLE_EXCHANGES,
    "bicker": _GENERIC_BICKER_EXCHANGES,
    "cursor_chase": _GENERIC_CURSOR_CHASE_EXCHANGES,
}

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
    return _normalize_id(character_id) in CAT_CHARACTER_IDS


def _character_label(character_id: Any) -> str:
    """响应气泡里的说话者称呼（{me}）：认得出的角色用本名，否则用通用称呼。"""
    if _is_fish_character(character_id):
        return "大肥鱼"
    if _is_cat_character(character_id):
        return "极其猫"
    return "小伙伴"


def _normalize_context(context: Any) -> str:
    return _normalize_id(context) or "normal"


def _coerce_speed(value: Any) -> float:
    try:
        speed = float(value)
    except (TypeError, ValueError):
        return 0.0
    if math.isnan(speed):
        return 0.0
    return speed


def _clamp_probability(value: Any, default: float) -> float:
    """把概率参数钳制到 ``0.0..1.0``；非法/NaN 回退 ``default``。"""
    try:
        prob = float(value)
    except (TypeError, ValueError):
        return float(default)
    if math.isnan(prob):
        return float(default)
    if prob <= 0.0:
        return 0.0
    if prob >= 1.0:
        return 1.0
    return prob


def _clamp_seconds(value: Any, default: float) -> float:
    """把秒数参数钳制到 ``>= 0``；非法/NaN 回退 ``default``。"""
    try:
        secs = float(value)
    except (TypeError, ValueError):
        return max(0.0, float(default))
    if math.isnan(secs):
        return max(0.0, float(default))
    return max(0.0, secs)


def bicker_probability(
    impact_speed: float,
    *,
    context: str = "normal",
    low_prob: float = COLLISION_BICKER_LOW_PROB,
    high_prob: float = COLLISION_BICKER_HIGH_PROB,
    chase_prob: float = COLLISION_BICKER_CHASE_PROB,
) -> float:
    """给定碰撞冲量/速度，返回出「互怼」的概率。

    ``impact_speed`` 直接对应 :class:`pet.sprite_collision.CollisionEvent`
    的 ``j``（px/s 量纲的冲量大小，约化质量 × 恢复系数 × 法向接近速度）。
    ``context="cursor_chase"`` 时返回钳制后的 ``chase_prob``（默认 1.0）；
    ``context="normal"`` 时在 ``COLLISION_BICKER_LOW_J`` /
    ``COLLISION_BICKER_HIGH_J`` 之间从 ``low_prob`` 到 ``high_prob`` 做分段
    线性映射（默认 0.15 → 0.85）。支持 ``low_prob > high_prob``（线性递减）。
    所有概率参数都钳制到 ``0.0..1.0``。
    """
    if _normalize_context(context) == "cursor_chase":
        return _clamp_probability(chase_prob, COLLISION_BICKER_CHASE_PROB)
    low = _clamp_probability(low_prob, COLLISION_BICKER_LOW_PROB)
    high = _clamp_probability(high_prob, COLLISION_BICKER_HIGH_PROB)
    speed = _coerce_speed(impact_speed)
    if speed <= COLLISION_BICKER_LOW_J:
        return low
    if speed >= COLLISION_BICKER_HIGH_J:
        return high
    t = (speed - COLLISION_BICKER_LOW_J) / (
        COLLISION_BICKER_HIGH_J - COLLISION_BICKER_LOW_J
    )
    return low + (high - low) * t


_MOOD_RNG = random.Random()


def pick_collision_mood(
    impact_speed: float,
    *,
    context: str = "normal",
    rng: Optional[Any] = None,
    low_prob: float = COLLISION_BICKER_LOW_PROB,
    high_prob: float = COLLISION_BICKER_HIGH_PROB,
    chase_prob: float = COLLISION_BICKER_CHASE_PROB,
) -> str:
    """按碰撞冲量/上下文抽一次语气：返回 ``"bicker"`` 或 ``"cuddle"``。

    按 :func:`bicker_probability`（可传 ``low_prob`` / ``high_prob`` /
    ``chase_prob``）的概率用 ``rng.random()`` 抽样；概率为 0 或 1 时直接
    返回 ``"cuddle"`` / ``"bicker"`` 且不消耗随机数。默认 ``chase_prob=1.0``
    时 ``context="cursor_chase"`` 仍恒返回 ``"bicker"`` 且零随机消耗。
    ``rng`` 省略时使用模块级默认 ``random.Random()``。
    """
    normalized = _normalize_context(context)
    probability = bicker_probability(
        impact_speed,
        context=normalized,
        low_prob=low_prob,
        high_prob=high_prob,
        chase_prob=chase_prob,
    )
    if probability <= 0.0:
        return "cuddle"
    if probability >= 1.0:
        return "bicker"
    source = _MOOD_RNG if rng is None else rng
    random_fn = getattr(source, "random", None)
    draw = float(random_fn()) if callable(random_fn) else random.random()
    return "bicker" if draw < probability else "cuddle"


def resolve_slot_agent_source(
    character_id: str,
    configured_source: str = "auto",
    *,
    manifest_source: Any = None,
) -> str:
    """解析某个槽位绑定的 Agent 状态源。

    - ``configured_source`` 为 ``"dsh"`` / ``"agy"`` / ``"claude"`` / ``"none"`` 时
      直接返回（做去空白、小写归一）；
    - 为 ``"auto"`` 时优先采用显式传入的 ``manifest_source`` 或角色包
      ``manifest.json`` 的 ``default_agent_source``（合法值
      ``dsh/agy/claude/any/none``）；都未配置/非法时才走旧包兼容映射：
      ``gemini`` → ``"agy"``，``dsh`` / ``dsh1`` → ``"dsh"``，
      ``claude`` → ``"claude"``，其余 → ``"any"``；
    - 其余未知配置值按 ``"any"`` 处理（不绑定到任何状态源）。
    """
    configured = _normalize_id(configured_source)
    if configured in ("dsh", "agy", "claude", "none"):
        return configured
    if configured != "auto":
        return "any"
    explicit = _normalize_id(manifest_source)
    if explicit in _VALID_RESOLVED_SOURCES:
        return explicit
    try:
        package_default = _normalize_id(catalog.character_default_agent_source(character_id))
    except Exception:          # noqa: BLE001 - 角色包元数据坏了也不影响旧包兼容
        package_default = ""
    if package_default in _VALID_RESOLVED_SOURCES:
        return package_default
    cid = _normalize_id(character_id)
    if cid in CAT_CHARACTER_IDS:
        return "agy"
    if cid in FISH_CHARACTER_IDS:
        return "dsh"
    if cid in CLAUDE_CHARACTER_IDS:
        return "claude"
    return "any"


def _lookup_ci(mapping: Any, key: str) -> Any:
    """在 Mapping 中按忽略大小写的字符串键取值（先精确命中）。"""
    if not isinstance(mapping, Mapping):
        return None
    if key in mapping:
        return mapping[key]
    target = str(key).strip().lower()
    for raw_key, value in mapping.items():
        if isinstance(raw_key, str) and raw_key.strip().lower() == target:
            return value
    return None


def _clean_phrase_pool(value: Any) -> List[str]:
    """角色包台词池 → 非空字符串列表（保持原顺序与原字符串）。"""
    if not isinstance(value, (list, tuple)):
        return []
    return [
        item for item in value
        if isinstance(item, str) and item.strip()
    ]


def _clean_phrase_pairs(value: Any) -> List[Tuple[str, str]]:
    """成对台词池 → (本角色台词, 对方台词) 二元组列表。"""
    if not isinstance(value, (list, tuple)):
        return []
    pairs: List[Tuple[str, str]] = []
    for item in value:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        first, second = item[0], item[1]
        if (isinstance(first, str) and first.strip()
                and isinstance(second, str) and second.strip()):
            pairs.append((first, second))
    return pairs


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
    low_bicker_prob / high_bicker_prob:
        普通碰撞低速 / 高速端的互怼概率（默认 0.15 / 0.85），钳制 0..1。
    chase_bicker_prob:
        追逐鼠标时互怼的概率（默认 1.0），钳制 0..1；调低后抽中贴贴时走
        贴贴池而不是抢鼠标互怼池。
    clock:
        单调时钟（默认 ``time.monotonic``），单测可注入假钟。
    rng:
        语气抽样随机源（默认新建 ``random.Random()``）；单测可注入固定种子
        或桩对象。未显式注入且 ``impact_speed`` 缺省（<=0）时走旧版确定性
        轮换池，保证缺省参数调用完全向后兼容。
    phrases_loader:
        角色交互台词读取器 ``character_id -> dict | None``；缺省延迟调用
        :func:`pet.catalog.character_interaction_phrases`。碰撞时优先使用角色包
        的 ``collision.pairs.<对方id>[mood]``，其次组合双方
        ``collision[mood]`` 单人台词，再回退旧版鱼猫经典池，最后通用池。
    """

    def __init__(
        self,
        *,
        enabled: bool = True,
        collision_cooldown: float = DEFAULT_COLLISION_COOLDOWN_SECS,
        agent_cooldown: float = DEFAULT_AGENT_COOLDOWN_SECS,
        low_bicker_prob: float = COLLISION_BICKER_LOW_PROB,
        high_bicker_prob: float = COLLISION_BICKER_HIGH_PROB,
        chase_bicker_prob: float = COLLISION_BICKER_CHASE_PROB,
        clock: Callable[[], float] = time.monotonic,
        rng: Optional[Any] = None,
        phrases_loader: Optional[Callable[[str], Mapping[str, Any] | None]] = None,
    ) -> None:
        self.enabled = bool(enabled)
        self.collision_cooldown = _clamp_seconds(
            collision_cooldown, DEFAULT_COLLISION_COOLDOWN_SECS
        )
        self.agent_cooldown = _clamp_seconds(
            agent_cooldown, DEFAULT_AGENT_COOLDOWN_SECS
        )
        self.low_bicker_prob = _clamp_probability(
            low_bicker_prob, COLLISION_BICKER_LOW_PROB
        )
        self.high_bicker_prob = _clamp_probability(
            high_bicker_prob, COLLISION_BICKER_HIGH_PROB
        )
        self.chase_bicker_prob = _clamp_probability(
            chase_bicker_prob, COLLISION_BICKER_CHASE_PROB
        )
        self._clock = clock if callable(clock) else time.monotonic
        valid_rng = rng is not None and callable(getattr(rng, "random", None))
        self._rng_explicit = bool(valid_rng)
        self._rng = rng if valid_rng else random.Random()
        self.phrases_loader = phrases_loader if callable(phrases_loader) else None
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

    def update_settings(
        self,
        *,
        enabled: Optional[bool] = None,
        collision_cooldown: Optional[float] = None,
        low_bicker_prob: Optional[float] = None,
        high_bicker_prob: Optional[float] = None,
        chase_bicker_prob: Optional[float] = None,
    ) -> None:
        """动态热更新总开关、碰撞防抖秒数与三类互怼概率。

        仅更新显式传入（非 ``None``）的字段；冷却秒数钳制到 ``>= 0``，
        概率钳制到 ``0.0..1.0``，非法值保留当前值。不重置既有冷却记账与
        台词轮换游标，之后调用立即生效。
        """
        if enabled is not None:
            self.enabled = bool(enabled)
        if collision_cooldown is not None:
            self.collision_cooldown = _clamp_seconds(
                collision_cooldown, self.collision_cooldown
            )
        if low_bicker_prob is not None:
            self.low_bicker_prob = _clamp_probability(
                low_bicker_prob, self.low_bicker_prob
            )
        if high_bicker_prob is not None:
            self.high_bicker_prob = _clamp_probability(
                high_bicker_prob, self.high_bicker_prob
            )
        if chase_bicker_prob is not None:
            self.chase_bicker_prob = _clamp_probability(
                chase_bicker_prob, self.chase_bicker_prob
            )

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

    # ------------------------------------------------------------ 角色包台词
    def _load_character_phrases(
        self, character_id: str, *, include_builtin: bool = True
    ) -> Optional[Mapping[str, Any]]:
        """延迟读取某角色包的交互台词；缺省 loader 在调用时才解析 catalog。"""
        loader: Any = self.phrases_loader
        if loader is None:
            try:
                if include_builtin:
                    data = catalog.character_interaction_phrases(character_id)
                else:
                    data = catalog.character_interaction_phrases(
                        character_id, include_builtin=False
                    )
            except Exception:      # noqa: BLE001
                return None
            return data if isinstance(data, Mapping) else None
        if not callable(loader):
            return None
        try:
            data = loader(character_id)
        except Exception:          # noqa: BLE001 - 台词包损坏不得影响互动可用性
            return None
        return data if isinstance(data, Mapping) else None

    @staticmethod
    def _pair_entries(collision: Any, other_id: str, mood: str) -> List[Tuple[str, str]]:
        pairs = _lookup_ci(collision, "pairs")
        if not isinstance(pairs, Mapping):
            return []
        moods = None
        for raw_key, value in pairs.items():
            if isinstance(raw_key, str) and raw_key.strip().lower() == other_id:
                moods = value
                break
        if not isinstance(moods, Mapping):
            return []
        return _clean_phrase_pairs(_lookup_ci(moods, mood))

    def _package_collision_exchanges(
        self,
        id_a: str,
        id_b: str,
        phrases_a: Optional[Mapping[str, Any]],
        phrases_b: Optional[Mapping[str, Any]],
        mood: str,
    ) -> Optional[Tuple[Tuple[Tuple[str, str], ...], str]]:
        """按角色包为某语气构造 (槽位A台词, 槽位B台词) 轮换池与游标键。"""
        collision_a = _lookup_ci(phrases_a, "collision")
        collision_b = _lookup_ci(phrases_b, "collision")
        # 1) 任一方角色包的成对台词（A 的包优先，随后 B 的包）
        pairs_a = self._pair_entries(collision_a, id_b, mood)
        if pairs_a:
            return tuple(pairs_a), "pkg:pair:%s->%s:%s" % (id_a, id_b, mood)
        pairs_b = self._pair_entries(collision_b, id_a, mood)
        if pairs_b:
            exchanges = tuple((other, mine) for mine, other in pairs_b)
            return exchanges, "pkg:pair:%s->%s:%s" % (id_b, id_a, mood)
        # 2) 双方各自 collision[mood] 单人台词组合成一唱一和
        pool_a = _clean_phrase_pool(_lookup_ci(collision_a, mood))
        pool_b = _clean_phrase_pool(_lookup_ci(collision_b, mood))
        if pool_a and pool_b:
            if id_a == id_b and len(pool_a) > 1:
                pool_b = pool_a[1:] + pool_a[:1]
            count = max(len(pool_a), len(pool_b))
            exchanges = tuple(
                (pool_a[index % len(pool_a)], pool_b[index % len(pool_b)])
                for index in range(count)
            )
            cursor_key = "pkg:single:%s:%s" % (
                "+".join(sorted({id_a, id_b})), mood
            )
            return exchanges, cursor_key
        return None

    # ------------------------------------------------------------ 碰撞互动
    def on_collision(
        self,
        slot_a: int,
        char_a: str,
        slot_b: int,
        char_b: str,
        now: Optional[float] = None,
        commit: bool = True,
        impact_speed: float = 0.0,
        context: str = "normal",
    ) -> List[Dict[str, Any]]:
        """一次宠物碰撞 → 两条有序气泡指令；冷却中 / 关闭 / 同槽位返回 ``[]``。

        冷却键是无序槽位对 ``(min(slot_a, slot_b), max(slot_a, slot_b))``：
        A 撞 B 与 B 撞 A 共享同一个冷却窗。返回顺序固定为先 ``slot_a``
        （``delay_ms=0``）再 ``slot_b``（``delay_ms=900``），台词按角色归属
        分配（大肥鱼↔极其猫交换时，哪怕大肥鱼在 slot_b，它的台词也发给它）。

        ``commit=False`` 时只按当前冷却判断是否放行并返回指令，不写入冷却
        时间戳；调用方确认气泡成功上屏后再调用 :meth:`commit_collision`
        记账，避免气泡被遮挡丢弃时白白吃掉防抖/冷却。

        ``impact_speed`` 传真实碰撞冲量（``CollisionEvent.j``）或实测速度，
        ``context`` 为 ``"normal"`` / ``"cursor_chase"``。追逐鼠标时恒走
        抢鼠标专属互怼池；普通碰撞按 :func:`bicker_probability` 选贴贴或互怼池。
        缺省参数（未注入 ``rng``、``impact_speed<=0``、非追逐）保持旧版 14/6 组
        混合轮换，完全向后兼容。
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
        speed_value = _coerce_speed(impact_speed)
        context_key = _normalize_context(context)
        default_probs = (
            self.low_bicker_prob == COLLISION_BICKER_LOW_PROB
            and self.high_bicker_prob == COLLISION_BICKER_HIGH_PROB
            and self.chase_bicker_prob == COLLISION_BICKER_CHASE_PROB
        )
        legacy_default = (
            context_key != "cursor_chase"
            and not self._rng_explicit
            and speed_value <= 0.0
            and default_probs
        )
        if legacy_default:
            pool_name = None
        else:
            mood = pick_collision_mood(
                speed_value,
                context=context_key,
                rng=self._rng,
                low_prob=self.low_bicker_prob,
                high_prob=self.high_bicker_prob,
                chase_prob=self.chase_bicker_prob,
            )
            if context_key == "cursor_chase":
                pool_name = "cursor_chase" if mood == "bicker" else "cuddle"
            else:
                pool_name = mood

        norm_a = _normalize_id(char_a)
        norm_b = _normalize_id(char_b)
        is_classic_fish_cat = (fish_a and cat_b) or (fish_b and cat_a)
        phrases_a = self._load_character_phrases(
            norm_a, include_builtin=not is_classic_fish_cat
        )
        phrases_b = self._load_character_phrases(
            norm_b, include_builtin=not is_classic_fish_cat
        )
        candidate_moods = (pool_name,) if pool_name is not None else ("cuddle", "bicker")
        package_picked = None
        for mood in candidate_moods:
            package_picked = self._package_collision_exchanges(
                norm_a, norm_b, phrases_a, phrases_b, mood
            )
            if package_picked is not None:
                break

        if package_picked is not None:
            exchanges, cursor_key = package_picked
            text_a, text_b = self._next_line(cursor_key, exchanges)
        elif (fish_a and cat_b) or (fish_b and cat_a):
            if pool_name is None:
                fish_line, cat_line = self._next_line(
                    "fish_cat", _FISH_CAT_LEGACY_EXCHANGES
                )
            else:
                fish_line, cat_line = self._next_line(
                    "fish_cat:" + pool_name, _FISH_CAT_POOLS[pool_name]
                )
            if fish_a:
                text_a, text_b = fish_line, cat_line
            else:
                text_a, text_b = cat_line, fish_line
        else:
            if pool_name is None:
                text_a, text_b = self._next_line(
                    "generic", _GENERIC_LEGACY_EXCHANGES
                )
            else:
                text_a, text_b = self._next_line(
                    "generic:" + pool_name, _GENERIC_POOLS[pool_name]
                )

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
