# PR 交付报告：Wave A/B/C（aboutme 在线包校验闭环、主/子槽位生命周期与双入口设置重构）

> **基线**：`9013694`（`main`）
> **分支**：`main`　**日期**：`2026-12-24`
> **范围**：66 个变更文件（实现 29 [含新增 5]、测试 35 [含新增 6]、文档 3 [含本报告]；`staging/` 与 `.scratch/` 保持未纳入）
> **关联**：[SETTINGS-CHANGE-GATES.md](SETTINGS-CHANGE-GATES.md)、[ONEDIR_PACKAGING.md](ONEDIR_PACKAGING.md)、[PR-REPORT-TEMPLATE.md](PR-REPORT-TEMPLATE.md)

## 一、核心特性

本批次一次性落地 Wave A / Wave B / Wave C 三波里程碑并完成 `webm-chat` onedir / portable zip / `setup.exe` 重打包与全门禁复测：

| 波次 | 核心交付 |
|---|---|
| **Wave A** | `pet/aboutme_download.py` 切片落盘即写规范 `meta.json`（`content_sha`/`encoder`/`fps`/`frames`）；兼容 `aboutme-pets` 全 9 角色缺失 `click`/`turn`/`move` 与 `dsh1-pet` 的 `日常起居`/`未分类` 映射（兜底 `idle`），`character_pack.core_gaps` 对 `source=="aboutme"` 要求可播 `idle` + 全帧与 `meta.json` 完好；安装收口写 `active.json` 前强制复核，失败清理半成品/回滚并向 UI 透传原因（含 Windows `_TargetLock` 释放后再删新目录修复）；卡片显示「不含专属点击/转向动作，将使用待机替代」；`drop_gravity` 默认值改 `True`。 |
| **Wave B** | 彻底移除托盘与桌宠右键全部「切换角色」UI 入口（历史布局 JSON 残留自动平滑丢弃）；新增零 Qt `pet/slot_id.py`（主槽规范 `int` `0..128`，子槽规范 `str` `"N-M"`，严禁子子槽）；一主槽唯一对应一主角色（取消召唤保留永久 `config-slot-N.json`，再召复活继承；启动期自动清理历史重复非活跃主槽旧档）；右键「再来一只」无论点主/子宠均在所属主槽下分配最小空子槽 `slot-N-M` 并克隆主宠当前设置；`overlay-active-pets.json` 升 v3 兼容读取 v1/v2，正常重启保留活跃子槽，显式退出子宠立即删 `config-slot-N-M.json` 并释放槽号，主宠退出/卸载连带退出并清理全部 `slot-N-*`。 |
| **Wave C** | 设置菜单双入口重构（方案 1）：托盘进入（`settings_scope="tray"`）标题「桌宠总体设置」、11 域全量标注作用域徽章（`程序全局`/`全体角色`/`按所选对象`），双作用域板块挂载统一对象选择器（`default` / `sync_all` / `slot:N` / `slot:N-M` / `character:cid`），彻底取消偷偷写 `slot-0` 并以 `default_pet_settings` 持久化全体默认模板、以 `CMD_APPLY_PET_SETTINGS` 精准热重载受影响活跃宠；碰撞页拆分，关闭 `collision_enabled` 不再隐藏全局物理 4 参；桌宠右键进入（`settings_scope="pet"`）标题「正在设置：`<角色名>（<slot-N / slot-N-M>）`」，精简为 3 聚焦页（外观与物理 / 点击与自言自语 / 扮演与联动含 `agent_source`），侧栏提供「前往总体设置…」（先保存 → 写 `overlay-settings-request.json` → 关窗释放 `settings.lock` → 主进程拉起总体设置）。 |

## 二、修改文件说明

以下统计对应 `git diff --numstat`（基线 `9013694`）及新增文件行数（不含本报告与 `docs/INDEX.md`）：

### 实现（29 个文件，其中新增 5 个零耦合/专责模块）

| 文件 | 增删 | 改动意图 |
|---|---|---|
| `pet/aboutme_download.py` | +228 / −65 | 切片后原子写规范 `meta.json`；升级中文/英文类别与动画名关键词映射（含 `日常起居`/`未分类` 兜底 `idle`）；索引标 `source="aboutme"`；写 `active.json` 前强制 `load_index()` + `core_gaps()` 复核，失败清理/回滚并抛明确原因。 |
| `pet/character_pack.py` | +24 / −1 | `CharacterIndex` 新增向后兼容 `source` 字段；`core_gaps` 对 `aboutme` 源要求 `("idle",)` + 全帧与 `meta.json` 完整，标准包维持 5 类全闭包。 |
| `pet/pack_download.py` | +115 / −11 | `install_part` 新增 `require_core`（`aboutme` 源自动启用）收口复核与回滚；退出 `_TargetLock` 释放锁句柄后再清理失败新建目录（修复 Windows 锁句柄残留）。 |
| `pet/catalog.py` | +4 / −0 | 补充 `character_pack_active` 经 `core_gaps` 生效的源兼容说明，保持 `character_display_name` 零 `core_gaps` 轻量路径。 |
| `pet/character_packs_page.py` | +68 / −2 | `_friendly_error` 透传 `core_gaps`/收口失败明细；对缺少 `click`/`turn` 的 `aboutme` 包显示「不含专属点击/转向动作，将使用待机替代」；core 分件启用 `require_core=True`。 |
| `pet/config.py` | +8 / −3 | `drop_gravity` 默认与归一化改 `True`；`_MENU_LAYOUT_DROPPED_ACTIONS` 纳入退役的 `character`/`switch_character`；登记 `default_pet_settings` 全局键供托盘默认模板持久化。 |
| `pet/slot_id.py` | +140 / −0（新增） | 零 Qt 纯逻辑 `SlotId`（`int \| str`）规范化、主/子槽判定、父槽提取、`child_slot_id` 禁子子槽、排序键 `slot_sort_key` 与档案名解析。 |
| `pet/pet_profiles.py` | +393 / −93 | 全量支持主槽 `int` + 子槽 `"N-M"`；活跃集升 v3 并无损读取 v1/v2；新增 `reconcile_main_slot_profiles`、`allocate_main_slot_for_character`、`allocate_child_slot`、`delete_slot_profile`、`child_slots_of`、`scan_slot_profiles`。 |
| `pet/overlay_spawn_state.py` | +31 / −7 | 透传主/子槽分配、去重清理、删子档与扫描 API。 |
| `pet/settings_slot_config.py` | +7 / −5 | 消除 `int(slot_id)` 硬假设，路由全面兼容 `slot-N` 与 `slot-N-M`，子槽 `is_main_identity=False`。 |
| `pet/overlay_settings_command.py` | +92 / −19 | `target` 与实例正则兼容 `slot-N-M`；新增 `CMD_APPLY_PET_SETTINGS` 多目标热重载指令（携带 `targets: list[SlotId]`）。 |
| `pet/slot_manager.py` | +19 / −10 | 配置路径、会话目录与 runtime marker 兼容 `SlotId` 与 `slot_token`。 |
| `pet/overlay_shell.py` | +453 / −150 | 启动期调用 `reconcile_main_slot_profiles`；托盘唯一主槽召唤 vs 右键子槽 `slot-N-M`（继承所属主宠当前设置、无子子槽）；子槽显式退出删档与主槽退出/卸载级联清理；`drop_gravity` 缺省回退 `True`；托盘设置不再偷绑 `slot-0`；消费 `CMD_APPLY_PET_SETTINGS` 与 `overlay-settings-request.json` 交接巡检。 |
| `pet/app.py` | +158 / −57 | 删除 legacy 托盘「切换角色」入口及废弃接线；启动期主槽去重；CLI `--slot` 支持子槽；兼容 `settings_scope`/`initial_page` 与 handoff 交接拉起总体设置。 |
| `pet/__main__.py` | +5 / −1 | 支持 `--settings-scope`、`--initial-page` 与子槽 `--instance slot-N-M` 解析。 |
| `pet/context_menus/registry.py` | +7 / −4 | 移除 `character`（「切换角色」）注册项，以单条 `rename_character`（「重命名当前角色…」）承载重命名入口。 |
| `pet/context_menus/shared.py` | +7 / −27 | 移除右键「切换角色」子菜单，保留重命名与「再来一只」子角色入口。 |
| `pet/menu_templates/modern-default-v1.json` | +1 / −1 | 默认菜单模板节点 `character` 替换为 `rename_character`。 |
| `pet/sprite_menu_facade.py` | +3 / −14 | 清理右键「切换角色」菜单钩子。 |
| `pet/window.py` | +0 / −13 | 清理旧窗口「切换角色」菜单回调属性。 |
| `pet/settings_targets.py` | +721 / −0（新增） | 零 Qt 统一对象选择器目标枚举、四类目标读写与同步（含 `default_pet_settings`），以及原子 `overlay-settings-request.json` 交接文件读写。 |
| `pet/settings_scope_bar.py` | +363 / −0（新增） | 共享 `ScopeBadge`（程序全局/全体角色/按所选对象/仅本宠）、`ScopeSectionHeader` 与 720px 响应式 `TargetSelectorBar`。 |
| `pet/settings_tray_targets.py` | +609 / −0（新增） | 托盘总体设置作用域徽章挂装与多板块同步 `TrayTargetController`（草稿隔离、定向落盘、发 `CMD_APPLY_PET_SETTINGS`）。 |
| `pet/settings_pet_focus.py` | +272 / −0（新增） | 右键本宠 3 聚焦页（外观与物理 / 点击与自言自语 / 扮演与联动含 `agent_source`）、标题格式、侧栏「前往总体设置…」与单宠专用落盘。 |
| `pet/chat/ai_settings_page.py` | +116 / −15 | 新增 `load_roleplay_values` / `collect_roleplay_values` / `roleplay_rows` 与场景卡摘要，供双入口复用同一批场景扮演控件。 |
| `pet/modern_settings_dialog.py` | +50 / −42 | 精简委托接入双入口模式（实测 2703 行，低于 2722 预算）；托盘模式解包全局主配置防偷写 `slot-0`；拆出 `collision_sound_volume` 至每宠「多开碰撞」且关闭开关不再隐藏全局物理 4 参。 |
| `pet/settings_interaction.py` | +38 / −0 | 新增 `build_pet_click_rows` 供右键本宠聚焦页复用每宠点击行。 |
| `pet/settings_pet_controls.py` | +4 / −4 | `drop_gravity` 缺省回退 `True`；`_sync_slot_profiles_for_character` 改用 `parse_profile_filename` 覆盖子槽档案。 |
| `pet/settings_close_flow.py` | +41 / −0 | 新增 `handoff_before_close` / `go_to_general_settings` 先保存再写交接并关窗释放 `settings.lock`。 |

### 测试（35 个文件，其中新增 6 个专测文件）

- 新增：`tests/test_pack_aboutme_download.py`（178 行）、`tests/test_slot_id.py`（126 行）、`tests/test_child_slot_lifecycle.py`（464 行）、`tests/test_settings_targets.py`（307 行）、`tests/test_settings_scope_bar.py`（291 行）、`tests/test_settings_dual_entry.py`（272 行）。
- 扩充与契约对齐：`tests/test_character_pack.py`（+115）、`tests/test_pack_download.py`（+119）、`tests/test_character_packs_page.py`（+114/−3）、`tests/test_drop_gravity_toggle.py`（+25/−7）、`tests/test_pet_profiles.py`（+278/−7）、`tests/test_overlay_spawn_state.py`（+54/−2）、`tests/test_settings_slot_config_route.py`（+87）、`tests/test_overlay_settings_command.py`（+99/−2）、`tests/test_settings_process_isolation.py`（+100）、`tests/test_agent_settings_hot_reload.py`（+58）、`tests/test_chat_roleplay.py`（+200），以及菜单/槽位/碰撞/架构门禁对齐（`test_architecture.py`、`test_config_schema.py`、`test_menu_layout.py`、`test_desktop_pet_features.py`、`test_multi_character_summon.py`、`test_overlay_profile_reset.py`、`test_overlay_seam_passage.py`、`test_overlay_spawn.py`、`test_overlay_tray_routing.py`、`test_character_pack_uninstall_and_validation.py`、`test_process_service_identity.py`、`test_settings_ia_first_cut.py`、`test_settings_pet_tabs.py`、`test_settings_search_aliases.py`、`test_single_process_shared.py`、`test_sprite_menu_facade.py`、`test_sprite_menu_parity.py`、`test_tray_settings_deferred_dispatch.py`、`test_feature_modules_gating.py`）。

### 文档（3 个文件）

| 文件 | 增删 | 改动意图 |
|---|---|---|
| `docs/SETTINGS-CHANGE-GATES.md` | +24 / −0 | 登记 `drop_gravity=True` 与 Wave C 双入口重构两项设置变更契约。 |
| `docs/PR-REPORT-WAVE-ABC-PACKS-SLOTS-SETTINGS-2026-12-24.md` | 新增 | 本三证据交付报告。 |
| `docs/INDEX.md` | +1 / −0 | 在「PR 报告存档」登记本报告。 |

## 三、性能分析

**测量环境**：Windows 11 x64（10.0.22631）、Python 3.13.14（`.venv-build`）、`QT_QPA_PLATFORM=offscreen`，临时目录隔离在 `.scratch/bench-tmp`。

**实测数据**（采样命令为内联基准脚本调用公开 API `core_gaps` / `reconcile_main_slot_profiles` / `allocate_child_slot`+`write_profile_settings`+`delete_slot_profile` / `enumerate_settings_targets` / `ModernSettingsDialog`）：

| 路径 | 样本量 | p50 | p95 / max | 触发频率与说明 |
|---|---|---|---|---|
| Wave A：`character_pack.core_gaps()`（`aboutme` 包） | `n=200` | **0.217 ms** | p95 **0.331 ms** | 仅在线安装收口与角色包激活检查时调用（低频一次性），稳态渲染零开销。 |
| Wave B：`pet_profiles.reconcile_main_slot_profiles()`（6 主 + 1 子档，删 3 重复旧档） | `n=50` | **5.949 ms** | p95 **7.330 ms** | 仅应用启动期执行 1 次；无重复档时仅目录列表+读头。 |
| Wave B：子槽完整生命周期（`allocate_child_slot` + `write_profile_settings` + `delete_slot_profile`） | `n=50` | **3.730 ms** | p95 **5.141 ms** | 仅用户显式右键「再来一只」与显式退出子宠时触发。 |
| Wave C：`settings_targets.enumerate_settings_targets()`（6 活跃槽 + 3 角色共 11 目标） | `n=100` | **14.182 ms** | p95 **15.840 ms** | 仅打开托盘总体设置窗口时调用 1 次。 |
| Wave C：`ModernSettingsDialog(..., settings_scope="tray")` 11 域 + 徽章 + 5 对象选择器 | `n=5` | **996.9 ms** | max **1630.8 ms** | 仅用户打开总体设置时构造；`tracemalloc` 峰值 32,666 KiB。 |
| Wave C：`ModernSettingsDialog(..., settings_scope="pet")` 3 聚焦页 + `agent_source` | `n=5` | **837.5 ms** | max **865.9 ms** | 仅右键打开本宠设置时构造；较托盘 11 域模式减少约 160 ms。 |

**四项核对**：
1. **稳态开销**：桌宠主循环 60Hz tick 路径未引入任何新逻辑；主进程仅在既有的设置指令轮询拍中新增 1 次 `overlay-settings-request.json` 存在性检查（单次 `Path.is_file()` stat，未命中直接返回）。
2. **新增路径成本与频率**：全部新增路径仅发生在安装收口、应用启动一次性去重、用户显式召唤/退出、以及打开/保存设置窗口，均属低频交互操作（3.7–15.8 ms 量级）。
3. **新增系统调用 / 网络 / 磁盘 / 线程**：**零新增后台线程、零新增网络请求**；磁盘操作均为目录锁内原子写/删（`meta.json`、`config-slot-N-M.json`、`overlay-settings-request.json`），无常驻轮询放大。
4. **内存增长**：`pet/slot_id.py` 与 `pet/settings_targets.py` 无全局常驻缓存；托盘总体设置窗口新增 5 条轻量 `TargetSelectorBar` 与分组 `ScopeBadge`（随窗口 `WA_DeleteOnClose` 释放）；实机打包 `webm-chat` 主进程出窗 0.8s、`--settings` 1.3s、`--settings --settings-scope pet --instance slot-0-0` 1.89s。

## 四、实机运行记录

### 1. 代码门禁与全量测试（本机 Windows 11 + `.venv-build` Python 3.13.14）

- **静态检查与格式**：
  - `ruff check pet/ tests/ scripts/` → `All checks passed!`（退出码 `0`）
  - `git diff --check` → 退出码 `0`
- **全量回归套件**（`QT_QPA_PLATFORM=offscreen`，`.scratch/pytest-full-tmp` 隔离 `TEMP/TMP`）：
  - 全量首跑：`9467 passed, 6 failed, 32 skipped in 1317.74s`；
  - 6 条失败全部为 Wave A/B/C 新契约与 CI 首文件字母序对齐（`test_aboutme_download.py` 更名为 `test_pack_aboutme_download.py`、`drop_gravity=True` 默认值对齐、Wave B 唯一主槽/子槽退出对齐、Wave C 托盘不绑 `slot-0` 对齐），修复后复跑全部 6 个测试文件：`173 passed in 11.83s`（退出码 `0`）。
  - Wave C 双入口与架构守卫复跑（`test_settings_dual_entry.py`、`test_config_schema.py`、`test_settings_targets.py`、`test_settings_scope_bar.py`、`test_architecture.py`）：`111 passed in 18.74s`（退出码 `0`，`modern_settings_dialog.py` 实测 2703 行 ≤ 2722 预算）。

### 2. 重打新版 `webm-chat` onedir / portable zip / `setup.exe` 与实机冒烟

执行命令（`.venv-build\Scripts` 置前 + `.scratch/build-tmp` 与 `.scratch/build-smoke-appdata` 隔离）：
```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_onedir.ps1 -Variant webm-chat
& 'C:\Users\admin\AppData\Local\Programs\Inno Setup 6\ISCC.exe' packaging\dsh-pet.iss
```

关键输出与产物：
- `[bridge] zero-dependency bundle OK`
- `[slim] removed 127 files, freed 88.41 MB`
- `[encoding-check] PASS: 中文编码检查全部通过（字面量/资源/文件名原样保持 UTF-8）`
- `[presentmon]` / `[rapidocr]` / `[tts] bundle TTS stack OK (edge-tts 7.4.2; 29 modules required, 2106 frozen)` 全部 OK
- `[smoke] bundle DLL chain OK`（Shiboken/QtCore/QtGui/QtWidgets ALL OK）
- `[smoke] exe window appeared after 0.8s` → `[smoke] exe started OK`
- `[smoke] --settings window appeared after 1.3s` → `[smoke] --settings started OK`（正常持有 `settings.lock`）
- 便携包：`dist-onedir\dsh-agy-desktop-pet-webm-chat-portable.zip`（201,338,291 字节 / 192 MB）
- 安装器：`dist-onedir\dsh-agy-desktop-pet-webm-chat-setup.exe`（157,176,684 字节 / 149.9 MB，Inno Setup 6 编译 59.453s 成功）

### 3. 真实产物行为复测

1. **子槽单宠聚焦设置实机拉起**：
   - 命令：`dist-onedir\dsh-agy-desktop-pet-webm-chat\dsh-agy-desktop-pet-webm-chat.exe --settings --settings-scope pet --instance slot-0-0`（隔离 `APPDATA`）
   - 真实输出：`PET_SETTINGS_SMOKE ok=True elapsed=1.89s exited=False handle=27989976 title=正在设置：dsh1（slot-0-0）`、`LOCK_PRESENT=True`。
2. **历史重复主槽自动清理实机复核（用户真实配置离线安全副本）**：
   - 将本机 `%APPDATA%\dsh-agy-desktop-pet-webm-chat\*.json`（含历史重复非活跃主槽 `config-slot-3.json`）拷贝至 `.scratch\smoke-real-copy` 启动新版 `dsh-agy-desktop-pet-webm-chat.exe`：
   - 进程正常出窗（`HasExited=False Handle=20977396`），启动后目录中多余的 `config-slot-3.json` 已被自动清理，仅保留唯一主槽 `config-slot-0.json`、`config-slot-1.json`、`config-slot-2.json`（用户真实 `%APPDATA%` 未受测试触碰）。
3. **未自动执行的项目说明**：在线下载真实远端 `hunmer/aboutme-pets` 全 9 角色未在自动化脚本中触发公网拉取（避免受本机代理/网络抖动影响），已通过离线构造全 9 角色 `manifest.json` 形态（含 `dsh1-pet` `日常起居`/`未分类`）与精灵图切片完整覆盖；跨平台 macOS/Linux 仅通过 capability fake 与单测验证，未在非 Windows 实机运行。
4. **2026-12-25 真机走查补丁复测**：
   - 修复右键本宠「外观与物理」空白（`_is_pet_focused_mode` 提前至 11 域 `claim()` 之前短路装配，`modern_settings_dialog.py` 2704 行 ≤ 2722 预算）；
   - `TargetSelectorBar` 换用统一 `ModernSelect`（消除原生下拉箭头边框差异），并修正「随机动画与移动概率」徽章为 `全体角色`；
   - 托盘「作用对象」精简为两层（`全体角色（同步全部桌宠，并作为新召唤默认）` + 各主角色唯一主槽 + 紧随其后的在屏分身）；
   - 「编程助手联动 → 监听的编程助手」`auto` 档补齐 `claude → claude`（Claude Code）官方工具映射，并在下拉首项动态显示当前角色实际匹配工具；
   - 复测 `ruff check` 全绿、回归套件 `104 passed in 8.75s`，重打 `dist-onedir\dsh-agy-desktop-pet-webm-chat-setup.exe`（157,169,683 字节，61.266s 编译通过）。
