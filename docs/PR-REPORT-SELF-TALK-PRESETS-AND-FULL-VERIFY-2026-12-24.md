# 按角色自言自语预设（方案 A）、菜单彩蛋门控与全量 79 条失败清零验收

> **基线**：`484a2ab`（`main`，当前工作区累计自 `484a2ab` 起的全部未提交改动；前序多角色平级召唤改动另见 2026-12-22 报告）
> **分支**：`main`　**日期**：`2026-12-24`
> **范围**：本轮核心新增 13 个文件（含 9 份预设 JSON、2 个纯逻辑模块、2 个测试文件）+ 接线/修复 20+ 文件 + Wave 1/2 回归测试修复（覆盖全仓 423 个测试文件验收；整个工作区相对 `484a2ab` 共 208 modified / 109 deleted / 19 untracked，不含本地 `staging/`）
> **关联**：[`PR-REPORT-MULTI-CHARACTER-SUMMON-2026-12-22.md`](PR-REPORT-MULTI-CHARACTER-SUMMON-2026-12-22.md)、[`SETTINGS-CHANGE-GATES.md`](SETTINGS-CHANGE-GATES.md)、[`INDEX.md`](INDEX.md)

## 一、核心特性

本轮工作解决三个互相衔接的工程问题，并完成全仓 423 个测试文件的终态全绿验收：

| # | 能力 | 说明 |
|---|---|---|
| 1 | 按角色自言自语预设（方案 A） | 新增纯逻辑零 Qt 模块 `pet/self_talk.py` 与 9 份外置内置预设 JSON（`pet/self_talk_presets/{_default,dsh1,gemini,claude,gpt,grok,kimi,qwen,glm}.json`）。仅 `dsh1` 保留原有 5 句与 `assets/big_blue_fat_fish` 配图目录，其余角色默认纯文本（`image_dir: ""`），支持角色包 `manifest.json`/`character.json` 覆写与 `<char_dir>/self_talk_images/` 自动发现；每只桌宠保留独立自定义能力（新增每宠持久键 `self_talk_by_character`），老配置迁移仅将用户手改内容归入 `dsh1`，不污染其他角色预设。 |
| 2 | 右键菜单彩蛋按角色门控 | 新增纯逻辑零 Qt 模块 `pet/character_easter_egg.py`：仅大肥鱼（`dsh1`）保留原有 `ojingjing`（「厉害了我的鲸」）彩蛋入口；其余角色当前留空并隐藏该菜单项，同时预留 `character_profiles[cid]["menu_easter_egg"]` 与角色包 `manifest.json`/`character.json` 扩展接口。 |
| 3 | 三处既有缺陷 + Wave 1/2 全量 79 条测试失败清零 | 修复 `pet/probability_rebalance.py`、`pet/config.py`、`pet/click_talk_dialog.py` 等三处既有问题；清零 Wave 1（A/B/C 组 38 条）与 Wave 2（D 组 41 条按现行 `lossless-frame-v1` 外置帧序列规格重构并引入共用工厂 `tests/_media_fixtures.py`），将全仓 423 文件 `pytest` 基线从 `9,140 passed / 79 failed` 收敛为 `9,220 passed / 0 failed / 31 skipped / 0 errors`。 |

**红线 / 不变量**：
- `pet/self_talk.py` 与 `pet/character_easter_egg.py` 保持纯逻辑零 Qt 依赖（受 `tests/test_architecture.py` 守护）；
- 兼容直写 `self_talk_texts` / `self_talk_image_dir` 单键的旧调用路径，且在设置页未改动文案/配图直接保存时不固化角色覆写；
- `dsh1` 既有默认自言自语台词、配图目录与右键彩蛋行为 100% 向后兼容；
- 不破坏单宠独立档案（`config-slot-N.json`）与单宠重置语义。

## 二、修改文件说明

> 下表列出本轮（自言自语预设、菜单彩蛋门控、三处既有修复、打包同步与测试基线清零）的核心文件与增删行数（数值来自 `git diff --numstat` 相对 `484a2ab`；部分同时被 2026-12-22 改造触及的共享文件增删数为相对 `484a2ab` 的累计值）。

### 实现与预设资源

| 文件 | 增删 | 改动意图 |
|---|---|---|
| `pet/self_talk.py` | 新增（+456） | 纯逻辑零 Qt 模块：内置 JSON 预设加载/缓存/重载（`load_builtin_presets` / `reload_builtin_presets`）、角色包 manifest 覆写与 `self_talk_images/` 自动发现（`_character_pack_self_talk` / `_dir_has_images`）、老配置迁移（`migrate_legacy_self_talk` 仅把用户手改迁到 `dsh1`）、有效值解析与单键兼容吸纳（`resolve_effective_self_talk` / `update_character_override`）。 |
| `pet/character_easter_egg.py` | 新增（+189） | 纯逻辑零 Qt 模块：实现 `resolve_character_easter_egg` / `has_character_easter_egg` / `easter_egg_enabled_for`，保留 `dsh1` 既有彩蛋，其余角色默认返回 `None` 并预留 `character_profiles` 与 manifest 扩展口。 |
| `pet/self_talk_presets/*.json`（9 份） | 新增（+97） | 外置 `_default`、`dsh1`、`gemini`、`claude`、`gpt`、`grok`、`kimi`、`qwen`、`glm` 9 份默认预设；仅 `dsh1` 配 `assets/big_blue_fat_fish`，其余角色 `image_dir` 默认 `""`。 |
| `pet/config.py` | +141 / −35 | 注册每宠键 `self_talk_by_character`（默认 `{}`），接入加载时老配置迁移与按角色有效值解析，并修复既有 schema/默认配置一致性问题。 |
| `pet/pet_profiles.py` | +37 / −1 | 将 `self_talk_by_character` 纳入 `PER_PET_SETTING_KEYS`，确保单宠读写与重置自动隔离覆盖项（含前序 `allocate_slot_for_character` 累计）。 |
| `pet/settings_slot_config.py` | +40 / −0 | 在 `SlotRoutedConfig.set` 拦截 `self_talk_texts`、`self_talk_image_dir`、`self_talk_by_character`、`character` 四键写入，保持角色覆写字典与有效值同步。 |
| `pet/window_alerts.py` | +5 / −10 | `read_self_talk_texts` 委托 `pet/self_talk.py` 按 `character_id` 回退对应角色预设，移除硬编码大肥鱼默认值。 |
| `pet/window.py` | +9 / −3 | 初始化与刷新自言自语台词时传入 `character_id`；同步直播捕获窗口标题为 `DSH-AGY 桌宠`。 |
| `pet/overlay_shell.py` | +263 / −47 | 切换角色（`switch_character`）与重载配置时同步刷新自言自语台词与配图目录（含前序多角色召唤改造累计）。 |
| `pet/context_menus/registry.py` | +33 / −5 | `ojingjing` 菜单项接入 `character_easter_egg` 按角色门控；仅存在有效彩蛋配置的角色可见，并支持从扩展接口读取自定义标题/提示。 |
| `pet/settings_pet_controls.py` | +113 / −12 | 在「互动 · 自言自语」顶部构建角色预设状态卡片与「恢复当前角色默认」按钮（`resetSelfTalkPresetButton`），编辑态自动联动启禁用。 |
| `pet/settings_interaction.py` | +7 / −3 | 同步互动页自言自语预设卡片的数据读取、写回与重置回调接线。 |
| `pet/modern_settings_dialog.py` | +17 / −42 | 接线自言自语未改动时不固化覆写与点击重置恢复角色默认逻辑（含前序净减行累计）。 |
| `pet/probability_rebalance.py` | +1 / −1 | 修复三处既有问题之一：概率重平衡边界校验修正。 |
| `pet/click_talk_dialog.py` | +14 / −2 | 修复三处既有问题之一：点击对话弹窗状态与文案边界处理。 |
| `scripts/build_onedir.ps1`、`scripts/build_macos.sh`、`scripts/build_linux.sh` | +23 / −15 | 三端打包脚本同步打入 `pet/self_talk_presets` 数据目录，确保冻结包可读取全部内置 JSON 预设。 |
| `docs/SETTINGS-CHANGE-GATES.md`、`docs/INDEX.md` | +24 / −0（另含本报告登记） | 记录 `self_talk_by_character` 持久键门控、UI 变更与本轮 PR 报告索引登记。 |

### 测试与验证基础设施

| 文件 | 增删 | 覆盖 |
|---|---|---|
| `tests/test_self_talk_character_presets.py` | 新增（+366） | 端到端聚焦回归：9 份内置预设与打包契约、角色包 manifest 覆写与 `self_talk_images/` 自动发现、方案 A 每宠隔离与切角色热重载、老配置迁移仅保留手改至 `dsh1`、语音预缓存 `collect_lines`、设置页预设卡片/未改不固化/重置与 720px/1100px 宽度不裁切、右键菜单彩蛋按角色门控及双扩展接口。 |
| `tests/_media_fixtures.py` | 新增（+220） | Wave 2 共用媒体测试夹具工厂（`make_frameseq_clip`、`build_frameseq_character_pack`、`build_synthetic_webm`），统一外置 `lossless-frame-v1` 帧序列测试构建。 |
| `tests/test_architecture.py` | +3 / −0 | 将 `pet/self_talk.py` 与 `pet/character_easter_egg.py` 登记至纯逻辑零 Qt 守护名单。 |
| `tests/test_click_talk_dialog.py`、`tests/test_config_schema.py`、`tests/test_pet_profiles.py` | +93 / −7 | 三处既有缺陷的定向回归用例补齐与预期同步。 |
| Wave 1（A/B/C 组 38 条）与 Wave 2（D 组 41 条）涉及的既有测试文件 | 跨 `tests/` 批量收敛 | 修复外置帧序列规格迁移、品牌/路径重塑、菜单/托盘/设置页与媒体解码测试断言偏差，清零全部 79 条基线失败（含 `tests/conftest.py` +35 / −0 与 `tests/test_frameseq_bundle_gate.py`、`tests/test_webm_clip_broker_feed.py`、`tests/test_chat_subsystem.py`、`tests/test_move_sync.py` 等）。 |

### 未改动（明确边界）

- `pet/menu_templates/modern-default-v1.json`：保持 `ojingjing` 动作 ID 与菜单模板结构不变，靠 `MENU_ACTIONS.available_ids` 门控自然过滤，用户自定义菜单布局零迁移破坏。
- `staging/`（本地未跟踪角色参考素材与技能包草稿）：不属于仓库源码，清理根目录临时目录时完整保留，不纳入提交。

## 三、实现要点

- **配置模型（方案 A：单宠独立 + 按角色分槽覆写）**：在每宠档案 `config-slot-N.json` 中新增 `self_talk_by_character: {cid: {"texts"?: [...], "image_dir"?: str}}`，同时继续维护同步投影字段 `self_talk_texts` / `self_talk_image_dir` 供旧读写点平滑兼容。切换角色时，`SlotRoutedConfig.set("character", ...)` 与 `OverlayShell.switch_character` 实时按新角色重算有效文案与配图目录；用户未修改时绝不写入覆写项，保证升级新预设后能自动生效。
- **老配置无损迁移**：`migrate_legacy_self_talk` 仅在旧配置缺少 `self_talk_by_character` 时触发；若检测到文案或配图与旧版大肥鱼默认值不同（即用户手改过），仅将手改项迁入 `self_talk_by_character["dsh1"]`，其他角色切换时自动获得各自预设而不会被大肥鱼旧默认值污染。
- **彩蛋门控与扩展分层**：`resolve_character_easter_egg` 按优先级 `character_profiles[cid]["menu_easter_egg"]` → 角色包 `manifest.json`/`character.json` → `BUILTIN_CHARACTER_EASTER_EGGS`（当前仅 `dsh1` 非空）解析；返回 `None` 时 `MENU_ACTIONS.available_ids` 自动过滤 `ojingjing`，菜单构建器同步跳过孤立分隔符。
- **Wave 2 测试夹具统一**：随着角色包全面切换至外置 `lossless-frame-v1` 帧序列规格，旧测试散落手写目录结构导致 41 条 D 组失败；抽出 `tests/_media_fixtures.py` 统一生成合规范的帧序列包与合成 webm，消除重复夹具漂移。

## 四、性能分析

**方法（可复现）**：在本机真实 Windows 11 桌面环境（`QT_QPA_PLATFORM=windows`）运行基准探针，对 `pet/self_talk.py` 与 `pet/character_easter_egg.py` 的核心函数在预热 5 次后采集 100–500 次样本，统计中位数（median）与 p95。
**命令**：`$env:PYTHONPATH='.'; .\.venv-build\Scripts\python.exe <scratch>\probe_self_talk_verify.py`
**环境**：`Windows-11-10.0.22631-SP0` / `Python 3.13.14` / `PySide6` / `QPA=windows`

| 指标 | 实测（median / p95） | 样本量 | 归属（热路径 / 新增 / 既有） |
|---|---|---|---|
| `self_talk.reload_builtin_presets()`（读取全部 9 份内置 JSON） | **0.752 ms** / **1.483 ms** | n=100 | 新增（启动冷加载一次，此后内存缓存） |
| `self_talk.resolve_effective_self_talk("gemini", {})` | **1.697 ms** / **2.372 ms** | n=500 | 新增（仅配置加载/切角色/打开设置页触发） |
| `self_talk.resolve_effective_self_talk("dsh1", {})` | **1.661 ms** / **2.273 ms** | n=500 | 新增（同上） |
| `self_talk.migrate_legacy_self_talk(default -> gemini)` | **3.286 ms** / **4.208 ms** | n=500 | 新增（单次迁移路径，新配置不触发） |
| `character_easter_egg.resolve_character_easter_egg(cfg, "dsh1")` | **0.009 ms** / **0.010 ms** | n=500 | 新增（仅弹出右键菜单时触发，命中内置常量） |
| `character_easter_egg.resolve_character_easter_egg(cfg, "gemini")` | **0.608 ms** / **0.901 ms** | n=500 | 新增（仅弹出右键菜单时触发，未命中内置后探测 manifest） |
| `self_talk._dir_has_images(img_dir)`（含 1 张 PNG） | **0.087 ms** / **0.122 ms** | n=200 | 新增（仅角色包自动发现配图目录时触发） |

**结论**：
1. **稳态开销**：0 变化。动画帧循环、物理/碰撞 tick、定时轮询均未新增任何调用；自言自语定时器触发播放时直接读取已缓存的 `self._self_talk_texts` / `self._self_talk_images`。
2. **新增路径成本与触发频率**：全量 JSON 预设冷加载 <1.5 ms（进程级一次）；配置加载/切角色解析 ~1.7 ms（低频交互事件）；右键菜单彩蛋门控 `dsh1` ~0.009 ms、非 `dsh1` ~0.61 ms（仅用户右键时执行一次）。
3. **系统调用 / 网络 / 磁盘 / 线程**：零新增线程、零网络请求；仅在首次加载预设时读取 9 份本地小 JSON（合计 ~3 KB），以及切角色/弹右键时对角色包目录做少量本地只读 `stat`/`listdir`。
4. **内存与缓存**：模块级预设字典常驻 9 份短文本列表，内存增量 <20 KB，无随运行时间增长的缓存。

## 五、实机运行记录

在本机真实 Windows 11 图形环境（`QT_QPA_PLATFORM=windows`，非 `offscreen`、非 CI、非 mock 设置弹窗）执行探针，原始输出如下：

```text
$env:PYTHONPATH='.'; .\.venv-build\Scripts\python.exe <scratch>\probe_self_talk_verify.py

ENV: Windows-11-10.0.22631-SP0 | Python 3.13.14 | QPA=windows
PERF reload_builtin_presets(9 json, n=100): median=0.752ms p95=1.483ms
PERF resolve_effective_self_talk(gemini, cached, n=500): median=1.6971ms p95=2.3715ms
PERF resolve_effective_self_talk(dsh1, cached, n=500): median=1.6605ms p95=2.2727ms
PERF migrate_legacy_self_talk(default->gemini, n=500): median=3.2863ms p95=4.2081ms
PERF resolve_character_easter_egg(dsh1, n=500): median=0.0086ms p95=0.0099ms
PERF resolve_character_easter_egg(gemini, n=500): median=0.6082ms p95=0.9008ms
PERF _dir_has_images(1 png, n=200): median=0.0869ms p95=0.1219ms
BUILTIN_PRESETS(9): ['_default', 'claude', 'dsh1', 'gemini', 'glm', 'gpt', 'grok', 'kimi', 'qwen']
GUI_SETTINGS(gemini): lines=6 img='' reset_default=False reset_edited=True reset_restored=False restored_lines=6 btn_visible=True btn_w=130
GUI_SETTINGS(dsh1): lines=5 img='assets/big_blue_fat_fish' reset_default=False btn_visible=True
MENU_EASTER_EGG: dsh1_has_ojingjing=True first_dsh='厉害了我的鲸' gemini_has_ojingjing=False first_gem='看看屏幕'
MIGRATE_SIG=(raw: 'Mapping[str, Any]') -> 'dict[str, dict[str, Any]]' RESULT_TYPE=dict
LEGACY_MIGRATION: by_char_keys=['dsh1'] dsh1_kept_manual=True gemini_got_own_preset=True
```

- **用户可见行为确认**：
  - `gemini` 角色在真实 `ModernSettingsDialog`「互动 · 自言自语」标签页加载 6 句专属台词、配图目录为空 `''`，且「恢复当前角色默认」按钮真实渲染可见（宽 `130px`），默认未改动时置灰（`reset_default=False`）；编辑文案后按钮实时点亮（`reset_edited=True`），点击后恢复 6 句默认预设并重新置灰（`reset_restored=False`）。
  - `dsh1` 角色保持原有 5 句大肥鱼台词与 `assets/big_blue_fat_fish` 配图目录，且右键菜单首项保持「厉害了我的鲸」（`dsh1_has_ojingjing=True`）。
- **边界与失败/禁用路径观察**：
  - 非 `dsh1` 角色（如 `gemini`）在默认无自定义彩蛋时，右键菜单严格隐藏 `ojingjing`（`gemini_has_ojingjing=False`），菜单首项直接落至正常功能项「看看屏幕」，无孤立分隔符。
  - 老配置携带用户手写台词与自定义目录并切到 `gemini` 时，`migrate_legacy_self_talk` 仅生成 `by_char_keys=['dsh1']`：`dsh1` 完整保留手改内容（`dsh1_kept_manual=True`），`gemini` 获得自身 6 句纯文本预设（`gemini_got_own_preset=True`）。
- **无法自动验证的能力**：
  - 本机为 Windows 11，未在 macOS / Linux 真机执行打包脚本 `scripts/build_macos.sh` / `scripts/build_linux.sh` 构建产物验证（三端脚本均已通过 `tests/test_self_talk_character_presets.py::test_builtin_presets_files_and_packaging_contract` 静态契约断言校验打入 `self_talk_presets`）。

## 六、测试与验证

| 门 | 命令 | 结果 |
|---|---|---|
| 静态检查 | `ruff check pet/ tests/`（`ruff 0.17.8`） | **All checks passed!**（`exit 0`，`92 ms`） |
| 本轮聚焦回归 | `.\.venv-build\Scripts\python.exe -m pytest -q tests/test_self_talk_character_presets.py` | 8 passed / 0 failed |
| 架构与交付纪律门禁 | `.\.venv-build\Scripts\python.exe -m pytest -q tests/test_pr_report_discipline.py tests/test_architecture.py tests/test_self_talk_character_presets.py` | **257 passed / 0 failed**（`4.38s`，`exit 0`） |
| 全量 423 文件分片回归 | 3 批 × 4 片并行运行 `QT_QPA_PLATFORM=offscreen` `.\.venv-build\Scripts\python.exe -m pytest -q --tb=line`（`.scratch/self-talk-and-full-verify/run_full_pytest_shards.py`） | **423/423 文件：9,220 passed / 0 failed / 31 skipped / 0 errors**（累计 wall `549.71s`，3 批 12 片全部 `exit 0`；对比上轮 `9,140 passed / 79 failed / 30 skipped`，79 条失败全部清零） |

**全量分片明细（2026-12-24 终态实测）**：
- **Batch 0/3**（141 文件，wall `161.04s`，`exit 0`）：`3,104 passed / 0 failed / 15 skipped / 0 errors`
- **Batch 1/3**（141 文件，wall `216.24s`，`exit 0`）：`3,183 passed / 0 failed / 11 skipped / 0 errors`
- **Batch 2/3**（141 文件，wall `172.43s`，`exit 0`）：`2,933 passed / 0 failed / 5 skipped / 0 errors`

## 七、已知限制与后续

- 除 `dsh1` 外，其余 8 个内置角色的菜单彩蛋槽位目前均留空（`None`），待后续角色专属彩蛋文案与素材定稿后，可直接通过角色包 `manifest.json` / `character.json` 的 `menu_easter_egg` 字段或 `BUILTIN_CHARACTER_EASTER_EGGS` 填入，无需改动菜单门控逻辑。
- Windows 商店版 Python 3.13（`.venv-build`）多进程同时启动时存在 `venvlauncher` exit 101 竞态，并行分片运行测试时需错峰拉起（已在 `.scratch/self-talk-and-full-verify/run_full_pytest_shards.py` 采用）。

## 八、风险与回滚

- **配置迁移与兼容性**：新增每宠持久键 `self_talk_by_character`（默认 `{}`），老版本读取含该键的 `config-slot-N.json` 时会忽略未知键并继续使用同步写回的 `self_talk_texts` / `self_talk_image_dir`，不会报错或丢数据。
- **回滚步骤**：`git revert` 对应提交即可回退全部代码与预设目录；既有 `config-slot-N.json` 中若残留 `self_talk_by_character` 键不影响旧版运行，亦可通过设置页单宠重置清空。
