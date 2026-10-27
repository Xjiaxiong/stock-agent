"""Model adapters: a scripted model for tests and DeepSeek tool-calling adapter."""

from __future__ import annotations

import json
import os
import urllib.request
from collections import deque
from pathlib import Path

from .types import AssistantMessage


class ScriptedModel:
    """Deterministic model used by tests and the local demo."""

    def __init__(self, responses: list):
        self.responses = deque(responses)
        self.calls = 0

    def __call__(self, messages: list[dict], tools: list[dict]):
        self.calls += 1
        if not self.responses:
            return AssistantMessage(content="脚本模型没有更多响应")
        response = self.responses.popleft()
        return response(messages, tools) if callable(response) else response


def _load_dotenv() -> None:
    current = Path(__file__).resolve().parent
    for _ in range(6):
        path = current / ".env"
        if path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
            return
        if current.parent == current:
            return
        current = current.parent


class DeepSeekToolModel:
    """OpenAI-compatible tool-calling adapter for DeepSeek."""

    def __init__(self, timeout: int = 120):
        self.timeout = timeout

    def __call__(self, messages: list[dict], tools: list[dict]) -> AssistantMessage:
        _load_dotenv()
        api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("缺少 DEEPSEEK_API_KEY，无法启动真实模型")
        url = os.environ.get("DEEPSEEK_API_URL", "https://api.deepseek.com/chat/completions")
        model = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
        payload = {
            "model": model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0.2,
            "max_tokens": 2000,
        }
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        message = data["choices"][0]["message"]
        return AssistantMessage.from_raw(message)

