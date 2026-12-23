---
name: mindjury
description: >-
  MindJury: run a parallel multi-AI blind jury & roundtable across 4-7 independent LLMs
  (via zero-API-key Doubao CLI / Tencent WorkBuddy CLI, OpenRouter, direct vendor APIs
  like OpenAI/Anthropic/DeepSeek/Kimi/GLM/Doubao, or local CLIs & Ollama) for blind
  critique, anonymized Round-2 cross-examination debate, and a self-contained editorial
  HTML decision dossier. Use when asked to convene an AI jury/council, run a multi-model
  review/debate, get second opinions from multiple LLMs, or stress-test architecture,
  business, legal, or product decisions.
---

# MindJury

Orchestrate **4–7 independent LLMs in parallel** for blind first-round critique, anonymized Round-2 cross-examination (`Seat 1`, `Seat 2`, ...), and an offline, editorial-grade single-file HTML decision report (`report.html`) — using **100% Python 3 stdlib** (zero pip/Node dependencies).

## User-Facing UX Rules (MANDATORY — Read Before Replying to User)

1. **Speak human, keep it super short (3–5 short lines max on install/setup)**:
   - **NEVER** dump raw `--doctor` output, `MISSING` seat tables, technical seat counts like `3/18 seats ready`, internal slugs (`codex-cli`), shell commands (`python ...`, `npm i -g ...`, `--init-doubao`), or API key names (`OPENROUTER_API_KEY`) unless the user explicitly asks for CLI commands or API setup.
   - Refer to models by plain human names (e.g., `Codex、Claude、Gemini、WorkBuddy、DeepSeek、Kimi、豆包`).
2. **Zero-Terminal Rule for Non-Technical Users (小白零终端铁律)**:
   - **NEVER** ask the user to open a terminal window, run `codebuddy` / `doubao`, type `/login`, or type `/exit`.
   - When the user agrees to add the host CLI, **the Agent itself handles the entire install + login flow in the background** (automatically popping open the browser authorization page so the user only clicks Confirm or scans on screen, then silently verifying the CLI works before reporting back).
3. **Host-Adaptive Setup — ONLY recommend the CLI matching the user's current app**:
   - **Inside Tencent WorkBuddy / CodeBuddy** (e.g., skill lives in `.workbuddy/` or user is chatting in WorkBuddy): if WorkBuddy CLI (`codebuddy`) is not ready yet, **ONLY** offer to set up **WorkBuddy CLI** for them automatically (`npm install -g @tencent-ai/codebuddy-code` or Windows `irm https://www.codebuddy.cn/cli/install.ps1 | iex`, then trigger its login flow directly in the background so browser auth completes with zero terminal typing). Do **NOT** pitch Doubao CLI, OpenRouter, or Ollama unless asked.
   - **Inside Doubao (豆包)**: if Doubao CLI (`doubao`) is not ready yet, **ONLY** offer to set up **豆包 CLI** for them automatically (`npm install -g '@bytedance/doubao-cli'`, then launch `doubao login` in the background so the user only confirms/scans in the popped-up browser — automatically unlocking multiple built-in models). Do **NOT** pitch WorkBuddy CLI or OpenRouter unless asked.
   - **Inside Claude Code / Codex / Cursor / OpenCode / Antigravity**: silently reuse ready local CLIs/models first; only mention ONE option if 0 seats are ready.
4. **Ideal reply right after installing MindJury** (copy this tone, keep it under 4 lines):
   - *"MindJury 已装好，当前可直接帮你叫上 Codex、Claude、Gemini 一起盲评。"*
   - *(Optional, only if the host's own CLI is not yet installed — pick ONLY the one matching the host)*:
     - WorkBuddy host: *"需要的话我可以直接在后台帮你装好并接通 WorkBuddy CLI（自动弹浏览器点一下确认就行，全程不用碰黑框）。"*
     - Doubao host: *"需要的话我可以直接在后台帮你装好并接通豆包 CLI（自动弹浏览器点一下确认，立刻多解锁好几个大模型，全程不用碰黑框）。"*
   - *"现在直接丢一个你想让我帮你评的问题就行！"*
5. **Zero-Friction Execution**:
   - Run `scripts/council.py` directly with **no `--config` flag** — built-in auto-discovery automatically detects and runs all ready models on the machine (auto-expanding multi-vendor seats from a logged-in Doubao CLI, plus WorkBuddy CLI, Codex/Claude/Gemini CLI, Ollama, OpenRouter, or direct API env vars).
   - Automatically synthesize `synthesis.json`, render `report.html`, and deliver a crisp verdict + clickable link to `report.html`.

---

## Step 0 · Internal Diagnostics (For Agent Use Only — Do Not Paste Raw Output)

Run silently if you need to check which models are ready on this machine:

```bash
python scripts/council.py --doctor
```

- Built-in zero-config auto-discovery works out of the box with no `--config`. Pass `--verbose` only when troubleshooting missing seats. You can optionally pin a template (`examples/council.workbuddy-cli.json`, `examples/council.doubao-cli.json`, `examples/council.openrouter.json`, `examples/council.cn-direct.json`, `examples/council.cli-and-ollama.json`) or save a static config with `--init-doubao`.
- By default, unconfigured seats are **auto-skipped** (pass `--strict` to fail if any requested seat is missing).

---

## Step 1 · Draft a Sanitized Decision Brief

Write a crisp **400–800 word** structured brief into a temporary file (e.g. `prompt.txt`):

1. **Sanitize sensitive data first**: Never send real personal names, customer names, tax IDs, bank numbers, phone numbers, credentials, or private tokens to external cloud APIs. Replace them with neutral placeholders (e.g., *"a 3-person B2B SaaS"*, *"Enterprise Client A"*).
2. **Enable the local PII guard**: Save sensitive terms (one per line) to `~/.config/mindjury/pii_terms.txt` or pass `--pii-file <path>` / `--extra-forbidden "term1,term2"`. `council.py` blocks dispatch with exit code `3` if any sensitive term appears in the prompt.
3. **Ask for real critique**: Instruct every seat to provide a clear stance/score, the single biggest blindspot or failure mode, and 1–2 concrete next steps.

---

## Step 2 · Run Round-1 Blind Critique in Parallel

```bash
python scripts/council.py \
  --prompt-file prompt.txt \
  --out-dir ./runs/council_r1
```

Key behaviors:
- Prepends read-only, pure-text ground rules automatically (disable with `--no-guard-header`).
- Runs local CLI adapters inside isolated empty temporary working directories with `shell=False` so external CLIs cannot modify repository files.
- Writes `<out-dir>/<slug>.md`, `<out-dir>/summary.json`, and immediately generates `<out-dir>/report.html` (skip with `--no-html`).

---

## Step 3 · (Optional) Anonymized Round-2 Cross-Examination

When Round 1 reveals sharp disagreement or you want models to challenge each other's blindspots:

```bash
python scripts/council.py \
  --config examples/council.openrouter.json \
  --debate-from ./runs/council_r1 \
  --prompt "Focus on migration cost vs 6-month runway risk." \
  --out-dir ./runs/council_r2
```

Peer seat headers are anonymized as `Seat 1`, `Seat 2`, ... (model labels stripped from headers; raw transcript bodies are passed verbatim).

---

## Step 4 · Host Synthesis & Editorial HTML Dossier

Read `<out-dir>/summary.json` and each successful `<slug>.md` transcript, then deliver both:

1. **Structured `synthesis.json` + Re-rendered `report.html`**:
   Write `<out-dir>/synthesis.json` with:
   - `title`, `subtitle`, `vote_label`, `verdict_headline`, `verdict_detail`
   - `consensus`: list of `{title, detail}` items agreed across seats
   - `seat_matrix`: list of `{slug, score, stance, highlight}` entries
   - `divergences`: list of `{kind: "blindspot" | "divergence", label, detail}`
   - `host_note`: moderator's pragmatic synthesis
   - `actions`: list of `{priority: "P0" | "P1" | "P2", title, detail}`
   - `dont_do`: list of scope traps to avoid

   Render the updated single-file dossier (auto-detects English or Chinese, or pass `--lang en|zh`):

   ```bash
   python scripts/render_report.py \
     --council-dir ./runs/council_r1 \
     --synthesis ./runs/council_r1/synthesis.json
   ```

2. **Concise Chat Summary**:
   Report honest attendance (`X/Y seats succeeded` — never fabricate opinions for failed/timed-out seats), unanimous consensus, key fault lines & unique blindspots, 1–2 immediate P0 actions, and a direct link to `report.html`.
