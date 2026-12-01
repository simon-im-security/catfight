"""catfight CLI — zero-git local dual-LLM adversarial code security reviewer."""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

from catfight import __version__
from catfight.banner import BOLD, DIM, GINGER, GREEN, RED, RESET, TEAL, c, print_banner
from catfight.config import (
    RECOMMENDED_MODELS,
    CatfightConfig,
    get_config_dir,
    load_config,
    save_config,
)
from catfight.consensus import export_sarif, review_chunk_dual_ollama
from catfight.demo import print_verdict_report, run_demo
from catfight.diff_engine import compute_folder_diff_chunks, load_snapshot, save_snapshot, scan_folder
from catfight.ollama_client import list_local_models
from catfight.ollama_setup import ensure_ollama_ready, start_ollama_server
from catfight.templates import REVIEW_TEMPLATES


def _read_menu_choice(options: list[tuple[str, str, str]]) -> str | None:
    """Claude-style interactive arrow-key menu with ginger ❯ pointer, plain-English About bar & Esc to quit."""
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None

    try:
        import select
        import termios
        import tty
    except ImportError:
        for idx, (_, label, desc) in enumerate(options, start=1):
            print(f"  [{idx}] {label} — {desc}")
        raw = input("\n  Select an option (Enter to quit): ").strip()
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return options[int(raw) - 1][0]
        return None

    selected = 0
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    total_lines = len(options) + 5

    def _render(first: bool = False) -> None:
        if not first:
            sys.stdout.write(f"\r\033[{total_lines}A")
        sys.stdout.write(c(f"  Use ↑/↓ or 1-{len(options)} to select, Enter to run, Esc to go back:\033[K\r\n\033[K\r\n", DIM))
        for idx, (_, label, _) in enumerate(options):
            num = f"{idx + 1}."
            if idx == selected:
                sys.stdout.write(f"  {GINGER}{BOLD}❯ {num:<3} {label}{RESET}\033[K\r\n")
            else:
                sys.stdout.write(f"    {DIM}{num:<3}{RESET} {label}\033[K\r\n")
        desc = options[selected][2]
        sys.stdout.write(f"  {GINGER}{'─' * 64}{RESET}\033[K\r\n")
        sys.stdout.write(f"  {TEAL}About:{RESET} {desc}\033[K\r\n")
        sys.stdout.write("\033[K\r\n")
        sys.stdout.flush()

    try:
        tty.setraw(fd)
        while select.select([fd], [], [], 0.01)[0]:
            os.read(fd, 16)
        _render(first=True)
        while True:
            b = os.read(fd, 1)
            if not b or b == b"\x03":
                return None
            if b in (b"\r", b"\n"):
                return options[selected][0]
            if b == b"\x1b":
                if select.select([fd], [], [], 0.06)[0]:
                    seq = os.read(fd, 2)
                    if seq in (b"[A", b"OA"):
                        selected = (selected - 1) % len(options)
                    elif seq in (b"[B", b"OB"):
                        selected = (selected + 1) % len(options)
                    else:
                        while select.select([fd], [], [], 0.01)[0]:
                            os.read(fd, 8)
                else:
                    return None
            elif b in (b"k", b"K"):
                selected = (selected - 1) % len(options)
            elif b in (b"j", b"J"):
                selected = (selected + 1) % len(options)
            elif b"1" <= b <= b"9" and int(b.decode("ascii")) <= len(options):
                selected = int(b.decode("ascii")) - 1
                _render(first=False)
                return options[selected][0]
            _render(first=False)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        sys.stdout.write("\n")
        sys.stdout.flush()


def _prompt_text(prompt: str) -> str | None:
    """
    Clean line input that supports Backspace, Enter to submit, bare Esc to cancel (returns None),
    and silently ignores arrow keys so `^[` / `^[[A` never leak onto the screen.
    """
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        try:
            return input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            return None

    try:
        import select
        import termios
        import tty
    except ImportError:
        try:
            return input(prompt).strip()
        except (EOFError, KeyboardInterrupt):
            return None

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    buf: list[str] = []
    sys.stdout.write(prompt)
    sys.stdout.flush()

    try:
        tty.setraw(fd)
        while True:
            b = os.read(fd, 1)
            if not b or b == b"\x03":  # Ctrl+C
                sys.stdout.write("\r\n")
                sys.stdout.flush()
                return None
            if b in (b"\r", b"\n"):
                sys.stdout.write("\r\n")
                sys.stdout.flush()
                return "".join(buf).strip()
            if b == b"\x1b":
                if select.select([fd], [], [], 0.06)[0]:
                    # Drain arrow/function escape sequence silently (no ^[[A garbage!)
                    os.read(fd, 8)
                    continue
                sys.stdout.write("\r\n")
                sys.stdout.flush()
                return None
            if b in (b"\x7f", b"\x08"):  # Backspace
                if buf:
                    buf.pop()
                    sys.stdout.write("\b \b")
                    sys.stdout.flush()
                continue
            # Printable ASCII / UTF-8 character
            try:
                ch = b.decode("utf-8")
                if ch.isprintable():
                    buf.append(ch)
                    sys.stdout.write(ch)
                    sys.stdout.flush()
            except UnicodeDecodeError:
                continue
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _wait_return() -> bool:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    print(c("  [Esc / Enter] Return to menu", DIM))
    try:
        import select
        import termios
        import tty

        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            while True:
                b = os.read(fd, 1)
                if not b or b == b"\x03":
                    return False
                if b in (b"\r", b"\n"):
                    return True
                if b == b"\x1b":
                    if select.select([fd], [], [], 0.06)[0]:
                        os.read(fd, 8)
                        continue
                    return True
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
            sys.stdout.write("\n")
            sys.stdout.flush()
    except Exception:
        return False


def _run_cancellable(fn) -> bool:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        fn()
        return True
    try:
        import select
        import termios
    except ImportError:
        fn()
        return True

    done = threading.Event()
    err: list[BaseException] = []

    def _worker() -> None:
        try:
            fn()
        except BaseException as exc:
            err.append(exc)
        finally:
            done.set()

    fd = sys.stdin.fileno()
    old_tty = termios.tcgetattr(fd)
    new_tty = termios.tcgetattr(fd)
    new_tty[3] &= ~(termios.ICANON | termios.ECHO)
    new_tty[6][termios.VMIN] = 1
    new_tty[6][termios.VTIME] = 0

    t = threading.Thread(target=_worker, daemon=True)
    try:
        termios.tcsetattr(fd, termios.TCSANOW, new_tty)
        t.start()
        while not done.is_set():
            if select.select([fd], [], [], 0.05)[0]:
                b = os.read(fd, 1)
                if b == b"\x03":
                    print(c("\n  Cancelled.", DIM))
                    return False
                if b == b"\x1b":
                    if select.select([fd], [], [], 0.05)[0]:
                        os.read(fd, 8)
                        continue
                    print(c("\n  Cancelled (Esc).", DIM))
                    return False
        if err:
            raise err[0]
        return True
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_tty)
        while select.select([fd], [], [], 0.01)[0]:
            os.read(fd, 16)


UNSAFE_SYSTEM_DIRS = (
    "/mnt/c/windows",
    "/mnt/c/program files",
    "/usr",
    "/etc",
    "/proc",
    "/sys",
    "/var",
)


def _is_os_system_dir(path: Path) -> bool:
    norm = str(path.resolve()).replace("\\", "/").lower().rstrip("/")
    if norm in ("", "/", "/mnt", "/mnt/c"):
        return True
    return any(norm == bad or norm.startswith(bad + "/") for bad in UNSAFE_SYSTEM_DIRS)


def _ensure_project_dir(cfg: CatfightConfig, config_dir: Path, cli_dir: str | None) -> Path | None:
    """Return configured project folder, or prompt the user to pick one if none is set yet."""
    if cli_dir:
        return Path(cli_dir).expanduser().resolve()
    if cfg.project_dir:
        p = Path(cfg.project_dir).expanduser().resolve()
        if not _is_os_system_dir(p):
            return p
        print(c(f"  ! '{p}' is an OS system folder — please pick an actual code folder instead.", GINGER))
        cfg.project_dir = ""
        save_config(cfg, config_dir)
    if not sys.stdin.isatty():
        return Path.cwd().resolve()

    print(c("  No project folder set yet (press Esc to cancel).", GINGER))
    raw = _prompt_text("  Enter path to your code folder (e.g. ~/catfight-test-app): ")
    if not raw:
        print(c("  Cancelled — no folder picked.\n", DIM))
        return None
    chosen = Path(raw).expanduser().resolve()
    if _is_os_system_dir(chosen):
        print(c(f"  ! Refusing to scan OS system folder: {chosen}. Pick a code project folder instead.\n", RED))
        return None
    if not chosen.is_dir():
        print(c(f"  ! Folder not found: {chosen}\n", RED))
        return None
    cfg.project_dir = str(chosen)
    save_config(cfg, config_dir)
    print(c(f"  ✓ Project folder set to {chosen}\n", GREEN))
    return chosen


def cmd_snapshot(cfg: CatfightConfig, config_dir: Path, cli_dir: str | None = None) -> int:
    proj = _ensure_project_dir(cfg, config_dir, cli_dir)
    if proj is None:
        return 1
    if not proj.is_dir():
        print(c(f"  ! Folder not found: {proj}", RED))
        return 1
    snap_path, count = save_snapshot(proj, config_dir)
    print(c(f"  ✓ Clean snapshot saved for {proj} ({count} code files)", GREEN))
    print(c(f"    Stored at: {snap_path}\n", DIM))
    return 0


def cmd_diff(cfg: CatfightConfig, config_dir: Path, cli_dir: str | None = None) -> int:
    proj = _ensure_project_dir(cfg, config_dir, cli_dir)
    if proj is None:
        return 1
    snap = load_snapshot(proj, config_dir)
    if not snap:
        print(c(f"  No snapshot yet for {proj}. Run Snapshot first!", GINGER))
        return 1
    chunks = compute_folder_diff_chunks(proj, snap, max_chunk_lines=cfg.max_chunk_lines)
    if not chunks:
        print(c("  ✓ No code changes since last snapshot.\n", GREEN))
        return 0
    print(c(f"  Found {len(chunks)} changed chunk(s) in {proj}:\n", TEAL + BOLD))
    for i, ch in enumerate(chunks, start=1):
        print(c(f"  [{i}] {ch.file_path} :: {ch.symbol} (+{ch.added_lines}/-{ch.removed_lines})", BOLD))
        for line in ch.diff_text.splitlines():
            if line.startswith("+") and not line.startswith("+++"):
                print(c(f"      {line}", GREEN))
            elif line.startswith("-") and not line.startswith("---"):
                print(c(f"      {line}", RED))
            else:
                print(c(f"      {line}", DIM))
        print()
    return 0


def cmd_fight(
    cfg: CatfightConfig,
    config_dir: Path,
    cli_dir: str | None = None,
    sarif_out: str | None = None,
    review_all: bool = False,
) -> int:
    proj = _ensure_project_dir(cfg, config_dir, cli_dir)
    if proj is None:
        return 1
    snap = load_snapshot(proj, config_dir)
    if not snap:
        if review_all:
            snap = {"files": {}}
        else:
            print(c(f"  No 'before' baseline saved yet for {proj} — reviewing all code files directly.", GINGER))
            snap = {"files": {}}

    chunks = compute_folder_diff_chunks(proj, snap, max_chunk_lines=cfg.max_chunk_lines)
    if not chunks:
        print(c("  ✓ No code changes since snapshot. Nothing to fight over!\n", GREEN))
        return 0

    ok, local_models, err = list_local_models(cfg.ollama_url)
    if not ok:
        # Try starting local Ollama automatically first if installed
        if start_ollama_server(cfg.ollama_url, wait_secs=5.0):
            ok, local_models, err = list_local_models(cfg.ollama_url)

    if not ok:
        print(c(f"  ! Local Ollama is not running at {cfg.ollama_url}.", GINGER))
        print(c("    Run Option 5 (Auto-Setup Ollama & Models) or `catfight setup` to install/start it.\n", DIM))
        return 1

    installed_names = {m.name for m in local_models}
    missing = [m for m in (cfg.model_a, cfg.model_b) if m not in installed_names and f"{m}:latest" not in installed_names]
    if missing:
        print(c(f"  ! Missing local model(s): {', '.join(missing)}", GINGER))
        print(c("    Run Option 5 (Auto-Setup Ollama & Models) or `catfight setup` to pull them automatically.\n", DIM))
        return 1

    tpl = REVIEW_TEMPLATES.get(cfg.template, REVIEW_TEMPLATES["balanced"])
    print(c(f"  Reviewing {len(chunks)} chunk(s) sequentially (one model in RAM at a time):", TEAL + BOLD))
    print(c(f"    Template : {tpl.name} ({tpl.key})", DIM))
    print(c(f"    Red Cat  : {cfg.model_a}" + (" (+ custom context)" if cfg.red_context else ""), DIM))
    print(c(f"    Blue Cat : {cfg.model_b}" + (" (+ custom context)" if cfg.blue_context else "") + "\n", DIM))

    results = []
    for idx, ch in enumerate(chunks, start=1):
        print(c(f"  [{idx}/{len(chunks)}] Fighting over {ch.file_path} :: {ch.symbol}...", DIM))
        verdict = review_chunk_dual_ollama(
            chunk=ch,
            model_a=cfg.model_a,
            model_b=cfg.model_b,
            ollama_url=cfg.ollama_url,
            timeout=cfg.timeout_secs,
            template=cfg.template,
            red_context=cfg.red_context,
            blue_context=cfg.blue_context,
        )
        results.append(verdict)

    print()
    print_verdict_report(results)

    if sarif_out:
        out_p = export_sarif(results, Path(sarif_out))
        print(c(f"  ✓ SARIF 2.1.0 report written -> {out_p}\n", GREEN))

    blocked = any(r.consensus == "BLOCK" for r in results)
    return 2 if blocked else 0


def cmd_watch(
    cfg: CatfightConfig,
    config_dir: Path,
    cli_dir: str | None = None,
    interval: float = 1.0,
    debounce_secs: float = 5.0,
) -> int:
    """Continuously watch project folder, wait for edits to settle (5s quiet), then run Red Cat vs Blue Cat."""
    proj = _ensure_project_dir(cfg, config_dir, cli_dir)
    if proj is None:
        return 1

    ok, local_models, _ = list_local_models(cfg.ollama_url)
    if not ok and start_ollama_server(cfg.ollama_url, wait_secs=5.0):
        ok, local_models, _ = list_local_models(cfg.ollama_url)
    if not ok:
        print(c(f"  ! Local Ollama is not running at {cfg.ollama_url}. Run Option 6 (Setup Local AI) first.\n", GINGER))
        return 1

    installed_names = {m.name for m in local_models}
    missing = [m for m in (cfg.model_a, cfg.model_b) if m not in installed_names and f"{m}:latest" not in installed_names]
    if missing:
        print(c(f"  ! Missing local model(s): {', '.join(missing)}", GINGER))
        print(c("    Run Option 6 (Setup Local AI) or `catfight setup` to pull them first.\n", DIM))
        return 1

    snap = load_snapshot(proj, config_dir)
    if not snap:
        _, count = save_snapshot(proj, config_dir)
        snap = load_snapshot(proj, config_dir)
        print(c(f"  ✓ Created initial baseline ({count} files).", GREEN))

    interval = max(0.5, float(interval))
    debounce_secs = max(0.0, float(debounce_secs))
    print(c(f"  Auto-watching {proj} (waits {debounce_secs:g}s after edits settle, press Esc to stop)...", TEAL + BOLD))
    print(c(f"  Red Cat = {cfg.model_a}  |  Blue Cat = {cfg.model_b}\n", DIM))

    stop_event = threading.Event()

    def _watch_worker() -> None:
        nonlocal snap
        pending_hashes: dict[str, str] | None = None
        last_change_ts = 0.0

        while not stop_event.is_set():
            assert snap is not None
            cur_files = scan_folder(proj)
            if stop_event.is_set():
                return

            cur_hashes = {k: v["sha256"] for k, v in cur_files.items()}
            base_hashes = {k: v["sha256"] for k, v in snap.get("files", {}).items()}

            if cur_hashes != base_hashes:
                if pending_hashes is None:
                    print(c(f"  ~ Changes detected — waiting {debounce_secs:g}s for edits to settle...", DIM), flush=True)
                    pending_hashes = cur_hashes
                    last_change_ts = time.time()
                elif cur_hashes != pending_hashes:
                    # Still being edited — reset quiet timer
                    pending_hashes = cur_hashes
                    last_change_ts = time.time()
                elif (time.time() - last_change_ts) >= debounce_secs:
                    # Quiet for debounce_secs -> freeze pre-review snapshot and run catfight!
                    pre_review_files = cur_files
                    chunks = compute_folder_diff_chunks(proj, snap, max_chunk_lines=cfg.max_chunk_lines)
                    pending_hashes = None
                    if chunks and not stop_event.is_set():
                        print(c(f"  ! Edits settled ({len(chunks)} changed chunk(s)) — starting catfight...\n", GINGER), flush=True)
                        results = []
                        for idx, ch in enumerate(chunks, start=1):
                            if stop_event.is_set():
                                return
                            print(c(f"  [{idx}/{len(chunks)}] Fighting over {ch.file_path} :: {ch.symbol}...", DIM), flush=True)
                            v = review_chunk_dual_ollama(
                                chunk=ch,
                                model_a=cfg.model_a,
                                model_b=cfg.model_b,
                                ollama_url=cfg.ollama_url,
                                timeout=cfg.timeout_secs,
                                template=cfg.template,
                                red_context=cfg.red_context,
                                blue_context=cfg.blue_context,
                            )
                            if stop_event.is_set():
                                return
                            results.append(v)
                        print(flush=True)
                        print_verdict_report(results)
                        save_snapshot(proj, config_dir, files_override=pre_review_files)
                        snap = load_snapshot(proj, config_dir)
                        print(c("  Watching for next change (press Esc to stop)...\n", DIM), flush=True)
            else:
                pending_hashes = None

            stop_event.wait(interval)

    worker = threading.Thread(target=_watch_worker, daemon=True)
    worker.start()

    use_esc = sys.stdin.isatty() and sys.stdout.isatty()
    old_tty = None
    fd = None
    if use_esc:
        try:
            import select
            import termios

            fd = sys.stdin.fileno()
            old_tty = termios.tcgetattr(fd)
            new_tty = termios.tcgetattr(fd)
            new_tty[3] &= ~(termios.ICANON | termios.ECHO)
            new_tty[6][termios.VMIN] = 1
            new_tty[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSANOW, new_tty)
        except Exception:
            use_esc = False

    try:
        while worker.is_alive():
            if use_esc and fd is not None:
                import select

                if select.select([fd], [], [], 0.05)[0]:
                    b = os.read(fd, 1)
                    if b == b"\x03":
                        stop_event.set()
                        print(c("\n  Auto-watch stopped.\n", DIM))
                        return 0
                    if b == b"\x1b":
                        if select.select([fd], [], [], 0.05)[0]:
                            os.read(fd, 8)
                            continue
                        stop_event.set()
                        print(c("\n  Auto-watch stopped (Esc).\n", DIM))
                        return 0
            else:
                time.sleep(0.1)
        return 0
    except KeyboardInterrupt:
        stop_event.set()
        print(c("\n  Auto-watch stopped.\n", DIM))
        return 0
    finally:
        stop_event.set()
        if old_tty is not None and fd is not None:
            import termios

            termios.tcsetattr(fd, termios.TCSADRAIN, old_tty)


def cmd_models(cfg: CatfightConfig) -> int:
    ok, installed, err = list_local_models(cfg.ollama_url)
    if ok:
        print(c(f"  Local Ollama models ({cfg.ollama_url}):", TEAL + BOLD))
        if installed:
            for m in installed:
                print(f"    • {m.name:<28} ({m.size_gb} GB)")
        else:
            print(c("    No models pulled yet.", DIM))
    else:
        print(c(f"  Ollama not reachable at {cfg.ollama_url} ({err})", GINGER))

    print(c("\n  Recommended Small Models for Code Security Review:", TEAL + BOLD))
    for name, sz, desc in RECOMMENDED_MODELS:
        print(f"    • {c(name, BOLD):<34} {sz:<9} {c(desc, DIM)}")
    print(c("\n  Pull any model with: ollama pull <model-name>\n", DIM))
    return 0


def _pick_template(cfg: CatfightConfig) -> None:
    tpl_items = [(k, f"{t.name} ({k})", t.description) for k, t in REVIEW_TEMPLATES.items()]
    chosen = _read_menu_choice(tpl_items)
    if chosen and chosen in REVIEW_TEMPLATES:
        cfg.template = chosen


def cmd_settings(cfg: CatfightConfig, config_dir: Path) -> int:
    while True:
        proj_label = cfg.project_dir or "Not picked yet"
        tpl = REVIEW_TEMPLATES.get(cfg.template, REVIEW_TEMPLATES["balanced"])
        red_ctx = (cfg.red_context[:34] + "...") if len(cfg.red_context) > 34 else (cfg.red_context or "None (default)")
        blue_ctx = (cfg.blue_context[:34] + "...") if len(cfg.blue_context) > 34 else (cfg.blue_context or "None (default)")
        items = [
            ("template", f"Review Posture:           {tpl.name}", "Pick general strictness: Balanced (all-in-one), Strict/Paranoid, or Low-Noise."),
            ("red_context", f"Red Cat instructions:     {red_ctx}", "Your own general instructions given ONLY to Red Cat (Attacker)."),
            ("blue_context", f"Blue Cat instructions:    {blue_ctx}", "Your own general instructions given ONLY to Blue Cat (Defender)."),
            ("model_a", f"Red Cat model (Attacker): {cfg.model_a}", "First local Ollama model — hunts aggressively for exploits."),
            ("model_b", f"Blue Cat model (Defender):{cfg.model_b}", "Second local Ollama model — verifies impact and cuts false positives."),
            ("project_dir", f"Project folder to watch:  {proj_label}", "Choose which code folder catfight snapshots and diffs."),
            ("max_chunk_lines", f"Lines per review chunk:   {cfg.max_chunk_lines}", "Smaller chunks (40-80 lines) keep small local models accurate & readable."),
        ]
        choice = _read_menu_choice(items)
        if choice is None:
            break
        try:
            if choice == "template":
                _pick_template(cfg)
            elif choice == "red_context":
                v = _prompt_text("  Custom instructions for Red Cat ('clear' to reset, Esc to cancel): ")
                if v is not None:
                    if v.lower() == "clear":
                        cfg.red_context = ""
                    elif v:
                        cfg.red_context = v
            elif choice == "blue_context":
                v = _prompt_text("  Custom instructions for Blue Cat ('clear' to reset, Esc to cancel): ")
                if v is not None:
                    if v.lower() == "clear":
                        cfg.blue_context = ""
                    elif v:
                        cfg.blue_context = v
            elif choice == "project_dir":
                v = _prompt_text("  Enter full path to project folder (Esc to cancel): ")
                if v:
                    chosen = Path(v).expanduser().resolve()
                    if _is_os_system_dir(chosen):
                        print(c(f"  ! Refusing to scan OS system folder ({chosen}).\n", RED))
                    elif not chosen.is_dir():
                        print(c(f"  ! Folder not found: {chosen}\n", RED))
                    else:
                        cfg.project_dir = str(chosen)
            elif choice in ("model_a", "model_b"):
                cmd_models(cfg)
                v = _prompt_text(f"  Enter Ollama model name for {'Red Cat' if choice == 'model_a' else 'Blue Cat'} (Esc to cancel): ")
                if v:
                    setattr(cfg, choice, v)
            elif choice == "max_chunk_lines":
                v = _prompt_text("  Enter max lines per chunk (20 to 300, Esc to cancel): ")
                if v:
                    cfg.max_chunk_lines = int(v)
        except (ValueError, EOFError, KeyboardInterrupt):
            pass
        save_config(cfg, config_dir)

    print(c(f"  ✓ Settings saved to {config_dir / 'config.json'}\n", GREEN))
    return 0


def cmd_pick_folder(cfg: CatfightConfig, config_dir: Path) -> int:
    """Friendly prompt to pick or change the project folder."""
    cur = cfg.project_dir or str(Path.home())
    print(c(f"  Current folder: {cur}", DIM))
    raw = _prompt_text("  Enter your project folder path (e.g. ~/catfight-test-app, Esc to cancel): ")
    if not raw:
        print(c("  Cancelled.\n", DIM))
        return 0
    chosen = Path(raw).expanduser().resolve()
    if _is_os_system_dir(chosen):
        print(c(f"  ! Refusing to scan OS system folder ({chosen}) — pick a code project folder instead.\n", RED))
        return 1
    if not chosen.is_dir():
        print(c(f"  ! Folder not found: {chosen}\n", RED))
        return 1
    cfg.project_dir = str(chosen)
    save_config(cfg, config_dir)
    print(c(f"  ✓ Project folder saved: {chosen}", GREEN))
    print(c("    Next step: pick Option 2 to save your 'before' baseline.\n", DIM))
    return 0


def cmd_interactive(cfg: CatfightConfig, config_dir: Path, cli_dir: str | None = None) -> int:
    while True:
        active_proj = Path(cli_dir).expanduser().resolve() if cli_dir else (Path(cfg.project_dir) if cfg.project_dir else None)
        has_snap = bool(active_proj and load_snapshot(active_proj, config_dir) is not None)
        ollama_ok, _, _ = list_local_models(cfg.ollama_url, timeout=0.6)

        if active_proj:
            snap_note = c("(baseline saved)", GREEN) if has_snap else c("(needs baseline → pick 2)", GINGER)
            print(f"  {c('Folder :', BOLD)} {active_proj}  {snap_note}")
        else:
            print(f"  {c('Folder :', BOLD)} {c('Not picked yet → start with 1', GINGER)}")

        ollama_note = c("(Ollama ready)", GREEN) if ollama_ok else c("(Ollama not set up → pick 5)", GINGER)
        print(f"  {c('Models :', BOLD)} {cfg.model_a} vs {cfg.model_b}  {ollama_note}\n")

        folder_label = f"Choose Project Folder ({active_proj.name})" if active_proj else "Choose Project Folder"
        snap_label = "Save 'Before' Copy (Update Baseline)" if has_snap else "Save 'Before' Copy (Baseline)"
        setup_label = "Local AI Models & Ollama (Ready)" if ollama_ok else "Setup Local AI (Ollama & Models)"

        menu = [
            ("folder", folder_label, "Step 1: Pick the code folder you want catfight to watch for changes."),
            ("snapshot", snap_label, "Step 2: Saves a clean copy of your code before you (or an AI) edit it."),
            ("fight", "Check My Changes (Red Cat vs Blue Cat)", "Step 3: Compares your edits against the baseline and asks both AI models if it's safe."),
            ("watch", "Auto-Watch Folder (Review on Save)", "Watches your folder live, waits 5s after edits settle, then runs Red Cat vs Blue Cat."),
            ("diff", "Preview Changed Lines Only", "Quick look at what lines changed in your code without running AI."),
            ("setup", setup_label, "Installs Ollama, starts it in the background, and downloads your two small models."),
            ("settings", "Change AI Models & Instructions", "Swap Red Cat / Blue Cat models, strictness posture, or custom instructions."),
            ("demo", "Try a Safe Demo (No Setup Needed)", "See how catfight catches a SQL injection + hidden prompt attack in 3 seconds."),
        ]
        choice = _read_menu_choice(menu)
        if choice is None:
            print(c("  Exited catfight.", DIM))
            return 0

        if choice == "folder":
            cmd_pick_folder(cfg, config_dir)
            if not _wait_return():
                return 0
            continue

        if choice == "settings":
            cmd_settings(cfg, config_dir)
            continue

        if choice == "setup":
            ensure_ollama_ready(cfg.model_a, cfg.model_b, cfg.ollama_url)
            if not _wait_return():
                return 0
            continue

        if choice == "watch":
            cmd_watch(cfg, config_dir, cli_dir=cli_dir)
            continue

        # Ask for project folder first if not set yet
        if choice in ("fight", "snapshot", "diff") and not active_proj:
            if _ensure_project_dir(cfg, config_dir, cli_dir) is None:
                continue

        print(c("  Running... (press Esc to cancel)\n", DIM))
        actions = {
            "fight": lambda: cmd_fight(cfg, config_dir, cli_dir=cli_dir),
            "snapshot": lambda: cmd_snapshot(cfg, config_dir, cli_dir=cli_dir),
            "diff": lambda: cmd_diff(cfg, config_dir, cli_dir=cli_dir),
            "demo": run_demo,
        }
        if _run_cancellable(actions[choice]):
            if not _wait_return():
                return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="catfight", description="Local dual-LLM adversarial code security reviewer (Ollama, zero-git).")
    p.add_argument("--version", action="version", version=f"catfight {__version__}")
    p.add_argument("--no-banner", action="store_true", help="Suppress ASCII banner")
    p.add_argument("--config-dir", help="Override config/snapshot directory")
    p.add_argument("--project", help="Project folder to snapshot/review")

    sub = p.add_subparsers(dest="command")
    sub.add_parser("snapshot", help="Take a SHA-256 snapshot of the project folder")
    sub.add_parser("diff", help="Preview per-function/hunk diffs since snapshot")
    pf = sub.add_parser("review", help="Run Red Cat vs Blue Cat dual-model security review")
    pf.add_argument("--sarif", help="Export findings to a SARIF 2.1.0 file")
    pw = sub.add_parser("watch", help="Auto-watch project folder and review changes after edits settle")
    pw.add_argument("--interval", type=float, default=1.0, help="Poll interval in seconds (default: 1.0)")
    pw.add_argument("--debounce", type=float, default=5.0, help="Seconds of quiet before reviewing (default: 5.0)")
    sub.add_parser("models", help="List installed Ollama models and recommended small models")
    p_setup = sub.add_parser("setup", help="Auto-install Ollama, start server, and pull Red Cat & Blue Cat models")
    p_setup.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompts")
    sub.add_parser("demo", help="Run safe offline demo (no Ollama required)")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.no_banner:
        print_banner(__version__)

    config_dir = get_config_dir(args.config_dir)
    cfg = load_config(config_dir)

    if args.command == "snapshot":
        return cmd_snapshot(cfg, config_dir, cli_dir=args.project)
    if args.command == "diff":
        return cmd_diff(cfg, config_dir, cli_dir=args.project)
    if args.command == "review":
        return cmd_fight(cfg, config_dir, cli_dir=args.project, sarif_out=args.sarif)
    if args.command == "watch":
        return cmd_watch(cfg, config_dir, cli_dir=args.project, interval=args.interval, debounce_secs=args.debounce)
    if args.command == "models":
        return cmd_models(cfg)
    if args.command == "setup":
        ok = ensure_ollama_ready(cfg.model_a, cfg.model_b, cfg.ollama_url, auto_confirm=bool(args.yes))
        return 0 if ok else 1
    if args.command == "demo":
        return run_demo()
    return cmd_interactive(cfg, config_dir, cli_dir=args.project)
