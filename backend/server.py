"""Day 6 后端 API：POST /api/analysis，SSE 流式返回 Agent 进度和最终报告。

运行：cd 项目根目录 && .venv/bin/python -m uvicorn backend.server:app --port 8000
"""

import json
import os
import sys
import time
import uuid
from datetime import datetime

# 把 backend 目录加入模块搜索路径（原因同 graph.py）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 每日复盘模块在仓库根目录的 market/ 下（与 backend/ 平级）。
# 本地运行一定有；云函数里如果项目根被指错一层（Vercel 常见坑），market/ 不会被上传，
# 所以这里不写死一个路径，而是按"标准布局 → 环境变量 → 工作目录"逐个找，
# 找不到时把"找过哪些位置"记下来，接口会把它一起返回，便于线上定位。
_HERE_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT_DIR = os.path.dirname(_HERE_DIR)
if _ROOT_DIR not in sys.path:
    sys.path.insert(0, _ROOT_DIR)


def _market_candidates() -> list:
    """按优先级列出 market/ 的候选位置（环境变量最优先）。"""
    candidates = []
    env_dir = os.environ.get("MARKET_DIR", "").strip()
    if env_dir:
        candidates.append(env_dir)
    candidates += [
        os.path.join(os.path.dirname(_HERE_DIR), "market"),  # 仓库根/market（标准布局）
        os.path.join(os.getcwd(), "market"),  # 函数的当前工作目录
        os.path.join(os.path.dirname(os.getcwd()), "market"),  # 工作目录的上一层
    ]
    return [os.path.abspath(path) for path in candidates]


_MARKET_CANDIDATES = _market_candidates()
_MARKET_DIR = next((path for path in _MARKET_CANDIDATES if os.path.isdir(path)), "")
if _MARKET_DIR and _MARKET_DIR not in sys.path:
    sys.path.insert(0, _MARKET_DIR)

try:
    import daily_review as market_review

    MARKET_AVAILABLE = True
    MARKET_IMPORT_ERROR = ""
except Exception as _exc:  # pragma: no cover - 仅在缺模块的部署环境触发
    MARKET_AVAILABLE = False
    MARKET_IMPORT_ERROR = str(_exc)


def market_diagnostics() -> dict:
    """market/ 到底找没找到、函数跑在哪——线上排障用，不含任何密钥。"""
    return {
        "available": MARKET_AVAILABLE,
        "error": MARKET_IMPORT_ERROR,
        "resolved_dir": _MARKET_DIR or None,
        "candidates": [
            {"path": path, "exists": os.path.isdir(path)} for path in _MARKET_CANDIDATES
        ],
        "entry_file": os.path.abspath(__file__),
        "cwd": os.getcwd(),
        "python": sys.version.split()[0],
    }


def _market_error_detail() -> str:
    """给用户的报错里附上诊断信息，省掉一次"猜哪里没打包"。"""
    diag = market_diagnostics()
    tried = "、".join(
        f"{item['path']}({'有' if item['exists'] else '无'})" for item in diag["candidates"]
    )
    return (
        f"{diag['error']}｜入口 {diag['entry_file']}，工作目录 {diag['cwd']}，"
        f"查过的 market 目录：{tried}"
    )

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from graph import build_graph

app = FastAPI(title="Stock Research Agent API")

# 允许跨域的前端来源：本地默认 localhost:3000；
# 部署后通过环境变量 CORS_ORIGINS 配置（逗号分隔多个来源，如 https://xx.vercel.app）
CORS_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "CORS_ORIGINS", "http://localhost:3000"
    ).split(",")
    if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 节点名 -> 前端展示的中文进度文案
NODE_LABELS = {
    "company": "获取公司概况",
    "stock": "获取股票行情",
    "news": "获取近期新闻",
    "financial": "获取财务数据",
    "analysis": "基本面分析",
    "risk": "风险分析",
    "report": "生成研究报告",
    "error": "处理错误",
}


class AnalysisRequest(BaseModel):
    company: str


def _sse(event: dict) -> str:
    """把事件 dict 转成 SSE 格式：data: {json}\n\n"""
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def run_analysis(company: str):
    """同步生成器：跑图，逐节点产出 SSE 事件。"""
    graph = build_graph()
    try:
        # graph.stream(stream_mode="updates")：每完成一个节点就 yield 一次
        for update in graph.stream(
            {"symbol": company},
            config={"configurable": {"thread_id": uuid.uuid4().hex[:12]}},
            stream_mode="updates",
        ):
            for node_name, state_update in update.items():
                if node_name == "error":
                    yield _sse(
                        {"type": "error", "message": state_update.get("error", "未知错误")}
                    )
                    return
                if node_name in NODE_LABELS:
                    yield _sse(
                        {"type": "progress", "node": node_name, "label": NODE_LABELS[node_name]}
                    )
                if node_name == "report":
                    yield _sse({"type": "report", "report": state_update.get("report", "")})
                    return
    except Exception as e:
        yield _sse({"type": "error", "message": f"分析失败：{e}"})


@app.get("/health")
def health():
    """健康检查。顺带返回 market/ 的解析结果：云函数上"复盘不可用"时先看这里。"""
    return {"status": "ok", "market": market_diagnostics()}


@app.get("/api/diagnostics")
def diagnostics():
    """部署排障：函数跑在哪、market/ 找没找到、找过哪些路径。"""
    return {"market": market_diagnostics()}


@app.get("/api/metrics")
def metrics():
    """LLM 调用观测：次数、成功率、耗时、token（读 market/logs/llm-usage.jsonl）。

    为什么要有：复盘/研究都会调 LLM，变慢、报错、token 暴涨时需要能定位到具体哪一次，
    而不是只看一句"调用失败"。
    """
    if not MARKET_AVAILABLE:
        return {"available": False, "reason": MARKET_IMPORT_ERROR}
    try:
        import llm_client

        return {"available": True, **llm_client.summary()}
    except Exception as exc:  # pragma: no cover
        return {"available": False, "reason": str(exc)}


class DailyReviewRequest(BaseModel):
    date: str | None = None  # 交易日 YYYY-MM-DD，缺省用今天
    fresh: bool = False  # 是否重新采集盘面快照
    context: str = ""  # 可选：用户提供的新闻、政策或事件预期


class RagQueryRequest(BaseModel):
    question: str
    top_k: int = 5
    use_llm: bool = False


class AgentRunRequest(BaseModel):
    message: str
    mode: str = "demo"  # demo / live


def run_daily_review(trade_date: str, fresh: bool, context: str = ""):
    """同步生成器：逐步产出复盘进度与最终报告。"""
    if not MARKET_AVAILABLE:
        yield _sse({
            "type": "error",
            "message": f"每日复盘模块不可用（该部署未包含 market/ 目录）：{_market_error_detail()}",
        })
        return
    try:
        # iter_review 每完成一个阶段就产出一条事件，节点完成后才推送该节点的进度
        for stage, payload in market_review.iter_review(
            trade_date,
            fresh=fresh,
            message_context=context,
        ):
            if stage == "report":
                yield _sse({
                    "type": "report",
                    "report": payload["report"],
                    "trade_date": payload["trade_date"],
                    "note": payload.get("note", ""),
                    # 结构化摘要：前端用它画"关键结论"摘要条和分享卡片
                    "card": payload.get("card") or {},
                    # 次日可核验预测与上一交易日核验结果
                    "forecast": payload.get("forecast") or {},
                    "previous_assessment": payload.get("previous_assessment"),
                })
            elif stage == "meta":
                # 让前端在采集开始前就知道"这次复盘实际用的是哪一天的数据"
                yield _sse({
                    "type": "meta",
                    "trade_date": payload["trade_date"],
                    "note": payload.get("note", ""),
                })
            else:
                yield _sse({"type": "progress", "node": stage, "label": payload})
    except Exception as e:
        yield _sse({"type": "error", "message": f"复盘失败：{e}"})


@app.get("/api/daily-review/latest")
def latest_trade_date():
    """当前可以复盘的最新交易日（前端用它预填日期，避免默认填成还没数据的今天）。

    9/15 早上 9 点前点复盘：这里返回 9/14，并说明原因。
    """
    if not MARKET_AVAILABLE:
        return {
            "trade_date": "",
            "note": f"每日复盘模块不可用（该部署未包含 market/ 目录）：{MARKET_IMPORT_ERROR}",
        }
    try:
        trade_date, note = market_review.resolve_date(None)
        return {
            "trade_date": trade_date,
            "note": note,
            "today": datetime.now().strftime("%Y-%m-%d"),
        }
    except Exception as e:
        return {"trade_date": "", "note": f"无法获取最新交易日：{e}"}


@app.post("/api/analysis")
def analysis(req: AnalysisRequest):
    company = req.company.strip()
    if not company:
        return {"type": "error", "message": "公司名不能为空"}
    return StreamingResponse(
        run_analysis(company),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/daily-review")
def daily_review(req: DailyReviewRequest):
    trade_date = (req.date or "").strip() or datetime.now().strftime("%Y-%m-%d")
    return StreamingResponse(
        run_daily_review(trade_date, req.fresh, req.context),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/strategy")
def strategy(
    period: str = "week",
    date: str | None = None,
):
    """按周/月聚合预测核验结果，给出方向、仓位和操作方针。"""
    if not MARKET_AVAILABLE:
        return {
            "available": False,
            "reason": f"每日复盘模块不可用：{MARKET_IMPORT_ERROR}",
        }
    if period not in ("week", "month"):
        return JSONResponse(
            status_code=400,
            content={"detail": "period 只能是 week 或 month"},
        )
    try:
        from forecast import build_period_summary, render_period_report

        summary = build_period_summary(period=period, as_of=date)
        return {
            "available": True,
            "markdown": render_period_report(summary),
            **summary,
        }
    except Exception as exc:
        return JSONResponse(
            status_code=500,
            content={"available": False, "reason": str(exc)},
        )


# ---------- RAG：复盘报告追问 ----------
_RAG_RETRIEVER = None
_RAG_ERROR = ""


def _get_rag_retriever():
    """懒加载检索器：没装索引或部署里没有报告时，不影响其它接口。"""
    global _RAG_RETRIEVER, _RAG_ERROR
    if _RAG_RETRIEVER is not None:
        return _RAG_RETRIEVER
    try:
        from rag.retriever import default_retriever

        _RAG_RETRIEVER = default_retriever()
        if getattr(_RAG_RETRIEVER, "total", 0) == 0:
            _RAG_RETRIEVER = None
            _RAG_ERROR = "没有可检索的复盘报告（market/reports/*.md）"
            return None
        _RAG_ERROR = ""
        return _RAG_RETRIEVER
    except Exception as exc:
        _RAG_ERROR = str(exc)
        return None


@app.get("/api/rag/stats")
def rag_stats():
    retriever = _get_rag_retriever()
    if retriever is None:
        return {
            "available": False,
            "reason": _RAG_ERROR,
            "hint": "本地需要 market/reports/*.md；先运行 python -m rag.ingest --rebuild",
        }
    from rag.ingest import stats

    return {"available": True, **stats(retriever.chunks)}


@app.post("/api/rag/query")
def rag_query(req: RagQueryRequest):
    question = (req.question or "").strip()
    if not question:
        return JSONResponse(status_code=400, content={"detail": "问题不能为空"})
    retriever = _get_rag_retriever()
    if retriever is None:
        return JSONResponse(
            status_code=503,
            content={
                "detail": "检索模块不可用",
                "reason": _RAG_ERROR,
                "hint": "本地需要 market/reports/*.md；先运行 python -m rag.ingest --rebuild",
            },
        )

    from rag.qa import answer_question

    llm_call = None
    if req.use_llm:
        try:
            import llm_client

            def llm_call(messages: list[dict]) -> str:
                return llm_client.call(
                    messages, source="rag_qa", max_tokens=1200, timeout=120
                )
        except Exception as exc:
            return JSONResponse(
                status_code=503,
                content={"detail": "LLM 不可用", "reason": str(exc)},
            )

    try:
        result = answer_question(
            question, retriever, top_k=max(1, min(req.top_k, 10)), llm_call=llm_call
        )
        # retrieved 只用于调试；接口只返回答案和引用，避免把 5 个完整块重复发给前端。
        result.pop("retrieved", None)
        return result
    except Exception as exc:
        return JSONResponse(
            status_code=500, content={"detail": "检索失败", "reason": str(exc)}
        )


# ---------- Agent runs：可取消、可重连的事件流 ----------
_AGENT_MANAGER = None


def _get_agent_manager():
    global _AGENT_MANAGER
    if _AGENT_MANAGER is None:
        from agent_runs import RunManager

        _AGENT_MANAGER = RunManager()
    return _AGENT_MANAGER


def _agent_event_stream(run_id: str, after: int):
    manager = _get_agent_manager()
    store = manager.store
    last_seq = max(0, after)
    deadline = time.time() + 120
    last_heartbeat = time.time()
    while True:
        events = store.list_events(run_id, last_seq)
        for event in events:
            last_seq = event["id"]
            yield f"id: {last_seq}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
        run = store.get_run(run_id)
        if not run:
            yield _sse({"type": "run_error", "message": "run 不存在"})
            return
        if run["status"] in {"completed", "failed", "canceled"} and not events:
            return
        if time.time() > deadline:
            yield _sse({"type": "run_error", "message": "事件流等待超时"})
            return
        if time.time() - last_heartbeat > 15:
            # heartbeat 不写入数据库，也不占用 seq。
            yield _sse({"type": "heartbeat"})
            last_heartbeat = time.time()
        time.sleep(0.15)


@app.post("/api/agent/runs")
def create_agent_run(req: AgentRunRequest):
    message = (req.message or "").strip()
    if not message:
        return JSONResponse(status_code=400, content={"detail": "message 不能为空"})
    run_id = _get_agent_manager().start(message, mode=req.mode)
    return {"run_id": run_id, "status": "running"}


@app.get("/api/agent/runs/{run_id}")
def get_agent_run(run_id: str):
    manager = _get_agent_manager()
    run = manager.store.get_run(run_id)
    if not run:
        return JSONResponse(status_code=404, content={"detail": "run 不存在"})
    return run


@app.get("/api/agent/runs/{run_id}/events")
def agent_run_events(run_id: str, after: int = 0, request: Request = None):
    manager = _get_agent_manager()
    if not manager.store.get_run(run_id):
        return JSONResponse(status_code=404, content={"detail": "run 不存在"})
    header_after = 0
    if request is not None:
        try:
            header_after = int(request.headers.get("last-event-id", "0") or "0")
        except ValueError:
            header_after = 0
    return StreamingResponse(
        _agent_event_stream(run_id, max(after, header_after)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/agent/runs/{run_id}/cancel")
def cancel_agent_run(run_id: str):
    manager = _get_agent_manager()
    if not manager.store.get_run(run_id):
        return JSONResponse(status_code=404, content={"detail": "run 不存在"})
    return {"run_id": run_id, "cancel_requested": manager.cancel(run_id)}


@app.post("/api/agent/runs/{run_id}/regenerate")
def regenerate_agent_run(run_id: str):
    manager = _get_agent_manager()
    new_id = manager.regenerate(run_id)
    if not new_id:
        return JSONResponse(status_code=404, content={"detail": "run 不存在"})
    return {"run_id": new_id, "parent_id": run_id, "status": "running"}


# ---------- 兜底：任何没匹配上的路径都自报"我收到了什么" ----------
# 注册在所有路由之后，所以不会影响正常接口。云函数上最容易踩的坑是
# "rewrite 把原始路径吃掉了"，这时所有接口都是 404，光看 FastAPI 的
# {"detail":"Not Found"} 完全不知道函数收到了哪条路径——这里把它回显出来。
@app.api_route(
    "/{unknown_path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    include_in_schema=False,
)
def fallback(unknown_path: str, request: Request):
    return JSONResponse(
        status_code=404,
        content={
            "detail": "没有匹配的路由",
            "received_path": request.scope.get("path"),
            "raw_url": str(request.url),
            "hint": (
                "本地开发请直接访问 /health、/api/analysis、/api/daily-review。"
                "若这是 Vercel 部署：确认入口是 api/index.py、"
                "vercel.json 的 rewrites 目标带路径捕获（/api/index/$1），"
                "且项目 Root Directory 指向仓库根。"
            ),
        },
    )
