import type { ForecastAssessment, TomorrowForecast } from "@/lib/api";

function directionClass(direction: string) {
  if (direction === "偏强") return "bg-emerald-50 text-emerald-700 border-emerald-200";
  if (direction === "偏弱") return "bg-rose-50 text-rose-700 border-rose-200";
  return "bg-amber-50 text-amber-700 border-amber-200";
}

export default function ForecastView({
  forecast,
  previous,
}: {
  forecast: TomorrowForecast;
  previous?: ForecastAssessment | null;
}) {
  const probabilities = Object.entries(forecast.probabilities ?? {});
  return (
    <section className="flex flex-col gap-5">
      <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.18em] text-indigo-600">
              Tomorrow · Prediction Ledger
            </p>
            <h2 className="mt-1 text-xl font-bold text-zinc-900">明日应对 · 可核验预测</h2>
          </div>
          <div className={`rounded-full border px-4 py-1.5 text-sm font-semibold ${directionClass(forecast.direction)}`}>
            {forecast.direction} · 置信度{forecast.confidence}
          </div>
        </div>

        <p className="mt-4 text-sm leading-7 text-zinc-700">{forecast.thesis}</p>

        {probabilities.length > 0 && (
          <div className="mt-4 flex flex-wrap gap-2">
            {probabilities.map(([name, value]) => (
              <span key={name} className="rounded-full bg-white px-3 py-1 text-xs text-zinc-600 ring-1 ring-zinc-200">
                {name} <strong className="text-zinc-900">{value}%</strong>
              </span>
            ))}
          </div>
        )}
        <p className="mt-3 text-xs text-zinc-400">
          概率是情景权重，不是经过校准的市场赔率；次日必须用客观指标核验。
        </p>
      </div>

      {previous && (
        <div className={`rounded-xl border p-5 ${previous.direction_hit ? "border-emerald-200 bg-emerald-50/50" : "border-rose-200 bg-rose-50/50"}`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold text-zinc-900">
              上一交易日核验 · {previous.forecast_trade_date} → {previous.actual_trade_date}
            </h3>
            <span className={`text-sm font-semibold ${previous.direction_hit ? "text-emerald-700" : "text-rose-700"}`}>
              {previous.direction_hit ? "方向命中" : "方向偏离"} · {previous.score}/100
            </span>
          </div>
          <p className="mt-2 text-sm text-zinc-600">
            预测 {previous.prediction.direction}，实际 {previous.actual.direction}；板块命中率{" "}
            {previous.sector_hit_rate_pct}%，信号命中 {previous.signal_hits}/2。
          </p>
          {previous.lessons.length > 0 && (
            <ul className="mt-3 space-y-1 text-sm leading-6 text-zinc-600">
              {previous.lessons.map((lesson) => (
                <li key={lesson}>· {lesson}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-zinc-200 bg-white p-5">
          <h3 className="text-sm font-semibold text-zinc-900">观察因子</h3>
          <div className="mt-3 space-y-3">
            {forecast.factors.map((factor) => (
              <div key={`${factor.name}-${factor.signal}`}>
                <p className="text-xs font-medium text-zinc-500">
                  {factor.name} · {factor.signal}
                </p>
                <p className="mt-0.5 text-sm leading-6 text-zinc-700">{factor.evidence}</p>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-zinc-200 bg-white p-5">
          <h3 className="text-sm font-semibold text-zinc-900">情景与触发条件</h3>
          <div className="mt-3 space-y-4">
            {forecast.scenarios.map((scenario) => (
              <div key={scenario.name}>
                <p className="text-sm font-medium text-zinc-800">
                  {scenario.name} · {scenario.probability}%
                </p>
                <p className="mt-1 text-xs leading-5 text-zinc-500">触发：{scenario.trigger}</p>
                <p className="text-xs leading-5 text-zinc-500">应对：{scenario.response}</p>
              </div>
            ))}
          </div>
        </div>
      </div>

      {forecast.sectors.length > 0 && (
        <div className="rounded-xl border border-zinc-200 bg-white p-5">
          <h3 className="text-sm font-semibold text-zinc-900">板块预测</h3>
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            {forecast.sectors.map((sector) => (
              <div key={sector.name} className="rounded-lg bg-zinc-50 p-3">
                <p className="text-sm font-medium text-zinc-800">
                  {sector.name} · {sector.stance}
                </p>
                <p className="mt-1 text-xs leading-5 text-zinc-600">{sector.logic}</p>
                <p className="mt-1 text-xs text-zinc-400">失效：{sector.invalidation}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="rounded-xl border border-zinc-200 bg-white p-5">
        <h3 className="text-sm font-semibold text-zinc-900">执行计划</h3>
        <p className="mt-2 text-sm text-zinc-700">
          仓位：{forecast.tactics.position || "—"} · 手法：{forecast.tactics.approach || "—"}
        </p>
        <div className="mt-3 grid gap-3 md:grid-cols-2">
          <ul className="space-y-1 text-sm leading-6 text-zinc-600">
            {forecast.tactics.do.map((item) => <li key={item}>✅ {item}</li>)}
          </ul>
          <ul className="space-y-1 text-sm leading-6 text-zinc-600">
            {forecast.tactics.avoid.map((item) => <li key={item}>⚠️ {item}</li>)}
          </ul>
        </div>
      </div>
    </section>
  );
}
