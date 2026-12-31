"""K35 Orchestration Platform - FastAPI application."""
from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import approvals as approvals_mod
from . import config, db, engine, evaluations as evals, events as events_mod
from . import knowledge, providers, roles, seed, tools as tools_mod, workflows as wf
from .security import can, decrypt_secret, encrypt_secret, get_ctx, log_audit, require, user_public

app = FastAPI(title=config.APP_NAME, version=config.VERSION)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=False, allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def _startup() -> None:
    db.init_db()
    seed.bootstrap()
    # Idempotently make the curated free-model providers available on existing DBs too.
    try:
        with db.get_conn() as conn:
            ws = db.row(conn, "SELECT id FROM workspaces ORDER BY id LIMIT 1")
        if ws:
            providers.ensure_free_providers(ws["id"])
            seed.ensure_starter_workflows(ws["id"])
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def ok(data: Any = None, **extra: Any) -> dict:
    out = {"ok": True}
    if data is not None:
        out["data"] = data
    out.update(extra)
    return out


def err(message: str, status: int = 400, **extra: Any) -> HTTPException:
    return HTTPException(status_code=status, detail=message)


def _ctx(request: Request) -> dict:
    return get_ctx(request)


def _audit(ctx: dict, action: str, resource_type: str, resource_id: Any = "", summary: str = "", data: dict | None = None) -> None:
    with db.get_conn() as conn:
        log_audit(conn, ctx, action, resource_type, resource_id, summary, data)
        conn.commit()


def _role_or_400(ws_id: int, role_key: str) -> dict:
    role = roles.get_role(ws_id, role_key)
    if not role:
        raise err(f"Unknown role '{role_key}'", 404)
    return role


# ---------------------------------------------------------------------------
# Meta / auth context
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health() -> dict:
    return {
        "ok": True,
        "service": config.APP_NAME,
        "version": config.VERSION,
        "runtime": {
            "os": f"{platform.system()} {platform.release()}",
            "arch": platform.machine(),
            "python": sys.version.split()[0],
            "cpus": os.cpu_count() or 1,
        },
    }


@app.get("/api/me")
def me(request: Request) -> dict:
    ctx = _ctx(request)
    with db.get_conn() as conn:
        workspaces = db.rows(conn, "SELECT w.* FROM workspaces w JOIN workspace_members m ON m.workspace_id=w.id WHERE m.user_id=? ORDER BY w.id", (ctx["user"]["id"],))
        projects = db.rows(conn, "SELECT * FROM projects WHERE workspace_id=? ORDER BY id", (ctx["workspace_id"],))
        users = db.rows(conn, "SELECT id, email, name, title, role, color FROM users ORDER BY id")
    return ok({
        "user": user_public(ctx["user"]),
        "workspace": {k: ctx["workspace"][k] for k in ("id", "name", "slug", "description") if k in ctx["workspace"]},
        "project": {k: ctx["project"][k] for k in ("id", "name", "description", "status")} if ctx["project"] else None,
        "workspaces": workspaces,
        "projects": projects,
        "users": [user_public(u) for u in users],
        "permissions": sorted(list(user_public(ctx["user"]) ["permissions"])),
    })


@app.get("/api/overview")
def overview(request: Request) -> dict:
    ctx = _ctx(request)
    ws = ctx["workspace_id"]
    pid = ctx["project_id"]
    with db.get_conn() as conn:
        runs = db.rows(conn, "SELECT status, total_cost, total_tokens, duration_ms, simulation, created_at FROM workflow_runs WHERE workspace_id=?", (ws,))
        approvals_pending = db.row(conn, "SELECT COUNT(*) AS n FROM approval_requests WHERE workspace_id=? AND status='pending'", (ws,))["n"]
        agents = db.row(conn, "SELECT COUNT(*) AS n FROM agent_definitions WHERE workspace_id=?", (ws,))["n"]
        workflows = db.row(conn, "SELECT COUNT(*) AS n FROM workflow_definitions WHERE workspace_id=?", (ws,))["n"]
        recent_runs = db.rows(conn, """SELECT r.id, r.status, r.objective, r.created_at, r.finished_at, r.total_cost, r.total_tokens, r.simulation, r.duration_ms, w.name AS workflow_name
            FROM workflow_runs r LEFT JOIN workflow_definitions w ON w.id=r.workflow_id WHERE r.workspace_id=? ORDER BY r.id DESC LIMIT 8""", (ws,))
        recent_events = events_mod.list_events(conn, ws, limit=12)
        active = [r for r in runs if r["status"] in ("queued", "running", "waiting_approval", "paused")]
        completed = [r for r in runs if r["status"] == "completed"]
        failed = [r for r in runs if r["status"] in ("failed", "cancelled", "escalated")]
        total_cost = sum(float(r.get("total_cost") or 0) for r in runs)
        total_tokens = sum(int(r.get("total_tokens") or 0) for r in runs)
        # agent health
        agent_rows = db.rows(conn, """SELECT a.id, a.name, a.role_key, a.is_active,
            (SELECT COUNT(*) FROM tasks t JOIN workflow_runs wr ON wr.id=t.run_id WHERE t.agent_name=a.name AND t.status='completed' AND wr.workspace_id=a.workspace_id) AS completed_tasks,
            (SELECT COUNT(*) FROM tasks t JOIN workflow_runs wr ON wr.id=t.run_id WHERE t.agent_name=a.name AND t.status='failed' AND wr.workspace_id=a.workspace_id) AS failed_tasks
            FROM agent_definitions a WHERE a.workspace_id=? ORDER BY a.id""", (ws,))
        provider_status = db.rows(conn, "SELECT id, name, kind, enabled, status, status_message, default_model FROM model_providers WHERE workspace_id=? ORDER BY id", (ws,))
    return ok({
        "stats": {
            "active_runs": len(active), "completed_runs": len(completed), "failed_runs": len(failed),
            "pending_approvals": approvals_pending, "agents": agents, "workflows": workflows,
            "total_cost_usd": round(total_cost, 4), "total_tokens": total_tokens,
        },
        "recent_runs": recent_runs,
        "recent_events": recent_events,
        "agent_health": agent_rows,
        "providers": [providers.provider_public(p) for p in provider_status],
        "workspace": {"id": ctx["workspace"]["id"], "name": ctx["workspace"]["name"]},
        "project": {"id": ctx["project"]["id"], "name": ctx["project"]["name"]} if ctx["project"] else None,
    })


# ---------------------------------------------------------------------------
# Roles & Agents
# ---------------------------------------------------------------------------

@app.get('/api/roles')
def list_roles(request: Request):
    ctx = _ctx(request)
    return ok(roles.list_roles(ctx['workspace_id']))


@app.get('/api/agents')
def list_agents(request: Request, project_id: int | None = None):
    ctx = _ctx(request)
    return ok(roles.list_agents(ctx['workspace_id'], project_id=project_id))


@app.post('/api/agents')
def create_agent(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'agents:write')
    try:
        agent = roles.create_agent(ctx['workspace_id'], payload.get('project_id') or ctx['project_id'], payload)
    except ValueError as e:
        raise err(str(e))
    _audit(ctx, 'agent.create', 'agent_definition', agent['id'], f"Created agent '{agent['name']}'", {'role_key': agent['role_key']})
    return ok(agent)


@app.get('/api/agents/{agent_id}')
def get_agent(agent_id: int, request: Request):
    ctx = _ctx(request)
    agent = roles.get_agent(agent_id, ctx['workspace_id'])
    if not agent: raise err('Agent not found', 404)
    return ok(agent)


@app.put('/api/agents/{agent_id}')
def update_agent(agent_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'agents:write')
    try:
        agent = roles.update_agent(agent_id, ctx['workspace_id'], payload)
    except ValueError as e:
        raise err(str(e))
    if not agent: raise err('Agent not found', 404)
    _audit(ctx, 'agent.update', 'agent_definition', agent_id, f"Updated agent '{agent['name']}'")
    return ok(agent)


@app.delete('/api/agents/{agent_id}')
def delete_agent(agent_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'agents:write')
    agent = roles.delete_agent(agent_id, ctx['workspace_id'])
    if not agent: raise err('Agent not found', 404)
    _audit(ctx, 'agent.delete', 'agent_definition', agent_id, f"Deleted agent '{agent['name']}'")
    return ok({'deleted': agent_id})


# ---------------------------------------------------------------------------
# Teams
# ---------------------------------------------------------------------------

@app.get('/api/teams')
def list_teams(request: Request, project_id: int | None = None):
    ctx = _ctx(request)
    return ok(roles.list_teams(ctx['workspace_id'], project_id))


@app.post('/api/teams')
def create_team(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'teams:write')
    try:
        team = roles.create_team(ctx['workspace_id'], payload.get('project_id') or ctx['project_id'], payload, ctx['user']['id'])
    except ValueError as e:
        raise err(str(e))
    _audit(ctx, 'team.create', 'agent_team', team['id'], f"Created team '{team['name']}'", {'mode': team['mode'], 'members': team['member_count']})
    return ok(team)


@app.post('/api/teams/propose')
def propose_team(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request)
    objective = payload.get('objective') or ''
    return ok(roles.propose_team(ctx['workspace_id'], objective))


@app.get('/api/teams/{team_id}')
def get_team(team_id: int, request: Request):
    ctx = _ctx(request)
    team = roles.get_team(team_id, ctx['workspace_id'])
    if not team: raise err('Team not found', 404)
    return ok(team)


@app.put('/api/teams/{team_id}')
def update_team(team_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'teams:write')
    try:
        team = roles.update_team(team_id, ctx['workspace_id'], payload)
    except ValueError as e:
        raise err(str(e))
    if not team: raise err('Team not found', 404)
    _audit(ctx, 'team.update', 'agent_team', team_id, f"Updated team '{team['name']}'")
    return ok(team)


@app.delete('/api/teams/{team_id}')
def delete_team(team_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'teams:write')
    team = roles.get_team(team_id, ctx['workspace_id'])
    if not team: raise err('Team not found', 404)
    roles.delete_team(team_id, ctx['workspace_id'])
    _audit(ctx, 'team.delete', 'agent_team', team_id, f"Deleted team '{team['name']}'")
    return ok({'deleted': team_id})


@app.post('/api/teams/{team_id}/duplicate')
def duplicate_team(team_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'teams:write')
    team = roles.duplicate_team(team_id, ctx['workspace_id'], ctx['user']['id'])
    if not team: raise err('Team not found', 404)
    _audit(ctx, 'team.duplicate', 'agent_team', team['id'], f"Duplicated team '{team['name']}'")
    return ok(team)


@app.post('/api/teams/{team_id}/members')
def add_team_member(team_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'teams:write')
    try:
        team = roles.add_member(team_id, ctx['workspace_id'], payload)
    except ValueError as e:
        raise err(str(e))
    if not team: raise err('Team not found', 404)
    _audit(ctx, 'team.member_add', 'agent_team', team_id, 'Added team member', payload)
    return ok(team)


@app.put('/api/teams/{team_id}/members/{instance_id}')
def update_team_member(team_id: int, instance_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'teams:write')
    try:
        team = roles.update_member(team_id, instance_id, ctx['workspace_id'], payload)
    except ValueError as e:
        raise err(str(e))
    if not team: raise err('Team/member not found', 404)
    _audit(ctx, 'team.member_update', 'agent_team', team_id, f"Updated team member #{instance_id}")
    return ok(team)


@app.delete('/api/teams/{team_id}/members/{instance_id}')
def remove_team_member(team_id: int, instance_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'teams:write')
    team = roles.remove_member(team_id, instance_id, ctx['workspace_id'])
    if not team: raise err('Team/member not found', 404)
    _audit(ctx, 'team.member_remove', 'agent_team', team_id, f"Removed team member #{instance_id}")
    return ok(team)


@app.post('/api/teams/{team_id}/members/reorder')
def reorder_team_members(team_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'teams:write')
    order = payload.get('order') or []
    team = roles.reorder_members(team_id, ctx['workspace_id'], [int(x) for x in order])
    if not team: raise err('Team not found', 404)
    _audit(ctx, 'team.reorder', 'agent_team', team_id, 'Reordered team members', {'order': order})
    return ok(team)


@app.post('/api/teams/{team_id}/members/{instance_id}/duplicate')
def duplicate_team_member(team_id: int, instance_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'teams:write')
    team = roles.duplicate_member(team_id, instance_id, ctx['workspace_id'])
    if not team: raise err('Team/member not found', 404)
    _audit(ctx, 'team.member_duplicate', 'agent_team', team_id, f"Duplicated team member #{instance_id}")
    return ok(team)


@app.post('/api/teams/{team_id}/test')
def test_team(team_id: int, request: Request):
    ctx = _ctx(request)
    team = roles.get_team(team_id, ctx['workspace_id'])
    if not team: raise err('Team not found', 404)
    return ok(roles.test_team(team))


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------

@app.get('/api/workflows')
def list_workflows(request: Request, project_id: int | None = None):
    ctx = _ctx(request)
    return ok(wf.list_workflows(ctx['workspace_id'], project_id))


@app.get('/api/workflows/templates')
def workflow_templates(request: Request):
    ctx = _ctx(request)
    return ok(wf.template_catalog(ctx['workspace_id']))


@app.post('/api/workflows')
def create_workflow(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'workflows:write')
    try:
        workflow = wf.create_workflow(ctx['workspace_id'], payload.get('project_id') or ctx['project_id'], payload, ctx['user']['id'])
    except wf.WorkflowInvalid as e:
        raise HTTPException(status_code=422, detail={'message': str(e), 'validation': e.validation})
    except ValueError as e:
        raise err(str(e))
    _audit(ctx, 'workflow.create', 'workflow_definition', workflow['id'], f"Created workflow '{workflow['name']}'")
    return ok(workflow)


@app.post('/api/workflows/import')
def import_workflow(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'workflows:write')
    try:
        workflow = wf.import_workflow(ctx['workspace_id'], payload.get('project_id') or ctx['project_id'], payload, ctx['user']['id'])
    except Exception as e:
        raise err(str(e))
    _audit(ctx, 'workflow.import', 'workflow_definition', workflow['id'], f"Imported workflow '{workflow['name']}'")
    return ok(workflow)


@app.get('/api/workflows/{workflow_id}')
def get_workflow(workflow_id: int, request: Request):
    ctx = _ctx(request)
    workflow = wf.get_workflow(workflow_id, ctx['workspace_id'])
    if not workflow: raise err('Workflow not found', 404)
    return ok(workflow)


@app.put('/api/workflows/{workflow_id}')
def update_workflow(workflow_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'workflows:write')
    try:
        workflow = wf.update_workflow(workflow_id, ctx['workspace_id'], payload, ctx['user']['id'])
    except wf.WorkflowInvalid as e:
        raise HTTPException(status_code=422, detail={'message': str(e), 'validation': e.validation})
    except ValueError as e:
        raise err(str(e))
    if not workflow: raise err('Workflow not found', 404)
    _audit(ctx, 'workflow.update', 'workflow_definition', workflow_id, f"Updated workflow '{workflow['name']}'", {'new_version': workflow.get('created_new_version')})
    return ok(workflow)


@app.delete('/api/workflows/{workflow_id}')
def delete_workflow(workflow_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'workflows:write')
    deleted, msg = wf.delete_workflow(workflow_id, ctx['workspace_id'])
    if not deleted:
        raise err(msg or 'Workflow not found', 404 if msg == 'not_found' else 400)
    _audit(ctx, 'workflow.delete', 'workflow_definition', workflow_id, 'Deleted workflow')
    return ok({'deleted': workflow_id})


@app.post('/api/workflows/{workflow_id}/duplicate')
def duplicate_workflow(workflow_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'workflows:write')
    workflow = wf.duplicate_workflow(workflow_id, ctx['workspace_id'], ctx['user']['id'])
    if not workflow: raise err('Workflow not found', 404)
    _audit(ctx, 'workflow.duplicate', 'workflow_definition', workflow['id'], f"Duplicated workflow as '{workflow['name']}'")
    return ok(workflow)


@app.post('/api/workflows/{workflow_id}/validate')
def validate_workflow(workflow_id: int, request: Request, payload: dict = Body(default={})):
    ctx = _ctx(request)
    workflow = wf.get_workflow(workflow_id, ctx['workspace_id'])
    if not workflow: raise err('Workflow not found', 404)
    definition = payload.get('definition') or workflow['definition']
    return ok(wf.validate_workflow(definition))


@app.get('/api/workflows/{workflow_id}/versions/{version_id}')
def get_workflow_version(workflow_id: int, version_id: int, request: Request):
    ctx = _ctx(request)
    with db.get_conn() as conn:
        w = db.row(conn, 'SELECT id FROM workflow_definitions WHERE id=? AND workspace_id=?', (workflow_id, ctx['workspace_id']))
        if not w: raise err('Workflow not found', 404)
        v = db.row(conn, 'SELECT * FROM workflow_versions WHERE id=? AND workflow_id=?', (version_id, workflow_id))
        if not v: raise err('Version not found', 404)
    definition = wf.normalize_definition(db.json_load(v['definition_json'], {}))
    return ok({'id': v['id'], 'workflow_id': workflow_id, 'version': v['version'], 'notes': v.get('notes'), 'created_at': v['created_at'], 'definition': definition, 'validation': wf.validate_workflow(definition)})


@app.post('/api/workflows/{workflow_id}/versions/{version_id}/restore')
def restore_workflow_version(workflow_id: int, version_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'workflows:write')
    workflow = wf.restore_version(workflow_id, version_id, ctx['workspace_id'], ctx['user']['id'])
    if not workflow: raise err('Workflow/version not found', 404)
    _audit(ctx, 'workflow.restore_version', 'workflow_definition', workflow_id, f"Restored workflow version {version_id}")
    return ok(workflow)


@app.get('/api/workflows/{workflow_id}/diff')
def diff_workflow_versions(workflow_id: int, request: Request, a: int = Query(...), b: int = Query(...)):
    ctx = _ctx(request)
    diff = wf.diff_versions(workflow_id, a, b, ctx['workspace_id'])
    if not diff: raise err('Workflow/version not found', 404)
    return ok(diff)


@app.get('/api/workflows/{workflow_id}/export')
def export_workflow(workflow_id: int, request: Request):
    ctx = _ctx(request)
    payload = wf.export_workflow(workflow_id, ctx['workspace_id'])
    if not payload: raise err('Workflow not found', 404)
    _audit(ctx, 'workflow.export', 'workflow_definition', workflow_id, 'Exported workflow')
    return ok(payload)


# ---------------------------------------------------------------------------
# Runs / Execution
# ---------------------------------------------------------------------------

@app.get('/api/runs')
def list_runs(request: Request, project_id: int | None = None, workflow_id: int | None = None, status: str | None = None,
              limit: int = 100, include_archived: bool = False):
    ctx = _ctx(request)
    return ok(engine.list_runs(ctx['workspace_id'], project_id=project_id, workflow_id=workflow_id,
                               status=status, limit=limit, include_archived=include_archived))


@app.put('/api/runs/{run_id}')
def update_run(run_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'runs:control')
    archived = payload.get('archived')
    title = payload.get('title')
    if archived is not None and not isinstance(archived, bool):
        raise err('archived must be a boolean', 400)
    if title is not None and not isinstance(title, str):
        raise err('title must be a string', 400)
    try:
        run = engine.update_run(ctx['workspace_id'], run_id,
                                archived=archived if isinstance(archived, bool) else None,
                                title=title if isinstance(title, str) else None)
    except LookupError:
        raise err('Run not found', 404)
    _audit(ctx, 'run.update', 'workflow_run', run_id,
           f"Updated run #{run_id}" + (" (archived)" if archived else (" (unarchived)" if archived is False else "")))
    return ok(run)


@app.delete('/api/runs/{run_id}')
def delete_run(run_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'runs:control')
    try:
        engine.delete_run(ctx['workspace_id'], run_id)
    except LookupError:
        raise err('Run not found', 404)
    _audit(ctx, 'run.delete', 'workflow_run', run_id, f"Deleted run #{run_id}")
    return ok({'deleted': run_id})


@app.post('/api/runs')
def create_run(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'runs:create')
    workflow_id = payload.get('workflow_id')
    if not workflow_id:
        raise err('workflow_id is required')
    model_ref = payload.get('model_ref')
    if model_ref is not None:
        pid = model_ref.get('provider_id') if isinstance(model_ref, dict) else None
        model_name = str(model_ref.get('model') or '').strip() if isinstance(model_ref, dict) else ''
        if not isinstance(model_ref, dict) or isinstance(pid, bool) or not isinstance(pid, int) or not model_name:
            raise err('model_ref must be an object with a numeric provider_id and a non-empty model string', 400)
        ref_provider = providers.get_provider(pid)
        if not ref_provider or ref_provider.get('workspace_id') != ctx['workspace_id']:
            raise err('model_ref provider was not found in this workspace', 400)
        normalized_ref = {'provider_id': pid, 'model': model_name}
        # Preserve an explicit simulated override; the engine honors it when the
        # top-level `simulation` flag is omitted.
        if isinstance(model_ref.get('simulated'), bool):
            normalized_ref['simulated'] = model_ref['simulated']
        model_ref = normalized_ref
    try:
        run = engine.create_run(ctx['workspace_id'], payload.get('project_id') or ctx['project_id'], int(workflow_id),
            version_id=payload.get('version_id'), objective=payload.get('objective') or '', user=ctx['user'],
            simulation=payload.get('simulation'), model_ref=model_ref)
    except (LookupError, ValueError) as e:
        raise err(str(e))
    return ok(run)


@app.get('/api/runs/{run_id}')
def get_run(run_id: int, request: Request):
    ctx = _ctx(request)
    run = engine.get_run(ctx['workspace_id'], run_id)
    if not run: raise err('Run not found', 404)
    return ok(run)


@app.post('/api/runs/{run_id}/pause')
def pause_run(run_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'runs:control')
    try:
        run = engine.pause_run(ctx['workspace_id'], run_id, ctx['user'])
    except (LookupError, ValueError) as e:
        raise err(str(e))
    return ok(run)


@app.post('/api/runs/{run_id}/resume')
def resume_run(run_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'runs:control')
    try:
        run = engine.resume_run(ctx['workspace_id'], run_id, ctx['user'])
    except (LookupError, ValueError) as e:
        raise err(str(e))
    return ok(run)


@app.post('/api/runs/{run_id}/cancel')
def cancel_run(run_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'runs:control')
    try:
        run = engine.cancel_run(ctx['workspace_id'], run_id, ctx['user'])
    except (LookupError, ValueError) as e:
        raise err(str(e))
    return ok(run)


@app.post('/api/runs/{run_id}/replay')
def replay_run(run_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'runs:create')
    try:
        run = engine.replay_run(ctx['workspace_id'], run_id, ctx['user'])
    except (LookupError, ValueError) as e:
        raise err(str(e))
    return ok(run)


@app.post('/api/system/emergency-stop')
def emergency_stop(request: Request):
    ctx = _ctx(request); require(ctx['user'], 'emergency:stop')
    return ok(engine.emergency_stop_all(ctx['workspace_id'], ctx['user']))


# ---------------------------------------------------------------------------
# Approvals
# ---------------------------------------------------------------------------

@app.get('/api/approvals')
def list_approvals(request: Request, status: str | None = None, run_id: int | None = None):
    ctx = _ctx(request)
    with db.get_conn() as conn:
        items = approvals_mod.list_approvals(conn, ctx['workspace_id'], status=status, run_id=run_id)
    return ok(items)


@app.get('/api/approvals/{approval_id}')
def get_approval(approval_id: int, request: Request):
    ctx = _ctx(request)
    with db.get_conn() as conn:
        row = approvals_mod.get_approval(conn, approval_id, ctx['workspace_id'])
    if not row: raise err('Approval not found', 404)
    return ok(approvals_mod.public(row))


@app.post('/api/approvals/{approval_id}/decide')
def decide_approval(approval_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'approvals:decide')
    decision = (payload.get('decision') or '').strip().lower()
    note = payload.get('note') or ''
    with db.get_conn() as conn:
        try:
            item = approvals_mod.decide(conn, approval_id, ctx['workspace_id'], decision=decision, note=note, user=ctx['user'])
        except LookupError:
            raise err('Approval not found', 404)
        except ValueError as e:
            raise err(str(e))
        conn.commit()
    # If approved and caller asked to auto-resume, resume the run.
    resume = payload.get('resume_run')
    run_resumed = None
    if decision == 'approved' and resume and item.get('run_id'):
        try:
            run_resumed = engine.resume_run(ctx['workspace_id'], int(item['run_id']), ctx['user'])
        except Exception:
            run_resumed = None
    return ok({'approval': item, 'run': run_resumed})


# ---------------------------------------------------------------------------
# Knowledge & Memory
# ---------------------------------------------------------------------------

@app.get('/api/knowledge')
def list_knowledge(request: Request):
    ctx = _ctx(request)
    return ok(knowledge.knowledge_overview(ctx['workspace_id'], ctx['project_id']))


@app.post('/api/knowledge/search')
def search_knowledge(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request)
    query = payload.get('query') or ''
    top_k = int(payload.get('top_k') or 5)
    return ok({'query': query, 'results': knowledge.search_knowledge(ctx['workspace_id'], ctx['project_id'], query, top_k)})


@app.post('/api/knowledge/documents')
def create_document(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'knowledge:write')
    try:
        doc = knowledge.ingest_document(ctx['workspace_id'], payload.get('project_id') or ctx['project_id'],
            payload.get('title') or '', payload.get('content') or '',
            source_name=payload.get('source_name'), source_kind=payload.get('source_kind') or 'document',
            uri=payload.get('uri') or '', metadata=payload.get('metadata') or {}, created_by=ctx['user']['id'])
    except ValueError as e:
        raise err(str(e))
    _audit(ctx, 'knowledge.create', 'knowledge_document', doc['id'], f"Indexed document '{doc['title']}'", {'chunks': doc['chunks']})
    return ok(doc)


@app.put('/api/knowledge/documents/{doc_id}')
def update_document(doc_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'knowledge:write')
    try:
        doc = knowledge.replace_document(doc_id, ctx['workspace_id'], payload.get('title') or '', payload.get('content') or '', payload.get('notes') or '')
    except ValueError as e:
        raise err(str(e))
    if not doc: raise err('Document not found', 404)
    _audit(ctx, 'knowledge.update', 'knowledge_document', doc_id, f"Updated document '{doc['title']}'", {'version': doc['version']})
    return ok(doc)


@app.delete('/api/knowledge/documents/{doc_id}')
def delete_document(doc_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'knowledge:write')
    with db.get_conn() as conn:
        row = db.row(conn, "SELECT d.*, s.name AS source_name FROM knowledge_documents d JOIN knowledge_sources s ON s.id=d.source_id WHERE d.id=? AND d.workspace_id=?", (doc_id, ctx['workspace_id']))
        if not row: raise err('Document not found', 404)
        conn.execute('DELETE FROM document_chunks WHERE document_id=?', (doc_id,))
        conn.execute('DELETE FROM knowledge_documents WHERE id=?', (doc_id,))
        # delete source if empty
        remaining = db.row(conn, 'SELECT COUNT(*) AS n FROM knowledge_documents WHERE source_id=?', (row['source_id'],))['n']
        if not remaining:
            conn.execute('DELETE FROM knowledge_sources WHERE id=?', (row['source_id'],))
        conn.commit()
    _audit(ctx, 'knowledge.delete', 'knowledge_document', doc_id, f"Deleted document '{row['title']}'")
    return ok({'deleted': doc_id})


@app.get('/api/memory')
def list_memory(request: Request, layer: str | None = None):
    ctx = _ctx(request)
    return ok(knowledge.list_memory(ctx['workspace_id'], ctx['project_id'], layer=layer))


@app.post('/api/memory')
def create_memory(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'memory:write')
    try:
        mem = knowledge.add_memory(ctx['workspace_id'], payload.get('project_id') or ctx['project_id'],
            layer=payload.get('layer') or 'project', role_key=payload.get('role_key') or '',
            key=payload.get('key') or '', content=payload.get('content') or '',
            tags=payload.get('tags') or [], source=payload.get('source') or 'manual',
            approved=bool(payload.get('approved', True)), provenance=payload.get('provenance') or {},
            created_by=ctx['user']['id'])
    except ValueError as e:
        raise err(str(e))
    _audit(ctx, 'memory.create', 'memory_entry', mem['id'], f"Created memory '{mem.get('key') or mem['id']}'", {'layer': mem['layer']})
    return ok(mem)


@app.put('/api/memory/{memory_id}')
def update_memory(memory_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'memory:write')
    with db.get_conn() as conn:
        before = db.row(conn, 'SELECT * FROM memory_entries WHERE id=? AND workspace_id=?', (memory_id, ctx['workspace_id']))
    if not before: raise err('Memory entry not found', 404)
    mem = knowledge.update_memory(ctx['workspace_id'], memory_id, key=payload.get('key'), content=payload.get('content'),
                                  tags=payload.get('tags'), approved=payload.get('approved'))
    if not mem: raise err('Memory entry not found', 404)
    _audit(ctx, 'memory.update', 'memory_entry', memory_id, 'Updated memory entry', {'before': {'key': before['key'], 'content': before['content'], 'tags_json': before['tags_json'], 'approved': before['approved']}})
    return ok(mem)


@app.delete('/api/memory/{memory_id}')
def delete_memory(memory_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'memory:write')
    mem = knowledge.delete_memory(ctx['workspace_id'], memory_id)
    if not mem: raise err('Memory entry not found', 404)
    audit_id = None
    with db.get_conn() as conn:
        audit_id = log_audit(conn, ctx, 'memory.delete', 'memory_entry', memory_id, 'Deleted memory entry (soft delete, reversible)',
                             {'before': mem})
        conn.commit()
    return ok({'deleted': memory_id, 'audit_id': audit_id})


@app.post('/api/memory/{memory_id}/restore')
def restore_memory(memory_id: int, request: Request, payload: dict = Body(default={})):
    ctx = _ctx(request); require(ctx['user'], 'memory:write')
    mem = knowledge.restore_memory(ctx['workspace_id'], memory_id, payload.get('audit_id'))
    if not mem: raise err('Memory entry or audit record not found', 404)
    _audit(ctx, 'memory.restore', 'memory_entry', memory_id, 'Restored memory entry')
    return ok(mem)


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@app.get('/api/tools')
def list_tools(request: Request):
    ctx = _ctx(request)
    return ok(tools_mod.list_tools(ctx['workspace_id']))


@app.put('/api/tools/{tool_id}')
def update_tool(tool_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'tools:write')
    with db.get_conn() as conn:
        row = db.row(conn, 'SELECT * FROM tool_definitions WHERE id=? AND workspace_id=?', (tool_id, ctx['workspace_id']))
        if not row: raise err('Tool not found', 404)
        changes = {}
        for k in ('name','description','enabled','requires_approval','mode','connection_status'):
            if k in payload: changes[k] = payload[k]
        if 'allowed_roles' in payload: changes['allowed_roles_json'] = db.json_dump(payload['allowed_roles'] or [])
        if 'permissions' in payload: changes['permissions_json'] = db.json_dump(payload['permissions'] or [])
        if 'config' in payload: changes['config_json'] = db.json_dump(payload['config'] or {})
        if changes:
            db.update(conn, 'tool_definitions', tool_id, changes)
            conn.commit()
        row = db.row(conn, 'SELECT * FROM tool_definitions WHERE id=?', (tool_id,))
    _audit(ctx, 'tool.update', 'tool_definition', tool_id, f"Updated tool '{row['name']}'")
    return ok(tools_mod.public_tool(row))


@app.post('/api/tools/{tool_id}/test')
def test_tool(tool_id: int, request: Request, payload: dict = Body(default={})):
    ctx = _ctx(request); require(ctx['user'], 'tools:execute')
    with db.get_conn() as conn:
        row = db.row(conn, 'SELECT * FROM tool_definitions WHERE id=? AND workspace_id=?', (tool_id, ctx['workspace_id']))
    if not row: raise err('Tool not found', 404)
    tool = row
    args = payload.get('args') or {}
    # Provide safe default test args
    defaults = {
        'knowledge_search': {'query': payload.get('query') or 'market launch plan', 'top_k': 3},
        'calculator': {'expression': '(12500 * 0.18) + 2400'},
        'code_execute': {'expression': 'round((12500 * 0.18) + 2400, 2)'},
        'send_email': {'to': 'demo@example.com', 'subject': 'K35 test', 'body': 'This is a simulated test message.'},
        'http_request': {'url': 'https://example.com', 'method': 'GET'},
        'crm_lookup': {'query': 'pilot'},
    }
    args = {**defaults.get(tool['slug'], {}), **args}
    try:
        import asyncio
        result = asyncio.run(tools_mod.run_tool(tool, args, ctx={'workspace_id': ctx['workspace_id'], 'project_id': ctx['project_id'], 'user_id': ctx['user']['id']},
            run_id=None, node_id='', agent_name=ctx['user'].get('name') or 'user', role_key='admin', approval_id=None, idempotency_key=knowledge.new_idempotency_key('test')))
        return ok(result)
    except tools_mod.ToolBlocked as e:
        raise err(str(e), 403)
    except tools_mod.ToolError as e:
        raise err(str(e), 400)


# ---------------------------------------------------------------------------
# Providers / Models
# ---------------------------------------------------------------------------

@app.get('/api/providers')
def list_providers(request: Request):
    ctx = _ctx(request)
    return ok(providers.list_providers(ctx['workspace_id']))


@app.post('/api/providers')
def create_provider(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'settings:write')
    name = (payload.get('name') or '').strip()
    kind = (payload.get('kind') or '').strip()
    if not name or not kind: raise err('name and kind are required')
    if kind not in ('openai_compatible','openai_compatible_free','anthropic','gemini','ollama','simulator'):
        raise err('Unsupported provider kind')
    now = db.utcnow()
    models = payload.get('models')
    default_model = (payload.get('default_model') or '').strip()
    if not models:
        models = providers.default_models(kind)
        # A provider added with a custom default model (for example an OpenRouter or
        # local model ID) must expose that model in the composer, even when it is not
        # part of the generic preset catalog for its kind.
        if default_model and not any(isinstance(m, dict) and m.get('id') == default_model for m in models):
            models = [{'id': default_model, 'label': default_model, 'tier': 'any', 'context': 0,
                       'input_cost_per_1k': 0.0, 'output_cost_per_1k': 0.0}]
    default_model = default_model or (models[0]['id'] if models else '')
    api_key = payload.get('api_key') or ''
    with db.get_conn() as conn:
        pid = db.insert(conn, 'model_providers', {
            'workspace_id': ctx['workspace_id'], 'name': name, 'kind': kind,
            'base_url': (payload.get('base_url') or '').strip(), 'api_key_enc': encrypt_secret(api_key) if api_key else '',
            'models_json': db.json_dump(models), 'default_model': default_model,
            'enabled': 1 if payload.get('enabled', True) else 0, 'status': 'unchecked', 'status_message': 'Not tested yet.',
            'latency_ms': None, 'last_checked_at': None, 'created_at': now, 'updated_at': now,
        })
        conn.commit()
        row = db.row(conn, 'SELECT * FROM model_providers WHERE id=?', (pid,))
    _audit(ctx, 'provider.create', 'model_provider', pid, f"Added provider '{name}'")
    return ok(providers.provider_public(row))


@app.put('/api/providers/{provider_id}')
def update_provider(provider_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'settings:write')
    with db.get_conn() as conn:
        row = db.row(conn, 'SELECT * FROM model_providers WHERE id=? AND workspace_id=?', (provider_id, ctx['workspace_id']))
        if not row: raise err('Provider not found', 404)
        changes = {'updated_at': db.utcnow()}
        for k in ('name','kind','base_url','default_model','enabled','status_message'):
            if k in payload: changes[k] = payload[k]
        if 'models' in payload: changes['models_json'] = db.json_dump(payload['models'] or [])
        # Keep the chat composer catalog in sync when the Default model is changed to
        # a custom ID that is not in the provider's catalog yet.
        if 'default_model' in payload and not payload.get('models'):
            new_default = (payload.get('default_model') or '').strip()
            changes['default_model'] = new_default
            catalog = db.json_load(row.get('models_json'), []) or []
            if new_default and not any(isinstance(m, dict) and m.get('id') == new_default for m in catalog):
                catalog = list(catalog) + [{'id': new_default, 'label': new_default, 'tier': 'any', 'context': 0,
                                            'input_cost_per_1k': 0.0, 'output_cost_per_1k': 0.0}]
                changes['models_json'] = db.json_dump(catalog)
        if payload.get('api_key'):
            changes['api_key_enc'] = encrypt_secret(payload['api_key'])
        if payload.get('clear_api_key'):
            changes['api_key_enc'] = ''
        if 'enabled' in changes:
            changes['enabled'] = 1 if changes['enabled'] else 0
        db.update(conn, 'model_providers', provider_id, changes)
        conn.commit()
        row = db.row(conn, 'SELECT * FROM model_providers WHERE id=?', (provider_id,))
    _audit(ctx, 'provider.update', 'model_provider', provider_id, f"Updated provider '{row['name']}'")
    return ok(providers.provider_public(row))


@app.delete('/api/providers/{provider_id}')
def delete_provider(provider_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'settings:write')
    with db.get_conn() as conn:
        row = db.row(conn, 'SELECT * FROM model_providers WHERE id=? AND workspace_id=?', (provider_id, ctx['workspace_id']))
        if not row: raise err('Provider not found', 404)
        if row['kind'] == 'simulator':
            raise err('The built-in simulator cannot be deleted (you can disable it).', 400)
        conn.execute('DELETE FROM model_providers WHERE id=?', (provider_id,))
        conn.commit()
    _audit(ctx, 'provider.delete', 'model_provider', provider_id, f"Deleted provider '{row['name']}'")
    return ok({'deleted': provider_id})


@app.post('/api/providers/{provider_id}/test')
def test_provider(provider_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'settings:write')
    with db.get_conn() as conn:
        row = db.row(conn, 'SELECT * FROM model_providers WHERE id=? AND workspace_id=?', (provider_id, ctx['workspace_id']))
    if not row: raise err('Provider not found', 404)
    import asyncio
    result = asyncio.run(providers.test_provider(row))
    _audit(ctx, 'provider.test', 'model_provider', provider_id, f"Tested provider '{row['name']}'", result)
    return ok(result)


# ---------------------------------------------------------------------------
# Evaluations
# ---------------------------------------------------------------------------

@app.get('/api/evaluations/suites')
def list_eval_suites(request: Request):
    ctx = _ctx(request)
    return ok(evals.list_suites(ctx['workspace_id'], ctx['project_id']))


@app.post('/api/evaluations/suites')
def create_eval_suite(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'evaluations:write')
    try:
        suite = evals.create_suite(ctx['workspace_id'], payload.get('project_id') or ctx['project_id'], payload, ctx['user']['id'])
    except ValueError as e:
        raise err(str(e))
    _audit(ctx, 'evaluation.create_suite', 'evaluation_suite', suite['id'], f"Created evaluation suite '{suite['name']}'")
    return ok(suite)


@app.put('/api/evaluations/suites/{suite_id}')
def update_eval_suite(suite_id: int, request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'evaluations:write')
    suite = evals.update_suite(suite_id, ctx['workspace_id'], payload)
    if not suite: raise err('Suite not found', 404)
    _audit(ctx, 'evaluation.update_suite', 'evaluation_suite', suite_id, f"Updated evaluation suite '{suite['name']}'")
    return ok(suite)


@app.delete('/api/evaluations/suites/{suite_id}')
def delete_eval_suite(suite_id: int, request: Request):
    ctx = _ctx(request); require(ctx['user'], 'evaluations:write')
    if not evals.delete_suite(suite_id, ctx['workspace_id']): raise err('Suite not found', 404)
    _audit(ctx, 'evaluation.delete_suite', 'evaluation_suite', suite_id, 'Deleted evaluation suite')
    return ok({'deleted': suite_id})


@app.post('/api/evaluations/suites/{suite_id}/run')
def run_eval_suite(suite_id: int, request: Request, payload: dict = Body(default={})):
    ctx = _ctx(request); require(ctx['user'], 'evaluations:run')
    try:
        result = evals.run_suite(suite_id, ctx['workspace_id'], run_id=payload.get('run_id'), payload=payload.get('payload'))
    except LookupError as e:
        raise err(str(e), 404)
    return ok(result)


@app.get('/api/evaluations/results')
def list_eval_results(request: Request, suite_id: int | None = None, run_id: int | None = None):
    ctx = _ctx(request)
    return ok(evals.list_results_simple(ctx['workspace_id'], suite_id=suite_id, run_id=run_id))


# ---------------------------------------------------------------------------
# Deployments
# ---------------------------------------------------------------------------

@app.get('/api/deployments')
def list_deployments(request: Request, workflow_id: int | None = None):
    ctx = _ctx(request)
    with db.get_conn() as conn:
        where = ['d.workspace_id=?']
        params = [ctx['workspace_id']]
        if workflow_id:
            where.append('d.workflow_id=?'); params.append(workflow_id)
        rows = db.rows(conn, f"""
            SELECT d.*, w.name AS workflow_name, v.version AS version_number,
                   u.name AS deployed_by_name, a.name AS approved_by_name
            FROM deployments d
            LEFT JOIN workflow_definitions w ON w.id=d.workflow_id
            LEFT JOIN workflow_versions v ON v.id=d.version_id
            LEFT JOIN users u ON u.id=d.deployed_by
            LEFT JOIN users a ON a.id=d.approved_by
            WHERE {' AND '.join(where)} ORDER BY d.id DESC""", params)
    return ok(db.decode_many(rows, {'config_json'}))


@app.post('/api/deployments')
def create_deployment(request: Request, payload: dict = Body(...)):
    ctx = _ctx(request); require(ctx['user'], 'deployments:write')
    workflow_id = payload.get('workflow_id')
    version_id = payload.get('version_id')
    environment = payload.get('environment') or 'staging'
    if environment not in ('draft','testing','staging','production'):
        raise err('Invalid environment')
    if not workflow_id:
        raise err('workflow_id is required')
    with db.get_conn() as conn:
        w = db.row(conn, 'SELECT * FROM workflow_definitions WHERE id=? AND workspace_id=?', (workflow_id, ctx['workspace_id']))
        if not w: raise err('Workflow not found', 404)
        version_id = version_id or w.get('current_version_id')
        v = db.row(conn, 'SELECT * FROM workflow_versions WHERE id=? AND workflow_id=?', (version_id, workflow_id))
        if not v: raise err('Version not found', 404)
        # Validate + evaluation gate for production
        definition = wf.normalize_definition(db.json_load(v['definition_json'], {}))
        validation = wf.validate_workflow(definition)
        if not validation['valid']:
            raise err('Cannot deploy an invalid workflow version. Fix validation errors first.')
        # Production requires approval
        if environment == 'production':
            appr = db.row(conn, "SELECT * FROM approval_requests WHERE workflow_id=? AND kind='deployment' AND status='approved' ORDER BY id DESC LIMIT 1", (workflow_id,))
            # allow if payload carries an approved approval_id
            approval_id = payload.get('approval_id')
            approved = None
            if approval_id:
                approved = db.row(conn, "SELECT * FROM approval_requests WHERE id=? AND workspace_id=? AND status='approved'", (approval_id, ctx['workspace_id']))
            elif appr:
                approved = appr
            if not approved:
                # create approval request and block
                approval = approvals_mod.create_approval(conn,
                    ws_id=ctx['workspace_id'], project_id=w.get('project_id'), run_id=None, node_id='',
                    workflow_id=workflow_id, kind='deployment', title=f"Deploy '{w['name']}' v{v['version']} to production",
                    action='deploy_production', requesting_agent=ctx['user'].get('name') or 'user',
                    reason=payload.get('reason') or 'Production deployment requires human approval.',
                    inputs={'workflow': w['name'], 'version': v['version'], 'environment': environment},
                    outputs={'validation': {'valid': True, 'errors': []}},
                    evidence=[{'source': 'validation', 'preview': f"{validation['node_count']} nodes, {validation['edge_count']} edges, valid"}],
                    risks=['Production deployment affects live operations.', 'Rollback may be needed if issues are found.'],
                    affected_resources=[f"workflow:{workflow_id}", f"environment:{environment}"],
                    estimated_cost=0.0,
                    resume={'workflow_id': workflow_id, 'version_id': version_id, 'environment': environment})
                conn.commit()
                return ok({'deployment': None, 'approval_required': True, 'approval': approval})

        # evaluation gate (warn/block if suite exists and latest failing)
        suite = db.row(conn, 'SELECT * FROM evaluation_suites WHERE workspace_id=? AND workflow_id=? ORDER BY id DESC LIMIT 1', (ctx['workspace_id'], workflow_id))
        eval_result_id = None
        if suite:
            last_eval = db.row(conn, 'SELECT * FROM evaluation_results WHERE suite_id=? ORDER BY id DESC LIMIT 1', (suite['id'],))
            if last_eval:
                eval_result_id = last_eval['id']
                if not last_eval['passed'] and environment in ('staging','production'):
                    raise err(f"Latest evaluation '{suite['name']}' failed ({float(last_eval['score']):.0%}). Run and pass evaluation before deploying to {environment}.")

        now = db.utcnow()
        # mark previous active deployments for same env inactive
        conn.execute("UPDATE deployments SET status='superseded', updated_at=? WHERE workflow_id=? AND environment=? AND status='active'", (now, workflow_id, environment))
        dep_id = db.insert(conn, 'deployments', {
            'workspace_id': ctx['workspace_id'], 'project_id': w.get('project_id'), 'workflow_id': workflow_id, 'version_id': version_id,
            'environment': environment, 'status': 'active', 'config_json': db.json_dump(payload.get('config') or {}),
            'health_status': 'healthy', 'notes': payload.get('notes') or '', 'deployed_by': ctx['user']['id'],
            'approved_by': (payload.get('approval_id') and ctx['user']['id']) or None,
            'approval_id': payload.get('approval_id'), 'evaluation_result_id': eval_result_id,
            'created_at': now, 'rolled_back_at': None, 'updated_at': now,
        })
        events_mod.emit(conn, ctx['workspace_id'], 'deployment.created', f"Deployed '{w['name']}' v{v['version']} to {environment}",
                        project_id=w.get('project_id'), actor=ctx['user'].get('email'), data={'deployment_id': dep_id, 'environment': environment})
        log_audit(conn, ctx, 'deployment.create', 'deployment', dep_id, f"Deployed workflow {workflow_id} v{v['version']} to {environment}")
        conn.commit()
        row = db.row(conn, 'SELECT * FROM deployments WHERE id=?', (dep_id,))
    return ok({'deployment': db.decode(row, {'config_json'}), 'approval_required': False})


@app.post('/api/deployments/{deployment_id}/rollback')
def rollback_deployment(deployment_id: int, request: Request, payload: dict = Body(default={})):
    ctx = _ctx(request); require(ctx['user'], 'deployments:write')
    with db.get_conn() as conn:
        dep = db.row(conn, 'SELECT * FROM deployments WHERE id=? AND workspace_id=?', (deployment_id, ctx['workspace_id']))
        if not dep: raise err('Deployment not found', 404)
        if dep['status'] != 'active': raise err('Only active deployments can be rolled back')
        now = db.utcnow()
        db.update(conn, 'deployments', deployment_id, {'status': 'rolled_back', 'rolled_back_at': now, 'updated_at': now, 'health_status': 'rolled_back'})
        # reactivate previous
        prev = db.row(conn, "SELECT * FROM deployments WHERE workflow_id=? AND environment=? AND id!=? AND status='superseded' ORDER BY id DESC LIMIT 1",
                      (dep['workflow_id'], dep['environment'], deployment_id))
        if prev:
            db.update(conn, 'deployments', prev['id'], {'status': 'active', 'updated_at': now, 'health_status': 'healthy'})
        events_mod.emit(conn, ctx['workspace_id'], 'deployment.rolled_back', f"Rolled back deployment #{deployment_id} ({dep['environment']})",
                        project_id=dep.get('project_id'), actor=ctx['user'].get('email'), data={'deployment_id': deployment_id})
        log_audit(conn, ctx, 'deployment.rollback', 'deployment', deployment_id, f"Rolled back deployment {deployment_id}")
        conn.commit()
        row = db.row(conn, 'SELECT * FROM deployments WHERE id=?', (deployment_id,))
    return ok(db.decode(row, {'config_json'}))


# ---------------------------------------------------------------------------
# Events / audit / search
# ---------------------------------------------------------------------------

@app.get('/api/events')
def list_events(request: Request, run_id: int | None = None, limit: int = 200, q: str | None = None):
    ctx = _ctx(request)
    with db.get_conn() as conn:
        items = events_mod.list_events(conn, ctx['workspace_id'], run_id=run_id, limit=min(limit, 500), search=q)
    return ok(items)


@app.get('/api/audit')
def list_audit(request: Request, limit: int = 200):
    ctx = _ctx(request)
    with db.get_conn() as conn:
        rows = db.rows(conn, "SELECT a.*, u.name AS user_name FROM audit_events a LEFT JOIN users u ON u.id=a.user_id WHERE a.workspace_id=? ORDER BY a.id DESC LIMIT ?", (ctx['workspace_id'], min(limit, 500)))
    return ok(db.decode_many(rows, {'data_json'}))


@app.get('/api/search')
def search(request: Request, q: str = ''):
    ctx = _ctx(request)
    q = (q or '').strip()
    if not q:
        return ok({'workflows': [], 'agents': [], 'runs': [], 'approvals': []})
    like = f"%{q}%"
    ws = ctx['workspace_id']
    with db.get_conn() as conn:
        workflows = db.rows(conn, "SELECT id,name,description FROM workflow_definitions WHERE workspace_id=? AND (name LIKE ? OR description LIKE ?) LIMIT 8", (ws, like, like))
        agents = db.rows(conn, "SELECT id,name,role_key,description FROM agent_definitions WHERE workspace_id=? AND (name LIKE ? OR description LIKE ? OR role_key LIKE ?) LIMIT 8", (ws, like, like, like))
        runs = db.rows(conn, "SELECT id,objective,status,workflow_id FROM workflow_runs WHERE workspace_id=? AND (objective LIKE ? OR CAST(id AS TEXT)=?) ORDER BY id DESC LIMIT 8", (ws, like, q))
        approvals = db.rows(conn, "SELECT id,title,status,kind FROM approval_requests WHERE workspace_id=? AND (title LIKE ? OR action LIKE ?) ORDER BY id DESC LIMIT 8", (ws, like, like))
    return ok({'workflows': workflows, 'agents': agents, 'runs': runs, 'approvals': approvals})


# ---------------------------------------------------------------------------
# Frontend static serving (built SPA)
# ---------------------------------------------------------------------------

FRONTEND = config.FRONTEND_DIST

if FRONTEND.exists():
    assets = FRONTEND / 'assets'
    if assets.exists():
        app.mount('/assets', StaticFiles(directory=str(assets)), name='assets')

    @app.get('/{full_path:path}')
    def spa_fallback(full_path: str, request: Request):
        if full_path.startswith('api/'):
            raise HTTPException(status_code=404, detail='Not found')
        target = FRONTEND / full_path
        if full_path and target.exists() and target.is_file():
            return FileResponse(str(target))
        index = FRONTEND / 'index.html'
        if index.exists():
            return FileResponse(str(index))
        return HTMLResponse('<h1>K35</h1><p>Frontend not built. Run the frontend dev server.</p>')
else:
    @app.get('/')
    def root():
        return HTMLResponse('''<!doctype html><html><head><meta charset='utf-8'><title>K35</title>
<style>body{font-family:system-ui;background:#0b1020;color:#e8ecff;display:grid;place-items:center;min-height:100vh;margin:0}
.card{max-width:720px;padding:32px;border:1px solid #2a335a;border-radius:16px;background:#141a2f}
a{color:#8fb3ff}code{background:#0b1020;padding:2px 6px;border-radius:6px}</style></head>
<body><div class='card'><h1>K35 AI Orchestration Platform</h1>
<p>The API is running. The frontend dev server is not built/served yet.</p>
<ul>
<li>API health: <a href='/api/health'>/api/health</a></li>
<li>Overview: <a href='/api/overview'>/api/overview</a></li>
</ul>
<p>During development run the Vite app in <code>frontend/</code> and proxy <code>/api</code> to this server.</p>
</div></body></html>''')
