"""Contract tests for the hand-written Agent Loop."""

from __future__ import annotations

import json
import time

from agent_core.llm import ScriptedModel
from agent_core.loop import AgentLoop
from agent_core.registry import ToolRegistry, ToolSpec
from agent_core.types import AssistantMessage, ToolCall


def call(name: str, arguments: dict, call_id: str = "call_1") -> AssistantMessage:
    return AssistantMessage(
        content=f"calling {name}",
        tool_calls=[ToolCall(id=call_id, name=name, arguments=arguments)],
    )


def final(text: str = "done") -> AssistantMessage:
    return AssistantMessage(content=text)


def make_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        ToolSpec(
            name="lookup",
            description="lookup by date",
            parameters={
                "type": "object",
                "properties": {"date": {"type": "string"}},
                "required": ["date"],
                "additionalProperties": False,
            },
            handler=lambda date: {"date": date, "value": 42},
        )
    )
    registry.register(
        ToolSpec(
            name="explode",
            description="raises for error handling tests",
            parameters={
                "type": "object",
                "properties": {"date": {"type": "string"}},
                "required": ["date"],
                "additionalProperties": False,
            },
            handler=lambda date: (_ for _ in ()).throw(RuntimeError("upstream down")),
        )
    )
    registry.register(
        ToolSpec(
            name="slow",
            description="timeout test",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda: time.sleep(0.2),
            timeout_s=0.01,
        )
    )
    registry.register(
        ToolSpec(
            name="write",
            description="sensitive tool",
            parameters={"type": "object", "properties": {}, "additionalProperties": False},
            handler=lambda: {"written": True},
            read_only=False,
            sensitive=True,
        )
    )
    return registry


def test_normal_multi_step_run():
    model = ScriptedModel([call("lookup", {"date": "2026-10-16"}), final("finished")])
    result = AgentLoop(model, make_registry()).run("look up the date")

    assert result.stop_reason == "no_tool_call"
    assert result.steps == 2
    assert result.tool_calls == 1
    assert result.answer == "finished"
    assert any(message["role"] == "tool" for message in result.messages)
    assert result.trace[0]["kind"] == "model"
    assert result.trace[1]["kind"] == "tool"


def test_unknown_tool_is_fed_back_to_model():
    model = ScriptedModel([call("does_not_exist", {}), final("recovered")])
    result = AgentLoop(model, make_registry()).run("try a bad tool")
    tool_message = next(m for m in result.messages if m.get("role") == "tool")

    assert result.stop_reason == "no_tool_call"
    assert json.loads(tool_message["content"])["error_type"] == "unknown_tool"
    assert "未知工具" in json.loads(tool_message["content"])["message"]


def test_invalid_arguments_are_fed_back():
    model = ScriptedModel([call("lookup", {}), final("fixed")])
    result = AgentLoop(model, make_registry()).run("missing argument")
    tool_message = next(m for m in result.messages if m.get("role") == "tool")

    assert json.loads(tool_message["content"])["error_type"] == "invalid_arguments"
    assert "缺少必填参数" in json.loads(tool_message["content"])["message"]


def test_tool_exception_is_structured():
    model = ScriptedModel([call("explode", {"date": "2026-10-16"}), final("recovered")])
    result = AgentLoop(model, make_registry()).run("explode once")
    payload = json.loads(next(m for m in result.messages if m["role"] == "tool")["content"])

    assert payload["ok"] is False
    assert payload["error_type"] == "tool_exception"
    assert payload["retryable"] is True
    assert "upstream down" in payload["message"]


def test_repeated_tool_call_stops_loop():
    class LoopingModel:
        def __call__(self, messages, tools):
            return call("lookup", {"date": "2026-10-16"})

    result = AgentLoop(
        LoopingModel(), make_registry(), max_repeated_tool_calls=1
    ).run("loop")

    assert result.stop_reason == "repeated_tool_call"
    assert result.steps == 2
    assert result.tool_calls == 1


def test_max_steps_stops_loop():
    class LoopingModel:
        def __call__(self, messages, tools):
            return call("lookup", {"date": "2026-10-16"})

    result = AgentLoop(LoopingModel(), make_registry(), max_steps=2).run("loop")

    assert result.stop_reason == "max_steps"
    assert result.steps == 2
    assert result.tool_calls == 2


def test_parallel_tool_calls_preserve_results():
    model = ScriptedModel(
        [
            AssistantMessage(
                content="parallel",
                tool_calls=[
                    ToolCall(id="a", name="lookup", arguments={"date": "2026-10-16"}),
                    ToolCall(id="b", name="lookup", arguments={"date": "2026-10-17"}),
                ],
            ),
            final(),
        ]
    )
    result = AgentLoop(model, make_registry()).run("parallel")
    tool_messages = [m for m in result.messages if m.get("role") == "tool"]

    assert result.tool_calls == 2
    assert len(tool_messages) == 2
    assert json.loads(tool_messages[0]["content"])["result"]["date"] == "2026-10-16"
    assert json.loads(tool_messages[1]["content"])["result"]["date"] == "2026-10-17"


def test_cancellation_stops_after_tool_execution():
    state = {"checks": 0}

    def cancel_check() -> bool:
        state["checks"] += 1
        return state["checks"] >= 2

    model = ScriptedModel([call("lookup", {"date": "2026-10-16"}), final()])
    result = AgentLoop(model, make_registry()).run("cancel", cancel_check=cancel_check)

    assert result.stop_reason == "canceled"
    assert result.tool_calls == 1


def test_sensitive_tool_requires_approval():
    model = ScriptedModel([call("write", {}), final()])
    result = AgentLoop(model, make_registry()).run("write without approval")
    payload = json.loads(next(m for m in result.messages if m["role"] == "tool")["content"])

    assert payload["error_type"] == "approval_required"


def test_timeout_is_structured():
    result = make_registry().execute("slow", {})

    assert result["ok"] is False
    assert result["error_type"] == "timeout"
    assert result["retryable"] is True


def test_context_truncation_keeps_system_prompt():
    model = ScriptedModel([final("short answer")])
    result = AgentLoop(
        model,
        make_registry(),
        system_prompt="system rule",
        max_context_chars=1000,
    ).run("x" * 5000)

    assert result.context_truncated is True
    assert result.messages[0]["role"] == "system"
    assert any("较早的上下文已截断" in m.get("content", "") for m in result.messages)
    user_message = next(message for message in reversed(result.messages) if message["role"] == "user")
    assert len(user_message["content"]) <= 1000


def test_trace_is_written_as_jsonl(tmp_path):
    trace = tmp_path / "trace.jsonl"
    model = ScriptedModel([call("lookup", {"date": "2026-10-16"}), final()])
    result = AgentLoop(model, make_registry(), trace_path=trace).run("trace")
    rows = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]

    assert result.trace
    assert {row["kind"] for row in rows} == {"model", "tool"}
    assert all(row["run_id"] == result.run_id for row in rows)
