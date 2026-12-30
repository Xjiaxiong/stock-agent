/**
 * 与后端 API 通信的工具函数。
 *
 * 后端是 FastAPI（Python），跑在 http://localhost:8000，
 * 接口用 SSE（Server-Sent Events）流式返回：
 *   每次节点完成 -> 一条 progress 事件
 *   报告生成完  -> 一条 report 事件
 *   出错了      -> 一条 error 事件
 *
 * 注意：这里用 fetch + 手动解析 SSE，而不是 EventSource，
 * 因为 EventSource 只支持 GET，而我们的接口是 POST。
 */

/** 后端可能推送的事件类型（和后端 server.py 保持一致） */
export type AnalysisEvent =
  | { type: "progress"; node: string; label: string }
  | { type: "report"; report: string }
  | { type: "error"; message: string };

/** 分享卡片/摘要条需要的结构化数据（后端 build_card 生成，前端只负责排版） */
export type ShareMetric = {
  label: string;
  value: string;
  sub: string;
  delta: string;
};

/** 核心龙头：卡片上"该盯谁"那一条（后端按板块间 + 板块内对比算出来） */
export type ShareLeader = {
  /** 股票名 */
  name: string;
  /** 所属板块/产业链（同花顺涨停原因聚类后的名字） */
  sector: string;
  /** 身位：2板 / 首板 */
  board: string;
  /** 涨停板别：10cm（主板）/ 20cm（创业板、科创板）/ 30cm（北交所）/ 5cm（ST） */
  limit_type: string;
  /** 首封时间 09:32 */
  seal_time: string;
  /** 封单额 1.07 亿 */
  seal_money: string;
  /** 赚钱特征词：这只龙头靠什么涨（涨停原因标签） */
  features: string[];
  /** 为什么是它：身位最高 · 封板最早 · 同链 9 只涨停 */
  why: string;
  /** 同链另一板别的龙头：名称 身位/时间 */
  alt_leader: string;
  /** 另一板别的板别标签：20cm / 10cm */
  alt_limit_type: string;
  /** 链内紧随其后的票：名称 身位/时间 › … */
  peers: string;
  /** 尾盘跟风的票 */
  laggards: string;
};

export type ShareCardData = {
  trade_date: string;
  weekday: string;
  note: string;
  stage: string;
  confidence: string;
  style: string;
  summary: string;
  metrics: ShareMetric[];
  reasons: string[];
  sectors: { name: string; strength: string }[];
  /** 核心龙头（热点板块下面那一块） */
  leaders: ShareLeader[];
  tactics: { position: string; approach: string; do: string[] };
  risk: string;
  breadth_stale: boolean;
  prev_trade_date: string;
  source: string;
  disclaimer: string;
};

/** 一条可核验的次日预测；factors / scenarios / sectors 都由后端结构化输出。 */
export type TomorrowForecast = {
  version: number;
  trade_date: string;
  valid_for: string;
  direction: "偏强" | "震荡" | "偏弱";
  confidence: string;
  probabilities: Record<string, number>;
  thesis: string;
  factors: {
    name: string;
    signal: string;
    evidence: string;
  }[];
  scenarios: {
    name: string;
    probability: number;
    trigger: string;
    market: string;
    response: string;
  }[];
  sectors: {
    name: string;
    stance: string;
    logic: string;
    invalidation: string;
  }[];
  tactics: {
    position: string;
    approach: string;
    do: string[];
    avoid: string[];
  };
  message_context: string;
  source: string;
};

export type ForecastAssessment = {
  forecast_trade_date: string;
  actual_trade_date: string;
  prediction: {
    direction: string;
    confidence: string;
    sectors: string[];
    tactics: Record<string, unknown>;
  };
  actual: {
    trade_date: string;
    direction: string;
    breadth: Record<string, unknown>;
    emotion: Record<string, unknown>;
    hot_sectors: string[];
    stage?: string | null;
  };
  direction_hit: boolean;
  sector_hit_rate_pct: number;
  sector_hits: string[];
  signal_hits: number;
  score: number;
  lessons: string[];
};

export type StrategySummary = {
  available: boolean;
  markdown: string;
  label: string;
  start: string;
  end: string;
  sample_count: number;
  direction_hits: number;
  direction_accuracy_pct: number | null;
  avg_score: number | null;
  sector_hit_rate_pct: number | null;
  direction_counts: Record<string, number>;
  actual_counts: Record<string, number>;
  lessons: string[];
  guidance: string[];
  reason?: string;
};

/** 每日复盘的事件类型（后端 /api/daily-review） */
export type DailyReviewEvent =
  | { type: "meta"; trade_date: string; note: string }
  | { type: "progress"; node: string; label: string }
  | {
      type: "report";
      report: string;
      trade_date: string;
      note: string;
      card: ShareCardData;
      forecast?: TomorrowForecast;
      previous_assessment?: ForecastAssessment | null;
    }
  | { type: "error"; message: string };

/** 当前可复盘的最新交易日（后端 /api/daily-review/latest） */
export type LatestTradeDate = {
  trade_date: string;
  note: string;
  today?: string;
};

/** RAG 引用：每个编号对应报告里的一段原文。 */
export type RagCitation = {
  id: number;
  chunk_id: string;
  trade_date: string;
  section: string;
  quote: string;
  text: string;
  source_path: string;
  char_start: number;
  char_end: number;
};

export type RagAnswer = {
  question: string;
  answer: string;
  answerable: boolean;
  mode: "extractive" | "llm" | "insufficient";
  citations: RagCitation[];
  check: {
    used_ids: number[];
    invalid_ids: number[];
    sentence_count: number;
    cited_sentence_count: number;
    citation_coverage: number;
  };
};

/** P0-3 Agent Run：事件带自增 id，重连时用 after=lastEventId。 */
export type AgentEvent =
  | { id?: number; type: "run_started"; run_id?: string; message?: string }
  | { id?: number; type: "assistant_delta"; step?: number; delta: string }
  | {
      id?: number;
      type: "tool_started";
      step?: number;
      call_id?: string;
      tool: string;
      arguments?: Record<string, unknown>;
    }
  | {
      id?: number;
      type: "tool_finished";
      step?: number;
      call_id?: string;
      tool: string;
      ok: boolean;
      error_type?: string | null;
      message?: string | null;
    }
  | {
      id?: number;
      type: "run_completed";
      answer?: string;
      stop_reason?: string;
      steps?: number;
      tool_calls?: number;
    }
  | { id?: number; type: "run_canceled"; answer?: string; stop_reason?: string }
  | { id?: number; type: "run_error"; message?: string; stop_reason?: string }
  | { id?: number; type: "heartbeat" };

export type AgentRunInfo = {
  run_id: string;
  input: string;
  mode: string;
  status: "running" | "completed" | "failed" | "canceled";
  stop_reason?: string | null;
  answer?: string | null;
  parent_id?: string | null;
};

/**
 * 每日复盘的阶段定义。
 *
 * 注意：复盘接口的 progress 事件语义是"该阶段**开始**"（不是完成），
 * 因为采集盘面数据本身很慢，需要先告诉用户正在做什么。
 */
export const DAILY_STEPS: { node: string; label: string }[] = [
  { node: "snapshot", label: "采集盘面数据" },
  { node: "indicators", label: "计算情绪与板块指标" },
  { node: "review", label: "生成复盘判断" },
];

/** Agent 执行步骤的定义（顺序 = 展示顺序，需和后端节点顺序一致） */
export const STEPS: { node: string; label: string }[] = [
  { node: "company", label: "获取公司概况" },
  { node: "stock", label: "获取股票行情" },
  { node: "news", label: "获取近期新闻" },
  { node: "financial", label: "获取财务数据" },
  { node: "analysis", label: "基本面分析" },
  { node: "risk", label: "风险分析" },
  { node: "report", label: "生成研究报告" },
];

/**
 * 后端地址：
 * - 本地开发默认 http://localhost:8000
 * - 部署到 Vercel 时配 NEXT_PUBLIC_API_URL=https://你的后端域名
 *   （后端 CORS 也要把前端域名加进 CORS_ORIGINS）
 */
// 去掉末尾多余的 "/"，防止拼出 https://xxx.vercel.app//api/analysis 这类双斜杠
const API_BASE = (
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"
).replace(/\/+$/, "");

/**
 * 发起研究请求并流式接收事件。
 *
 * @param company 公司名，例如 "贵州茅台"
 * @param onEvent 每收到一个事件就回调一次（用于更新 UI 状态）
 * @param signal  AbortController 的信号，用于取消请求
 */
export async function streamAnalysis(
  company: string,
  onEvent: (event: AnalysisEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/analysis`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ company }),
    signal,
  });
  await readSSE<AnalysisEvent>(res, onEvent);
}


/**
 * 读取 SSE 响应流并逐条回调。
 * 抽出来给研究接口与复盘接口共用，避免重复实现解析逻辑。
 */
async function readSSE<T>(
  res: Response,
  onEvent: (event: T) => void,
): Promise<void> {
  if (!res.ok || !res.body) {
    throw new Error(`请求失败：HTTP ${res.status}`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const messages = buffer.split("\n\n");
    buffer = messages.pop() ?? "";
    for (const msg of messages) {
      const dataLine = msg.split("\n").find((line) => line.startsWith("data:"));
      if (!dataLine) continue;
      try {
        onEvent(JSON.parse(dataLine.slice(5).trim()) as T);
      } catch {
        // 单条消息解析失败不影响整体流程
      }
    }
  }
}

/**
 * 查询当前可以复盘的最新交易日。
 *
 * 为什么需要：用户点复盘时通常是"今天"，但今天的盘面数据要到收盘后才有。
 * 这里拿到的是后端解析后的真实交易日（例如 9/15 早上会返回 9/14），
 * 用它预填日期输入框，避免默认填成一个还没有数据的日期。
 */
export async function fetchLatestTradeDate(
  signal?: AbortSignal,
): Promise<LatestTradeDate> {
  const res = await fetch(`${API_BASE}/api/daily-review/latest`, { signal });
  if (!res.ok) throw new Error(`请求失败：HTTP ${res.status}`);
  return (await res.json()) as LatestTradeDate;
}

/**
 * 发起每日复盘请求（POST /api/daily-review）并流式接收进度。
 *
 * @param date  交易日 YYYY-MM-DD；留空表示"最近可用交易日"
 * @param fresh 是否强制重新采集盘面快照
 */
export async function streamDailyReview(
  date: string,
  onEvent: (event: DailyReviewEvent) => void,
  signal?: AbortSignal,
  fresh = false,
  context = "",
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/daily-review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ date: date || null, fresh, context }),
    signal,
  });
  await readSSE<DailyReviewEvent>(res, onEvent);
}

/** 读取本周/本月的预测核验汇总。 */
export async function fetchStrategy(
  period: "week" | "month",
  date?: string,
  signal?: AbortSignal,
): Promise<StrategySummary> {
  const query = new URLSearchParams({ period });
  if (date) query.set("date", date);
  const res = await fetch(`${API_BASE}/api/strategy?${query.toString()}`, { signal });
  const body = (await res.json()) as StrategySummary;
  if (!res.ok) {
    throw new Error(body.reason || `请求失败：HTTP ${res.status}`);
  }
  return body;
}

/**
 * 向历史复盘报告提问。
 *
 * 后端默认返回抽取式答案：每个结论后面带 [1] 这样的引用编号，
 * 前端用 citations 里的原文片段做溯源。
 */
export async function askDailyReport(
  question: string,
  signal?: AbortSignal,
  topK = 5,
): Promise<RagAnswer> {
  const res = await fetch(`${API_BASE}/api/rag/query`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, top_k: topK }),
    signal,
  });
  if (!res.ok) {
    let detail = `请求失败：HTTP ${res.status}`;
    try {
      const body = (await res.json()) as { detail?: string; reason?: string };
      detail = body.detail || body.reason || detail;
    } catch {
      // 保留 HTTP 状态，避免错误处理本身再抛一次
    }
    throw new Error(detail);
  }
  return (await res.json()) as RagAnswer;
}

async function readSSEWithIds<T>(
  res: Response,
  onEvent: (event: T & { id?: number }) => void,
): Promise<void> {
  if (!res.ok || !res.body) throw new Error(`请求失败：HTTP ${res.status}`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const messages = buffer.split("\n\n");
    buffer = messages.pop() ?? "";
    for (const message of messages) {
      let eventId: number | undefined;
      const dataLines: string[] = [];
      for (const line of message.split("\n")) {
        if (line.startsWith("id:")) {
          eventId = Number(line.slice(3).trim()) || undefined;
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }
      if (!dataLines.length) continue;
      try {
        onEvent({ ...(JSON.parse(dataLines.join("\n")) as T), id: eventId });
      } catch {
        // 单条坏消息不影响后续事件。
      }
    }
  }
}

export async function createAgentRun(
  message: string,
  mode = "demo",
  signal?: AbortSignal,
): Promise<{ run_id: string; status: string }> {
  const res = await fetch(`${API_BASE}/api/agent/runs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, mode }),
    signal,
  });
  if (!res.ok) throw new Error(`启动失败：HTTP ${res.status}`);
  return (await res.json()) as { run_id: string; status: string };
}

export async function streamAgentRun(
  runId: string,
  after: number,
  onEvent: (event: AgentEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(
    `${API_BASE}/api/agent/runs/${runId}/events?after=${after}`,
    { signal },
  );
  await readSSEWithIds<AgentEvent>(res, onEvent);
}

export async function cancelAgentRun(runId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/api/agent/runs/${runId}/cancel`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(`取消失败：HTTP ${res.status}`);
}

export async function regenerateAgentRun(
  runId: string,
): Promise<{ run_id: string; parent_id: string; status: string }> {
  const res = await fetch(`${API_BASE}/api/agent/runs/${runId}/regenerate`, {
    method: "POST",
  });
  if (!res.ok) throw new Error(`重新生成失败：HTTP ${res.status}`);
  return (await res.json()) as {
    run_id: string;
    parent_id: string;
    status: string;
  };
}
