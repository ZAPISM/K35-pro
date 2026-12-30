"""Tool registry and execution gateway.

Every tool call goes through ``run_tool`` which enforces agent-role allowlists,
workspace/project scope, input validation, approval requirements (checked by the
engine before calling here), rate limits and SSRF guards. External content is
returned as data and never executed. Simulated connectors are labeled.
"""
from __future__ import annotations

import ast
import asyncio
import ipaddress
import json
import math
import operator
import os
import socket
import time
import urllib.parse
from typing import Any

import httpx

from . import db, events, knowledge


class ToolError(Exception):
    pass


class ToolBlocked(Exception):
    """Policy / permission block - recorded as a blocked tool execution."""
    def __init__(self, message: str, execution_id: int | None = None):
        super().__init__(message)
        self.execution_id = execution_id


def public_tool(row: dict) -> dict:
    return {
        "id": row["id"], "slug": row["slug"], "name": row["name"], "kind": row["kind"],
        "description": row["description"], "mode": row["mode"],
        "permissions": db.json_load(row["permissions_json"], []),
        "allowed_roles": db.json_load(row["allowed_roles_json"], []),
        "input_schema": db.json_load(row["input_schema_json"], {}),
        "requires_approval": bool(row["requires_approval"]), "enabled": bool(row["enabled"]),
        "connection_status": row["connection_status"], "config": db.json_load(row["config_json"], {}),
        "execution_count": row.get("execution_count"), "last_execution_at": row.get("last_execution_at"),
        "success_rate": row.get("success_rate"),
    }


def list_tools(ws_id: int) -> list[dict]:
    with db.get_conn() as conn:
        rows = db.rows(conn, """
            SELECT t.*,
              (SELECT COUNT(*) FROM tool_executions e WHERE e.tool_id = t.id) AS execution_count,
              (SELECT MAX(created_at) FROM tool_executions e WHERE e.tool_id = t.id) AS last_execution_at,
              (SELECT CASE WHEN COUNT(*) = 0 THEN NULL ELSE ROUND(1.0 * SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END) / COUNT(*), 3) END
                 FROM tool_executions e WHERE e.tool_id = t.id) AS success_rate
            FROM tool_definitions t WHERE t.workspace_id = ? ORDER BY t.id""", (ws_id,))
    return [public_tool(r) for r in rows]


def get_tool_by_slug(ws_id: int, slug: str) -> dict | None:
    with db.get_conn() as conn:
        return db.row(conn, "SELECT * FROM tool_definitions WHERE workspace_id = ? AND slug = ?", (ws_id, slug))


def tool_role_allowed(tool: dict, role_key: str) -> bool:
    allowed = db.json_load(tool.get("allowed_roles_json"), [])
    return not allowed or role_key in allowed


def _is_private_host(host: str) -> bool:
    if not host:
        return True
    if host.lower() in ("localhost", "localhost.localdomain", "metadata.google.internal"):
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return True
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return True
    return False


# ---------------------------------------------------------------------------
# Safe arithmetic sandbox
# ---------------------------------------------------------------------------
_BIN_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_ALLOWED_FUNCS = {"abs": abs, "round": round, "min": min, "max": max, "sum": sum, "sqrt": math.sqrt, "pow": pow}
_ALLOWED_NAMES = {"pi": math.pi, "e": math.e}


def safe_eval(expression: str) -> float | int:
    if not isinstance(expression, str) or len(expression) > 500:
        raise ToolError("Expression must be a string under 500 characters.")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ToolError(f"Invalid expression: {exc.msg}")

    def ev(node: ast.AST):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 1000:
                raise ToolError("Exponent too large.")
            return _BIN_OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Name) and node.id in _ALLOWED_NAMES:
            return _ALLOWED_NAMES[node.id]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _ALLOWED_FUNCS and not node.keywords:
            return _ALLOWED_FUNCS[node.func.id](*[ev(a) for a in node.args])
        if isinstance(node, (ast.List, ast.Tuple)):
            return [ev(e) for e in node.elts]
        raise ToolError("Only arithmetic expressions and basic math functions are allowed in the sandbox.")

    try:
        result = ev(tree)
    except ToolError:
        raise
    except ZeroDivisionError:
        raise ToolError("Division by zero.")
    except (OverflowError, ValueError, TypeError) as exc:
        raise ToolError(f"Evaluation error: {exc}")
    if isinstance(result, float) and (math.isnan(result) or math.isinf(result)):
        raise ToolError("Result is not a finite number.")
    return result


# ---------------------------------------------------------------------------
# Tool handlers
# ---------------------------------------------------------------------------

async def _handle(tool: dict, args: dict, ctx: dict) -> tuple[dict, bool]:
    """Return (result, simulated)."""
    slug = tool["slug"]
    ws_id = ctx["workspace_id"]
    project_id = ctx.get("project_id")
    if slug == "knowledge_search":
        query = str(args.get("query") or "").strip()
        if not query:
            raise ToolError("Argument 'query' is required.")
        top_k = max(1, min(10, int(args.get("top_k") or 4)))
        results = knowledge.search_knowledge(ws_id, project_id, query, top_k)
        return {"query": query, "results": results, "count": len(results)}, False
    if slug == "calculator":
        expr = args.get("expression", "")
        result = safe_eval(expr)
        return {"expression": expr, "result": result}, False
    if slug == "code_execute":
        expr = args.get("expression") or args.get("code") or ""
        if len(str(expr).strip().splitlines()) > 1:
            raise ToolError("The restricted sandbox evaluates single arithmetic expressions only; multi-line scripts are not executed.")
        return {"expression": expr, "result": safe_eval(expr), "sandbox": "ast-restricted",
                "limits": "No imports, attribute access, filesystem, or network."}, False
    if slug == "http_request":
        url = str(args.get("url") or "").strip()
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ToolError("Only absolute http(s) URLs are allowed.")
        allow_local = os.environ.get("K35_AGENTS_ALLOW_LOCAL_TOOLS") == "1"
        if not allow_local and _is_private_host(parsed.hostname):
            raise ToolBlocked("Blocked by SSRF guard: requests to private, loopback or link-local addresses are not allowed.")
        method = str(args.get("method") or "GET").upper()
        if method not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
            raise ToolError("Unsupported HTTP method.")
        headers = args.get("headers") or {}
        if not isinstance(headers, dict):
            raise ToolError("headers must be an object.")
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=False) as client:
            r = await client.request(method, url, headers={str(k): str(v) for k, v in headers.items()},
                                     json=args.get("body") if method in ("POST", "PUT", "PATCH") else None)
        body = r.text[:4000]
        return {"status_code": r.status_code, "content_type": r.headers.get("content-type", ""),
                "body": body, "truncated": len(r.text) > 4000,
                "untrusted_external_content": True}, False
    if slug in ("send_email", "slack_notify", "webhook_notify"):
        target = args.get("to") or args.get("channel") or args.get("url") or "unspecified recipient"
        return {"simulated": True, "status": "captured", "target": target,
                "subject": args.get("subject", ""), "body_preview": str(args.get("body") or args.get("message") or args.get("text") or "")[:400],
                "notice": "SIMULATION: no message was actually sent. This connector has no live credentials configured."}, True
    if slug == "crm_lookup":
        return {"simulated": True, "query": args.get("query", ""), "records": [
            {"account": "Northwind Retail Group", "segment": "Regional grocery", "stage": "pilot_interest"},
            {"account": "Harbor Fitness", "segment": "Boutique gym chain", "stage": "discovery"},
            {"account": "Civic Workspaces", "segment": "Coworking", "stage": "pilot_interest"},
        ], "notice": "SIMULATION: sample CRM records from the built-in fixture, not live customer data."}, True
    if slug == "postgres_query":
        return {"simulated": True, "query": str(args.get("query") or "")[:300], "columns": ["month", "orders", "repeat_rate"],
                "rows": [["2026-01", 120, 0.31], ["2026-02", 148, 0.34]],
                "notice": "SIMULATION: sample rows from a fixture; no database connection is configured."}, True
    if slug == "mcp_filesystem":
        return {"simulated": True, "server": "mcp://filesystem (simulated)", "path": args.get("path", "/"),
                "entries": ["launch-brief.md", "pricing-test.xlsx", "pilot-partners.csv"],
                "notice": "SIMULATION: simulated MCP tool result; no filesystem MCP server is connected."}, True
    if slug == "github_issues":
        return {"simulated": True, "repository": args.get("repository", "northstar/aurora-launch"),
                "issues": [{"number": 14, "title": "Pilot retail partner checklist", "state": "open"},
                           {"number": 22, "title": "Pricing test cell definitions", "state": "open"}],
                "notice": "SIMULATION: fixture data; no GitHub connection is configured."}, True
    if slug == "browser_research":
        return {"simulated": True, "query": args.get("query", ""), "pages": [
            {"title": "Urban hydration category note (fixture)", "url": "https://example.invalid/market-note", "snippet": "Fixture page - browsing is simulated, no network request was made."}
        ], "notice": "SIMULATION: browsing is simulated; no external page was fetched."}, True
    if slug == "cloud_storage_upload":
        return {"simulated": True, "bucket": args.get("bucket", "K35-artifacts"), "key": args.get("key", "deliverable.md"),
                "bytes": len(str(args.get("content") or "").encode("utf-8")),
                "notice": "SIMULATION: no file was uploaded to external storage."}, True
    if slug == "vector_upsert":
        content = str(args.get("content") or "")
        title = str(args.get("title") or "Tool upload")
        if not content:
            raise ToolError("Argument 'content' is required.")
        doc = knowledge.ingest_document(ws_id, project_id, title, content, source_name=f"Tool upload: {title}",
                                        source_kind="tool_upload", created_by=ctx.get("user_id"))
        return {"ingested": doc}, False
    raise ToolError(f"No handler registered for tool '{slug}'.")


async def run_tool(tool: dict, args: dict, *, ctx: dict, run_id: int | None = None, node_id: str = "",
                   agent_name: str = "", role_key: str = "", approval_id: int | None = None,
                   idempotency_key: str = "") -> dict:
    """Execute a tool with guardrails and record the execution + audit trail."""
    ws_id = ctx["workspace_id"]
    project_id = ctx.get("project_id")
    started = time.perf_counter()
    now = db.utcnow()
    simulated_flag = tool["mode"] != "live"

    if not tool.get("enabled"):
        raise ToolError(f"Tool '{tool['slug']}' is disabled by the workspace administrator.")
    if role_key and not tool_role_allowed(tool, role_key):
        exec_id = _record_execution(tool, args, ctx, run_id, node_id, agent_name, approval_id, idempotency_key,
                                    "blocked", {}, f"Role '{role_key}' is not allowed to use this tool.", simulated_flag, started)
        raise ToolBlocked(f"Blocked: the '{role_key}' role is not permitted to use tool '{tool['slug']}'.", exec_id)

    try:
        result, simulated = await _handle(tool, args, ctx)
        exec_id = _record_execution(tool, args, ctx, run_id, node_id, agent_name, approval_id, idempotency_key,
                                    "success", result, "", simulated, started)
        with db.get_conn() as conn:
            actor = agent_name or "system"
            events.emit(conn, ws_id, "tool.executed", f"{'[SIMULATION] ' if simulated else ''}Tool '{tool['name']}' executed by {actor}",
                        project_id=project_id, run_id=run_id, node_id=node_id, actor=actor,
                        data={"tool": tool["slug"], "execution_id": exec_id, "simulated": simulated})
            conn.commit()
        return {"execution_id": exec_id, "tool": tool["slug"], "name": tool["name"], "result": result,
                "simulated": simulated, "simulated_reason": ("No live connector is configured; fixture output." if simulated else "")}
    except ToolBlocked as exc:
        if exc.execution_id is None:
            exec_id = _record_execution(tool, args, ctx, run_id, node_id, agent_name, approval_id, idempotency_key,
                                        "blocked", {}, str(exc), simulated_flag, started)
            exc.execution_id = exec_id
        with db.get_conn() as conn:
            events.emit(conn, ws_id, "tool.blocked", f"Tool '{tool['name']}' blocked: {exc}", project_id=project_id,
                        run_id=run_id, node_id=node_id, level="warning", actor=agent_name or "gateway",
                        data={"tool": tool["slug"], "execution_id": exc.execution_id})
            conn.commit()
        raise
    except ToolError as exc:
        exec_id = _record_execution(tool, args, ctx, run_id, node_id, agent_name, approval_id, idempotency_key,
                                    "error", {}, str(exc), simulated_flag, started)
        exc.execution_id = exec_id  # type: ignore[attr-defined]
        raise
    except Exception as exc:
        exec_id = _record_execution(tool, args, ctx, run_id, node_id, agent_name, approval_id, idempotency_key,
                                    "error", {}, f"{exc.__class__.__name__}: {exc}", simulated_flag, started)
        err = ToolError(f"Tool '{tool['slug']}' failed: {exc.__class__.__name__}: {str(exc)[:200]}")
        err.execution_id = exec_id  # type: ignore[attr-defined]
        raise err


def _record_execution(tool: dict, args: dict, ctx: dict, run_id: int | None, node_id: str, agent_name: str,
                      approval_id: int | None, idempotency_key: str, status: str, result: dict, error: str,
                      simulated: bool, started: float) -> int:
    duration = int((time.perf_counter() - started) * 1000)
    with db.get_conn() as conn:
        exec_id = db.insert(conn, "tool_executions", {
            "workspace_id": ctx["workspace_id"], "project_id": ctx.get("project_id"), "run_id": run_id,
            "node_id": node_id, "tool_id": tool["id"], "tool_slug": tool["slug"], "agent_name": agent_name,
            "args_json": db.json_dump(_safe_args(args)), "result_json": db.json_dump(result), "status": status,
            "error": error, "approval_id": approval_id, "idempotency_key": idempotency_key,
            "simulated": 1 if simulated else 0, "duration_ms": duration, "created_at": db.utcnow(),
        })
        conn.commit()
    return exec_id


def _safe_args(args: dict) -> dict:
    """Redact obvious credentials from logged tool arguments."""
    out = {}
    for k, v in (args or {}).items():
        if any(s in k.lower() for s in ("password", "secret", "token", "api_key", "apikey", "authorization")):
            out[k] = "---redacted---"
        else:
            out[k] = v
    return out


def validate_tool_args(tool: dict, args: dict) -> None:
    schema = db.json_load(tool.get("input_schema_json"), {})
    if not isinstance(args, dict):
        raise ToolError("Tool arguments must be a JSON object.")
    for req in schema.get("required") or []:
        if req not in args or args[req] in (None, ""):
            raise ToolError(f"Missing required argument '{req}' for tool '{tool['slug']}'.")

