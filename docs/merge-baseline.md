# CatfyUI × NOEMA 合并基线（M00）

- 记录日期：2026-12-08
- 工单：CatfyUI_NOEMA.md V1.0（M00–M08），完整替代旧 NOEMA 独立工单
- 唯一宿主仓库：cicikat/CatfyUI，分支 main

## 1. 基线锁定

| 项 | 实测值 |
|---|---|
| Git HEAD（main） | `4821d3ad73b2648492689a1ad465d74dbdea3d18`（Document CatfyUI workspace and commit workflow） |
| 工作区状态 | clean，与 origin/main 一致 |
| 其他分支 | 远端存在 `feat/director-agent-v1`（Director 相关提交），不在本工单范围内，本轮不触碰 |
| 本轮运行环境 | Linux VM（非用户 Windows 本机），Python 3.12.3（仓库要求 3.10+） |
| 测试 venv | psutil / Pillow / openpyxl==3.1.5 / pytest（与 requirements.txt 一致） |
| Node | v24.22.1（仅用于 JS 语法与 DOM 冒烟检查） |

## 2. 目录结构（基线）

```
server.py        本地 HTTP 服务（ThreadingHTTPServer）、任务队列/Worker、H3/Wan 适配、批量分镜
studio_agent.py  Agent 规划/巡检/审片/DPAPI 密钥（Windows）
launch.py        一键启动入口（保留）
index.html       单页：视频生成 / 作品画廊 / 批量分镜 / 参考图资产库 / Agent 模式
app.js agent.js  前端逻辑（浏览器 draft + 服务端 settings 双写现状）
style.css agent.css
分镜导入模板.csv / 启动AI视频工作台.cmd / requirements.txt
data/ assets/ jobs/ workflows/   本机运行数据（gitignore，不入库）
```

## 3. 现有 DB schema（以代码为准，server.py initialize + studio_agent）

- `settings(key TEXT PRIMARY KEY, value TEXT)` — 草稿 drafts、paused、asset_root 等
- `assets(id TEXT PRIMARY KEY, path TEXT UNIQUE, name TEXT)` — id = sha256(绝对路径)[:24]，路径即身份（历史契约，保留解析）
- `jobs(id, title, status, options, created, updated, progress, stage, error, output, cancel)` — 队列状态机权威
- `agent_runs(id TEXT PRIMARY KEY, updated REAL, value TEXT)` — studio_agent 自有持久化（initialize 时创建）
- 启动行为：`initialize()` 将残留 `running` 任务标 `interrupted`。

本 VM 无用户真实 DB：行数未知（见 §6）。fixture 空库实测四表均可创建，行数 0。

## 4. 最小冒烟（fixture，非实机）

方法：仓库文件复制到 /tmp 临时目录，`VIDEO_STUDIO_PORT=8899` 启动 `server.py`，不接触任何真实用户数据。

| 检查 | 结果 |
|---|---|
| `GET /` | 200，13075 字节 |
| `GET /api/state` | 200，jobs=[]；H3 Light/High/Max 与 Wan 均 `ready:false`（本 VM 无引擎/工作流/FFmpeg，如实显示未就绪） |
| `GET /api/assets` | 200，`[]` |
| `GET /api/agent` | 200，config 空、runs=[] |
| 启动日志 | `AI 视频工作台 http://127.0.0.1:8899` |

注：`wait_resources` 使用 `ctypes.windll`、`execute_*` 使用 `CREATE_NO_WINDOW`，为 Windows 专用路径，仅在 Worker 执行任务时触发；本 VM 不实机生成。

## 5. 差异与迁移映射（增量，不重复审计）

| 现有 | 合并处置 |
|---|---|
| `assets` 表（路径 ID） | 原地保留；新增 `blobs/files` 按内容 sha256 去重，旧 ID 建 legacy alias 映射（asset_versions.legacy_asset_id），不重算旧 ID |
| `jobs` 表 | 原地扩展可空列：project_id / shot_id / prompt_version_id / experiment_case_id；旧行保持 NULL（历史归档） |
| `settings` | 保留；新增领域数据全部进新表，不塞 settings JSON |
| 原型 creative_studio.html | 仅视觉/交互参考；其 localStorage 状态、demo art、前端 makePrompt 禁止进入生产 |
| 前端深色 FRAME 主题 | M01 起按 NOEMA 视觉（暖白/低饱和灰绿/细边框）统一，保留现有页面与控件行为 |
| 引擎证据 JSON（resolved-plan 等） | 保留，不是第二业务真值 |

迁移机制（M02 落地）：`studio_domain.py` 内版本化迁移（`schema_migrations` 表顺序执行），在旧 schema fixture 与备份副本上测试后才允许对真实 DB 执行；真实 DB 本轮未接触。

## 6. 真实环境已知 / 未知

已知（源码与仓库可证）：
- H3 三档映射 Light/High/Max = base steps 8/16/20，Light 双阶段，`--refine-steps 3`、`--upscale-factor 2`，非 Light 传 `--step-cache easycache-av`；H3 运行不使用 UI 的 steps/cfg。
- Wan 走 ComfyUI 8188，模板节点适配在 `wan_graph`。
- Agent 密钥用 Windows DPAPI；Agent 运行记录在 `agent_runs` 表。

未知 / 未实机验证（本 VM 拿不到用户 Windows 本机）：
- 用户本机实际 `studio.sqlite` 的 schema 版本、表行数、历史资产/jobs/Agent 记录数量与完整性。
- 本机媒体文件存在性与哈希、路径漂移情况。
- FreeVideo-H3 / ComfyUI / SeedVR 的实际安装、版本、`machine.json` 内容与可控参数。
- Windows 下启动/关闭入口、DPAPI、资源门控的实机行为。
- 以上各项必须在用户本机按 docs 后续说明复测，不得以本文件 fixture 结果替代。

## 7. 回滚方式

- 代码：每阶段一个本地 commit；回滚 `git revert <阶段commit>` 或 `git reset --hard 4821d3a`（基线）。
- 数据：迁移只新增表与可空列，不改写旧表数据；回滚代码前先用 SQLite backup API 备份 `data/studio.sqlite`，旧代码可直接打开迁移后的 DB（新增表/列对旧代码无影响）。
- 本轮未 push、未触碰用户本机数据。
