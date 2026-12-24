# -*- coding: utf-8 -*-
"""
Render a MindJury roundtable into a self-contained, offline-ready,
editorial-grade static HTML dossier (warm-paper Read-Mode aesthetic).

Supports English and Chinese (`--lang auto|en|zh`) with zero third-party dependencies.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

I18N: Dict[str, Dict[str, str]] = {
    "en": {
        "html_lang": "en",
        "brand": "MindJury Dossier",
        "title_suffix": "MindJury Report",
        "default_title": "MindJury Decision Report",
        "default_verdict": "Independent perspectives and core fault lines gathered across all participating models.",
        "mode_r1": "Round-1 Blind Critique",
        "mode_r2": "Round-2 Cross-Examination",
        "seats_ratio": "Seats {ok}/{req}",
        "seats_ratio_skipped": "Seats {ok}/{req} ({skip} skipped)",
        "elapsed": "Elapsed {elapsed}s",
        "print_btn": "Print / Save PDF",
        "toc_aria": "Table of contents",
        "toc_title": "Contents",
        "toc_verdict": "Verdict",
        "toc_consensus": "Consensus",
        "toc_matrix": "Seat Matrix",
        "toc_divergences": "Blindspots & Fault Lines",
        "toc_actions": "Decision & Action Plan",
        "toc_transcripts": "Full Transcripts",
        "toc_attendance": "Attendance ({ok}/{req})",
        "verdict_tag": "Final Verdict",
        "default_vote": "{ok}/{req} Seats Responded",
        "h2_consensus": "Unanimous Consensus",
        "h2_matrix": "Seat Positions & Unique Blindspots",
        "th_seat": "Seat",
        "th_score": "Score",
        "th_stance": "Stance",
        "th_highlight": "Core Thesis & Unique Blindspot",
        "h2_divergences": "Divergences & Critical Blindspots",
        "label_blindspot": "Critical Blindspot",
        "label_divergence": "Core Divergence",
        "h2_actions": "Moderator Decision & Action Checklist",
        "h3_dont": "Explicitly Not Doing (Avoid Scope Traps)",
        "h2_transcripts": "Full Seat Transcripts",
        "tabs_aria": "Switch model transcript",
        "expand_all": "Expand All Seats",
        "collapse_single": "Single-Seat Tabs",
        "brief_summary": "View roundtable prompt sent to models (review before sharing)",
        "empty_transcript": "(This seat returned no valid response.)",
        "timeout_fail": "Timeout / Failed",
        "stance_ok": "Submitted",
        "stance_fail": "No Response",
        "no_return": "No response",
        "char_unit": "{n} chars",
        "footer_left": "Offline single-file static report · Generated {ts}",
        "footer_right": "{ok}/{req} seats responded · Parallel runtime {elapsed}s",
    },
    "zh": {
        "html_lang": "zh-CN",
        "brand": "MindJury · AI 陪审团纪要",
        "title_suffix": "MindJury 决策报告",
        "default_title": "MindJury 多模型会诊报告",
        "default_verdict": "已汇集全部到席模型的独立意见与分歧焦点，供快速拍板。",
        "mode_r1": "首轮独立会诊",
        "mode_r2": "二轮交叉辩论",
        "seats_ratio": "到席 {ok}/{req}",
        "seats_ratio_skipped": "到席 {ok}/{req}（跳过 {skip}）",
        "elapsed": "总耗时 {elapsed}s",
        "print_btn": "打印 / 存 PDF",
        "toc_aria": "报告目录",
        "toc_title": "目录导航",
        "toc_verdict": "总结裁决",
        "toc_consensus": "全票共识",
        "toc_matrix": "席位立场对比",
        "toc_divergences": "分歧与盲区",
        "toc_actions": "拍板与行动",
        "toc_transcripts": "各席原始发言",
        "toc_attendance": "本轮到席 ({ok}/{req})",
        "verdict_tag": "最终裁决",
        "default_vote": "{ok}/{req} 席到齐",
        "h2_consensus": "全票共识",
        "h2_matrix": "席位立场与独到盲区",
        "th_seat": "席位",
        "th_score": "评分",
        "th_stance": "裁决立场",
        "th_highlight": "核心观点与抓出的盲区",
        "h2_divergences": "分歧焦点与关键盲区",
        "label_blindspot": "关键盲区",
        "label_divergence": "核心分歧",
        "h2_actions": "主持人拍板与行动清单",
        "h3_dont": "明确不做（防画蛇添足）",
        "h2_transcripts": "各席位原始发言全文",
        "tabs_aria": "切换模型席位",
        "expand_all": "展开全部席位",
        "collapse_single": "切回单席分页",
        "brief_summary": "查看本轮发给各模型的议题提示词（外发前请核查隐私）",
        "empty_transcript": "（本席位未返回有效内容）",
        "timeout_fail": "超时/失败",
        "stance_ok": "已提交观点",
        "stance_fail": "未返回",
        "no_return": "无返回",
        "char_unit": "{n}字",
        "footer_left": "离线单文件静态报告 · 生成于 {ts}",
        "footer_right": "到席 {ok}/{req} 席 · 并行耗时 {elapsed}s",
    },
}


def esc(s: Any) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def detect_language(sample: str, explicit: str = "auto", title_hint: str = "") -> str:
    if explicit in ("en", "zh"):
        return explicit
    if title_hint and len(re.findall(r"[\u4e00-\u9fff]", title_hint)) >= 4:
        return "zh"
    cjk_count = len(re.findall(r"[\u4e00-\u9fff]", sample))
    if cjk_count == 0:
        return "en"
    latin_count = len(re.findall(r"[A-Za-z]", sample))
    total = cjk_count + latin_count
    if cjk_count >= 12 and (cjk_count / total) >= 0.08:
        return "zh"
    return "zh" if (cjk_count / total) >= 0.15 else "en"


def render_inline_md(text: str) -> str:
    """Convert inline markdown (code, bold, italic, http/https links) safely after HTML escaping."""
    code_slots: List[str] = []

    def stash_code(m: re.Match) -> str:
        idx = len(code_slots)
        code_slots.append(f"<code>{esc(m.group(1))}</code>")
        return f"\x00CODE{idx}\x00"

    raw = re.sub(r"`([^`\n]+)`", stash_code, text)
    s = esc(raw)
    s = re.sub(
        r"\[([^\]]+)\]\((https?://[^\s)]+)\)",
        lambda m: f'<a href="{m.group(2)}" target="_blank" rel="noopener noreferrer">{m.group(1)}</a>',
        s,
    )
    s = re.sub(r"\*\*([^*]+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+?)\*(?!\*)", r"<em>\1</em>", s)
    for idx, slot in enumerate(code_slots):
        s = s.replace(f"\x00CODE{idx}\x00", slot)
    return s


def md_to_html(md_text: str) -> str:
    """Dependency-free Markdown -> semantic HTML converter for seat transcripts."""
    lines = md_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: List[str] = []
    i = 0
    n = len(lines)

    def is_table_sep(line: str) -> bool:
        t = line.strip().strip("|")
        if not t or "-" not in t:
            return False
        parts = [c.strip() for c in t.split("|")]
        return all(re.fullmatch(r":?-{2,}:?", p) for p in parts if p)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines: List[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            cls = f' class="lang-{esc(lang)}"' if lang else ""
            out.append(f"<pre><code{cls}>{esc(chr(10).join(code_lines))}</code></pre>")
            continue

        if re.fullmatch(r"(?:[-*_]\s*){3,}", stripped):
            out.append("<hr>")
            i += 1
            continue

        hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if hm:
            lvl = min(6, len(hm.group(1)) + 3)
            out.append(f"<h{lvl}>{render_inline_md(hm.group(2).strip())}</h{lvl}>")
            i += 1
            continue

        if "|" in stripped and i + 1 < n and is_table_sep(lines[i + 1]):
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows: List[List[str]] = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            th = "".join(f"<th>{render_inline_md(h)}</th>" for h in headers)
            body_rows = []
            for r in rows:
                cells = "".join(f"<td>{render_inline_md(c)}</td>" for c in r)
                body_rows.append(f"<tr>{cells}</tr>")
            out.append(
                '<div class="table-wrap"><table class="md-table">'
                f"<thead><tr>{th}</tr></thead><tbody>{''.join(body_rows)}</tbody></table></div>"
            )
            continue

        if stripped.startswith(">"):
            q_lines: List[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            out.append(f"<blockquote><p>{'<br>'.join(render_inline_md(q) for q in q_lines)}</p></blockquote>")
            continue

        if re.match(r"^[-*+]\s+", stripped):
            items: List[str] = []
            while i < n and re.match(r"^\s*[-*+]\s+", lines[i]):
                item_txt = re.sub(r"^\s*[-*+]\s+", "", lines[i]).strip()
                i += 1
                while i < n and lines[i].startswith("  ") and lines[i].strip() and not re.match(r"^\s*[-*+]\s+", lines[i]):
                    item_txt += " " + lines[i].strip()
                    i += 1
                items.append(f"<li>{render_inline_md(item_txt)}</li>")
            out.append(f"<ul>{''.join(items)}</ul>")
            continue

        if re.match(r"^(?:\d+[.)]\s+|\d+、\s*)", stripped):
            items = []
            while i < n and re.match(r"^\s*(?:\d+[.)]\s+|\d+、\s*)", lines[i]):
                item_txt = re.sub(r"^\s*(?:\d+[.)]\s+|\d+、\s*)", "", lines[i]).strip()
                i += 1
                while i < n and lines[i].startswith("  ") and lines[i].strip() and not re.match(r"^\s*(?:\d+[.)]\s+|\d+、\s*)", lines[i]):
                    item_txt += " " + lines[i].strip()
                    i += 1
                items.append(f"<li>{render_inline_md(item_txt)}</li>")
            out.append(f"<ol>{''.join(items)}</ol>")
            continue

        p_lines: List[str] = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith("#")
                or nxt.startswith(">")
                or nxt.startswith("```")
                or re.match(r"^[-*+]\s+", nxt)
                or re.match(r"^(?:\d+[.)]\s+|\d+、\s*)", nxt)
                or re.fullmatch(r"(?:[-*_]\s*){3,}", nxt)
            ):
                break
            p_lines.append(nxt)
            i += 1
        out.append(f"<p>{'<br>'.join(render_inline_md(p) for p in p_lines)}</p>")

    return "\n".join(out)


def parse_score_ratio(score_str: str) -> Optional[float]:
    m = re.search(r"(\d+(?:\.\d+)?)\s*/\s*(\d+(?:\.\d+)?)", str(score_str or ""))
    if not m:
        return None
    num, den = float(m.group(1)), float(m.group(2))
    if den <= 0:
        return None
    return max(0.0, min(1.0, num / den))


def resolve_safe_transcript(council_dir: Path, raw_md_path: str, slug: str) -> Optional[Path]:
    """Read transcript strictly within council_dir to prevent path traversal."""
    base_resolved = council_dir.resolve()
    candidates: List[Path] = []
    if raw_md_path:
        p = Path(raw_md_path)
        candidates.append(council_dir / p if not p.is_absolute() else p)
    if slug:
        candidates.append(council_dir / f"{slug}.md")
    for cand in candidates:
        try:
            resolved = cand.resolve()
            resolved.relative_to(base_resolved)
        except ValueError:
            continue
        if resolved.is_file():
            return resolved
    return None


CSS = r"""
:root {
  --paper: #FAF8F4;
  --surface: #F3EFE7;
  --surface-strong: #EAE4D8;
  --ink: #1C1917;
  --ink-2: #57534E;
  --ink-3: #78716C;
  --rule: #E2DCD0;
  --rule-strong: #CFC7B8;
  --accent: #9A3412;
  --accent-tint: #FDF2EC;
  --accent-border: #EAC4B3;
  --ok: #166534;
  --ok-tint: #EEF6F0;
  --ok-border: #BBD8C3;
  --warn: #92400E;
  --warn-tint: #FBF4E4;
  --warn-border: #E5CFA0;
  --font-serif: "Iowan Old Style", "Palatino Linotype", Georgia, "Songti SC", "Noto Serif SC", "Source Han Serif SC", serif;
  --font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei UI", "Noto Sans SC", system-ui, sans-serif;
  --font-mono: "Cascadia Code", "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

* { box-sizing: border-box; }

html {
  scroll-behavior: smooth;
  background: var(--paper);
  color: var(--ink);
  font-family: var(--font-sans);
  font-size: 16px;
  line-height: 1.72;
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}

body {
  margin: 0;
  background: var(--paper);
  color: var(--ink);
  min-height: 100vh;
  overflow-x: clip;
}

::selection {
  background: #F5D5C4;
  color: var(--ink);
}

::-webkit-scrollbar { width: 9px; height: 9px; }
::-webkit-scrollbar-track { background: var(--paper); }
::-webkit-scrollbar-thumb {
  background: var(--rule-strong);
  border-radius: 999px;
  border: 2px solid var(--paper);
}
::-webkit-scrollbar-thumb:hover { background: var(--ink-3); }

a {
  color: var(--accent);
  text-decoration: underline;
  text-underline-offset: 3px;
  text-decoration-thickness: 1px;
  transition: color 140ms ease, text-decoration-color 140ms ease;
}
a:hover { color: #7C2D12; text-decoration-thickness: 2px; }

:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
  border-radius: 4px;
}

.topbar {
  border-bottom: 1px solid var(--rule);
  background: var(--paper);
  position: sticky;
  top: 0;
  z-index: 20;
}

.topbar-inner {
  max-width: 1120px;
  margin: 0 auto;
  padding: 13px 28px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.brand {
  display: inline-flex;
  align-items: center;
  gap: 10px;
  font-weight: 600;
  font-size: 14px;
  letter-spacing: 0.01em;
  color: var(--ink);
  text-decoration: none;
  white-space: nowrap;
  flex-shrink: 0;
}

.brand svg { color: var(--accent); flex-shrink: 0; }

.meta-strip {
  display: flex;
  align-items: center;
  gap: 14px;
  font-size: 13px;
  color: var(--ink-2);
  font-variant-numeric: tabular-nums;
  flex-wrap: wrap;
}

.meta-dot {
  width: 3px;
  height: 3px;
  border-radius: 50%;
  background: var(--rule-strong);
}

.btn-print {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  font-family: inherit;
  font-size: 13px;
  font-weight: 500;
  color: var(--ink);
  background: var(--surface);
  border: 1px solid var(--rule-strong);
  border-radius: 999px;
  cursor: pointer;
  transition: background 140ms ease, border-color 140ms ease;
}
.btn-print:hover { background: var(--surface-strong); border-color: var(--ink-3); }

.shell {
  max-width: 1120px;
  margin: 0 auto;
  padding: 40px 28px 88px;
  display: grid;
  grid-template-columns: 204px minmax(0, 1fr);
  gap: 48px;
  align-items: start;
}

.toc {
  position: sticky;
  top: 76px;
  font-size: 13.5px;
}

.toc-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-3);
  margin: 0 0 10px;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}

.toc nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
  border-left: 1px solid var(--rule);
  padding-left: 12px;
}

.toc a {
  text-decoration: none;
  color: var(--ink-2);
  padding: 5px 6px;
  border-radius: 6px;
  line-height: 1.4;
  transition: color 140ms ease, background 140ms ease;
}
.toc a:hover, .toc a.active {
  color: var(--ink);
  background: var(--surface);
  font-weight: 600;
}

.toc-seats {
  margin-top: 22px;
  padding-top: 16px;
  border-top: 1px solid var(--rule);
}

.seat-pill-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 8px;
}

.seat-status {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-size: 12.5px;
  color: var(--ink-2);
  font-variant-numeric: tabular-nums;
}

.seat-status-name {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.dot-ok, .dot-fail {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}
.dot-ok { background: var(--ok); }
.dot-fail { background: var(--accent); }

.doc {
  max-width: 760px;
  min-width: 0;
  width: 100%;
}

h1 {
  font-family: var(--font-serif);
  font-size: clamp(1.75rem, 3.2vw, 2.45rem);
  font-weight: 700;
  line-height: 1.24;
  letter-spacing: -0.02em;
  text-wrap: balance;
  margin: 0 0 14px;
  color: var(--ink);
}

.lead-context {
  font-size: 16px;
  color: var(--ink-2);
  margin: 0 0 28px;
  max-width: 66ch;
}

.verdict-panel {
  background: var(--accent-tint);
  border: 1px solid var(--accent-border);
  border-radius: 14px;
  padding: 22px 26px;
  margin: 0 0 40px;
  overflow-wrap: anywhere;
}

.verdict-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}

.verdict-tag {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  font-weight: 600;
  color: var(--accent);
  letter-spacing: 0.02em;
  text-transform: uppercase;
}

.vote-chip {
  font-size: 12.5px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--paper);
  border: 1px solid var(--accent-border);
  color: var(--accent);
}

.verdict-text {
  font-family: var(--font-serif);
  font-size: 1.22rem;
  font-weight: 700;
  line-height: 1.48;
  color: var(--ink);
  margin: 0 0 10px;
}

.verdict-sub {
  font-size: 14.5px;
  color: var(--ink-2);
  margin: 0;
}

section {
  margin-top: 44px;
  scroll-margin-top: 76px;
}

h2 {
  font-family: var(--font-serif);
  font-size: 1.42rem;
  font-weight: 700;
  line-height: 1.3;
  letter-spacing: -0.015em;
  text-wrap: balance;
  margin: 0 0 16px;
  padding-bottom: 10px;
  border-bottom: 1px solid var(--rule);
  color: var(--ink);
}

h3 {
  font-size: 1.05rem;
  font-weight: 700;
  line-height: 1.4;
  margin: 22px 0 8px;
  color: var(--ink);
}

.editorial-list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.editorial-list li {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr);
  gap: 12px;
  padding: 13px 0;
  border-bottom: 1px solid var(--rule);
}
.editorial-list li:last-child { border-bottom: none; }

.list-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  margin-top: 2px;
  border-radius: 50%;
  background: var(--ok-tint);
  border: 1px solid var(--ok-border);
  color: var(--ok);
  flex-shrink: 0;
}

.editorial-list strong {
  color: var(--ink);
  font-weight: 600;
}

.editorial-list p {
  margin: 0;
  color: var(--ink-2);
  font-size: 15px;
  overflow-wrap: anywhere;
}

.table-wrap {
  width: 100%;
  max-width: 100%;
  overflow-x: auto;
  -webkit-overflow-scrolling: touch;
  border: 1px solid var(--rule);
  border-radius: 12px;
  background: var(--paper);
}

table.matrix {
  width: 100%;
  border-collapse: collapse;
  font-size: 14px;
  font-variant-numeric: tabular-nums;
}

table.matrix th {
  text-align: left;
  font-weight: 600;
  font-size: 12.5px;
  color: var(--ink-2);
  background: var(--surface);
  padding: 11px 14px;
  border-bottom: 1px solid var(--rule);
  white-space: nowrap;
}

table.matrix td {
  padding: 13px 14px;
  border-bottom: 1px solid var(--rule);
  vertical-align: top;
  color: var(--ink);
}

table.matrix tr:last-child td { border-bottom: none; }
table.matrix tbody tr:hover { background: #F7F4ED; }

.seat-name-cell {
  font-weight: 600;
  white-space: nowrap;
}

.seat-elapsed {
  display: block;
  font-size: 12px;
  font-weight: 400;
  color: var(--ink-3);
  margin-top: 2px;
}

.score-cell { white-space: nowrap; min-width: 84px; }
.score-val { font-weight: 700; color: var(--ink); }

.score-bar {
  margin-top: 5px;
  width: 64px;
  height: 4px;
  border-radius: 999px;
  background: var(--surface-strong);
  overflow: hidden;
}
.score-fill {
  height: 100%;
  background: var(--accent);
  border-radius: 999px;
}

.stance-badge {
  display: inline-block;
  font-size: 12.5px;
  font-weight: 600;
  padding: 2px 9px;
  border-radius: 999px;
  background: var(--surface);
  border: 1px solid var(--rule-strong);
  color: var(--ink);
  white-space: nowrap;
}

.insight-row {
  padding: 15px 18px;
  border: 1px solid var(--rule);
  border-radius: 12px;
  background: var(--surface);
  margin-bottom: 12px;
  overflow-wrap: anywhere;
}
.insight-row.warn {
  background: var(--warn-tint);
  border-color: var(--warn-border);
}
.insight-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--warn);
  margin-bottom: 5px;
}
.insight-row:not(.warn) .insight-meta { color: var(--ink-2); }
.insight-row p { margin: 0; font-size: 14.5px; color: var(--ink); }

.action-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.action-item {
  display: grid;
  grid-template-columns: 22px 44px minmax(0, 1fr);
  gap: 10px;
  align-items: start;
  padding: 13px 0;
  border-bottom: 1px solid var(--rule);
}
.action-item:last-child { border-bottom: none; }

.action-item input[type="checkbox"] {
  width: 17px;
  height: 17px;
  margin-top: 3px;
  accent-color: var(--accent);
  cursor: pointer;
}
.action-item.done .action-body {
  opacity: 0.55;
  text-decoration: line-through;
}

.prio {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  padding: 2px 7px;
  border-radius: 6px;
  text-align: center;
  margin-top: 1px;
}
.prio-p0 { background: var(--accent-tint); color: var(--accent); border: 1px solid var(--accent-border); }
.prio-p1 { background: var(--warn-tint); color: var(--warn); border: 1px solid var(--warn-border); }
.prio-p2 { background: var(--surface); color: var(--ink-2); border: 1px solid var(--rule-strong); }

.action-body { overflow-wrap: anywhere; }
.action-body strong { display: block; font-weight: 600; color: var(--ink); margin-bottom: 2px; }
.action-body span { font-size: 14.5px; color: var(--ink-2); }

.dont-box {
  margin-top: 20px;
  padding: 16px 20px;
  border-radius: 12px;
  border: 1px solid var(--rule-strong);
  background: var(--surface);
}
.dont-box h3 { margin: 0 0 8px; font-size: 14px; color: var(--accent); }
.dont-box ul { margin: 0; padding-left: 18px; color: var(--ink-2); font-size: 14.5px; }
.dont-box li { margin: 4px 0; }

.tabs-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}

.seat-tabs {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.seat-tab {
  font-family: inherit;
  font-size: 13.5px;
  font-weight: 500;
  padding: 7px 13px;
  border-radius: 999px;
  border: 1px solid var(--rule-strong);
  background: var(--paper);
  color: var(--ink-2);
  cursor: pointer;
  transition: background 140ms ease, color 140ms ease, border-color 140ms ease;
}
.seat-tab:hover { background: var(--surface); color: var(--ink); }
.seat-tab[aria-selected="true"] {
  background: var(--ink);
  border-color: var(--ink);
  color: var(--paper);
  font-weight: 600;
}

.toggle-all-btn {
  font-family: inherit;
  font-size: 13px;
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid var(--rule-strong);
  background: var(--surface);
  color: var(--ink-2);
  cursor: pointer;
}
.toggle-all-btn:hover { color: var(--ink); background: var(--surface-strong); }

.transcript-panel {
  border: 1px solid var(--rule);
  border-radius: 14px;
  background: #FFFFFF;
  padding: 24px 28px;
  margin-bottom: 16px;
  overflow-wrap: anywhere;
}
.transcript-panel[hidden] { display: none; }

.transcript-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding-bottom: 12px;
  margin-bottom: 16px;
  border-bottom: 1px solid var(--rule);
}

.transcript-head h3 { margin: 0; font-family: var(--font-serif); font-size: 1.15rem; }
.transcript-meta {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--ink-3);
  font-variant-numeric: tabular-nums;
}

.md-body { font-size: 15px; line-height: 1.76; color: var(--ink); max-width: 68ch; overflow-wrap: anywhere; }
.md-body h4, .md-body h5, .md-body h6 {
  font-family: var(--font-sans);
  font-weight: 700;
  color: var(--ink);
  margin: 20px 0 8px;
  line-height: 1.4;
}
.md-body h4 { font-size: 1.02rem; }
.md-body h5 { font-size: 0.96rem; }
.md-body p { margin: 0 0 11px; }
.md-body ul, .md-body ol { margin: 0 0 12px; padding-left: 22px; }
.md-body li { margin: 5px 0; }
.md-body code {
  font-family: var(--font-mono);
  font-size: 0.88em;
  background: var(--surface);
  padding: 1px 5px;
  border-radius: 4px;
  word-break: break-word;
}
.md-body pre {
  background: var(--surface);
  border: 1px solid var(--rule);
  border-radius: 10px;
  padding: 12px 14px;
  overflow-x: auto;
  max-width: 100%;
  font-size: 13px;
}
.md-body pre code { background: none; padding: 0; word-break: normal; }
.md-body blockquote {
  margin: 12px 0;
  padding: 10px 14px;
  border: 1px solid var(--rule);
  border-radius: 10px;
  background: var(--surface);
  color: var(--ink-2);
}
.md-body blockquote p:last-child { margin-bottom: 0; }
.md-body hr { border: none; border-top: 1px solid var(--rule); margin: 18px 0; }

.md-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13.5px;
}
.md-table th, .md-table td {
  padding: 8px 10px;
  border-bottom: 1px solid var(--rule);
  text-align: left;
}
.md-table th { background: var(--surface); font-weight: 600; }

.brief-details {
  margin-top: 28px;
  border: 1px solid var(--rule);
  border-radius: 12px;
  background: var(--surface);
  padding: 14px 18px;
}
.brief-details summary {
  cursor: pointer;
  font-weight: 600;
  font-size: 14px;
  color: var(--ink);
}
.brief-pre {
  margin: 12px 0 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-sans);
  font-size: 13.5px;
  line-height: 1.65;
  color: var(--ink-2);
}

footer.doc-foot {
  margin-top: 56px;
  padding-top: 18px;
  border-top: 1px solid var(--rule);
  font-size: 12.5px;
  color: var(--ink-3);
  display: flex;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  font-variant-numeric: tabular-nums;
}

@media (max-width: 900px) {
  .shell {
    grid-template-columns: 1fr;
    gap: 24px;
    padding: 24px 16px 64px;
  }
  .toc {
    position: static;
    border-bottom: 1px solid var(--rule);
    padding-bottom: 16px;
  }
  .toc nav {
    flex-direction: row;
    flex-wrap: wrap;
    border-left: none;
    padding-left: 0;
    gap: 6px;
  }
  .toc-seats { display: none; }
  .topbar-inner {
    padding: 11px 16px;
    flex-direction: column;
    align-items: flex-start;
    gap: 8px;
  }
  .meta-strip { gap: 6px 12px; font-size: 12px; }
  .meta-dot { display: none; }
  .btn-print { padding: 4px 10px; font-size: 12px; }
  .verdict-panel { padding: 18px 18px; }
  .transcript-panel { padding: 18px 16px; }
}

@media print {
  .topbar, .toc, .tabs-bar, .btn-print { display: none !important; }
  .shell { display: block; padding: 0; max-width: none; }
  .doc { max-width: none; }
  .transcript-panel[hidden] { display: block !important; }
  .transcript-panel, .verdict-panel, .insight-row { break-inside: avoid; }
  body { background: #fff; }
}
"""

JS = r"""
(() => {
  const tabs = Array.from(document.querySelectorAll('.seat-tab'));
  const panels = Array.from(document.querySelectorAll('.transcript-panel'));
  const toggleBtn = document.getElementById('toggle-all-seats');
  const expandLabel = toggleBtn ? (toggleBtn.dataset.expandLabel || 'Expand All') : '';
  const collapseLabel = toggleBtn ? (toggleBtn.dataset.collapseLabel || 'Single Tab') : '';
  let showAll = false;

  function selectTab(slug) {
    showAll = false;
    if (toggleBtn) toggleBtn.textContent = expandLabel;
    tabs.forEach(t => t.setAttribute('aria-selected', t.dataset.seat === slug ? 'true' : 'false'));
    panels.forEach(p => { p.hidden = (p.dataset.seat !== slug); });
  }

  tabs.forEach(t => {
    t.addEventListener('click', () => selectTab(t.dataset.seat));
  });

  if (toggleBtn) {
    toggleBtn.addEventListener('click', () => {
      showAll = !showAll;
      if (showAll) {
        tabs.forEach(t => t.setAttribute('aria-selected', 'false'));
        panels.forEach(p => { p.hidden = false; });
        toggleBtn.textContent = collapseLabel;
      } else if (tabs[0]) {
        selectTab(tabs[0].dataset.seat);
      }
    });
  }

  const storageKey = 'council-report-checks:' + (document.body.dataset.reportId || 'default');
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(storageKey) || '{}'); } catch (_) {}
  document.querySelectorAll('.action-item input[type="checkbox"]').forEach(cb => {
    const id = cb.dataset.id;
    if (saved[id]) {
      cb.checked = true;
      cb.closest('.action-item').classList.add('done');
    }
    cb.addEventListener('change', () => {
      cb.closest('.action-item').classList.toggle('done', cb.checked);
      saved[id] = cb.checked;
      try { localStorage.setItem(storageKey, JSON.stringify(saved)); } catch (_) {}
    });
  });

  const tocLinks = Array.from(document.querySelectorAll('.toc nav a'));
  const sections = tocLinks.map(a => document.querySelector(a.getAttribute('href'))).filter(Boolean);
  if (tocLinks.length) tocLinks[0].classList.add('active');
  if ('IntersectionObserver' in window && sections.length) {
    const visible = new Set();
    const io = new IntersectionObserver(entries => {
      entries.forEach(e => {
        if (e.isIntersecting) visible.add(e.target.id);
        else visible.delete(e.target.id);
      });
      const current = sections.find(s => visible.has(s.id));
      if (current) {
        tocLinks.forEach(a => a.classList.toggle('active', a.getAttribute('href') === '#' + current.id));
      }
    }, { rootMargin: '-15% 0px -65% 0px' });
    sections.forEach(s => io.observe(s));
  }

  const printBtn = document.getElementById('btn-print');
  if (printBtn) printBtn.addEventListener('click', () => window.print());
})();
"""

SVG_COUNCIL = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/><path d="M12 3v3M12 18v3M3 12h3M18 12h3"/></svg>'
SVG_CHECK = '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>'
SVG_PRINT = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9V2h12v7"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/></svg>'
SVG_ALERT = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12 9 0 4"/><path d="M12 17h.01"/><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/></svg>'


def build_html(
    council_dir: Path,
    synthesis: Dict[str, Any],
    lang: str = "auto",
    include_prompt: bool = False,
) -> str:
    summary_path = council_dir / "summary.json"
    if not summary_path.exists():
        raise SystemExit(f"ERROR: summary.json not found in {council_dir}")
    summary = json.loads(summary_path.read_text(encoding="utf-8-sig", errors="replace"))
    results: List[Dict[str, Any]] = summary.get("results", [])

    # Read transcripts safely within council_dir (skip failed seats to prevent stale contamination)
    raw_texts: List[str] = []
    for r in results:
        if not r.get("ok"):
            raw_texts.append("")
            continue
        md_file = resolve_safe_transcript(council_dir, str(r.get("md_path", "")), str(r.get("slug", "")))
        raw_md = md_file.read_text(encoding="utf-8-sig", errors="replace").strip() if md_file else ""
        raw_texts.append(raw_md)

    lang_sample = " ".join(
        [
            str(synthesis.get("title", "")),
            str(synthesis.get("verdict_headline", "")),
            str(synthesis.get("subtitle", "")),
            *[t[:300] for t in raw_texts],
        ]
    )
    resolved_lang = detect_language(lang_sample, lang, title_hint=str(synthesis.get("title", "")))
    tr = I18N[resolved_lang]

    seat_docs: List[Dict[str, Any]] = []
    for r, raw_md in zip(results, raw_texts):
        seat_docs.append(
            {
                **r,
                "raw_md": raw_md,
                "html_body": md_to_html(raw_md) if raw_md else f"<p>{esc(tr['empty_transcript'])}</p>",
            }
        )

    prompt_file = council_dir / "prompt_sent.txt"
    brief_text = (
        prompt_file.read_text(encoding="utf-8-sig", errors="replace").strip()
        if (include_prompt and prompt_file.exists())
        else ""
    )

    ok_cnt = summary.get("seats_succeeded", 0)
    req_cnt = summary.get("seats_requested", len(results))
    skipped_cnt = len(summary.get("seats_skipped") or [])
    elapsed = summary.get("total_elapsed_s", 0)
    seats_ratio_disp = (
        tr["seats_ratio_skipped"].format(ok=ok_cnt, req=req_cnt, skip=skipped_cnt)
        if skipped_cnt > 0
        else tr["seats_ratio"].format(ok=ok_cnt, req=req_cnt)
    )

    title = synthesis.get("title") or tr["default_title"]
    subtitle = synthesis.get("subtitle") or ""
    verdict_headline = synthesis.get("verdict_headline") or tr["default_verdict"]
    verdict_detail = synthesis.get("verdict_detail") or ""
    vote_label = synthesis.get("vote_label") or tr["default_vote"].format(ok=ok_cnt, req=req_cnt)
    consensus: List[Any] = synthesis.get("consensus", [])
    matrix_by_slug: Dict[str, Dict[str, Any]] = {
        str(item.get("slug", "")).lower(): item for item in synthesis.get("seat_matrix", [])
    }
    divergences: List[Dict[str, str]] = synthesis.get("divergences", [])
    actions: List[Dict[str, str]] = synthesis.get("actions", [])
    dont_do: List[str] = synthesis.get("dont_do", [])
    host_note: str = synthesis.get("host_note", "")

    created_raw = summary.get("created_at") or datetime.now().isoformat(timespec="seconds")
    created_disp = created_raw.replace("T", " ")[:16]
    mode_label = tr["mode_r2"] if summary.get("mode") == "debate" else tr["mode_r1"]
    fp_src = f"{council_dir.name}|{created_raw}|{title}|" + "|".join(str(a.get("title", "")) for a in actions)
    fp_hash = hashlib.sha256(fp_src.encode("utf-8")).hexdigest()[:10]
    report_id = re.sub(r"[^A-Za-z0-9_-]", "-", council_dir.name) + "-" + fp_hash

    toc_links = [("#verdict", tr["toc_verdict"])]
    if consensus:
        toc_links.append(("#consensus", tr["toc_consensus"]))
    toc_links.append(("#matrix", tr["toc_matrix"]))
    if divergences:
        toc_links.append(("#divergences", tr["toc_divergences"]))
    if actions or host_note or dont_do:
        toc_links.append(("#actions", tr["toc_actions"]))
    toc_links.append(("#transcripts", tr["toc_transcripts"]))

    toc_html = "".join(f'<a href="{href}">{esc(lbl)}</a>' for href, lbl in toc_links)
    toc_seats_html = "".join(
        f'<div class="seat-status"><span class="seat-status-name">'
        f'<span class="{"dot-ok" if s.get("ok") else "dot-fail"}"></span>{esc(s["label"])}'
        f'</span><span>{esc(s.get("elapsed_s", 0))}s</span></div>'
        for s in seat_docs
    )

    consensus_html = ""
    if consensus:
        items_li = []
        for c in consensus:
            if isinstance(c, str):
                items_li.append(f'<li><span class="list-mark">{SVG_CHECK}</span><div><p>{render_inline_md(c)}</p></div></li>')
            else:
                head = c.get("title", "")
                body = c.get("detail", "")
                items_li.append(
                    f'<li><span class="list-mark">{SVG_CHECK}</span><div>'
                    f'{"<strong>" + render_inline_md(head) + "</strong>" if head else ""}'
                    f'<p>{render_inline_md(body)}</p></div></li>'
                )
        consensus_html = f'<section id="consensus"><h2>{esc(tr["h2_consensus"])}</h2><ul class="editorial-list">{"".join(items_li)}</ul></section>'

    matrix_rows = []
    for s in seat_docs:
        m = matrix_by_slug.get(str(s["slug"]).lower(), {})
        score = m.get("score") or ("—" if s.get("ok") else tr["timeout_fail"])
        ratio = parse_score_ratio(score)
        score_bar = (
            f'<div class="score-bar"><div class="score-fill" style="width:{int(ratio * 100)}%"></div></div>'
            if ratio is not None
            else ""
        )
        stance = m.get("stance") or (tr["stance_ok"] if s.get("ok") else tr["stance_fail"])
        highlight = m.get("highlight") or (s["raw_md"].splitlines()[0][:120] if s["raw_md"] else tr["no_return"])
        effort_part = f"{s.get('effort')} · " if s.get("effort") else ""
        chars_disp = tr["char_unit"].format(n=s.get("chars", 0))
        matrix_rows.append(
            "<tr>"
            f'<td class="seat-name-cell">{esc(s["label"])}'
            f'<span class="seat-elapsed">{esc(effort_part)}{esc(s.get("elapsed_s", 0))}s · {esc(chars_disp)}</span></td>'
            f'<td class="score-cell"><span class="score-val">{esc(score)}</span>{score_bar}</td>'
            f'<td><span class="stance-badge">{esc(stance)}</span></td>'
            f'<td>{render_inline_md(highlight)}</td>'
            "</tr>"
        )
    matrix_html = (
        f'<section id="matrix"><h2>{esc(tr["h2_matrix"])}</h2>'
        '<div class="table-wrap"><table class="matrix">'
        f'<thead><tr><th>{esc(tr["th_seat"])}</th><th>{esc(tr["th_score"])}</th>'
        f'<th>{esc(tr["th_stance"])}</th><th>{esc(tr["th_highlight"])}</th></tr></thead>'
        f"<tbody>{''.join(matrix_rows)}</tbody></table></div></section>"
    )

    divergences_html = ""
    if divergences:
        blocks = []
        for d in divergences:
            kind = d.get("kind", "blindspot")
            cls = "insight-row warn" if kind == "blindspot" else "insight-row"
            icon = SVG_ALERT if kind == "blindspot" else ""
            label = d.get("label") or (tr["label_blindspot"] if kind == "blindspot" else tr["label_divergence"])
            body = d.get("detail") or ""
            blocks.append(
                f'<div class="{cls}"><div class="insight-meta">{icon}<span>{esc(label)}</span></div>'
                f'<p>{render_inline_md(body)}</p></div>'
            )
        divergences_html = f'<section id="divergences"><h2>{esc(tr["h2_divergences"])}</h2>{"".join(blocks)}</section>'

    actions_html = ""
    if actions or host_note or dont_do:
        act_items = []
        for idx, a in enumerate(actions):
            prio = str(a.get("priority", "P1")).upper()
            pcls = "prio-p0" if prio == "P0" else ("prio-p1" if prio == "P1" else "prio-p2")
            act_items.append(
                f'<li class="action-item"><input type="checkbox" data-id="a{idx}" aria-label="{esc(a.get("title", ""))}">'
                f'<span class="prio {pcls}">{esc(prio)}</span>'
                f'<div class="action-body"><strong>{render_inline_md(a.get("title", ""))}</strong>'
                f'<span>{render_inline_md(a.get("detail", ""))}</span></div></li>'
            )
        host_p = f'<p class="lead-context" style="margin-bottom:18px">{render_inline_md(host_note)}</p>' if host_note else ""
        action_list_html = f'<ul class="action-list">{"".join(act_items)}</ul>' if act_items else ""
        dont_block = ""
        if dont_do:
            dont_lis = "".join(f"<li>{render_inline_md(x)}</li>" for x in dont_do)
            dont_block = f'<div class="dont-box"><h3>{esc(tr["h3_dont"])}</h3><ul>{dont_lis}</ul></div>'
        actions_html = (
            f'<section id="actions"><h2>{esc(tr["h2_actions"])}</h2>{host_p}'
            f"{action_list_html}"
            f"{dont_block}</section>"
        )

    tab_btns = []
    tab_panels = []
    for idx, s in enumerate(seat_docs):
        sel = "true" if idx == 0 else "false"
        hid = "" if idx == 0 else " hidden"
        chars_disp = tr["char_unit"].format(n=s.get("chars", 0))
        meta_parts = [
            str(s.get("model_id", "")).strip(),
            f"effort={s.get('effort')}" if s.get("effort") else "",
            f"{s.get('elapsed_s', 0)}s",
            chars_disp,
        ]
        meta_str = " · ".join(p for p in meta_parts if p)
        tab_btns.append(
            f'<button type="button" class="seat-tab" role="tab" aria-selected="{sel}" data-seat="{esc(s["slug"])}">'
            f'{esc(s["label"])}</button>'
        )
        tab_panels.append(
            f'<article class="transcript-panel" role="tabpanel" data-seat="{esc(s["slug"])}"{hid}>'
            f'<div class="transcript-head"><h3>{esc(s["label"])}</h3>'
            f'<span class="transcript-meta">{esc(meta_str)}</span></div>'
            f'<div class="md-body">{s["html_body"]}</div></article>'
        )

    brief_html = ""
    if brief_text:
        brief_html = (
            f'<details class="brief-details"><summary>{esc(tr["brief_summary"])}</summary>'
            f'<div class="brief-pre">{esc(brief_text)}</div></details>'
        )

    return f"""<!doctype html>
<html lang="{esc(tr['html_lang'])}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · {esc(tr['title_suffix'])}</title>
<style>{CSS}</style>
</head>
<body data-report-id="{esc(report_id)}">
<header class="topbar">
  <div class="topbar-inner">
    <a class="brand" href="#verdict">{SVG_COUNCIL}<span>{esc(tr['brand'])}</span></a>
    <div class="meta-strip">
      <span>{esc(created_disp)}</span>
      <span class="meta-dot"></span>
      <span>{esc(mode_label)}</span>
      <span class="meta-dot"></span>
      <span>{esc(seats_ratio_disp)}</span>
      <span class="meta-dot"></span>
      <span>{esc(tr['elapsed'].format(elapsed=elapsed))}</span>
      <button type="button" class="btn-print" id="btn-print">{SVG_PRINT}<span>{esc(tr['print_btn'])}</span></button>
    </div>
  </div>
</header>

<div class="shell">
  <aside class="toc" aria-label="{esc(tr['toc_aria'])}">
    <p class="toc-title">{esc(tr['toc_title'])}</p>
    <nav>{toc_html}</nav>
    <div class="toc-seats">
      <p class="toc-title">{esc(tr['toc_attendance'].format(ok=ok_cnt, req=req_cnt))}</p>
      <div class="seat-pill-list">{toc_seats_html}</div>
    </div>
  </aside>

  <main class="doc">
    <header id="verdict">
      <h1>{esc(title)}</h1>
      {f'<p class="lead-context">{render_inline_md(subtitle)}</p>' if subtitle else ''}
      <div class="verdict-panel">
        <div class="verdict-head">
          <span class="verdict-tag">{esc(tr['verdict_tag'])}</span>
          <span class="vote-chip">{esc(vote_label)}</span>
        </div>
        <p class="verdict-text">{render_inline_md(verdict_headline)}</p>
        {f'<p class="verdict-sub">{render_inline_md(verdict_detail)}</p>' if verdict_detail else ''}
      </div>
    </header>

    {consensus_html}
    {matrix_html}
    {divergences_html}
    {actions_html}

    <section id="transcripts">
      <h2>{esc(tr['h2_transcripts'])}</h2>
      <div class="tabs-bar">
        <div class="seat-tabs" role="tablist" aria-label="{esc(tr['tabs_aria'])}">{"".join(tab_btns)}</div>
        <button type="button" class="toggle-all-btn" id="toggle-all-seats" data-expand-label="{esc(tr['expand_all'])}" data-collapse-label="{esc(tr['collapse_single'])}">{esc(tr['expand_all'])}</button>
      </div>
      {"".join(tab_panels)}
      {brief_html}
    </section>

    <footer class="doc-foot">
      <span>{esc(tr['footer_left'].format(ts=created_disp))}</span>
      <span>{esc(tr['footer_right'].format(ok=ok_cnt, req=req_cnt, elapsed=elapsed))}</span>
    </footer>
  </main>
</div>

<script>{JS}</script>
</body>
</html>
"""


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(errors="replace")
            except Exception:
                pass
    parser = argparse.ArgumentParser(description="Render MindJury results to a static editorial HTML report.")
    parser.add_argument("--council-dir", required=True, help="Directory containing summary.json and <slug>.md files.")
    parser.add_argument("--synthesis", default="", help="Optional UTF-8 JSON file with structured synthesis.")
    parser.add_argument("--lang", choices=["auto", "en", "zh"], default="auto", help="Report UI language (default: auto).")
    parser.add_argument("--include-prompt", action="store_true", help="Embed collapsible raw prompt_sent.txt in report.html (omitted by default for safer sharing).")
    parser.add_argument("--out", default="", help="Output HTML path (default: <council-dir>/report.html).")
    args = parser.parse_args(argv)

    council_dir = Path(args.council_dir).expanduser()
    synthesis: Dict[str, Any] = {}
    if args.synthesis:
        syn_path = Path(args.synthesis).expanduser()
        if not syn_path.exists():
            raise SystemExit(f"ERROR: Synthesis file not found: {syn_path}")
        synthesis = json.loads(syn_path.read_text(encoding="utf-8-sig", errors="replace"))

    out_path = Path(args.out).expanduser() if args.out else (council_dir / "report.html")
    html_text = build_html(council_dir, synthesis, lang=args.lang, include_prompt=args.include_prompt)
    out_path.write_text(html_text, encoding="utf-8")
    print(f"REPORT_HTML_READY: {out_path} ({len(html_text.encode('utf-8'))} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
