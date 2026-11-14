"""Tests for the P0-3 run/event store and background manager."""

import time
from pathlib import Path

from agent_core.llm import ScriptedModel
from agent_core.types import AssistantMessage
from backend.agent_runs import RunManager, RunStore


def wait_for(manager: RunManager, run_id: str, timeout: float = 2.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = manager.store.get_run(run_id)
        if run and run["status"] != "running":
            return run
        time.sleep(0.02)
    raise AssertionError(f"run {run_id} did not finish")


def test_event_store_replays_after_sequence(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    run_id = store.create_run("hello")
    first = store.append_event(run_id, "run_started", {"message": "hello"})
    second = store.append_event(run_id, "assistant_delta", {"delta": "world"})

    assert (first, second) == (1, 2)
    assert [event["id"] for event in store.list_events(run_id, after=1)] == [2]
    assert store.get_run(run_id)["status"] == "running"


def test_manager_persists_model_and_completion_events(tmp_path, monkeypatch):
    calls = []

    def fake_model(message, mode):
        calls.append((message, mode))
        return ScriptedModel([AssistantMessage(content="hello from test")])

    monkeypatch.setattr(RunManager, "_model", staticmethod(fake_model))
    store = RunStore(tmp_path / "runs.sqlite")
    manager = RunManager(store, trace_path=tmp_path / "trace.jsonl")
    run_id = manager.start("say hello")
    run = wait_for(manager, run_id)
    events = store.list_events(run_id)

    assert run["status"] == "completed"
    assert run["answer"] == "hello from test"
    assert calls == [("say hello", "demo")]
    assert [event["type"] for event in events] == [
        "run_started",
        "assistant_delta",
        "run_completed",
    ]
    assert all(event["id"] == index for index, event in enumerate(events, 1))


def test_regenerate_keeps_parent_link(tmp_path, monkeypatch):
    monkeypatch.setattr(
        RunManager,
        "_model",
        staticmethod(lambda message, mode: ScriptedModel([AssistantMessage(content="done")])),
    )
    store = RunStore(tmp_path / "runs.sqlite")
    manager = RunManager(store, trace_path=tmp_path / "trace.jsonl")
    original = manager.start("remember this")
    wait_for(manager, original)
    child = manager.regenerate(original)
    assert child
    wait_for(manager, child)

    assert store.get_run(child)["parent_id"] == original


def test_agent_run_http_events_can_be_replayed(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend import server

    monkeypatch.setattr(
        RunManager,
        "_model",
        staticmethod(lambda message, mode: ScriptedModel([AssistantMessage(content="http done")]))
    )
    manager = RunManager(
        RunStore(tmp_path / "runs.sqlite"),
        trace_path=tmp_path / "trace.jsonl",
    )
    monkeypatch.setattr(server, "_AGENT_MANAGER", manager)
    client = TestClient(server.app)

    created = client.post("/api/agent/runs", json={"message": "http run"})
    assert created.status_code == 200
    run_id = created.json()["run_id"]
    wait_for(manager, run_id)

    response = client.get(f"/api/agent/runs/{run_id}/events?after=0")
    assert response.status_code == 200
    assert "run_started" in response.text
    assert "run_completed" in response.text
    assert "http done" in response.text
