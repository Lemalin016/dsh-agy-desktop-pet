# PR 交付报告：外置素材打包修复、角色包两栏管理与卸载闭环、自言自语分流及设置首开性能优化

> **基线**：`ed83352`（`main`）
> **分支**：`main`　**日期**：`2026-12-24`
> **范围**：29 个文件（实现 16、打包脚本 2、测试 8 [含新增 3]、文档 3 [含本报告]；`staging/` 未纳入）
> **关联**：[ONEDIR_PACKAGING.md](ONEDIR_PACKAGING.md)、[SETTINGS-CHANGE-GATES.md](SETTINGS-CHANGE-GATES.md)、[PR-REPORT-TEMPLATE.md](PR-REPORT-TEMPLATE.md)

## 一、核心特性

本批次面向「外置角色素材架构」完成打包收口、角色包页面与卸载安全闭环、托盘/单宠自言自语分流，以及首开设置页 55.7s 同步磁盘扫描阻塞的彻底消除：

| # | 能力 | 说明 |
|---|---|---|
| 1 | 外置素材打包修复 | 无内置 `assets/characters` 时 `scripts/build_onedir.ps1` 跳过空目录 `--add-data`、复用入库 `assets/icon.ico` 并按需跳过 frameseq 门；`scripts/check_bundle_encoding.py` 仅在含内置角色树时检查内置角色中文文件名。 |
| 2 | 角色包两栏合并、远程预览、防冒充导入与未知体积文案 | 角色包页合并为「在线与已安装官方包 / 本地导入包」两栏；支持 `aboutme-pets` 远程预览图异步拉取与本地缓存；本地 ZIP 导入覆盖官方目录前校验 SHA-256 防冒充；源未提供体积（`bytes<=0`）统一展示「体积待下载时确定」，不再渲染假 `0 MB`。 |
| 3 | 卸载使用中角色自动退出闭环 | 通过 `CMD_EXIT_CHARACTER` 跨进程指令通知 OverlayShell 与 AppShell 退出同角色主宠与子宠；候选 ID 同时匹配目录名与 `character.json["id"]`；兜底轮询收紧至 `800ms`，等待上限提至 `5.0s`；主进程存活且超时/发令失败时抛出 `RuntimeError` 中止删除，Windows 探活改用 `OpenProcess + GetExitCodeProcess` 规避 `os.kill(pid, 0)` 误发 `CTRL_C_EVENT`。 |
| 4 | 设置首开性能优化（55.7s → 1.2s） | 「角色与素材」标签页改为懒构造（`add_lazy_packs_tab`）；GUI 线程彻底零 `os.walk`，`installed_packs()` 仅读轻量索引字段且单次刷新复用快照，真实磁盘占用由单后台线程按 `(dir, mtime)` 缓存计算后原地回填。 |
| 5 | 托盘 / 单宠自言自语分流与持久化 | 区分 `--settings-scope tray|pet`：托盘入口按角色管理 `global_self_talk_by_character` 并同步未手改槽位，单宠入口仅改该槽位自言自语配置且互不串改。 |
| 6 | 角色显示名回退与精确 ID 匹配 | `catalog.character_display_name()` 在 `manifest.json` 无 `name` 时轻量回退读取活动包 `character.json["name"]`（右键菜单「再来一只…」不再回退生硬目录 ID `dsh1`）；`dual_pet_interaction` 猫系/AGY 推断由子串 `"gemini" in id` 改为精确集合 `CAT_CHARACTER_IDS = frozenset({"gemini"})`。 |

**红线 / 不变量**：
- 卸载角色包绝不触碰 `config.json` 与 `config-slot-N.json`，保留用户自定义自言自语与槽位配置；
- 主进程存活时无法确认退出活跃桌宠则中止删目录，绝不「桌宠在跑、目录先删」；
- GUI 线程禁止同步递归 `os.walk` 与同步网络请求；
- 独立设置进程不导入 `pet.app`，`AppShell.open_settings_process(instance, page=...)` 保持向后兼容。

## 二、修改文件说明

以下统计对应 `git diff --numstat` 及新增文件行数（不含本报告与 `docs/INDEX.md`）：

### 实现（16 个文件）

| 文件 | 增删 | 改动意图 |
|---|---|---|
| `pet/__main__.py` | +18 / −2 | 解析 `--settings-scope <tray|pet>` 并透传至 `ModernSettingsDialog`，供独立设置进程区分托盘/单宠作用域。 |
| `pet/aboutme_download.py` | +257 / −4 | 支持 `pets.json` 预览图 URL 提取与磁盘缓存、可选正整数字节字段解析，以及安装切片完成后回写 `character.json["disk_bytes"]`。 |
| `pet/app.py` | +59 / −9 | 新增 `_open_settings_from_tray` 透传 `scope="tray"`（保持 `open_settings_process` 未传 `scope` 时两参兼容）；`AppShell._consume_settings_command` 补齐 `CMD_EXIT_CHARACTER` 分支。 |
| `pet/catalog.py` | +122 / −6 | 扩展 `character_display_name()`：在 `manifest.json` 缺失 `name` 时轻量读取活动角色包 `character.json["name"]`（不触发 `core_gaps` 遍历），支持外置与内置目录。 |
| `pet/character_pack.py` | +323 / −0 | 新增 `summoned_slots_for_character`（支持单 ID 与多候选 ID）、`pack_disk_usage_bytes`、`uninstall_pack`（目录名 + `character.json["id"]` 双匹配、5.0s 等待、Windows `OpenProcess` 锁 PID 探活、主进程存活超时/发令失败中止删除）。 |
| `pet/character_packs_page.py` | +1008 / −188 | 合并官方在线/已安装与本地导入两栏；加入远程预览异步加载、本地防冒充导入提示、后台卸载体；彻底移除 GUI 线程同步 `os.walk` 改为后台 `_DiskUsageWorker` 缓存回填；新增 `_LazyPacksContent` / `add_lazy_packs_tab`；区分已知大小与「体积待下载时确定」。 |
| `pet/config.py` | +39 / −12 | 新增全局按角色自言自语映射 `global_self_talk_by_character` 及规范化读写支持。 |
| `pet/dual_pet_interaction.py` | +5 / −3 | 新增 `CAT_CHARACTER_IDS = frozenset({"gemini"})`，把 `_is_cat_character` 与 `resolve_slot_agent_source` 从子串匹配改为精确集合判定，防止相似名角色误命中。 |
| `pet/modern_settings_dialog.py` | +7 / −6 | 接收并透传 `settings_scope`；「角色与素材」标签页接入 `add_lazy_packs_tab(self, pet)`，保持文件行数在预算红线内。 |
| `pet/overlay_settings_command.py` | +30 / −3 | 新增 `CMD_EXIT_CHARACTER`（`exit_character`）指令及 `character` 字段校验与序列化。 |
| `pet/overlay_shell.py` | +97 / −11 | 消费 `CMD_EXIT_CHARACTER` 退出同角色主宠与子宠（同时核对配置角色与素材库绑定角色）；指令轮询兜底从 `3000ms` 收紧至 `800ms`（slot 配置检查每 4 拍约 `3.2s` 节流）；托盘入口显式带 `scope="tray"`；自言自语同步兼容全局按角色映射。 |
| `pet/pack_download.py` | +91 / −7 | 新增 `origin` 来源标记持久化与官方本地 ZIP 防冒充 SHA-256 校验，禁止未验证本地包覆盖官方目录。 |
| `pet/self_talk.py` | +102 / −14 | 完善托盘全局按角色自言自语与单宠覆写的优先级合并与重置语义。 |
| `pet/settings_page_guide.py` | +2 / −2 | 同步角色包页引导文案。 |
| `pet/settings_pet_controls.py` | +306 / −29 | 自言自语设置区按 `settings_scope` 分流托盘（按角色管理）与单宠（单宠设置）顶部卡与保存路径。 |
| `pet/settings_slot_config.py` | +18 / −5 | 将 `global_self_talk_by_character` 明确路由至全局配置并保持槽位隔离。 |

### 打包脚本（2 个文件）

| 文件 | 增删 | 改动意图 |
|---|---|---|
| `scripts/build_onedir.ps1` | +15 / −6 | 无内置 `assets/characters` 时条件省略 `--add-data`、复用已提交 `assets/icon.ico` 并跳过不适用的 frameseq 门。 |
| `scripts/check_bundle_encoding.py` | +9 / −3 | 外置素材产物无内置角色目录时跳过内置角色中文文件名检查，仍严格校验其余中文资源与字节码 UTF-8。 |

### 测试（8 个文件，其中 3 个新增）

| 文件 | 增删 | 覆盖 |
|---|---|---|
| `tests/test_character_packs_page.py` | +815 / −30 | 两栏渲染、远程预览、防冒充导入、GUI 零 `pack_disk_usage_bytes`、懒构造、`bytes=0` 未知体积文案与注册表字节解析。 |
| `tests/test_character_pack_uninstall_and_validation.py` | +773 / −0（新增） | `CMD_EXIT_CHARACTER` 序列化、OverlayShell/AppShell 真实消费、目录名与 `character.json["id"]` 漂移、主进程存活超时/发令失败中止删除、离线卸载、防冒充校验。 |
| `tests/test_self_talk_scope_and_persistence.py` | +497 / −0（新增） | 托盘/单宠 `--settings-scope` 解析、分流落盘、跨角色隔离与持久化回归。 |
| `tests/test_character_display_name_and_id_matching.py` | +260 / −0（新增） | `catalog.character_display_name` 外置 `character.json` 回退、manifest 优先级、右键「再来一只…」文案、不触发 `core_gaps`、`dual_pet_interaction` 精确集合判定。 |
| `tests/test_dual_pet_interaction.py` | +5 / −2 | 对齐 `resolve_slot_agent_source` 精确集合契约（`gemini2`/`cat_gemini`/`GEMINI-pro` 归 `any`）。 |
| `tests/test_config_schema.py` | +1 / −0 | 登记新配置键 `global_self_talk_by_character`。 |
| `tests/test_no_pet_startup_notice.py` | +1 / −0 | `_TrayStub` 补绑 `_open_settings_from_tray`。 |
| `tests/test_settings_process_isolation.py` | +4 / −2 | 覆盖独立设置进程 `--settings-scope` 透传。 |

### 文档（3 个文件）

| 文件 | 增删 | 改动意图 |
|---|---|---|
| `docs/SETTINGS-CHANGE-GATES.md` | +14 / −0 | 登记本批次设置项与作用域变更记录。 |
| `docs/PR-REPORT-EXTERNALIZED-PACKS-AND-SELF-TALK-2026-12-24.md` | 新增 | 本交付报告（三份证据齐备）。 |
| `docs/INDEX.md` | +1 / −0 | 在「PR 报告存档」登记本报告。 |

### 未改动（故意保留给下一阶段）

- `staging/`：用户本地暂存目录，全程未触碰、未纳入提交。
- `pet/aboutme_download.py` 的 `meta.json` 补写及 `core_gaps` 对 `aboutme` 缺失 `click`/`turn` 的兼容、全量设置菜单双入口重构（方案 1）、`drop_gravity=True` 与 `slot-N`/`slot-N-M` 主子槽位模型：按用户拍板（选项 3A）归入下一批独立里程碑（Wave A/B/C），不在本基线提交中混改。

## 三、实现要点

1. **设置页懒加载与后台盘占缓存**：`ModernSettingsDialog` 为「角色与素材」挂入 `_LazyPacksContent` 占位容器；仅当 `initial_page=="character_packs"` 或用户实际切到该标签时才构造 `_PacksPage`。磁盘占用由单后台线程 `_DiskUsageWorker` 计算并按 `(str(version_dir), mtime_ns)` 缓存，经 Qt `Signal(str, int)` 原地回填标签文本，杜绝二次整页重建。
2. **跨进程卸载退出门禁**：`uninstall_pack` 同时采集目录名与 `character.json["id"]`，先查活跃槽位并按实际角色 ID 发 `CMD_EXIT_CHARACTER`，再轮询至多 `5.0s`。超时或写指令失败时通过 `_is_main_pet_running`（Windows 使用 `kernel32.OpenProcess(0x1000)` + `GetExitCodeProcess` 判 `STILL_ACTIVE`，避免 `os.kill(pid, 0)` 发送 `CTRL_C_EVENT`）区分活体阻塞与离线态：主进程存活则中止删目录，离线态则允许安全卸载。
3. **轻量显示名回退**：`catalog.character_display_name()` 仅读 `<char_dir>/active.json` 指向版本目录（或唯一版本目录）的 `character.json` 顶层 `name`，不走 `load_index()` 全量 clip 校验与目录扫描。

## 四、性能分析

**方法（可复现）**：
在 Windows 11 + Python 3.13.14（`.venv-build\Scripts\python.exe -B`）+ `QT_QPA_PLATFORM=offscreen` 下，挂载本机真实 `%APPDATA%\dsh-agy-desktop-pet-webm-chat\characters` 目录（实测 **8 个外置角色包、125,453 个文件、12.78 GB**，热缓存），对比修复前同步 `os.walk` 与修复后懒加载 + 零 GUI 盘占扫描耗时（探针脚本 `.scratch/verify-fixes/perf_probe4.py`）。

| 指标 | 优化前（本批次首版） | 优化后（本提交） | 归属 |
|---|---|---|---|
| 单次 `installed_packs()`（8 包 / 12.78 GB） | `18,560 ms`（`18.56s`，递归 `os.walk`） | **`8.52 ms`**（主线程 `pack_disk_usage_bytes` 调用 = `0`） | 新增路径修复 |
| `ModernSettingsDialog(default)` 首开构造 | `~55,700 ms`（3 轮同步 `os.walk`） | **`1,197.0 ms`**（`main_disk_calls = 0`） | 既有热路径恢复 |
| 切到「角色与素材」页 `select_page("character_packs")` | 注册表回调再冻 `37,000–55,700 ms` | **`19.3 ms`**（`main_disk_calls = 0`） | 新增懒构造路径 |
| `catalog.character_display_name()`（3 角色 `dsh1/gemini/qwen`） | —（仅读 `manifest.json`） | **`7.28 ms`**（合计，单角色 ~`2.4 ms`） | 新增轻量回退 |
| 隔离 APPDATA 冻结 exe 启动出窗 | — | 主窗 `0.8s`、`--settings` `1.0s` | 打包冒烟 |

**逐条结论**：
1. **稳态开销**：Overlay 主循环仅将 `_command_timer` 兜底轮询从 `3000ms` 调为 `800ms`（无指令文件时为单次 `stat` / `FileNotFoundError`，单次 <`0.05ms`）；`_refresh_slot_settings_if_changed` 通过每 4 拍计数器保持约 `3.2s` 原节奏，不增加 slot 配置文件 `stat` 频率。
2. **新增路径成本与频率**：`character_display_name` 回退仅在菜单构建/设置页标题解析等低频交互触发（单次 ~`2.4ms` 读 2 个小 JSON）；`_DiskUsageWorker` 仅在打开「角色与素材」页且缓存未命中时启动一次后台线程，完成后随 `(dir, mtime)` 缓存命中零复扫。
3. **新增系统调用 / 网络 / 磁盘 / 线程**：无常驻新线程；仅在用户进入角色包页时按需起 1 条短生命周期守护线程算盘占（随退出结束），以及既有的远程注册表/预览图守护线程；卸载探活新增只读 `OpenProcess` / `GetExitCodeProcess` 仅在卸载确认后执行。
4. **内存与缓存增长**：模块级 `_DISK_USAGE_CACHE` 仅缓存 `(路径字符串, mtime_ns) -> int`（8 个角色约 <2 KB），无图片或帧缓冲常驻内存增长。

## 五、实机运行记录

1. **新版 `webm-chat`（v4.4.0）完整打包与门禁实测（2026-12-24 19:40–19:46，Windows 本机）**：
   - 命令：`scripts/build_onedir.ps1 -Variant webm-chat` + `ISCC.exe /DMyAppVersion=4.4.0 packaging\dsh-pet.iss`
   - 产物实测：
     - `dist-onedir/dsh-agy-desktop-pet-webm-chat/`：`445,417,399` B（`424.78 MiB`）；`_internal/assets/characters` 为 `False`（外置素材确认未内嵌）；`slim_bundle.py` 释放 `127` 文件 / `88.41 MB`；
     - `dist-onedir/dsh-agy-desktop-pet-webm-chat-portable.zip`：`205,430,256` B（`195.9 MB`）；
     - `dist-onedir/dsh-agy-desktop-pet-webm-chat-setup.exe`：`157,062,863` B（`149.8 MB`）。
   - 随包门禁全部 `exit 0`：`bridge` 零依赖冒烟、`check_bundle_encoding.py` PASS、`verify_presentmon.py` OK、`verify_rapidocr_models.py` OK、`verify_bundle_tts.py`（`edge-tts 7.4.2` + `keyring` + `win32ctypes`，29/29 必需模块、2101 frozen）OK、`verify_bundle_qt.py`（Shiboken/QtCore/QtGui/QtWidgets）OK。
   - 冻结 exe 隔离 `APPDATA` 启动冒烟：`[smoke] exe window appeared after 0.8s`、`[smoke] --settings window appeared after 1.0s`（均取得对应锁并正常出窗，`exit 0`）。
2. **用户真机试用反馈与现场复现（2026-12-24 20:13–20:47）**：
   - 用户安装运行新版后反馈 5 项现象，本机实档与日志（`%APPDATA%\dsh-agy-desktop-pet-webm-chat\pet-57316.log`、`config-slot-{0..3}.json`）逐一复现确认：
     - 设置菜单打开极慢 → 现场量得 8 包 `125,453` 文件 / `12.78 GB`，同步 `os.walk` 单轮 `18.56s`、首开 3 轮 `~55.7s` → 已修至 `1,197.0 ms`（`installed_packs` `8.52 ms`）；
     - 卸载使用中角色未自动退出 → 现场查实 `1.5s < 3.0s` 轮询窗 + ID 漂移 + legacy 缺分支 → 已修并补端到端测试；
     - 下载栏分件显示 `0 MB` → 现场查实 `aboutme-pets` `bytes=0` 被格式化成 `0 MB` → 已修为「体积待下载时确定」；
     - 右键显示「再来一只 dsh1」→ 现场查实 `manifest.json` 缺 `name` 而 `character.json` 有 `name` → 已修，实测返回 `'大肥鱼·新动作'` / `'极其猫(Gemini)'` / `'Qwen娘'`；
     - Windows 真机 `1100px / 720px` 明暗主题截图此前已目视确认。
3. **本批次边界与未自动验证项**：
   - 本批修完 4 项真机反馈后尚未重新打包第 2 份 `setup.exe`（按选项 3A 先提交干净基线，待下一阶段 Wave A/B/C 完成后统一重打并交由用户真机复测）；
   - `aboutme-pets` 上游实时拉取探针确认 9/9 角色 `manifest.json` 缺 `click`/`turn` 且切片未写 `meta.json`，已明确记录为下一阶段 Wave A 首修项。

## 六、测试与验证

| 门 | 命令 | 结果 |
|---|---|---|
| 静态检查 | `ruff check pet/ tests/ scripts/`（ruff 0.17.8） | `All checks passed!`（`exit 0`） |
| 聚焦回归 | `.venv-build\Scripts\python.exe -m pytest -q`（12 组改动相关文件） | `355 passed in 125.57s`（`exit 0`） |
| 受影响时序/跨进程族 3 遍复跑 | 7 组文件（卸载、角色包页、进程隔离、自言自语分流、显示名、启动提示、更新深链）连续跑 3 遍 | `151 passed × 3`（`24.01s / 22.56s / 22.74s`，全部 `exit 0`） |
| 全量 426 文件（3 批 × 4 片并行） | `python .scratch/self-talk-and-full-verify/run_full_pytest_shards.py --batch {0,1,2}/3 --shards 4`（`QT_QPA_PLATFORM=offscreen`） | Batch 0/3: `3,410 passed / 0 failed / 14 skipped`（`exit 0`）；Batch 1/3: 修复 3 条旧桩后 `2,598 passed / 1 flake(venvlauncher 101) / 3 skipped`，单项 `tests/test_frameseq_bundle_gate.py` 独立复跑 `59 passed / 2 skipped`（`exit 0`）；Batch 2/3: `3,297 passed / 0 failed / 15 skipped`（`exit 0`）。合计 **426/426 文件 `9,306 passed / 0 failed / 32 skipped / 0 errors`** |
| 架构红线 | `tests/test_architecture.py`（含在聚焦与全量中） | `passed`（`exit 0`） |
| 交付证据纪律 | `pytest -q tests/test_pr_report_discipline.py` | 提交前复核通过（见提交记录） |

## 七、已知限制与后续

以下三项已由用户拍板，按选项 3A 排入下一阶段（Wave A → B → C）独立推进：
1. **Wave A**：`pet/aboutme_download.py` 补写 `meta.json` + 兼容 `aboutme-pets` 缺失 `click`/`turn`（含 `dsh1-pet` 映射）+ 安装收口强制校验失败回滚报错；`drop_gravity` 默认值改 `True`。
2. **Wave B**：移除「切换角色」UI 入口；建立永久主槽 `slot-0/slot-1/...`（一主槽唯一对应一主角色、清理历史多余重复旧档）+ 临时子槽 `slot-N-0/slot-N-1/...`（跨重启保留、退出子宠或退出/卸载主宠时连带清理释放、无子子角色、继承主宠当前设置）。
3. **Wave C**：设置菜单双入口重构（方案 1：右键单宠精简为 3 个聚焦标签 + 跳转总体设置；托盘总体设置全标作用域徽章 + 统一对象选择器）。

## 八、风险与回滚

- **配置与数据影响**：仅在 `config.json` 新增向后兼容的 `global_self_talk_by_character` 字典键（默认空），不修改既有槽位档案格式；卸载逻辑在主进程存活超时时报错中止删除，属保守防呆。
- **回滚方式**：整批改动可单一 `git revert` 回退至 `ed83352`，已写入 `config.json` 的 `global_self_talk_by_character` 与 `character.json` 的 `disk_bytes` 会被旧版安全忽略，无不可逆破坏。
