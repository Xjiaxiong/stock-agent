"""Minimal exercise: let an agent call one local add tool.

Run from the repository root:
    .venv/bin/python -m agent_core.examples.add_tool_demo
"""

import json

from agent_core.llm import ScriptedModel
from agent_core.loop import AgentLoop
from agent_core.registry import ToolRegistry, ToolSpec
from agent_core.types import AssistantMessage, ToolCall


def multiply(a: int, b: int) -> dict:
    """The only business tool in this example."""
    return {"product": a * b}


def main() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="multiply",
            description="计算两个整数的乘积",
            parameters={
                "type": "object",
                "properties": {
                    "a": {"type": "integer"},
                    "b": {"type": "integer"},
                },
                "required": ["a", "b"],
                "additionalProperties": False,
            },
            handler=multiply,
        )
    )

    # 两个模型响应：第一次要求调用工具，第二次在拿到工具结果后给最终答案。
    model = ScriptedModel(
        [
            AssistantMessage(
                content="需要先计算。",
                tool_calls=[
                    ToolCall(id="add_1", name="multiply", arguments={"a": 7, "b": 8})
                ],
            ),
            AssistantMessage(content="10 / 2 = 5"),
        ]
    )
    result = AgentLoop(model, registry).run("7 乘 8 等于几？")

    tool_message = next(message for message in result.messages if message["role"] == "tool")
    payload = json.loads(tool_message["content"])

    assert payload["ok"] is True
    assert payload["result"]["product"] == 56
    assert "5" in result.answer
    assert result.stop_reason == "no_tool_call"

    print("answer:", result.answer)
    print("tool_result:", payload["result"])
    print("steps:", result.steps)
    print("tool_calls:", result.tool_calls)
    print("stop_reason:", result.stop_reason)


if __name__ == "__main__":
    main()
