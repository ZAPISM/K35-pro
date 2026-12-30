"""Knowledge base (local vector index) and three-layer memory.

Embeddings are deterministic 256-dimensional hashed lexical vectors computed
locally (no external embedding service). They give real lexical/semantic-ish
retrieval, source citations and provenance without extra infrastructure.
"""
from __future__ import annotations

import hashlib
import math
import re
import uuid
from collections import Counter
from typing import Any

from . import db

DIM = 256
STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "for", "on", "with", "is", "are", "was", "were", "be",
    "by", "at", "from", "as", "that", "this", "it", "its", "we", "our", "your", "you", "their", "they",
    "will", "can", "may", "not", "but", "if", "into", "than", "then", "so", "such", "also", "has", "have",
    "had", "do", "does", "did", "how", "what", "which", "who", "when", "where", "why", "about", "over",
    "under", "between", "through", "during", "before", "after", "above", "below", "out", "up", "down",
}

WORD_RE = re.compile(r"[a-z0-9][a-z0-9\-']+")


def tokenize(text: str) -> list[str]:
    words = WORD_RE.findall((text or "").lower())
    out: list[str] = []
    for w in words:
        w = w.strip("-'")
        if len(w) < 2 or w in STOPWORDS:
            continue
        out.append(w)
    return out


def _hash(token: str) -> tuple[int, float]:
    h = hashlib.md5(token.encode("utf-8")).digest()
    idx = int.from_bytes(h[:4], "big") % DIM
    sign = 1.0 if h[4] % 2 == 0 else -1.0
    return idx, sign


def embed(text: str) -> dict[str, float]:
    tokens = tokenize(text)
    if not tokens:
        return {}
    counts = Counter(tokens)
    vec: dict[int, float] = {}
    for tok, count in counts.items():
        tf = 1.0 + math.log(count)
        idx, sign = _hash(tok)
        vec[idx] = vec.get(idx, 0.0) + sign * tf
        # add hyphenated parts so "go-to-market" also matches "market"
        if "-" in tok:
            for part in tok.split("-"):
                if len(part) >= 2 and part not in STOPWORDS:
                    pidx, psign = _hash(part)
                    vec[pidx] = vec.get(pidx, 0.0) + psign * tf * 0.5
    norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
    return {str(k): round(v / norm, 6) for k, v in vec.items() if abs(v) > 1e-9}


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())


def chunk_text(content: str, max_chars: int = 900, overlap: int = 120) -> list[str]:
    text = re.sub(r"\r\n", "\n", content or "").strip()
    if not text:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for para in paragraphs:
        if len(para) > max_chars:
            if buf:
                chunks.append(buf)
                buf = ""
            start = 0
            while start < len(para):
                end = min(len(para), start + max_chars)
                if end < len(para):
                    cut = para.rfind(". ", start, end)
                    if cut > start + max_chars * 0.5:
                        end = cut + 1
                chunks.append(para[start:end].strip())
                start = max(end - overlap, start + 1)
            continue
        if len(buf) + len(para) + 2 > max_chars and buf:
            chunks.append(buf)
            # small overlap: keep the tail of the previous chunk for context continuity
            tail = buf[-overlap:] if overlap else ""
            buf = (tail + "\n\n" + para).strip() if tail else para
        else:
            buf = (buf + "\n\n" + para).strip() if buf else para
    if buf:
        chunks.append(buf)
    return [c for c in chunks if c.strip()]


def ingest_document(ws_id: int, project_id: int | None, title: str, content: str, *, source_name: str | None = None,
                    source_kind: str = "document", uri: str = "", metadata: dict | None = None,
                    version: int | None = None, created_by: int | None = None) -> dict:
    title = (title or "").strip()
    content = (content or "").strip()
    if not title:
        raise ValueError("Document title is required.")
    if len(content) < 20:
        raise ValueError("Document content must be at least 20 characters.")
    now = db.utcnow()
    checksum = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
    chunks = chunk_text(content)
    with db.get_conn() as conn:
        sid = db.insert(conn, "knowledge_sources", {
            "workspace_id": ws_id, "project_id": project_id, "name": source_name or title, "kind": source_kind,
            "uri": uri, "status": "ready", "version": 1, "metadata_json": db.json_dump(metadata or {}),
            "created_at": now, "updated_at": now,
        })
        did = db.insert(conn, "knowledge_documents", {
            "workspace_id": ws_id, "project_id": project_id, "source_id": sid, "title": title, "content": content,
            "version": version or 1, "checksum": checksum, "status": "indexed", "created_at": now, "updated_at": now,
        })
        for i, chunk in enumerate(chunks):
            db.insert(conn, "document_chunks", {
                "document_id": did, "project_id": project_id, "chunk_index": i, "content": chunk,
                "tokens": len(tokenize(chunk)), "vector_json": db.json_dump(embed(f"{title}\n{chunk}")),
            })
        conn.commit()
    return {"id": did, "source_id": sid, "title": title, "chunks": len(chunks), "version": version or 1, "checksum": checksum}


def replace_document(doc_id: int, ws_id: int, title: str, content: str, notes: str = "") -> dict | None:
    """Version a document: keep version history in metadata, refresh chunks and index."""
    now = db.utcnow()
    with db.get_conn() as conn:
        doc = db.row(conn, "SELECT * FROM knowledge_documents WHERE id = ? AND workspace_id = ?", (doc_id, ws_id))
        if not doc:
            return None
        old_chunks = db.rows(conn, "SELECT content FROM document_chunks WHERE document_id = ? ORDER BY chunk_index", (doc_id,))
        meta = db.json_load(db.row(conn, "SELECT metadata_json FROM knowledge_sources WHERE id = ?", (doc["source_id"],))["metadata_json"], {})
        history = meta.get("history") or []
        history.append({"version": doc["version"], "title": doc["title"], "content": doc["content"],
                        "archived_at": now, "notes": notes})
        meta["history"] = history[-10:]
        chunks = chunk_text(content)
        db.update(conn, "knowledge_documents", doc_id, {
            "title": title, "content": content, "version": int(doc["version"]) + 1,
            "checksum": hashlib.sha256(content.encode("utf-8")).hexdigest()[:16], "updated_at": now,
        })
        conn.execute("DELETE FROM document_chunks WHERE document_id = ?", (doc_id,))
        for i, chunk in enumerate(chunks):
            db.insert(conn, "document_chunks", {
                "document_id": doc_id, "project_id": doc["project_id"], "chunk_index": i, "content": chunk,
                "tokens": len(tokenize(chunk)), "vector_json": db.json_dump(embed(f"{title}\n{chunk}")),
            })
        db.update(conn, "knowledge_sources", doc["source_id"], {
            "name": title, "version": int(doc["version"]) + 1, "metadata_json": db.json_dump(meta), "updated_at": now,
        })
        conn.commit()
        return {"id": doc_id, "title": title, "version": int(doc["version"]) + 1, "chunks": len(chunks),
                "previous_chunks": len(old_chunks)}


def search_knowledge(ws_id: int, project_id: int | None, query: str, top_k: int = 5,
                     source_id: int | None = None) -> list[dict]:
    if not (query or "").strip():
        return []
    qvec = embed(query)
    if not qvec:
        return []
    with db.get_conn() as conn:
        sql = """SELECT c.id AS chunk_id, c.document_id, c.chunk_index, c.content, c.vector_json,
                        d.title, d.version, d.source_id, s.name AS source_name, s.kind AS source_kind, s.uri
                 FROM document_chunks c
                 JOIN knowledge_documents d ON d.id = c.document_id
                 JOIN knowledge_sources s ON s.id = d.source_id
                 WHERE d.workspace_id = ? AND d.status = 'indexed' AND d.project_id = ?"""
        params: list[Any] = [ws_id, project_id]
        if source_id:
            sql += " AND d.source_id = ?"
            params.append(source_id)
        rows = db.rows(conn, sql, params)
    scored = []
    q_terms = set(tokenize(query))
    for r in rows:
        vec = db.json_load(r["vector_json"], {})
        score = cosine(qvec, vec)
        if score <= 0.02:
            continue
        # small lexical boost for exact term overlap
        chunk_terms = set(tokenize(r["content"] + " " + r["title"]))
        overlap = len(q_terms & chunk_terms) / max(1, len(q_terms))
        total = score + overlap * 0.25
        scored.append((total, r))
    scored.sort(key=lambda x: -x[0])
    results = []
    for total, r in scored[:top_k]:
        content = r["content"]
        results.append({
            "chunk_id": r["chunk_id"], "document_id": r["document_id"], "chunk_index": r["chunk_index"],
            "title": r["title"], "version": r["version"], "source_id": r["source_id"],
            "source_name": r["source_name"], "source_kind": r["source_kind"], "uri": r["uri"],
            "content": content, "snippet": content[:420] + ("..." if len(content) > 420 else ""),
            "ref": f"doc:{r['document_id']}#chunk{r['chunk_index']}",
            "score": round(min(1.0, total), 4),
        })
    return results


def knowledge_overview(ws_id: int, project_id: int | None) -> dict:
    with db.get_conn() as conn:
        docs = db.rows(conn, """SELECT d.*, s.name AS source_name, s.kind AS source_kind, s.uri,
                                       (SELECT COUNT(*) FROM document_chunks c WHERE c.document_id = d.id) AS chunk_count
                                FROM knowledge_documents d JOIN knowledge_sources s ON s.id = d.source_id
                                WHERE d.workspace_id = ? AND d.project_id = ? ORDER BY d.id DESC""", (ws_id, project_id))
        sources = db.rows(conn, """SELECT s.*, (SELECT COUNT(*) FROM knowledge_documents d WHERE d.source_id = s.id) AS document_count
                                   FROM knowledge_sources s WHERE s.workspace_id = ? AND s.project_id = ? ORDER BY s.id DESC""",
                          (ws_id, project_id))
    for d in docs:
        # omit full content in list view to keep payloads small
        d["content_preview"] = (d.pop("content", "") or "")[:240]
    for s in sources:
        s["metadata"] = db.json_load(s.pop("metadata_json", "{}"), {})
    return {"documents": docs, "sources": sources, "document_count": len(docs),
            "chunk_count": sum(d.get("chunk_count") or 0 for d in docs), "embedding": "local-hashed-256"}


# ---------------------------------------------------------------------------
# Memory (agent / project / long-term)
# ---------------------------------------------------------------------------

MEMORY_LAYERS = {"agent": "Agent memory", "project": "Project memory", "long_term": "Long-term knowledge"}


def list_memory(ws_id: int, project_id: int | None, *, layer: str | None = None, scope: str | None = None,
                include_deleted: bool = False) -> list[dict]:
    where = ["workspace_id = ?", "(project_id = ? OR project_id IS NULL)"]
    params: list[Any] = [ws_id, project_id]
    if layer:
        where.append("layer = ?"); params.append(layer)
    if scope:
        where.append("scope = ?"); params.append(scope)
    if not include_deleted:
        where.append("deleted_at IS NULL")
    with db.get_conn() as conn:
        rows = db.rows(conn, f"SELECT * FROM memory_entries WHERE {' AND '.join(where)} ORDER BY updated_at DESC, id DESC", params)
    return db.decode_many(rows, {"tags_json", "provenance_json"})


def add_memory(ws_id: int, project_id: int | None, *, layer: str = "project", role_key: str = "",
               agent_id: int | None = None, key: str = "", content: str = "", tags: list[str] | None = None,
               source: str = "manual", approved: bool = True, provenance: dict | None = None,
               created_by: int | None = None) -> dict:
    if layer not in MEMORY_LAYERS:
        raise ValueError("layer must be agent, project or long_term")
    content = (content or "").strip()
    if not content:
        raise ValueError("Memory content is required.")
    scope = "agent" if layer == "agent" else "project"
    now = db.utcnow()
    with db.get_conn() as conn:
        mid = db.insert(conn, "memory_entries", {
            "workspace_id": ws_id, "project_id": project_id, "scope": scope, "layer": layer,
            "role_key": role_key, "agent_id": agent_id, "key": key, "content": content,
            "tags_json": db.json_dump(tags or []), "source": source, "approved": 1 if approved else 0,
            "version": 1, "provenance_json": db.json_dump(provenance or {}), "created_by": created_by,
            "created_at": now, "updated_at": now,
        })
        conn.commit()
    return {"id": mid, "layer": layer, "scope": scope, "key": key, "content": content, "version": 1}


def update_memory(ws_id: int, memory_id: int, *, key: str | None = None, content: str | None = None,
                  tags: list[str] | None = None, approved: bool | None = None) -> dict | None:
    now = db.utcnow()
    with db.get_conn() as conn:
        row = db.row(conn, "SELECT * FROM memory_entries WHERE id = ? AND workspace_id = ? AND deleted_at IS NULL", (memory_id, ws_id))
        if not row:
            return None
        changes: dict[str, Any] = {"updated_at": now, "version": int(row["version"]) + 1}
        if key is not None:
            changes["key"] = key
        if content is not None:
            changes["content"] = content
        if tags is not None:
            changes["tags_json"] = db.json_dump(tags)
        if approved is not None:
            changes["approved"] = 1 if approved else 0
        db.update(conn, "memory_entries", memory_id, changes)
        conn.commit()
        return db.decode(db.row(conn, "SELECT * FROM memory_entries WHERE id = ?", (memory_id,)), {"tags_json", "provenance_json"})


def delete_memory(ws_id: int, memory_id: int) -> dict | None:
    now = db.utcnow()
    with db.get_conn() as conn:
        row = db.row(conn, "SELECT * FROM memory_entries WHERE id = ? AND workspace_id = ? AND deleted_at IS NULL", (memory_id, ws_id))
        if not row:
            return None
        db.update(conn, "memory_entries", memory_id, {"deleted_at": now, "updated_at": now, "version": int(row["version"]) + 1})
        conn.commit()
        return db.decode(row, {"tags_json", "provenance_json"})


def restore_memory(ws_id: int, memory_id: int, audit_id: int | None = None) -> dict | None:
    """Undo a delete or restore the previous content recorded in the audit log."""
    with db.get_conn() as conn:
        row = db.row(conn, "SELECT * FROM memory_entries WHERE id = ? AND workspace_id = ?", (memory_id, ws_id))
        if not row:
            return None
        if audit_id:
            audit = db.row(conn, "SELECT * FROM audit_events WHERE id = ? AND workspace_id = ? AND resource_type = 'memory' AND resource_id = ?",
                           (audit_id, ws_id, str(memory_id)))
            if not audit:
                return None
            data = db.json_load(audit["data_json"], {})
            before = data.get("before") or {}
            changes = {"deleted_at": None, "updated_at": db.utcnow(), "version": int(row["version"]) + 1}
            for field in ("key", "content", "tags_json", "approved"):
                if field in before:
                    changes[field] = before[field]
            db.update(conn, "memory_entries", memory_id, changes)
        else:
            db.update(conn, "memory_entries", memory_id, {"deleted_at": None, "updated_at": db.utcnow()})
        conn.commit()
        return db.decode(db.row(conn, "SELECT * FROM memory_entries WHERE id = ?", (memory_id,)), {"tags_json", "provenance_json"})


def memory_snapshot(ws_id: int, project_id: int | None, role_key: str, query: str, *, limit: int = 4) -> list[dict]:
    """Approved memory visible to an agent role (read access checked by the engine)."""
    entries = list_memory(ws_id, project_id, include_deleted=False)
    q = set(tokenize(query or ""))
    scored = []
    for e in entries:
        if not e.get("approved"):
            continue
        if e["layer"] == "agent" and e.get("role_key") not in ("", "*", role_key):
            continue
        terms = set(tokenize(f"{e.get('key', '')} {e.get('content', '')}"))
        score = len(q & terms) + (1.2 if e["layer"] == "project" else 0.4)
        scored.append((score, e))
    scored.sort(key=lambda x: (-x[0], -x[1]["id"]))
    return [e for _, e in scored[:limit]]


def new_idempotency_key(prefix: str = "op") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"
