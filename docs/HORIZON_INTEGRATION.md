# Horizon 新闻雷达整合（独立服务）

## 它是什么
[Thysrael/Horizon](https://github.com/Thysrael/Horizon) — AI 新闻雷达（15.9k★）。
多源抓取 → LLM 按 profile 评分去重 → 生成中英日报。内置 `finance-news` profile
明确要求「区分事实/预测/谣言、不推算缺失数字、不给投资建议」，与平台投研纪律一致。

**定位**：给智能体补上「全球财经/科技信息雷达」，与现有 `hot_brief`（A股/公众号）
互补，不替代。不接行情、不写任何平台数据库。

## 部署形态（为什么是独立服务）
| 组件 | 位置 | 说明 |
|---|---|---|
| 上游代码 | `vendor/horizon/` | `git clone --depth 1`，不改源码，可 `pull` 升级；`vendor/` 被 gitignore |
| 独立 venv | `vendor/horizon/.venv/` | Python 3.13，与平台后端完全隔离 |
| 配置 | `data/horizon/data/config.json` | DeepSeek + finance-news/tech-news + 7 个财经源；阈值 6.0 |
| 凭据 | `data/horizon/data/mcp.secrets.json` | 600 权限，从 `~/quant-agent/.credentials.yaml` 复制，**不进 git** |
| 接入 | dsh quant profile 的 `mcp-horizon` | stdio MCP，13 个 `hz_*` 工具；news persona 只开放 4 个只读工具 |

## 安装 / 升级
```bash
./scripts/install_horizon.sh          # 首次安装
./scripts/install_horizon.sh --upgrade # 升级上游
```
🔴 脚本用清华源 + 显式绕代理（`uv` / 默认 `pip` 走沙箱代理会卡死，实测 30min 无进展）。

## 智能体可用工具
- **news 角色已开放**：`hz_validate_config` / `hz_list_runs` / `hz_get_run_summary` / `hz_get_run_stage`
- **未开放（按需单独授权）**：`hz_run_pipeline`、`hz_fetch_items` 等抓取/生成类（耗时 2-3 分钟、吃 LLM token）、`hz_send_webhook`（对外发消息，写操作）

工具名前缀 `mcp__horizon__*`。新增工具白名单必须改仓库源
`agent/dsh-profile/cordis.patch.yml` → 跑 `agent/install_dsh_profile.py` → 重启 dsh。

## 常用命令
```bash
# 直接跑一次日报（不走智能体）：
cd vendor/horizon
HORIZON_PATH=../../data/horizon .venv/bin/python -m src.main --hours 24 -l ../horizon/data/config.json

# 查看 run 产物（raw/scored/filtered/summary-zh.md）：
ls -lt vendor/horizon/data/mcp-runs/

# 验证 MCP：见 scripts 目录下的临时脚本思路 —— 用 mcp 客户端 stdio 连
#   command=vendor/horizon/.venv/bin/python args=["-m","src.mcp.server"] cwd=vendor/horizon
#   env=HORIZON_PATH=<abs>/data/horizon
```

## 已知限制
- 部分境外源（FT / Google News）经本机代理 502，已在配置里禁用；Reuters 老 feed 404 已换 URL。
- 阈值 6.0：周末财经新闻普遍 3-6 分，7.0 会全部滤掉变成「今日无重要动态」。
- run 产物写在 `vendor/horizon/data/mcp-runs/`，属上游目录，升级不丢（pull 不影响未跟踪文件）。


## 每日自动跑批 + 看门狗监控（2026-12-22 加）

之前 Horizon 只有按需（dsh 会话里 `hz_*`）触发，12-14 后停了 8 天无人知道。现在补成「每日跑批 + 告警」：

| 组件 | 位置 | 说明 |
|---|---|---|
| 跑批脚本 | `scripts/horizon_daily.py` + `scripts/horizon_daily.sh` | 调 `HorizonPipelineService.run_pipeline(hours=24)`（**不是** CLI `-m src.main`，CLI 写 data/summaries，页面/看门狗读的是 `data/mcp-runs`）。产物与 MCP 同目录 |
| 调度 | `scripts/com.quant.horizon-daily.plist` → `~/Library/LaunchAgents/` | 每天 20:55（含周末）；日志 `data/horizon/horizon_daily.log` / `.err.log` |
| 看门狗 | `backend/app/services/framework_health.py` `_check_runtime` 的「Horizon 雷达」项 | 读 `/data/horizon-runs`（容器 ro 挂载 `vendor/horizon/data/mcp-runs`）：最新 run ≤26h OK、≤50h WARN、>50h FAIL；最新 run 无 `summary-zh.md` 或 `fetch_status ∈ {failure,not_attempted}` → WARN |

**启用（沙箱里 `launchctl bootstrap` 不可用，需在终端跑一次）**：
```bash
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.quant.horizon-daily.plist
# 立即跑一次验证（可选）：
launchctl kickstart -k gui/$(id -u)/com.quant.horizon-daily
```

⚠️ **不要在 WorkBuddy 沙箱 Bash 里手动跑** `scripts/horizon_daily.sh`：沙箱 broker 约 60 秒会关掉文件 I/O（`sitecustomize._BrokerProtocolError: execution attempt 不存在或已关闭`），pipeline 跑到 score 写 `scored_items.json` 时必挂并留下半成品 run。在终端或 launchd 里跑正常。清理半成品 run：`rm -rf vendor/horizon/data/mcp-runs/run-<时间戳>-*`（只删没有 `summary-zh.md` 的）。
