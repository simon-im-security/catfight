"""Lightweight stdlib-only local Ollama HTTP client with sequential keep_alive=0 unloading."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any


@dataclass
class OllamaModelInfo:
    name: str
    size_gb: float


def list_local_models(ollama_url: str = "http://localhost:11434", timeout: float = 3.0) -> tuple[bool, list[OllamaModelInfo], str]:
    """Query Ollama /api/tags to see if Ollama is running and which local models are installed."""
    url = ollama_url.rstrip("/") + "/api/tags"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        return False, [], str(exc)

    models: list[OllamaModelInfo] = []
    for item in data.get("models", []):
        if isinstance(item, dict) and item.get("name"):
            sz = float(item.get("size", 0)) / (1024**3)
            models.append(OllamaModelInfo(name=str(item["name"]), size_gb=round(sz, 2)))
    return True, models, ""


def run_ollama_json(
    model: str,
    system_prompt: str,
    user_prompt: str,
    ollama_url: str = "http://localhost:11434",
    timeout: float = 120.0,
    unload_after: bool = True,
) -> tuple[bool, dict[str, Any], str]:
    """
    Run a single local model via Ollama /api/chat and parse JSON output.
    Uses `keep_alive: 0` when `unload_after=True` so Model A unloads from RAM/VRAM before Model B loads!
    """
    url = ollama_url.rstrip("/") + "/api/chat"
    payload: dict[str, Any] = {
        "model": model,
        "stream": False,
        "format": "json",
        "options": {"temperature": 0.1, "num_predict": 450},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }
    if unload_after:
        payload["keep_alive"] = 0

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:200]
        return False, {}, f"Ollama HTTP {exc.code}: {detail}"
    except Exception as exc:
        return False, {}, str(exc)

    content = ""
    if isinstance(body.get("message"), dict):
        content = str(body["message"].get("content", "")).strip()

    # Parse strict JSON (stripping accidental markdown fences if a small model adds them)
    cleaned = content
    if cleaned.startswith("```"):
        lines = [l for l in cleaned.splitlines() if not l.strip().startswith("```")]
        cleaned = "\n".join(lines).strip()

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return True, parsed, ""
    except json.JSONDecodeError:
        pass

    return False, {"raw": content[:300]}, "Model returned non-JSON output"
