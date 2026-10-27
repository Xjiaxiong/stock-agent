"""Exercise: max_steps stops a model that keeps changing its query.

Run from the repository root:
    .venv/bin/python -m agent_core.examples.max_steps_demo
"""

from agent_core.loop import AgentLoop
from agent_core.registry import ToolRegistry, ToolSpec
from agent_core.types import AssistantMessage, ToolCall


class ChangingQueryModel:
    """Never repeats exactly, but also never gives a final answer."""

    def __init__(self):
        self.turns = 0

    def __call__(self, messages, tools):
        self.turns += 1
        day = 10 + self.turns
        return AssistantMessage(
            content=f"再查一次 2026-10-{day}。",
            tool_calls=[
                ToolCall(
                    id=f"query_{self.turns}",
                    name="lookup",
                    arguments={"date": f"2026-10-{day:02d}"},
                )
            ],
        )


def main() -> None:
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
            handler=lambda date: {"date": date, "status": "ok"},
        )
    )

    model = ChangingQueryModel()
    result = AgentLoop(
        model,
        registry,
        max_steps=5,
        max_repeated_tool_calls=2,
    ).run("一直换日期查询，但不要给最终答案")

    assert result.stop_reason == "max_steps"
    assert result.steps == 5
    assert result.tool_calls == 5

    print("answer:", result.answer)
    print("model_turns:", model.turns)
    print("steps:", result.steps)
    print("tool_calls:", result.tool_calls)
    print("stop_reason:", result.stop_reason)
    print("trace:")
    for row in result.trace:
        print(
            f"  step={row['step']} kind={row['kind']} "
            f"tool={row.get('tool')} args={row.get('arguments')}"
        )


if __name__ == "__main__":
    main()
