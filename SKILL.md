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

---

## Step 0 · Inspect Available Seats (`--doctor`)

Before running your first roundtable, check which seats are configured and ready:

```bash
python scripts/council.py --doctor
```

- Pass `--config examples/council.openrouter.json` (1 key: `OPENROUTER_API_KEY`), `--config examples/council.cn-direct.json`, `--config examples/council.doubao-cli.json`, `--config examples/council.workbuddy-cli.json`, or `--config examples/council.cli-and-ollama.json` — or run `python scripts/council.py --init-doubao` to auto-generate a multi-seat `council.json` from a local QR-logged-in Doubao CLI (zero API key required).
- By default, unconfigured seats are **auto-skipped** with a notice (pass `--strict` to fail if any requested seat is missing).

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
  --config examples/council.openrouter.json \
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
