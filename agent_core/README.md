# 手写 Agent Loop（P0-2）

这一层不依赖 LangGraph / LangChain，目标是把手写 Agent 内核的每个状态变化
都变成可测试、可追踪的代码。

## 一句话结构

```text
用户消息
  → 模型返回 assistant（正文 / tool_calls）
  → ToolRegistry 校验并执行工具
  → tool 结果回填消息
  → 模型继续
  → 无 tool call / 达到终止条件
```

## 目录

| 文件 | 作用 |
| --- | --- |
| `types.py` | `ToolCall` / `AssistantMessage`，兼容 OpenAI tool calling 消息格式 |
| `registry.py` | 工具注册、JSON Schema 参数校验、超时、审批、结构化错误 |
| `loop.py` | 消息循环、终止条件、并行工具、上下文截断、trace |
| `tools.py` | 快照 / 报告 / RAG 检索，以及一个敏感工具占位 |
| `llm.py` | `ScriptedModel`（离线测试）和 `DeepSeekToolModel`（真实模型） |
| `__main__.py` | 本地 demo |

## 本地运行

```bash
# 不依赖 API key：脚本模型完成两次工具调用
.venv/bin/python -m agent_core --date 2026-10-16

# 真实 DeepSeek tool calling（需要 .env 中的 DEEPSEEK_API_KEY）
.venv/bin/python -m agent_core --live --date 2026-10-16

# 最小临摹示例：一个 add 工具 + 两轮模型响应
.venv/bin/python -m agent_core.examples.add_tool_demo

# 下一步：第一次参数错误，模型看到错误后重试
.venv/bin/python -m agent_core.examples.tool_error_recovery_demo

# 下一关：模型重复调用同一工具，触发 repeated_tool_call
.venv/bin/python -m agent_core.examples.repeated_call_demo

# 下一关：每次换参数绕过重复检测，由 max_steps 兜底
.venv/bin/python -m agent_core.examples.max_steps_demo

# 下一关：连续两轮工具失败后停止
.venv/bin/python -m agent_core.examples.consecutive_failures_demo

# 下一关：一个 step 并行调用两个工具
.venv/bin/python -m agent_core.examples.parallel_tools_demo

# 下一关：取消与时间预算
.venv/bin/python -m agent_core.examples.cancellation_time_demo

# 下一关：超长消息上下文截断
.venv/bin/python -m agent_core.examples.context_truncation_demo
```

## 终止条件

- `no_tool_call`：模型给出最终正文；
- `max_steps`：达到最大步数；
- `repeated_tool_call`：同一工具 + 参数重复超过阈值；
- `consecutive_failures`：连续多轮工具全部失败；
- `time_budget`：超过总时间预算；
- `canceled`：用户取消；
- `model_error`：模型调用异常。

## 工具失败格式

```json
{
  "ok": false,
  "tool": "refresh_snapshot",
  "error_type": "approval_required",
  "retryable": false,
  "message": "工具 refresh_snapshot 需要人工审批"
}
```

模型会收到同样的结构化结果，可以决定重试、换工具或向用户说明。

## Trace

每次运行可以指定 `trace_path`，写入 JSONL：

```text
model  第 1 步：模型决定调用 get_market_snapshot
tool   第 1 步：读取快照，2ms
model  第 2 步：模型决定调用 search_reports
tool   第 2 步：RAG 检索，29ms
model  第 3 步：无 tool call，生成最终回答
```

## 当前边界

- 真实 `refresh_snapshot` 仍是 P0-2 的敏感工具占位，不触发线上取数；
- 真实模型适配器已实现，但测试全部使用脚本模型，避免网络依赖；
- HITL 审批弹窗、流式事件、断线重连属于 P0-3/P0-4；
- 上下文截断是字符预算版本，后续可换成 token 预算。
