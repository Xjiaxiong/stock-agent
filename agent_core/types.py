"""Message and tool-call types shared by the loop and model adapters."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    parse_error: str | None = None

    @classmethod
    def from_raw(cls, raw: dict) -> "ToolCall":
        function = raw.get("function") if isinstance(raw, dict) else {}
        if not isinstance(function, dict):
            function = {}
        raw_arguments = function.get("arguments", {})
        parse_error = None
        if isinstance(raw_arguments, str):
            try:
                arguments = json.loads(raw_arguments) if raw_arguments.strip() else {}
            except json.JSONDecodeError as exc:
                arguments = {}
                parse_error = f"工具参数不是合法 JSON: {exc}"
        elif isinstance(raw_arguments, dict):
            arguments = raw_arguments
        else:
            arguments = {}
            parse_error = "工具参数必须是 JSON 对象"
        return cls(
            id=str(raw.get("id") or "call_unknown"),
            name=str(function.get("name") or raw.get("name") or ""),
            arguments=arguments,
            parse_error=parse_error,
        )

    def to_message(self) -> dict:
        payload = {
            "id": self.id,
            "type": "function",
            "function": {
                "name": self.name,
                "arguments": json.dumps(self.arguments, ensure_ascii=False),
            },
        }
        return payload


@dataclass
class AssistantMessage:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)

    @classmethod
    def from_raw(cls, raw: Any) -> "AssistantMessage":
        if isinstance(raw, cls):
            return raw
        if isinstance(raw, str):
            return cls(content=raw)
        if not isinstance(raw, dict):
            raise TypeError(f"model message must be dict or str, got {type(raw)!r}")

        raw_calls = raw.get("tool_calls") or []
        return cls(
            content=raw.get("content") or "",
            tool_calls=[ToolCall.from_raw(call) for call in raw_calls],
            usage=raw.get("usage") or {},
        )

    def to_message(self) -> dict:
        message: dict = {"role": "assistant", "content": self.content}
        if self.tool_calls:
            message["tool_calls"] = [call.to_message() for call in self.tool_calls]
        return message

