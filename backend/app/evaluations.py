"""Evaluation engine: deterministic criteria + stored scorecards."""
from __future__ import annotations

from typing import Any

from . import db, events


def list_suites(ws_id: int, project_id: int | None = None) -> list[dict]:
    with db.get_conn() as conn:
        if project_id is not None:
            rows = db.rows(conn, "SELECT * FROM evaluation_suites WHERE workspace_id = ? AND (project_id = ? OR project_id IS NULL) ORDER BY id DESC", (ws_id, project_id))
        else:
            rows = db.rows(conn, "SELECT * FROM evaluation_suites WHERE workspace_id = ? ORDER BY id DESC", (ws_id,))
        out = []
        for r in rows:
            r = db.decode(r, {"criteria_json"})
            r["result_count"] = db.row(conn, "SELECT COUNT(*) AS n FROM evaluation_results WHERE suite_id = ?", (r["id"],))["n"]
            last = db.row(conn, "SELECT score, passed, created_at FROM evaluation_results WHERE suite_id = ? ORDER BY id DESC LIMIT 1", (r["id"],))
            r["last_result"] = last
            out.append(r)
        return out


def get_suite(conn, suite_id: int, ws_id: int) -> dict | None:
    r = db.row(conn, "SELECT * FROM evaluation_suites WHERE id = ? AND workspace_id = ?", (suite_id, ws_id))
    return db.decode(r, {"criteria_json"}) if r else None


def create_suite(ws_id: int, project_id: int | None, data: dict, user_id: int | None) -> dict:
    name = (data.get("name") or "").strip()
    if not name:
        raise ValueError("Evaluation suite name is required")
    criteria = data.get("criteria") or []
    if not isinstance(criteria, list) or not criteria:
        raise ValueError("At least one evaluation criterion is required")
    now = db.utcnow()
    with db.get_conn() as conn:
        sid = db.insert(conn, "evaluation_suites", {
            "workspace_id": ws_id, "project_id": project_id, "name": name, "description": data.get("description") or "",
            "workflow_id": data.get("workflow_id"), "criteria_json": db.json_dump(criteria),
            "pass_threshold": float(data.get("pass_threshold", 0.75)), "created_by": user_id, "created_at": now, "updated_at": now,
        })
        conn.commit()
        return get_suite(conn, sid, ws_id)  # type: ignore[return-value]


def update_suite(suite_id: int, ws_id: int, data: dict) -> dict | None:
    with db.get_conn() as conn:
        row = get_suite(conn, suite_id, ws_id)
        if not row:
            return None
        changes: dict[str, Any] = {"updated_at": db.utcnow()}
        for k in ("name", "description", "workflow_id", "pass_threshold"):
            if k in data:
                changes[k] = data[k]
        if "criteria" in data:
            changes["criteria_json"] = db.json_dump(data["criteria"] or [])
        db.update(conn, "evaluation_suites", suite_id, changes)
        conn.commit()
        return get_suite(conn, suite_id, ws_id)


def delete_suite(suite_id: int, ws_id: int) -> bool:
    with db.get_conn() as conn:
        row = db.row(conn, "SELECT id FROM evaluation_suites WHERE id = ? AND workspace_id = ?", (suite_id, ws_id))
        if not row:
            return False
        conn.execute("DELETE FROM evaluation_results WHERE suite_id = ?", (suite_id,))
        conn.execute("DELETE FROM evaluation_suites WHERE id = ?", (suite_id,))
        conn.commit()
    return True


def _get_path(data: dict, path: str) -> Any:
    cur: Any = data
    for part in (path or "").split("."):
        if not part:
            continue
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit():
            idx = int(part)
            cur = cur[idx] if 0 <= idx < len(cur) else None
        else:
            return None
    return cur


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list)):
        return db.json_dump(value)
    return str(value)


def evaluate_payload(suite: dict, payload: dict) -> dict:
    criteria = suite.get("criteria") or []
    results = []
    total_weight = 0.0
    earned = 0.0
    for c in criteria:
        ctype = c.get("type") or "contains"
        name = c.get("name") or ctype
        weight = float(c.get("weight") or 1.0)
        path = c.get("path") or "deliverable_markdown"
        expected = c.get("value")
        actual = _get_path(payload, path)
        passed = False
        detail = ""
        score = 0.0
        if ctype == "contains":
            needle = str(expected or "").lower()
            hay = _to_text(actual).lower()
            passed = bool(needle) and needle in hay
            score = 1.0 if passed else 0.0
            detail = f"looked for '{expected}' in {path}"
        elif ctype == "not_contains":
            needle = str(expected or "").lower()
            hay = _to_text(actual).lower()
            passed = bool(needle) and needle not in hay
            score = 1.0 if passed else 0.0
            detail = f"ensured '{expected}' is absent from {path}"
        elif ctype == "equals":
            passed = str(actual).strip().lower() == str(expected).strip().lower()
            score = 1.0 if passed else 0.0
            detail = f"expected {path} == {expected!r}"
        elif ctype == "min_length":
            length = len(_to_text(actual))
            threshold = int(expected or 0)
            passed = length >= threshold
            score = min(1.0, length / threshold) if threshold > 0 else 1.0
            detail = f"length {length} >= {threshold}"
        elif ctype == "max_length":
            length = len(_to_text(actual))
            threshold = int(expected or 0)
            passed = length <= threshold if threshold > 0 else True
            score = 1.0 if passed else max(0.0, 1.0 - (length - threshold) / max(threshold, 1))
            detail = f"length {length} <= {threshold}"
        elif ctype == "min_score":
            try:
                num = float(actual)
            except (TypeError, ValueError):
                num = 0.0
            threshold = float(expected or 0)
            passed = num >= threshold
            score = min(1.0, num / threshold) if threshold > 0 else 1.0
            detail = f"score {num} >= {threshold}"
        elif ctype == "regex":
            import re
            pattern = str(expected or "")
            hay = _to_text(actual)
            passed = bool(pattern) and re.search(pattern, hay, re.I | re.S) is not None
            score = 1.0 if passed else 0.0
            detail = f"regex /{pattern}/ on {path}"
        elif ctype == "has_citations":
            hay = _to_text(actual)
            import re
            count = len(re.findall(r"\[\d+\]", hay))
            threshold = int(expected or 1)
            passed = count >= threshold
            score = min(1.0, count / threshold) if threshold else 1.0
            detail = f"found {count} citation marker(s), need >= {threshold}"
        else:
            detail = f"unknown criterion type '{ctype}'"
            passed = False
            score = 0.0
        total_weight += weight
        earned += score * weight
        results.append({"name": name, "type": ctype, "path": path, "expected": expected, "actual_preview": _to_text(actual)[:180],
                        "passed": passed, "score": round(score, 4), "weight": weight, "detail": detail})
    overall = (earned / total_weight) if total_weight > 0 else 0.0
    passed = overall >= float(suite.get("pass_threshold") or 0.75)
    return {
        "score": round(overall, 4), "passed": passed, "criteria_results": results,
        "summary": f"{sum(1 for r in results if r['passed'])}/{len(results)} criteria passed - score {overall:.0%} (threshold {float(suite.get('pass_threshold') or 0.75):.0%})",
        "evaluator": "deterministic-rubric",
    }


def run_suite(suite_id: int, ws_id: int, *, run_id: int | None = None, payload: dict | None = None) -> dict:
    with db.get_conn() as conn:
        suite = get_suite(conn, suite_id, ws_id)
        if not suite:
            raise LookupError("Evaluation suite not found")
        run = db.row(conn, "SELECT * FROM workflow_runs WHERE id = ? AND workspace_id = ?", (run_id, ws_id)) if run_id else None
        if payload is None:
            payload = db.json_load(run["result_json"], {}) if run else {}
        result = evaluate_payload(suite, payload)
        now = db.utcnow()
        rid = db.insert(conn, "evaluation_results", {
            "workspace_id": ws_id, "suite_id": suite_id, "run_id": run_id,
            "workflow_id": run["workflow_id"] if run else suite.get("workflow_id"),
            "version_id": run["version_id"] if run else None,
            "score": result["score"], "passed": 1 if result["passed"] else 0,
            "criteria_results_json": db.json_dump(result["criteria_results"]), "summary": result["summary"],
            "evaluator": result["evaluator"], "created_at": now,
        })
        events.emit(conn, ws_id, "evaluation.completed",
                    f"Evaluation '{suite['name']}' {'passed' if result['passed'] else 'failed'} ({result['score']:.0%})",
                    project_id=run["project_id"] if run else suite.get("project_id"), run_id=run_id,
                    level="info" if result["passed"] else "warning",
                    data={"suite_id": suite_id, "result_id": rid, "score": result["score"], "passed": result["passed"]})
        conn.commit()
        row = db.row(conn, "SELECT * FROM evaluation_results WHERE id = ?", (rid,))
    return db.decode(row, {"criteria_results_json"})


def list_results(ws_id: int, *, suite_id: int | None = None, run_id: int | None = None, limit: int = 100) -> list[dict]:
    where = ["workspace_id = ?"]
    params: list[Any] = [ws_id]
    if suite_id:
        where.append("suite_id = ?"); params.append(suite_id)
    if run_id:
        where.append("run_id = ?"); params.append(run_id)
    with db.get_conn() as conn:
        rows = db.rows(conn, f"SELECT r.*, s.name AS suite_name FROM evaluation_results r LEFT JOIN evaluation_suites s ON s.id = r.suite_id WHERE {' AND '.join('r.' + w if not w.startswith('suite_id') and not w.startswith('run_id') and not w.startswith('workspace_id') else w for w in where)} ORDER BY r.id DESC LIMIT ?", params + [limit])
    # the where-prefixing above is ugly; simplify
    return db.decode_many(rows, {"criteria_results_json"})


def list_results_simple(ws_id: int, *, suite_id: int | None = None, run_id: int | None = None, limit: int = 100) -> list[dict]:
    where = ["r.workspace_id = ?"]
    params: list[Any] = [ws_id]
    if suite_id:
        where.append("r.suite_id = ?"); params.append(suite_id)
    if run_id:
        where.append("r.run_id = ?"); params.append(run_id)
    with db.get_conn() as conn:
        rows = db.rows(conn, f"""SELECT r.*, s.name AS suite_name
            FROM evaluation_results r LEFT JOIN evaluation_suites s ON s.id = r.suite_id
            WHERE {' AND '.join(where)} ORDER BY r.id DESC LIMIT ?""", params + [limit])
    return db.decode_many(rows, {"criteria_results_json"})
