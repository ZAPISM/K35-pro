"""Model-provider abstraction: registry, routing, fallbacks, connection tests.

Supported kinds:
  * openai_compatible - OpenAI, Azure OpenAI, OpenRouter, Groq, vLLM, llama.cpp server, LM Studio ...
  * anthropic         - Anthropic Messages API
  * gemini            - Google Gemini generateContent API
  * ollama            - local Ollama chat API
  * simulator         - built-in labeled K35 Simulation Engine (no network, not an LLM)

API keys are decrypted only inside this module when a live request is made and
are never included in any API response.
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import httpx

from . import db, simulator
from .security import decrypt_secret

DEFAULT_MODELS: dict[str, list[dict]] = {
    "openai_compatible": [
        {"id": "gpt-4o-mini", "label": "GPT-4o mini", "tier": "simple", "context": 128000, "input_cost_per_1k": 0.00015, "output_cost_per_1k": 0.0006},
        {"id": "gpt-4.1", "label": "GPT-4.1", "tier": "complex", "context": 1000000, "input_cost_per_1k": 0.002, "output_cost_per_1k": 0.008},
    ],
    "anthropic": [
        {"id": "claude-3-5-haiku-latest", "label": "Claude 3.5 Haiku", "tier": "simple", "context": 200000, "input_cost_per_1k": 0.0008, "output_cost_per_1k": 0.004},
        {"id": "claude-sonnet-4-20250514", "label": "Claude Sonnet 4", "tier": "complex", "context": 200000, "input_cost_per_1k": 0.003, "output_cost_per_1k": 0.015},
    ],
    "gemini": [
        {"id": "gemini-2.0-flash", "label": "Gemini 2.0 Flash", "tier": "simple", "context": 1000000, "input_cost_per_1k": 0.0001, "output_cost_per_1k": 0.0004},
        {"id": "gemini-2.5-pro", "label": "Gemini 2.5 Pro", "tier": "complex", "context": 1000000, "input_cost_per_1k": 0.00125, "output_cost_per_1k": 0.01},
    ],
    "ollama": [
        {"id": "qwen2.5:7b", "label": "Qwen 2.5 7B (local)", "tier": "simple", "context": 32768, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
        {"id": "llama3.1:8b", "label": "Llama 3.1 8B (local)", "tier": "complex", "context": 131072, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    ],
    "simulator": [
        {"id": "k35-sim-1", "label": "K35 Simulator 1", "tier": "any", "context": 32000, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    ],
}


class ProviderError(Exception):
    pass


def default_models(kind: str) -> list[dict]:
    return [dict(m) for m in DEFAULT_MODELS.get(kind, [])]


def provider_public(row: dict | None) -> dict | None:
    if not row:
        return None
    has_key = bool(row.get("api_key_enc"))
    return {
        "id": row.get("id"), "workspace_id": row.get("workspace_id"), "name": row.get("name"), "kind": row.get("kind"),
        "base_url": row.get("base_url") or "", "models": db.json_load(row.get("models_json"), []),
        "default_model": row.get("default_model") or "", "enabled": bool(row.get("enabled")),
        "status": row.get("status") or "unchecked", "status_message": row.get("status_message") or "",
        "latency_ms": row.get("latency_ms"), "last_checked_at": row.get("last_checked_at"),
        "has_api_key": has_key, "api_key_masked": "--------  (stored encrypted on server)" if has_key else "",
        "simulated": row.get("kind") == "simulator",
        "created_at": row.get("created_at"), "updated_at": row.get("updated_at"),
    }


def list_providers(ws_id: int) -> list[dict]:
    with db.get_conn() as conn:
        items = db.rows(conn, "SELECT * FROM model_providers WHERE workspace_id = ? ORDER BY CASE kind WHEN 'simulator' THEN 1 ELSE 0 END, id", (ws_id,))
    return [provider_public(r) for r in items if r]


def get_provider(provider_id: int) -> dict | None:
    with db.get_conn() as conn:
        return db.row(conn, "SELECT * FROM model_providers WHERE id = ?", (provider_id,))


def _model_info(provider: dict, model_id: str | None) -> dict:
    models = db.json_load(provider.get("models_json"), [])
    chosen = next((m for m in models if m.get("id") == model_id), None)
    if not chosen and models:
        chosen = models[0]
    return chosen or {"id": model_id or "", "label": model_id or "", "tier": "any", "context": 32000,
                      "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0}


def _candidate(provider: dict, model_id: str | None) -> dict | None:
    if not provider:
        return None
    info = _model_info(provider, model_id)
    model = info.get("id") or provider.get("default_model") or ""
    if not model:
        return None
    return {"provider": provider, "provider_id": provider["id"], "provider_name": provider["name"],
            "provider_kind": provider["kind"], "model": model, "model_info": info,
            "simulated": provider["kind"] == "simulator"}


def resolve_models(ws_id: int, *, preferred_ref: dict | None = None, agent: dict | None = None,
                   fallback_ref: dict | None = None, complexity: str = "complex") -> list[dict]:
    """Return an ordered candidate chain: preferred  to agent  to auto  to fallbacks  to simulator."""
    with db.get_conn() as conn:
        providers = db.rows(conn, "SELECT * FROM model_providers WHERE workspace_id = ? AND enabled = 1 ORDER BY id", (ws_id,))
    by_id = {p["id"]: p for p in providers}
    chain: list[dict] = []
    seen: set[tuple[int, str]] = set()

    def add(provider: dict | None, model_id: str | None) -> None:
        cand = _candidate(provider, model_id)
        if not cand:
            return
        key = (cand["provider_id"], cand["model"])
        if key not in seen:
            seen.add(key)
            chain.append(cand)

    # 1) explicit node override
    if preferred_ref and preferred_ref.get("provider_id"):
        add(by_id.get(int(preferred_ref["provider_id"])), preferred_ref.get("model"))
    # 2) agent definition model
    if agent:
        if agent.get("provider_id"):
            add(by_id.get(int(agent["provider_id"])), agent.get("model"))
        elif agent.get("model"):
            auto_pick_model(agent["model"], add, providers, complexity, exclude=seen)
    # 3) automatic routing if nothing chosen yet: online real providers first, then unchecked real, then simulator
    if not chain:
        real = [p for p in providers if p["kind"] != "simulator"]
        order = sorted(real, key=lambda p: ({"online": 0, "unchecked": 1}.get(p.get("status") or "", 3), p["id"]))
        for p in order:
            add(p, _auto_model_for(p, complexity))
    # 4) explicit fallback ref
    if fallback_ref and fallback_ref.get("provider_id"):
        add(by_id.get(int(fallback_ref["provider_id"])), fallback_ref.get("model"))
    if fallback_ref and fallback_ref.get("model"):
        auto_pick_model(fallback_ref["model"], add, providers, complexity, exclude=seen)
    # 5) remaining enabled providers as resilience
    for p in providers:
        if p["kind"] != "simulator":
            add(p, _auto_model_for(p, complexity))
    sim = next((p for p in providers if p["kind"] == "simulator"), None)
    if sim:
        add(sim, sim.get("default_model") or "k35-sim-1")
    if not chain:
        # Simulator disabled/removed: allow a clear error instead of pretending.
        raise ProviderError("No enabled model provider is available. Enable the simulator or configure a provider in Settings.")
    return chain


def auto_pick_model(model_hint: str, add, providers: list[dict], complexity: str, exclude: set) -> None:
    # model_hint could be a bare model id: find a provider that lists it.
    for p in providers:
        if any(m.get("id") == model_hint for m in db.json_load(p.get("models_json"), [])):
            add(p, model_hint)
            return


def _auto_model_for(provider: dict, complexity: str) -> str | None:
    models = db.json_load(provider.get("models_json"), [])
    if not models:
        return provider.get("default_model") or None
    if complexity == "simple":
        for tier in ("simple", "any", "complex"):
            for m in models:
                if m.get("tier") == tier:
                    return m.get("id")
    else:
        for tier in ("complex", "any", "simple"):
            for m in models:
                if m.get("tier") == tier:
                    return m.get("id")
    return models[0].get("id")


def _auth_headers(provider: dict) -> dict[str, str]:
    key = decrypt_secret(provider.get("api_key_enc") or "")
    kind = provider["kind"]
    if kind == "openai_compatible":
        return {"Authorization": f"Bearer {key}"} if key else {}
    if kind == "anthropic":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    return {}


async def test_provider(row: dict) -> dict:
    """Make a real lightweight call to validate credentials/connectivity."""
    kind = row["kind"]
    started = time.perf_counter()
    status, message = "offline", ""
    try:
        if kind == "simulator":
            status, message = "online", "Built-in simulation engine (no network call). Outputs are labeled simulated."
        else:
            base = (row.get("base_url") or "").rstrip("/")
            if not base:
                raise ProviderError("Base URL is required.")
            key = decrypt_secret(row.get("api_key_enc") or "")
            headers = _auth_headers(row)
            async with httpx.AsyncClient(timeout=12.0) as client:
                if kind == "openai_compatible":
                    if not key and "localhost" not in base and "127.0.0.1" not in base:
                        raise ProviderError("No API key configured.")
                    r = await client.get(f"{base}/models", headers=headers)
                    if r.status_code in (401, 403):
                        raise ProviderError(f"Authentication failed (HTTP {r.status_code}).")
                    if r.status_code >= 400 and r.status_code != 404:
                        raise ProviderError(f"HTTP {r.status_code}: {r.text[:160]}")
                    message = f"Endpoint reachable (HTTP {r.status_code})."
                elif kind == "ollama":
                    r = await client.get(f"{base}/api/tags")
                    if r.status_code >= 400:
                        raise ProviderError(f"HTTP {r.status_code}: {r.text[:160]}")
                    tags = r.json().get("models", [])
                    message = f"Ollama reachable - {len(tags)} local model(s)."
                elif kind == "anthropic":
                    if not key:
                        raise ProviderError("No API key configured.")
                    r = await client.get(f"{base}/v1/models", headers=headers)
                    if r.status_code >= 400:
                        raise ProviderError(f"HTTP {r.status_code}: {r.text[:160]}")
                    message = "Anthropic API reachable."
                elif kind == "gemini":
                    if not key:
                        raise ProviderError("No API key configured.")
                    r = await client.get(f"{base}/v1beta/models", params={"key": key})
                    if r.status_code >= 400:
                        raise ProviderError(f"HTTP {r.status_code}: {r.text[:160]}")
                    message = "Gemini API reachable."
                else:
                    raise ProviderError(f"Unsupported provider kind: {kind}")
            status = "online"
    except ProviderError as exc:
        status, message = "error", str(exc)
    except httpx.TimeoutException:
        status, message = "offline", "Connection timed out."
    except httpx.RequestError as exc:
        status, message = "offline", f"Connection failed: {exc.__class__.__name__}"
    except Exception as exc:  # pragma: no cover - defensive
        status, message = "error", f"{exc.__class__.__name__}: {exc}"[:240]
    latency = int((time.perf_counter() - started) * 1000)
    now = db.utcnow()
    with db.get_conn() as conn:
        db.update(conn, "model_providers", row["id"], {
            "status": status, "status_message": message, "latency_ms": latency, "last_checked_at": now, "updated_at": now,
        })
        conn.commit()
    return {"id": row["id"], "status": status, "status_message": message, "latency_ms": latency}


def _extract_json_text(text: str) -> str:
    return text


async def generate(cand: dict, system_prompt: str, user_prompt: str, params: dict | None = None,
                   sim_context: dict | None = None, http_client: httpx.AsyncClient | None = None) -> dict:
    """Call one candidate model. Returns text + usage. Raises ProviderError on failure."""
    params = params or {}
    provider = cand["provider"]
    kind = provider["kind"]
    model = cand["model"]
    temperature = float(params.get("temperature", 0.3) if params.get("temperature") is not None else 0.3)
    max_tokens = int(params.get("max_tokens") or 1200)
    started = time.perf_counter()

    if kind == "simulator":
        ctx = dict(sim_context or {})
        text, structured, summary = simulator.simulate(ctx.get("role_key") or "", ctx)
        # Simulated usage is estimated from text length, cost is always zero, and it is labeled simulated.
        prompt_tokens = max(1, (len(system_prompt) + len(user_prompt)) // 4)
        completion_tokens = max(1, len(text) // 4)
        latency = max(1, int((time.perf_counter() - started) * 1000))
        return {
            "text": text, "structured": structured, "summary": summary, "simulated": True,
            "provider_id": provider["id"], "provider_name": provider["name"], "model": model,
            "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens, "cost_usd": 0.0, "latency_ms": latency,
            "raw_usage": {"estimated": True},
        }

    key = decrypt_secret(provider.get("api_key_enc") or "")
    base = (provider.get("base_url") or "").rstrip("/")
    client = http_client or httpx.AsyncClient(timeout=float(params.get("timeout_s") or 60))
    own_client = http_client is None
    try:
        text = ""
        prompt_tokens = completion_tokens = 0
        raw_usage: dict[str, Any] = {}
        if kind == "openai_compatible":
            if not key and "localhost" not in base and "127.0.0.1" not in base:
                raise ProviderError("No API key configured for this provider.")
            r = await client.post(f"{base}/chat/completions", headers=_auth_headers(provider), json={
                "model": model, "temperature": temperature, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            })
            if r.status_code >= 400:
                raise ProviderError(f"HTTP {r.status_code}: {r.text[:240]}")
            data = r.json()
            text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content")) or ""
            usage = data.get("usage") or {}
            prompt_tokens = int(usage.get("prompt_tokens") or 0)
            completion_tokens = int(usage.get("completion_tokens") or 0)
            raw_usage = usage
        elif kind == "ollama":
            r = await client.post(f"{base}/api/chat", json={
                "model": model, "stream": False,
                "options": {"temperature": temperature, "num_predict": max_tokens},
                "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            })
            if r.status_code >= 400:
                raise ProviderError(f"HTTP {r.status_code}: {r.text[:240]}")
            data = r.json()
            text = (data.get("message") or {}).get("content") or ""
            prompt_tokens = int(data.get("prompt_eval_count") or 0)
            completion_tokens = int(data.get("eval_count") or 0)
            raw_usage = {"prompt_eval_count": prompt_tokens, "eval_count": completion_tokens}
        elif kind == "anthropic":
            if not key:
                raise ProviderError("No API key configured for Anthropic.")
            r = await client.post(f"{base or 'https://api.anthropic.com'}/v1/messages", headers=_auth_headers(provider), json={
                "model": model, "max_tokens": max_tokens, "temperature": temperature, "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            })
            if r.status_code >= 400:
                raise ProviderError(f"HTTP {r.status_code}: {r.text[:240]}")
            data = r.json()
            text = "".join(p.get("text", "") for p in data.get("content", []) if p.get("type") == "text")
            usage = data.get("usage") or {}
            prompt_tokens = int(usage.get("input_tokens") or 0)
            completion_tokens = int(usage.get("output_tokens") or 0)
            raw_usage = usage
        elif kind == "gemini":
            if not key:
                raise ProviderError("No API key configured for Gemini.")
            url = f"{base or 'https://generativelanguage.googleapis.com'}/v1beta/models/{model}:generateContent"
            r = await client.post(url, params={"key": key}, json={
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
            })
            if r.status_code >= 400:
                raise ProviderError(f"HTTP {r.status_code}: {r.text[:240]}")
            data = r.json()
            parts = (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts")) or []
            text = "".join(p.get("text", "") for p in parts)
            usage = data.get("usageMetadata") or {}
            prompt_tokens = int(usage.get("promptTokenCount") or 0)
            completion_tokens = int(usage.get("candidatesTokenCount") or 0)
            raw_usage = usage
        else:
            raise ProviderError(f"Unsupported provider kind: {kind}")

        if not text.strip():
            raise ProviderError("Provider returned an empty response.")
        total_tokens = prompt_tokens + completion_tokens
        info = cand.get("model_info") or {}
        cost = (prompt_tokens / 1000.0) * float(info.get("input_cost_per_1k") or 0) + \
               (completion_tokens / 1000.0) * float(info.get("output_cost_per_1k") or 0)
        latency = int((time.perf_counter() - started) * 1000)
        return {
            "text": text, "structured": _try_parse_json(text), "summary": "", "simulated": False,
            "provider_id": provider["id"], "provider_name": provider["name"], "model": model,
            "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": total_tokens,
            "cost_usd": round(cost, 6), "latency_ms": latency, "raw_usage": raw_usage,
        }
    except httpx.TimeoutException:
        raise ProviderError(f"Request to {provider['name']} timed out.")
    except httpx.RequestError as exc:
        raise ProviderError(f"Connection to {provider['name']} failed: {exc.__class__.__name__}")
    except ProviderError:
        raise
    except Exception as exc:
        raise ProviderError(f"{provider['name']} call failed: {exc.__class__.__name__}: {str(exc)[:200]}")
    finally:
        if own_client:
            await client.aclose()


def _try_parse_json(text: str) -> dict | None:
    if not text:
        return None
    stripped = text.strip()
    candidates = [stripped]
    m = re.search(r"```(?:json)?\s*(.*?)```", stripped, re.S)
    if m:
        candidates.append(m.group(1).strip())
    if "{" in stripped and "}" in stripped:
        candidates.append(stripped[stripped.find("{"): stripped.rfind("}") + 1])
    for c in candidates:
        try:
            obj = json.loads(c)
            if isinstance(obj, dict):
                return obj
        except Exception:
            continue
    return None

