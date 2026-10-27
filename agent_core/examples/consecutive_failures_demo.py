"""Exercise: stop after consecutive tool failures.

Run from the repository root:
    .venv/bin/python -m agent_core.examples.consecutive_failures_demo
"""

from agent_core.loop import AgentLoop
from agent_core.registry import ToolRegistry, ToolSpec
from agent_core.types import AssistantMessage, ToolCall


class FailingModel:
    """Changes the date each turn, so repeated-call detection cannot fire."""

    def __init__(self):
        self.turns = 0

    def __call__(self, messages, tools):
        self.turns += 1
        day = 10 + self.turns
        return AssistantMessage(
            content=f"尝试读取 2026-10-{day}。",
            tool_calls=[
                ToolCall(
                    id=f"fail_{self.turns}",
                    name="unstable_lookup",
                    arguments={"date": f"2026-10-{day:02d}"},
                )
            ],
        )


def explode(date: str) -> dict:
    raise RuntimeError(f"upstream unavailable for {date}")


def main() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="unstable_lookup",
            description="故意失败的工具",
            parameters={
                "type": "object",
                "properties": {"date": {"type": "string"}},
                "required": ["date"],
                "additionalProperties": False,
            },
            handler=explode,
        )
    )

    model = FailingModel()
    result = AgentLoop(
        model,
        registry,
        max_steps=5,
        max_consecutive_failures=3,
    ).run("连续尝试读取不同的日期")

    assert result.stop_reason == "consecutive_failures"
    # assert result.steps == 2
    # assert result.tool_calls == 2

    print("answer:", result.answer)
    print("model_turns:", model.turns)
    print("steps:", result.steps)
    print("tool_calls:", result.tool_calls)
    print("stop_reason:", result.stop_reason)
    print("tool errors:")
    for row in result.trace:
        if row["kind"] == "tool":
            print(
                f"  step={row['step']} error_type={row['error_type']} "
                f"retryable={row['retryable']}"
            )


if __name__ == "__main__":
    main()
