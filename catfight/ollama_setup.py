"""Automatic local Ollama installer, service waiter/starter, and model puller for Linux."""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
import time

from catfight.banner import BOLD, DIM, GINGER, GREEN, RED, TEAL, c
from catfight.ollama_client import list_local_models


def is_ollama_installed() -> bool:
    return shutil.which("ollama") is not None


def _wait_for_ollama(ollama_url: str, wait_secs: float = 20.0) -> bool:
    """Poll Ollama API until it responds (handles slow cold-start after fresh systemd install)."""
    deadline = time.time() + wait_secs
    urls = [ollama_url]
    if "localhost" in ollama_url:
        urls.append(ollama_url.replace("localhost", "127.0.0.1"))
    while time.time() < deadline:
        for u in urls:
            ok, _, _ = list_local_models(u, timeout=1.5)
            if ok:
                return True
        time.sleep(0.5)
    return False


def start_ollama_server(ollama_url: str = "http://127.0.0.1:11434", wait_secs: float = 20.0) -> bool:
    """Wait for existing ollama systemd service or start `ollama serve` in the background."""
    if _wait_for_ollama(ollama_url, wait_secs=2.0):
        return True

    ollama_bin = shutil.which("ollama")
    if not ollama_bin:
        return False

    # If systemd service exists, try starting it first instead of conflicting on port 11434
    if shutil.which("systemctl"):
        res = subprocess.run(
            ["systemctl", "is-active", "ollama.service"],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if res.returncode == 0:
            return _wait_for_ollama(ollama_url, wait_secs=wait_secs)

    try:
        subprocess.Popen(
            [ollama_bin, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        return False

    return _wait_for_ollama(ollama_url, wait_secs=wait_secs)


def ensure_ollama_ready(
    model_a: str,
    model_b: str,
    ollama_url: str = "http://127.0.0.1:11434",
    auto_confirm: bool = False,
) -> bool:
    """
    Ensure Ollama is installed, running, and both Red Cat & Blue Cat models are pulled.
    Shows native installer & pull progress directly in the terminal.
    """
    freshly_installed = False

    # 1. Install Ollama if missing
    if not is_ollama_installed():
        if platform.system().lower() != "linux":
            print(c("  ! Ollama is not installed. Download it from https://ollama.com/download", RED))
            return False

        if not auto_confirm and sys.stdin.isatty():
            ans = input("  Ollama is not installed. Install it now via official script? [y/N]: ").strip().lower()
            if ans not in ("y", "yes"):
                print(c("  Skipped Ollama install.", DIM))
                return False

        if not shutil.which("curl"):
            print(c("  ! `curl` is required to install Ollama. Run: sudo apt install -y curl", RED))
            return False

        if not shutil.which("zstd"):
            print(c("  [0/3] Installing `zstd` (required by Ollama installer)...", TEAL + BOLD))
            if shutil.which("apt-get"):
                subprocess.run(["sudo", "apt-get", "update"], check=False)
                subprocess.run(["sudo", "apt-get", "install", "-y", "zstd"], check=False)
            elif shutil.which("dnf"):
                subprocess.run(["sudo", "dnf", "install", "-y", "zstd"], check=False)
            elif shutil.which("pacman"):
                subprocess.run(["sudo", "pacman", "-S", "--noconfirm", "zstd"], check=False)

        print(c("  [1/3] Running official Ollama installer natively (may ask for sudo password)...\n", TEAL + BOLD))
        res = subprocess.run(["sh", "-c", "curl -fsSL https://ollama.com/install.sh | sh"], check=False)
        if res.returncode != 0 or not is_ollama_installed():
            print(c("\n  ! Ollama installation failed.", RED))
            return False
        freshly_installed = True
        print(c("\n  ✓ Ollama installed.", GREEN))

    # 2. Wait for systemd service (after fresh install) or start `ollama serve`
    print(c("  [2/3] Waiting for local Ollama API to come online...", TEAL + BOLD))
    ready = _wait_for_ollama(ollama_url, wait_secs=20.0 if freshly_installed else 3.0)
    if not ready:
        print(c("        Starting `ollama serve` in the background...", DIM))
        ready = start_ollama_server(ollama_url, wait_secs=20.0)

    if not ready:
        print(c(f"  ! Ollama did not respond at {ollama_url}. Try running `ollama serve` in another shell.", RED))
        return False

    ok, installed, _ = list_local_models(ollama_url, timeout=3.0)
    if not ok and "localhost" in ollama_url:
        ok, installed, _ = list_local_models(ollama_url.replace("localhost", "127.0.0.1"), timeout=3.0)
    print(c("  ✓ Ollama API is online.", GREEN))

    # 3. Pull missing Red Cat & Blue Cat models (with native Ollama progress bar)
    installed_names = {m.name for m in installed}
    needed: list[str] = []
    for m in (model_a, model_b):
        if m not in installed_names and f"{m}:latest" not in installed_names and m not in needed:
            needed.append(m)

    if not needed:
        print(c(f"  ✓ Both models are ready: {model_a} & {model_b}\n", GREEN))
        return True

    if not auto_confirm and sys.stdin.isatty():
        ans = input(f"  Pull missing local model(s) ({', '.join(needed)}) now? [Y/n]: ").strip().lower()
        if ans in ("n", "no"):
            print(c("  Skipped model download.", DIM))
            return False

    ollama_bin = shutil.which("ollama") or "ollama"
    for m in needed:
        print(c(f"\n  [3/3] Pulling {m} (one-time download)...", GINGER + BOLD))
        res = subprocess.run([ollama_bin, "pull", m], check=False)
        if res.returncode != 0:
            print(c(f"  ! Failed to pull {m}.", RED))
            return False
        print(c(f"  ✓ Ready: {m}", GREEN))

    print(c("\n  ✓ Ollama and both review models are ready!\n", GREEN))
    return True
