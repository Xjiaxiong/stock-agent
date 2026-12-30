"""预测账本、次日核验和周/月策略的离线测试。"""

import json

import forecast as fc
import indicators as ind

from helpers import stock


def make_snapshot(
    day: str,
    *,
    index_change: float,
    up_ratio: float,
    avg_change: float,
    limit_up: list | None = None,
) -> dict:
    limit_up = limit_up or [stock("主线股", "AI应用", board=3, seal_time="09:35")]
    return {
        "trade_date": day,
        "indicators": ind.build_indicators(
            day,
            limit_up,
            [],
            [],
            [{"price_change_ratio_pct": pct} for pct in (avg_change, -avg_change)],
            {},
            market_indices=[
                {
                    "thscode": "000001.SH",
                    "price_change_ratio_pct": index_change,
                    "last_price": 100,
                }
            ],
            market_indices_as_of=day,
            concept_catalog=[],
            index_snapshot=[],
            prev_snapshots=[],
        ),
    }


def result_fixture() -> dict:
    return {
        "market_phase": {"stage": "退潮期", "confidence": "高", "reasons": ["跌停增加"]},
        "emotion_summary": "亏钱效应扩散。",
        "hot_sectors": [
            {"name": "AI应用", "strength": "中", "logic": "局部抱团", "sustainability": "看龙头"}
        ],
        "opportunities": [
            {
                "direction": "AI应用分歧后的低吸",
                "logic": "主线仍有梯队",
                "entry_signal": "龙头不炸板",
                "invalidation": "龙头断板",
                "risk": "补跌",
            }
        ],
        "tactics": {
            "position": "1-3成",
            "approach": "防守",
            "do": ["只做确认后的低吸"],
            "avoid": ["追高"],
        },
        "risks": ["高位补跌"],
        "summary": "防守，等待情绪收敛。",
    }


def test_direction_uses_indices_then_breadth():
    strong = make_snapshot("2026-01-05", index_change=1.2, up_ratio=65, avg_change=0.8)
    weak = make_snapshot("2026-01-06", index_change=-1.2, up_ratio=15, avg_change=-2.0)
    flat = make_snapshot("2026-01-07", index_change=0.05, up_ratio=45, avg_change=0.1)

    assert fc.direction_from_indicators(strong["indicators"]) == "偏强"
    assert fc.direction_from_indicators(weak["indicators"]) == "偏弱"
    assert fc.direction_from_indicators(flat["indicators"]) == "震荡"


def test_forecast_always_contains_factors_and_a_testable_thesis():
    snapshot = make_snapshot("2026-01-05", index_change=0.8, up_ratio=60, avg_change=0.5)
    forecast = fc.build_forecast("2026-01-05", result_fixture(), snapshot)

    assert forecast["direction"] in fc.DIRECTIONS
    assert forecast["valid_for"]
    assert forecast["factors"]
    assert forecast["scenarios"]
    assert forecast["sectors"]
    assert forecast["tactics"]["position"] == "1-3成"
    assert any(item["name"] == "消息预期" and item["signal"] == "未提供" for item in forecast["factors"])


def test_message_context_is_marked_as_user_supplied():
    snapshot = make_snapshot("2026-01-05", index_change=-0.8, up_ratio=25, avg_change=-1.0)
    forecast = fc.build_forecast(
        "2026-01-05",
        result_fixture(),
        snapshot,
        message_context="盘后出现产业政策预期",
    )

    message_factor = next(item for item in forecast["factors"] if item["name"] == "消息预期")
    assert message_factor["signal"] == "已提供"
    assert "产业政策" in message_factor["evidence"]
    assert forecast["message_context"] == "盘后出现产业政策预期"


def test_assess_forecast_hits_and_learns_from_direction_miss():
    previous = make_snapshot("2026-01-05", index_change=-0.8, up_ratio=25, avg_change=-1.0)
    actual = make_snapshot("2026-01-06", index_change=-1.5, up_ratio=8, avg_change=-3.0)
    forecast = fc.build_forecast("2026-01-05", result_fixture(), previous)
    hit = fc.assess_forecast(forecast, actual)

    assert hit["direction_hit"] is True
    assert hit["score"] >= 60
    assert hit["actual"]["direction"] == "偏弱"

    forecast["direction"] = "偏强"
    miss = fc.assess_forecast(forecast, actual)
    assert miss["direction_hit"] is False
    assert any("方向预测为偏强" in item for item in miss["lessons"])


def test_period_summary_aggregates_next_day_verification(tmp_path):
    report_dir = tmp_path / "reports"
    snapshot_dir = tmp_path / "snapshots"
    forecast_dir = tmp_path / "forecasts"
    report_dir.mkdir()
    snapshot_dir.mkdir()

    previous = make_snapshot("2026-01-05", index_change=-0.8, up_ratio=25, avg_change=-1.0)
    actual = make_snapshot("2026-01-06", index_change=-1.2, up_ratio=10, avg_change=-2.5)
    payload = {
        "trade_date": "2026-01-05",
        "result": result_fixture(),
        "report": "# x",
    }
    (report_dir / "2026-01-05.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    (snapshot_dir / "2026-01-05.json").write_text(
        json.dumps(previous, ensure_ascii=False), encoding="utf-8"
    )
    (snapshot_dir / "2026-01-06.json").write_text(
        json.dumps(actual, ensure_ascii=False), encoding="utf-8"
    )

    summary = fc.build_period_summary(
        "week",
        "2026-01-06",
        report_dir=report_dir,
        snapshot_dir=snapshot_dir,
        directory=forecast_dir,
    )

    assert summary["sample_count"] == 1
    assert summary["direction_hits"] == 1
    assert summary["direction_accuracy_pct"] == 100.0
    assert summary["guidance"]
    assert "2026-01-05" in fc.render_period_report(summary)
