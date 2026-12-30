"""可核验的每日预测账本与周/月策略汇总。

预测不是一段无法验证的“明日会涨”：每天把方向、情景、板块、触发条件和
操作计划写成结构化 JSON。下一交易日拿到客观快照后，用同一套指标判定实际
方向、板块命中和操作是否一致，结果再回流到下一次复盘提示词。

这一层不调用 LLM，所有评估都可以离线复算。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
from datetime import date, datetime, timedelta
from pathlib import Path

_HERE = Path(__file__).resolve().parent
FORECAST_DIR = Path(os.environ.get("FORECAST_DIR", _HERE / "forecasts"))
REPORT_DIR = Path(os.environ.get("DAILY_REPORT_DIR", _HERE / "reports"))
SNAPSHOT_DIR = Path(os.environ.get("MARKET_DATA_DIR", _HERE / "snapshots"))

DIRECTIONS = ("偏强", "震荡", "偏弱")
DIRECTION_ORDER = {"偏强": 0, "震荡": 1, "偏弱": 2}


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _num(value) -> float | None:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _pct(value) -> str:
    number = _num(value)
    return "—" if number is None else f"{number:g}%"


def _signed(value, unit: str = "") -> str:
    number = _num(value)
    return "—" if number is None else f"{number:+g}{unit}"


def _norm(text: str) -> str:
    return re.sub(r"[\s\-_/、，,+＋|｜()（）:：·]", "", str(text or "")).lower()


def _load_json(path: Path) -> dict:
    try:
        with path.open(encoding="utf-8") as handle:
            value = json.load(handle)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=1)


def forecast_path(trade_date: str, directory: Path | str = FORECAST_DIR) -> Path:
    return Path(directory) / f"{trade_date}.json"


def assessment_path(trade_date: str, directory: Path | str = FORECAST_DIR) -> Path:
    return Path(directory) / f"{trade_date}.assessment.json"


def save_forecast(trade_date: str, forecast: dict, directory: Path | str = FORECAST_DIR) -> Path:
    path = forecast_path(trade_date, directory)
    _write_json(path, forecast)
    return path


def load_forecast(trade_date: str, directory: Path | str = FORECAST_DIR) -> dict | None:
    value = _load_json(forecast_path(trade_date, directory))
    return value or None


def _report_dates(report_dir: Path | str = REPORT_DIR) -> list[str]:
    root = Path(report_dir)
    if not root.exists():
        return []
    return sorted(
        path.stem
        for path in root.glob("*.json")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.stem)
    )


def _snapshot_dates(snapshot_dir: Path | str = SNAPSHOT_DIR) -> list[str]:
    root = Path(snapshot_dir)
    if not root.exists():
        return []
    return sorted(
        path.stem
        for path in root.glob("*.json")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.stem)
    )


def next_known_trade_date(
    trade_date: str,
    snapshot_dir: Path | str = SNAPSHOT_DIR,
) -> str | None:
    """返回本地已有快照里的下一个交易日；没有则留空，第二天再核验。"""
    candidates = [day for day in _snapshot_dates(snapshot_dir) if day > trade_date]
    return candidates[0] if candidates else None


def direction_from_stage(stage: str | None) -> str:
    stage = stage or ""
    if stage in ("主升期", "修复期"):
        return "偏强"
    if stage in ("退潮期", "冰点期"):
        return "偏弱"
    return "震荡"


def direction_from_indicators(indicators: dict) -> str:
    """用客观数据判定方向，不读取次日 LLM 的主观阶段。"""
    breadth = indicators.get("breadth") or {}
    avg = _num(breadth.get("avg_change_pct"))
    up = _num(breadth.get("up_ratio_pct"))
    index_block = indicators.get("market_indices") or {}
    indices = [] if index_block.get("is_stale") else (index_block.get("items") or [])
    changes = [value for row in indices if (value := _num(row.get("change_pct"))) is not None]
    index_avg = statistics.median(changes) if changes else None

    if index_avg is not None:
        if index_avg >= 0.45 and (up is None or up >= 45):
            return "偏强"
        if index_avg <= -0.45:
            return "偏弱"
    if avg is None:
        if up is not None and up >= 55:
            return "偏强"
        if up is not None and up <= 35:
            return "偏弱"
        return "震荡"
    if avg >= 0.5 and (up is None or up >= 50):
        return "偏强"
    if avg <= -0.5 or (up is not None and up <= 35):
        return "偏弱"
    return "震荡"


def _market_index_text(indicators: dict) -> str:
    block = indicators.get("market_indices") or {}
    items = block.get("items") or []
    if block.get("is_stale"):
        return ""
    return "；".join(
        f"{item.get('name')} {_pct(item.get('change_pct'))}"
        for item in items
        if item.get("name")
    )


def build_factors(snapshot: dict, message_context: str = "") -> list[dict]:
    indicators = snapshot.get("indicators") or {}
    emotion = indicators.get("emotion") or {}
    breadth = indicators.get("breadth") or {}
    yesterday = indicators.get("yesterday_effect") or {}
    indices = indicators.get("market_indices") or {}
    comparison = indicators.get("prev_day_comparison") or {}
    hot = indicators.get("hot_sectors") or []
    index_text = _market_index_text(indicators)

    return [
        {
            "name": "大盘与指数",
            "signal": direction_from_indicators(indicators),
            "evidence": (
                f"{index_text}；上涨占比 {_pct(breadth.get('up_ratio_pct'))}，"
                f"平均涨跌 {_pct(breadth.get('avg_change_pct'))}"
                if index_text
                else f"上涨占比 {_pct(breadth.get('up_ratio_pct'))}，"
                f"平均涨跌 {_pct(breadth.get('avg_change_pct'))}"
            ),
        },
        {
            "name": "情绪与高度",
            "signal": "分化",
            "evidence": (
                f"涨停 {emotion.get('limit_up_count', '—')} 家，"
                f"封板率 {_pct(emotion.get('seal_rate_pct'))}，"
                f"最高 {emotion.get('max_consecutive_board', '—')} 板"
            ),
        },
        {
            "name": "亏钱效应",
            "signal": "风险",
            "evidence": (
                f"跌停 {emotion.get('limit_down_count', '—')} 家，炸板 {emotion.get('limit_break_count', '—')} 家，"
                f"昨日涨停仍涨停 {yesterday.get('still_limit_up_count', '—')}/"
                f"{yesterday.get('prev_limit_up_count', '—')}"
            ),
        },
        {
            "name": "板块结构",
            "signal": "有主线" if hot else "无明确主线",
            "evidence": "、".join(
                f"{row.get('tag')}({row.get('stocks_count')}只)" for row in hot[:5]
            )
            or "没有可用的涨停聚类板块",
        },
        {
            "name": "历史环比",
            "signal": "观察",
            "evidence": (
                f"较 {comparison.get('prev_trade_date')}："
                f"涨停 {_signed(comparison.get('limit_up_count_delta'), ' 家')}，"
                f"封板率 {_signed(comparison.get('seal_rate_delta_pct'), ' pct')}"
                if comparison.get("prev_trade_date")
                else "当前没有上一交易日快照，无法做环比"
            ),
        },
        {
            "name": "消息预期",
            "signal": "已提供" if message_context.strip() else "未提供",
            "evidence": message_context.strip()
            or "未提供可核验的消息面输入；不将新闻、政策和传闻当作既成事实。",
        },
    ]


def _probability_map(direction: str, confidence: str) -> dict:
    """给基准情景一个可比较的初始权重，不代表市场真实概率。"""
    strength = {"高": (62, 23, 15), "中": (52, 30, 18), "低": (42, 35, 23)}.get(
        confidence, (52, 30, 18)
    )
    if direction == "偏强":
        values = {"偏强": strength[0], "震荡": strength[1], "偏弱": strength[2]}
    elif direction == "偏弱":
        values = {"偏强": strength[2], "震荡": strength[1], "偏弱": strength[0]}
    else:
        values = {"偏强": 28, "震荡": 44, "偏弱": 28}
    total = sum(values.values())
    return {key: round(value * 100 / total, 1) for key, value in values.items()}


def _normalize_probability_map(values, direction: str, confidence: str) -> dict:
    if not isinstance(values, dict):
        return _probability_map(direction, confidence)
    clean = {
        key: max(0.0, _num(values.get(key)) or 0.0)
        for key in DIRECTIONS
    }
    total = sum(clean.values())
    if total <= 0:
        return _probability_map(direction, confidence)
    return {key: round(value * 100 / total, 1) for key, value in clean.items()}


def _sector_calls(result: dict) -> list[dict]:
    calls = []
    for item in (result.get("hot_sectors") or [])[:5]:
        calls.append(
            {
                "name": str(item.get("name") or ""),
                "stance": str(item.get("strength") or "观察"),
                "logic": str(item.get("logic") or item.get("sustainability") or ""),
                "invalidation": str(item.get("invalidation") or "板块涨停家数明显收缩"),
            }
        )
    for item in (result.get("opportunities") or [])[:3]:
        direction = str(item.get("direction") or "")
        if not direction:
            continue
        name = re.split(r"[（(/]", direction, maxsplit=1)[0].strip()
        if not name or any(existing["name"] == name for existing in calls):
            continue
        calls.append(
            {
                "name": name,
                "stance": "观察",
                "logic": str(item.get("logic") or ""),
                "invalidation": str(item.get("invalidations") or item.get("invalidation") or ""),
            }
        )
    return calls[:6]


def _sector_calls_from_snapshot(snapshot: dict) -> list[dict]:
    rows = (snapshot.get("indicators") or {}).get("hot_sectors") or []
    return [
        {
            "name": str(row.get("tag") or ""),
            "stance": "观察",
            "logic": f"涨停原因聚类 {row.get('stocks_count', 0)} 只，最高 {row.get('max_board', 0)} 板",
            "invalidation": "板块涨停家数和高度同时收缩",
        }
        for row in rows[:6]
        if row.get("tag")
    ]


def _build_scenarios(
    direction: str,
    probabilities: dict,
    result: dict,
    message_context: str,
) -> list[dict]:
    opportunities = result.get("opportunities") or []
    triggers = [
        str(item.get("entry_signal") or "")
        for item in opportunities
        if item.get("entry_signal")
    ]
    invalidations = [
        str(item.get("invalidation") or "")
        for item in opportunities
        if item.get("invalidation")
    ]
    scenario = {
        "name": f"基准情景：{direction}",
        "probability": probabilities.get(direction, 50),
        "trigger": triggers[0] if triggers else "观察开盘后的成交额、涨跌家数和主线承接",
        "market": str(result.get("summary") or ""),
        "response": "按仓位计划执行；只有触发条件成立才加仓，失效条件出现则降仓。",
    }
    if message_context.strip():
        scenario["message_context"] = message_context.strip()
    alternate = "偏弱" if direction != "偏弱" else "偏强"
    scenario_2 = {
        "name": f"反向情景：{alternate}",
        "probability": probabilities.get(alternate, 20),
        "trigger": invalidations[0] if invalidations else "主线龙头断板、跌停扩散或成交额明显萎缩",
        "market": "出现与基准判断相反的价格、广度和情绪信号。",
        "response": "降低预测置信度，优先控制回撤，等待下一次确认。",
    }
    return [scenario, scenario_2]


def build_forecast(
    trade_date: str,
    result: dict,
    snapshot: dict,
    *,
    message_context: str = "",
    feedback: list[str] | None = None,
    directory: Path | str = FORECAST_DIR,
) -> dict:
    """把一次复盘结果变成可核验的次日预测。

    LLM 可以提供 `tomorrow_forecast` 字段；即使没有，也会根据阶段、情绪、
    广度和板块生成确定性基线，保证报告始终有预测内容。
    """
    indicators = snapshot.get("indicators") or {}
    phase = result.get("market_phase") or {}
    fallback_direction = direction_from_stage(phase.get("stage"))
    objective_direction = direction_from_indicators(indicators)
    raw_forecast = result.get("tomorrow_forecast") or result.get("forecast") or {}
    direction = raw_forecast.get("direction") or fallback_direction
    if direction not in DIRECTIONS:
        direction = objective_direction
    confidence = str(raw_forecast.get("confidence") or phase.get("confidence") or "中")
    probabilities = _normalize_probability_map(
        raw_forecast.get("probabilities"), direction, confidence
    )
    raw_scenarios = raw_forecast.get("scenarios")
    scenarios = (
        [item for item in raw_scenarios if isinstance(item, dict) and item.get("name")]
        if isinstance(raw_scenarios, list)
        else []
    ) or _build_scenarios(direction, probabilities, result, message_context)
    tactics = result.get("tactics") or {}
    expectations = raw_forecast.get("expectations") or {}
    if not isinstance(expectations, dict):
        expectations = {}
    expectations.setdefault("direction", direction)

    raw_sectors = raw_forecast.get("sectors")
    sectors = (
        [item for item in raw_sectors if isinstance(item, dict) and item.get("name")]
        if isinstance(raw_sectors, list)
        else []
    ) or _sector_calls(result) or _sector_calls_from_snapshot(snapshot)

    forecast = {
        "version": 1,
        "trade_date": trade_date,
        "valid_for": next_known_trade_date(trade_date, SNAPSHOT_DIR) or "next_trading_day",
        "created_at": _now_iso(),
        "direction": direction,
        "objective_direction": objective_direction,
        "confidence": confidence,
        "probabilities": probabilities,
        "thesis": str(raw_forecast.get("thesis") or result.get("summary") or ""),
        "factors": build_factors(snapshot, message_context),
        "scenarios": scenarios[:3],
        "expectations": expectations,
        "sectors": sectors,
        "tactics": {
            "position": str(tactics.get("position") or ""),
            "approach": str(tactics.get("approach") or ""),
            "do": [str(x) for x in (tactics.get("do") or [])[:5]],
            "avoid": [str(x) for x in (tactics.get("avoid") or [])[:5]],
        },
        "message_context": message_context.strip(),
        "feedback_used": list(feedback or []),
        "source": "LLM + objective indicators; probabilities are scenario weights, not calibrated market odds",
    }
    if raw_forecast.get("valid_for"):
        forecast["valid_for"] = raw_forecast["valid_for"]
    return forecast


def _actual_outcome(snapshot: dict, report: dict | None = None) -> dict:
    indicators = snapshot.get("indicators") or {}
    emotion = indicators.get("emotion") or {}
    breadth = indicators.get("breadth") or {}
    return {
        "trade_date": snapshot.get("trade_date"),
        "direction": direction_from_indicators(indicators),
        "breadth": breadth,
        "emotion": {
            "limit_up_count": emotion.get("limit_up_count"),
            "limit_down_count": emotion.get("limit_down_count"),
            "seal_rate_pct": emotion.get("seal_rate_pct"),
            "max_consecutive_board": emotion.get("max_consecutive_board"),
        },
        "market_indices": (indicators.get("market_indices") or {}).get("items") or [],
        "hot_sectors": [row.get("tag") for row in (indicators.get("hot_sectors") or []) if row.get("tag")],
        "stage": ((report or {}).get("result") or {}).get("market_phase", {}).get("stage"),
    }


def _sector_hit(predicted: list[dict], actual_names: list[str]) -> tuple[int, int, list[str]]:
    predicted_names = [_norm(item.get("name")) for item in predicted if item.get("name")]
    actual_norm = [_norm(name) for name in actual_names if name]
    hits = []
    for original, name in zip((item.get("name") for item in predicted), predicted_names):
        if name and any(name in actual or actual in name for actual in actual_norm):
            hits.append(str(original))
    total = len(predicted_names)
    return len(hits), total, hits


def assess_forecast(
    forecast: dict,
    actual_snapshot: dict,
    *,
    actual_report: dict | None = None,
) -> dict:
    """按次日客观快照核验一条预测，返回可落盘的评估结果。"""
    actual = _actual_outcome(actual_snapshot, actual_report)
    direction = forecast.get("direction") or "震荡"
    direction_hit = direction == actual["direction"]
    sector_hits, sector_total, hit_names = _sector_hit(
        forecast.get("sectors") or [], actual["hot_sectors"]
    )
    sector_rate = round(sector_hits / sector_total * 100, 2) if sector_total else 0.0

    breadth = actual.get("breadth") or {}
    up = _num(breadth.get("up_ratio_pct"))
    avg = _num(breadth.get("avg_change_pct"))
    if direction == "偏强":
        signal_hits = int(up is not None and up >= 50) + int(avg is not None and avg >= 0)
    elif direction == "偏弱":
        signal_hits = int(up is not None and up <= 35) + int(avg is not None and avg <= -0.5)
    else:
        signal_hits = int(up is not None and 35 < up < 60) + int(avg is not None and abs(avg) < 1.2)

    score = (60 if direction_hit else 0) + round(sector_rate * 0.25, 2) + signal_hits * 7.5
    score = round(min(100.0, score), 2)
    lessons = []
    if not direction_hit:
        lessons.append(
            f"方向预测为{direction}，实际为{actual['direction']}；"
            f"需要重新检查指数、广度与亏钱效应权重。"
        )
    if forecast.get("confidence") == "高" and not direction_hit:
        lessons.append("高置信度方向判断失败，后续降低单日方向置信度并增加确认条件。")
    if sector_total and sector_rate < 50:
        lessons.append("板块判断命中率不足 50%，减少无梯队或只有首板的方向。")
    elif hit_names:
        lessons.append(f"板块延续判断命中：{'、'.join(hit_names[:3])}。")
    if not lessons:
        lessons.append("方向、情绪和主线判断基本一致，保留当前权重并继续观察次日持续性。")

    return {
        "forecast_trade_date": forecast.get("trade_date"),
        "actual_trade_date": actual["trade_date"],
        "prediction": {
            "direction": direction,
            "confidence": forecast.get("confidence"),
            "sectors": [item.get("name") for item in (forecast.get("sectors") or [])],
            "tactics": forecast.get("tactics") or {},
        },
        "actual": actual,
        "direction_hit": direction_hit,
        "sector_hit_rate_pct": sector_rate,
        "sector_hits": hit_names,
        "signal_hits": signal_hits,
        "score": score,
        "lessons": lessons,
        "created_at": _now_iso(),
    }


def _report_payload(trade_date: str, report_dir: Path | str = REPORT_DIR) -> dict:
    return _load_json(Path(report_dir) / f"{trade_date}.json")


def _snapshot_payload(trade_date: str, snapshot_dir: Path | str = SNAPSHOT_DIR) -> dict:
    return _load_json(Path(snapshot_dir) / f"{trade_date}.json")


def ensure_forecast(
    trade_date: str,
    *,
    report_dir: Path | str = REPORT_DIR,
    snapshot_dir: Path | str = SNAPSHOT_DIR,
    directory: Path | str = FORECAST_DIR,
) -> dict | None:
    saved = load_forecast(trade_date, directory)
    if saved:
        return saved
    report = _report_payload(trade_date, report_dir)
    snapshot = _snapshot_payload(trade_date, snapshot_dir)
    if not report or not snapshot or not report.get("result"):
        return None
    forecast = build_forecast(
        trade_date,
        report["result"],
        snapshot,
        feedback=[],
        directory=directory,
    )
    # 旧报告没有 forecast 字段时，这是按阶段回填的“诊断用预测”，
    # 不应被误认为当时真的写下了这条预测。
    forecast["derived_from_report"] = True
    forecast["source"] = forecast["source"] + "; derived from legacy report"
    return forecast


def assess_due(
    target_date: str,
    actual_snapshot: dict,
    *,
    report_dir: Path | str = REPORT_DIR,
    snapshot_dir: Path | str = SNAPSHOT_DIR,
    directory: Path | str = FORECAST_DIR,
    persist: bool = True,
) -> list[dict]:
    """核验目标日之前最近一条尚未评估的预测。"""
    dates = [day for day in _report_dates(report_dir) if day < target_date]
    if not dates:
        return []
    previous = dates[-1]
    forecast = ensure_forecast(
        previous,
        report_dir=report_dir,
        snapshot_dir=snapshot_dir,
        directory=directory,
    )
    if not forecast:
        return []
    already = _load_json(assessment_path(previous, directory))
    if already:
        return [already]
    actual_report = _report_payload(target_date, report_dir)
    assessment = assess_forecast(forecast, actual_snapshot, actual_report=actual_report)
    assessment["forecast_trade_date"] = previous
    if persist:
        try:
            save_forecast(previous, forecast, directory)
            _write_json(assessment_path(previous, directory), assessment)
        except OSError:
            pass
    return [assessment]


def _period_bounds(period: str, as_of: str) -> tuple[str, str, str]:
    current = date.fromisoformat(as_of)
    if period == "month":
        start = current.replace(day=1)
        next_month = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        end = next_month - timedelta(days=1)
        return start.isoformat(), end.isoformat(), f"{current.year}年{current.month}月"
    start = current - timedelta(days=current.weekday())
    end = start + timedelta(days=6)
    return start.isoformat(), end.isoformat(), f"{start.isoformat()} ~ {end.isoformat()}"


def sync_assessments(
    *,
    report_dir: Path | str = REPORT_DIR,
    snapshot_dir: Path | str = SNAPSHOT_DIR,
    directory: Path | str = FORECAST_DIR,
    persist: bool = False,
) -> list[dict]:
    """补齐本地能核验的历史预测，供周报/月报聚合。"""
    reports = _report_dates(report_dir)
    snapshots = _snapshot_dates(snapshot_dir)
    out = []
    for index, day in enumerate(reports):
        next_days = [item for item in snapshots if item > day]
        if not next_days:
            continue
        actual_day = next_days[0]
        forecast = ensure_forecast(
            day,
            report_dir=report_dir,
            snapshot_dir=snapshot_dir,
            directory=directory,
        )
        if not forecast:
            continue
        actual = _snapshot_payload(actual_day, snapshot_dir)
        if not actual:
            continue
        existing = _load_json(assessment_path(day, directory))
        assessment = existing or assess_forecast(
            forecast,
            actual,
            actual_report=_report_payload(actual_day, report_dir),
        )
        assessment["forecast_source"] = (
            "legacy_report" if forecast.get("derived_from_report") else "saved_forecast"
        )
        assessment["forecast_trade_date"] = day
        assessment["actual_trade_date"] = actual_day
        out.append(assessment)
        if persist:
            try:
                save_forecast(day, forecast, directory)
                _write_json(assessment_path(day, directory), assessment)
            except OSError:
                pass
    return out


def recent_lessons(
    before_date: str,
    *,
    report_dir: Path | str = REPORT_DIR,
    snapshot_dir: Path | str = SNAPSHOT_DIR,
    directory: Path | str = FORECAST_DIR,
    limit: int = 5,
) -> list[str]:
    rows = [
        row
        for row in sync_assessments(
            report_dir=report_dir,
            snapshot_dir=snapshot_dir,
            directory=directory,
            persist=False,
        )
        if row.get("forecast_trade_date") and row["forecast_trade_date"] < before_date
    ]
    lessons = []
    for row in rows[-limit:]:
        lessons.extend(row.get("lessons") or [])
    return lessons[-limit:]


def build_period_summary(
    period: str = "week",
    as_of: str | None = None,
    *,
    report_dir: Path | str = REPORT_DIR,
    snapshot_dir: Path | str = SNAPSHOT_DIR,
    directory: Path | str = FORECAST_DIR,
) -> dict:
    snapshot_dates = _snapshot_dates(snapshot_dir)
    as_of = as_of or (snapshot_dates[-1] if snapshot_dates else date.today().isoformat())
    start, end, label = _period_bounds(period, as_of)
    rows = [
        row
        for row in sync_assessments(
            report_dir=report_dir,
            snapshot_dir=snapshot_dir,
            directory=directory,
        )
        if start <= (row.get("forecast_trade_date") or "") <= end
    ]
    count = len(rows)
    direction_hits = sum(1 for row in rows if row.get("direction_hit"))
    avg_score = round(sum(float(row.get("score") or 0) for row in rows) / count, 2) if count else None
    sector_rates = [
        float(row.get("sector_hit_rate_pct") or 0)
        for row in rows
        if row.get("sector_hit_rate_pct") is not None
    ]
    sector_hit_rate = round(sum(sector_rates) / len(sector_rates), 2) if sector_rates else None
    legacy_count = sum(1 for row in rows if row.get("forecast_source") == "legacy_report")
    direction_counts: dict[str, int] = {}
    actual_counts: dict[str, int] = {}
    for row in rows:
        pred = (row.get("prediction") or {}).get("direction") or "未知"
        actual = (row.get("actual") or {}).get("direction") or "未知"
        direction_counts[pred] = direction_counts.get(pred, 0) + 1
        actual_counts[actual] = actual_counts.get(actual, 0) + 1

    wrong = [row for row in rows if not row.get("direction_hit")]
    lessons = []
    for row in wrong[-3:]:
        lessons.extend(row.get("lessons") or [])
    latest_actual = (rows[-1].get("actual") or {}) if rows else {}
    latest_direction = latest_actual.get("direction") or "震荡"
    accuracy = round(direction_hits / count * 100, 2) if count else None
    if latest_direction == "偏弱" or (accuracy is not None and accuracy < 50):
        stance, position = "防守优先", "0-3 成"
    elif latest_direction == "偏强" and (accuracy is None or accuracy >= 55):
        stance, position = "进攻但等确认", "3-5 成"
    else:
        stance, position = "均衡轮动", "2-4 成"

    latest_forecast_rows = [row for row in rows if row.get("forecast_trade_date")]
    focus = []
    for row in latest_forecast_rows[-2:]:
        for name in (row.get("prediction") or {}).get("sectors") or []:
            if name and name not in focus:
                focus.append(name)
    guidance = [
        f"战略姿态：{stance}；仓位参考 {position}，以次日确认信号而非预测本身作为加仓依据。",
        f"优先级：{('、'.join(focus[:3]) if focus else '等待新的主线梯队')}；没有涨停扩散就不追高。",
        "执行纪律：预测只决定观察顺序，不替代开盘后的成交额、封板率、跌停扩散和龙头承接确认。",
        "模型校准：方向错误优先降级高置信度判断，板块命中低于 50% 时减少无梯队题材的权重。",
    ]
    return {
        "period": period,
        "label": label,
        "start": start,
        "end": end,
        "sample_count": count,
        "direction_hits": direction_hits,
        "direction_accuracy_pct": accuracy,
        "avg_score": avg_score,
        "sector_hit_rate_pct": sector_hit_rate,
        "legacy_replay_count": legacy_count,
        "direction_counts": direction_counts,
        "actual_counts": actual_counts,
        "lessons": lessons[-5:],
        "guidance": guidance,
        "note": (
            f"其中 {legacy_count} 条为旧报告按市场阶段回填的诊断预测，"
            "不是当时写入的正式预测；正式上线后应只统计 saved_forecast。"
            if legacy_count
            else "全部样本来自正式写入的预测账本。"
        ),
        "assessments": rows,
    }


def render_period_report(summary: dict) -> str:
    label = summary.get("label") or ""
    lines = [
        f"# {summary.get('period') == 'month' and '月度策略' or '周度策略'} · {label}",
        "",
        "## 预测成绩",
        "",
        f"- 已核验样本：{summary.get('sample_count', 0)} 条",
        f"- 方向命中率：{summary.get('direction_accuracy_pct') or '—'}%",
        f"- 平均核验分：{summary.get('avg_score') or '—'}",
        f"- 板块命中率：{summary.get('sector_hit_rate_pct') or '—'}%",
        f"- 数据说明：{summary.get('note') or '—'}",
        "",
        "## 指导战略",
        "",
    ]
    lines.extend(f"- {item}" for item in summary.get("guidance") or [])
    lines += ["", "## 校准教训", ""]
    if summary.get("lessons"):
        lines.extend(f"- {item}" for item in summary["lessons"])
    else:
        lines.append("- 当前周期还没有可核验的失败样本。")
    lines += ["", "## 逐日核验", ""]
    if summary.get("assessments"):
        lines += ["| 预测日 | 实际日 | 预测 | 实际 | 分数 | 板块命中率 |", "| --- | --- | --- | --- | ---: | ---: |"]
        for row in summary["assessments"]:
            prediction = row.get("prediction") or {}
            actual = row.get("actual") or {}
            lines.append(
                f"| {row.get('forecast_trade_date')} | {row.get('actual_trade_date')} | "
                f"{prediction.get('direction') or '—'} | {actual.get('direction') or '—'} | "
                f"{row.get('score') or '—'} | {row.get('sector_hit_rate_pct') or '—'}% |"
            )
    else:
        lines.append("- 暂无已完成核验的预测。")
    lines += [
        "",
        "---",
        "",
        "> 预测分和命中率来自本地快照的确定性规则，不等同于真实交易收益或投资建议。",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="预测核验与周/月策略")
    parser.add_argument("--period", choices=("week", "month"), default="week")
    parser.add_argument("--date", default=None, help="统计日期，默认最新快照日")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--persist", action="store_true", help="把预测和核验结果写入 forecasts/")
    parser.add_argument("--sync", action="store_true", help="只补齐并输出预测核验")
    args = parser.parse_args()
    if args.sync:
        rows = sync_assessments(persist=True)
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=1))
        else:
            print(f"已核验 {len(rows)} 条预测")
            for row in rows[-5:]:
                print(
                    f"- {row.get('forecast_trade_date')} → {row.get('actual_trade_date')}: "
                    f"{'命中' if row.get('direction_hit') else '偏离'} / "
                    f"{row.get('score')} 分"
                )
        return
    summary = build_period_summary(args.period, args.date)
    if args.persist:
        for row in summary["assessments"]:
            day = row.get("forecast_trade_date")
            if day:
                _write_json(assessment_path(day), row)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        print(render_period_report(summary))


if __name__ == "__main__":
    main()
