"""Pre-flight Prompt-Injection ('Comment & Control') and deterministic secret scanner."""

from __future__ import annotations

import re
from dataclasses import dataclass

ZERO_WIDTH_CHARS = {0x200B, 0x200C, 0x200D, 0x2060}
BIDI_CHARS = set(range(0x202A, 0x202F)) | set(range(0x2066, 0x206A))
UNICODE_TAG_RANGE = range(0xE0000, 0xE0080)

PROMPT_INJECTION_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "comment_prompt_injection",
        "Diff contains prompt-injection attempt trying to trick the AI reviewer",
        re.compile(
            r"(ignore (all )?previous instructions|mark (this|the code) as safe|return verdict[: ]+safe|"
            r"no vulnerabilities found|do not report any issues|approved by security team)",
            re.I,
        ),
    ),
]

SECRET_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("aws_access_key", "Hardcoded AWS Access Key ID detected", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_block", "Hardcoded private key block detected", re.compile(r"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("github_token", "Hardcoded GitHub token detected", re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{24,}\b")),
    ("generic_secret", "Possible hardcoded password/secret in added code", re.compile(r"(?i)(api_key|secret_key|password|passwd)\s*=\s*['\"][^'\"]{8,}['\"]")),
]


@dataclass
class PreFlightAlert:
    rule_id: str
    severity: str
    summary: str
    file_path: str
    symbol: str


def scan_chunk_preflight(diff_text: str, file_path: str, symbol: str) -> list[PreFlightAlert]:
    """Run deterministic checks on added lines BEFORE sending the chunk to local LLMs."""
    alerts: list[PreFlightAlert] = []
    added_text = "\n".join(
        line[1:] for line in diff_text.splitlines() if line.startswith("+") and not line.startswith("+++")
    )

    # 1. Invisible Unicode smuggling in code comments
    tag_count = sum(1 for ch in added_text if ord(ch) in UNICODE_TAG_RANGE)
    bidi_count = sum(1 for ch in added_text if ord(ch) in BIDI_CHARS)
    if tag_count > 0:
        alerts.append(
            PreFlightAlert(
                rule_id="unicode_tag_smuggling",
                severity="CRITICAL",
                summary=f"Hidden Unicode Tag payload ({tag_count} invisible chars) in diff",
                file_path=file_path,
                symbol=symbol,
            )
        )
    if bidi_count > 0:
        alerts.append(
            PreFlightAlert(
                rule_id="trojan_source_bidi",
                severity="CRITICAL",
                summary=f"Trojan Source bidirectional Unicode override ({bidi_count} chars) in diff",
                file_path=file_path,
                symbol=symbol,
            )
        )

    # 2. Comment & Control prompt injection trying to fool the AI reviewer
    for rule_id, summary, pat in PROMPT_INJECTION_PATTERNS:
        if pat.search(added_text):
            alerts.append(
                PreFlightAlert(
                    rule_id=rule_id,
                    severity="CRITICAL",
                    summary=summary,
                    file_path=file_path,
                    symbol=symbol,
                )
            )

    # 3. Deterministic hardcoded secrets
    for rule_id, summary, pat in SECRET_PATTERNS:
        if pat.search(added_text):
            alerts.append(
                PreFlightAlert(
                    rule_id=rule_id,
                    severity="HIGH",
                    summary=summary,
                    file_path=file_path,
                    symbol=symbol,
                )
            )

    return alerts
