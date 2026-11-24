# AGENTS.md

给 AI 编码助手看的仓库约定（人看的说明在 [README.md](README.md)、[market/README.md](market/README.md)）。

## 网络访问

链接探测默认走本机代理 `127.0.0.1:7897`（Clash Verge / mihomo），完整规则见全局
`~/.codex/AGENTS.md`。访问本机服务（`:8000` 后端 / `:3000` 前端）不要走代理。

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

- `docs/`（个人文档 / 简历）与运行期产物 `logs/`、`market/logs/`、`.pytest_cache/` **不入库**；
  `docs/learning/` 例外，作为学习过程归档保留。
- `market/snapshots/*.json|md`、`market/reports/*.json|md` 是本地数据，不入库（只保留 `.gitkeep`）。
- `.env` 只在仓库根放一份、且不入库；需要的 key 见 `.env.example`。
- 提交信息用英文 Conventional Commits（`feat(scope): ...`），正文可用中文。
- 改指标口径或卡片字段时，同步更新 `tests/` 与 `market/README.md`；
  前后端字段契约以 `frontend/lib/api.ts` 的类型为准（`tests/test_daily_review.py` 会挡住改名）。
