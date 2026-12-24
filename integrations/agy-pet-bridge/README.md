# AGY Pet Bridge（Antigravity Hooks → 桌宠状态）

`agy_hook.py` 是一个**仅用标准库、零外部依赖**的 Python 钩子脚本：把 Antigravity
Hooks 传入的 stdin JSON（或 `--event/--tool/--message` 命令行参数）以一行紧凑 JSON
追加到事件文件，供桌宠的 `AgyMonitor` 增量读取并映射为桌宠状态。

## 事件文件位置

- Windows：`%APPDATA%/dsh-agy-desktop-pet-webm-chat/agy-events.jsonl`
- macOS：`~/Library/Application Support/dsh-agy-desktop-pet-webm-chat/agy-events.jsonl`
- 其他平台：`${XDG_CONFIG_HOME:-~/.config}/dsh-agy-desktop-pet-webm-chat/agy-events.jsonl`

覆盖方式（优先级：`--path` > 环境变量 > 默认路径）：

```powershell
$env:DSH_PET_AGY_EVENTS = "D:/tmp/agy-events.jsonl"
```

桌宠侧 `AgyMonitor` 读取同一个默认路径，同样识别 `DSH_PET_AGY_EVENTS`。

## 状态映射

`map_agy_event_to_state(event)` 输出 `{"agent": "agy", "state": ..., "event": ..., "tool": ..., "message": ...}`：

| 输入事件 / state | 桌宠状态 | 含义 |
| --- | --- | --- |
| `PreToolUse`、`thinking`、`tool` | `working` | 工作中 |
| `approval`、`waiting_approval`、`ask` | `attention` | 待确认 |
| `error`、`failed` | `error` | 报错 |
| `Stop`、`completed`、`done` | `success` | 完成 |
| `idle` | `idle` | 待机 |

事件名大小写与 `-`/`_` 分隔符不敏感；显式 `state` 字段优先于事件名。

## 配置 Antigravity Hooks

在 Antigravity 的 Hooks 配置中，为对应生命周期挂一个命令钩子，把下面命令里的
仓库路径替换成本机绝对路径（字段名/结构以当前 AGY 版本的 Hooks 文档为准；
`agy_hook.py` 同时支持从 stdin 读取 hook JSON 与 `--event` 参数）：

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python \"C:/path/to/dsh-agy-desktop-pet/integrations/agy-pet-bridge/agy_hook.py\" --event PreToolUse"
          }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python \"C:/path/to/dsh-agy-desktop-pet/integrations/agy-pet-bridge/agy_hook.py\" --event Stop"
          }
        ]
      }
    ]
  }
}
```

- 若 AGY 通过 stdin 传入 hook JSON，脚本会保留原始字段（并识别
  `hook_event_name` / `type` 等别名作为事件名）；`--event/--tool/--message` 存在时
  覆盖同名字段。
- 建议给 `approval`/`ask`、`error`、`Stop` 也各挂一条命令（`--event approval`、
  `--event error`、`--event Stop`）。
- 脚本内部吞掉所有异常并始终以退出码 `0` 结束，不会阻断 AGY。

## 手动发送测试事件

```powershell
# 方式一：CLI 参数（PowerShell）
python integrations/agy-pet-bridge/agy_hook.py --event PreToolUse --tool run_command
python integrations/agy-pet-bridge/agy_hook.py --event approval --message "等待确认"
python integrations/agy-pet-bridge/agy_hook.py --event Stop --message "本轮完成"
python integrations/agy-pet-bridge/agy_hook.py --event idle

# 方式二：stdin JSON（PowerShell）
'{"event":"error","message":"模拟失败"}' | python integrations/agy-pet-bridge/agy_hook.py

# 查看写入结果（最近 5 条）
Get-Content "$env:APPDATA\dsh-agy-desktop-pet-webm-chat\agy-events.jsonl" -Tail 5
```

```bash
# macOS / Linux
python integrations/agy-pet-bridge/agy_hook.py --event PreToolUse --tool run_command
echo '{"event":"error","message":"模拟失败"}' | python integrations/agy-pet-bridge/agy_hook.py
tail -n 5 "${XDG_CONFIG_HOME:-$HOME/.config}/dsh-agy-desktop-pet-webm-chat/agy-events.jsonl"
```

## 文件截断

每次追加后检查事件文件大小；超过 **2MB** 时原子重写为**最近 200 行**（包含刚写入
的那条），随后继续追加。截断失败会被吞掉，不影响钩子退出码。
