"""Tool registry with lightweight JSON-schema validation and safe execution."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict
    handler: Callable[..., Any]
    read_only: bool = True
    sensitive: bool = False
    timeout_s: float = 5.0

    def openai_schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if spec.name in self._tools:
            raise ValueError(f"duplicate tool: {spec.name}")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def schemas(self) -> list[dict]:
        return [spec.openai_schema() for spec in self._tools.values()]

    def names(self) -> list[str]:
        return list(self._tools)

    def execute(
        self,
        name: str,
        arguments: dict | None = None,
        *,
        approved: bool = False,
        argument_error: str | None = None,
    ) -> dict:
        started = time.time()
        arguments = arguments or {}
        spec = self.get(name)
        if spec is None:
            return self._error(name, arguments, started, "unknown_tool", False, f"未知工具：{name}")
        if argument_error:
            return self._error(
                name, arguments, started, "invalid_arguments", False, argument_error
            )
        validation = self._validate(spec.parameters, arguments)
        if validation:
            return self._error(
                name, arguments, started, "invalid_arguments", False, validation
            )
        if spec.sensitive and not approved:
            return self._error(
                name,
                arguments,
                started,
                "approval_required",
                False,
                f"工具 {name} 需要人工审批",
            )

        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(spec.handler, **arguments)
                result = future.result(timeout=spec.timeout_s)
            return {
                "ok": True,
                "tool": name,
                "arguments": arguments,
                "result": result,
                "elapsed_ms": int((time.time() - started) * 1000),
            }
        except FutureTimeout:
            return self._error(
                name,
                arguments,
                started,
                "timeout",
                True,
                f"工具 {name} 超时（>{spec.timeout_s}s）",
            )
        except Exception as exc:
            return self._error(
                name,
                arguments,
                started,
                "tool_exception",
                True,
                f"工具 {name} 执行失败：{exc}",
            )

    @staticmethod
    def _error(
        name: str,
        arguments: dict,
        started: float,
        error_type: str,
        retryable: bool,
        message: str,
    ) -> dict:
        return {
            "ok": False,
            "tool": name,
            "arguments": arguments,
            "error_type": error_type,
            "retryable": retryable,
            "message": message,
            "elapsed_ms": int((time.time() - started) * 1000),
        }

    @classmethod
    def _validate(cls, schema: dict, arguments: dict) -> str | None:
        if not isinstance(arguments, dict):
            return "工具参数必须是对象"
        properties = schema.get("properties") or {}
        required = schema.get("required") or []
        missing = [name for name in required if name not in arguments]
        if missing:
            return f"缺少必填参数：{', '.join(missing)}"
        if schema.get("additionalProperties") is False:
            unknown = [name for name in arguments if name not in properties]
            if unknown:
                return f"未知参数：{', '.join(unknown)}"
        for name, value in arguments.items():
            rule = properties.get(name) or {}
            expected = rule.get("type")
            if expected and not cls._matches_type(value, expected):
                return f"参数 {name} 应为 {expected}"
            allowed = rule.get("enum")
            if allowed and value not in allowed:
                return f"参数 {name} 必须是：{', '.join(map(str, allowed))}"
        return None

    @staticmethod
    def _matches_type(value: Any, expected: str | list[str]) -> bool:
        if isinstance(expected, list):
            return any(ToolRegistry._matches_type(value, item) for item in expected)
        checks = {
            "string": lambda x: isinstance(x, str),
            "integer": lambda x: isinstance(x, int) and not isinstance(x, bool),
            "number": lambda x: isinstance(x, (int, float)) and not isinstance(x, bool),
            "boolean": lambda x: isinstance(x, bool),
            "object": lambda x: isinstance(x, dict),
            "array": lambda x: isinstance(x, list),
            "null": lambda x: x is None,
        }
        return checks.get(expected, lambda _: True)(value)

