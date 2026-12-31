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

    # Free-tier OpenAI-compatible catalog. Every ID below was checked against
    # the live Pollinations catalog (https://gen.pollinations.ai/v1/models) where
    # paid_only=false. "Free" means the model is on the free pollen tier; the gen
    # gateway can still require a free Pollinations API key. Metered/paid-only
    # models live in POLLINATIONS_METERED_MODELS and are never labelled free.
    "openai_compatible_free": [
        {"id": "nvidia/nemotron-3.5-lightning", "label": "NVIDIA Nemotron 3.5 Lightning", "tier": "simple", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
        {"id": "nvidia/nemotron-3-ultra", "label": "NVIDIA Nemotron 3 Ultra", "tier": "complex", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
        {"id": "z-ai/glm-5.3", "label": "Z.ai GLM 5.3", "tier": "complex", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
        {"id": "z-ai/glm-5.3-flash", "label": "GLM 5.3 Flash", "tier": "simple", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
        {"id": "meta/llama-3.3-70b-instruct", "label": "Llama 3.3 70B", "tier": "complex", "context": 131072, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
        {"id": "moonshotai/kimi-k3", "label": "Kimi K3", "tier": "complex", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
        {"id": "moonshotai/kimi-k2.6", "label": "Kimi K2.6", "tier": "complex", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
        {"id": "community/Saauf/laguna-xs-2.1", "label": "Laguna XS", "tier": "simple", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    ],
}

# Pollinations models whose live catalog entry has paid_only=true. They are
# offered through the same OpenAI-compatible gateway but require an API key with
# pollen credits, so they are seeded as a disabled, clearly-labelled provider.
POLLINATIONS_METERED_MODELS = [
    {"id": "google/gemma-4-26b-a4b-it", "label": "Google Gemma 4 26B A4B (metered)", "tier": "complex", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "z-ai/glm-5.2", "label": "GLM 5.2 (metered)", "tier": "complex", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "qwen/qwen3.8-27b", "label": "Qwen 3.8 27B (metered)", "tier": "complex", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "qwen/qwen3.8-flash", "label": "Qwen 3 / 3.8 Flash (metered)", "tier": "simple", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "qwen/qwen3-coder-next", "label": "Qwen Coder (metered)", "tier": "complex", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "deepseek/deepseek-v4-pro", "label": "DeepSeek V4 (metered)", "tier": "complex", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "deepseek/deepseek-v4-flash-vision-exp", "label": "DeepSeek V4 Flash (metered)", "tier": "simple", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "deepseek/deepseek-v4.1-flash-1214", "label": "DeepSeek V4.1 Flash (metered)", "tier": "simple", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "google/gemini-3.7-flash", "label": "Gemini 3.7 Flash (metered)", "tier": "simple", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "community/zero2launch/gemini-3.6-flash", "label": "Gemini 3.6 Flash (metered, community)", "tier": "simple", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "community/ZapGaming/gpt-oss-120b-ultrafast", "label": "GPT-OSS 120B (metered, community)", "tier": "complex", "context": 131072, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "xiaomi/mimo-v2.6-flash", "label": "MiMo V2.6 Flash (metered)", "tier": "simple", "context": 262144, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
]

# Ready-to-use provider presets. Each entry is idempotently inserted once per
# workspace by ensure_free_providers(). `enabled` controls the initial state.
# Note: OpenCode's *-free model IDs are intentionally not seeded here because
# OpenCode documents that free-tier chat models require the OpenCode client;
# the generic HTTP client only supports paid/Go models with a Console key.
# Every id below was verified to complete a keyless chat completion against
# https://text.pollinations.ai/openai (no Authorization header). The classic
# gateway is anonymous and rate limited (~1 reply / 45s per network).
CLASSIC_FREE_MODELS = [
    {"id": "openai-fast", "label": "Nemotron 3.5 Lightning (fast, keyless)", "tier": "simple", "context": 131072, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "ovh-reasoning", "label": "OVH Reasoning (keyless)", "tier": "complex", "context": 131072, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
    {"id": "gpt-oss", "label": "GPT-OSS (keyless)", "tier": "complex", "context": 131072, "input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0},
]

FREE_PROVIDER_PRESETS = [
    {
        "name": "Free Nemotron (No Key)",
        "kind": "openai_compatible_free",
        "base_url": "https://text.pollinations.ai/openai",
        "default_model": "openai-fast",
        "models": CLASSIC_FREE_MODELS,
        "enabled": True,
        "status_message": "Verified keyless completion. Nemotron 3.5 Lightning via the Pollinations classic gateway. Anonymous tier is rate limited (about one request per 45 seconds per network); add a free Pollinations key for higher limits.",
    },
    {
        "name": "Free Models (Pollinations)",
        "kind": "openai_compatible_free",
        "base_url": "https://gen.pollinations.ai/v1",
        "default_model": "nvidia/nemotron-3.5-lightning",
        "models": DEFAULT_MODELS["openai_compatible_free"],
        "enabled": True,
        "status_message": "Free-tier models only (paid_only=false in the Pollinations catalog): Nemotron 3.5 Lightning/Ultra, GLM 5.3/Flash, Llama 3.3 70B, Kimi K3/K2.6, Laguna XS. The model list is public; chat may require a free Pollinations key from enter.pollinations.ai pasted below.",
    },
    {
        "name": "Pollinations Metered Models (key)",
        "kind": "openai_compatible",
        "base_url": "https://gen.pollinations.ai/v1",
        "default_model": "deepseek/deepseek-v4.1-flash-1214",
        "models": POLLINATIONS_METERED_MODELS,
        "enabled": False,
        "status_message": "Paid-only Pollinations models (Gemma 4 26B, GLM 5.2, Qwen 3.8/Coder, DeepSeek V4/V4.1, Gemini 3.7/3.6, GPT-OSS 120B, MiMo). Disabled until a Pollinations API key with pollen credits is added.",
    },
]


def ensure_free_providers(ws_id: int) -> list[int]:
    """Idempotently create the curated free-model providers for a workspace."""
    created: list[int] = []
    now = db.utcnow()
    with db.get_conn() as conn:
        for preset in FREE_PROVIDER_PRESETS:
            existing = db.row(
                conn,
                "SELECT * FROM model_providers WHERE workspace_id = ? AND name = ?",
                (ws_id, preset["name"]),
            )
            if existing:
                # Reconcile curated catalog fields so model additions propagate,
                # while preserving the user's enabled state and stored API key.
                db.update(conn, "model_providers", existing["id"], {
                    "kind": preset["kind"],
                    "base_url": preset["base_url"],
                    "models_json": db.json_dump(preset["models"]),
                    "default_model": preset["default_model"],
                    "status_message": preset["status_message"],
                    "updated_at": now,
                })
                continue
            pid = db.insert(conn, "model_providers", {
                "workspace_id": ws_id,
                "name": preset["name"],
                "kind": preset["kind"],
                "base_url": preset["base_url"],
                "api_key_enc": "",
                "models_json": db.json_dump(preset["models"]),
                "default_model": preset["default_model"],
                "enabled": 1 if preset.get("enabled", True) else 0,
                "status": "unchecked",
                "status_message": preset["status_message"],
                "latency_ms": None,
                "last_checked_at": None,
                "created_at": now,
                "updated_at": now,
            })
            created.append(pid)
        conn.commit()
    return created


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
    if kind in ("openai_compatible", "openai_compatible_free"):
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
                if kind in ("openai_compatible", "openai_compatible_free"):
                    is_free = kind == "openai_compatible_free"
                    if not is_free and not key and "localhost" not in base and "127.0.0.1" not in base:
                        raise ProviderError("No API key configured.")
                    r = await client.get(f"{base}/models", headers=headers)
                    if r.status_code in (401, 403):
                        hint = " This free endpoint may still require its own API key." if is_free else ""
                        raise ProviderError(f"Authentication failed (HTTP {r.status_code}).{hint}")
                    if r.status_code == 429:
                        message = "Model catalog reachable but requests are rate-limited without a key (HTTP 429). Add this provider's free API key for reliable calls."
                    elif r.status_code >= 400 and r.status_code != 404:
                        raise ProviderError(f"HTTP {r.status_code}: {r.text[:160]}")
                    else:
                        if is_free:
                            needs_key = "text.pollinations.ai" not in base
                            message = (f"Free model catalog reachable (HTTP {r.status_code}). "
                                       + ("Chat calls may require this gateway's free API key." if needs_key
                                          else "Keyless chat works on the anonymous tier (rate limited)."))
                        else:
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
        if kind in ("openai_compatible", "openai_compatible_free"):
            if kind == "openai_compatible" and not key and "localhost" not in base and "127.0.0.1" not in base:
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

