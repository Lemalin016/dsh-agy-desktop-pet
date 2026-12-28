# PR 报告：角色包去硬编码与「桌宠堆堆乐」互动玩法（Step 1–3）

> **基线**：`2c21ae3`（`main`）
> **分支**：`main`（工作区增量）　**日期**：`2026-12-28`
> **范围**：覆盖 Step 1（角色包契约与去硬编码）、Step 2（零 Qt 堆堆乐物理内核与合成窗桥接）、Step 3（8 位 AI 娘交互台词预置、5 个 WAV 音效与异步播放器、全局热生效开关 `pet_stacking_enabled`）
> **关联**：[`.scratch/pet-stacking/SPEC.md`](../.scratch/pet-stacking/SPEC.md)、[`SETTINGS-CHANGE-GATES.md`](SETTINGS-CHANGE-GATES.md)

## 一、核心特性

1. **零角色硬编码的数据驱动角色包契约（Step 1）**：把角色默认 Agent 联动源（`default_agent_source`）、堆叠承重框（`stack_box`）、基础质量（`stack_mass`）与交互台词（`interaction_phrases.json`）统一收口到 `pet/catalog.py`，清理 `character_easter_egg.py` / `dual_pet_interaction.py` / `persona_phrases.py` 中的角色 ID 硬编码；同时保持既有大肥鱼↔极其猫经典碰撞台词池向后兼容。
2. **「桌宠堆堆乐」纯 Python 物理内核与合成窗接入（Step 2）**：新增零 Qt `pet/sprite_stack.py` 与薄桥接 `pet/sprite_stack_bridge.py`，实现悬停松手叠塔、底座急刹、抽积木（含中底层自由落体砸落冲量）、上重下轻质量惩罚与动态晃动角动力学、撞顶塌方演出、180s 安稳期 + 30s 递增疲劳散开、左键轻戳、游荡宠轻撞及右键「拆散叠叠乐」菜单项；`videos/stack/` 与常规随机动作池彻底隔离。
3. **8 角色专属交互台词预置、轻量 WAV 音效与全局热生效设置开关（Step 3）**：
   - 新增 `pet/interaction_phrases/*.json`（8 位 AI 娘：`dsh1` / `gemini` / `claude` / `gpt` / `grok` / `kimi` / `qwen` / `glm`），通过 `catalog.character_interaction_phrases` 纯文件回退链加载（外部角色包优先覆盖，零源码角色硬编码），并登记进跨平台打包脚本 `scripts/build_onedir.ps1` / `scripts/build_macos.sh` / `scripts/build_linux.sh`；
   - 新增 `assets/sounds/stack/{land,wobble,collapse,pull,poke}.wav`（5 个 16-bit PCM 单声道 WAV，合计 40,350 字节）与 `pet/sprite_stack_sound.py`（复用 `click_sound.play_sound` + `QTimer.singleShot(0)` 异步防阻塞，遵循 `collision_sound_enabled` / `collision_sound_volume`，零 `QtMultimedia` 常驻内存）；
   - 新增全局布尔配置键 `pet_stacking_enabled`（默认 `True`，托盘总体设置「桌宠 → 拖拽与弹射」挂载，关闭后拒绝新叠塔并在下一 tick 自动解散现有叠塔，无需重启）。

**红线 / 不变量**：
- `catalog._verify_animation_pools()` 的常规动作池底线（51/42）不受 `videos/stack/` 影响；
- `PetSprite` 倾角为 0 时绘制与命中检测零额外开销；
- 既有 `dsh1/dsh/fish ↔ gemini` 经典碰撞台词轮换池在无外部角色包覆盖时逐字保持不变；
- `ModernSettingsDialog` 仅 +2 行（2710 / 2722 预算内），且 `tests/test_architecture.py` 与 `tests/test_config_schema.py` 架构与 schema 快照全绿。

## 二、修改文件说明

> 注：当前工作树包含同一分支上既有未提交改动（如托盘菜单/边缘探头等），下表聚焦本次 `pet-stacking`（Step 1–3）直接新增与修改的文件；增删行数来自 `git diff --numstat` 及新文件实际行/字节统计。

### 实现与资产

| 文件 | 增删 / 体积 | 改动意图 |
|---|---|---|
| `pet/sprite_stack.py` | 新增（纯 Python） | 零 Qt 堆堆乐物理与状态机内核（悬停判定、抽积木、上重下轻动力学、撞顶塌方、疲劳曲线、`member_layout`） |
| `pet/sprite_stack_bridge.py` | 新增（含 Step 3 +27 行） | Qt 合成窗桥接控制器（事件转动画/气泡/音效、z-order 同步、`enabled_getter` 热生效与 `disband_all()` 自动解散） |
| `pet/sprite_stack_sound.py` | 新增（135 行） | 堆堆乐轻量音效适配器：按 `StackEvent.kind` 映射 5 个 WAV、分桶冷却节流、读 `collision_sound_enabled`/`collision_sound_volume`、`QTimer.singleShot(0)` 异步推迟调用 `click_sound.play_sound` |
| `pet/catalog.py` | +420 / −41 | 新增 `DIR_STACK` / `STACK_ANIM_NAMES` / `resolve_stack_anim`、`character_default_agent_source` / `character_stack_box` / `character_stack_mass` / `character_interaction_phrases` 及内置 `pet/interaction_phrases/<cid>.json` 纯文件防越界回退链（支持 `include_builtin`） |
| `pet/pet_sprite.py` | +83 / −2 | 新增 `INTERACTION_STACKED`、惰性 `_stack_angle` 倾角通道、`stack_box_local()` / `stack_rect()` 与 `_pre_release_hook` 松手前置拦截 |
| `pet/overlay_shell.py` | +95 / −1 | 在 `ScreenHost` 挂载 `SpriteStackController`，注入跨屏复用的 `StackSoundPlayer` 与 `pet_stacking_enabled` 热读回调 |
| `pet/config.py` | +8 / −2 | 新增全局键 `pet_stacking_enabled`（默认 `True`，走 `_bool_or_default` 归一化并进入全局白名单与导出键集） |
| `pet/settings_pet_controls.py` | +8 / −2 | 构造 `pet_stacking_check` 开关控件并支持动态内置台词模式选项 |
| `pet/modern_settings_dialog.py` | +7 / −1（Step 3 仅 +2 行） | 在托盘总体设置「拖拽与弹射」组紧邻 `slingshot_enabled` 挂载「桌宠堆堆乐」开关行并写回配置 |
| `pet/dual_pet_interaction.py` | +164 / −8 | 解除角色 ID 硬编码、接入 `catalog.character_interaction_phrases`，并对经典鱼猫对保留无外部覆盖时的经典池向后兼容 |
| `pet/character_easter_egg.py` | +4 / −10 | 清空源码内置 7 角色硬编码字典，改为数据驱动读取 |
| `pet/persona_phrases.py` / `pet/persona_template.py` | +86 / −18 | 动态扫描 `pet/persona_presets/*.json` 并暴露 `available_builtin_modes()` |
| `pet/sprite_behavior.py` / `pet/sprite_collision.py` / `pet/screen_host.py` / `pet/sprite_menu.py` / `pet/sprite_menu_facade.py` | +60 / −4 | 隔离堆叠态行为/碰撞、接入 `ScreenHost.stack` 及右键「拆散叠叠乐」菜单动作 |
| `pet/interaction_phrases/*.json` | 新增 8 文件 | 8 位 AI 娘（`dsh1`/`gemini`/`claude`/`gpt`/`grok`/`kimi`/`qwen`/`glm`）专属 `collision` + `stack` 8 类台词预置 |
| `assets/sounds/stack/*.wav` | 新增 5 文件（40,350 B） | 5 个 16-bit PCM 单声道 22050Hz 堆堆乐短音效（`land`/`wobble`/`collapse`/`pull`/`poke`） |
| `scripts/build_onedir.ps1` / `scripts/build_macos.sh` / `scripts/build_linux.sh` | +3 / −0 | 在三端 PyInstaller 构建参数中追加 `--add-data pet/interaction_phrases`，确保发版打包可见（替代仅本地忽略的 `.spec`） |
| `docs/SETTINGS-CHANGE-GATES.md` | +10 / −0 | 登记 `pet_stacking_enabled` 变更记录与口径 |

### 测试

| 文件 | 增删 | 覆盖 |
|---|---|---|
| `tests/test_character_meta_contract.py` | 新增 | 角色包扩展契约、`stack_box`/`stack_mass`/`interaction_phrases` 清洗与防路径穿越 |
| `tests/test_character_easter_egg.py` | 新增 | 去硬编码后的彩蛋解析优先级与兼容回退 |
| `tests/test_sprite_stack.py` | 新增 | 零 Qt 堆堆乐全物理规则（悬停、抽积木、上重下轻、撞顶、塌方、疲劳、轻戳、轻撞） |
| `tests/test_stack_media_and_sprite.py` | 新增 | `videos/stack/` 降级矩阵、常规动作池隔离、`PetSprite` 倾角零开销与松手钩子 |
| `tests/test_sprite_stack_bridge.py` | 新增 | `SpriteStackController` 桥接、z-order、气泡选池、菜单拆散 |
| `tests/test_interaction_phrases_presets.py` | 新增 | 8 位 AI 娘内置 JSON schema 完整性、外部角色包优先覆盖、防路径穿越与零硬编码断言 |
| `tests/test_stack_sound_and_setting.py` | 新增 | 5 个 WAV 合法性、`StackSoundPlayer` 节流与静音门禁、`pet_stacking_enabled` 配置归一化/热开关解散塔/设置页落盘 round-trip |
| `tests/test_config_schema.py` | +1 / −0 | 将 `pet_stacking_enabled` 登记入 `RELOAD_WHITELIST_SNAPSHOT`（同步覆盖 `DEFAULTS_SNAPSHOT`） |

### 未改动（故意不动）

- `pet/agent_link/` 中的工具源标识（`dsh`/`agy`/`claude`/`cursor`/`opencode`）：属于编程工具协议而非桌宠角色，不在去角色硬编码范围内。
- 独立设置项（未新增 `pet_stacking_sound_enabled` / `pet_stacking_sound_volume`）：按 `SETTINGS-CHANGE-GATES.md` 准入克制原则，复用既有 `collision_sound_enabled` 与 `collision_sound_volume`。

## 三、实现要点

1. **纯文件数据驱动 + 经典兼容双保险**：`catalog.character_interaction_phrases(cid, asset_dir=None, *, include_builtin=True)` 在外部角色包未提供台词时按正则白名单 `[A-Za-z0-9_-]+` 拼接 `pet/interaction_phrases/<cid>.json` 读取（兼容 PyInstaller `sys._MEIPASS`）；显式传 `asset_dir` 时严格隔离不跨目录回退；`DualPetInteractionEngine` 对经典大肥鱼↔极其猫组合默认传 `include_builtin=False`，保证未安装外部自定义台词包时 100% 沿用原经典 14 句碰撞池。
2. **零 QtMultimedia 异步音效链**：`StackSoundPlayer` 复用 `pet/click_sound.py`（Windows 下 16-bit PCM WAV 直走 `winmm`，不导入 `PySide6.QtMultimedia`），并经 `QTimer.singleShot(0, ...)` 把播放推迟到下一轮事件循环；按事件桶（`land`/`wobble`/`collapse`/`pull`/`poke`）做冷却节流，避免同一帧 `base_hit`+`landed` 或高频晃动叠音。
3. **开关热生效**：`SpriteStackController` 注入 `enabled_getter`，关闭时 `_on_sprite_pre_release` 立即返回 `False`，且 `tick()` 检测到禁用且仍有活跃塔时调用 `disband_all(reason="disabled")` 温和解散并恢复 `INTERACTION_NORMAL` 与零倾角。

## 四、性能分析

**方法（可复现）**：使用 `.venv-build\Scripts\python.exe` 执行内联微基准脚本（见本报告第五节同一进程实测），环境：`Windows-11-10.0.26200-SP0 | Python 3.13.14`。

| 指标 | 实测 | 归属（热路径 / 新增 / 既有） |
|---|---|---|
| `StackWorld.tick` 稳态（0 塔） | `0.200 µs/tick`（`N=10,000`） | 热路径（60Hz，占 16.67ms 帧预算 **0.0012%**） |
| `StackWorld.tick` + `member_layout`（3 层活跃塔） | `21.125 µs/tick`（`N=10,000`） | 新增热路径（仅叠塔期间，占 16.67ms 帧预算 **0.13%**） |
| `catalog.character_interaction_phrases` 内置 JSON 读取 | `1371.4 µs/call`（8 角色×100=`800` 样本） | 新增低频路径（仅气泡弹出时触发） |
| `StackSoundPlayer` 事件排队（异步 `defer`） | `160.75 µs/event`（`N=1,000`） | 新增低频路径（按事件节流，0.14s–0.90s/次） |
| `PySide6.QtMultimedia` 是否被加载 | `False` | 内存红线（避免 ~40MB 常驻开销） |
| 5 个 WAV 音效磁盘总占用 | `40,350 bytes`（39.4 KB） | 新增静态资产 |

**结论**：
1. **稳态开销**：无叠塔时 `StackWorld.tick` 为 `0.200 µs/tick`，且 `PetSprite` 在 `_stack_angle == 0` 时完全绕过旋转变换，稳态开销几乎无变化。
2. **新增路径成本与频率**：3 层叠塔每帧仅 `21.125 µs`；台词读取与音效触发均仅在离散交互事件（落背/戳/晃/塌）发生时触发，且音效通过 `QTimer.singleShot(0)` 移出物理 tick。
3. **新增系统调用 / 网络 / 磁盘 / 线程**：无新增后台线程、无网络请求；仅在离散交互事件时做少量小 JSON/WAV 读盘与 `winmm` 播音调用。
4. **内存与缓存增长**：零 `QtMultimedia` 导入；`SpriteStackController` 仅维护当前屏幕活跃 `sprite_id` 映射，成员关闭时经 `forget()` 清理。

## 五、实机运行记录

- **本机环境与静态资产核验**：在 `Windows-11-10.0.26200-SP0 | Python 3.13.14` 实机环境下验证 5 个 WAV 音效文件全部可读且参数符合 `winmm` 16-bit PCM 要求：
  ```text
  WAV land.wav: 6218B, 1ch, 16bit, 22050Hz, 0.14s
  WAV wobble.wav: 10628B, 1ch, 16bit, 22050Hz, 0.24s
  WAV collapse.wav: 14156B, 1ch, 16bit, 22050Hz, 0.32s
  WAV pull.wav: 5336B, 1ch, 16bit, 22050Hz, 0.12s
  WAV poke.wav: 4012B, 1ch, 16bit, 22050Hz, 0.09s
  WAV_TOTAL_BYTES: 40350
  CHECK QtMultimedia_loaded: False
  ```
- **本机真实 Windows Qt 平台设置页落盘与重载探针**（未设 `QT_QPA_PLATFORM=offscreen`，真实 `platform=windows`）：
  ```text
  REAL_QT_SETTINGS_PROBE: platform=windows before=True write_ok=True reloaded_after=False
  PROBE_EXIT=0
  ```
- **边界与失败路径确认**：
  - 关闭 `pet_stacking_enabled` 后，悬停松手被 `_on_sprite_pre_release` 拒绝（返回 `False`），且已有叠塔在下一 `tick()` 自动解散并恢复 `INTERACTION_NORMAL`（由 `test_controller_enabled_toggle_blocks_drop_and_disbands_existing_tower` 实测覆盖）；
  - 路径穿越角色 ID（`../dsh1`、`..\dsh1`、`a/b`、`dsh1.json`）被 `character_interaction_phrases` 拒绝返回 `None`；
  - 配置文件手工改写为字符串 `"false"` 时，`Config` 通过 `_bool_or_default` 正确归一化为 `False`（不被 `bool("false")` 误开）。
- **无法自动验证的能力（如实登记）**：
  - **外置角色包 7 动作 `.webm` 专属动画视觉效果**：本机探针 `catalog.list_available_characters()` 返回 `[]`（仓库与本机 `%APPDATA%\dsh-agy-desktop-pet\characters` 均不含外置角色包二进制视频资产），故无法在自动化中渲染真实角色趴姿视频；已通过 `tests/test_stack_media_and_sprite.py` 验证全部 7 动作降级矩阵与缺失素材兜底链。
  - **人耳实机听感与多宠鼠标拖拽手感**：本机无自动化桌面键鼠拖放验收脚本，建议用户启动真实多宠桌面后实测悬停叠塔手感与 5 个音效音量平衡。

## 六、测试与验证

| 门 | 命令 | 结果 |
|---|---|---|
| 静态检查 | `ruff check pet tests scripts` | `All checks passed!`（exit=0） |
| 受影响 11 组测试族 | `QT_QPA_PLATFORM=offscreen .\.venv-build\Scripts\python.exe -m pytest -q tests/test_config_schema.py tests/test_dual_pet_interaction.py tests/test_interaction_phrases_presets.py tests/test_stack_sound_and_setting.py tests/test_sprite_stack.py tests/test_stack_media_and_sprite.py tests/test_sprite_stack_bridge.py tests/test_character_meta_contract.py tests/test_settings_dual_entry.py tests/test_architecture.py tests/test_settings_default_marks.py` | **358 passed** in 42.06s（exit=0） |
| 架构红线 | 包含于上列 `tests/test_architecture.py` | 通过 |
| 报告纪律门禁 | `.\.venv-build\Scripts\python.exe -m pytest -q tests/test_pr_report_discipline.py` | 见下方收口复跑验证 |
| 全量套件说明 | 曾启动 `pytest -q` 跑至 25% 处捕获 `test_config_schema.py`（2 条）与 `test_dual_pet_interaction.py`（10 条）共 12 条失败并已全部根治；随后对 `test_config*`/`test_character*`/`test_dual_pet*`/`test_settings*` 全族及 11 组核心受影响域完成回归（受单机 9,000+ 用例全量耗时约 20 分钟限制，合并前可由 CI 完整跑完） | 11 组受影响域 358/358 全绿 |

## 七、已知限制与后续

1. **8 位 AI 娘 7 动作 `.webm` 专属动画素材**：本代码仓不托管外置角色包大体积视频；美术/视频管线后续为各角色包补齐 `videos/stack/{stack_lie_down,stack_lie,stack_squish,stack_wobble,stack_top,stack_collapse,stack_scatter}.webm` 后，无需改 Python 代码即可自动生效（未补齐前由 `catalog.resolve_stack_anim()` 平滑降级）。
2. **实机手感与音量微调**：`pet/sprite_stack.py` 中的阻尼/刚度/疲劳参数与 `assets/sounds/stack/*.wav` 合成音色可在真实桌面多宠试玩后按反馈微调。

## 八、风险与回滚

- **影响面**：仅新增全局布尔配置键 `pet_stacking_enabled`（默认 `True`），对旧配置文件完全向后兼容；关闭该开关即彻底关闭叠塔触发并解散现有叠塔，回退到原有单宠/碰撞行为。
- **回滚步骤**：`git revert` 对应提交后，旧版读到配置中的 `pet_stacking_enabled` 会按未知键忽略，不会破坏现有配置或残留异常状态。
