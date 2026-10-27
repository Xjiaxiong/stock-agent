"""A small, hand-written agent loop.

This package intentionally does not depend on LangGraph or LangChain:
the goal is to make tool registration, message transitions, termination,
error feedback and tracing explicit and testable.
"""

from .llm import DeepSeekToolModel, ScriptedModel
from .loop import AgentLoop, AgentRun
from .registry import ToolRegistry, ToolSpec
from .types import AssistantMessage, ToolCall

__all__ = [
    "AgentLoop",
    "AgentRun",
    "AssistantMessage",
    "DeepSeekToolModel",
    "ScriptedModel",
    "ToolCall",
    "ToolRegistry",
    "ToolSpec",
]

