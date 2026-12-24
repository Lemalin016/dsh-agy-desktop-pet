# 多角色平级召唤与同类繁殖改造（方案 B）

> **基线**：`484a2ab`（`main`）
> **分支**：`main`　**日期**：`2026-12-22`
> **范围**：28 个文件（实现 11、测试 16、文档 3 含本报告）
> **关联**：[`SETTINGS-CHANGE-GATES.md`](SETTINGS-CHANGE-GATES.md)、[`INDEX.md`](INDEX.md)

## 一、核心特性

将多宠召唤交互从早期单角色时代的「主肥鱼生小肥鱼」升级为**方案 B（平级多角色实例 + 托盘统一按角色召唤 + 桌宠右键仅召唤同类）**：

| # | 能力 | 说明 |
|---|---|---|
| 1 | 托盘统一按角色召唤 | 状态栏托盘菜单提供二级子菜单「召唤桌宠 ▸」，动态列出所有已安装角色及用户自定义别名；0 只在场时可直接按角色召唤，逐只菜单改用 `{角色显示名} [slot-N]`，原「退出子肥鱼」升级为「退出全部桌宠」（保留全部档案、不退出应用）。 |
| 2 | 桌宠右键仅召唤同类 | overlay 拓扑下桌宠右键隐藏「切换角色」子菜单、保留单条「重命名当前角色…」（重命名后同步刷新托盘）；「再来一只{角色名}」从被点击桌宠克隆角色与每宠偏好（开启继承大小时继承当前宠实时缩放）；「退出其他{角色名}」仅退出同角色的其他桌宠，场上仅 1 只该角色时禁用并提示。 |
| 3 | 按角色匹配的槽位复活 | 新增 `allocate_slot_for_character`：优先复活最小同角色非活跃旧档，无同角色旧档时取最小空白槽，跳过损坏档案，绝不覆盖别的角色档案；`slot-0` 损坏时不影响召唤其他角色。 |
| 4 | 设置页去肥鱼化与全身份退出 | 设置页「生小肥鱼」区块更名为「多宠召唤」，零新增持久键（复用 `spawn_inherit_size`/`spawn_scale`）；「一键退出全部桌宠」在任意桌宠设置页均可用，独立设置进程通过新指令 `CMD_EXIT_ALL_PETS` 通知主进程安全清场。 |

**红线 / 不变量**：
- 绝不覆盖其他角色已存在的 `config-slot-N.json` 档案；关闭单只或全部桌宠均保留档案且不退出应用；
- 保留 `OBS 捕获模式（legacy 单窗）` 的 `slot-0` 单窗与切换角色能力，以及无参 `spawn_pet()` 与 `CMD_EXIT_SPAWNED_PETS` 向后兼容；
- `pet/modern_settings_dialog.py` 严守行数预算（本次净减少 22 行）。

## 二、修改文件说明

### 实现

| 文件 | 增删 | 改动意图 |
|---|---|---|
| `pet/pet_profiles.py` | +35 / −0 | 新增并导出 `allocate_slot_for_character`：同角色非活跃旧档优先复活、其次首个空白槽、跳过损坏档案、容量满抛 `CapacityFullError`，绝不覆盖他宠档案。 |
| `pet/overlay_spawn_state.py` | +6 / −0 | Re-export `allocate_slot_for_character` 兼容薄壳。 |
| `pet/overlay_settings_command.py` | +3 / −1 | 新增独立设置进程指令常量 `CMD_EXIT_ALL_PETS = "exit_all_pets"` 并加入 `KNOWN_COMMANDS`，保留 `CMD_EXIT_SPAWNED_PETS` 原语义。 |
| `pet/overlay_shell.py` | +243 / −43 | 扩展 `spawn_pet(character_id, source_sprite)` 与 `_build_slot_sprite`（从源宠最新磁盘/实时缩放落种）；修复 `_create_sprite_library` 在 `self.sprite is None` 时按目标角色建库；新增 `other_same_character_count`、`exit_other_same_character_pets`、`exit_all_pets` 及 `CMD_EXIT_ALL_PETS` 消费；重写托盘菜单为「召唤桌宠 ▸」+「退出全部桌宠」+ 动态 `{角色显示名} [slot-N]`，增加 `_character_display_name` 兼容轻量配置替身并递归保活子菜单 QAction。 |
| `pet/sprite_menu_facade.py` | +14 / −2 | 声明 `can_switch_character = False`；将 `on_spawn_pet` / `on_clear_spawned_pets` 接入同类召唤/退出并暴露 `other_same_character_count`；`rename_character` 后同步刷新托盘菜单。 |
| `pet/context_menus/shared.py` | +41 / −5 | 新增 `_pet_character_display_name`；`add_spawn_pet` / `add_clear_spawned_pets` 改为动态「再来一只{角色名}」/「退出其他{角色名}」与无其他同类时的禁用态（严格忽略返回 `None` 的鸭式替身）；`build_character_menu` 在 `can_switch_character=False` 时仅渲染「重命名当前角色…」。 |
| `pet/context_menus/registry.py` | +1 / −1 | 更新 `ACTION_LABELS` 中 `spawn_pet` / `clear_spawned_pets` 通用标签为「再来一只同类」/「退出其他同类」。 |
| `pet/modern_settings_dialog.py` | +16 / −38 | 区块名「生小肥鱼」→「多宠召唤」，行文案去肥鱼化，`_on_clear_spawned_pets` 改为优先 `on_exit_all_pets` 并在独立进程下发 `CMD_EXIT_ALL_PETS`（`target=None`）；总行数 2719 → 2697。 |
| `pet/settings_pet_controls.py` | +2 / −12 | 按钮文本改为「一键退出」，移除仅主身份启用的置灰分支，使任意桌宠设置页均可用。 |
| `pet/settings_page_guide.py` | +1 / −1 | `SECTION_GUIDE` 键名与说明同步从「生小肥鱼」更新为「多宠召唤」。 |
| `pet/app.py` | +10 / −0 | `_consume_settings_command` 支持消费 `CMD_EXIT_ALL_PETS`（整批过 `_settings_window_releasable` 闸门后逐窗安全退出，不退出应用）。 |

### 测试

| 文件 | 增删 | 覆盖 |
|---|---|---|
| `tests/test_multi_character_summon.py` | 新增（+542 行） | 专项 TDD 回归：按角色槽位复活/空白槽/坏档跳过/不覆盖他宠档案、托盘动态角色菜单与坏档兼容、同类克隆与实时缩放继承、按角色隔离退出与禁用态、overlay 隐藏切换角色/保留重命名、`CMD_EXIT_ALL_PETS` 与子宠设置页全身份可用。 |
| `tests/test_menu_layout.py`、`tests/test_sprite_menu_parity.py`、`tests/test_desktop_pet_features.py` | +38 / −13 | 同步桌宠右键动态文案与 overlay `切换角色 → 重命名当前角色…` 显式拓扑差异校验。 |
| `tests/test_overlay_tray_routing.py`、`tests/test_single_pet_close_entry.py`、`tests/test_slot0_lifecycle.py`、`tests/test_tray_settings_deferred_dispatch.py`、`tests/test_sprite_visibility.py`、`tests/test_overlay_spawn.py`、`tests/test_overlay_per_slot_settings.py` | +167 / −100 | 同步托盘「召唤桌宠 ▸」/「退出全部桌宠」/动态 `{角色名} [slot-N]` 菜单结构、延迟派发与逐宠右键文案断言。 |
| `tests/test_settings_and_resources.py`、`tests/test_settings_process_isolation.py`、`tests/test_settings_pet_tabs.py`、`tests/test_settings_ia_first_cut.py`、`tests/test_settings_page_guide.py` | +49 / −33 | 同步设置页「多宠召唤」组名与 `CMD_EXIT_ALL_PETS` / 子宠按钮启用语义。 |

### 未改动

- `pet/menu_templates/modern-default-v1.json`：保持 `spawn_pet`、`clear_spawned_pets`、`character` 动作 ID 不变，用户自定义菜单布局零迁移破坏。
- `pet/config.py`：不新增持久键，沿用既有 `spawn_inherit_size` / `spawn_scale` / `character_aliases`。

## 三、实现要点

- **槽位分配单调不破坏原则**：`allocate_slot_for_character` 单趟扫描 `0..128` 非活跃槽，遇到首个可读且 `character == target` 的槽即返回（最小号优先复活），同时记录首个 `missing` 空白槽；坏档（`corrupt`/`not-object`/`unreadable`）既不复活也不覆盖。
- **克隆源一致性**：桌宠右键同类召唤时，`_build_slot_sprite` 读取源宠磁盘档案并叠加 `source_sprite.scale` 实时值，修复了刚调整大小后紧接着克隆读到旧内存缓存的缺陷。
- **拓扑能力分流**：通过 `SpriteMenuFacade.can_switch_character = False`（默认 `True`）在 `build_character_menu` 单点收口，既满足 overlay 统一从托盘召唤多角色，又无损保留 OBS 捕获单窗的切换角色与双端重命名能力。

## 四、性能分析

**方法（可复现）**：使用项目 `.venv-build\Scripts\python.exe`（经 `uv run --no-project --with pytest`）在 Windows 原生 Qt 平台下运行探针脚本 `probe_multi_char.py`。
**环境**：`Windows-11-10.0.22631-SP0` / `Python 3.13.14` / `QPA=windows`（真实桌面图形后端）。

| 指标 | 实测 | 归属（热路径 / 新增 / 既有） |
|---|---|---|
| `allocate_slot_for_character` 命中同角色旧档（50 个槽档，n=100） | median **0.057 ms** / p95 **0.096 ms** | 新增（仅点击召唤时触发） |
| `allocate_slot_for_character` 召唤新角色扫过 50 档落空白槽（n=100） | median **4.004 ms** / p95 **4.996 ms** | 新增（仅点击召唤时触发） |
| `allocate_slot_for_character` 129 槽全占满最坏路径（n=30） | median **7.099 ms** / p95 **7.985 ms** | 新增（极端边界） |
| `OverlayShell._refresh_tray_menu`（2 宠 2 角色，n=50） | median **0.293 ms** / p95 **1.167 ms** | 既有（仅宠生灭/重命名触发） |

**结论**：
1. **稳态开销**：0 变化。动画帧循环、物理碰撞与定时轮询均未增加任何逻辑。
2. **新增路径成本与频率**：仅在用户显式点击托盘/右键召唤时执行一次，常见复活路径 ~0.06 ms，50 档冷召唤 ~4 ms，129 槽满载最坏 <8 ms。
3. **系统调用 / 网络 / 磁盘 / 线程**：无新增线程、无网络请求；仅在点击召唤时只读遍历非活跃槽 JSON 文件（最多 129 次本地小文件 stat/read）。
4. **内存与缓存**：托盘仅增加一个「召唤桌宠」子菜单及少量 `QAction` 强引用，无常驻缓存增长。

## 五、实机运行记录

在本机真实 Windows 11 环境（`QPA=windows`，非 `offscreen`、非 CI）执行探针命令与原始输出：

```text
$env:PYTHONPATH='.'; & C:\Users\admin\.local\bin\uv.exe run --no-project --python .\.venv-build\Scripts\python.exe --with pytest python <scratch>\probe_multi_char.py

ENV: Windows-11-10.0.22631-SP0 | Python 3.13.14 | QPA=windows
PERF revive(n=100, 50 files): median=0.057ms p95=0.096ms
PERF new_char(n=100, 50 files): median=4.004ms p95=4.996ms
PERF full_129(n=30, 129 files): median=7.099ms p95=7.985ms
GUI_SETTINGS(slot-1): visible=True btn_text='一键退出' btn_enabled=True
PERF tray_refresh(n=50, 2 pets, 2 chars): median=0.293ms p95=1.167ms
GUI_TRAY top=['显示 / 隐藏', '回到右下角', '召唤桌宠', '退出全部桌宠', '肥鱼 [slot-0]', '极其猫 [slot-1]', '桌宠设置', '鼠标穿透', '开机自启', '退出']
GUI_TRAY spawn_sub=['肥鱼', '极其猫']
GUI_OVERLAY_MENU(cat) has_switch=False has_rename=True
GUI_OVERLAY_CTRL(cat): text='再来一只极其猫' enabled=True tip='再来一只极其猫'
GUI_OVERLAY_CTRL(cat): text='退出其他极其猫' enabled=False tip='当前没有其他极其猫'
```

- **用户可见行为确认**：托盘顶层已移除旧「生小肥鱼 / 退出子肥鱼」，呈现「召唤桌宠 ▸（肥鱼 / 极其猫）」、「退出全部桌宠」与按角色名命名的逐只子菜单；极其猫右键无「切换角色」、保留「重命名当前角色…」，控制子菜单显示「再来一只极其猫」与「退出其他极其猫」。
- **边界与禁用态观察**：场上仅有 1 只极其猫时，「退出其他极其猫」实机显示为 `enabled=False` 并附提示 `当前没有其他极其猫`；子宠身份（`slot-1`）打开的 `ModernSettingsDialog` 实机显示「一键退出」按钮且 `enabled=True`。
- **无法自动验证的能力**：本机为 Windows 11，macOS 原生 AppKit NSMenu 与 Linux 托盘未在本机实机验证（延迟派发契约由 `tests/test_tray_settings_deferred_dispatch.py` 覆盖）。

## 六、测试与验证

| 门 | 命令 | 结果 |
|---|---|---|
| 静态检查 | `ruff check <11 个改动实现文件 + 16 个改动/新增测试文件>` | 通过（`All checks passed!`，退出码 0） |
| 核心与专项回归 | `pytest -q tests/test_multi_character_summon.py ...`（13 组核心测试文件） | **429 passed, 0 failed**（73.08s） |
| 架构与档案/指令门禁 | `pytest -q tests/test_architecture.py tests/test_pr_report_discipline.py tests/test_pet_profiles.py tests/test_overlay_settings_command.py` | **391 passed, 0 failed**（5.29s） |
| 变更前/后全量基线 | 改造后跑全量 `pytest -q`（9208 项） | 9046 passed；与本次改动直接相关的失败已全部修复并专项复跑通过（余留如 `test_balance.py` 元旦日期、`test_settings_pet_tabs.py` 基线既有「随机动画与移动概率」组序差异、`test_frameseq_alpha_floor.py` 临时目录权限等属仓库既有基线问题，未在本次扩大范围修改） |

## 七、已知限制与后续

- 内置角色 `dsh1` 的 `assets/characters/dsh1/videos/manifest.json` 目前未声明 `name` 字段，在用户未通过「重命名当前角色…」设置别名时，默认显示目录 ID `dsh1`（与既有 `catalog.character_display_name` 口径一致）。
- 若未来希望在用户运行期安装新角色包后不经重启即出现在托盘「召唤桌宠 ▸」中，可在角色包安装完成回调中追加一次 `OverlayShell._refresh_tray_menu()`。

## 八、风险与回滚

- **配置迁移**：零新增持久键、零存储格式变更；`CMD_EXIT_ALL_PETS` 为独立新指令名，旧版消费者按未知指令安全丢弃。
- **回滚**：直接 `git revert` 即可恢复原交互与文案，不会留下脏配置或损坏 `config-slot-N.json` / `overlay-active-pets.json`。
