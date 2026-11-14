"""Persistent run/event store and background runner for P0-3.

SQLite stores the event log, while the SSE endpoint reads it by sequence id.
That means a dropped client can reconnect with ``after=<last event id>`` and
replay only the missing events.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path

from agent_core.llm import DeepSeekToolModel, ScriptedModel
from agent_core.loop import AgentLoop
from agent_core.tools import build_default_registry

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "market" / "logs" / "agent-runs.sqlite"
DEFAULT_TRACE = ROOT / "market" / "logs" / "agent-trace.jsonl"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class RunStore:
    def __init__(self, path: str | Path = DEFAULT_DB):
        self.path = Path(os.environ.get("AGENT_RUN_DB", str(path)))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init()

    def _connect(self):
        conn = sqlite3.connect(str(self.path), timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    input TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    stop_reason TEXT,
                    answer TEXT,
                    parent_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    run_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, seq)
                );
                """
            )

    def create_run(self, input_text: str, mode: str = "demo", parent_id: str | None = None) -> str:
        run_id = uuid.uuid4().hex[:12]
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO runs(run_id,input,mode,status,parent_id,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (run_id, input_text, mode, "running", parent_id, now, now),
            )
        return run_id

    def append_event(self, run_id: str, event_type: str, payload: dict | None = None) -> int:
        payload = payload or {}
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), 0) + 1 AS next_seq FROM events WHERE run_id=?",
                (run_id,),
            ).fetchone()
            seq = int(row["next_seq"])
            conn.execute(
                "INSERT INTO events(run_id,seq,event_type,payload,created_at) VALUES(?,?,?,?,?)",
                (run_id, seq, event_type, json.dumps(payload, ensure_ascii=False), _now()),
            )
        return seq

    def list_events(self, run_id: str, after: int = 0) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT seq,event_type,payload FROM events "
                "WHERE run_id=? AND seq>? ORDER BY seq",
                (run_id, after),
            ).fetchall()
        return [
            {
                "id": int(row["seq"]),
                "type": row["event_type"],
                **json.loads(row["payload"]),
            }
            for row in rows
        ]

    def get_run(self, run_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return dict(row) if row else None

    def update_run(
        self,
        run_id: str,
        *,
        status: str,
        stop_reason: str | None = None,
        answer: str | None = None,
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE runs SET status=?, stop_reason=?, answer=?, updated_at=? "
                "WHERE run_id=?",
                (status, stop_reason, answer, _now(), run_id),
            )


class RunManager:
    def __init__(self, store: RunStore | None = None, trace_path: str | Path = DEFAULT_TRACE):
        self.store = store or RunStore()
        self.trace_path = Path(trace_path)
        self.cancel_events: dict[str, threading.Event] = {}
        self.threads: dict[str, threading.Thread] = {}
        self._lock = threading.RLock()

    def start(self, message: str, *, mode: str = "demo", parent_id: str | None = None) -> str:
        run_id = self.store.create_run(message, mode=mode, parent_id=parent_id)
        cancel_event = threading.Event()
        with self._lock:
            self.cancel_events[run_id] = cancel_event
        thread = threading.Thread(
            target=self._execute,
            args=(run_id, message, mode, cancel_event),
            daemon=True,
            name=f"agent-run-{run_id}",
        )
        with self._lock:
            self.threads[run_id] = thread
        thread.start()
        return run_id

    def cancel(self, run_id: str) -> bool:
        with self._lock:
            event = self.cancel_events.get(run_id)
        if not event:
            return False
        event.set()
        return True

    def regenerate(self, run_id: str) -> str | None:
        original = self.store.get_run(run_id)
        if not original:
            return None
        return self.start(original["input"], mode=original["mode"], parent_id=run_id)

    def _execute(
        self,
        run_id: str,
        message: str,
        mode: str,
        cancel_event: threading.Event,
    ) -> None:
        try:
            model = self._model(message, mode)
            loop = AgentLoop(
                model,
                build_default_registry(),
                system_prompt="你是投研 Agent。需要证据时先调用工具，不要编造数字。",
                max_steps=6,
                max_repeated_tool_calls=2,
                max_seconds=90,
                trace_path=self.trace_path,
            )
            result = loop.run(
                message,
                cancel_check=cancel_event.is_set,
                event_callback=lambda event: self.store.append_event(
                    run_id, event.pop("type"), event
                ),
            )
            status = "canceled" if result.stop_reason == "canceled" else "completed"
            if result.stop_reason == "model_error":
                status = "failed"
            self.store.update_run(
                run_id,
                status=status,
                stop_reason=result.stop_reason,
                answer=result.answer,
            )
        except Exception as exc:
            self.store.append_event(run_id, "run_error", {"message": str(exc)})
            self.store.update_run(run_id, status="failed", stop_reason="exception", answer=str(exc))
        finally:
            with self._lock:
                self.cancel_events.pop(run_id, None)

    @staticmethod
    def _model(message: str, mode: str):
        if mode == "live":
            return DeepSeekToolModel()
        from agent_core.__main__ import make_demo_model

        match = re.search(r"\d{4}-\d{2}-\d{2}", message)
        trade_date = match.group(0) if match else "2026-10-16"
        demo = make_demo_model(trade_date)
        return ScriptedModel([demo, demo, demo, demo])

