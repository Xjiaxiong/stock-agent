# AGENTS.md

给 AI 编码助手看的仓库约定（人看的说明在 [README.md](README.md)、[market/README.md](market/README.md)）。

## 网络访问：链接打不开时，先试本机代理

本机（macOS）常驻 **Clash Verge / mihomo**，HTTP/HTTPS 混合代理端口 **`127.0.0.1:7897`**。
终端直连外网经常失败（`curl` 返回 `000`、`Operation not permitted`、或长时间超时）。

**遇到"链接访问不了"按这个顺序处理，不要直接放弃：**

1. 确认代理在跑：`lsof -nP -iTCP:7897 -sTCP:LISTEN`（进程名 `verge-mihomo`）
2. curl 走代理重试：
   `curl -x http://127.0.0.1:7897 -sS -m 30 -w "\n[http %{http_code} %{time_total}s]\n" https://example.com`
3. Python 脚本（urllib / requests / httpx 都认这两个变量）：
   `https_proxy=http://127.0.0.1:7897 http_proxy=http://127.0.0.1:7897 .venv/bin/python xxx.py`
4. git 推送 / 拉取失败：
   `git -c http.proxy=http://127.0.0.1:7897 push origin main`
5. 代理没在跑、或走了代理仍失败 → **直接告诉用户"已尝试本机代理仍失败"并贴出报错原文**，
   不要反复重试浪费时间。

反向约定：访问本机服务（`127.0.0.1:8000` 后端 / `127.0.0.1:3000` 前端）**不要**走代理，直连即可；
必要时加 `NO_PROXY='*'`。`*.vercel.app` 域名在本机网络下必须经代理才能访问。

## 常用命令

```bash
# 后端 / 前端
.venv/bin/python -m uvicorn backend.server:app --port 8000
cd frontend && pnpm dev                      # http://localhost:3000

# 测试与检查（纯函数，不联网）
.venv/bin/python -m pytest
cd frontend && npx tsc --noEmit && pnpm lint

# 每日复盘命令行
.venv/bin/python market/daily_snapshot.py --date YYYY-MM-DD --show
.venv/bin/python market/daily_review.py --date YYYY-MM-DD

# 分享卡片排版自检（需要无头 Chrome）
cd frontend && ../.venv/bin/python scripts/card-audit.py /tmp/card.json
```

## 仓库约定

- `docs/`（个人文档 / 简历）与运行期产物 `logs/`、`market/logs/`、`.pytest_cache/` **不入库**。
- `market/snapshots/*.json|md`、`market/reports/*.json|md` 是本地数据，不入库（只保留 `.gitkeep`）。
- `.env` 只在仓库根放一份、且不入库；需要的 key 见 `.env.example`。
- 提交信息用英文 Conventional Commits（`feat(scope): ...`），正文可用中文。
- 改指标口径或卡片字段时，同步更新 `tests/` 与 `market/README.md`；
  前后端字段契约以 `frontend/lib/api.ts` 的类型为准（`tests/test_daily_review.py` 会挡住改名）。
