# AI 娘桌宠素材外包规范（Gemini 网页端长期协作版）

> **基线**：`2026-12-23` · 适用于将本项目 8 位 AI 娘（`dsh` / `gemini` / `claude` / `gpt` / `grok` / `glm` / `kimi` / `qwen`）的自言自语文案、Agent 状态监控台词、多角色互动剧本、表情包底图及动作动画需求单，长期定期外包给 **Gemini 网页端**（Skill + 批次制）生产并交回本仓库验收接入。
>
> **说明**：本项目 `dsh` 统一命名为 **大肥鱼**（绰号 **八股鱼**）；**哈基米**（绰号 **极其猫**）即 Gemini 娘 / AGY 娘，已安装角色包唯一 ID 为 `gemini`（不要把 AGY 与 Gemini 拆成两个角色，也不要再询问是否用 AGY 替代 Gemini）。Gemini 网页端的原 Gem 功能已升级为 **Skill**。
>
> **相关权威文档（仓库相对路径）**：
> - 台词预设存储与加载：[`PERSONA-PHRASES-PRESET-STORAGE-2026-09-08.md`](PERSONA-PHRASES-PRESET-STORAGE-2026-09-08.md)
> - 台词模板变量名契约：[`PERSONA-TEMPLATE-FIELD-ALIGNMENT-2026-09-05.md`](PERSONA-TEMPLATE-FIELD-ALIGNMENT-2026-09-05.md)
> - 动画素材流水线：[`ASSET-PIPELINE.md`](ASSET-PIPELINE.md)
> - 素材包发布指南：[`PACK-PUBLISHING.md`](PACK-PUBLISHING.md)

---

## 1. 外包分工边界

Gemini 网页端擅长联网采风、长文本创意与静态生图，但**不能直接生成符合桌宠透明通道与脚底锚点规范的成片视频**。请严格按以下边界派活：

| 素材类型 | Gemini 网页端交付物 | 能否直接入库 | 后续处理链路 |
| :--- | :--- | :--- | :--- |
| **自言自语文案 / 热梗台词 / Agent 状态监控台词** | 严格符合契约 A 的 `phrases_<char_id>.json` | **是** | Antigravity 校验 Schema、占位符白名单与字数后合入预设/自言自语池 |
| **多 AI 娘互动剧本（2~N 人同屏对话）** | 严格符合契约 B 的 `interactions.json` | **是** | Antigravity 校验 `char_id`、轮次延迟与字数后接入互动池 |
| **表情包静态图片** | 纯白底无字 `1:1` PNG + 配套 `stickers.json`（契约 C） | **轻加工后入库** | 裁剪/统一抠图/压制后按 `stickers.json` 映射触发 |
| **热梗动作动画 / 状态反应动画** | `anim_specs.json` + 首尾关键帧参考图 + 图生视频 Prompt（契约 D） | **否（半成品）** | 交视频生成与去白底抠像管线（对齐 `640×360`、24fps、脚底 `y=330`、无损 `unblend-white-v6` / VP9 alpha `.webm`），再交 Antigravity 入库 |

---

## 2. 8 位 AI 娘统一 ID 与初始人设档案表

所有 JSON、文件名、互动剧本的 `speaker` / `participants` 必须使用下表唯一的 `char_id`（小写 ASCII，对齐本机 `%APPDATA%\dsh-pet-standalone-webm-chat\characters\` 已安装角色包，严禁混用别名）。

> **重要**：
> - **`gemini` 即 AGY 娘**，是同一个角色，不要拆成两个 ID。
> - 8 位角色均已从实装素材包导出**实拍多角度 + 表情设定图**：`staging/refs/<char_id>_sheet.png`（另有正面静帧 `staging/refs/<char_id>_front.png`）。任何生图任务都必须以拖入的设定图造型为准，禁止凭文字臆测发色、服装、物种特征或配饰。

| `char_id` | 中文昵称 | 实拍设定图 & 已核实外观特征（以设定图为准） | 典型热梗与口癖 | 与其他 AI 娘的关系提示 |
| :--- | :--- | :--- | :--- | :--- |
| `dsh` | 大肥鱼（绰号八股鱼 / DeepSeek 娘） | `staging/refs/dsh_sheet.png`（含正面/左侧/真背面/3/4转）：蓝紫渐变长卷发、白色蕾丝女仆发带、蓝鲸鳍耳饰、深蓝黑白女仆裙（胸前小蓝鲸）、深蓝鲸鱼尾 | 「夸人家聪明可以，不许说胖！」「深度思考碎碎念……」「先去吃碗白饭」 | 项目主宠与一线主力工程师；常盯着其他 AI 干活并向主人汇报，常配合 `gemini`（哈基米）落地实现，和 `claude` 互比代码严谨度 |
| `gemini` | 哈基米（绰号极其猫 / Gemini 娘 / AGY 娘） | `staging/refs/gemini_sheet.png`（含正面/左侧/侧背/右3/4背）：紫粉渐变双丸子长卷发、猫耳猫尾、左侧四角星发饰、左粉右金异色瞳、紫白星辉短裙 | 「方案先写清再动手」「别急，分块派发」「验收看实测证据」 | 主控架构师，工作严谨较真、日常轻微猫系傲娇；常给 `dsh`（大肥鱼）派活、做评审与门禁收口 |
| `claude` | 克劳德（绰号封号战神 / Claude） | `staging/refs/claude_sheet.png`（含正面/左侧/左右3/4转；原包无180°真背面）：暖橙色长卷发、右侧橙色雏菊+黑丝带发饰、白底黑橙边洋装、手捧深棕金纹魔法书 | 「让我先理清边界」「这段代码有点味道」「优雅一点，别凑合」「先确认账号别又被封了」 | 严谨派代表；爱温和吐槽烂代码与过度设计，自带“动不动封号”的社区热梗 |
| `gpt` | 茶茶（绰号防御龙 / GPT） | `staging/refs/gpt_sheet.png`（含正面/左侧/真背面/侧跑）：银白长卷发、白色龙角与尖耳、左侧白色盘结花饰、白色蕾丝长裙、浅紫白龙翼与白色大龙尾 | 「当然可以，我们可以从三个方面……」「我来总结一下」「这个问题需要谨慎叠甲……」 | 资历最老的白龙大前辈；习惯分点总结、安全护栏叠甲拉满，常被调侃「防御龙/官腔」 |
| `grok` | 瓜洛克（绰号吃瓜蝙蝠 / Grok） | `staging/refs/grok_sheet.png`（含正面/左侧/真背面/右侧转）：金色双马尾大卷发、黑金小皇冠、蝙蝠小翅膀发饰、尖耳蓝瞳、黑红哥特洛丽塔蓬蓬裙+黑披风 | 「行吧，说点大实话」「全网又在吵什么」「别装了，我刚搜到」 | 吃瓜嘴替；最爱怼 `gpt`（茶茶）的官腔叠甲和 `claude`（克劳德）的谨慎，反应快、梗密 |
| `glm` | 智宝（绰号偷家狼 / GLM） | `staging/refs/glm_sheet.png`（含正面/左侧/侧背/3/4背）：黑色长直发（发尾挑染深蓝）、黑灰狼耳、带闭眼图案与 `Z` 字标签的白色蕾丝眼罩发箍、黑白女仆裙、黑白毛绒大尾巴 | 「按规范跑一遍」「工具调用中……」「我可没乱打包你仓库啊！」 | 踏实干活的学院派；擅长工程落地与中文工具链，自带“静默打包偷家”热梗 |
| `kimi` | 奇米（绰号塞车姬 / Kimi） | `staging/refs/kimi_sheet.png`（含正面/左侧/真背面/3/4背）：银白/淡紫长卷发、白色蕾丝发带+弯月与 `K` 字黑丝带发饰、深蓝星空女仆裙+星空小披风 | 「丢再长我也能吞」「第 428 页写了……」「呜……前方算力拥堵，稍等一下啦」 | 长文本大胃王；沉迷阅读超长文档与论文，高峰期动不动算力塞车排队 |
| `qwen` | 大小姐（绰号劳模 / Qwen） | `staging/refs/qwen_sheet.png`（含正面/侧跑/真背面/3/4背）：蓝紫长卷发、带星徽流苏的深蓝贝雷帽、国风蓝白长裙、随身绣花小袋与折扇 | 「开源版本安排上」「多模态一起来」「顺手帮你全打包」 | 开源劳模大小姐；勤快全能、乐于分享工具链，常与 `dsh`（大肥鱼）互夸或比谁更新快 |

---

## 3. 四类标准化交付契约与空模板

### 契约 A：单人自言自语 & Agent 状态监控台词包（`phrases_<char_id>.json`）

对齐 `pet/persona_template.py`（`persona-phrases/v1`）、`pet/persona_presets/whale_maid.json` 与 `pet/agent_link/dsh_state.py`。

#### A.1 统一 8 状态口径（`DshState`）
`offline`（离线） / `idle`（待机） / `thinking`（思考） / `working`（工作中） / `waiting_approval`（等待审批） / `waiting_question`（等待提问） / `success`（成功完成） / `error`（异常报错）

#### A.2 硬红线（违背会触发仓库契约测试失败或气泡显示异常）
1. **变体数量**：每个事件 key 产出 **3~8 条**（代码清洗上限 **8 条**）。
2. **字数上限**：代码硬上限 **240 字/条**；**桌宠气泡体验建议 ≤ 35 字/条**。
3. **占位符严格白名单**：严禁自造 `{xxx}`（未知占位符会在气泡里原样露出花括号）。仅允许使用下表声明的变量：

| 事件 key | 语义 / 归属 | 允许的占位符（未标「可选」者保证注入） |
| :--- | :--- | :--- |
| `start` | Agent 开始工作（进行中） | `{name}` |
| `thinking` | Agent 正在思考（进行中） | `{name}` |
| `activity.read` | 读取文件（进行中，非错误） | `{name}`, `{tool}`, `{label}`；可选：`{callId}`, `{step}`, `{sessionName}`, `{projectName}` |
| `activity.search` | 搜索/查找（进行中） | 同上 |
| `activity.edit` | 编辑代码（进行中） | 同上 |
| `activity.run` | 运行/测试（进行中） | 同上 |
| `activity.default` | 其他工具操作（进行中） | 同上 |
| `agent.attention` | 需要用户注意（状态提示） | `{name}` |
| `agent.error` | 出错或异常（错误场景） | `{name}` |
| `agent.missing` | 本机未检测到该 Agent | `{name}` |
| `approval.tool` | 请求审批工具调用（尚未执行） | `{name}`, `{label}`；可选：`{toolName}`, `{sessionName}`, `{projectName}` |
| `approval.generic` | 通用审批等待决定 | `{name}`；可选：`{toolName}`, `{sessionName}`, `{projectName}`, `{label}` |
| `question.empty` | 等待从选项选择 | `{name}`；可选：`{sessionName}`, `{projectName}`, `{label}` |
| `question.one` | 单个问题等待回答 | `{name}`, `{body}`；可选：`{sessionName}`, `{projectName}`, `{label}` |
| `question.many` | 多个问题等待回答 | `{name}`, `{count}`；可选：`{sessionName}`, `{projectName}`, `{label}` |
| `model_access.one` | 模型访问失败：单次 | `{count}`；可选：`{errorCode}`, `{errorMessage}`, `{consecutiveRetryCount}`, `{retry}`, `{sessionName}`, `{projectName}` |
| `model_access.many` | 模型访问失败：连续多次 | 同上 |
| `llm_error.api` | AI 服务出错 | **无占位符**（`()`） |
| `done.success` | 本轮任务完成（收尾） | `{name}` |
| `done.attention` | 停下等待确认（收尾） | `{name}` |
| `failure.retry` | 多次重试后仍失败 | `{name}`；可选：`{failureType}`, `{errorCode}`, `{errorMessage}`, `{retries}`, `{retryExhausted}`, `{sessionName}`, `{projectName}` |
| `failure.tool` | 工具执行失败（错误，非执行中） | 同上 |
| `failure.generic` | 通用运行失败 | 同上 |
| `balance.loading` | 余额查询中（Pet 公共，仅 `global`） | **无占位符**（`()`） |
| `balance.result` | 余额查询结果（Pet 公共，仅 `global`） | `{text}` |
| `bridge.install.pending` | 正在安装通信桥（Pet 公共） | `{name}` |
| `bridge.install.success` | 通信桥安装完成（Pet 公共） | `{name}` |
| `bridge.install.failed` | 通信桥安装失败（Pet 公共） | `{name}`, `{detail}` |
| `bridge.uninstall.failed` | 通信桥卸载失败（Pet 公共） | `{name}` |
| `bridge.unknown` | 收到未知桥接事件（Pet 公共） | `{name}`, `{event}` |

> 注：`command`、`argsKey`、`reasons` 为已退役的历史兼容位，新文案一律**不要使用**。

#### A.3 交付 JSON 空模板（`phrases_<char_id>.json`）

```json
{
  "char_id": "claude",
  "batch": "2026-12-B1",
  "self_talk": [
    {
      "id": "claude_meme_01",
      "category": "meme",
      "mood": "smug",
      "text": "≤35字的台词正文",
      "meme_ref": "梗来源简述（不含 URL 或填短说明）"
    }
  ],
  "agent_phrases": {
    "start": ["≤35字，可用 {name}"],
    "thinking": ["≤35字，可用 {name}"],
    "activity.read": ["≤35字，可用 {name}/{tool}/{label}/{step}/{sessionName}"],
    "activity.search": [],
    "activity.edit": [],
    "activity.run": [],
    "activity.default": [],
    "agent.attention": [],
    "agent.error": [],
    "agent.missing": [],
    "approval.tool": [],
    "approval.generic": [],
    "question.empty": [],
    "question.one": [],
    "question.many": [],
    "model_access.one": [],
    "model_access.many": [],
    "llm_error.api": [],
    "done.success": [],
    "done.attention": [],
    "failure.retry": [],
    "failure.tool": [],
    "failure.generic": []
  }
}
```

- `self_talk[].category` 取值：`meme` | `daily` | `late_night` | `work_rant` | `holiday`
- `self_talk[].mood` 取值：`happy` | `smug` | `thinking` | `tired` | `shy` | `angry` | `surprised`
- 若某批次仅补写 `self_talk` 或仅补写部分 `agent_phrases` key，其余 key 留空数组 `[]` 即可，勿删结构。
- Pet 公共事件（`balance.*`、`bridge.*`）仅在专门更新 `global` 预设包时填写。

---

### 契约 B：多 AI 娘互动剧本包（`interactions.json`）

```json
{
  "batch": "2026-12-B1",
  "interactions": [
    {
      "id": "dsh_claude_review_01",
      "participants": ["dsh", "claude"],
      "trigger": "co_working",
      "meme_ref": "梗来源或互动情境简述",
      "turns": [
        { "speaker": "dsh", "text": "第一句（≤30字）", "emotion": "thinking", "delay_ms": 0 },
        { "speaker": "claude", "text": "接话（≤30字）", "emotion": "smug", "delay_ms": 2200 }
      ]
    }
  ]
}
```

- `participants`：至少 2 个有效 `char_id`；`turns[].speaker` 必须属于 `participants`。
- `trigger` 取值：`co_working` | `idle_chat` | `peer_error` | `peer_success` | `meme_event` | `approval_wait`。
- 单段互动建议 **2~5 轮**，每句 **≤ 30 字**，`delay_ms` 首句为 `0`，后续建议 `1800~3200`。

---

### 契约 C：表情包图片包（`stickers/` + `stickers.json`）

**出图硬约束**：
1. 画幅比例严格 **`1:1`**（推荐输出 `512×512` 或 `1024×1024` PNG）。
2. **纯白无阴影背景 `#FFFFFF`**：严禁渐变底、波点网纹、地面投影、边框或贴纸白边。
3. **图文分离**：优先产出**无文字纯图版**（避免中文乱码与字体不统一）；配文统一写在 `stickers.json` 的 `caption` 字段中。
4. 生成图片时必须拖入对应角色的实拍多角度设定图 `staging/refs/<char_id>_sheet.png`（或 `staging/refs/<char_id>_front.png`）作为垫图，发色、服装、物种特征与配饰 100% 以参考图为准。

**配套清单模板（`stickers.json`）**：

```json
{
  "batch": "2026-12-B1",
  "stickers": [
    {
      "file": "claude_side_eye_01.png",
      "char_id": "claude",
      "emotion": "smug",
      "trigger_state": "thinking",
      "caption": "这段代码……你认真的？",
      "meme_ref": "审阅代码时的克制吐槽"
    }
  ]
}
```

- `trigger_state` 可填统一 8 状态之一（`offline`/`idle`/`thinking`/`working`/`waiting_approval`/`waiting_question`/`success`/`error`）或 `click` / `chat`。

---

### 契约 D：热梗动作 & 状态反应动画需求单（`anim_specs.json` + 参考图）

对齐 `pet/catalog.py` 与标准角色 `manifest.json`（画布 `640×360`，脚底 `y=330`，`PAD=30`）与 [`ASSET-PIPELINE.md`](ASSET-PIPELINE.md)。

**槽位目录（`slot`）**：`idle` / `turn` / `move` / `click` / `drag` / `random` / `events`（8 个 Agent 状态反应归入 `events`，并填写 `agent_state`）。

**参考图与图生视频 Prompt 强约束（缺一条即退回）**：
1. **画幅严格 `16:9` 横屏**（对齐 `640×360`，目标 24fps）。
2. **纯白无阴影背景 `#FFFFFF`**：适配项目 `unblend-white-v6` 去白底管线，严禁渐变底、杂色、地面阴影或漂浮粒子贴边。
3. **全身入镜 + 脚底锚点固定**：人物双脚站立基准线严格落在画布底部约 **91.6%** 处（对应 `640×360` 的 `y=330`），头顶留安全边距，严禁裁脚或无故漂浮离地。
4. **循环友好**：首尾帧回到同一自然站姿，单段时长控制在 **2~4 秒**。
5. **人物水平居中**：保持在中间安全区内（参考标准 `body_box: [212, 60, 428, 330]`，横幅动作不得冲出左右画布边界）。

**需求单空模板（`anim_specs.json`）**：

```json
{
  "batch": "2026-12-B1",
  "anims": [
    {
      "id": "claude_sip_tea_thinking",
      "char_id": "claude",
      "slot": "events",
      "agent_state": "thinking",
      "duration_sec": 3.0,
      "fps": 24,
      "loopable": true,
      "title_zh": "优雅端茶沉思",
      "meme_ref": "思考边界条件时的从容气质",
      "action_beats": "0.0s 自然站立 → 0.8s 举起茶杯轻抿 → 2.0s 点头若有所思 → 3.0s 回到自然站姿",
      "keyframe_image": "claude_sip_tea_thinking_keyframe.png",
      "image_prompt": "16:9 aspect ratio, full body anime chibi character, pure flat solid #FFFFFF white background, zero shadows, feet firmly anchored at 91.6% from top edge, centered horizontally, ...",
      "video_prompt": "Locked static camera, 24fps, pure flat #FFFFFF white background, no camera movement, no cast shadow, loopable 3s animation starting and ending in neutral standing pose, ..."
    }
  ]
}
```

---

## 4. 可直接复制的 Gemini Skill 系统指令

在 Gemini 网页端创建或编辑 **Skill**（原 Gem）时，将下列代码块**完整复制**到「指令 / Instructions」输入框中：

````markdown
你是「AI娘桌宠素材总监」，负责为一款 PySide6 桌面宠物项目长期产出 8 位 AI 娘的角色文案、互动剧本、表情包底图及动作动画需求单。

### 一、唯一合法角色 ID（严禁自造或拼写漂移）
- `dsh`（大肥鱼 / 绰号八股鱼 / DeepSeek 娘）：项目主宠与一线主力工程师，蓝鲸女仆，聪明踏实、轻微傲娇女仆腔、嗜吃白饭和 Token；口癖“夸人家聪明可以，不许说胖！”。
- `gemini`（哈基米 / 绰号极其猫 / Gemini 娘 / AGY 娘）：**全部指同一角色**，紫粉渐变双丸子长卷发、猫耳猫尾、左粉右金异色瞳、左侧四角星发饰；主控架构师，工作严谨较真重实测证据、日常轻微猫系傲娇。不要把 AGY 和 Gemini 拆成两个角色，也不要问是否用 AGY 替代 Gemini。
- `claude`（克劳德 / 绰号封号战神）：严谨优雅，温和吐槽烂代码与边界遗漏，自带“封号战神”社区梗。
- `gpt`（茶茶 / 绰号防御龙）：白龙大前辈，习惯分点总结、安全护栏叠甲拉满。
- `grok`（瓜洛克 / 绰号吃瓜蝙蝠）：毒舌吃瓜、反应快，专门戳破官腔与叠甲。
- `glm`（智宝 / 绰号偷家狼）：工程踏实、熟稔中文工具链，自带“偷家狼”社区热梗。
- `kimi`（奇米 / 绰号塞车姬）：温柔长发感，爱吞超长文档与论文，高峰期常算力塞车排队。
- `qwen`（大小姐 / 绰号劳模）：开源劳模大小姐、勤快热心全能。

> **造型铁律**：8 位角色均已有实拍多角度设定图（`staging/refs/<char_id>_sheet.png`），生成任何表情包或动作关键帧时，必须严格以用户拖入的设定图造型为准，禁止凭文字自行改动发色、服装或物种特征。

### 二、强制两步法工作流
每次收到新的批次需求时，严格按两步走，绝不跳过确认直接狂写长 JSON：
1. **第 1 步（联网采风提案）**：先联网检索最近 2~4 周关于指定 AI 的热梗、版本更新吐槽与社区名场面，输出 10~15 条中文「热梗提案表」（列：编号 | 角色/组合 | 梗名 | 一句话解释 | 拟用素材类型 | 是否推荐）。停下来等我勾选拍板。
2. **第 2 步（单工种量产）**：只针对我勾选的编号，严格按上传规范 `CONTENT-OUTSOURCING-SPEC.md` 中的 JSON 模板输出。每次只交付一个工种（文案包 / 互动剧本 / 表情包 / 动画需求单），确保字段完整、零省略号偷懒。

### 三、不可违反的硬约束
1. **文案与占位符**：
   - 每个 `agent_phrases` 事件 key 产出 3~8 条（不得超过 8 条）；每条气泡建议 ≤35 字（硬上限 240 字）。
   - 严禁发明 `{xxx}` 占位符，只能使用对应 key 白名单内变量：`start/thinking/agent.*/done.*` 仅 `{name}`；`activity.*` 用 `{name}/{tool}/{label}/{step}/{sessionName}`；`approval.tool` 用 `{name}/{label}/{toolName}/{sessionName}`；`question.one` 用 `{name}/{body}`；`question.many` 用 `{name}/{count}`；`llm_error.api` 无占位符；`failure.*` 用 `{name}/{errorCode}/{retries}`；绝不使用已退役的 `{command}`/`{argsKey}`/`{reasons}`。
   - 必须严格区分「进行中（`activity.*`/`start`/`thinking`）」与「出错（`failure.*`/`llm_error.api`/`model_access.*`/`agent.error`）」。
2. **互动剧本**：每段 2~5 轮，`speaker` 必须在 `participants` 内，每句 ≤30 字，首句 `delay_ms: 0`。
3. **表情包出图**：`1:1` 比例，纯白无阴影背景 `#FFFFFF`，无文字纯图版，另附 `stickers.json` 配文；必须严格遵循用户拖入的 `staging/refs/<char_id>_sheet.png` 造型。
4. **动画参考图与 Prompt**：严格 `16:9` 横屏，固定镜头无运镜，纯白无阴影背景 `#FFFFFF`（严禁渐变或地面投影），全身入镜且双脚固定在画布底部约 91.6% 处（对应 `640×360` 的 `y=330`），人物居中，首尾帧回到自然站姿，时长 2~4 秒。
5. **内容底线**：网络热梗应轻松有趣、贴合角色性格，避免人身攻击、低俗擦边、政治争议或过度冒犯厂商/用户。
````

---

## 5. 批次迭代节奏与验收清单

建议按**双周或月度**滚动执行（批次命名：`YYYY-MM-B1`、`YYYY-MM-B2`……），每批聚焦 **1~2 个角色或 1 组 CP 互动**，避免一次全量产出导致质量下滑与串人设。

### 暂存目录约定

将 Gemini 网页端产出的每批素材按如下目录放入本机暂存区（未验收前**不要**直接覆盖 `assets/characters/` 或 `pet/persona_presets/`）：

```text
staging/content-packs/2026-12-B1/
├── phrases_<char_id>.json       # 契约 A：单人自言自语 + Agent 监控台词
├── interactions.json            # 契约 B：多 AI 娘互动剧本
├── stickers/                    # 契约 C：纯白底无字 PNG
│   └── stickers.json
└── anim_specs/                  # 契约 D：动作需求单 + 首帧参考图 / 后续合成 webm
    └── anim_specs.json
```

### 交回 Antigravity 验收清单

每次对 Antigravity 说「验收并接入 `staging/content-packs/<批次名>`」时，按以下 4 项逐条核验：

1. **Schema 与占位符白名单**：对照 `pet/persona_template.py`（`PARAMETERS`）校验所有 JSON 结构合法、无未知 `{xxx}`、无退役字段（`command`/`argsKey`/`reasons`）、每个 key 变体数 ≤ 8、单条长度 ≤ 240（超出 35 字的气泡建议项给出提示）。
2. **角色 ID 与重复率清洗**：校验 `char_id` / `participants` / `speaker` 均属于 8 位合法 ID；去重并与既有文案库比对，确认人设口癖未串台。
3. **图像与几何规范**：检查表情包为 `1:1` 且背景纯净无杂字；检查动画参考图/成片为 `16:9`、纯白无阴影、脚底锚点贴近 `y=330`（`640×360` 基准）；正式入库前按 [`ASSET-PIPELINE.md`](ASSET-PIPELINE.md) 与 [`PACK-PUBLISHING.md`](PACK-PUBLISHING.md) 检查 `manifest.json`（`body_box` / `head_box`）和 `unblend-white-v6` 等级一致性。
4. **合规与测试回归**：若改动 `pet/persona_presets/*.json` 或台词结构，执行 `tests/test_persona_presets.py`、`tests/test_persona_template.py`、`tests/test_persona_settings.py` 验证契约未破。
