"""Bootstrap: seed a realistic workspace, demo project, roles, agents, tools,
knowledge, workflow templates, evaluation suite and a sample run history.

Idempotent - only runs when the database has no workspaces yet.
"""
from __future__ import annotations

from . import db, knowledge, roles as roles_mod, workflows as wf
from .security import encrypt_secret


def bootstrap() -> None:
    with db.get_conn() as conn:
        if db.row(conn, "SELECT id FROM workspaces LIMIT 1"):
            return
        now = db.utcnow()

        # Users (local identities for RBAC demo; no passwords/auth provider).
        admin_id = db.insert(conn, "users", {"email": "ada@k35.local", "name": "Ada Mercer", "title": "AI Platform Lead", "role": "admin", "color": "#8b5cf6", "created_at": now})
        op_id = db.insert(conn, "users", {"email": "marco@k35.local", "name": "Marco Silva", "title": "Operations Manager", "role": "operator", "color": "#22d3ee", "created_at": now})
        view_id = db.insert(conn, "users", {"email": "priya@k35.local", "name": "Priya Nandakumar", "title": "Business Reviewer", "role": "viewer", "color": "#f59e0b", "created_at": now})

        ws_id = db.insert(conn, "workspaces", {
            "name": "Northstar Labs", "slug": "northstar-labs",
            "description": "Product strategy and launch operations workspace.",
            "settings_json": db.json_dump({"default_environment": "draft", "require_approval_for_prod_deploy": True, "budget_monthly_usd": 250.0}),
            "created_by": admin_id, "created_at": now,
        })
        for uid, role in ((admin_id, "admin"), (op_id, "operator"), (view_id, "viewer")):
            db.insert(conn, "workspace_members", {"workspace_id": ws_id, "user_id": uid, "role": role})

        project_id = db.insert(conn, "projects", {
            "workspace_id": ws_id, "name": "Aurora Hydration Launch",
            "description": "Research a niche market and prepare a launch plan for a new hydration product.",
            "status": "active", "created_by": admin_id, "created_at": now,
        })

        # Model providers (simulator enabled by default; real providers preconfigured but disconnected/no key).
        db.insert(conn, "model_providers", {
            "workspace_id": ws_id, "name": "K35 Simulation Engine", "kind": "simulator", "base_url": "",
            "api_key_enc": "", "models_json": db.json_dump([{"id": "k35-sim-1", "label": "K35 Simulator 1", "tier": "any", "context": 32000, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0}]),
            "default_model": "k35-sim-1", "enabled": 1, "status": "online",
            "status_message": "Built-in labeled simulation engine. No network calls, no API key. Outputs are clearly marked simulated.",
            "latency_ms": 1, "last_checked_at": now, "created_at": now, "updated_at": now,
        })
        db.insert(conn, "model_providers", {
            "workspace_id": ws_id, "name": "OpenAI (configure)", "kind": "openai_compatible", "base_url": "https://api.openai.com/v1",
            "api_key_enc": "", "models_json": db.json_dump([
                {"id": "gpt-4o-mini", "label": "GPT-4o mini", "tier": "simple", "context": 128000, "input_cost_per_1k": 0.00015, "output_cost_per_1k": 0.0006},
                {"id": "gpt-4.1", "label": "GPT-4.1", "tier": "complex", "context": 1000000, "input_cost_per_1k": 0.002, "output_cost_per_1k": 0.008},
            ]),
            "default_model": "gpt-4o-mini", "enabled": 0, "status": "unchecked",
            "status_message": "Add an API key and run Test connection. Keys are stored encrypted on the server and never shown in the browser.",
            "latency_ms": None, "last_checked_at": None, "created_at": now, "updated_at": now,
        })
        db.insert(conn, "model_providers", {
            "workspace_id": ws_id, "name": "Local Ollama", "kind": "ollama", "base_url": "http://127.0.0.1:11434",
            "api_key_enc": "", "models_json": db.json_dump([
                {"id": "qwen2.5:7b", "label": "Qwen 2.5 7B (local)", "tier": "simple", "context": 32768, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
                {"id": "llama3.1:8b", "label": "Llama 3.1 8B (local)", "tier": "complex", "context": 131072, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
            ]),
            "default_model": "qwen2.5:7b", "enabled": 0, "status": "unchecked",
            "status_message": "Connect to a local Ollama server. No API key required.",
            "latency_ms": None, "last_checked_at": None, "created_at": now, "updated_at": now,
        })
        db.insert(conn, "model_providers", {
            "workspace_id": ws_id, "name": "Anthropic (configure)", "kind": "anthropic", "base_url": "https://api.anthropic.com",
            "api_key_enc": "", "models_json": db.json_dump([
                {"id": "claude-3-5-haiku-latest", "label": "Claude 3.5 Haiku", "tier": "simple", "context": 200000, "input_cost_per_1k": 0.0008, "output_cost_per_1k": 0.004},
                {"id": "claude-sonnet-4-20250514", "label": "Claude Sonnet 4", "tier": "complex", "context": 200000, "input_cost_per_1k": 0.003, "output_cost_per_1k": 0.015},
            ]),
            "default_model": "claude-3-5-haiku-latest", "enabled": 0, "status": "unchecked",
            "status_message": "Add an API key and run Test connection.", "latency_ms": None, "last_checked_at": None, "created_at": now, "updated_at": now,
        })

        # Role templates
        for rt in roles_mod.ROLE_TEMPLATES:
            db.insert(conn, "agent_roles", {
                "workspace_id": ws_id, "key": rt["key"], "name": rt["name"], "category": rt.get("category", "core"),
                "description": rt["description"], "system_prompt": rt["system_prompt"], "goals": rt.get("goals", ""),
                "input_schema_json": db.json_dump(rt.get("input_schema") or {}), "output_schema_json": db.json_dump(rt.get("output_schema") or {}),
                "default_tools_json": db.json_dump(rt.get("default_tools") or []),
                "memory_access_json": db.json_dump(rt.get("memory_access") or {"agent": "rw", "project": "r", "knowledge": "r"}),
                "permissions_json": db.json_dump(rt.get("permissions") or []), "requires_approval": 1 if rt.get("requires_approval") else 0,
                "is_builtin": 1, "color": rt.get("color", "#8b5cf6"), "created_at": now,
            })

        # Agent definitions
        sim = db.row(conn, "SELECT id, default_model FROM model_providers WHERE workspace_id = ? AND kind = 'simulator'", (ws_id,))
        sim_id, sim_model = sim["id"], sim["default_model"]
        agent_ids: dict[str, int] = {}
        for a in roles_mod.SEED_AGENTS:
            rt = roles_mod.ROLE_BY_KEY[a["role_key"]]
            aid = db.insert(conn, "agent_definitions", {
                "workspace_id": ws_id, "project_id": project_id, "name": a["name"], "role_key": a["role_key"],
                "description": a["description"], "system_prompt": "", "goals": rt.get("goals", ""),
                "provider_id": sim_id, "model": sim_model, "temperature": 0.2 if a["role_key"] in ("planner", "reviewer", "evaluation", "safety") else 0.4,
                "max_tokens": 1600, "timeout_s": 90, "tools_json": db.json_dump(rt.get("default_tools") or []),
                "memory_access_json": db.json_dump(rt.get("memory_access") or {}),
                "permissions_json": db.json_dump(rt.get("permissions") or []), "is_active": 1, "created_at": now, "updated_at": now,
            })
            agent_ids[a["name"]] = aid

        # Tool registry
        def tool(slug, name, kind, description, mode, perms, roles_allowed, schema, requires_approval, status="available", config=None):
            db.insert(conn, "tool_definitions", {
                "workspace_id": ws_id, "slug": slug, "name": name, "kind": kind, "description": description, "mode": mode,
                "permissions_json": db.json_dump(perms), "allowed_roles_json": db.json_dump(roles_allowed),
                "input_schema_json": db.json_dump(schema), "requires_approval": 1 if requires_approval else 0,
                "enabled": 1, "connection_status": status, "config_json": db.json_dump(config or {}), "created_at": now,
            })

        tool("knowledge_search", "Knowledge Search (RAG)", "builtin", "Search approved project documents and indexed knowledge. Returns cited snippets with provenance.", "live",
             ["knowledge:read"], ["planner", "coordinator", "research", "executor", "reviewer", "critic", "specialist", "memory", "evaluation", "safety"],
             {"type": "object", "required": ["query"], "properties": {"query": {"type": "string"}, "top_k": {"type": "integer", "default": 4}}}, False, "available")
        tool("calculator", "Calculator", "builtin", "Evaluate a safe arithmetic expression (sandboxed AST evaluator, no imports/no filesystem).", "live",
             ["compute:run"], ["planner", "research", "specialist", "executor", "evaluation"],
             {"type": "object", "required": ["expression"], "properties": {"expression": {"type": "string"}}}, False, "available")
        tool("code_execute", "Code Sandbox (restricted)", "builtin", "Restricted sandbox: evaluates a single arithmetic/math expression only. No scripts, no imports, no network, no filesystem.", "live",
             ["sandbox:run"], ["specialist", "executor", "evaluation"],
             {"type": "object", "required": ["expression"], "properties": {"expression": {"type": "string"}}}, False, "available")
        tool("http_request", "HTTP Request (guarded)", "connector", "Make an allowlisted HTTP request. SSRF guard blocks private/link-local hosts. External content is treated as untrusted data.", "live",
             ["network:read"], ["research", "executor"],
             {"type": "object", "required": ["url"], "properties": {"url": {"type": "string"}, "method": {"type": "string"}, "headers": {"type": "object"}, "body": {}}}, True, "available",
             {"allowlist_note": "Private/local addresses blocked by default"})
        tool("send_email", "Send Email (simulated connector)", "connector", "Draft/send an email through a configured provider. No live provider is configured in this demo; execution is captured and labeled simulated.", "simulated",
             ["message:send_external"], ["executor", "specialist", "coordinator"],
             {"type": "object", "required": ["to", "subject", "body"], "properties": {"to": {"type": "string"}, "subject": {"type": "string"}, "body": {"type": "string"}}}, True, "simulated")
        tool("slack_notify", "Slack Notification (simulated)", "connector", "Post a message to Slack. Simulated unless a connector is configured.", "simulated",
             ["message:send_external"], ["coordinator", "executor"],
             {"type": "object", "required": ["channel", "text"], "properties": {"channel": {"type": "string"}, "text": {"type": "string"}}}, True, "simulated")
        tool("webhook_notify", "Webhook (simulated)", "connector", "POST a payload to a webhook. Simulated unless configured.", "simulated",
             ["network:write"], ["executor", "coordinator"],
             {"type": "object", "required": ["url", "body"], "properties": {"url": {"type": "string"}, "body": {}}}, True, "simulated")
        tool("crm_lookup", "CRM Lookup (simulated)", "connector", "Read customer/account records. Returns fixture data in demo mode (labeled simulated).", "simulated",
             ["crm:read"], ["research", "specialist"],
             {"type": "object", "properties": {"query": {"type": "string"}}}, False, "simulated")
        tool("postgres_query", "PostgreSQL Query (simulated)", "connector", "Run a read-only SQL query. Demo returns fixture rows; no database is connected.", "simulated",
             ["db:read"], ["research", "specialist", "evaluation"],
             {"type": "object", "required": ["query"], "properties": {"query": {"type": "string"}}}, True, "simulated")
        tool("mcp_filesystem", "MCP Filesystem (simulated)", "mcp", "Browse files through an MCP-compatible filesystem server. Simulated in demo.", "simulated",
             ["files:read"], ["research", "executor", "specialist"],
             {"type": "object", "properties": {"path": {"type": "string"}}}, False, "simulated")
        tool("github_issues", "GitHub Issues (simulated)", "connector", "List or create GitHub issues. Simulated in demo.", "simulated",
             ["github:read"], ["planner", "executor", "specialist"],
             {"type": "object", "properties": {"repository": {"type": "string"}, "action": {"type": "string"}}}, True, "simulated")
        tool("browser_research", "Browser Research (simulated)", "connector", "Browse approved web pages. Simulated in demo (no real browsing performed).", "simulated",
             ["network:read"], ["research"],
             {"type": "object", "required": ["query"], "properties": {"query": {"type": "string"}}}, True, "simulated")
        tool("cloud_storage_upload", "Cloud Storage Upload (simulated)", "connector", "Upload a file to cloud storage. Simulated in demo; no file leaves the system.", "simulated",
             ["storage:write"], ["executor"],
             {"type": "object", "required": ["key", "content"], "properties": {"bucket": {"type": "string"}, "key": {"type": "string"}, "content": {"type": "string"}}}, True, "simulated")
        tool("vector_upsert", "Index Document to Knowledge", "builtin", "Index content into the project knowledge base (local vector index).", "live",
             ["knowledge:write"], ["memory", "executor", "coordinator"],
             {"type": "object", "required": ["title", "content"], "properties": {"title": {"type": "string"}, "content": {"type": "string"}}}, False, "available")

        conn.commit()  # release write lock before helper functions that open their own connections

        # Knowledge documents
        knowledge.ingest_document(ws_id, project_id, "Aurora Market Brief",
            "# Aurora Market Brief\n\n"
            "Aurora is a low-sugar sparkling hydration drink aimed at urban professionals aged 22 to 40. "
            "The category is growing as consumers move away from sugary soft drinks and energy drinks. "
            "Convenience-store and DTC subscription channels show the strongest early traction for similar products. "
            "Key demand drivers: health-conscious routines, afternoon energy without heavy caffeine, and portable premium packaging. "
            "Estimated serviceable segment in launch city: 180,000 consumers; realistic year-1 trial target: 3.5% (6,300 customers). "
            "Average repeat purchase window for the category is 18 days when subscription is offered.\n\n"
            "Risks: crowded shelf, price sensitivity above $3.50, and taste fatigue. Opportunity: pair hydration with light functional benefits and a calm-brand identity.",
            source_name="Internal market brief", source_kind="document", uri="workspace://docs/market-brief")
        knowledge.ingest_document(ws_id, project_id, "Competitor Landscape",
            "# Competitor Landscape\n\n"
            "Competitor A (FizzCo): strong distribution, high sugar perception, price $1.99, weak DTC. "
            "Competitor B (Hydra+): premium positioning $3.49, strong gym-channel presence, limited flavour range. "
            "Competitor C (PureSip): low-calorie, mass retail, low brand loyalty, minimal social presence. "
            "White space: premium-but-accessible ($2.80 to $3.20), low-sugar sparkling hydration with calm/productivity branding and subscription bundles. "
            "Substitutes include bottled water, cold brew, and electrolyte powders.\n\n"
            "Differentiation opportunities: transparent ingredients, recyclable can, office/workplace sampling, and a 12-pack subscription discount.",
            source_name="Competitive scan", source_kind="document", uri="workspace://docs/competitors")
        knowledge.ingest_document(ws_id, project_id, "Launch Constraints & Brand Guardrails",
            "# Launch Constraints & Brand Guardrails\n\n"
            "Budget cap for pilot launch: $45,000. No paid media commitments without human approval. "
            "Claims must avoid medical promises; use 'supports everyday hydration' language, not treatment claims. "
            "All external messages, publishes, and spend above $500 require approval. "
            "Pilot markets: one metro area first, then expand based on repeat-rate and CAC payback. "
            "Target KPIs: subscription conversion >= 4%, 30-day repeat >= 35%, CAC payback < 5 months, gross margin >= 55%.\n\n"
            "Brand tone: calm, clear, modern, evidence-based. Avoid hype and exaggerated health claims.",
            source_name="Brand & compliance guardrails", source_kind="policy", uri="workspace://docs/guardrails")
        knowledge.ingest_document(ws_id, project_id, "Customer Interview Notes",
            "# Customer Interview Notes (Pilot Research)\n\n"
            "Interviewees: 12 urban professionals, ages 24 to 39. 9/12 said they want 'less sugar than soda' but 'more interesting than water'. "
            "7/12 already buy functional drinks weekly; top complaint is 'too sweet' and 'crash after energy drinks'. "
            "Preferred price range: $2.50 to $3.25 for a can they can buy at work. Subscription interest rises when discount reaches 15%. "
            "Most trusted channels: office fridges, gym cafes, and Instagram recommendations from credible creators.\n\n"
            "Quote themes: 'I want something I can drink at 2pm without regretting it.' 'If it tastes clean and looks premium, I'd try it.'",
            source_name="Interview synthesis", source_kind="research", uri="workspace://docs/interviews")

        # Memory
        db.insert(conn, "memory_entries", {"workspace_id": ws_id, "project_id": project_id, "scope": "project", "layer": "project", "role_key": "", "agent_id": None,
            "key": "launch-goal", "content": "Primary objective: validate Aurora in one metro pilot, prove repeat purchase, then scale regionally.",
            "tags_json": db.json_dump(["launch", "goal"]), "source": "seed", "approved": 1, "version": 1, "provenance_json": db.json_dump({"seed": True}), "created_by": admin_id, "created_at": now, "updated_at": now})
        db.insert(conn, "memory_entries", {"workspace_id": ws_id, "project_id": project_id, "scope": "project", "layer": "project", "role_key": "", "agent_id": None,
            "key": "approval-rule", "content": "Human approval is required before plan execution, external messages, spend above $500, and final deliverable release.",
            "tags_json": db.json_dump(["policy", "approval"]), "source": "seed", "approved": 1, "version": 1, "provenance_json": db.json_dump({"seed": True}), "created_by": admin_id, "created_at": now, "updated_at": now})
        db.insert(conn, "memory_entries", {"workspace_id": ws_id, "project_id": project_id, "scope": "agent", "layer": "agent", "role_key": "research", "agent_id": None,
            "key": "research-style", "content": "Prefer approved workspace knowledge first. Cite every factual claim. Separate evidence from recommendation.",
            "tags_json": db.json_dump(["research", "style"]), "source": "seed", "approved": 1, "version": 1, "provenance_json": db.json_dump({"seed": True}), "created_by": admin_id, "created_at": now, "updated_at": now})

        # Approval policies
        db.insert(conn, "approval_policies", {"workspace_id": ws_id, "project_id": project_id, "scope": "workspace", "scope_id": "", "name": "External communications", "target": "tool", "action": "external_send", "requires_approval": 1,
            "config_json": db.json_dump({"tools": ["send_email", "slack_notify", "webhook_notify"]}), "enabled": 1, "created_at": now, "updated_at": now})
        db.insert(conn, "approval_policies", {"workspace_id": ws_id, "project_id": project_id, "scope": "workspace", "scope_id": "", "name": "Production deployment", "target": "deployment", "action": "deploy_production", "requires_approval": 1,
            "config_json": db.json_dump({"environments": ["production"]}), "enabled": 1, "created_at": now, "updated_at": now})
        db.insert(conn, "approval_policies", {"workspace_id": ws_id, "project_id": project_id, "scope": "workspace", "scope_id": "", "name": "Spend over $5", "target": "budget", "action": "spend", "requires_approval": 1,
            "config_json": db.json_dump({"threshold_usd": 5.0}), "enabled": 1, "created_at": now, "updated_at": now})

        conn.commit()

        # Team (demo, hybrid)
        team_members = []
        def add_member(name_part, role_key, responsibilities):
            aid = next((aid for aname, aid in agent_ids.items() if name_part.lower() in aname.lower()), None)
            team_members.append({"agent_definition_id": aid, "role_key": role_key, "responsibilities": responsibilities, "locked": False, "config": {}})
        add_member("planner", "planner", "Owns plan structure and acceptance criteria.")
        add_member("coordinator", "coordinator", "Coordinates dependencies and handoffs.")
        add_member("market research", "research", "Market evidence and sizing signals.")
        add_member("competitive research", "research", "Competitor and white-space analysis.")
        add_member("positioning", "specialist", "Positioning, pricing and GTM recommendations.")
        add_member("executor", "executor", "Compiles the final deliverable.")
        add_member("reviewer", "reviewer", "Quality/completeness review.")
        add_member("evaluator", "evaluation", "Rubric scoring.")
        conn.commit()

    # use module functions (they open their own connections)
    roles_mod.create_team(ws_id, project_id, {
        "name": "Aurora Launch Squad", "description": "Hybrid team for market research and launch planning.",
        "mode": "hybrid", "objective": "Research a niche market and prepare a launch plan for a new product.",
        "status": "confirmed", "settings": {**roles_mod.DEFAULT_TEAM_SETTINGS, "assignment_mode": "hybrid"},
        "members": team_members,
    }, admin_id)

    # Workflow
    wf_def = wf.build_demo_workflow(agent_ids)
    w = wf.create_workflow(ws_id, project_id, {
        "name": "Market Research  to Launch Plan",
        "description": "Flagship demo: plan approval, parallel research, bounded review loop, final human approval. Runs end-to-end in labeled simulation mode.",
        "category": "demo", "definition": wf_def, "notes": "Seeded demo workflow",
    }, admin_id)

    # Evaluation suite
    with db.get_conn() as conn:
        now = db.utcnow()
        db.insert(conn, "evaluation_suites", {
            "workspace_id": ws_id, "project_id": project_id, "name": "Launch Plan Quality Gate",
            "description": "Checks that the deliverable is complete, cited and actionable.",
            "workflow_id": w["id"],
            "criteria_json": db.json_dump([
                {"name": "Executive summary present", "type": "contains", "path": "deliverable_markdown", "value": "Executive Summary", "weight": 0.15},
                {"name": "References/citations present", "type": "contains", "path": "deliverable_markdown", "value": "References", "weight": 0.2},
                {"name": "Roadmap present", "type": "contains", "path": "deliverable_markdown", "value": "Roadmap", "weight": 0.15},
                {"name": "Risks documented", "type": "contains", "path": "deliverable_markdown", "value": "Risks", "weight": 0.15},
                {"name": "KPIs present", "type": "contains", "path": "deliverable_markdown", "value": "KPI", "weight": 0.15},
                {"name": "Sufficient detail", "type": "min_length", "path": "deliverable_markdown", "value": 1200, "weight": 0.2},
            ]),
            "pass_threshold": 0.75, "created_by": admin_id, "created_at": now, "updated_at": now,
        })
        conn.commit()


# Starter task workflows exposed in the chat composer. The flagship launch-plan
# workflow is created by bootstrap(); these add shorter, distinct task options.
STARTER_WORKFLOW_KEYS = ("quick-brief", "outreach")


def ensure_starter_workflows(ws_id: int, project_id: int | None = None) -> list[int]:
    """Idempotently create the short starter workflows from the template catalog."""
    created: list[int] = []
    catalog = wf.template_catalog(ws_id)
    with db.get_conn() as conn:
        existing = {r["name"] for r in db.rows(
            conn, "SELECT name FROM workflow_definitions WHERE workspace_id = ?", (ws_id,))}
        if project_id is None:
            proj = db.row(conn, "SELECT id FROM projects WHERE workspace_id = ? ORDER BY id LIMIT 1", (ws_id,))
            project_id = proj["id"] if proj else None
    for tpl in catalog:
        if tpl.get("key") not in STARTER_WORKFLOW_KEYS:
            continue
        if tpl.get("name") in existing:
            continue
        try:
            w = wf.create_workflow(ws_id, project_id, {
                "name": tpl["name"],
                "description": tpl.get("description") or "",
                "category": tpl.get("category") or "starter",
                "definition": tpl["definition"],
                "notes": "Seeded starter workflow",
            }, None)
            created.append(w["id"])
            existing.add(tpl["name"])
        except wf.WorkflowInvalid:
            # A template that fails validation must not block startup.
            continue
    return created
