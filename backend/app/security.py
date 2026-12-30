"""Server-side secrets, RBAC and request context.

API keys are encrypted at rest with Fernet and are never returned by any API
endpoint. Access control is enforced here and in every mutating route handler.
"""
from __future__ import annotations

import base64
import hashlib
import os
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException, Request

from . import config, db

PERMISSIONS: dict[str, set[str]] = {
    "admin": {
        "workflows:write", "teams:write", "agents:write", "runs:create", "runs:control",
        "approvals:decide", "knowledge:write", "tools:write", "tools:execute",
        "evaluations:write", "evaluations:run", "deployments:write", "deployments:approve",
        "settings:write", "memory:write", "policies:write", "emergency:stop",
    },
    "operator": {
        "workflows:write", "teams:write", "agents:write", "runs:create", "runs:control",
        "approvals:decide", "knowledge:write", "tools:execute",
        "evaluations:write", "evaluations:run", "deployments:write", "memory:write",
        "emergency:stop",
    },
    "viewer": set(),
}

ROLE_LABELS = {"admin": "Workspace Admin", "operator": "Operator", "viewer": "Viewer"}


def _fernet() -> Fernet:
    key_file = config.SECRET_FILE
    key_file.parent.mkdir(parents=True, exist_ok=True)
    if key_file.exists():
        raw = key_file.read_bytes().strip()
    else:
        env_key = os.environ.get("K35_AGENTS_SECRET_KEY")
        if env_key:
            raw = env_key.encode()
        else:
            raw = Fernet.generate_key()
            key_file.write_bytes(raw)
            try:
                os.chmod(key_file, 0o600)
            except OSError:
                pass
    # Accept either a Fernet key or an arbitrary passphrase (derived deterministically).
    try:
        return Fernet(raw)
    except Exception:
        derived = base64.urlsafe_b64encode(hashlib.sha256(raw).digest())
        return Fernet(derived)


def encrypt_secret(value: str) -> str:
    if not value:
        return ""
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str) -> str:
    if not token:
        return ""
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def can(user: dict, permission: str) -> bool:
    return permission in PERMISSIONS.get(user.get("role", "viewer"), set())


def require(user: dict, permission: str) -> None:
    if not can(user, permission):
        raise HTTPException(status_code=403, detail=f"Permission denied: your role ({user.get('role')}) lacks '{permission}'.")


def user_public(user: dict | None) -> dict | None:
    if not user:
        return None
    return {
        "id": user["id"], "email": user["email"], "name": user["name"], "title": user.get("title", ""),
        "role": user["role"], "role_label": ROLE_LABELS.get(user["role"], user["role"]),
        "color": user.get("color", "#8b5cf6"),
        "permissions": sorted(PERMISSIONS.get(user["role"], set())),
    }


def _first_workspace(conn) -> dict | None:
    return db.row(conn, "SELECT * FROM workspaces ORDER BY id LIMIT 1")


def get_ctx(request: Request) -> dict[str, Any]:
    """Resolve the acting user plus selected workspace/project from headers.

    Defaults are deterministic so the local UI works with no login screen, while
    the x-k35-User header lets you switch identities to exercise RBAC.
    """
    with db.get_conn() as conn:
        ident = request.headers.get("x-k35-user", "").strip()
        user = None
        if ident:
            if ident.isdigit():
                user = db.row(conn, "SELECT * FROM users WHERE id = ?", (int(ident),))
            else:
                user = db.row(conn, "SELECT * FROM users WHERE email = ?", (ident.lower(),))
        if not user:
            user = db.row(conn, "SELECT * FROM users ORDER BY CASE role WHEN 'admin' THEN 0 WHEN 'operator' THEN 1 ELSE 2 END, id LIMIT 1")
        if not user:
            raise HTTPException(status_code=503, detail="No users provisioned")

        ws_header = request.headers.get("x-k35-workspace", "").strip()
        workspace = None
        if ws_header:
            workspace = db.row(conn, "SELECT * FROM workspaces WHERE slug = ? OR CAST(id AS TEXT) = ?", (ws_header, ws_header))
            if workspace:
                member = db.row(conn, "SELECT * FROM workspace_members WHERE workspace_id = ? AND user_id = ?",
                                (workspace["id"], user["id"]))
                if not member:
                    workspace = None
        if not workspace:
            workspace = db.row(
                conn,
                "SELECT w.* FROM workspaces w JOIN workspace_members m ON m.workspace_id = w.id WHERE m.user_id = ? ORDER BY w.id LIMIT 1",
                (user["id"],),
            ) or _first_workspace(conn)
        if not workspace:
            raise HTTPException(status_code=503, detail="No workspace available")

        proj_header = request.headers.get("x-k35-project", "").strip()
        projects = db.rows(conn, "SELECT * FROM projects WHERE workspace_id = ? ORDER BY id", (workspace["id"],))
        project = None
        if proj_header and proj_header.lower() not in ("", "all"):
            project = next((p for p in projects if str(p["id"]) == proj_header), None)
        if not project and projects:
            project = projects[0]

        return {
            "user": user,
            "workspace": workspace,
            "workspace_id": workspace["id"],
            "project": project,
            "project_id": project["id"] if project else None,
            "projects": projects,
        }


def log_audit(conn, ctx_or_ws, action: str, resource_type: str = "", resource_id: Any = "",
              summary: str = "", data: dict | None = None, project_id: int | None = None) -> int:
    """Record an audit event. Accepts an API context dict or (workspace_id, user)."""
    if "workspace_id" in ctx_or_ws:
        ws_id = ctx_or_ws["workspace_id"]
        user = ctx_or_ws.get("user") or {}
        uid = user.get("id")
        actor = user.get("email") or "system"
        pid = ctx_or_ws.get("project_id") if project_id is None else project_id
    else:
        ws_id = int(ctx_or_ws.get("workspace_id"))
        uid = ctx_or_ws.get("user_id")
        actor = ctx_or_ws.get("actor") or "system"
        pid = project_id
    return db.insert(conn, "audit_events", {
        "workspace_id": ws_id, "project_id": pid, "user_id": uid, "actor": actor,
        "action": action, "resource_type": resource_type, "resource_id": str(resource_id or ""),
        "summary": summary, "data_json": db.json_dump(data or {}), "created_at": db.utcnow(),
    })

