"""Exercise: stop an agent that keeps issuing the same tool call.

Run from the repository root:
    .venv/bin/python -m agent_core.examples.repeated_call_demo
"""

from agent_core.loop import AgentLoop
from agent_core.registry import ToolRegistry, ToolSpec
from agent_core.types import AssistantMessage, ToolCall


class RepeatingModel:
    """A deliberately broken model: it never gives a final answer."""

    def __init__(self):
        self.turns = 0

    def __call__(self, messages, tools):
        self.turns += 1
        return AssistantMessage(
            content="我再查一次。",
            tool_calls=[
                ToolCall(
                    id=f"repeat_{self.turns}",
                    name="lookup",
                    arguments={"date": "2026-10-16"},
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
    model = RepeatingModel()
    loop = AgentLoop(
        model,
        registry,
        max_repeated_tool_calls=1,
    )
    result = loop.run("一直查同一天")

    assert result.stop_reason == "repeated_tool_call"
    assert result.steps == 2
    assert result.tool_calls == 1

    print("answer:", result.answer)
    print("model_turns:", model.turns)
    print("steps:", result.steps)
    print("tool_calls:", result.tool_calls)
    print("stop_reason:", result.stop_reason)
    print("trace:")
    for row in result.trace:
        print(f"  step={row['step']} kind={row['kind']} tool={row.get('tool')}")


if __name__ == "__main__":
    main()
