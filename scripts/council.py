# -*- coding: utf-8 -*-
"""
MindJury runner: orchestrate 4-7 independent LLMs in parallel for
blind critique, anonymized Round-2 cross-examination debate, and automatic
editorial HTML decision dossiers.

100% Python 3 stdlib — zero third-party dependencies (Python 3.9+).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import random
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_VERSION_FILE = SCRIPT_DIR.parent / "VERSION"
APP_VERSION = "1.2.1"
DEFAULT_USER_CONFIG = Path.home() / ".config" / "mindjury" / "council.json"
LEGACY_USER_CONFIG = Path.home() / ".config" / "multi-ai-council" / "council.json"
DEFAULT_USER_PII_FILE = Path.home() / ".config" / "mindjury" / "pii_terms.txt"
LEGACY_USER_PII_FILE = Path.home() / ".config" / "multi-ai-council" / "pii_terms.txt"
DEFAULT_UPDATE_CACHE = Path.home() / ".config" / "mindjury" / "update_check.json"
UPDATE_VERSION_URL = "https://raw.githubusercontent.com/zhulielie/MindJury/main/VERSION"
UPDATE_VERSION_URLS: Tuple[str, ...] = (
    UPDATE_VERSION_URL,
    "https://gitee.com/zhulielie_admin/MindJury/raw/main/VERSION",
)
UPDATE_CHECK_TTL_S = 86400
VALID_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

# Built-in high-confidence PII & credential patterns blocked by default before cloud dispatch
BUILTIN_PII_PATTERNS: Tuple[Tuple[str, re.Pattern], ...] = (
    ("CN_MOBILE", re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")),
    (
        "CN_ID_CARD",
        re.compile(r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"),
    ),
    ("EMAIL", re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9._%+-])")),
    ("API_KEY_SK", re.compile(r"\bsk-(?:proj-|ant-|or-v1-)?[A-Za-z0-9_-]{20,}\b")),
    ("AWS_ACCESS_KEY", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GITHUB_TOKEN", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("GOOGLE_API_KEY", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("PRIVATE_KEY", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----")),
)

_CLI_AUTH_CACHE: Dict[str, Tuple[Optional[bool], str]] = {}

GUARD_HEADER_EN = """[Roundtable Ground Rules]
1. Do not invoke external tools, browse the web, execute commands, or read/write files. Answer directly in plain Markdown text.
2. Skip flattery and filler. State a clear position/score, call out the biggest real risks or blindspots, and give concrete next steps concisely.

"""

GUARD_HEADER_ZH = """【圆桌讨论铁律】
1. 严禁调用任何外部工具（不要联网搜索、不要执行命令、不要读写文件），仅直接纯文字 Markdown 回答。
2. 拒绝客套、拒绝迎合与废话；明确亮明立场/评分、点破最大真坑或盲区，并给出紧凑可落地的行动建议。

"""


def configure_stdio() -> None:
    """Ensure UTF-8-safe console output on Windows without breaking redirected streams."""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(errors="replace")
            except Exception:
                pass


def build_builtin_config() -> Dict[str, Any]:
    """Built-in fallback configuration when no external council.json is provided."""
    openrouter_headers = {
        "HTTP-Referer": "https://github.com/zhulielie/MindJury",
        "X-Title": "MindJury",
    }
    seats: Dict[str, Dict[str, Any]] = {
        # OpenRouter 1-key multi-vendor lineup
        "gpt": {
            "label": "GPT-5 (OpenRouter)",
            "adapter": "openai-compat",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key_env": "OPENROUTER_API_KEY",
            "model": "openai/gpt-5",
            "efforts": ["low", "medium", "high"],
            "default_effort": "medium",
            "extra_headers": openrouter_headers,
            "hint": "Set OPENROUTER_API_KEY (https://openrouter.ai/keys)",
        },
        "claude": {
            "label": "Claude Sonnet 4 (OpenRouter)",
            "adapter": "openai-compat",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key_env": "OPENROUTER_API_KEY",
            "model": "anthropic/claude-sonnet-4",
            "extra_headers": openrouter_headers,
            "hint": "Set OPENROUTER_API_KEY (https://openrouter.ai/keys)",
        },
        "gemini": {
            "label": "Gemini 2.5 Pro (OpenRouter)",
            "adapter": "openai-compat",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key_env": "OPENROUTER_API_KEY",
            "model": "google/gemini-2.5-pro",
            "extra_headers": openrouter_headers,
            "hint": "Set OPENROUTER_API_KEY (https://openrouter.ai/keys)",
        },
        "deepseek": {
            "label": "DeepSeek R1 (OpenRouter)",
            "adapter": "openai-compat",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key_env": "OPENROUTER_API_KEY",
            "model": "deepseek/deepseek-r1",
            "extra_headers": openrouter_headers,
            "hint": "Set OPENROUTER_API_KEY (https://openrouter.ai/keys)",
        },
        "kimi": {
            "label": "Kimi K2 (OpenRouter)",
            "adapter": "openai-compat",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key_env": "OPENROUTER_API_KEY",
            "model": "moonshotai/kimi-k2",
            "extra_headers": openrouter_headers,
            "hint": "Set OPENROUTER_API_KEY (https://openrouter.ai/keys)",
        },
        "glm": {
            "label": "GLM-4.5 (OpenRouter)",
            "adapter": "openai-compat",
            "base_url": "https://openrouter.ai/api/v1",
            "api_key_env": "OPENROUTER_API_KEY",
            "model": "z-ai/glm-4.5",
            "extra_headers": openrouter_headers,
            "hint": "Set OPENROUTER_API_KEY (https://openrouter.ai/keys)",
        },
        # Direct vendor API seats
        "openai": {
            "label": "OpenAI GPT-5",
            "adapter": "openai-compat",
            "base_url": "https://api.openai.com/v1",
            "api_key_env": "OPENAI_API_KEY",
            "model": "gpt-5",
            "efforts": ["low", "medium", "high"],
            "default_effort": "medium",
            "hint": "Set OPENAI_API_KEY",
        },
        "anthropic": {
            "label": "Anthropic Claude Sonnet 4",
            "adapter": "anthropic",
            "base_url": "https://api.anthropic.com",
            "api_key_env": "ANTHROPIC_API_KEY",
            "model": "claude-sonnet-4-20250514",
            "max_tokens": 4096,
            "hint": "Set ANTHROPIC_API_KEY",
        },
        "deepseek-direct": {
            "label": "DeepSeek Reasoner",
            "adapter": "openai-compat",
            "base_url": "https://api.deepseek.com/v1",
            "api_key_env": "DEEPSEEK_API_KEY",
            "model": "deepseek-reasoner",
            "hint": "Set DEEPSEEK_API_KEY",
        },
        "kimi-direct": {
            "label": "Moonshot Kimi K2",
            "adapter": "openai-compat",
            "base_url": "https://api.moonshot.cn/v1",
            "api_key_env": "MOONSHOT_API_KEY",
            "model": "kimi-k2-0711-preview",
            "hint": "Set MOONSHOT_API_KEY",
        },
        "glm-direct": {
            "label": "Zhipu GLM-4.5",
            "adapter": "openai-compat",
            "base_url": "https://open.bigmodel.cn/api/paas/v4",
            "api_key_env": "ZHIPU_API_KEY",
            "model": "glm-4.5",
            "hint": "Set ZHIPU_API_KEY",
        },
        "doubao-direct": {
            "label": "Volcengine Doubao",
            "adapter": "openai-compat",
            "base_url": "https://ark.cn-beijing.volces.com/api/v3",
            "api_key_env": "ARK_API_KEY",
            "model": "doubao-seed-1-6-250615",
            "hint": "Set ARK_API_KEY",
        },
        # Local CLI and Ollama seats
        "codex-cli": {
            "label": "Codex CLI",
            "adapter": "cli",
            "command": [
                "codex",
                "exec",
                "--skip-git-repo-check",
                "-s",
                "read-only",
                "-o",
                "{output_file}",
                "-",
            ],
            "input_mode": "stdin",
            "output_mode": "file",
            "hint": "Install Codex CLI: npm i -g @openai/codex",
        },
        "claude-cli": {
            "label": "Claude Code CLI",
            "adapter": "cli",
            "command": ["claude", "-p"],
            "input_mode": "stdin",
            "output_mode": "stdout",
            "hint": "Install Claude Code CLI: npm i -g @anthropic-ai/claude-code",
        },
        "gemini-cli": {
            "label": "Gemini CLI",
            "adapter": "cli",
            "command": ["gemini"],
            "input_mode": "stdin",
            "output_mode": "stdout",
            "hint": "Install Gemini CLI: npm i -g @google/gemini-cli",
        },
        "doubao-cli": {
            "label": "Doubao CLI",
            "adapter": "cli",
            "command": ["doubao", "-C", "{workdir}", "--output-format", "stream-json", "-p", "-"],
            "input_mode": "stdin",
            "output_mode": "jsonl",
            "hint": "Install & login (no API key): npm i -g @bytedance/doubao-cli && doubao login",
        },
        "workbuddy-cli": {
            "label": "WorkBuddy CLI (CodeBuddy)",
            "adapter": "cli",
            "command": ["codebuddy", "-p", "--tools", "", "--no-session-persistence"],
            "input_mode": "stdin",
            "output_mode": "stdout",
            "hint": "Install & login (no API key): npm i -g @tencent-ai/codebuddy-code && codebuddy",
        },
        "ollama": {
            "label": "Ollama Local (Llama 3.3)",
            "adapter": "openai-compat",
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "llama3.3",
            "hint": "Start Ollama: ollama serve && ollama pull llama3.3",
        },
    }

    has_openrouter = bool(os.environ.get("OPENROUTER_API_KEY", "").strip())

    doubao_auto_slugs: List[str] = ["doubao-cli"]
    wb_auto_slugs: List[str] = ["workbuddy-cli"]
    has_doubao_multi = False
    has_wb_multi = False
    if not has_openrouter:
        auto_db = discover_local_doubao_seats(timeout_s=8)
        if len(auto_db) >= 2:
            has_doubao_multi = True
            doubao_auto_slugs = []
            for slug, seat_def in auto_db.items():
                key = f"doubao-{slug}" if slug != "doubao" else "doubao-main"
                seats[key] = seat_def
                doubao_auto_slugs.append(key)

        auto_wb = discover_local_workbuddy_seats(timeout_s=10)
        if len(auto_wb) >= 2:
            has_wb_multi = True
            wb_auto_slugs = []
            for slug, seat_def in auto_wb.items():
                key = f"wb-{slug}"
                seats[key] = seat_def
                wb_auto_slugs.append(key)

    in_workbuddy_host = ".workbuddy" in str(SCRIPT_DIR).lower() or ".codebuddy" in str(SCRIPT_DIR).lower()
    if has_openrouter:
        default_preset = "openrouter"
    elif has_wb_multi and (in_workbuddy_host or not has_doubao_multi):
        default_preset = "workbuddy"
    elif has_doubao_multi and not has_wb_multi:
        default_preset = "doubao"
    else:
        default_preset = "auto"

    return {
        "default_preset": default_preset,
        "presets": {
            "openrouter": ["gpt", "claude", "gemini", "deepseek", "kimi", "glm"],
            "fast": ["gpt", "claude", "gemini", "deepseek"],
            "direct": [
                "openai",
                "anthropic",
                "deepseek-direct",
                "kimi-direct",
                "glm-direct",
                "doubao-direct",
            ],
            "workbuddy": wb_auto_slugs,
            "doubao": doubao_auto_slugs,
            "cli": [*wb_auto_slugs, *doubao_auto_slugs, "codex-cli", "claude-cli", "gemini-cli", "ollama"],
            "all": [*wb_auto_slugs, *doubao_auto_slugs, "codex-cli", "claude-cli", "gemini-cli", "ollama"],
            "auto": [
                "openai",
                "anthropic",
                "deepseek-direct",
                "kimi-direct",
                "glm-direct",
                "doubao-direct",
                *doubao_auto_slugs,
                *wb_auto_slugs,
                "codex-cli",
                "claude-cli",
                "gemini-cli",
                "ollama",
            ],
        },
        "seats": seats,
    }


def detect_language(text: str, explicit: str = "auto") -> str:
    if explicit in ("en", "zh"):
        return explicit
    cjk_count = len(re.findall(r"[\u4e00-\u9fff]", text))
    if cjk_count == 0:
        return "en"
    latin_count = len(re.findall(r"[A-Za-z]", text))
    total = cjk_count + latin_count
    if cjk_count >= 12 and (cjk_count / total) >= 0.08:
        return "zh"
    return "zh" if (cjk_count / total) >= 0.15 else "en"


def load_config(config_path: str = "") -> Tuple[Dict[str, Any], str]:
    """Load declarative council.json via CLI flag, env, cwd, ~/.config, or built-in fallback."""
    candidates: List[Tuple[Path, bool]] = []
    if config_path.strip():
        candidates.append((Path(config_path).expanduser(), True))
    else:
        env_cfg = (os.environ.get("MINDJURY_CONFIG") or os.environ.get("MULTI_AI_COUNCIL_CONFIG") or "").strip()
        if env_cfg:
            candidates.append((Path(env_cfg).expanduser(), True))
        candidates.append((Path.cwd() / "council.json", False))
        candidates.append((DEFAULT_USER_CONFIG, False))
        candidates.append((LEGACY_USER_CONFIG, False))

    for path, required in candidates:
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8-sig"))
            except Exception as exc:
                raise SystemExit(f"ERROR: Failed to parse config '{path}': {exc}") from exc
            validate_config(raw, str(path))
            return raw, str(path)
        if required:
            raise SystemExit(f"ERROR: Config file not found: {path}")

    return build_builtin_config(), "built-in default"


def validate_http_url(url: Any) -> urllib.parse.ParseResult:
    if not isinstance(url, str) or not url.strip():
        raise ValueError(f"Invalid HTTP(S) URL: {url!r}")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Invalid HTTP(S) URL: {url!r}")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"Malformed port in URL {url!r}: {exc}") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError(f"Port out of range in URL {url!r}: {port}")
    return parsed


def validate_config(cfg: Any, source: str) -> None:
    if not isinstance(cfg, dict):
        raise SystemExit(f"ERROR: Config '{source}' must be a JSON object.")
    seats = cfg.get("seats")
    if not isinstance(seats, dict) or not seats:
        raise SystemExit(f"ERROR: Config '{source}' must define a non-empty 'seats' object.")
    for slug, scfg in seats.items():
        if not isinstance(slug, str) or not VALID_SLUG_RE.match(slug) or slug in (".", ".."):
            raise SystemExit(
                f"ERROR: Invalid seat slug '{slug}' in '{source}'. "
                "Use 1-64 alphanumeric, dot, dash, or underscore characters."
            )
        if not isinstance(scfg, dict):
            raise SystemExit(f"ERROR: Seat '{slug}' in '{source}' must be an object.")
        adapter = scfg.get("adapter")
        if adapter not in ("openai-compat", "anthropic", "cli"):
            raise SystemExit(
                f"ERROR: Seat '{slug}' has unsupported adapter '{adapter}'. "
                "Use 'openai-compat', 'anthropic', or 'cli'."
            )
        if adapter == "cli":
            cmd = scfg.get("command")
            if not isinstance(cmd, list) or not cmd or not all(isinstance(x, str) and x for x in cmd[:1]) or not all(isinstance(x, str) for x in cmd):
                raise SystemExit(
                    f"ERROR: CLI seat '{slug}' requires 'command' as a non-empty list of strings."
                )
            if "model" in scfg and not isinstance(scfg["model"], str):
                raise SystemExit(f"ERROR: Seat '{slug}' field 'model' must be a string.")
        else:
            model = scfg.get("model")
            if not isinstance(model, str) or not model.strip():
                raise SystemExit(f"ERROR: Seat '{slug}' requires a non-empty string 'model'.")
            if "base_url" in scfg:
                try:
                    validate_http_url(scfg["base_url"])
                except ValueError as exc:
                    raise SystemExit(f"ERROR: Seat '{slug}' has invalid 'base_url': {exc}") from exc
        if "max_tokens" in scfg and scfg["max_tokens"] is not None:
            mt = scfg["max_tokens"]
            if isinstance(mt, bool) or not isinstance(mt, int) or mt <= 0:
                raise SystemExit(f"ERROR: Seat '{slug}' field 'max_tokens' must be a positive integer.")
        if "temperature" in scfg and scfg["temperature"] is not None:
            temp = scfg["temperature"]
            if isinstance(temp, bool) or not isinstance(temp, (int, float)):
                raise SystemExit(f"ERROR: Seat '{slug}' field 'temperature' must be a number.")
        if "extra_headers" in scfg and scfg["extra_headers"] is not None and not isinstance(scfg["extra_headers"], dict):
            raise SystemExit(f"ERROR: Seat '{slug}' field 'extra_headers' must be an object.")

    presets = cfg.get("presets")
    if presets is not None:
        if not isinstance(presets, dict):
            raise SystemExit(f"ERROR: Config '{source}' field 'presets' must be an object.")
        for pname, members in presets.items():
            if not isinstance(members, list) or not members or not all(isinstance(m, str) for m in members):
                raise SystemExit(f"ERROR: Preset '{pname}' in '{source}' must be a non-empty list of seat slugs.")
            if len(set(members)) != len(members):
                raise SystemExit(f"ERROR: Preset '{pname}' in '{source}' contains duplicate seat slugs.")
            unknown = [m for m in members if m not in seats]
            if unknown:
                raise SystemExit(f"ERROR: Preset '{pname}' in '{source}' references unknown seat(s): {unknown}")

    if "default_preset" in cfg:
        default_preset = cfg["default_preset"]
        if not isinstance(default_preset, str) or not default_preset.strip():
            raise SystemExit(
                f"ERROR: Config '{source}' field 'default_preset' must be a non-empty string (or omit the key)."
            )
        if not isinstance(presets, dict) or default_preset not in presets:
            raise SystemExit(
                f"ERROR: Config '{source}' sets default_preset='{default_preset}', "
                f"which does not exist in presets ({list(presets.keys()) if isinstance(presets, dict) else []})."
            )


def sanitize_text(text: str, secrets: List[str], max_len: int = 420) -> str:
    """Remove any secret values from error text before logging or returning."""
    cleaned = text
    for secret in secrets:
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-+/=]{8,}", r"\1[REDACTED]", cleaned)
    cleaned = re.sub(r"(?i)(x-api-key[\"':=\s]+)[A-Za-z0-9._\-+/=]{8,}", r"\1[REDACTED]", cleaned)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len] + "..."
    return cleaned


def mask_term(term: str) -> str:
    if len(term) <= 2:
        return "*" * len(term)
    if len(term) <= 5:
        return term[0] + "*" * (len(term) - 2) + term[-1]
    return term[:2] + "*" * min(6, len(term) - 4) + term[-2:]


def resolve_effort(seat_cfg: Dict[str, Any], requested: Optional[str]) -> Optional[str]:
    allowed = seat_cfg.get("efforts")
    default_effort = seat_cfg.get("default_effort") or seat_cfg.get("reasoning_effort")
    if not allowed:
        if requested and seat_cfg.get("reasoning_effort") is not None:
            return requested
        return seat_cfg.get("reasoning_effort")
    if not requested:
        return default_effort or allowed[0]
    if requested in allowed:
        return requested
    fallback_order = {
        "low": ["low", "medium", "high"],
        "medium": ["medium", "high", "low"],
        "high": ["high", "medium", "max", "low"],
        "xhigh": ["xhigh", "high", "max"],
        "max": ["max", "xhigh", "high"],
    }
    for cand in fallback_order.get(requested, allowed):
        if cand in allowed:
            return cand
    return allowed[0]


def check_tcp_reachable(url: str, timeout_s: float = 1.2) -> Tuple[bool, str]:
    try:
        parsed = validate_http_url(url)
    except ValueError as exc:
        return False, str(exc)
    host = parsed.hostname
    assert host is not None
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return True, f"TCP {host}:{port} reachable"
    except OSError:
        return False, f"No server listening on {host}:{port}"


def resolve_cli_executable(exe: str) -> Optional[str]:
    """Resolve a CLI executable safely across POSIX and Windows (preferring .exe/.cmd/.bat over extensionless shims)."""
    if not exe or not exe.strip():
        return None
    cand_path = Path(exe)
    if cand_path.is_file():
        if os.name == "nt" and cand_path.suffix.lower() in ("", ".ps1"):
            for ext in (".exe", ".cmd", ".bat"):
                sib = cand_path.with_suffix(ext)
                if sib.is_file():
                    return str(sib)
        return str(cand_path)
    resolved = shutil.which(exe)
    if not resolved:
        return None
    if os.name == "nt":
        rp = Path(resolved)
        if rp.suffix.lower() in ("", ".ps1"):
            for ext in (".exe", ".cmd", ".bat"):
                sib = rp.with_suffix(ext)
                if sib.is_file():
                    return str(sib)
    return resolved


def check_cli_auth_status(resolved_exe: str, seat_cfg: Dict[str, Any]) -> Tuple[Optional[bool], str]:
    """
    Check authentication readiness for CLIs with a fast non-interactive status probe.
    Returns (True, detail), (False, reason), or (None, detail) when offline auth verification is unavailable.
    """
    stem = Path(resolved_exe).stem.lower()
    auth_cmd: Optional[List[str]] = None
    if isinstance(seat_cfg.get("auth_check"), list) and seat_cfg["auth_check"]:
        auth_cmd = [
            resolved_exe if i == 0 and tok == seat_cfg["command"][0] else str(tok)
            for i, tok in enumerate(seat_cfg["auth_check"])
        ]
    elif stem == "doubao":
        auth_cmd = [resolved_exe, "auth", "status"]

    if auth_cmd:
        cache_key = "\0".join(auth_cmd)
        if cache_key in _CLI_AUTH_CACHE:
            return _CLI_AUTH_CACHE[cache_key]
        try:
            proc = subprocess.run(
                auth_cmd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                shell=False,
            )
            combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            low = combined.lower()
            logged_out = (
                proc.returncode != 0
                or "未登录" in combined
                or "not logged in" in low
                or "unauthenticated" in low
                or "login required" in low
                or "please login" in low
            )
            if logged_out:
                res: Tuple[Optional[bool], str] = (False, f"CLI '{Path(resolved_exe).name}' installed, not logged in")
            else:
                res = (True, f"CLI ready ({Path(resolved_exe).name}, signed in)")
        except Exception:
            res = (None, f"CLI found ({Path(resolved_exe).name}; auth verified on first run)")
        _CLI_AUTH_CACHE[cache_key] = res
        return res

    # Fast local credential signals for other well-known CLIs (never false-negative when absent)
    if stem == "codebuddy":
        if os.environ.get("CODEBUDDY_API_KEY", "").strip():
            return True, f"CLI ready ({Path(resolved_exe).name}, CODEBUDDY_API_KEY set)"
        cb_dir = Path(os.environ.get("CODEBUDDY_CONFIG_DIR") or (Path.home() / ".codebuddy"))
        if (cb_dir / "settings.json").is_file() or (cb_dir / "auth.json").is_file():
            return True, f"CLI ready ({Path(resolved_exe).name})"
        return None, f"CLI found ({Path(resolved_exe).name}; sign in if first run)"

    if stem == "codex":
        if os.environ.get("OPENAI_API_KEY", "").strip() or (Path.home() / ".codex" / "auth.json").is_file():
            return True, f"CLI ready ({Path(resolved_exe).name})"
        return None, f"CLI found ({Path(resolved_exe).name}; sign in if first run)"

    if stem == "claude":
        if os.environ.get("ANTHROPIC_API_KEY", "").strip() or (Path.home() / ".claude" / ".credentials.json").is_file():
            return True, f"CLI ready ({Path(resolved_exe).name})"
        return None, f"CLI found ({Path(resolved_exe).name}; sign in if first run)"

    return None, f"CLI found ({Path(resolved_exe).name})"


def check_seat_readiness(slug: str, seat_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Inspect whether a seat is ready to run (env var, CLI binary, or local TCP server)."""
    adapter = seat_cfg["adapter"]
    label = str(seat_cfg.get("label") or slug)
    model = str(seat_cfg.get("model") or "(cli)")
    custom_hint = str(seat_cfg.get("hint") or "")

    if adapter == "openai-compat":
        base_url = seat_cfg.get("base_url", "https://api.openai.com/v1")
        try:
            validate_http_url(base_url)
        except ValueError as exc:
            return {
                "slug": slug,
                "label": label,
                "adapter": adapter,
                "model": model,
                "ready": False,
                "detail": str(exc),
                "hint": custom_hint or "Fix base_url in council.json",
            }
        key_env = str(seat_cfg.get("api_key_env") or "").strip()
        if key_env:
            if os.environ.get(key_env, "").strip():
                return {
                    "slug": slug,
                    "label": label,
                    "adapter": adapter,
                    "model": model,
                    "ready": True,
                    "detail": f"env {key_env} set",
                    "hint": "",
                }
            return {
                "slug": slug,
                "label": label,
                "adapter": adapter,
                "model": model,
                "ready": False,
                "detail": f"missing env {key_env}",
                "hint": custom_hint or f"Set environment variable {key_env}",
            }
        ok, msg = check_tcp_reachable(base_url)
        return {
            "slug": slug,
            "label": label,
            "adapter": adapter,
            "model": model,
            "ready": ok,
            "detail": msg,
            "hint": "" if ok else (custom_hint or f"Start local server at {base_url}"),
        }

    if adapter == "anthropic":
        base_url = seat_cfg.get("base_url", "https://api.anthropic.com")
        try:
            validate_http_url(base_url)
        except ValueError as exc:
            return {
                "slug": slug,
                "label": label,
                "adapter": adapter,
                "model": model,
                "ready": False,
                "detail": str(exc),
                "hint": custom_hint or "Fix base_url in council.json",
            }
        key_env = str(seat_cfg.get("api_key_env") or "ANTHROPIC_API_KEY").strip()
        if os.environ.get(key_env, "").strip():
            return {
                "slug": slug,
                "label": label,
                "adapter": adapter,
                "model": model,
                "ready": True,
                "detail": f"env {key_env} set",
                "hint": "",
            }
        return {
            "slug": slug,
            "label": label,
            "adapter": adapter,
            "model": model,
            "ready": False,
            "detail": f"missing env {key_env}",
            "hint": custom_hint or f"Set environment variable {key_env}",
        }

    cmd = seat_cfg["command"]
    exe = cmd[0]
    resolved = resolve_cli_executable(exe)
    if not resolved:
        return {
            "slug": slug,
            "label": label,
            "adapter": adapter,
            "model": model,
            "ready": False,
            "detail": f"CLI '{exe}' not found in PATH",
            "hint": custom_hint or f"Install '{exe}' and ensure it is in PATH",
        }
    key_env = str(seat_cfg.get("api_key_env") or "").strip()
    if key_env and not os.environ.get(key_env, "").strip():
        return {
            "slug": slug,
            "label": label,
            "adapter": adapter,
            "model": model,
            "ready": False,
            "detail": f"CLI found, missing env {key_env}",
            "hint": custom_hint or f"Set environment variable {key_env}",
        }
    auth_ok, auth_detail = check_cli_auth_status(resolved, seat_cfg)
    if auth_ok is False:
        return {
            "slug": slug,
            "label": label,
            "adapter": adapter,
            "model": model,
            "ready": False,
            "detail": auth_detail,
            "hint": custom_hint or f"Sign in to '{exe}' before running",
        }
    return {
        "slug": slug,
        "label": label,
        "adapter": adapter,
        "model": model,
        "ready": True,
        "detail": auth_detail,
        "hint": "",
    }


def load_pii_terms(pii_file: str, extra_forbidden: str) -> List[str]:
    """Load external PII guard terms (zero personal terms hardcoded in code)."""
    terms: List[str] = []

    def _read_file(p: Path) -> None:
        for line in p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            terms.append(s)

    if pii_file.strip():
        p = Path(pii_file).expanduser()
        if not p.exists():
            raise SystemExit(f"ERROR: PII terms file not found: {p}")
        _read_file(p)
    elif DEFAULT_USER_PII_FILE.exists():
        _read_file(DEFAULT_USER_PII_FILE)
    elif LEGACY_USER_PII_FILE.exists():
        _read_file(LEGACY_USER_PII_FILE)

    if extra_forbidden.strip():
        for part in extra_forbidden.split(","):
            s = part.strip()
            if s:
                terms.append(s)

    return list(dict.fromkeys(terms))


def check_pii(text: str, terms: List[str], include_builtin: bool = True) -> List[str]:
    """Return masked descriptions of any built-in high-confidence PII/secrets or custom term matches."""
    hits: List[str] = []
    if include_builtin:
        for label, pat in BUILTIN_PII_PATTERNS:
            m = pat.search(text)
            if m:
                hits.append(f"{label}:{mask_term(m.group(0))}")
    if terms:
        text_lower = text.lower()
        for term in terms:
            if term.isascii():
                if term.lower() in text_lower:
                    hits.append(mask_term(term))
            else:
                if term in text:
                    hits.append(mask_term(term))
    return hits


def strip_guard_header(text: str) -> str:
    """Strip prepended MindJury ground-rules header when reusing prompt_sent.txt in Round 2."""
    cleaned = text.lstrip("\ufeff")
    for hdr in (GUARD_HEADER_ZH, GUARD_HEADER_EN):
        if cleaned.startswith(hdr):
            return cleaned[len(hdr) :].strip()
        stripped_hdr = hdr.strip()
        if cleaned.startswith(stripped_hdr):
            return cleaned[len(stripped_hdr) :].strip()
    return cleaned.strip()


def resolve_safe_md_path(base_dir: Path, raw_md_path: str, slug: str) -> Optional[Path]:
    """Resolve a seat markdown path safely without allowing directory traversal outside base_dir."""
    base_resolved = base_dir.resolve()
    candidates: List[Path] = []
    if slug:
        candidates.append(base_dir / f"{slug}.md")
    if raw_md_path:
        p = Path(raw_md_path)
        if not p.is_absolute():
            candidates.insert(0, base_dir / p)
        else:
            candidates.append(p)
    for cand in candidates:
        try:
            resolved = cand.resolve()
            resolved.relative_to(base_resolved)
        except ValueError:
            continue
        if resolved.is_file():
            return resolved
    return None


def build_debate_prompt(
    prev_dir: Path,
    followup_text: str,
    lang: str = "auto",
    shuffle_seats: bool = True,
) -> str:
    """Build a Round-2 cross-examination prompt with original Round-1 question & shuffled anonymized peer headers."""
    summary_path = prev_dir / "summary.json"
    entries: List[str] = []
    if summary_path.exists():
        data = json.loads(summary_path.read_text(encoding="utf-8-sig", errors="replace"))
        for item in data.get("results", []):
            if not item.get("ok"):
                continue
            slug = str(item.get("slug", ""))
            md_candidate = resolve_safe_md_path(prev_dir, str(item.get("md_path", "")), slug)
            if md_candidate and md_candidate.exists():
                txt = md_candidate.read_text(encoding="utf-8-sig", errors="replace").strip()
                if txt:
                    entries.append(txt)
    else:
        for md in sorted(prev_dir.glob("*.md")):
            txt = md.read_text(encoding="utf-8-sig", errors="replace").strip()
            if txt:
                entries.append(txt)

    if not entries:
        raise SystemExit(f"ERROR: No valid Round-1 markdown outputs found in {prev_dir}")

    if shuffle_seats and len(entries) > 1:
        random.shuffle(entries)

    orig_question = ""
    orig_prompt_file = prev_dir / "prompt_sent.txt"
    if orig_prompt_file.is_file():
        orig_question = strip_guard_header(
            orig_prompt_file.read_text(encoding="utf-8-sig", errors="replace")
        )[:4000]

    sample = orig_question + "\n" + followup_text + "\n" + "\n".join(e[:400] for e in entries)
    resolved_lang = detect_language(sample, lang)

    if resolved_lang == "zh":
        parts = [
            "【二轮交叉辩论任务】",
            "以下是首轮原始议题及上一轮匿名同行的独立观点（席位标题已隐去模型品牌名并随机打乱顺序）。请完成三件事（总字数控制在 500–700 字）：",
            "1. 【点名挑刺】：明确指出至少 1–2 个席位观点里的盲区、过度乐观或过度保守之处，并给出理由；",
            "2. 【修正立场】：哪些席位提到了你没想到的关键点？吸收后你的最终建议有哪些调整？",
            "3. 【收敛行动】：给出未来 7–30 天最该优先落地的 1–2 个动作。",
            "",
        ]
        if orig_question:
            parts.extend(["【首轮原始议题】", orig_question, ""])
        if followup_text.strip():
            parts.extend(["【主持人本轮追问 / 新增事实】", followup_text.strip(), ""])
        parts.append("【第一轮各匿名席位观点摘录】")
        for idx, txt in enumerate(entries, 1):
            parts.append(f"--- Seat {idx} ---")
            parts.append(txt[:2500])
            parts.append("")
        return "\n".join(parts)

    parts = [
        "[Round-2 Cross-Examination Debate]",
        "Below is the original Round-1 question followed by peer excerpts with model labels removed and seat order shuffled. Please respond concisely (350-550 words) covering:",
        "1. Direct Critique: Challenge at least 1-2 specific peer arguments (cite Seat N) that have blindspots, weak assumptions, or misplaced optimism/pessimism.",
        "2. Updated Position: Which peer insight changed your thinking, and how does your recommendation shift?",
        "3. Converged Action Plan: Name the single highest-leverage 1-2 actions for the next 7-30 days.",
        "",
    ]
    if orig_question:
        parts.extend(["[Original Round-1 Question]", orig_question, ""])
    if followup_text.strip():
        parts.extend(["[Moderator Follow-up / New Context]", followup_text.strip(), ""])
    parts.append("[Round-1 Peer Excerpts (Anonymized & Shuffled)]")
    for idx, txt in enumerate(entries, 1):
        parts.append(f"--- Seat {idx} ---")
        parts.append(txt[:2500])
        parts.append("")
    return "\n".join(parts)


def extract_openai_text(payload: Dict[str, Any]) -> str:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    msg = choices[0].get("message") or {}
    content = msg.get("content")
    if isinstance(content, str) and content.strip():
        return content.strip()
    if isinstance(content, list):
        parts: List[str] = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                parts.append(part["text"])
            elif isinstance(part, str):
                parts.append(part)
        joined = "".join(parts).strip()
        if joined:
            return joined
    reasoning = msg.get("reasoning_content")
    if isinstance(reasoning, str) and reasoning.strip():
        return reasoning.strip()
    return ""


def extract_anthropic_text(payload: Dict[str, Any]) -> str:
    blocks = payload.get("content")
    if not isinstance(blocks, list):
        return ""
    parts: List[str] = []
    for blk in blocks:
        if isinstance(blk, dict) and blk.get("type") == "text" and isinstance(blk.get("text"), str):
            parts.append(blk["text"])
    return "\n\n".join(p.strip() for p in parts if p.strip()).strip()


def parse_generic_jsonl(raw_text: str) -> str:
    chunks: List[str] = []
    final_content = ""
    for line in raw_text.splitlines():
        s = line.strip()
        if not (s.startswith("{") and s.endswith("}")):
            continue
        try:
            ev = json.loads(s)
        except Exception:
            continue
        if ev.get("type") == "stream_event":
            delta = (ev.get("event") or {}).get("delta") or {}
            if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                chunks.append(delta["text"])
        elif ev.get("type") == "result":
            res = ev.get("result")
            if isinstance(res, dict) and isinstance(res.get("content"), str):
                final_content = res["content"]
            elif isinstance(res, str):
                final_content = res
        elif isinstance(ev.get("text"), str):
            chunks.append(ev["text"])
    return (final_content or "".join(chunks)).strip()


def run_openai_compat(
    seat_cfg: Dict[str, Any],
    full_prompt: str,
    effort: Optional[str],
    timeout_s: int,
) -> Tuple[int, str, str]:
    base_url = str(seat_cfg.get("base_url", "https://api.openai.com/v1")).rstrip("/")
    validate_http_url(base_url)
    endpoint_path = str(seat_cfg.get("endpoint_path", "/chat/completions"))
    url = base_url + (endpoint_path if endpoint_path.startswith("/") else "/" + endpoint_path)

    key_env = str(seat_cfg.get("api_key_env") or "").strip()
    api_key = os.environ.get(key_env, "").strip() if key_env else ""
    secrets = [api_key] if api_key else []
    if key_env and not api_key:
        return -2, "", f"Missing required environment variable: {key_env}"

    messages: List[Dict[str, str]] = []
    if seat_cfg.get("system_prompt"):
        messages.append({"role": "system", "content": str(seat_cfg["system_prompt"])})
    messages.append({"role": "user", "content": full_prompt})

    body: Dict[str, Any] = {
        "model": seat_cfg["model"],
        "messages": messages,
    }
    if seat_cfg.get("max_tokens") is not None:
        body["max_tokens"] = int(seat_cfg["max_tokens"])
    if seat_cfg.get("temperature") is not None:
        body["temperature"] = float(seat_cfg["temperature"])
    if effort and (seat_cfg.get("efforts") or seat_cfg.get("reasoning_effort") or seat_cfg.get("send_reasoning_effort")):
        body["reasoning_effort"] = effort

    headers: Dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": f"MindJury/{get_current_version()}",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    for k, v in (seat_cfg.get("extra_headers") or {}).items():
        headers[str(k)] = str(v)

    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        text = extract_openai_text(parsed)
        if not text:
            return -3, "", "API returned 200 OK but message content was empty."
        return 0, text, ""
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        msg = sanitize_text(f"HTTP {exc.code} {exc.reason}: {err_body}", secrets)
        return exc.code or -4, "", msg
    except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
        return -9, "", sanitize_text(f"Network/timeout error: {exc}", secrets)
    except Exception as exc:
        return -5, "", sanitize_text(f"Unexpected error: {exc}", secrets)


def run_anthropic(
    seat_cfg: Dict[str, Any],
    full_prompt: str,
    timeout_s: int,
) -> Tuple[int, str, str]:
    base_url = str(seat_cfg.get("base_url", "https://api.anthropic.com")).rstrip("/")
    validate_http_url(base_url)
    url = f"{base_url}/messages" if base_url.endswith("/v1") else f"{base_url}/v1/messages"

    key_env = str(seat_cfg.get("api_key_env") or "ANTHROPIC_API_KEY").strip()
    api_key = os.environ.get(key_env, "").strip()
    secrets = [api_key] if api_key else []
    if not api_key:
        return -2, "", f"Missing required environment variable: {key_env}"

    body: Dict[str, Any] = {
        "model": seat_cfg["model"],
        "max_tokens": int(seat_cfg.get("max_tokens", 4096)),
        "messages": [{"role": "user", "content": full_prompt}],
    }
    if seat_cfg.get("system_prompt"):
        body["system"] = str(seat_cfg["system_prompt"])
    if seat_cfg.get("temperature") is not None:
        body["temperature"] = float(seat_cfg["temperature"])

    headers: Dict[str, str] = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "x-api-key": api_key,
        "anthropic-version": str(seat_cfg.get("anthropic_version", "2023-06-01")),
        "User-Agent": f"MindJury/{get_current_version()}",
    }
    for k, v in (seat_cfg.get("extra_headers") or {}).items():
        headers[str(k)] = str(v)

    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        parsed = json.loads(raw)
        text = extract_anthropic_text(parsed)
        if not text:
            return -3, "", "Anthropic API returned 200 OK but no text blocks were present."
        return 0, text, ""
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        msg = sanitize_text(f"HTTP {exc.code} {exc.reason}: {err_body}", secrets)
        return exc.code or -4, "", msg
    except (urllib.error.URLError, TimeoutError, socket.timeout) as exc:
        return -9, "", sanitize_text(f"Network/timeout error: {exc}", secrets)
    except Exception as exc:
        return -5, "", sanitize_text(f"Unexpected error: {exc}", secrets)


def terminate_process_tree(proc: subprocess.Popen) -> None:
    """Terminate a timed-out CLI process and its descendants without hanging on pipes."""
    try:
        if os.name == "nt":
            taskkill = shutil.which("taskkill")
            if taskkill:
                try:
                    subprocess.run(
                        [taskkill, "/F", "/T", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=3,
                        check=False,
                        shell=False,
                    )
                except Exception:
                    proc.kill()
            else:
                proc.kill()
        else:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                proc.kill()
    except Exception:
        pass
    try:
        proc.communicate(timeout=2)
    except Exception:
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except Exception:
                    pass
        try:
            proc.wait(timeout=1)
        except Exception:
            pass


def run_cli_adapter(
    seat_cfg: Dict[str, Any],
    full_prompt: str,
    md_path: Path,
    wd: Path,
    effort: Optional[str],
    timeout_s: int,
) -> Tuple[int, str, str]:
    cmd_template: List[str] = seat_cfg["command"]
    exe = cmd_template[0]
    resolved_exe = resolve_cli_executable(exe)
    if not resolved_exe:
        return -2, "", f"CLI executable '{exe}' not found in PATH."

    abs_wd = wd.resolve()
    abs_md_path = md_path.resolve()
    prompt_tmp = (abs_wd / "prompt_input.txt").resolve()
    input_mode = str(seat_cfg.get("input_mode", "stdin")).lower()
    output_mode = str(seat_cfg.get("output_mode", "stdout")).lower()
    if input_mode == "file" or any("{prompt_file}" in tok for tok in cmd_template):
        prompt_tmp.write_text(full_prompt, encoding="utf-8")

    subs = {
        "model": str(seat_cfg.get("model", "")),
        "effort": str(effort or seat_cfg.get("default_effort", "medium")),
        "prompt_file": str(prompt_tmp),
        "output_file": str(abs_md_path),
        "workdir": str(abs_wd),
        "prompt": full_prompt,
    }

    argv: List[str] = [resolved_exe]
    for tok in cmd_template[1:]:
        replaced = tok
        for key, val in subs.items():
            replaced = replaced.replace("{" + key + "}", val)
        argv.append(replaced)

    env = os.environ.copy()
    for k, v in (seat_cfg.get("env") or {}).items():
        env[str(k)] = str(v)

    secrets: List[str] = []
    key_env = str(seat_cfg.get("api_key_env") or "").strip()
    if key_env and env.get(key_env):
        secrets.append(env[key_env])

    stdin_bytes = full_prompt.encode("utf-8") if input_mode == "stdin" else None
    popen_kwargs: Dict[str, Any] = {
        "stdin": subprocess.PIPE if stdin_bytes is not None else subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "cwd": str(abs_wd),
        "env": env,
        "shell": False,
    }
    if os.name != "nt":
        popen_kwargs["start_new_session"] = True

    try:
        proc = subprocess.Popen(argv, **popen_kwargs)
        try:
            stdout_b, stderr_b = proc.communicate(input=stdin_bytes, timeout=timeout_s)
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            terminate_process_tree(proc)
            return -9, "", f"CLI process timed out after {timeout_s}s."
    except Exception as exc:
        return -5, "", sanitize_text(f"Failed to launch CLI: {exc}", secrets)

    stderr_txt = sanitize_text(stderr_b.decode("utf-8", errors="replace"), secrets, max_len=2000)
    stdout_txt = stdout_b.decode("utf-8", errors="replace").strip()

    if output_mode == "file":
        text = abs_md_path.read_text(encoding="utf-8-sig", errors="replace").strip() if abs_md_path.exists() else ""
        if not text and stdout_txt:
            text = stdout_txt
    elif output_mode == "jsonl":
        text = parse_generic_jsonl(stdout_txt) or stdout_txt
    else:
        text = stdout_txt

    if rc != 0:
        combined_err = (stderr_txt + " " + stdout_txt).lower()
        if any(tok in combined_err for tok in ("not logged in", "unauthorized", "401", "login required", "please login")) or "未登录" in (stderr_txt + stdout_txt):
            hint = str(seat_cfg.get("hint") or f"Sign in to '{exe}'")
            stderr_txt = f"AUTH_REQUIRED ({hint}): {stderr_txt or stdout_txt[:200]}"

    return rc, text.strip(), stderr_txt


def run_one_seat(
    slug: str,
    seat_cfg: Dict[str, Any],
    full_prompt: str,
    out_dir: Path,
    work_root: Path,
    requested_effort: Optional[str],
    timeout_s: int,
) -> Dict[str, Any]:
    adapter = seat_cfg["adapter"]
    label = str(seat_cfg.get("label") or slug)
    model_id = str(seat_cfg.get("model") or Path(seat_cfg["command"][0]).name)
    effort = resolve_effort(seat_cfg, requested_effort)

    wd = (work_root / f"seat_{re.sub(r'[^A-Za-z0-9_-]', '_', slug)}").resolve()
    wd.mkdir(parents=True, exist_ok=True)
    md_name = f"{slug}.md"
    err_name = f"{slug}.stderr.log"
    md_path = (out_dir / md_name).resolve()
    err_path = (out_dir / err_name).resolve()

    # Clear any stale artifacts from an earlier run in the same --out-dir
    for stale in (md_path, err_path):
        if stale.exists():
            stale.unlink()

    t0 = time.time()
    if adapter == "openai-compat":
        rc, txt, err_msg = run_openai_compat(seat_cfg, full_prompt, effort, timeout_s)
    elif adapter == "anthropic":
        rc, txt, err_msg = run_anthropic(seat_cfg, full_prompt, timeout_s)
    else:
        rc, txt, err_msg = run_cli_adapter(seat_cfg, full_prompt, md_path, wd, effort, timeout_s)

    ok = (rc == 0) and (len(txt) > 0)
    if ok:
        md_path.write_text(txt, encoding="utf-8")
    else:
        md_path.write_text("", encoding="utf-8")

    if err_msg:
        err_path.write_text(err_msg + "\n", encoding="utf-8")

    elapsed = round(time.time() - t0, 1)
    res: Dict[str, Any] = {
        "slug": slug,
        "label": label,
        "adapter": adapter,
        "model_id": model_id,
        "effort": effort or "",
        "rc": rc,
        "ok": ok,
        "elapsed_s": elapsed,
        "chars": len(txt) if ok else 0,
        "md_path": md_name,
    }
    if err_msg:
        res["error"] = err_msg[:300]
        res["stderr_path"] = err_name
    return res


def run_doctor(
    cfg: Dict[str, Any],
    cfg_source: str,
    seat_filter: Optional[List[str]] = None,
    strict: bool = False,
    verbose: bool = False,
) -> int:
    seats: Dict[str, Dict[str, Any]] = cfg["seats"]
    slugs = seat_filter if seat_filter else list(seats.keys())
    checks = [check_seat_readiness(slug, seats[slug]) for slug in slugs]
    ready_checks = [c for c in checks if c["ready"]]
    missing_checks = [c for c in checks if not c["ready"]]
    ready_cnt = len(ready_checks)

    print(f"Config source: {cfg_source}")
    if verbose or strict or ready_cnt == 0:
        print(f"{'STATUS':8s} {'SEAT':16s} {'ADAPTER':14s} {'MODEL':28s} DETAIL / SETUP HINT")
        print("-" * 100)
        for c in checks:
            status = "READY" if c["ready"] else "MISSING"
            info = c["detail"] if c["ready"] else f"{c['detail']} -> {c['hint']}"
            print(f"{status:8s} {c['slug']:16s} {c['adapter']:14s} {c['model'][:28]:28s} {info}")
        print("-" * 100)
        print(f"Ready seats: {ready_cnt}/{len(checks)}")
    else:
        for c in ready_checks:
            print(f"READY    {c['slug']:16s} ({c['label']}) -> {c['detail']}")
        skipped_note = f" ({len(missing_checks)} unconfigured auto-skipped; pass --verbose to inspect all)" if missing_checks else ""
        print(f"Ready seats: {ready_cnt}/{len(checks)}{skipped_note}")
    if ready_cnt == 0:
        print("Hint: QR-login via your host CLI (doubao login / codebuddy), or export an API key.")
    if strict:
        return 0 if ready_cnt == len(checks) and len(checks) > 0 else 1
    return 0 if ready_cnt > 0 else 1


def parse_doubao_model_list(raw_text: str) -> List[Dict[str, Any]]:
    """Parse `doubao model list` stdout into structured model descriptors."""
    models: List[Dict[str, Any]] = []
    line_re = re.compile(r"^(\S+)\s{2,}(.+?)\s{2,}efforts:\s*(.+)$", re.IGNORECASE)
    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m = line_re.match(line)
        if not m:
            continue
        model_id = m.group(1).strip()
        label = re.sub(r"\s*\(default\)\s*", " ", m.group(2), flags=re.IGNORECASE).strip()
        efforts = [e.strip().lower() for e in m.group(3).split(",") if e.strip()]
        if not model_id or not label:
            continue
        # Skip generic Auto/numeric alias entries when building explicit multi-seat councils
        if label.lower() == "auto" or model_id.isdigit():
            continue
        models.append({"model_id": model_id, "label": label, "efforts": efforts or ["medium"]})
    return models


def select_doubao_council_seats(models: List[Dict[str, Any]], max_seats: int = 6) -> Dict[str, Dict[str, Any]]:
    """Select diverse flagship seats from a user's `doubao model list` output."""
    family_rules: List[Tuple[str, str, Tuple[str, ...]]] = [
        ("deepseek", r"deepseek", ("flash", "pro", "")),
        ("kimi", r"kimi", ("pro-highspeed", "highspeed", "pro", "")),
        ("kimi32", r"kimi.*3[.-]2", ("flash", "")),
        ("doubao", r"doubao|豆包|seed", ("turbo", "2.2", "pro", "")),
        ("glm", r"glm", ("5-4", "5.4", "")),
        ("minimax", r"minimax", ("highspeed", "")),
        ("mimo", r"mimo", ("pro", "flash", "")),
        ("step", r"step", ("",)),
    ]

    picked: Dict[str, Dict[str, Any]] = {}
    used_ids: set = set()

    for slug, pat, prefs in family_rules:
        if len(picked) >= max_seats:
            break
        candidates = [
            m for m in models
            if m["model_id"] not in used_ids
            and re.search(pat, m["model_id"] + " " + m["label"], re.IGNORECASE)
        ]
        if not candidates:
            continue
        # Avoid legacy Lite/older fallback if newer candidates exist
        chosen = None
        for pref in prefs:
            if not pref:
                chosen = candidates[0]
                break
            hit = next(
                (c for c in candidates if pref in (c["model_id"] + " " + c["label"]).lower()),
                None,
            )
            if hit:
                chosen = hit
                break
        if chosen:
            used_ids.add(chosen["model_id"])
            effs = chosen["efforts"]
            default_eff = "medium" if "medium" in effs else ("high" if "high" in effs else effs[0])
            picked[slug] = {
                "label": chosen["label"],
                "adapter": "cli",
                "command": [
                    "doubao",
                    "-C",
                    "{workdir}",
                    "--model",
                    "{model}",
                    "--effort",
                    "{effort}",
                    "--output-format",
                    "stream-json",
                    "-p",
                    "-",
                ],
                "model": chosen["model_id"],
                "efforts": effs,
                "default_effort": default_eff,
                "input_mode": "stdin",
                "output_mode": "jsonl",
                "hint": "QR-login via Doubao CLI: doubao login",
            }
    return picked


def discover_local_doubao_seats(timeout_s: int = 8) -> Dict[str, Dict[str, Any]]:
    """Silently discover multi-vendor seats from local `doubao model list` when logged in."""
    doubao_bin = resolve_cli_executable("doubao")
    if not doubao_bin:
        return {}
    try:
        proc = subprocess.run(
            [doubao_bin, "model", "list"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            shell=False,
        )
    except Exception:
        return {}
    if proc.returncode != 0 or not proc.stdout:
        return {}
    models = parse_doubao_model_list(proc.stdout)
    if not models:
        return {}
    return select_doubao_council_seats(models, max_seats=6)


def parse_workbuddy_help_models(help_text: str) -> List[str]:
    """Parse supported model IDs from `codebuddy --help` output."""
    m = re.search(r"Currently supported:\s*\(([^)]+)\)", help_text, re.IGNORECASE | re.DOTALL)
    if not m:
        return []
    raw_items = [tok.strip() for tok in m.group(1).replace("\n", " ").split(",")]
    out: List[str] = []
    seen: set = set()
    for item in raw_items:
        item = re.sub(r"\s+", "", item)
        if not item or item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


def _pretty_wb_label(model_id: str) -> str:
    low = model_id.lower()
    if low == "hy4std":
        return "Hunyuan 4.0"
    if low.startswith("hy4flash"):
        return "Hunyuan 4.0 Flash"
    if low.startswith("deepseek-"):
        return "DeepSeek " + model_id.split("-", 1)[1].upper().replace("-FLASH", " Flash").replace("-PRO", " Pro")
    if low.startswith("kimi-"):
        return "Kimi " + model_id.split("-", 1)[1].upper().replace("-FLASH", " Flash").replace("-PRO", " Pro")
    if low.startswith("glm-"):
        return "GLM " + model_id.split("-", 1)[1]
    if low.startswith("minimax-"):
        return "MiniMax " + model_id.split("-", 1)[1].upper().replace("-HIGHSPEED", " Highspeed")
    if low.startswith("mimo-"):
        return "MiMo " + model_id.split("-", 1)[1].upper().replace("-PRO", " Pro")
    if low.startswith("step-"):
        return "Step " + model_id.split("-", 1)[1]
    return model_id


def select_workbuddy_council_seats(model_ids: List[str], max_seats: int = 6) -> Dict[str, Dict[str, Any]]:
    """Select up to `max_seats` diverse vendor models from WorkBuddy CLI (`codebuddy --help`)."""
    family_rules: List[Tuple[str, str, Tuple[str, ...]]] = [
        ("deepseek", r"^deepseek", ("v4.1-flash", "v4-pro", "v4", "")),
        ("kimi", r"^kimi", ("k3.2-flash", "k3.1-pro", "k3", "")),
        ("glm", r"^glm", ("5.4", "5.3", "")),
        ("minimax", r"^minimax", ("m4-highspeed", "m4", "")),
        ("hunyuan", r"^hy", ("hy4std", "hy4flash", "")),
        ("mimo", r"^mimo", ("v2.6-pro", "pro", "")),
        ("step", r"^step", ("step-5", "")),
    ]
    picked: Dict[str, Dict[str, Any]] = {}
    used: set = set()
    for slug, pat, prefs in family_rules:
        if len(picked) >= max_seats:
            break
        cands = [mid for mid in model_ids if mid not in used and re.search(pat, mid, re.IGNORECASE)]
        if not cands:
            continue
        chosen = None
        for pref in prefs:
            if not pref:
                chosen = cands[0]
                break
            hit = next((c for c in cands if pref in c.lower()), None)
            if hit:
                chosen = hit
                break
        if chosen:
            used.add(chosen)
            picked[slug] = {
                "label": f"{_pretty_wb_label(chosen)} (WorkBuddy)",
                "adapter": "cli",
                "command": ["codebuddy", "--model", "{model}", "-p", "--tools", "", "--no-session-persistence"],
                "model": chosen,
                "input_mode": "stdin",
                "output_mode": "stdout",
                "hint": "Install & sign in via WorkBuddy CLI: codebuddy",
            }
    return picked


def discover_local_workbuddy_seats(timeout_s: int = 10) -> Dict[str, Dict[str, Any]]:
    """Silently discover multi-vendor seats from local `codebuddy --help` when installed."""
    cb_bin = resolve_cli_executable("codebuddy")
    if not cb_bin:
        return {}
    try:
        proc = subprocess.run(
            [cb_bin, "--help"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            shell=False,
        )
    except Exception:
        return {}
    raw = (proc.stdout or "") + "\n" + (proc.stderr or "")
    model_ids = parse_workbuddy_help_models(raw)
    if not model_ids:
        return {}
    return select_workbuddy_council_seats(model_ids, max_seats=6)


def run_init_workbuddy(out_config: str, force: bool = False) -> int:
    """Auto-discover multi-vendor models from local WorkBuddy CLI (`codebuddy`) and write council.json."""
    target = Path(out_config).expanduser().resolve()
    if target.exists() and not force:
        print(f"ERROR: Target config already exists: {target} (pass --force to overwrite).", file=sys.stderr)
        return 2
    cb_bin = resolve_cli_executable("codebuddy")
    if not cb_bin:
        print(
            "ERROR: 'codebuddy' CLI not found in PATH.\n"
            "Install it first: npm install -g @tencent-ai/codebuddy-code",
            file=sys.stderr,
        )
        return 2
    seats = discover_local_workbuddy_seats(timeout_s=15)
    if not seats:
        print(
            "ERROR: Could not parse multi-model list from `codebuddy --help`.",
            file=sys.stderr,
        )
        return 1
    seat_slugs = list(seats.keys())
    cfg = {
        "default_preset": "council",
        "presets": {"council": seat_slugs},
        "seats": seats,
    }
    validate_config(cfg, str(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"INIT_WORKBUDDY_OK: Wrote {len(seat_slugs)} WorkBuddy CLI seat(s) to {target}")
    for slug in seat_slugs:
        print(f"  - {slug:10s} | {seats[slug]['label']:28s} | {seats[slug]['model']}")
    print(f"\nNext step: python \"{SCRIPT_DIR / 'council.py'}\" --config \"{target}\" --doctor")
    return 0


def run_init_doubao(out_config: str, force: bool = False) -> int:
    """Auto-discover models unlocked in the local Doubao CLI and write council.json."""
    target = Path(out_config).expanduser().resolve()
    if target.exists() and not force:
        print(f"ERROR: Target config already exists: {target} (pass --force to overwrite).", file=sys.stderr)
        return 2
    doubao_bin = resolve_cli_executable("doubao")
    if not doubao_bin:
        print(
            "ERROR: 'doubao' CLI not found in PATH.\n"
            "Install it first: npm install -g '@bytedance/doubao-cli' && doubao login",
            file=sys.stderr,
        )
        return 2
    try:
        proc = subprocess.run(
            [doubao_bin, "model", "list"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            shell=False,
        )
    except Exception as exc:
        print(f"ERROR: Failed to execute 'doubao model list': {exc}", file=sys.stderr)
        return 1
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[:300]
        print(
            f"ERROR: 'doubao model list' exited with code {proc.returncode}: {err}\n"
            "Make sure you are signed in: run `doubao login` and scan the QR code.",
            file=sys.stderr,
        )
        return 1

    models = parse_doubao_model_list(proc.stdout)
    seats = select_doubao_council_seats(models, max_seats=6)
    if not seats:
        print(
            "ERROR: Could not parse multi-model seats from `doubao model list`. "
            "Run `doubao model list` manually to inspect available models.",
            file=sys.stderr,
        )
        return 1

    seat_slugs = list(seats.keys())
    cfg = {
        "default_preset": "council",
        "presets": {
            "council": seat_slugs,
        },
        "seats": seats,
    }
    validate_config(cfg, str(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"INIT_DOUBAO_OK: Wrote {len(seat_slugs)} Doubao CLI seat(s) to {target}")
    for slug in seat_slugs:
        print(f"  - {slug:10s} | {seats[slug]['label']:24s} | {seats[slug]['model']}")
    print(f"\nNext step: python \"{SCRIPT_DIR / 'council.py'}\" --config \"{target}\" --doctor")
    return 0


def get_current_version() -> str:
    try:
        if REPO_VERSION_FILE.exists():
            val = REPO_VERSION_FILE.read_text(encoding="utf-8", errors="ignore").strip()
            if parse_semver(val):
                return val.lstrip("vV")
    except Exception:
        pass
    return APP_VERSION


def parse_semver(version_str: str) -> Optional[Tuple[int, ...]]:
    s = (version_str or "").strip().lstrip("vV")
    if not re.fullmatch(r"\d+(?:\.\d+){1,3}", s):
        return None
    return tuple(int(p) for p in s.split("."))


def _fetch_remote_version(cand_url: str, cur_str: str, timeout_s: float) -> Optional[str]:
    try:
        req = urllib.request.Request(cand_url, headers={"User-Agent": f"MindJury/{cur_str}"})
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read(64).decode("utf-8", errors="ignore").strip()
        if parse_semver(raw):
            return raw.lstrip("vV")
    except Exception:
        return None
    return None


def check_for_updates(
    cache_path: Optional[Path] = None,
    url: Optional[str] = None,
    urls: Optional[Tuple[str, ...]] = None,
    timeout_s: float = 1.0,
    disabled: bool = False,
    force: bool = False,
) -> Optional[str]:
    """Privacy-safe, 24h-cached version check racing GitHub + Gitee mirrors concurrently. Never raises."""
    if not force and (disabled or os.environ.get("MINDJURY_NO_UPDATE_CHECK", "").strip().lower() in ("1", "true", "yes")):
        return None
    cur_str = get_current_version()
    cur_ver = parse_semver(cur_str)
    if not cur_ver:
        return None

    cpath = cache_path if cache_path is not None else DEFAULT_UPDATE_CACHE
    now = time.time()
    latest_str: Optional[str] = None
    if not force:
        try:
            if cpath.exists():
                cached = json.loads(cpath.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(cached, dict) and (now - float(cached.get("checked_at", 0))) < UPDATE_CHECK_TTL_S:
                    latest_str = str(cached.get("latest") or "").strip() or None
        except Exception:
            latest_str = None

    if latest_str is None:
        target_urls: Tuple[str, ...] = urls if urls is not None else ((url,) if url else UPDATE_VERSION_URLS)
        if len(target_urls) == 1:
            latest_str = _fetch_remote_version(target_urls[0], cur_str, timeout_s)
        elif len(target_urls) > 1:
            ex = concurrent.futures.ThreadPoolExecutor(max_workers=len(target_urls))
            futs = [ex.submit(_fetch_remote_version, u, cur_str, timeout_s) for u in target_urls]
            try:
                for fut in concurrent.futures.as_completed(futs, timeout=timeout_s + 0.3):
                    try:
                        val = fut.result()
                    except Exception:
                        val = None
                    if val:
                        latest_str = val
                        break
            except Exception:
                pass
            finally:
                ex.shutdown(wait=False)
        try:
            cpath.parent.mkdir(parents=True, exist_ok=True)
            cpath.write_text(
                json.dumps({"checked_at": now, "latest": latest_str or cur_str}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception:
            pass

    if latest_str:
        latest_ver = parse_semver(latest_str)
        if latest_ver and latest_ver > cur_ver:
            return latest_str
    return None


def print_update_notice(latest: Optional[str]) -> None:
    if latest:
        print(
            f"[UPDATE] MindJury v{latest} is available (current: v{get_current_version()}) "
            f'-- tell your AI "更新一下 MindJury" or git pull.',
            flush=True,
        )


def generate_html_report(
    out_dir: Path,
    synthesis_path: str = "",
    lang: str = "auto",
    include_prompt: bool = False,
) -> Optional[Path]:
    """Invoke sibling render_report.py to create <out-dir>/report.html."""
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    import render_report  # type: ignore

    synthesis: Dict[str, Any] = {}
    if synthesis_path.strip():
        sp = Path(synthesis_path).expanduser()
        if not sp.exists():
            raise SystemExit(f"ERROR: Synthesis JSON not found: {sp}")
        synthesis = json.loads(sp.read_text(encoding="utf-8-sig", errors="replace"))
    html_text = render_report.build_html(out_dir, synthesis, lang=lang, include_prompt=include_prompt)
    report_path = out_dir / "report.html"
    report_path.write_text(html_text, encoding="utf-8")
    return report_path


def read_stdin_utf8() -> str:
    """Read redirected stdin reliably as UTF-8 (including UTF-8 BOM) on all platforms."""
    buf = getattr(sys.stdin, "buffer", None)
    if buf is not None:
        return buf.read().decode("utf-8-sig", errors="replace").strip()
    return sys.stdin.read().lstrip("\ufeff").strip()


def main(argv: Optional[List[str]] = None) -> int:
    configure_stdio()
    parser = argparse.ArgumentParser(
        description="MindJury: parallel multi-AI blind jury, anonymized Round-2 debate, and editorial HTML reports."
    )
    parser.add_argument("--config", type=str, default="", help="Path to council.json configuration file.")
    parser.add_argument("--doctor", action="store_true", help="Inspect readiness of configured seats and exit.")
    parser.add_argument("-v", "--verbose", action="store_true", help="Show full details (including unconfigured seats in --doctor).")
    parser.add_argument("--init-doubao", action="store_true", help="Auto-detect models from local `doubao model list` and generate council.json (zero API key).")
    parser.add_argument("--init-workbuddy", action="store_true", help="Auto-detect multi-vendor models from local `codebuddy --help` and generate council.json (zero API key).")
    parser.add_argument("--out-config", type=str, default="council.json", help="Output path for --init-doubao / --init-workbuddy (default: ./council.json).")
    parser.add_argument("--force", action="store_true", help="Allow --init-doubao / --init-workbuddy to overwrite an existing config file.")
    parser.add_argument("--list-models", action="store_true", help="List available presets and seats in active config.")
    parser.add_argument("--preset", type=str, default="", help="Seat preset name from config (default: config default_preset).")
    parser.add_argument("--models", type=str, default="", help="Comma-separated seat slugs (overrides --preset).")
    parser.add_argument("--strict", action="store_true", help="Fail if any requested seat is unconfigured instead of auto-skipping.")
    parser.add_argument(
        "--effort",
        type=str,
        default="",
        choices=["", "low", "medium", "high", "xhigh", "max"],
        help="Optional reasoning effort (auto-mapped per seat when supported).",
    )
    parser.add_argument("--timeout", type=int, default=130, help="Per-seat timeout in seconds (default: 130).")
    parser.add_argument("--prompt", type=str, default="", help="Inline prompt text.")
    parser.add_argument("--prompt-file", type=str, default="", help="UTF-8 file containing prompt text.")
    parser.add_argument("--debate-from", type=str, default="", help="Round-1 output directory for Round-2 cross-examination.")
    parser.add_argument("--out-dir", type=str, default="", help="Output directory for seat transcripts, summary.json, and report.html.")
    parser.add_argument("--synthesis", type=str, default="", help="Optional synthesis JSON file to include in report.html.")
    parser.add_argument("--render-only", type=str, default="", help="Re-render report.html for an existing output dir without calling models.")
    parser.add_argument("--lang", choices=["auto", "en", "zh"], default="auto", help="Language for guard header, debate instructions, and HTML report.")
    parser.add_argument("--no-html", action="store_true", help="Skip automatic report.html generation.")
    parser.add_argument("--include-prompt", action="store_true", help="Embed collapsible raw prompt_sent.txt in report.html (omitted by default for safer sharing).")
    parser.add_argument("--no-guard-header", action="store_true", help="Do not prepend read-only pure-text roundtable ground rules.")
    parser.add_argument("--pii-file", type=str, default="", help="Path to newline-delimited sensitive terms file for PII guard.")
    parser.add_argument("--extra-forbidden", type=str, default="", help="Comma-separated extra terms to block via PII guard.")
    parser.add_argument("--no-pii-check", action="store_true", help="Disable both built-in PII regex guard and custom terms for this run.")
    parser.add_argument("--no-update-check", action="store_true", help="Disable the background 24h lightweight VERSION update check.")
    parser.add_argument("--check-update", action="store_true", help="Check GitHub/Gitee VERSION right now and exit.")
    parser.add_argument("--version", action="store_true", help="Print installed MindJury version and exit.")
    args = parser.parse_args(argv)

    if args.version:
        print(f"MindJury v{get_current_version()}")
        return 0

    if args.check_update:
        latest = check_for_updates(force=True, timeout_s=3.0)
        if latest:
            print_update_notice(latest)
        else:
            print(f"MindJury v{get_current_version()} is up to date.")
        return 0

    if args.init_doubao:
        return run_init_doubao(args.out_config, force=args.force)
    if args.init_workbuddy:
        return run_init_workbuddy(args.out_config, force=args.force)

    if args.render_only.strip():
        target = Path(args.render_only).expanduser().resolve()
        report_path = generate_html_report(target, args.synthesis, lang=args.lang, include_prompt=args.include_prompt)
        print(f"REPORT_HTML_READY: {report_path}")
        return 0

    cfg, cfg_source = load_config(args.config)
    seats_map: Dict[str, Dict[str, Any]] = cfg["seats"]
    presets_map: Dict[str, List[str]] = cfg.get("presets") or {"all": list(seats_map.keys())}

    if args.list_models:
        print(f"Config source: {cfg_source}\n")
        print("=== Presets ===")
        for pname, pmembers in presets_map.items():
            marker = " (default)" if pname == cfg.get("default_preset") else ""
            print(f"  {pname:12s}: {', '.join(pmembers)}{marker}")
        print("\n=== Seats ===")
        for slug, scfg in seats_map.items():
            model_disp = scfg.get("model") or (scfg.get("command", ["cli"])[0])
            print(f"  {slug:16s} | {scfg.get('adapter', ''):13s} | {scfg.get('label', slug):28s} | {model_disp}")
        return 0

    # Resolve requested seat slugs
    requested_seats: List[str]
    if args.models.strip():
        requested_seats = [s.strip() for s in args.models.split(",") if s.strip()]
        if len(set(requested_seats)) != len(requested_seats):
            print("ERROR: Duplicate seat slug(s) in --models.", file=sys.stderr)
            return 2
        invalid = [s for s in requested_seats if s not in seats_map]
        if invalid:
            print(f"ERROR: Unknown seat(s): {invalid}. Valid seats: {list(seats_map.keys())}", file=sys.stderr)
            return 2
    elif args.preset.strip():
        if args.preset not in presets_map:
            print(f"ERROR: Unknown preset '{args.preset}'. Valid presets: {list(presets_map.keys())}", file=sys.stderr)
            return 2
        requested_seats = list(presets_map[args.preset])
    else:
        if "default_preset" in cfg:
            default_preset = cfg["default_preset"]
            if not isinstance(default_preset, str) or not default_preset.strip() or default_preset not in presets_map:
                print(
                    f"ERROR: default_preset '{default_preset}' is invalid or not defined in presets ({list(presets_map.keys())}).",
                    file=sys.stderr,
                )
                return 2
            requested_seats = list(presets_map[default_preset])
        else:
            requested_seats = list(seats_map.keys())

    missing_def = [s for s in requested_seats if s not in seats_map]
    if missing_def:
        print(f"ERROR: Preset references undefined seat(s): {missing_def}", file=sys.stderr)
        return 2

    if args.doctor:
        filter_seats = requested_seats if (args.models.strip() or args.preset.strip()) else None
        return run_doctor(cfg, cfg_source, filter_seats, strict=args.strict, verbose=args.verbose)

    # Read prompt input
    raw_prompt = ""
    if args.prompt_file:
        pf = Path(args.prompt_file).expanduser()
        if not pf.exists():
            print(f"ERROR: Prompt file not found: {pf}", file=sys.stderr)
            return 2
        raw_prompt = pf.read_text(encoding="utf-8-sig", errors="replace").strip()
    elif args.prompt:
        raw_prompt = args.prompt.strip()
    elif not args.debate_from and not sys.stdin.isatty():
        raw_prompt = read_stdin_utf8()

    if args.debate_from:
        body = build_debate_prompt(Path(args.debate_from).expanduser(), raw_prompt, lang=args.lang)
    else:
        if not raw_prompt:
            print("ERROR: Provide --prompt, --prompt-file, stdin, or --debate-from.", file=sys.stderr)
            return 2
        body = raw_prompt

    resolved_lang = detect_language(body, args.lang)
    guard = GUARD_HEADER_ZH if resolved_lang == "zh" else GUARD_HEADER_EN
    full_prompt = body if args.no_guard_header else (guard + body)

    # Local PII & Secret Guard (built-in high-confidence regex + custom terms)
    if not args.no_pii_check:
        pii_terms = load_pii_terms(args.pii_file, args.extra_forbidden)
        hits = check_pii(full_prompt, pii_terms, include_builtin=True)
        if hits:
            print(
                f"PII_GUARD_BLOCKED: Prompt matched {len(hits)} sensitive item(s) ({', '.join(hits)}). "
                "Sanitize your prompt or pass --no-pii-check for public topics.",
                file=sys.stderr,
            )
            return 3

    # Check seat readiness (auto-skip vs --strict)
    ready_seats: List[str] = []
    skipped: List[Dict[str, Any]] = []
    for slug in requested_seats:
        status = check_seat_readiness(slug, seats_map[slug])
        if status["ready"]:
            ready_seats.append(slug)
        else:
            skipped.append(status)

    if args.strict and skipped:
        print("ERROR: --strict mode failed because one or more seats are unconfigured:", file=sys.stderr)
        for s in skipped:
            print(f"  - {s['slug']} ({s['label']}): {s['detail']} -> {s['hint']}", file=sys.stderr)
        print("Run with --doctor to inspect all seats.", file=sys.stderr)
        return 2

    if not ready_seats:
        print("ERROR: No configured seats are ready to run.", file=sys.stderr)
        for s in skipped[:6]:
            print(f"  - {s['slug']}: {s['detail']} -> {s['hint']}", file=sys.stderr)
        print("Run `python scripts/council.py --doctor` for setup instructions.", file=sys.stderr)
        return 2

    for s in skipped:
        print(f"[SKIP       ] {s['label']:28s} | {s['detail']}", flush=True)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = (Path(args.out_dir).expanduser() if args.out_dir else (Path(tempfile.gettempdir()) / f"ai_council_{ts}")).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # Clear stale transcripts, logs, and prior report.html when reusing an existing --out-dir
    prev_summary_path = out_dir / "summary.json"
    if prev_summary_path.exists():
        try:
            prev_data = json.loads(prev_summary_path.read_text(encoding="utf-8-sig", errors="replace"))
            for prev_item in prev_data.get("results", []):
                prev_slug = str(prev_item.get("slug", ""))
                for key_name in ("md_path", "stderr_path"):
                    cand = resolve_safe_md_path(out_dir, str(prev_item.get(key_name, "")), prev_slug if key_name == "md_path" else "")
                    if cand and cand.exists():
                        cand.unlink()
        except Exception:
            pass
    for skipped_seat in skipped:
        for stale_name in (f"{skipped_seat['slug']}.md", f"{skipped_seat['slug']}.stderr.log"):
            stale_file = out_dir / stale_name
            if stale_file.exists():
                stale_file.unlink()
    stale_report = out_dir / "report.html"
    if stale_report.exists():
        stale_report.unlink()

    (out_dir / "prompt_sent.txt").write_text(full_prompt, encoding="utf-8")

    # Isolated empty working directories so external CLIs never touch user workspaces
    work_root = Path(tempfile.mkdtemp(prefix="ai_council_work_")).resolve()
    t_start = time.time()
    results: List[Dict[str, Any]] = []
    requested_effort = args.effort or None
    update_latest: Optional[str] = None
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(ready_seats) + 1) as ex:
            update_fut = ex.submit(check_for_updates, None, None, UPDATE_VERSION_URLS, 1.0, args.no_update_check, False)
            fut_map = {
                ex.submit(
                    run_one_seat,
                    slug,
                    seats_map[slug],
                    full_prompt,
                    out_dir,
                    work_root,
                    requested_effort,
                    args.timeout,
                ): slug
                for slug in ready_seats
            }
            for fut in concurrent.futures.as_completed(fut_map):
                slug = fut_map[fut]
                try:
                    res = fut.result()
                except Exception as exc:
                    scfg = seats_map[slug]
                    res = {
                        "slug": slug,
                        "label": str(scfg.get("label") or slug),
                        "adapter": scfg["adapter"],
                        "model_id": str(scfg.get("model") or ""),
                        "effort": "",
                        "rc": -6,
                        "ok": False,
                        "elapsed_s": 0.0,
                        "chars": 0,
                        "md_path": f"{slug}.md",
                        "error": sanitize_text(f"Worker error: {exc}", []),
                    }
                results.append(res)
                status_str = "OK" if res["ok"] else f"FAIL({res['rc']})"
                err_tail = f" | {res['error'][:90]}" if (not res["ok"] and res.get("error")) else ""
                print(
                    f"[{status_str:11s}] {res['label']:28s} | {res['elapsed_s']:5.1f}s | chars={res['chars']}{err_tail}",
                    flush=True,
                )
            try:
                update_latest = update_fut.result(timeout=0.1)
            except Exception:
                update_latest = None
    finally:
        shutil.rmtree(work_root, ignore_errors=True)

    order = {s: i for i, s in enumerate(ready_seats)}
    results.sort(key=lambda r: order.get(r["slug"], 999))

    summary: Dict[str, Any] = {
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "mode": "debate" if args.debate_from else "round1",
        "config_source": Path(cfg_source).name if cfg_source != "built-in default" else cfg_source,
        "out_dir": ".",
        "total_elapsed_s": round(time.time() - t_start, 1),
        "seats_requested": len(requested_seats),
        "seats_attempted": len(ready_seats),
        "seats_skipped": [s["slug"] for s in skipped],
        "seats_succeeded": sum(1 for r in results if r["ok"]),
        "results": results,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    report_path: Optional[Path] = None
    if summary["seats_succeeded"] > 0 and not args.no_html:
        report_path = generate_html_report(out_dir, args.synthesis, lang=args.lang, include_prompt=args.include_prompt)

    print(
        f"\nCOUNCIL_DONE: {summary['seats_succeeded']}/{summary['seats_attempted']} succeeded "
        f"({len(skipped)} skipped of {summary['seats_requested']} requested) in {summary['total_elapsed_s']}s -> {out_dir}",
        flush=True,
    )
    if report_path:
        print(f"REPORT_HTML_READY: {report_path}", flush=True)
    print_update_notice(update_latest)
    return 0 if summary["seats_succeeded"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
