"""Persistent configuration and recommended small local Ollama models for catfight."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

RECOMMENDED_MODELS: list[tuple[str, str, str]] = [
    ("qwen2.5-coder:3b", "~2.0 GB", "Fastest small code model — great default Red Cat on laptops"),
    ("qwen2.5-coder:7b", "~4.7 GB", "Strong code & security reasoning — ideal for 8–16 GB RAM"),
    ("deepseek-r1:7b", "~4.7 GB", "Step-by-step adversarial reasoning — great second opinion"),
    ("llama3.2:3b", "~2.0 GB", "Lightweight generalist — fast Blue Cat skeptic"),
    ("gemma3:4b", "~3.3 GB", "Clean structured JSON output — low false positives"),
    ("phi4-mini", "~2.5 GB", "Compact logic & security verifier"),
]


@dataclass
class CatfightConfig:
    project_dir: str = ""
    ollama_url: str = "http://127.0.0.1:11434"
    model_a: str = "qwen2.5-coder:3b"   # Red Cat (Attacker)
    model_b: str = "llama3.2:3b"        # Blue Cat (Defender)
    template: str = "balanced"          # balanced | strict | chill
    red_context: str = ""               # Optional custom instructions for Red Cat
    blue_context: str = ""              # Optional custom instructions for Blue Cat
    max_chunk_lines: int = 80           # Keep chunks small for local 3B-7B models & human readability
    timeout_secs: int = 120

    def clamp(self) -> "CatfightConfig":
        self.max_chunk_lines = max(20, min(300, int(self.max_chunk_lines)))
        self.timeout_secs = max(15, min(600, int(self.timeout_secs)))
        return self

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def get_config_dir(override: str | Path | None = None) -> Path:
    if override:
        return Path(override).expanduser().resolve()
    xdg = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return xdg / "catfight"


def load_config(config_dir: Path) -> CatfightConfig:
    path = config_dir / "config.json"
    if not path.exists():
        return CatfightConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return CatfightConfig()
        return CatfightConfig(
            project_dir=str(raw.get("project_dir", "") or ""),
            ollama_url=str(raw.get("ollama_url", "http://127.0.0.1:11434") or "http://127.0.0.1:11434"),
            model_a=str(raw.get("model_a", "qwen2.5-coder:3b") or "qwen2.5-coder:3b"),
            model_b=str(raw.get("model_b", "llama3.2:3b") or "llama3.2:3b"),
            template=str(raw.get("template", "balanced") or "balanced"),
            red_context=str(raw.get("red_context", "") or ""),
            blue_context=str(raw.get("blue_context", "") or ""),
            max_chunk_lines=int(raw.get("max_chunk_lines", 80)),
            timeout_secs=int(raw.get("timeout_secs", 120)),
        ).clamp()
    except Exception:
        return CatfightConfig()


def save_config(cfg: CatfightConfig, config_dir: Path) -> Path:
    cfg.clamp()
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / "config.json"
    path.write_text(json.dumps(cfg.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
