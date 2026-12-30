"use client";

import { useEffect, useState } from "react";

import ReportView from "@/components/ReportView";
import { fetchStrategy, type StrategySummary } from "@/lib/api";

export default function StrategyPanel({ currentDate }: { currentDate?: string }) {
  const [period, setPeriod] = useState<"week" | "month">("week");
  const [summary, setSummary] = useState<StrategySummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  function selectPeriod(next: "week" | "month") {
    setLoading(true);
    setError("");
    setPeriod(next);
  }

  useEffect(() => {
    const controller = new AbortController();
    fetchStrategy(period, currentDate, controller.signal)
      .then(setSummary)
      .catch((exc) => {
        if ((exc as Error).name !== "AbortError") {
          setError(exc instanceof Error ? exc.message : String(exc));
        }
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [period, currentDate]);

  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-zinc-900">预测校准与周期策略</h2>
          <p className="mt-1 text-sm text-zinc-500">
            把每日预测和次日客观结果对齐，按周/月给出方向、仓位和操作纪律。
          </p>
        </div>
        <div className="flex rounded-lg border border-zinc-200 bg-white p-1">
          {(["week", "month"] as const).map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => selectPeriod(item)}
              className={`rounded-md px-3 py-1.5 text-sm ${period === item ? "bg-zinc-900 text-white" : "text-zinc-600"}`}
            >
              {item === "week" ? "本周" : "本月"}
            </button>
          ))}
        </div>
      </div>

      {loading && <p className="text-sm text-zinc-400">正在汇总预测结果…</p>}
      {error && <p className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {summary && !summary.available && (
        <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-700">
          {summary.reason || "暂时没有可用的策略汇总"}
        </p>
      )}
      {summary?.available && summary.markdown && <ReportView report={summary.markdown} />}
    </section>
  );
}
