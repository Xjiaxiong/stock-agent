"""Explicit agent loop: model -> tool calls -> observations -> next turn."""

from __future__ import annotations

import json
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from .registry import ToolRegistry
from .types import AssistantMessage, ToolCall

Model = Callable[[list[dict], list[dict]], dict | AssistantMessage | str]


@dataclass
class AgentRun:
    run_id: str
    answer: str
    messages: list[dict]
    trace: list[dict]
    steps: int
    stop_reason: str
    started_at: str
    ended_at: str
    tool_calls: int = 0
    context_truncated: bool = False

    def as_dict(self) -> dict:
        return asdict(self)


class AgentLoop:
    def __init__(
        self,
        model: Model,
        registry: ToolRegistry,
        *,
        system_prompt: str | None = None,
        max_steps: int = 8,
        max_consecutive_failures: int = 2,
        max_repeated_tool_calls: int = 2,
        max_seconds: float = 120.0,
        max_context_chars: int = 60000,
        parallel_tool_calls: bool = True,
        trace_path: str | Path | None = None,
    ):
        self.model = model
        self.registry = registry
        self.system_prompt = system_prompt
        self.max_steps = max_steps
        self.max_consecutive_failures = max_consecutive_failures
        self.max_repeated_tool_calls = max_repeated_tool_calls
        self.max_seconds = max_seconds
        self.max_context_chars = max_context_chars
        self.parallel_tool_calls = parallel_tool_calls
        self.trace_path = Path(trace_path) if trace_path else None

    def run(
        self,
        user_message: str,
        *,
        cancel_check: Callable[[], bool] | None = None,
        approved_tools: set[str] | None = None,
    ) -> AgentRun:
        run_id = uuid.uuid4().hex[:12]
        started = time.time()
        start_iso = datetime.now().astimezone().isoformat(timespec="seconds")
        messages: list[dict] = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})
        messages.append({"role": "user", "content": user_message})
        trace: list[dict] = []
        signatures: Counter = Counter()
        consecutive_failures = 0
        context_truncated = False
        answer = ""
        stop_reason = "max_steps"
        steps = 0
        total_tool_calls = 0
        approved_tools = approved_tools or set()

        def record(item: dict) -> None:
            row = {
                "run_id": run_id,
                "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                **item,
            }
            trace.append(row)
            self._append_trace(row)

        for step in range(1, self.max_steps + 1):
            steps = step
            if cancel_check and cancel_check():
                stop_reason = "canceled"
                break
            if time.time() - started > self.max_seconds:
                stop_reason = "time_budget"
                break

            messages, truncated = self._truncate_messages(messages)
            context_truncated = context_truncated or truncated
            model_started = time.time()
            try:
                raw = self.model(messages, self.registry.schemas())
            except Exception as exc:
                record(
                    {
                        "kind": "model",
                        "step": step,
                        "status": "error",
                        "latency_ms": int((time.time() - model_started) * 1000),
                        "error": str(exc),
                    }
                )
                stop_reason = "model_error"
                break

            assistant = AssistantMessage.from_raw(raw)
            messages.append(assistant.to_message())
            record(
                {
                    "kind": "model",
                    "step": step,
                    "status": "ok",
                    "latency_ms": int((time.time() - model_started) * 1000),
                    "content_preview": assistant.content[:160],
                    "tool_call_count": len(assistant.tool_calls),
                    "usage": assistant.usage,
                }
            )
            if not assistant.tool_calls:
                answer = assistant.content
                stop_reason = "no_tool_call"
                break

            for call in assistant.tool_calls:
                signature = self._signature(call)
                signatures[signature] += 1
                if signatures[signature] > self.max_repeated_tool_calls:
                    stop_reason = "repeated_tool_call"
                    break
            if stop_reason == "repeated_tool_call":
                break

            results = self._execute_calls(assistant.tool_calls, approved_tools)
            for call, result in zip(assistant.tool_calls, results):
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "name": call.name,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )
                total_tool_calls += 1
                record(
                    {
                        "kind": "tool",
                        "step": step,
                        "tool": call.name,
                        "arguments": call.arguments,
                        "status": "ok" if result.get("ok") else "error",
                        "error_type": result.get("error_type"),
                        "retryable": result.get("retryable"),
                        "latency_ms": result.get("elapsed_ms"),
                        "result_preview": self._preview(result),
                    }
                )

            if results and all(not result.get("ok") for result in results):
                consecutive_failures += 1
            else:
                consecutive_failures = 0
            if consecutive_failures >= self.max_consecutive_failures:
                stop_reason = "consecutive_failures"
                break
            if cancel_check and cancel_check():
                stop_reason = "canceled"
                break

        if not answer and stop_reason == "max_steps":
            answer = "达到最大步数，Agent 已停止。"
        elif not answer and stop_reason in {
            "consecutive_failures",
            "repeated_tool_call",
            "canceled",
            "time_budget",
            "model_error",
        }:
            answer = f"Agent 已停止：{stop_reason}"

        return AgentRun(
            run_id=run_id,
            answer=answer,
            messages=messages,
            trace=trace,
            steps=steps,
            stop_reason=stop_reason,
            started_at=start_iso,
            ended_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            tool_calls=total_tool_calls,
            context_truncated=context_truncated,
        )

    def _execute_calls(self, calls: list[ToolCall], approved_tools: set[str]) -> list[dict]:
        def execute(call: ToolCall) -> dict:
            return self.registry.execute(
                call.name,
                call.arguments,
                approved=call.name in approved_tools,
                argument_error=call.parse_error,
            )

        if not self.parallel_tool_calls or len(calls) == 1:
            return [execute(call) for call in calls]
        with ThreadPoolExecutor(max_workers=len(calls)) as pool:
            return list(pool.map(execute, calls))

    @staticmethod
    def _signature(call: ToolCall) -> str:
        return call.name + ":" + json.dumps(call.arguments, ensure_ascii=False, sort_keys=True)

    @staticmethod
    def _preview(value: object) -> str:
        text = json.dumps(value, ensure_ascii=False)
        return text[:300]

    def _truncate_messages(self, messages: list[dict]) -> tuple[list[dict], bool]:
        total = sum(len(str(message.get("content") or "")) for message in messages)
        if total <= self.max_context_chars:
            return messages, False

        system = [message for message in messages if message.get("role") == "system"]
        rest = [message for message in messages if message.get("role") != "system"]
        budget = max(
            100,
            self.max_context_chars
            - sum(len(str(message.get("content") or "")) for message in system),
        )
        kept: list[dict] = []
        used = 0
        for message in reversed(rest):
            size = len(str(message.get("content") or "")) + 40
            if not kept and size > budget:
                content = str(message.get("content") or "")[-budget:]
                kept = [{**message, "content": content}]
                used = budget
                break
            if kept and used + size > budget:
                break
            kept.append(message)
            used += size
        kept.reverse()

        # Never start the retained history with an orphan tool observation.
        while kept and kept[0].get("role") == "tool":
            kept.pop(0)
        if not kept:
            last = rest[-1]
            content = str(last.get("content") or "")[-budget:]
            kept = [{**last, "content": content}]
        return (
            [
                *system,
                {"role": "system", "content": "[较早的上下文已截断，以节省上下文窗口]"},
                *kept,
            ],
            True,
        )

    def _append_trace(self, row: dict) -> None:
        if not self.trace_path:
            return
        try:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            with self.trace_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            # Tracing must not take down the agent loop.
            pass

