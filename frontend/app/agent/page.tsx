"use client";

/**
 * P0-3 Agent Run 演示页。
 *
 * 重点不是聊天样式，而是把运行状态做可见：
 * 停止、手动断开、从最后事件重连、重新生成、工具时间线。
 */

import { useEffect, useRef, useState } from "react";

import {
  cancelAgentRun,
  createAgentRun,
  regenerateAgentRun,
  streamAgentRun,
  type AgentEvent,
} from "@/lib/api";

type RunStatus =
  | "idle"
  | "starting"
  | "running"
  | "reconnecting"
  | "completed"
  | "canceled"
  | "error";

const STATUS_LABEL: Record<RunStatus, string> = {
  idle: "未开始",
  starting: "启动中",
  running: "运行中",
  reconnecting: "等待重连",
  completed: "已完成",
  canceled: "已停止",
  error: "失败",
};

function sleep(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export default function AgentPage() {
  const [message, setMessage] = useState(
    "分析 2026-10-16 的盘面，并找一条历史证据。",
  );
  const [answer, setAnswer] = useState("");
  const [timeline, setTimeline] = useState<AgentEvent[]>([]);
  const [runId, setRunId] = useState("");
  const [status, setStatus] = useState<RunStatus>("idle");
  const [error, setError] = useState("");
  const [autoReconnect, setAutoReconnect] = useState(true);

  const abortRef = useRef<AbortController | null>(null);
  const lastEventIdRef = useRef(0);
  const terminalRef = useRef(false);
  const reconnectAttemptRef = useRef(0);

  useEffect(() => () => abortRef.current?.abort(), []);

  function applyEvent(event: AgentEvent) {
    if (event.id) lastEventIdRef.current = Math.max(lastEventIdRef.current, event.id);

    if (event.type === "assistant_delta") {
      setAnswer((current) => current + event.delta);
    } else if (event.type === "run_completed") {
      terminalRef.current = true;
      if (event.answer) setAnswer(event.answer);
      setStatus("completed");
    } else if (event.type === "run_canceled") {
      terminalRef.current = true;
      if (event.answer) setAnswer(event.answer);
      setStatus("canceled");
    } else if (event.type === "run_error") {
      terminalRef.current = true;
      setError(event.message || "Agent 运行失败");
      setStatus("error");
    } else if (event.type === "run_started") {
      setStatus("running");
    } else if (event.type === "tool_started" || event.type === "tool_finished") {
      setTimeline((current) => [...current.slice(-29), event]);
    }
  }

  async function connect(id: string, after: number) {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setStatus(after > 0 ? "reconnecting" : "running");
    setError("");

    try {
      await streamAgentRun(id, after, applyEvent, controller.signal);
      reconnectAttemptRef.current = 0;
      if (!terminalRef.current) throw new Error("事件流意外结束");
    } catch (err) {
      if ((err as Error).name === "AbortError" || terminalRef.current) return;
      if (autoReconnect && reconnectAttemptRef.current < 5) {
        const attempt = reconnectAttemptRef.current;
        reconnectAttemptRef.current += 1;
        setStatus("reconnecting");
        await sleep(400 * 2 ** attempt);
        await connect(id, lastEventIdRef.current);
        return;
      }
      setError(err instanceof Error ? err.message : String(err));
      setStatus("error");
    }
  }

  async function handleStart(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = message.trim();
    if (!trimmed || status === "running" || status === "starting") return;

    abortRef.current?.abort();
    terminalRef.current = false;
    lastEventIdRef.current = 0;
    reconnectAttemptRef.current = 0;
    setAnswer("");
    setTimeline([]);
    setRunId("");
    setError("");
    setStatus("starting");
    try {
      const created = await createAgentRun(trimmed);
      setRunId(created.run_id);
      await connect(created.run_id, 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setStatus("error");
    }
  }

  async function handleStop() {
    if (!runId) return;
    terminalRef.current = true;
    abortRef.current?.abort();
    try {
      await cancelAgentRun(runId);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
    setStatus("canceled");
  }

  function handleDisconnect() {
    if (!runId || terminalRef.current) return;
    abortRef.current?.abort();
    setStatus("reconnecting");
  }

  async function handleReconnect() {
    if (!runId) return;
    terminalRef.current = false;
    await connect(runId, lastEventIdRef.current);
  }

  async function handleRegenerate() {
    if (!runId) return;
    terminalRef.current = false;
    lastEventIdRef.current = 0;
    reconnectAttemptRef.current = 0;
    setAnswer("");
    setTimeline([]);
    setError("");
    try {
      const next = await regenerateAgentRun(runId);
      setRunId(next.run_id);
      await connect(next.run_id, 0);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setStatus("error");
    }
  }

  const busy = status === "running" || status === "starting" || status === "reconnecting";

  return (
    <main className="mx-auto flex min-h-screen max-w-5xl flex-col gap-6 px-6 py-10">
      <header>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-3xl font-bold tracking-tight text-zinc-900">
              Agent Run Console
            </h1>
            <p className="mt-2 text-zinc-500">
              可停止、断线重连、重新生成；工具调用和执行过程会进入时间线。
            </p>
          </div>
          <span className={`rounded-full px-3 py-1 text-xs ${
            status === "error"
              ? "bg-red-50 text-red-700"
              : status === "completed"
                ? "bg-green-50 text-green-700"
                : "bg-blue-50 text-blue-700"
          }`}>
            {STATUS_LABEL[status]}
          </span>
        </div>
      </header>

      <form onSubmit={handleStart} className="flex flex-col gap-3 rounded-xl border border-zinc-200 bg-white p-5 shadow-sm">
        <textarea
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          rows={3}
          className="w-full resize-none rounded-lg border border-zinc-300 px-4 py-3 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
        />
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="submit"
            disabled={busy}
            className="rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-medium text-white hover:bg-blue-700 disabled:opacity-40"
          >
            {busy ? "运行中…" : "开始运行"}
          </button>
          <button type="button" onClick={handleStop} disabled={!runId || !busy}
            className="rounded-lg border border-zinc-300 px-4 py-2.5 text-sm text-zinc-700 hover:bg-zinc-50 disabled:opacity-40">
            停止
          </button>
          <button type="button" onClick={handleDisconnect} disabled={!runId || !busy}
            className="rounded-lg border border-amber-300 px-4 py-2.5 text-sm text-amber-700 hover:bg-amber-50 disabled:opacity-40">
            模拟断线
          </button>
          <button type="button" onClick={handleReconnect} disabled={!runId || busy}
            className="rounded-lg border border-zinc-300 px-4 py-2.5 text-sm text-zinc-700 hover:bg-zinc-50 disabled:opacity-40">
            重连
          </button>
          <button type="button" onClick={handleRegenerate} disabled={!runId}
            className="rounded-lg border border-zinc-300 px-4 py-2.5 text-sm text-zinc-700 hover:bg-zinc-50 disabled:opacity-40">
            重新生成
          </button>
          <label className="ml-auto flex items-center gap-2 text-xs text-zinc-500">
            <input type="checkbox" checked={autoReconnect}
              onChange={(e) => setAutoReconnect(e.target.checked)} />
            自动重连
          </label>
        </div>
        {runId && <p className="text-xs text-zinc-400">run {runId} · last event id {lastEventIdRef.current}</p>}
      </form>

      {error && <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</div>}

      <div className="grid gap-5 lg:grid-cols-[1fr_300px]">
        <section className="rounded-xl border border-zinc-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-500">Assistant stream</h2>
          <pre className="mt-3 min-h-40 whitespace-pre-wrap break-words text-sm leading-7 text-zinc-800">
            {answer || "等待 run_started 和 assistant_delta…"}
          </pre>
        </section>

        <aside className="rounded-xl border border-zinc-200 bg-zinc-50 p-5">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-zinc-500">Execution timeline</h2>
          {timeline.length === 0 ? (
            <p className="mt-3 text-sm text-zinc-400">工具调用会出现在这里。</p>
          ) : (
            <ol className="mt-3 space-y-3">
              {timeline.map((event, index) => (
                <li key={`${event.id ?? "event"}-${index}`} className="text-xs leading-5 text-zinc-600">
                  <span className="font-mono text-zinc-400">#{event.id ?? "—"}</span>{" "}
                  {event.type === "tool_started" && `开始 ${event.tool}`}
                  {event.type === "tool_finished" && `${event.tool} ${event.ok ? "完成" : "失败"}${event.error_type ? ` · ${event.error_type}` : ""}`}
                </li>
              ))}
            </ol>
          )}
        </aside>
      </div>
    </main>
  );
}
