"use client";

/**
 * 复盘报告追问。
 *
 * 这里刻意不渲染 Markdown：答案是由后端从原文抽取的短句，
 * 引用面板直接展示原句、交易日、章节和字符区间，方便核对。
 */

import { useState } from "react";

import { askDailyReport, type RagAnswer, type RagCitation } from "@/lib/api";

export default function RagFollowUp({ currentDate }: { currentDate?: string }) {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<RagAnswer | null>(null);
  const [selected, setSelected] = useState<RagCitation | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = question.trim();
    if (!trimmed || loading) return;

    setLoading(true);
    setError("");
    setAnswer(null);
    setSelected(null);
    try {
      setAnswer(await askDailyReport(trimmed));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  function locate(citation: RagCitation) {
    setSelected(citation);
    if (citation.trade_date !== currentDate) return;

    // 当前报告的章节标题没有稳定 id，但标题文字就是 section，
    // 这里用文字匹配做一个轻量的定位；跨日期引用只在下方展示原文。
    const heading = Array.from(document.querySelectorAll("h2")).find((node) =>
      node.textContent?.includes(citation.section),
    );
    heading?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  return (
    <section className="rounded-xl border border-blue-100 bg-blue-50/40 p-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold text-zinc-900">追问历史复盘</h2>
          <p className="mt-1 text-sm text-zinc-500">
            只基于已保存的复盘报告回答；每个结论都带引用，可展开原文核对。
          </p>
        </div>
        <span className="rounded-full bg-white px-3 py-1 text-xs text-blue-700 shadow-sm">
          RAG · 引用溯源
        </span>
      </div>

      <form onSubmit={handleSubmit} className="mt-4 flex flex-col gap-2 sm:flex-row">
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="例如：2026-10-16 为什么判断为分化期？"
          className="min-w-0 flex-1 rounded-lg border border-zinc-300 bg-white px-4 py-2.5 text-sm outline-none focus:border-blue-500 focus:ring-2 focus:ring-blue-100"
        />
        <button
          type="submit"
          disabled={loading || !question.trim()}
          className="rounded-lg bg-blue-600 px-5 py-2.5 text-sm font-medium text-white transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {loading ? "检索中…" : "追问"}
        </button>
      </form>

      {error && (
        <p className="mt-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
          追问失败：{error}
        </p>
      )}

      {answer && (
        <div className="mt-5 space-y-4">
          <div className="rounded-lg border border-zinc-200 bg-white p-4">
            <p className="leading-7 text-zinc-800">{answer.answer}</p>
            {!answer.answerable && (
              <p className="mt-2 text-xs text-amber-700">
                这次没有给出结论：检索到的片段不足以支撑回答。
              </p>
            )}
          </div>

          {answer.citations.length > 0 && (
            <div>
              <p className="mb-2 text-xs font-medium uppercase tracking-wide text-zinc-500">
                引用来源（点击查看原文）
              </p>
              <div className="flex flex-wrap gap-2">
                {answer.citations.map((citation) => (
                  <button
                    key={citation.chunk_id}
                    type="button"
                    onClick={() => locate(citation)}
                    className={`rounded-full border px-3 py-1.5 text-xs transition ${
                      selected?.chunk_id === citation.chunk_id
                        ? "border-blue-500 bg-blue-600 text-white"
                        : "border-blue-200 bg-white text-blue-700 hover:border-blue-400"
                    }`}
                  >
                    [{citation.id}] {citation.trade_date} · {citation.section}
                  </button>
                ))}
              </div>
            </div>
          )}

          {selected && (
            <blockquote className="rounded-lg border-l-4 border-blue-400 bg-white p-4 text-sm leading-7 text-zinc-700">
              <p className="whitespace-pre-wrap">{selected.quote}</p>
              <p className="mt-3 text-xs text-zinc-400">
                来源：{selected.source_path} · 字符 {selected.char_start}–{selected.char_end}
                {selected.trade_date !== currentDate &&
                  "（这份引用来自历史报告，不在当前页面正文中）"}
              </p>
            </blockquote>
          )}
        </div>
      )}
    </section>
  );
}
