"""Approval service - server-side enforcement.

The execution engine treats this module as the source of truth. A protected
action only proceeds when a matching approval row is in `approved` state at the
moment of execution (revalidated inside the engine).
"""
from __future__ import annotations

from typing import Any

from . import db, events
from .security import log_audit


def list_approvals(conn, ws_id: int, *, status: str | None = None, project_id: int | None = None,
                   run_id: int | None = None, limit: int = 200) -> list[dict]:
    where = ["workspace_id = ?"]
    params: list[Any] = [ws_id]
    if status and status != 'all':
        where.append("status = ?"); params.append(status)
    if project_id is not None:
        where.append("project_id = ?"); params.append(project_id)
    if run_id is not None:
        where.append("run_id = ?"); params.append(run_id)
    rows = db.rows(conn, f"SELECT * FROM approval_requests WHERE {' AND '.join(where)} ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, id DESC LIMIT ?", params + [limit])
    return [public(a) for a in rows]


def get_approval(conn, approval_id: int, ws_id: int | None = None) -> dict | None:
    row = db.row(conn, "SELECT * FROM approval_requests WHERE id = ?", (approval_id,))
    if not row or (ws_id is not None and row["workspace_id"] != ws_id):
        return None
    return row


def public(row: dict | None) -> dict | None:
    if not row:
        return None
    return {
        "id": row["id"], "workspace_id": row["workspace_id"], "project_id": row.get("project_id"),
        "run_id": row.get("run_id"), "node_id": row.get("node_id") or "", "workflow_id": row.get("workflow_id"),
        "kind": row["kind"], "title": row["title"], "action": row.get("action") or "",
        "requesting_agent": row.get("requesting_agent") or "", "reason": row.get("reason") or "",
        "inputs": db.json_load(row.get("inputs_json"), {}), "outputs": db.json_load(row.get("outputs_json"), {}),
        "evidence": db.json_load(row.get("evidence_json"), []), "risks": db.json_load(row.get("risks_json"), []),
        "affected_resources": db.json_load(row.get("affected_resources_json"), []),
        "estimated_cost": row.get("estimated_cost") or 0, "status": row["status"],
        "decision_note": row.get("decision_note") or "", "decided_by": row.get("decided_by"),
        "decided_at": row.get("decided_at"), "expires_at": row.get("expires_at"),
        "created_at": row["created_at"], "updated_at": row.get("updated_at"),
    }


def create_approval(conn, *, ws_id: int, project_id: int | None, run_id: int | None, node_id: str,
                    workflow_id: int | None, kind: str, title: str, action: str, requesting_agent: str,
                    reason: str, inputs: dict | None = None, outputs: dict | None = None,
                    evidence: list | None = None, risks: list | None = None,
                    affected_resources: list | None = None, estimated_cost: float = 0.0,
                    resume: dict | None = None) -> dict:
    now = db.utcnow()
    aid = db.insert(conn, "approval_requests", {
        "workspace_id": ws_id, "project_id": project_id, "run_id": run_id, "node_id": node_id,
        "workflow_id": workflow_id, "kind": kind, "title": title, "action": action,
        "requesting_agent": requesting_agent, "reason": reason,
        "inputs_json": db.json_dump(inputs or {}), "outputs_json": db.json_dump(outputs or {}),
        "evidence_json": db.json_dump(evidence or []), "risks_json": db.json_dump(risks or []),
        "affected_resources_json": db.json_dump(affected_resources or []),
        "estimated_cost": float(estimated_cost or 0), "status": "pending", "decision_note": "",
        "decided_by": None, "decided_at": None, "expires_at": None,
        "resume_json": db.json_dump(resume or {}), "created_at": now, "updated_at": now,
    })
    row = db.row(conn, "SELECT * FROM approval_requests WHERE id = ?", (aid,))
    events.emit(conn, ws_id, "approval.requested", f"Approval requested: {title}", project_id=project_id,
                run_id=run_id, node_id=node_id, level="warning", actor=requesting_agent or "system",
                data={"approval_id": aid, "kind": kind, "action": action})
    return public(row)  # type: ignore[return-value]


def decide(conn, approval_id: int, ws_id: int, *, decision: str, note: str, user: dict) -> dict:
    if decision not in ("approved", "rejected", "changes_requested"):
        raise ValueError("decision must be approved, rejected, or changes_requested")
    row = get_approval(conn, approval_id, ws_id)
    if not row:
        raise LookupError("Approval not found")
    if row["status"] != "pending":
        raise ValueError(f"Approval is already {row['status']}")
    now = db.utcnow()
    db.update(conn, "approval_requests", approval_id, {
        "status": decision, "decision_note": note or "", "decided_by": user["id"], "decided_at": now, "updated_at": now,
    })
    row = get_approval(conn, approval_id, ws_id)
    events.emit(conn, ws_id, "approval.decided", f"Approval {decision}: {row['title']}",
                project_id=row.get("project_id"), run_id=row.get("run_id"), node_id=row.get("node_id") or "",
                level="info" if decision == "approved" else "warning", actor=user.get("email") or user.get("name"),
                data={"approval_id": approval_id, "decision": decision, "note": note})
    log_audit(conn, {"workspace_id": ws_id, "user": user, "project_id": row.get("project_id")},
              action="approval.decide", resource_type="approval_request", resource_id=approval_id,
              summary=f"{decision}: {row['title']}", data={"decision": decision, "note": note})
    return public(row)  # type: ignore[return-value]


def is_approved(conn, approval_id: int, ws_id: int) -> bool:
    row = get_approval(conn, approval_id, ws_id)
    return bool(row and row["status"] == "approved")


def pending_for_run(conn, run_id: int) -> list[dict]:
    rows = db.rows(conn, "SELECT * FROM approval_requests WHERE run_id = ? AND status = 'pending' ORDER BY id DESC", (run_id,))
    return [public(r) for r in rows if r]  # type: ignore[misc]
