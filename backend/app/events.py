"""Events, usage records and structured logs."""
from __future__ import annotations

import sqlite3
from typing import Any

from . import db


def emit(conn: sqlite3.Connection, ws_id: int, type_: str, message: str, *, project_id: int | None = None,
         run_id: int | None = None, node_id: str = "", level: str = "info", actor: str = "system",
         data: dict | None = None) -> int:
    return db.insert(conn, "events", {
        "workspace_id": ws_id, "project_id": project_id, "run_id": run_id, "node_id": node_id or "",
        "type": type_, "level": level, "actor": actor or "system", "message": message,
        "data_json": db.json_dump(data or {}), "created_at": db.utcnow(),
    })


def list_events(conn: sqlite3.Connection, ws_id: int, *, run_id: int | None = None, project_id: int | None = None,
                since_id: int = 0, types: list[str] | None = None, level: str | None = None,
                search: str | None = None, limit: int = 200) -> list[dict]:
    where = ["workspace_id = ?"]
    params: list[Any] = [ws_id]
    if run_id is not None:
        where.append("run_id = ?"); params.append(run_id)
    if project_id is not None:
        where.append("(project_id = ? OR project_id IS NULL)"); params.append(project_id)
    if since_id:
        where.append("id > ?"); params.append(since_id)
    if level:
        where.append("level = ?"); params.append(level)
    if types:
        where.append("type IN (%s)" % ",".join("?" for _ in types)); params.extend(types)
    if search:
        where.append("(message LIKE ? OR type LIKE ? OR actor LIKE ?)"); params.extend([f"%{search}%"] * 3)
    rows = db.rows(conn, f"SELECT * FROM events WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?", params + [limit])
    return db.decode_many(rows, {"data_json"})


def record_usage(conn: sqlite3.Connection, ws_id: int, *, project_id: int | None, run_id: int | None, node_id: str,
                 agent_name: str, provider_id: int | None, provider_name: str, model: str, simulated: bool,
                 prompt_tokens: int, completion_tokens: int, cost_usd: float, latency_ms: int,
                 status: str = "success", error: str = "") -> int:
    return db.insert(conn, "usage_records", {
        "workspace_id": ws_id, "project_id": project_id, "run_id": run_id, "node_id": node_id,
        "agent_name": agent_name, "provider_id": provider_id, "provider_name": provider_name, "model": model,
        "simulated": 1 if simulated else 0, "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens, "cost_usd": round(cost_usd, 6),
        "latency_ms": latency_ms, "status": status, "error": error, "created_at": db.utcnow(),
    })
