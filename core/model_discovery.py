"""Provider model discovery over OpenAI-compatible, Gemini, Anthropic, OpenRouter, TypeSafe, and Ollama endpoints."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
_VALID_ID_RE = re.compile(r"^~?[a-zA-Z0-9][a-zA-Z0-9._:/+-]{0,199}$")
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _is_local(url: str) -> bool:
    try:
        return (urlparse(url).hostname or "").lower() in _LOCAL_HOSTS
    except Exception:
        return False


def _valid_model_id(raw_id: Any) -> Optional[str]:
    if not isinstance(raw_id, str):
        return None
    cleaned = raw_id.removeprefix("models/").strip()
    if not cleaned or cleaned.startswith("ft:") or not _VALID_ID_RE.match(cleaned):
        return None
    return cleaned


def _get_json(url: str, headers: Optional[Dict[str, str]] = None, timeout: float = 10.0) -> Dict[str, Any]:
    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    request = Request(url, headers=req_headers, method="GET")
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _dedupe(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    out: List[Dict[str, Any]] = []
    for item in items:
        mid = item.get("id")
        if mid and mid not in seen:
            seen.add(mid)
            out.append(item)
    return sorted(out, key=lambda x: x["id"].lower())


def discover_models(base_url: Optional[str], api_key: Optional[str], provider: str) -> List[Dict[str, Any]]:
    prov = (provider or "").strip().lower()
    key = (api_key or "").strip()
    if prov == "openrouter" or (base_url and urlparse(base_url).hostname == "openrouter.ai"):
        results: List[Dict[str, Any]] = []
        for modality in ("text", "decisions"):
            payload = _get_json(f"{OPENROUTER_MODELS_URL}?output_modalities={modality}")
            for item in payload.get("data", []):
                mid = _valid_model_id(item.get("id"))
                if mid:
                    results.append({"id": mid, "name": item.get("name") or mid, "provider": "openrouter", "local": False, "modality": modality})
        return _dedupe(results)

    if prov == "typesafe" or (base_url and urlparse(base_url).hostname == "api.typesafe.ai"):
        payload = _get_json(f"{OPENROUTER_MODELS_URL}?output_modalities=decisions")
        results = []
        for item in payload.get("data", []):
            raw_id = item.get("id") or ""
            if re.match(r"^~?typesafe/", raw_id, flags=re.IGNORECASE):
                mid = _valid_model_id(re.sub(r"^~?typesafe/", "", raw_id, flags=re.IGNORECASE))
                if mid:
                    results.append({"id": mid, "name": mid, "provider": "typesafe", "local": False, "modality": "decisions"})
        return _dedupe(results)

    if not base_url:
        return []
    normalized = base_url.rstrip("/")
    parsed = urlparse(normalized)
    host = (parsed.hostname or "").lower()
    local = _is_local(normalized)

    if prov == "ollama" or "11434" in normalized:
        url = normalized[:-2] + "api/tags" if normalized.endswith("/v1") else normalized + "/api/tags"
        payload = _get_json(url, {"Authorization": f"Bearer {key}"} if key and not local else None)
        return [
            {
                "id": item.get("name") or item.get("model"),
                "name": item.get("name") or item.get("model"),
                "provider": "ollama",
                "local": True,
                "details": item.get("details", {}),
            }
            for item in payload.get("models", [])
            if item.get("name") or item.get("model")
        ]

    if prov == "anthropic" or host == "api.anthropic.com":
        headers = {"anthropic-version": "2023-06-01"}
        if key:
            headers["x-api-key"] = key
        payload = _get_json(f"{normalized}/models?limit=100", headers)
        return _dedupe([
            {"id": mid, "name": item.get("display_name") or mid, "provider": provider or "anthropic", "local": False}
            for item in payload.get("data", [])
            if (mid := _valid_model_id(item.get("id")))
        ])

    if prov == "gemini" or host == "generativelanguage.googleapis.com":
        is_openai_compat = "/openai" in (parsed.path or "")
        headers = {"Authorization": f"Bearer {key}"} if (key and is_openai_compat) else ({"x-goog-api-key": key} if key else None)
        payload = _get_json(f"{normalized}/models", headers)
        items = payload.get("data") if isinstance(payload.get("data"), list) else payload.get("models", [])
        require_gen = isinstance(payload.get("models"), list) and not isinstance(payload.get("data"), list)
        out = []
        for item in items:
            if require_gen:
                methods = item.get("supportedGenerationMethods") or []
                if methods and "generateContent" not in methods:
                    continue
            mid = _valid_model_id(item.get("id") or item.get("name"))
            if mid:
                out.append({"id": mid, "name": item.get("displayName") or mid, "provider": provider or "gemini", "local": False})
        return _dedupe(out)

    headers = {"Authorization": f"Bearer {key}"} if (key and not local) else None
    payload = _get_json(f"{normalized}/models", headers)
    return _dedupe([
        {"id": mid, "name": mid, "provider": provider, "local": local}
        for item in payload.get("data", [])
        if (mid := _valid_model_id(item.get("id")))
    ])


def discovery_error(exc: Exception, secret: Optional[str] = None) -> Dict[str, str]:
    if isinstance(exc, HTTPError):
        message = f"endpoint respondeu HTTP {exc.code}"
    elif isinstance(exc, URLError):
        message = "não foi possível conectar ao endpoint"
    else:
        message = str(exc)
    if secret and len(secret.strip()) >= 4:
        message = message.replace(secret.strip(), "[redacted]")
    return {"code": "model_discovery_failed", "message": message}
