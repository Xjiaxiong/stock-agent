"""手写 Agent Loop：模型 → 工具调用 → 观察结果 → 下一轮模型。

阅读顺序：
1. AgentRun：一次运行的最终结果；
2. AgentLoop.__init__：可配置的边界条件；
3. AgentLoop.run：真正的主循环；
4. 文件后半部分的私有辅助函数。

Python 文件不会自动执行所有函数。通常只有“被调用的函数”和文件末尾
`if __name__ == "__main__":` 保护下的代码会执行。
"""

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

# 模型是一个可调用对象：
#   输入：messages（对话历史）、tools（工具 schema）
#   输出：OpenAI 风格的 assistant dict、AssistantMessage，或纯文本 str
Model = Callable[[list[dict], list[dict]], dict | AssistantMessage | str]


@dataclass
class AgentRun:
    """一次 Agent 运行结束后的快照。

    messages 是完整对话轨迹；trace 是给观测/排障用的轻量事件列表。
    两者不能混用：messages 给模型继续推理，trace 给人看执行过程。
    """

    # 本次运行的短 id，用于 API、SQLite 和 trace 关联。
    run_id: str
    # 最终返回给用户的文本。
    answer: str
    # 完整的 system/user/assistant/tool 消息列表。
    messages: list[dict]
    # model/tool 每一步的轻量记录，不进入模型上下文。
    trace: list[dict]
    # 实际进入循环的轮数；正常路径下每轮调用一次模型。
    steps: int
    # 为什么停止：no_tool_call / max_steps / canceled 等。
    stop_reason: str
    # 运行开始和结束时间，ISO 字符串。
    started_at: str
    ended_at: str
    # 实际执行工具的次数；一个 step 可能执行多个工具。
    tool_calls: int = 0
    # 是否发生过上下文截断。
    context_truncated: bool = False

    def as_dict(self) -> dict:
        """把 dataclass 转成普通 dict，方便 API/JSON 输出。"""
        return asdict(self)


class AgentLoop:
    """可配置的同步 Agent 循环。

    该类不绑定具体模型，也不绑定具体工具；模型和工具都由构造参数注入。
    因此测试可以使用脚本模型，生产环境可以换成 DeepSeek tool-calling 模型。
    """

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
        """保存运行配置，不在这里执行模型或工具。

        参数：
        - model：模型调用函数，签名是 model(messages, tools)。
        - registry：工具注册表，负责 schema、校验、审批和执行。
        - system_prompt：可选的系统提示词，会放在 messages 最前面。
        - max_steps：最多允许模型决策多少轮；不是工具总次数。
        - max_consecutive_failures：连续多少轮“所有工具都失败”后停止。
        - max_repeated_tool_calls：同一个工具 + 同参数最多出现几次。
        - max_seconds：整次运行的总时间预算，单位秒。
        - max_context_chars：送给模型的消息字符预算，超过后截断旧消息。
        - parallel_tool_calls：同一轮有多个工具时是否用线程池并行执行。
        - trace_path：可选 JSONL 文件路径；为 None 时只保存在内存。
        """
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
        event_callback: Callable[[dict], None] | None = None,
    ) -> AgentRun:
        """运行一次 Agent，直到模型给出答案或触发终止条件。

        参数：
        - user_message：用户这次输入的自然语言文本。
        - cancel_check：可选回调；返回 True 时尽快停止当前 run。
        - approved_tools：已人工审批的敏感工具名集合。
        - event_callback：可选实时事件回调，用于 SSE/前端执行面板。

        返回：
        - AgentRun：包含最终答案、完整 messages、trace、停止原因等。

        核心顺序：
        1. 初始化 messages 和计数器；
        2. 每轮先检查取消/时间预算/上下文；
        3. 调用模型；
        4. 有 tool_calls 就执行并回填 tool message；
        5. 没有 tool_calls 就结束；
        6. 任何安全边界触发也立即结束。
        """
        run_id = uuid.uuid4().hex[:12]
        started = time.time()
        start_iso = datetime.now().astimezone().isoformat(timespec="seconds")
        # 模型真正看到的对话历史。
        messages: list[dict] = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})
        messages.append({"role": "user", "content": user_message})
        # 给观测/排障看的轻量记录，不参与模型推理。
        trace: list[dict] = []
        # 统计“工具名 + 参数”的重复次数，用于防止死循环。
        signatures: Counter = Counter()
        # 连续“所有工具都失败”的轮数。
        consecutive_failures = 0
        # 是否发生过消息截断。
        context_truncated = False
        # 最终回答；有些强制停止没有模型最终回答，会使用兜底文案。
        answer = ""
        # 默认值表示循环自然跑满 max_steps；后续可被其他终止原因覆盖。
        stop_reason = "max_steps"
        # 循环轮数。
        steps = 0
        # 实际工具执行次数。
        total_tool_calls = 0
        # 敏感工具默认不批准；调用方可以显式传入已审批集合。
        approved_tools = approved_tools or set()

        def emit(event_type: str, **payload) -> None:
            """向可选回调发事件；回调故障不能影响 Agent 主流程。"""
            if not event_callback:
                return
            try:
                event_callback({"type": event_type, **payload})
            except Exception:
                # Observability must not take down the run.
                pass

        def record(item: dict) -> None:
            """把一条模型/工具记录写入内存 trace 和可选 JSONL。"""
            row = {
                "run_id": run_id,
                "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
                **item,
            }
            trace.append(row)
            self._append_trace(row)

        emit("run_started", run_id=run_id, message=user_message)
        # 一轮 step 最多调用一次模型；工具调用在这一轮内可以并行多个。
        for step in range(1, self.max_steps + 1):
            steps = step
            if cancel_check and cancel_check():
                stop_reason = "canceled"
                break
            if time.time() - started > self.max_seconds:
                stop_reason = "time_budget"
                break

            # 在调用模型前裁剪旧消息，避免上下文无限增长。
            messages, truncated = self._truncate_messages(messages)
            context_truncated = context_truncated or truncated
            model_started = time.time()
            try:
                # 模型只负责“决定下一步”：正文、tool_calls 或最终回答。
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
                emit("run_error", step=step, message=str(exc))
                stop_reason = "model_error"
                break

            assistant = AssistantMessage.from_raw(raw)
            # 先保存 assistant 的 tool_calls，再执行工具；这样模型下一轮能看到自己的决定。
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
            for chunk in self._chunks(assistant.content):
                emit("assistant_delta", step=step, delta=chunk)
            if not assistant.tool_calls:
                answer = assistant.content
                stop_reason = "no_tool_call"
                break

            # 在执行工具之前先做重复检测；重复调用不会被执行。
            for call in assistant.tool_calls:
                signature = self._signature(call)
                signatures[signature] += 1
                if signatures[signature] > self.max_repeated_tool_calls:
                    stop_reason = "repeated_tool_call"
                    break
            if stop_reason == "repeated_tool_call":
                break

            for call in assistant.tool_calls:
                emit(
                    "tool_started",
                    step=step,
                    call_id=call.id,
                    tool=call.name,
                    arguments=call.arguments,
                )
            # 一个 step 可以执行多个工具；_execute_calls 负责串行/并行选择。
            results = self._execute_calls(assistant.tool_calls, approved_tools)
            for call, result in zip(assistant.tool_calls, results):
                # tool message 必须带 tool_call_id，模型才能把结果对回具体调用。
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
                emit(
                    "tool_finished",
                    step=step,
                    call_id=call.id,
                    tool=call.name,
                    ok=bool(result.get("ok")),
                    error_type=result.get("error_type"),
                    message=result.get("message"),
                )

            # 只有“整轮所有工具都失败”才算一次连续失败；部分成功会重置计数。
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

        # 强制停止时模型没有机会写最终回答，这里给用户一个明确兜底。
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

        # 不管成功、失败还是取消，都给事件流一个终态事件。
        final_event = (
            "run_canceled"
            if stop_reason == "canceled"
            else "run_error"
            if stop_reason in {"model_error"}
            else "run_completed"
        )
        emit(
            final_event,
            run_id=run_id,
            answer=answer,
            stop_reason=stop_reason,
            steps=steps,
            tool_calls=total_tool_calls,
        )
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
        """执行一轮中的全部工具，返回与 calls 顺序一致的结果列表。"""

        def execute(call: ToolCall) -> dict:
            """执行单个工具，并把审批状态和参数解析错误传给 registry。"""
            return self.registry.execute(
                call.name,
                call.arguments,
                approved=call.name in approved_tools,
                argument_error=call.parse_error,
            )

        if not self.parallel_tool_calls or len(calls) == 1:
            # 单工具或显式关闭并行时，按顺序直接执行。
            return [execute(call) for call in calls]
        with ThreadPoolExecutor(max_workers=len(calls)) as pool:
            # map 保持输入顺序，即使线程实际完成顺序不同。
            return list(pool.map(execute, calls))

    @staticmethod
    def _signature(call: ToolCall) -> str:
        """生成重复调用签名：工具名 + 排序后的参数 JSON。"""
        return call.name + ":" + json.dumps(call.arguments, ensure_ascii=False, sort_keys=True)

    @staticmethod
    def _preview(value: object) -> str:
        """截短结果预览，避免 trace 被大对象撑爆。"""
        text = json.dumps(value, ensure_ascii=False)
        return text[:300]

    @staticmethod
    def _chunks(text: str, size: int = 24) -> list[str]:
        """把最终正文切成小段，供 assistant_delta 事件消费。"""
        return [text[index : index + size] for index in range(0, len(text), size)]

    def _truncate_messages(self, messages: list[dict]) -> tuple[list[dict], bool]:
        """在字符预算内保留系统消息和最近的对话。

        返回 (新消息列表, 是否发生截断)。工具消息不能成为保留历史的第一条，
        否则模型会看到一个没有对应 tool_call 的孤立 observation。
        """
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
        """追加 JSONL trace；写盘失败只忽略，不影响 Agent 主流程。"""
        if not self.trace_path:
            return
        try:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            with self.trace_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        except OSError:
            # Tracing must not take down the agent loop.
            pass

