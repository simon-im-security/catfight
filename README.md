```text
  ▄▀▀ ▄▀▄ ▀█▀ █▀▀ █ ▄▀▀ █ █ ▀█▀   v0.1.0
  █   █▀█  █  █▀  █ █ █ █▀█  █    Local Dual-LLM Code Security Reviewer
  ▀▀▀ ▀ ▀  ▀  ▀   ▀ ▀▀▀ ▀ ▀  ▀    Red Cat vs Blue Cat · 100% Local · Ollama

    _     /\_/\     *     /\_/\     _
   ( \___/  o.o)         (o.o  \___/ )
   (           )         (           )
    \__u___u__/           \__u___u__/
      Red Cat               Blue Cat
```

## The Problem

When you use an AI coding tool for a long session, its main goal is getting the feature working. Even if you told it to write secure code at the start, instruction drift kicks in and it starts taking shortcuts (`shell=True`, `eval()`, hardcoded test keys, wide-open permissions). Worse, if the coding agent reads a poisoned repo or tool output, its own safety instructions can be overridden completely.

Asking the same model to review its own code has a built-in blind spot: it tends to agree with its own reasoning. `catfight` acts as an independent, 100% local second opinion that sits completely outside your coding agent's session and pits two different small local models against each other on your code changes.

## What it solves

- **Separation of duties**: Runs outside your coding agent's context window with a fresh prompt and zero bias toward the code.
- **Dual-model consensus (Red Cat vs Blue Cat)**: Runs two different local Ollama models sequentially on every changed code chunk (unloading Model A from RAM via `keep_alive: 0` before loading Model B so it runs fine on normal laptops):
  - **Red Cat** looks for exploitable bugs, bad defaults, and secret leaks.
  - **Blue Cat** checks real impact, cuts down false positives, and suggests a fix.
  - **Verdict**: `BLOCK` (both agree unsafe), `REVIEW` (split decision showing why they disagreed), or `SAFE` (both clear).
- **Pre-flight prompt-injection and secret checks**: Before the models ever read your diff, `catfight` checks for "Comment and Control" prompt injections (comments trying to trick the reviewer into returning `SAFE`), invisible Unicode smuggling, Trojan Source bidi overrides, and hardcoded AWS/GitHub/private keys.
- **No hidden hiding spots**: Recursively hashes your project folder (works on any folder, with or without a saved baseline) and intentionally checks high-risk spots like `.git/hooks/*`, `.git/config`, lockfiles, and `dist/`/`build/`.
- **Manual or hands-free `Auto-Watch`**: Either review everything once your coding agent finishes, or leave `Auto-Watch` running in another terminal tab (waits 5 seconds after edits stop so multi-file bursts settle, freezes the pre-review snapshot so no edit is missed, and stops cleanly on `Esc`).

## How it compares to other tools

- **Single-vendor AI reviewers (GitHub Copilot `/security-review`, Claude security actions)**: Locked to one cloud provider, cost tokens on every run, and send your internal diffs off-host.
- **General multi-agent PR reviewers**: Built around cloud APIs and GitHub PRs, and rarely defend against indirect prompt injection inside the diff itself.
- **Traditional static linters (Bandit, Semgrep)**: Great for known syntax rules, but miss context-heavy logic bugs and cannot adapt to custom plain-English security instructions.

`catfight` is completely local, free to run on every save, uses two different model families so one catches what the other misses, and lets you set your own review posture (`Balanced`, `Strict`, `Low-Noise`) plus separate custom instructions for Red Cat and Blue Cat.

## Recommended small local models (Ollama)

Because `catfight` splits diffs into small per-function chunks (default 80 lines), fast 3B-7B local models stay quick and accurate:

| Model | Size | Good for |
|---|---|---|
| `qwen2.5-coder:3b` | ~2.0 GB | Fast default Red Cat on laptops |
| `llama3.2:3b` | ~2.0 GB | Fast default Blue Cat skeptic |
| `qwen2.5-coder:7b` | ~4.7 GB | Stronger code and security reasoning |
| `deepseek-r1:7b` | ~4.7 GB | Step-by-step second opinion |
| `gemma3:4b` | ~3.3 GB | Clean JSON output, low noise |
| `phi4-mini` | ~2.5 GB | Small logic and security checker |

## Quickstart (Ubuntu Linux & WSL2)

Currently tested on **Ubuntu Linux and WSL2** (Python 3.10+, zero external dependencies).

### One-line install (adds `catfight` to your `PATH`, no `sudo` needed)

```bash
curl -fsSL https://raw.githubusercontent.com/simon-im-security/catfight/main/install.sh | bash
```

Then run:

```bash
# Open the interactive menu (arrow keys + Esc to cancel/go back)
catfight

# Or run commands directly:
catfight setup                                  # Installs Ollama (incl. zstd), starts it & pulls models
catfight demo                                   # Safe offline demo (no Ollama needed)
catfight --project /path/to/code snapshot       # Save a clean 'before' baseline
catfight --project /path/to/code diff           # Preview changed chunks without running AI
catfight --project /path/to/code review         # Run Red Cat vs Blue Cat once
catfight --project /path/to/code watch          # Auto-watch (waits 5s for edits to settle, Esc to stop)
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

`GPL-3.0-only`
