# BOULE — IdeaBoard V1.2.1

Boule 是一个以人类决策为中心的个人异步 AI 调研与方案看板，严格实现 **IdeaBoard V1.2.1 Engineering Freeze**、**Implementation Errata (E1, E2, E3)**，包含 Milestone A（核心闭环）、Milestone B（表达增强）以及面向 Web Agent 的 **OAuth 2.1** 授权支持，采用《明日方舟》游戏本体操作终端视觉系统（详见 [DESIGN.md](./DESIGN.md)）。

## 核心特性

- **人类终裁 · 调研与施工分离**：被动服务端，不编排/唤醒 Agent、不持有模型 API Key、不提供施工工具。
- **默认盲审 + 按需动态授权**：服务端统一权限层覆盖 REST、MCP、Web UI、搜索与附件；`private_forever` 审核笔记永不可授权；撤销权限自动级联取消关联未完成工作项并硬失效租约。
- **CLI Bearer + Web Agent OAuth 2.1 双接入**：支持静态 Bearer Token（CLI/本地 Harness）以及标准 **OAuth 2.1**（RFC 9728 / RFC 8414 自动发现、RFC 7591 动态客户端注册、Authorization Code + PKCE S256、Refresh Token 轮换），Owner 在 `/oauth/authorize` 页将 Web Agent 绑定到具体 Agent 身份，完整继承盲审隔离、租约与禁用硬失效规则。
- **双交互模式与浏览器偏好记忆**：支持**图标版 / 文字版**一键切换（基于 `lucide-react`），录入台支持**简易纯输入框 / 完整编辑**自由切换，浏览器自动缓存上次选择。
- **三大勘误完整落地**：E1 动态泳道边界、E2 软过期与硬失效、E3 既有附件复用与源权限实时校验。
- **双协议同核**：官方 Python MCP SDK（`mcp==1.30.0`，`stateless_http=True, json_response=True`）与 Agent REST API 共享同一领域状态机。
- **表达增强与设备端导出**：GFM、KaTeX 公式、Mermaid 图表、4 种声明式 GenUI（`metric_grid` / `comparison` / `bar_chart` / `callout`），Markdown（原生 / 兼容 / Agent Handoff）、TXT、图片内嵌离线 HTML、多宽度分段 PNG/JPEG 长图与浏览器 PDF 打印。

## 快速开始（单进程部署 / Bero 适配）

无需 sudo、无需 Docker / Redis / PostgreSQL / 服务端 Chromium。

```bash
# 1. 安装后端依赖（Python 3.12+）
uv venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"

# 2. 构建前端静态产物（由 FastAPI 单进程直接托管）
cd frontend
npm install
npm run build
cd ..

# 3. 启动单进程服务（绑定 localhost:8765）
chmod +x scripts/run-bero.sh scripts/boule-backup.sh scripts/boule-restore.sh
./scripts/run-bero.sh
```

首次访问 `http://127.0.0.1:8765` 将进入执政官账户初始化界面（也可通过环境变量 `BOULE_OWNER_PASSWORD` 预设）。

### 常用环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `BOULE_DATA_DIR` | `./data` | SQLite 数据库、附件与备份目录 |
| `BOULE_HOST` | `127.0.0.1` | 监听地址（配合 Cloudflare Tunnel 绑定 localhost） |
| `BOULE_PORT` | `8765` | 监听端口 |
| `BOULE_ALLOWED_HOSTS` | `127.0.0.1:*,localhost:*` | MCP DNS Rebinding 防护允许的 Host（公网部署务必追加你的域名） |
| `BOULE_ALLOWED_ORIGINS` | `http://127.0.0.1:*,http://localhost:*` | MCP 允许的 Origin（公网部署追加 `https://<your-domain>`） |
| `BOULE_SECURE_COOKIES` | `false` | 强制 Cookie `Secure`（反代 HTTPS 时自动开启） |
| `BOULE_OWNER_USERNAME` | `archon` | 环境变量初始化时的执政官用户名 |
| `BOULE_OWNER_PASSWORD` | 空 | 可选：非交互初始化执政官密码 |

## Cloudflare Tunnel 部署检查（§2.5）

1. 将你的 Tunnel 域名加入 `BOULE_ALLOWED_HOSTS`（例如 `boule.example.com,127.0.0.1:*`）与 `BOULE_ALLOWED_ORIGINS`（例如 `https://boule.example.com`）。
2. 确保 `/mcp` 与 `/api/agent/*` 不触发 Cloudflare 交互式质询（检查 WAF / Bot Fight Mode / Browser Integrity Check）。
3. 所有 `/api/*` 与 `/mcp` 响应已强制附加 `Cache-Control: private, no-store`，确保 Cloudflare Cache Rules 不缓存私有路径。
4. 参考 [SKILL.md](./SKILL.md) 配置 CLI Agent 接入 `https://<your-domain>/mcp`。

## 备份、恢复与测试

```bash
# 运行完整自动化验收测试（E1/E2/E3、盲审、并发竞争、MCP 无状态调用、备份）
.venv/bin/pytest -v

# 一致性在线备份（SQLite Backup API + 附件快照，权限 0700/0600）
./scripts/boule-backup.sh

# 恢复并自动校验 SQLite 完整性与附件引用一致性
./scripts/boule-restore.sh ./data/backups/boule-backup-<timestamp>
```
