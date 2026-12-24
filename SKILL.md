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

> **Prerequisites**: Requires a **desktop/local Agent with shell execution** (Tencent WorkBuddy Desktop, Doubao CLI, Claude Code, Codex CLI, Cursor, OpenCode, or Antigravity) and **Python 3.9+**. It does not run inside mobile phone apps without local script execution.
> **Script Path Rule (CRITICAL)**: Always invoke `council.py` and `render_report.py` via **this skill's installed directory path** (represented below as `<SKILL_DIR>`, the directory containing this `SKILL.md`), NEVER bare relative `scripts/council.py` when `cwd` is the user's project directory.

## User-Facing UX Rules (MANDATORY — Read Before Replying to User)

1. **Speak human, keep it super short (3–5 short lines max on install/setup)**:
   - On happy-path install or normal runs, **NEVER** dump raw `--doctor` output, `MISSING` seat tables, technical seat counts like `3/18 seats ready`, internal slugs (`codex-cli`), shell commands (`python ...`, `npm i -g ...`, `--init-doubao`), or API key names (`OPENROUTER_API_KEY`) unless the user explicitly asks for CLI commands or API setup.
   - **Self-rescue on failures (CRITICAL)**: If a seat fails due to missing login (`AUTH_REQUIRED`), quota, or network error, **DO NOT swallow the error silently** — tell the user in 1–2 plain sentences *which model failed and why* (e.g., *"豆包 CLI 还没登录 / WorkBuddy 授权过期了，点一下我弹出的登录页确认就能恢复"*), and offer to fix it directly.
   - Refer to models by plain human names (e.g., `Codex、Claude、Gemini、WorkBuddy、DeepSeek、Kimi、豆包`).
2. **Zero-Terminal Rule for Non-Technical Users (小白零终端铁律)**:
   - **NEVER** ask the user to open a terminal window, run `codebuddy` / `doubao`, type `/login`, or type `/exit`.
   - When the user agrees to add the host CLI, **the Agent itself handles the entire install + login flow in the background** (automatically popping open the browser authorization page so the user only clicks Confirm or scans on screen, then silently verifying the CLI works before reporting back).
3. **Host-Adaptive Setup — ONLY recommend the CLI matching the user's current app**:
   - **Inside Tencent WorkBuddy / CodeBuddy** (e.g., skill lives in `.workbuddy/` or user is chatting in WorkBuddy): if WorkBuddy CLI (`codebuddy`) is not ready yet, **ONLY** offer to set up **WorkBuddy CLI** for them automatically (prefer `npm install -g @tencent-ai/codebuddy-code`; only fall back to official installer script if Node/npm is unavailable and user agrees, then trigger its login flow directly in the background so browser auth completes with zero terminal typing). Do **NOT** pitch Doubao CLI, OpenRouter, or Ollama unless asked.
   - **Inside Doubao (豆包) Desktop / CLI**: if Doubao CLI (`doubao`) is not ready yet, **ONLY** offer to set up **豆包 CLI** for them automatically (`npm install -g '@bytedance/doubao-cli'`, then launch `doubao login` in the background so the user only confirms/scans in the popped-up browser — automatically unlocking multiple built-in models). Do **NOT** pitch WorkBuddy CLI or OpenRouter unless asked.
   - **Inside Claude Code / Codex / Cursor / OpenCode / Antigravity**: silently reuse ready local CLIs/models first; only mention ONE option if 0 seats are ready.
4. **Personalized First-Run Setup (Save `~/.config/mindjury/council.json` for THIS User)**:
   - Do **NOT** force a rigid one-size-fits-all roster when the user has multiple model sources on their machine.
   - Check silently whether `~/.config/mindjury/council.json` already exists. If NOT:
     - **Case A — Only 1 multi-model source is ready** (e.g., ONLY WorkBuddy's 6 models, OR ONLY Doubao's 6 models): automatically save that lineup to `~/.config/mindjury/council.json` (via `--init-workbuddy --out-config ~/.config/mindjury/council.json` or `--init-doubao --out-config ~/.config/mindjury/council.json`) with zero extra questions, and tell the user in 2–3 plain lines which models are ready!
     - **Case B — Multiple sources are ready** (e.g., WorkBuddy's 6 models **AND** Codex / Claude): ask **ONE short plain-language choice** before saving `~/.config/mindjury/council.json`:
       - 选项 1：**只用当前宿主旗下多模型**（例如 WorkBuddy 旗下的 DeepSeek / Kimi / GLM / MiniMax / 混元 / MiMo 六家，统一省心、不扣其他平台额度）
       - 选项 2：**跨工具混编全明星**（例如 Codex + Claude + WorkBuddy 旗下国产模型，按用户喜好写入 `~/.config/mindjury/council.json`，并跳过未登录/403 报错的席位）
   - Anytime later, when the user says one sentence like *"把 Gemini 踢掉"* / *"加上 Codex"* / *"只留 DeepSeek、Kimi、GLM、混元"* / *"换成全明星阵容"* / *"看看我现在配了哪些模型"* / *"帮我接上我的 DeepSeek API Key"*, silently read/update `~/.config/mindjury/council.json` (never store raw API keys inside `council.json` — only store env var names via `api_key_env`) and confirm the new human-readable lineup in 2 short lines. The user NEVER edits JSON or opens a terminal manually.
5. **Ideal reply right after installing MindJury** (copy this tone, keep it under 4 lines — ALWAYS include a brief 1-line hint that they can customize models anytime in plain words):
   - **Single-source machine (e.g. WorkBuddy only)**: *"MindJury 已装好，已自动接好 WorkBuddy 旗下的 DeepSeek、Kimi、GLM、MiniMax、混元、MiMo 六家模型（以后想增删模型、换阵容或接自己的 API Key，直接跟我说一声就行）。现在直接发一个想让我帮你评的问题吧！"*
   - **Multi-source machine (e.g. WorkBuddy + Codex + Claude)**: *"MindJury 已装好！检测到你电脑上有 WorkBuddy 旗下的 6 家模型，还装了 Codex 和 Claude。平时开会你想默认用「① 只跑 WorkBuddy 旗下 6 家」，还是「② 混编全明星（Codex + Claude + 国产旗舰）」？选完我帮你存好，以后随时一句话增删模型或接自己的 API Key。"*
   - *(Only if the host's own CLI is not yet installed — pick ONLY the one matching the host)*:
     - WorkBuddy host: *"需要的话我可以直接在后台帮你装好并接通 WorkBuddy CLI（自动弹浏览器点一下确认就行，全程不用碰黑框）。"*
     - Doubao host: *"需要的话我可以直接在后台帮你装好并接通豆包 CLI（自动弹浏览器点一下确认，立刻多解锁好几个大模型，全程不用碰黑框）。"*
6. **Zero-Friction Execution**:
   - Run `scripts/council.py` directly with **no `--config` flag** — it loads `~/.config/mindjury/council.json` automatically if saved, otherwise built-in auto-discovery prioritizes the current host's multi-model lineup (WorkBuddy 6 models / Doubao 6 models / OpenRouter / local CLIs).
   - Automatically synthesize `synthesis.json`, render `report.html`, and deliver a crisp verdict + clickable link to `report.html`.
7. **Gentle Update Reminder (24h Non-Blocking Background Check)**:
   - During real council runs (never during `--doctor`), `council.py` races GitHub + Gitee `VERSION` concurrently in the background (`1.0s` timeout, cached 24h, zero user data sent; opt out via `--no-update-check` or `MINDJURY_NO_UPDATE_CHECK=1`, or check manually with `--check-update`).
   - If `council.py` outputs `[UPDATE] MindJury vX.Y.Z is available ...`, casually add **1 short sentence** at the end of your reply: *"顺便一提，MindJury 有新版本 vX.Y.Z 了，需要的话说一声「更新一下 MindJury」我帮你原地升级（不会动你已配好的阵容）。"*
   - Never auto-overwrite skill files without the user's okay, and ALWAYS keep `~/.config/mindjury/council.json` and `pii_terms.txt` intact when updating (pull from GitHub `https://github.com/zhulielie/MindJury` or Gitee mirror `https://gitee.com/zhulielie_admin/MindJury`).

---

## Step 0 · Internal Diagnostics (For Agent Use Only — Do Not Paste Raw Output)

Run silently if you need to check which models are ready on this machine (`--doctor` is 100% local, no network update calls):

```bash
python "<SKILL_DIR>/scripts/council.py" --doctor
```

- Built-in zero-config auto-discovery works out of the box with no `--config`. Pass `--verbose` only when troubleshooting missing seats. You can optionally pin a template (`<SKILL_DIR>/examples/council.workbuddy-cli.json`, `council.doubao-cli.json`, `council.openrouter.json`, `council.cn-direct.json`, `council.cli-and-ollama.json`) or save a static config with `--init-workbuddy` / `--init-doubao`.
- By default, unconfigured seats are **auto-skipped** (pass `--strict` to fail if any requested seat is missing).

---

## Step 1 · Draft a Sanitized Decision Brief

Write a crisp **400–800 word** structured brief into a temporary file (e.g. `prompt.txt`):

1. **Sanitize sensitive data first**: Never send real personal names, customer names, tax IDs, bank numbers, phone numbers, credentials, or private tokens to external cloud APIs. Replace them with neutral placeholders (e.g., *"a 3-person B2B SaaS"*, *"Enterprise Client A"*).
2. **Built-in + Custom Local PII Guard**: High-confidence PII & secrets (China 11-digit mobile numbers, 18-digit resident IDs, emails, `sk-` / `AKIA` / `ghp_` / `AIza` / private key headers) are blocked **automatically by default** (exit code `3`). For personal/company/client names, save one term per line in `~/.config/mindjury/pii_terms.txt` or pass `--pii-file <path>` / `--extra-forbidden "term1,term2"`.
3. **Ask for real critique**: Instruct every seat to provide a clear stance/score, the single biggest blindspot or failure mode, and 1–2 concrete next steps.

---

## Step 2 · Run Round-1 Blind Critique in Parallel

```bash
python "<SKILL_DIR>/scripts/council.py" \
  --prompt-file prompt.txt \
  --out-dir ./runs/council_r1
```

Key behaviors:
- Prepends read-only, pure-text ground rules automatically (disable with `--no-guard-header`).
- Runs local CLI adapters inside isolated empty temporary working directories with `shell=False` so external CLIs cannot modify repository files.
- Writes `<out-dir>/<slug>.md`, `<out-dir>/summary.json`, and immediately generates `<out-dir>/report.html` (raw prompt is omitted from `report.html` by default for safer sharing; pass `--include-prompt` to embed it, or `--no-html` to skip HTML).

---

## Step 3 · (Optional) Anonymized Round-2 Cross-Examination

When Round 1 reveals sharp disagreement or you want models to challenge each other's blindspots (omit `--config` so your active `~/.config/mindjury/council.json` or auto-discovered lineup is reused automatically):

```bash
python "<SKILL_DIR>/scripts/council.py" \
  --debate-from ./runs/council_r1 \
  --prompt "Focus on migration cost vs 6-month runway risk." \
  --out-dir ./runs/council_r2
```

Round-2 automatically re-injects the original Round-1 question (stripped of guard headers and re-checked by the PII guard), shuffles peer order, and anonymizes peer headers as `Seat 1`, `Seat 2`, ... .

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

   Render the updated single-file dossier (auto-detects English or Chinese, or pass `--lang en|zh`; add `--include-prompt` only if you want raw prompt text inside the HTML):

   ```bash
   python "<SKILL_DIR>/scripts/render_report.py" \
     --council-dir ./runs/council_r1 \
     --synthesis ./runs/council_r1/synthesis.json
   ```

2. **Concise Chat Summary**:
   Report honest attendance (`X/Y seats succeeded` — never fabricate opinions for failed/timed-out seats), unanimous consensus, key fault lines & unique blindspots, 1–2 immediate P0 actions, and a direct link to `report.html`.
