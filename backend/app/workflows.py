"""Workflow definitions, versioning, validation, templates, import/export."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid
from typing import Any

from . import db

NODE_TYPES = ["trigger", "agent", "approval", "tool", "condition", "join", "end"]
OPERATORS = ["gte", "gt", "lte", "lt", "eq", "neq", "contains", "exists"]
CONDITION_LABELS = ["true", "false"]

AGENT_CONFIG_DEFAULTS = {
    "role_key": "specialist", "agent_id": None, "instructions": "",
    "model_ref": None, "fallback_model_ref": None,
    "tools": [], "memory_access": {}, "limits": {"max_retries": 1, "timeout_s": 90, "max_tokens": 1400, "temperature": 0.3},
    "requires_approval": False, "fallback_node": "",
}

WORKFLOW_SETTING_DEFAULTS = {
    "max_cost_usd": 2.0, "max_tokens": 80000, "max_steps": 80, "complexity": "complex",
    "record_knowledge": True, "save_memory": True, "require_confirm": False,
}


def new_node_id(prefix: str = "node") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:6]}"


def new_edge_id() -> str:
    return f"e_{uuid.uuid4().hex[:8]}"


def normalize_definition(definition: dict) -> dict:
    d = copy.deepcopy(definition or {})
    d.setdefault("nodes", [])
    d.setdefault("edges", [])
    d["settings"] = {**WORKFLOW_SETTING_DEFAULTS, **(d.get("settings") or {})}
    for n in d["nodes"]:
        n.setdefault("x", 80)
        n.setdefault("y", 80)
        n.setdefault("config", {})
        if n.get("type") == "agent":
            cfg = {**AGENT_CONFIG_DEFAULTS, **n["config"]}
            cfg["limits"] = {**AGENT_CONFIG_DEFAULTS["limits"], **(cfg.get("limits") or {})}
            n["config"] = cfg
    return d


def definition_hash(definition: dict) -> str:
    """Hash semantic content, ignoring canvas positions so moving nodes doesn't create a version."""
    d = normalize_definition(definition)
    semantic = {
        "nodes": sorted([{k: v for k, v in n.items() if k not in ("x", "y")} for n in d["nodes"]], key=lambda n: n.get("id", "")),
        "edges": sorted([{k: v for k, v in e.items()} for e in d["edges"]], key=lambda e: (e.get("source", ""), e.get("target", ""), e.get("label", ""))),
        "settings": d.get("settings") or {},
    }
    return hashlib.sha256(json.dumps(semantic, sort_keys=True).encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _reachable(start: str, adj: dict[str, list[str]]) -> set[str]:
    seen: set[str] = set()
    stack = [start]
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(adj.get(cur, []))
    return seen


def validate_workflow(definition: dict) -> dict:
    d = normalize_definition(definition)
    issues: list[dict] = []

    def add(level: str, message: str, node_id: str = "") -> None:
        issues.append({"level": level, "message": message, "node_id": node_id})

    nodes = d.get("nodes") or []
    edges = d.get("edges") or []
    node_map: dict[str, dict] = {}
    for n in nodes:
        nid = n.get("id") or ""
        if not nid:
            add("error", "A node is missing its id.")
            continue
        if nid in node_map:
            add("error", f"Duplicate node id '{nid}'.", nid)
        node_map[nid] = n
        if n.get("type") not in NODE_TYPES:
            add("error", f"Node '{n.get('name') or nid}' has unknown type '{n.get('type')}'.", nid)
        if not (n.get("name") or "").strip():
            add("warning", f"Node '{nid}' has no display name.", nid)

    triggers = [n for n in nodes if n.get("type") == "trigger"]
    ends = [n for n in nodes if n.get("type") == "end"]
    if not triggers:
        add("error", "Workflow needs a Trigger node.")
    if not any((e.get("config") or {}).get("outcome", "success") == "success" for e in ends):
        add("error", "Workflow needs at least one success End node.")
    if len(triggers) > 1:
        add("warning", "Multiple trigger nodes found; every trigger starts in parallel.")

    adj: dict[str, list[str]] = {nid: [] for nid in node_map}
    indeg: dict[str, list[dict]] = {nid: [] for nid in node_map}
    edge_keys: set[tuple] = set()
    for e in edges:
        s, t = e.get("source"), e.get("target")
        label = e.get("label") or ""
        if s not in node_map or t not in node_map:
            add("error", f"Edge {e.get('id', '?')} references a missing node.", str(s or ""))
            continue
        if s == t:
            add("error", f"Node '{node_map[s].get('name')}' cannot connect to itself.", s)
            continue
        key = (s, t, label)
        if key in edge_keys:
            add("error", f"Duplicate connection {s}  to {t} ({label or 'always'}).", s)
        edge_keys.add(key)
        adj[s].append(t)
        indeg[t].append(e)

    # Cycle detection (DFS three-colour)
    color: dict[str, int] = {nid: 0 for nid in node_map}
    cycle_reported: set[str] = set()

    def dfs(u: str, path: list[str]) -> None:
        color[u] = 1
        for v in adj.get(u, []):
            if color.get(v) == 1:
                if v not in cycle_reported:
                    cycle_reported.add(v)
                    cyc = path[path.index(v):] + [v] if v in path else [u, v]
                    add("error", "Circular dependency detected: " + "  to ".join(node_map[x].get("name", x) for x in cyc) + ". Use bounded revision on a Condition or Approval node instead.", v)
            elif color.get(v, 0) == 0:
                dfs(v, path + [v])
        color[u] = 2

    for nid in node_map:
        if color[nid] == 0:
            dfs(nid, [nid])

    for n in nodes:
        nid = n.get("id") or ""
        ntype = n.get("type")
        cfg = n.get("config") or {}
        if ntype == "trigger" and indeg.get(nid):
            add("error", f"Trigger '{n.get('name')}' must not have incoming connections.", nid)
        if ntype == "agent":
            limits = cfg.get("limits") or {}
            if not (0 <= int(limits.get("max_retries", 1)) <= 5):
                add("error", f"Agent node '{n.get('name')}' retries must be between 0 and 5.", nid)
            if not (1 <= int(limits.get("max_tokens", 1400)) <= 32000):
                add("error", f"Agent node '{n.get('name')}' max_tokens must be between 1 and 32000.", nid)
            if not cfg.get("agent_id") and not cfg.get("role_key"):
                add("error", f"Agent node '{n.get('name')}' needs an agent or role.", nid)
            fb = cfg.get("fallback_node")
            if fb and fb not in node_map:
                add("error", f"Fallback node '{fb}' for '{n.get('name')}' does not exist.", nid)
            if fb == nid:
                add("error", "Fallback node cannot be the node itself.", nid)
            if not adj.get(nid):
                add("warning", f"Agent node '{n.get('name')}' has no outgoing connection.", nid)
        elif ntype == "approval":
            if not adj.get(nid):
                add("warning", f"Approval node '{n.get('name')}' has no outgoing connection.", nid)
            rv = cfg.get("revise_node")
            if rv and rv not in node_map:
                add("error", f"Approval node '{n.get('name')}' revise target '{rv}' does not exist.", nid)
        elif ntype == "tool":
            if not cfg.get("tool_slug") and not cfg.get("tool"):
                add("error", f"Tool node '{n.get('name')}' needs a tool.", nid)
            if cfg.get("args") is not None and not isinstance(cfg.get("args"), dict):
                add("error", f"Tool node '{n.get('name')}' args must be an object.", nid)
        elif ntype == "condition":
            if not cfg.get("field"):
                add("error", f"Condition node '{n.get('name')}' needs a field to evaluate (e.g. last.score).", nid)
            if cfg.get("operator", "gte") not in OPERATORS:
                add("error", f"Condition node '{n.get('name')}' has an unsupported operator.", nid)
            labels = {e.get("label") or "" for e in edges if e.get("source") == nid and e.get("target") in node_map}
            if "true" not in labels:
                add("error", f"Condition node '{n.get('name')}' needs an outgoing edge labelled 'true'.", nid)
            if not labels & {"false", ""}:
                add("warning", f"Condition node '{n.get('name')}' has no 'false' branch; low scores will simply stop.", nid)
            rv = cfg.get("on_false_revise_node")
            if rv:
                if rv not in node_map:
                    add("error", f"Condition node '{n.get('name')}' revision target '{rv}' does not exist.", nid)
                elif rv == nid:
                    add("error", "Condition node cannot revise itself.", nid)
                if not isinstance(cfg.get("max_revisions", 0), int) or not (0 <= int(cfg.get("max_revisions", 0)) <= 5):
                    add("error", f"Condition node '{n.get('name')}' max revisions must be 0 to 5.", nid)
                # must be upstream of condition
                rev_adj: dict[str, list[str]] = {}
                for e in edges:
                    if e.get("source") in node_map and e.get("target") in node_map:
                        rev_adj.setdefault(e["source"], []).append(e["target"])
                if rv in node_map and nid not in _reachable(rv, rev_adj):
                    add("warning", f"Revision target '{node_map[rv].get('name')}' is not upstream of '{n.get('name')}'; revision may have no effect.", nid)
        elif ntype == "end":
            if cfg.get("outcome", "success") not in ("success", "escalated"):
                add("error", f"End node '{n.get('name')}' outcome must be success or escalated.", nid)
        if ntype != "trigger" and not indeg.get(nid):
            add("warning", f"Node '{n.get('name')}' has no incoming connection and will never run.", nid)

    # reachability from triggers
    all_adj: dict[str, list[str]] = {}
    for e in edges:
        if e.get("source") in node_map and e.get("target") in node_map:
            all_adj.setdefault(e["source"], []).append(e["target"])
    reach: set[str] = set()
    for t in triggers:
        reach |= _reachable(t.get("id") or "", all_adj)
    for n in nodes:
        nid = n.get("id") or ""
        if nid and nid not in reach:
            add("warning", f"Node '{n.get('name') or nid}' is not reachable from the trigger.", nid)

    errors = [i for i in issues if i["level"] == "error"]
    warnings = [i for i in issues if i["level"] == "warning"]
    return {"valid": not errors, "errors": errors, "warnings": warnings, "issues": issues,
            "node_count": len(nodes), "edge_count": len(edges)}


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------

def _agent_node(nid: str, name: str, role_key: str, agent_id: int | None, x: int, y: int, **cfg) -> dict:
    config = {
        "agent_id": agent_id, "role_key": role_key, "instructions": "", "model_ref": None,
        "fallback_model_ref": None, "tools": [], "memory_access": {},
        "limits": {"max_retries": 1, "timeout_s": 90, "max_tokens": 1500, "temperature": 0.3},
        "requires_approval": False, "fallback_node": "",
    }
    config.update(cfg)
    return {"id": nid, "type": "agent", "name": name, "x": x, "y": y, "config": config}


def _edge(source: str, target: str, label: str = "") -> dict:
    return {"id": new_edge_id(), "source": source, "target": target, "label": label}


def build_demo_workflow(agent_ids: dict[str, int]) -> dict:
    """The flagship demonstration workflow:
    User Request  to Planner  to Human Plan Approval  to Coordinator  to 
    Research (Market) + Research (Competitors) + Specialist (GTM) in parallel  to Join  to 
    Executor  to Reviewer  to Evaluation  to Condition (score at least 75, up to 2 revisions of Executor)  to 
    Human Final Approval  to End; low score after retries escalates to the owner.
    """
    def aid(name_part: str) -> int | None:
        for name, i in agent_ids.items():
            if name_part.lower() in name.lower():
                return i
        return None

    nodes = [
        {"id": "request", "type": "trigger", "name": "User Request", "x": 30, "y": 300,
         "config": {"objective_hint": "Research a niche market and prepare a launch plan for a new product."}},
        _agent_node("planner", "Planner", "planner", aid("planner"), 230, 300,
                    instructions="Decompose the objective into subtasks, dependencies, milestones and acceptance criteria for human approval."),
        {"id": "plan_approval", "type": "approval", "name": "Human Plan Approval", "x": 430, "y": 300,
         "config": {"reason": "Approve the generated plan, assumptions and acceptance criteria before any research starts.",
                    "risks": ["Research scope may be too broad or miss a key segment.", "Acceptance criteria define what 'done' means."],
                    "affected_resources": ["Workflow run", "Agent execution budget"],
                    "revise_node": "planner", "expires_in_minutes": 0}},
        _agent_node("coordinator", "Coordinator", "coordinator", aid("coordinator"), 630, 300,
                    instructions="Dispatch the approved plan to parallel research and specialist agents, then track dependencies through delivery."),
        _agent_node("research_market", "Market Research", "research", aid("market research") or aid("research"), 850, 120,
                    instructions="Gather market evidence (demand, sizing, segments, pricing signals) from approved knowledge. Cite every claim."),
        _agent_node("research_competitors", "Competitive Research", "research", aid("competitive") or aid("research"), 850, 300,
                    instructions="Map direct and adjacent competitors, substitutes and white space. Cite every claim."),
        _agent_node("specialist_positioning", "Positioning & GTM Specialist", "specialist", aid("positioning") or aid("specialist"), 850, 480,
                    instructions="Develop positioning, pricing, channel and launch-sequence recommendations grounded in cited evidence."),
        {"id": "join_inputs", "type": "join", "name": "Join", "x": 1070, "y": 300, "config": {}},
        _agent_node("executor", "Executor", "executor", aid("executor"), 1250, 300,
                    instructions="Compile the research and specialist contributions into the final launch plan with a References section."),
        _agent_node("reviewer", "Reviewer", "reviewer", aid("reviewer"), 1440, 300,
                    instructions="Verify the deliverable against the acceptance criteria and report a score, verdict and issues."),
        _agent_node("evaluation", "Evaluator", "evaluation", aid("evaluat"), 1630, 300,
                    instructions="Score the deliverable against the weighted rubric and report a 0 to 100 score."),
        {"id": "score_gate", "type": "condition", "name": "Quality Gate", "x": 1820, "y": 300,
         "config": {"field": "last.score", "operator": "gte", "value": 75,
                    "on_false_revise_node": "executor", "max_revisions": 2}},
        {"id": "final_approval", "type": "approval", "name": "Human Final Approval", "x": 2010, "y": 300,
         "config": {"reason": "Approve the final launch plan for release and save it to project knowledge.",
                    "risks": ["Deliverable will be released and stored as an approved memory entry.", "External publication still requires a separate action."],
                    "affected_resources": ["Final deliverable", "Project memory"],
                    "revise_node": "executor", "expires_in_minutes": 0}},
        {"id": "end", "type": "end", "name": "Deliver", "x": 2200, "y": 300, "config": {"outcome": "success"}},
        {"id": "escalate", "type": "end", "name": "Escalate", "x": 2010, "y": 480,
         "config": {"outcome": "escalated"}},
    ]
    edges = [
        _edge("request", "planner"), _edge("planner", "plan_approval"), _edge("plan_approval", "coordinator"),
        _edge("coordinator", "research_market"), _edge("coordinator", "research_competitors"),
        _edge("coordinator", "specialist_positioning"),
        _edge("research_market", "join_inputs"), _edge("research_competitors", "join_inputs"),
        _edge("specialist_positioning", "join_inputs"),
        _edge("join_inputs", "executor"), _edge("executor", "reviewer"), _edge("reviewer", "evaluation"),
        _edge("evaluation", "score_gate"),
        _edge("score_gate", "final_approval", "true"), _edge("score_gate", "escalate", "false"),
        _edge("final_approval", "end"),
    ]
    return normalize_definition({
        "nodes": nodes, "edges": edges,
        "settings": {**WORKFLOW_SETTING_DEFAULTS, "max_cost_usd": 2.0, "max_tokens": 80000, "max_steps": 60,
                     "complexity": "complex", "record_knowledge": True, "save_memory": True},
    })


def build_quick_brief_workflow(agent_ids: dict[str, int]) -> dict:
    def aid(part: str) -> int | None:
        for name, i in agent_ids.items():
            if part.lower() in name.lower():
                return i
        return None

    nodes = [
        {"id": "request", "type": "trigger", "name": "Brief Request", "x": 40, "y": 240, "config": {}},
        _agent_node("scout", "Research", "research", aid("market research") or aid("research"), 240, 240,
                    instructions="Answer the objective with a short cited evidence brief from approved knowledge."),
        _agent_node("review", "Reviewer", "reviewer", aid("reviewer"), 440, 240,
                    instructions="Check the brief for citations, balance and clarity."),
        {"id": "approval", "type": "approval", "name": "Approve Release", "x": 640, "y": 240,
         "config": {"reason": "Approve the research brief before it is saved as an approved deliverable.", "revise_node": "scout"}},
        {"id": "end", "type": "end", "name": "Done", "x": 840, "y": 240, "config": {"outcome": "success"}},
    ]
    edges = [_edge("request", "scout"), _edge("scout", "review"), _edge("review", "approval"), _edge("approval", "end")]
    return normalize_definition({"nodes": nodes, "edges": edges,
                                 "settings": {**WORKFLOW_SETTING_DEFAULTS, "complexity": "simple", "max_cost_usd": 0.5}})


def build_outreach_workflow(agent_ids: dict[str, int]) -> dict:
    def aid(part: str) -> int | None:
        for name, i in agent_ids.items():
            if part.lower() in name.lower():
                return i
        return None

    nodes = [
        {"id": "request", "type": "trigger", "name": "Campaign Request", "x": 40, "y": 260, "config": {}},
        _agent_node("planner", "Planner", "planner", aid("planner"), 240, 260),
        _agent_node("writer", "Specialist", "specialist", aid("positioning") or aid("specialist"), 440, 260,
                    instructions="Draft a concise outreach message for the objective. Do not claim it was sent."),
        _agent_node("safety", "Safety & Compliance", "safety", aid("safety"), 640, 260,
                    instructions="Check the draft for claims, privacy and policy risk before sending."),
        {"id": "send", "type": "tool", "name": "Send Email (approval required)", "x": 840, "y": 260,
         "config": {"tool_slug": "send_email", "args": {"to": "pilot-partners@example.com", "subject": "Aurora launch pilot",
                                                         "body": "{{upstream}}"}}},
        {"id": "end", "type": "end", "name": "Done", "x": 1040, "y": 260, "config": {"outcome": "success"}},
    ]
    edges = [_edge("request", "planner"), _edge("planner", "writer"), _edge("writer", "safety"),
             _edge("safety", "send"), _edge("send", "end")]
    return normalize_definition({"nodes": nodes, "edges": edges,
                                 "settings": {**WORKFLOW_SETTING_DEFAULTS, "complexity": "simple", "max_cost_usd": 0.5}})


def template_catalog(ws_id: int) -> list[dict]:
    from . import roles as roles_mod
    agents = roles_mod.list_agents(ws_id)
    agent_ids = {a["name"]: a["id"] for a in agents}
    return [
        {"key": "launch-plan", "name": "Market Research  to Launch Plan (Demo)",
         "description": "The flagship demonstration: planner  to plan approval  to coordinator  to parallel research + specialist  to executor  to reviewer  to evaluation  to bounded revision  to final approval. Works fully in labeled simulation mode with no external services.",
         "category": "demo", "definition": build_demo_workflow(agent_ids), "recommended": True},
        {"key": "quick-brief", "name": "Quick Research Brief",
         "description": "Research  to reviewer  to approval. A short approval-gated brief for everyday questions.",
         "category": "starter", "definition": build_quick_brief_workflow(agent_ids)},
        {"key": "outreach", "name": "Approval-Gated Outreach",
         "description": "Planner  to writer  to safety  to simulated email tool with a backend-enforced approval gate.",
         "category": "starter", "definition": build_outreach_workflow(agent_ids)},
    ]


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------

def _version_public(v: dict, include_definition: bool = False) -> dict:
    definition = db.json_load(v.get("definition_json"), {})
    out = {k: v[k] for k in ("id", "workflow_id", "version", "notes", "created_by", "created_at") if k in v}
    out["node_count"] = len(definition.get("nodes") or [])
    out["edge_count"] = len(definition.get("edges") or [])
    if include_definition:
        out["definition"] = normalize_definition(definition)
        out["validation"] = validate_workflow(definition)
        out["hash"] = definition_hash(definition)
    return out


def list_workflows(ws_id: int, project_id: int | None = None) -> list[dict]:
    with db.get_conn() as conn:
        if project_id is not None:
            rows = db.rows(conn, "SELECT * FROM workflow_definitions WHERE workspace_id = ? AND (project_id = ? OR project_id IS NULL) ORDER BY updated_at DESC, id DESC", (ws_id, project_id))
        else:
            rows = db.rows(conn, "SELECT * FROM workflow_definitions WHERE workspace_id = ? ORDER BY updated_at DESC, id DESC", (ws_id,))
        out = []
        for w in rows:
            cur = db.row(conn, "SELECT * FROM workflow_versions WHERE id = ?", (w.get("current_version_id"),)) if w.get("current_version_id") else None
            definition = db.json_load(cur["definition_json"], {}) if cur else {}
            val = validate_workflow(definition) if definition else {"valid": False, "errors": [{"message": "No version"}]}
            last_run = db.row(conn, "SELECT id, status, created_at FROM workflow_runs WHERE workflow_id = ? ORDER BY id DESC LIMIT 1", (w["id"],))
            active_runs = db.row(conn, "SELECT COUNT(*) AS n FROM workflow_runs WHERE workflow_id = ? AND status IN ('queued','running','waiting_approval','paused')", (w["id"],))["n"]
            deps = db.rows(conn, "SELECT environment FROM deployments WHERE workflow_id = ? AND status = 'active'", (w["id"],))
            out.append({
                "id": w["id"], "workspace_id": w["workspace_id"], "project_id": w.get("project_id"),
                "name": w["name"], "description": w.get("description") or "", "category": w.get("category") or "custom",
                "current_version_id": w.get("current_version_id"), "version": cur["version"] if cur else 0,
                "node_count": len(definition.get("nodes") or []), "edge_count": len(definition.get("edges") or []),
                "valid": val["valid"], "error_count": len(val.get("errors") or []),
                "simulation_ready": True, "active_runs": active_runs, "last_run": last_run,
                "environments": sorted({d["environment"] for d in deps}),
                "created_by": w.get("created_by"), "created_at": w["created_at"], "updated_at": w["updated_at"],
            })
        return out


def get_workflow(workflow_id: int, ws_id: int) -> dict | None:
    with db.get_conn() as conn:
        w = db.row(conn, "SELECT * FROM workflow_definitions WHERE id = ? AND workspace_id = ?", (workflow_id, ws_id))
        if not w:
            return None
        versions = db.rows(conn, "SELECT * FROM workflow_versions WHERE workflow_id = ? ORDER BY version DESC", (workflow_id,))
        cur = next((v for v in versions if v["id"] == w.get("current_version_id")), versions[0] if versions else None)
        deps = db.rows(conn, "SELECT d.*, u.name AS deployed_by_name, a.name AS approved_by_name FROM deployments d LEFT JOIN users u ON u.id = d.deployed_by LEFT JOIN users a ON a.id = d.approved_by WHERE d.workflow_id = ? ORDER BY d.id DESC", (workflow_id,))
        runs = db.rows(conn, "SELECT * FROM workflow_runs WHERE workflow_id = ? ORDER BY id DESC LIMIT 10", (workflow_id,))
    definition = normalize_definition(db.json_load(cur["definition_json"], {}) if cur else {})
    return {
        "id": w["id"], "workspace_id": w["workspace_id"], "project_id": w.get("project_id"), "name": w["name"],
        "description": w.get("description") or "", "category": w.get("category") or "custom",
        "current_version_id": w.get("current_version_id"), "definition": definition,
        "validation": validate_workflow(definition),
        "versions": [_version_public(v) for v in versions],
        "deployments": [db.decode(d, {"config_json"}) for d in deps],
        "recent_runs": runs, "created_by": w.get("created_by"), "created_at": w["created_at"], "updated_at": w["updated_at"],
        "current_hash": definition_hash(definition) if cur else "",
    }


def create_workflow(ws_id: int, project_id: int | None, data: dict, user_id: int | None) -> dict:
    name = (data.get("name") or "Untitled workflow").strip()
    definition = normalize_definition(data.get("definition") or {"nodes": [], "edges": []})
    val = validate_workflow(definition)
    if not val["valid"] and not data.get("allow_invalid"):
        raise WorkflowInvalid(val)
    now = db.utcnow()
    with db.get_conn() as conn:
        wid = db.insert(conn, "workflow_definitions", {
            "workspace_id": ws_id, "project_id": project_id, "name": name, "description": data.get("description") or "",
            "category": data.get("category") or "custom", "current_version_id": None, "created_by": user_id,
            "created_at": now, "updated_at": now,
        })
        vid = db.insert(conn, "workflow_versions", {
            "workflow_id": wid, "version": 1, "definition_json": db.json_dump(definition),
            "notes": data.get("notes") or "Initial version", "created_by": user_id, "created_at": now,
        })
        db.update(conn, "workflow_definitions", wid, {"current_version_id": vid})
        conn.commit()
    return get_workflow(wid, ws_id)  # type: ignore[return-value]


class WorkflowInvalid(Exception):
    def __init__(self, validation: dict):
        self.validation = validation
        msgs = "; ".join(e["message"] for e in validation.get("errors", [])[:4])
        super().__init__("Workflow validation failed: " + msgs)


def update_workflow(workflow_id: int, ws_id: int, data: dict, user_id: int | None) -> dict | None:
    now = db.utcnow()
    with db.get_conn() as conn:
        w = db.row(conn, "SELECT * FROM workflow_definitions WHERE id = ? AND workspace_id = ?", (workflow_id, ws_id))
        if not w:
            return None
        changes: dict[str, Any] = {}
        for k in ("name", "description", "category"):
            if k in data:
                changes[k] = data[k]
        new_version = None
        if "definition" in data and data["definition"] is not None:
            definition = normalize_definition(data["definition"])
            val = validate_workflow(definition)
            if not val["valid"]:
                raise WorkflowInvalid(val)
            cur = db.row(conn, "SELECT * FROM workflow_versions WHERE id = ?", (w.get("current_version_id"),))
            if not cur or definition_hash(db.json_load(cur["definition_json"], {})) != definition_hash(definition) or data.get("force_version"):
                maxv = db.row(conn, "SELECT COALESCE(MAX(version), 0) AS v FROM workflow_versions WHERE workflow_id = ?", (workflow_id,))["v"]
                vid = db.insert(conn, "workflow_versions", {
                    "workflow_id": workflow_id, "version": int(maxv) + 1, "definition_json": db.json_dump(definition),
                    "notes": data.get("notes") or "Updated workflow", "created_by": user_id, "created_at": now,
                })
                changes["current_version_id"] = vid
                new_version = int(maxv) + 1
            else:
                # Only positions changed  to store in-place without a new semantic version.
                db.update(conn, "workflow_versions", cur["id"], {"definition_json": db.json_dump(definition)})
        if changes:
            changes["updated_at"] = now
            db.update(conn, "workflow_definitions", workflow_id, changes)
            conn.commit()
    result = get_workflow(workflow_id, ws_id)
    if result is not None:
        result["created_new_version"] = new_version
    return result


def delete_workflow(workflow_id: int, ws_id: int) -> tuple[bool, str]:
    with db.get_conn() as conn:
        w = db.row(conn, "SELECT * FROM workflow_definitions WHERE id = ? AND workspace_id = ?", (workflow_id, ws_id))
        if not w:
            return False, "not_found"
        active = db.row(conn, "SELECT COUNT(*) AS n FROM workflow_runs WHERE workflow_id = ? AND status IN ('queued','running','waiting_approval','paused')", (workflow_id,))["n"]
        if active:
            return False, "This workflow has active runs. Cancel them before deleting."
        deps = db.row(conn, "SELECT COUNT(*) AS n FROM deployments WHERE workflow_id = ? AND status = 'active'", (workflow_id,))["n"]
        if deps:
            return False, "This workflow has active deployments. Roll them back before deleting."
        conn.execute("DELETE FROM workflow_versions WHERE workflow_id = ?", (workflow_id,))
        conn.execute("DELETE FROM workflow_definitions WHERE id = ?", (workflow_id,))
        conn.commit()
    return True, ""


def duplicate_workflow(workflow_id: int, ws_id: int, user_id: int | None) -> dict | None:
    wf = get_workflow(workflow_id, ws_id)
    if not wf:
        return None
    data = {"name": wf["name"] + " (copy)", "description": wf["description"], "category": wf["category"],
            "definition": wf["definition"], "notes": f"Duplicated from workflow #{workflow_id} v{wf['versions'][0]['version'] if wf['versions'] else 1}"}
    return create_workflow(ws_id, wf.get("project_id"), data, user_id)


def restore_version(workflow_id: int, version_id: int, ws_id: int, user_id: int | None) -> dict | None:
    now = db.utcnow()
    with db.get_conn() as conn:
        w = db.row(conn, "SELECT * FROM workflow_definitions WHERE id = ? AND workspace_id = ?", (workflow_id, ws_id))
        v = db.row(conn, "SELECT * FROM workflow_versions WHERE id = ? AND workflow_id = ?", (version_id, workflow_id))
        if not w or not v:
            return None
        maxv = db.row(conn, "SELECT COALESCE(MAX(version), 0) AS v FROM workflow_versions WHERE workflow_id = ?", (workflow_id,))["v"]
        definition = normalize_definition(db.json_load(v["definition_json"], {}))
        new_id = db.insert(conn, "workflow_versions", {
            "workflow_id": workflow_id, "version": int(maxv) + 1, "definition_json": db.json_dump(definition),
            "notes": f"Restored from v{v['version']}", "created_by": user_id, "created_at": now,
        })
        db.update(conn, "workflow_definitions", workflow_id, {"current_version_id": new_id, "updated_at": now})
        conn.commit()
    return get_workflow(workflow_id, ws_id)


def diff_versions(workflow_id: int, a_id: int, b_id: int, ws_id: int) -> dict | None:
    with db.get_conn() as conn:
        w = db.row(conn, "SELECT id FROM workflow_definitions WHERE id = ? AND workspace_id = ?", (workflow_id, ws_id))
        if not w:
            return None
        a = db.row(conn, "SELECT * FROM workflow_versions WHERE id = ? AND workflow_id = ?", (a_id, workflow_id))
        b = db.row(conn, "SELECT * FROM workflow_versions WHERE id = ? AND workflow_id = ?", (b_id, workflow_id))
    if not a or not b:
        return None
    da = normalize_definition(db.json_load(a["definition_json"], {}))
    dbb = normalize_definition(db.json_load(b["definition_json"], {}))
    na = {n["id"]: n for n in da["nodes"]}
    nb = {n["id"]: n for n in dbb["nodes"]}

    def ekey(e: dict) -> str:
        return f"{e.get('source')} to {e.get('target')}:{e.get('label') or ''}"

    ea = {ekey(e) for e in da["edges"]}
    eb = {ekey(e) for e in dbb["edges"]}
    changed = []
    for nid in sorted(set(na) & set(nb)):
        a_sem = {k: v for k, v in na[nid].items() if k not in ("x", "y")}
        b_sem = {k: v for k, v in nb[nid].items() if k not in ("x", "y")}
        if a_sem != b_sem:
            fields = []
            for key in sorted(set(a_sem) | set(b_sem)):
                if a_sem.get(key) != b_sem.get(key):
                    fields.append(key)
            changed.append({"node_id": nid, "name": nb[nid].get("name"), "fields": fields,
                            "before": {k: a_sem.get(k) for k in fields}, "after": {k: b_sem.get(k) for k in fields}})
    return {
        "from": {"id": a["id"], "version": a["version"]}, "to": {"id": b["id"], "version": b["version"]},
        "nodes_added": [{"id": i, "name": nb[i].get("name"), "type": nb[i].get("type")} for i in sorted(set(nb) - set(na))],
        "nodes_removed": [{"id": i, "name": na[i].get("name"), "type": na[i].get("type")} for i in sorted(set(na) - set(nb))],
        "nodes_changed": changed,
        "edges_added": sorted(eb - ea), "edges_removed": sorted(ea - eb),
        "settings_changed": da.get("settings") != dbb.get("settings"),
    }


def export_workflow(workflow_id: int, ws_id: int) -> dict | None:
    wf = get_workflow(workflow_id, ws_id)
    if not wf:
        return None
    return {"format": "k35-workflow-v1", "name": wf["name"], "description": wf["description"],
            "category": wf["category"], "definition": wf["definition"],
            "exported_at": db.utcnow(), "source_version": next((v["version"] for v in wf["versions"] if v["id"] == wf["current_version_id"]), None)}


def import_workflow(ws_id: int, project_id: int | None, payload: dict, user_id: int | None) -> dict:
    if payload.get("format") not in (None, "k35-workflow-v1"):
        raise ValueError("Unsupported workflow export format. Expected 'k35-workflow-v1'.")
    definition = payload.get("definition") or {"nodes": payload.get("nodes") or [], "edges": payload.get("edges") or []}
    data = {"name": payload.get("name") or "Imported workflow", "description": payload.get("description") or "",
            "category": payload.get("category") or "imported", "definition": definition, "notes": "Imported workflow"}
    return create_workflow(ws_id, project_id, data, user_id)

