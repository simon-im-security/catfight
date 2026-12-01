"""Zero-git SHA-256 folder snapshot, unified diff generator, and per-function/hunk chunker."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Only skip huge dependency/bytecode caches that hold tens of thousands of third-party files.
# NOTE: `.git/hooks/*`, `.git/config`, lockfiles, and `dist/`/`build/` are intentionally NOT skipped!
SKIP_DIRS = {
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".next",
    ".catfight",
}

HIGH_RISK_GIT_PATHS = {".git/config"}

CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".java", ".kt", ".c", ".cpp", ".h", ".hpp",
    ".cs", ".rb", ".php", ".sh", ".bash", ".zsh", ".ps1", ".sql", ".yaml", ".yml", ".json", ".toml",
    ".tf", ".hcl", ".dockerfile", ".md", ".html", ".xml", ".ini", ".conf", ".env", ".lock", ".sum",
}

FUNC_DEF_RE = re.compile(
    r"^\s*(?:async\s+)?(?:def|class|function|func|fn|pub\s+fn|export\s+(?:async\s+)?function)\s+([A-Za-z_][A-Za-z0-9_]*)"
)

MAX_FILE_BYTES = 512 * 1024  # 512 KB cap per text file


@dataclass
class DiffChunk:
    file_path: str
    symbol: str
    change_type: str  # modified | added | deleted
    diff_text: str
    added_lines: int
    removed_lines: int


def _is_code_file(path: Path, rel: str = "") -> bool:
    norm = rel.replace("\\", "/")
    # Always inspect .git/hooks/* and .git/config (classic persistence/RCE hiding spots)
    if norm.startswith(".git/hooks/") or norm in HIGH_RISK_GIT_PATHS:
        return not path.name.endswith(".sample")
    if norm.startswith(".git/"):
        return False
    if path.name.lower() in {"dockerfile", "makefile", "jenkinsfile"}:
        return True
    return path.suffix.lower() in CODE_EXTENSIONS


def _snapshot_path_for(project_dir: Path, config_dir: Path) -> Path:
    key = hashlib.sha256(str(project_dir.resolve()).encode("utf-8")).hexdigest()[:16]
    return config_dir / "snapshots" / f"{key}.json"


def _read_text_safe(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
        raw = path.read_bytes()
        if b"\x00" in raw[:4096]:
            return None  # binary file
        return raw.decode("utf-8", errors="replace")
    except Exception:
        return None


def scan_folder(project_dir: Path) -> dict[str, dict[str, Any]]:
    """Walk project_dir (no git binary) and return rel_path -> {sha256, content}."""
    files: dict[str, dict[str, Any]] = {}
    root = project_dir.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        curr = Path(dirpath)
        rel_dir = str(curr.relative_to(root)).replace("\\", "/") if curr != root else ""
        if rel_dir == ".git":
            # Only descend into .git/hooks (skip huge .git/objects packfiles)
            dirnames[:] = [d for d in dirnames if d == "hooks"]
        else:
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            fp = curr / fn
            rel = str(fp.relative_to(root)).replace("\\", "/")
            if not fp.is_file() or not _is_code_file(fp, rel):
                continue
            text = _read_text_safe(fp)
            if text is None:
                continue
            files[rel] = {
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "content": text,
            }
    return files


def save_snapshot(
    project_dir: Path,
    config_dir: Path,
    files_override: dict[str, dict[str, Any]] | None = None,
) -> tuple[Path, int]:
    """Take a clean SHA-256 + text snapshot of project_dir so future diffs need zero git."""
    files = files_override if files_override is not None else scan_folder(project_dir)
    snap_path = _snapshot_path_for(project_dir, config_dir)
    snap_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "project_dir": str(project_dir.resolve()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "file_count": len(files),
        "files": files,
    }
    snap_path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    return snap_path, len(files)


def load_snapshot(project_dir: Path, config_dir: Path) -> dict[str, Any] | None:
    snap_path = _snapshot_path_for(project_dir, config_dir)
    if not snap_path.exists():
        return None
    try:
        return json.loads(snap_path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _detect_symbol(full_text: str, start_line: int) -> str:
    """Walk upwards from start_line to find the nearest enclosing function/class name."""
    lines = full_text.splitlines()
    idx = min(max(0, start_line - 1), len(lines) - 1) if lines else -1
    while idx >= 0:
        m = FUNC_DEF_RE.match(lines[idx])
        if m:
            return m.group(1)
        idx -= 1
    return "<top-level>"


def _split_diff_into_hunks(file_path: str, old_text: str, new_text: str, max_chunk_lines: int) -> list[DiffChunk]:
    """Split a file's unified diff into small per-hunk / per-function chunks."""
    diff_lines = list(
        difflib.unified_diff(
            old_text.splitlines(),
            new_text.splitlines(),
            fromfile=f"a/{file_path}",
            tofile=f"b/{file_path}",
            lineterm="",
            n=3,
        )
    )
    if not diff_lines:
        return []

    hunks: list[tuple[int, list[str]]] = []
    cur_hunk: list[str] = []
    cur_start = 1
    hunk_header_re = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

    for line in diff_lines[2:]:  # skip --- / +++ headers
        m = hunk_header_re.match(line)
        if m:
            if cur_hunk:
                hunks.append((cur_start, cur_hunk))
            cur_start = int(m.group(1))
            cur_hunk = [line]
        else:
            cur_hunk.append(line)
    if cur_hunk:
        hunks.append((cur_start, cur_hunk))

    chunks: list[DiffChunk] = []
    for start_line, hlines in hunks:
        symbol = _detect_symbol(new_text or old_text, start_line)
        # If a single hunk is huge, slice it cleanly into <= max_chunk_lines pieces
        for offset in range(0, len(hlines), max_chunk_lines):
            part = hlines[offset : offset + max_chunk_lines]
            added = sum(1 for l in part if l.startswith("+") and not l.startswith("+++"))
            removed = sum(1 for l in part if l.startswith("-") and not l.startswith("---"))
            chunk_label = symbol if offset == 0 else f"{symbol} (part {offset // max_chunk_lines + 1})"
            chunks.append(
                DiffChunk(
                    file_path=file_path,
                    symbol=chunk_label,
                    change_type="modified",
                    diff_text="\n".join(part),
                    added_lines=added,
                    removed_lines=removed,
                )
            )
    return chunks


def compute_folder_diff_chunks(
    project_dir: Path,
    snapshot: dict[str, Any],
    max_chunk_lines: int = 80,
) -> list[DiffChunk]:
    """Compare live project_dir against saved SHA-256 snapshot and return small reviewable DiffChunks."""
    old_files: dict[str, dict[str, Any]] = snapshot.get("files", {})
    cur_files = scan_folder(project_dir)
    chunks: list[DiffChunk] = []

    for rel in sorted(cur_files.keys()):
        cur = cur_files[rel]
        if rel not in old_files:
            # Brand new file — chunk its lines cleanly
            lines = cur["content"].splitlines()
            for offset in range(0, max(1, len(lines)), max_chunk_lines):
                part = lines[offset : offset + max_chunk_lines]
                sym = _detect_symbol(cur["content"], offset + 1)
                diff_body = "\n".join(f"+{l}" for l in part)
                chunks.append(
                    DiffChunk(
                        file_path=rel,
                        symbol=sym,
                        change_type="added",
                        diff_text=f"@@ -0,0 +{offset + 1},{len(part)} @@ (new file)\n{diff_body}",
                        added_lines=len(part),
                        removed_lines=0,
                    )
                )
        elif cur["sha256"] != old_files[rel]["sha256"]:
            chunks.extend(
                _split_diff_into_hunks(rel, old_files[rel]["content"], cur["content"], max_chunk_lines=max_chunk_lines)
            )

    return chunks
