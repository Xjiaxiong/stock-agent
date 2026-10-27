"""Exercise: trim a very large message before calling the model.

Run from the repository root:
    .venv/bin/python -m agent_core.examples.context_truncation_demo
"""

from agent_core.llm import ScriptedModel
from agent_core.loop import AgentLoop
from agent_core.registry import ToolRegistry
from agent_core.types import AssistantMessage


class InspectModel:
    def __init__(self):
        self.seen_messages = []

    def __call__(self, messages, tools):
        self.seen_messages = messages
        return AssistantMessage(content="已读取截断后的上下文")


def main() -> None:
    model = InspectModel()
    result = AgentLoop(
        model,
        ToolRegistry(),
        system_prompt="系统规则必须保留",
        max_context_chars=500,
    ).run("x" * 5000)

    assert result.context_truncated is True
    assert result.messages[0]["content"] == "系统规则必须保留"
    user_message = next(
        message for message in reversed(result.messages) if message["role"] == "user"
    )
    notice = next(
        message
        for message in result.messages
        if "较早的上下文已截断" in message.get("content", "")
    )
    assert len(user_message["content"]) <= 500

    print("answer:", result.answer)
    print("context_truncated:", result.context_truncated)
    print("message_roles:", [message["role"] for message in model.seen_messages])
    print("truncated_user_length:", len(user_message["content"]))
    print("truncation_notice:", notice["content"])


if __name__ == "__main__":
    main()
