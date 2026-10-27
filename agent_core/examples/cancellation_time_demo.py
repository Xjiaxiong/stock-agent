"""Exercises: user cancellation and total time budget.

Run from the repository root:
    .venv/bin/python -m agent_core.examples.cancellation_time_demo
"""

import time

from agent_core.llm import ScriptedModel
from agent_core.loop import AgentLoop
from agent_core.registry import ToolRegistry, ToolSpec
from agent_core.types import AssistantMessage, ToolCall


def make_registry(delay: float = 0.0) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="lookup",
            description="读取一个交易日",
            parameters={
                "type": "object",
                "properties": {"date": {"type": "string"}},
                "required": ["date"],
                "additionalProperties": False,
            },
            handler=lambda date: (
                time.sleep(delay) or {"date": date, "status": "ok"}
            ),
        )
    )
    return registry


def make_model() -> ScriptedModel:
    return ScriptedModel(
        [
            AssistantMessage(
                content="先查一天。",
                tool_calls=[
                    ToolCall(
                        id="lookup_1",
                        name="lookup",
                        arguments={"date": "2026-10-16"},
                    )
                ],
            ),
            AssistantMessage(content="查询完成。"),
        ]
    )


def run_cancel_demo():
    checks = {"count": 0}

    def cancel_check() -> bool:
        checks["count"] += 1
        return checks["count"] >= 2

    result = AgentLoop(make_model(), make_registry()).run(
        "开始后取消", cancel_check=cancel_check
    )
    assert result.stop_reason == "canceled"
    print("cancel:", result.stop_reason, "steps=", result.steps, "tools=", result.tool_calls)
    return result


def run_time_budget_demo():
    result = AgentLoop(
        make_model(),
        make_registry(delay=0.03),
        max_seconds=0.001,
    ).run("允许极短的执行时间")
    assert result.stop_reason == "time_budget"
    print("timer:", result.stop_reason, "steps=", result.steps, "tools=", result.tool_calls)
    return result


def main() -> None:
    run_cancel_demo()
    run_time_budget_demo()


if __name__ == "__main__":
    main()
