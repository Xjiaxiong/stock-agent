"""Exercise: a tool error is fed back, then the agent retries correctly.

Run from the repository root:
    .venv/bin/python -m agent_core.examples.tool_error_recovery_demo
"""

import json

from agent_core.llm import ScriptedModel
from agent_core.loop import AgentLoop
from agent_core.registry import ToolRegistry, ToolSpec
from agent_core.types import AssistantMessage, ToolCall


def divide(a: int, b: int) -> dict:
    return {"quotient": a / b}


def main() -> None:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="divide",
            description="计算两个整数的商",
            parameters={
                "type": "object",
                "properties": {
                    "a": {"type": "integer"},
                    "b": {"type": "integer"},
                },
                "required": ["a", "b"],
                "additionalProperties": False,
            },
            handler=divide,
        )
    )

    model = ScriptedModel(
        [
            # 第一次故意漏掉 b：ToolRegistry 会返回 invalid_arguments。
            AssistantMessage(
                content="先尝试计算。",
                tool_calls=[
                    ToolCall(id="bad_divide", name="divide", arguments={"a": 10})
                ],
            ),
            # 模型看到错误后修正参数，再调用一次。
            AssistantMessage(
                content="参数不完整，补上 b 后重试。",
                tool_calls=[
                    ToolCall(
                        id="good_divide",
                        name="divide",
                        arguments={"a": 10, "b": 2},
                    )
                ],
            ),
            AssistantMessage(content="10 ÷ 2 = 5"),
        ]
    )
    result = AgentLoop(model, registry).run("10 除以 2 等于几？")
    tool_messages = [message for message in result.messages if message["role"] == "tool"]
    first = json.loads(tool_messages[0]["content"])
    second = json.loads(tool_messages[1]["content"])

    assert first["ok"] is False
    assert first["error_type"] == "invalid_arguments"
    assert second["ok"] is True
    assert second["result"]["quotient"] == 5
    assert result.stop_reason == "no_tool_call"

    print("first error:", first["error_type"], "-", first["message"])
    print("retry result:", second["result"])
    print("answer:", result.answer)
    print("steps:", result.steps)
    print("tool_calls:", result.tool_calls)


if __name__ == "__main__":
    main()
