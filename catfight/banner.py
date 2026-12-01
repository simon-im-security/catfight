"""Compact pixel catfight logo, mini Red vs Blue fencing cats, and adaptive terminal styling."""

from __future__ import annotations

import os
import sys

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"

# Mid-tone colors with strong contrast on both dark and light terminals
GINGER = "\033[38;5;208m"
TEAL = "\033[38;5;37m"
BLUE = "\033[38;5;33m"
GREEN = "\033[38;5;34m"
AMBER = "\033[38;5;172m"
RED = "\033[38;5;160m"
BLOCK_BG = "\033[48;5;160m\033[97m\033[1m"
REVIEW_BG = "\033[48;5;172m\033[30m\033[1m"
SAFE_BG = "\033[48;5;34m\033[97m\033[1m"


def supports_style() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    return sys.stdout.isatty()


def c(text: str, style: str) -> str:
    if not supports_style() or not style:
        return text
    return f"{style}{text}{RESET}"


def print_banner(version: str = "0.1.0") -> None:
    colored = supports_style()
    W = BOLD if colored else ""
    D = DIM if colored else ""
    T = f"{TEAL}{BOLD}" if colored else ""
    R = f"{RED}{BOLD}" if colored else ""
    B = f"{BLUE}{BOLD}" if colored else ""
    S = f"{GINGER}{BOLD}" if colored else ""
    Z = RESET if colored else ""

    print()
    print(f"  {W}▄▀▀ ▄▀▄ ▀█▀ █▀▀ █ ▄▀▀ █ █ ▀█▀{Z}   {T}v{version}{Z}")
    print(f"  {W}█   █▀█  █  █▀  █ █ █ █▀█  █ {Z}   {D}Local Dual-LLM Code Security Reviewer{Z}")
    print(f"  {W}▀▀▀ ▀ ▀  ▀  ▀   ▀ ▀▀▀ ▀ ▀  ▀ {Z}   {D}Red Cat vs Blue Cat · 100% Local · Ollama{Z}")
    print()
    print(f"    {R}_     /\\_/\\{Z}     {S}*{Z}     {B}/\\_/\\     _{Z}")
    print(f"   {R}( \\___/  o.o){Z}         {B}(o.o  \\___/ ){Z}")
    print(f"   {R}(           ){Z}         {B}(           ){Z}")
    print(f"    {R}\\__u___u__/{Z}           {B}\\__u___u__/{Z}")
    print(f"      {R}Red Cat{Z}               {B}Blue Cat{Z}")
    print()


def verdict_badge(verdict: str) -> str:
    v = verdict.upper()
    if v == "BLOCK":
        return c(" BLOCK ", BLOCK_BG)
    if v == "REVIEW":
        return c(" REVIEW ", REVIEW_BG)
    if v == "SAFE":
        return c(" SAFE ", SAFE_BG)
    return c(f"[{v}]", BOLD)
