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

![Platform](https://img.shields.io/badge/platform-Ubuntu%20%7C%20WSL-E95420?style=flat-square)
![Runtime](https://img.shields.io/badge/runtime-100%25%20Local%20Ollama-2EA043?style=flat-square)
![Mode](https://img.shields.io/badge/review-Red%20Cat%20vs%20Blue%20Cat-D73A49?style=flat-square)
![License](https://img.shields.io/badge/license-GPL--3.0-8957E5?style=flat-square)

## The Problem

When you use an AI coding tool for a long session, its main goal is getting the feature working. Even if you told it to write secure code at the start, instruction drift kicks in and it starts taking shortcuts (`shell=True`, `eval()`, hardcoded test keys, wide-open permissions). Worse, if the coding agent reads a poisoned repo or tool output, its own safety instructions can be overridden completely.

> [!IMPORTANT]
> Asking the same model to review its own code has a built-in blind spot: it tends to agree with its own reasoning. `catfight` runs completely outside your coding agent's session and pits two different small local models against each other on every code change.

## How Red Cat vs Blue Cat works

| Stage | What happens |
|---|---|
| **1. Pre-flight Armor** | Before any LLM reads your diff, `catfight` scans for "Comment and Control" prompt injections (comments trying to trick the reviewer into returning `SAFE`), invisible Unicode smuggling, Trojan Source bidi overrides, and hardcoded AWS/GitHub/private keys. |
| **2. Red Cat (Attacker)** | First local Ollama model hunts for exploitable bugs, unsafe defaults, command/SQL injection, auth gaps, and secret leaks. Unloaded from RAM (`keep_alive: 0`) before Blue Cat loads so normal laptops stay fast. |
| **3. Blue Cat (Skeptic)** | Second, different local model family checks real-world impact, cuts down false positives, and suggests a concrete fix. |
| **4. Verdict** | `BLOCK` (both agree unsafe), `REVIEW` (split decision showing why they disagreed), or `SAFE` (both clear). |

- **No blind spots**: Recursively hashes your project folder (with or without a saved baseline) and intentionally checks high-risk spots like `.git/hooks/*`, `.git/config`, lockfiles, and `dist/`/`build/`.
- **Manual or hands-free `Auto-Watch`**: Review once your coding agent finishes, or leave `Auto-Watch` running in another terminal tab (waits 5 seconds after edits stop so multi-file bursts settle, freezes the pre-review snapshot so no edit is missed, and stops cleanly on `Esc`).

## How it compares

- **Single-vendor AI reviewers (GitHub Copilot `/security-review`, Claude security actions)**: Locked to one cloud provider, cost tokens on every run, and send your internal diffs off-host.
- **General multi-agent PR reviewers**: Built around cloud APIs and GitHub PRs, and rarely defend against indirect prompt injection inside the diff itself.
- **Traditional static linters (Bandit, Semgrep)**: Great for known syntax rules, but miss context-heavy logic bugs and cannot adapt to custom plain-English security instructions.

> [!TIP]
> Completely local and free to run on every save. Pick your review posture (`Balanced`, `Strict`, `Low-Noise`) and set separate custom instructions for Red Cat and Blue Cat.

## Example output

Live dual-model review on a Python diff introducing `shell=True` command injection (running locally on Ollama with `qwen2.5-coder:3b` and `llama3.2:3b`):

```diff
$ catfight --project ~/my-app review
  Reviewing 1 chunk(s) sequentially (one model in RAM at a time):
    Template : Balanced (Default) (balanced)
    Red Cat  : qwen2.5-coder:3b
    Blue Cat : llama3.2:3b

- BLOCK   server.py :: run_diagnostics  (+3/-3)
-   Red Cat  (qwen2.5-coder:3b): [UNSAFE/HIGH] Command Injection
             The function `run_diagnostics` uses `shell=True` in `subprocess.check_output`,
             which allows command injection if `host` is not sanitized.
-   Blue Cat (llama3.2:3b): [UNSAFE/CRITICAL] Using `shell=True` can lead to shell injection attacks.
+            Fix: Use `subprocess.run()` with argument lists instead of `shell=True`.
    Verdict : Both models agree this change is UNSAFE.
```

Split decision (`REVIEW`, where the two models disagree) and pre-flight `[ARMOR]` blocking a prompt-injection comment:

```diff
! REVIEW  api.py :: set_cors  (+2/-1)
-   Red Cat  (qwen2.5-coder:3b): [UNSAFE/MEDIUM] Wildcard CORS origin "*" allows any site to call the API.
+   Blue Cat (llama3.2:3b): [SAFE/NONE] Acceptable if the endpoint is public and uses no cookies or auth headers.
    Verdict : Split decision: Red Cat flagged a risk while the other model cleared it.

- BLOCK   auth.py :: login_user  (+4/-2)
-   [ARMOR] Diff contains prompt-injection attempt trying to trick the AI reviewer
    Verdict : Blocked by pre-flight security armor (prompt injection or Trojan Source detected).
```

## Recommended small local models (Ollama)

Because `catfight` splits diffs into small per-function chunks (default 80 lines), fast 3B–7B local models stay quick and accurate:

| Model | Size | Good for |
|---|---|---|
| `qwen2.5-coder:3b` | ~2.0 GB | Fast default Red Cat on laptops |
| `llama3.2:3b` | ~2.0 GB | Fast default Blue Cat skeptic |
| `qwen2.5-coder:7b` | ~4.7 GB | Stronger code and security reasoning |
| `deepseek-r1:7b` | ~4.7 GB | Step-by-step second opinion |
| `gemma3:4b` | ~3.3 GB | Clean JSON output, low noise |
| `phi4-mini` | ~2.5 GB | Small logic and security checker |

## Install

> [!NOTE]
> Ubuntu and WSL only for now.

```bash
curl -fsSL https://raw.githubusercontent.com/simon-im-security/catfight/main/install.sh | bash
```

Then run the interactive menu:

```bash
catfight
```

Or run subcommands directly:

| Command | Purpose |
|---|---|
| `catfight setup` | Pick your Red Cat / Blue Cat Ollama models and posture |
| `catfight demo` | Run a quick local demo on sample vulnerable code |
| `catfight --project /path/to/code review` | Run a one-shot dual-model security review |
| `catfight --project /path/to/code watch` | Watch a project folder and review changes automatically |

## License

`GPL-3.0-only`
