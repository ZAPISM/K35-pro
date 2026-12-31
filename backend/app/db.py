"""SQLite persistence layer: schema, connections, small helpers.

SQLite in WAL mode is the default embedded store so K35 runs with zero
infrastructure. All access goes through short-lived connections, which keeps the
background execution threads and the API server safe to run concurrently.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from . import config

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  title TEXT DEFAULT '',
  role TEXT NOT NULL DEFAULT 'viewer',
  color TEXT DEFAULT '#8b5cf6',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workspaces (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  slug TEXT NOT NULL UNIQUE,
  description TEXT DEFAULT '',
  settings_json TEXT DEFAULT '{}',
  created_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workspace_members (
  workspace_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL,
  role TEXT NOT NULL DEFAULT 'member',
  PRIMARY KEY (workspace_id, user_id)
);

CREATE TABLE IF NOT EXISTS projects (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  description TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'active',
  created_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_providers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  base_url TEXT DEFAULT '',
  api_key_enc TEXT DEFAULT '',
  models_json TEXT DEFAULT '[]',
  default_model TEXT DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'unchecked',
  status_message TEXT DEFAULT '',
  latency_ms INTEGER,
  last_checked_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS agent_roles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  key TEXT NOT NULL,
  name TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT 'core',
  description TEXT DEFAULT '',
  system_prompt TEXT NOT NULL,
  goals TEXT DEFAULT '',
  input_schema_json TEXT DEFAULT '{}',
  output_schema_json TEXT DEFAULT '{}',
  default_tools_json TEXT DEFAULT '[]',
  memory_access_json TEXT DEFAULT '{}',
  permissions_json TEXT DEFAULT '[]',
  requires_approval INTEGER NOT NULL DEFAULT 0,
  is_builtin INTEGER NOT NULL DEFAULT 0,
  color TEXT DEFAULT '#8b5cf6',
  created_at TEXT NOT NULL,
  UNIQUE (workspace_id, key)
);

CREATE TABLE IF NOT EXISTS agent_definitions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  name TEXT NOT NULL,
  role_key TEXT NOT NULL,
  description TEXT DEFAULT '',
  system_prompt TEXT DEFAULT '',
  goals TEXT DEFAULT '',
  provider_id INTEGER,
  model TEXT DEFAULT '',
  temperature REAL NOT NULL DEFAULT 0.3,
  max_tokens INTEGER NOT NULL DEFAULT 1200,
  timeout_s INTEGER NOT NULL DEFAULT 90,
  tools_json TEXT DEFAULT '[]',
  memory_access_json TEXT DEFAULT '{}',
  permissions_json TEXT DEFAULT '[]',
  is_active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS agent_teams (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  name TEXT NOT NULL,
  description TEXT DEFAULT '',
  mode TEXT NOT NULL DEFAULT 'manual',
  status TEXT NOT NULL DEFAULT 'draft',
  objective TEXT DEFAULT '',
  locked INTEGER NOT NULL DEFAULT 0,
  settings_json TEXT DEFAULT '{}',
  created_by INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS agent_instances (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  team_id INTEGER NOT NULL,
  position INTEGER NOT NULL DEFAULT 0,
  agent_definition_id INTEGER,
  role_key TEXT NOT NULL,
  name TEXT NOT NULL,
  responsibilities TEXT DEFAULT '',
  locked INTEGER NOT NULL DEFAULT 0,
  config_json TEXT DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS workflow_definitions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  name TEXT NOT NULL,
  description TEXT DEFAULT '',
  category TEXT DEFAULT 'custom',
  current_version_id INTEGER,
  created_by INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflow_versions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workflow_id INTEGER NOT NULL,
  version INTEGER NOT NULL,
  definition_json TEXT NOT NULL,
  notes TEXT DEFAULT '',
  created_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workflow_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  workflow_id INTEGER NOT NULL,
  version_id INTEGER NOT NULL,
  objective TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  current_node_id TEXT DEFAULT '',
  stop_reason TEXT DEFAULT '',
  state_json TEXT DEFAULT '{}',
  result_json TEXT DEFAULT '{}',
  error TEXT DEFAULT '',
  created_by INTEGER,
  approval_count INTEGER NOT NULL DEFAULT 0,
  simulation INTEGER NOT NULL DEFAULT 1,
  total_tokens INTEGER NOT NULL DEFAULT 0,
  total_cost REAL NOT NULL DEFAULT 0,
  duration_ms INTEGER NOT NULL DEFAULT 0,
  replay_of_run_id INTEGER,
  replay_of_checkpoint_id INTEGER,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL,
  workspace_id INTEGER NOT NULL,
  node_id TEXT NOT NULL,
  title TEXT NOT NULL,
  description TEXT DEFAULT '',
  agent_name TEXT DEFAULT '',
  role_key TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'pending',
  progress INTEGER NOT NULL DEFAULT 0,
  retries INTEGER NOT NULL DEFAULT 0,
  output_json TEXT DEFAULT '{}',
  error TEXT DEFAULT '',
  started_at TEXT,
  finished_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_run ON tasks(run_id);

CREATE TABLE IF NOT EXISTS task_dependencies (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL,
  task_id INTEGER NOT NULL,
  depends_on_task_id INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL,
  workspace_id INTEGER NOT NULL,
  from_agent TEXT DEFAULT '',
  to_agent TEXT DEFAULT '',
  kind TEXT DEFAULT 'handoff',
  content TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tool_definitions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  slug TEXT NOT NULL,
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'builtin',
  description TEXT DEFAULT '',
  mode TEXT NOT NULL DEFAULT 'live',
  permissions_json TEXT DEFAULT '[]',
  allowed_roles_json TEXT DEFAULT '[]',
  input_schema_json TEXT DEFAULT '{}',
  requires_approval INTEGER NOT NULL DEFAULT 0,
  enabled INTEGER NOT NULL DEFAULT 1,
  connection_status TEXT DEFAULT 'available',
  config_json TEXT DEFAULT '{}',
  created_at TEXT NOT NULL,
  UNIQUE (workspace_id, slug)
);

CREATE TABLE IF NOT EXISTS tool_executions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  run_id INTEGER,
  node_id TEXT DEFAULT '',
  tool_id INTEGER NOT NULL,
  tool_slug TEXT DEFAULT '',
  agent_name TEXT DEFAULT '',
  args_json TEXT DEFAULT '{}',
  result_json TEXT DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'success',
  error TEXT DEFAULT '',
  approval_id INTEGER,
  idempotency_key TEXT DEFAULT '',
  simulated INTEGER NOT NULL DEFAULT 0,
  duration_ms INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memory_entries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  scope TEXT NOT NULL DEFAULT 'project',
  layer TEXT NOT NULL DEFAULT 'project',
  role_key TEXT DEFAULT '',
  agent_id INTEGER,
  key TEXT DEFAULT '',
  content TEXT NOT NULL,
  tags_json TEXT DEFAULT '[]',
  source TEXT DEFAULT 'manual',
  approved INTEGER NOT NULL DEFAULT 1,
  version INTEGER NOT NULL DEFAULT 1,
  provenance_json TEXT DEFAULT '{}',
  created_by INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT,
  deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS knowledge_sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  name TEXT NOT NULL,
  kind TEXT DEFAULT 'document',
  uri TEXT DEFAULT '',
  status TEXT DEFAULT 'ready',
  version INTEGER NOT NULL DEFAULT 1,
  metadata_json TEXT DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS knowledge_documents (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  source_id INTEGER NOT NULL,
  title TEXT NOT NULL,
  content TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  checksum TEXT DEFAULT '',
  status TEXT DEFAULT 'indexed',
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS document_chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  document_id INTEGER NOT NULL,
  project_id INTEGER,
  chunk_index INTEGER NOT NULL,
  content TEXT NOT NULL,
  tokens INTEGER NOT NULL DEFAULT 0,
  vector_json TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON document_chunks(document_id);

CREATE TABLE IF NOT EXISTS approval_requests (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  run_id INTEGER,
  node_id TEXT DEFAULT '',
  workflow_id INTEGER,
  kind TEXT NOT NULL DEFAULT 'workflow',
  title TEXT NOT NULL,
  action TEXT DEFAULT '',
  requesting_agent TEXT DEFAULT '',
  reason TEXT DEFAULT '',
  inputs_json TEXT DEFAULT '{}',
  outputs_json TEXT DEFAULT '{}',
  evidence_json TEXT DEFAULT '[]',
  risks_json TEXT DEFAULT '[]',
  affected_resources_json TEXT DEFAULT '[]',
  estimated_cost REAL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'pending',
  decision_note TEXT DEFAULT '',
  decided_by INTEGER,
  decided_at TEXT,
  expires_at TEXT,
  resume_json TEXT DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS approval_policies (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  scope TEXT NOT NULL DEFAULT 'workspace',
  scope_id TEXT DEFAULT '',
  name TEXT NOT NULL,
  target TEXT DEFAULT '',
  action TEXT DEFAULT '',
  requires_approval INTEGER NOT NULL DEFAULT 1,
  config_json TEXT DEFAULT '{}',
  enabled INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS evaluation_suites (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  name TEXT NOT NULL,
  description TEXT DEFAULT '',
  workflow_id INTEGER,
  criteria_json TEXT DEFAULT '[]',
  pass_threshold REAL NOT NULL DEFAULT 0.8,
  created_by INTEGER,
  created_at TEXT NOT NULL,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS evaluation_results (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  suite_id INTEGER NOT NULL,
  run_id INTEGER,
  workflow_id INTEGER,
  version_id INTEGER,
  score REAL NOT NULL DEFAULT 0,
  passed INTEGER NOT NULL DEFAULT 0,
  criteria_results_json TEXT DEFAULT '[]',
  summary TEXT DEFAULT '',
  evaluator TEXT DEFAULT 'deterministic',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS deployments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  workflow_id INTEGER NOT NULL,
  version_id INTEGER NOT NULL,
  environment TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  config_json TEXT DEFAULT '{}',
  health_status TEXT DEFAULT 'healthy',
  notes TEXT DEFAULT '',
  deployed_by INTEGER,
  approved_by INTEGER,
  approval_id INTEGER,
  evaluation_result_id INTEGER,
  created_at TEXT NOT NULL,
  rolled_back_at TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS usage_records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  run_id INTEGER,
  node_id TEXT DEFAULT '',
  agent_name TEXT DEFAULT '',
  provider_id INTEGER,
  provider_name TEXT DEFAULT '',
  model TEXT DEFAULT '',
  simulated INTEGER NOT NULL DEFAULT 0,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  total_tokens INTEGER NOT NULL DEFAULT 0,
  cost_usd REAL NOT NULL DEFAULT 0,
  latency_ms INTEGER NOT NULL DEFAULT 0,
  status TEXT DEFAULT 'success',
  error TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER NOT NULL,
  project_id INTEGER,
  run_id INTEGER,
  node_id TEXT DEFAULT '',
  type TEXT NOT NULL,
  level TEXT NOT NULL DEFAULT 'info',
  actor TEXT DEFAULT 'system',
  message TEXT NOT NULL,
  data_json TEXT DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_run ON events(run_id);
CREATE INDEX IF NOT EXISTS idx_events_ws ON events(workspace_id, id);

CREATE TABLE IF NOT EXISTS run_checkpoints (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL,
  sequence INTEGER NOT NULL,
  label TEXT DEFAULT '',
  state_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  workspace_id INTEGER,
  project_id INTEGER,
  user_id INTEGER,
  actor TEXT DEFAULT 'system',
  action TEXT NOT NULL,
  resource_type TEXT DEFAULT '',
  resource_id TEXT DEFAULT '',
  summary TEXT DEFAULT '',
  data_json TEXT DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS run_replays (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER NOT NULL,
  source_run_id INTEGER NOT NULL,
  checkpoint_id INTEGER,
  created_by INTEGER,
  created_at TEXT NOT NULL
);
"""


def utcnow() -> str:
    """ISO-8601 UTC timestamp with a trailing Z (sortable, unambiguous)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _dict_factory(cursor: sqlite3.Cursor, row: tuple) -> dict:
    return {col[0]: row[i] for i, col in enumerate(cursor.description)}


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(config.DB_PATH), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(config.DB_PATH), timeout=30.0)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        # Lightweight additive migrations for databases created before these columns.
        run_cols = {r[1] for r in conn.execute("PRAGMA table_info(workflow_runs)").fetchall()}
        if "archived" not in run_cols:
            conn.execute("ALTER TABLE workflow_runs ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
        if "title" not in run_cols:
            conn.execute("ALTER TABLE workflow_runs ADD COLUMN title TEXT NOT NULL DEFAULT ''")
        conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        conn.commit()
    finally:
        conn.close()


def rows(conn: sqlite3.Connection, sql: str, params: tuple | list = ()) -> list[dict]:
    cur = conn.execute(sql, params)
    return [dict(r) for r in cur.fetchall()]


def row(conn: sqlite3.Connection, sql: str, params: tuple | list = ()) -> dict | None:
    cur = conn.execute(sql, params)
    r = cur.fetchone()
    return dict(r) if r else None


def json_load(value: Any, default: Any) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def json_dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def insert(conn: sqlite3.Connection, table: str, data: dict) -> int:
    cols = ", ".join(data.keys())
    marks = ", ".join("?" for _ in data)
    cur = conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(data.values()))
    return int(cur.lastrowid)


def update(conn: sqlite3.Connection, table: str, row_id: int, data: dict) -> None:
    if not data:
        return
    sets = ", ".join(f"{k} = ?" for k in data)
    conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", list(data.values()) + [row_id])


# JSON columns that should be decoded transparently when returned to API clients.
JSON_FIELDS = {
    "settings_json", "models_json", "input_schema_json", "output_schema_json", "default_tools_json",
    "memory_access_json", "permissions_json", "tools_json", "config_json", "definition_json",
    "state_json", "result_json", "output_json", "vector_json", "metadata_json", "args_json",
    "tags_json", "provenance_json", "criteria_json", "criteria_results_json", "resume_json",
    "data_json", "evidence_json", "risks_json", "affected_resources_json", "outputs_json",
    "inputs_json",
}


def decode(row_dict: dict | None, json_fields: set[str] | None = None) -> dict | None:
    if row_dict is None:
        return None
    fields = json_fields or JSON_FIELDS
    out = dict(row_dict)
    for key in list(out.keys()):
        if key in fields:
            out[key] = json_load(out[key], [] if key.endswith("s_json") and key not in {
                "state_json", "result_json", "settings_json", "config_json", "definition_json",
                "input_schema_json", "output_schema_json", "memory_access_json", "metadata_json",
                "output_json", "provenance_json", "resume_json", "data_json", "vector_json",
                "summary_json", "inputs_json", "outputs_json",
            } else {})
    return out


def decode_many(items: list[dict], json_fields: set[str] | None = None) -> list[dict]:
    return [decode(i, json_fields) or {} for i in items]

