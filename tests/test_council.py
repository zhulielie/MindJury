# -*- coding: utf-8 -*-
"""
Comprehensive local unit tests for MindJury (100% offline, stdlib only).
Tests all 3 adapters (openai-compat, anthropic, cli), --doctor, auto-skip vs --strict,
external PII guard, anonymized --debate-from, automatic HTML rendering, bilingual UI,
XSS escaping, error key redaction, and path-traversal protection.
"""
from __future__ import annotations

import http.server
import io
import json
import os
import socketserver
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import council  # noqa: E402
import render_report  # noqa: E402


class MockLLMHandler(http.server.BaseHTTPRequestHandler):
    """Local mock server simulating OpenAI-compatible and Anthropic endpoints."""

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def do_GET(self) -> None:  # noqa: N802
        self.server.received_gets.append(self.path)  # type: ignore[attr-defined]
        if self.path == "/VERSION_NEW":
            body = b"9.9.9\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/VERSION_OLD":
            body = b"1.0.0\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(length).decode("utf-8", errors="replace")
        payload = json.loads(raw_body) if raw_body else {}

        # Track headers & request payload on server for assertions
        self.server.received_requests.append(  # type: ignore[attr-defined]
            {
                "path": self.path,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "body": payload,
            }
        )

        # OpenAI-compatible chat completions
        if self.path == "/v1/chat/completions":
            model = payload.get("model", "")
            auth = self.headers.get("Authorization", "")
            if model == "fail-secret-echo":
                # Deliberately echo secret back in 401 error body to verify redaction
                err = json.dumps({"error": f"Invalid key received: {auth}"}).encode("utf-8")
                self.send_response(401)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err)))
                self.end_headers()
                self.wfile.write(err)
                return

            if model == "parts-model":
                resp_obj = {
                    "choices": [
                        {
                            "message": {
                                "content": [
                                    {"type": "text", "text": "Part one. "},
                                    {"type": "text", "text": "Part two from list content."},
                                ]
                            }
                        }
                    ]
                }
            else:
                effort = payload.get("reasoning_effort", "none")
                resp_obj = {
                    "choices": [
                        {
                            "message": {
                                "content": f"### Mock OpenAI ({model})\nEffort={effort}\nVerdict: Ship the staged fix."
                            }
                        }
                    ]
                }
            out = json.dumps(resp_obj).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return

        # Anthropic /v1/messages
        if self.path == "/v1/messages":
            api_key = self.headers.get("x-api-key", "")
            if payload.get("model") == "claude-fail":
                err = json.dumps({"error": f"Bad x-api-key {api_key}"}).encode("utf-8")
                self.send_response(403)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err)))
                self.end_headers()
                self.wfile.write(err)
                return

            resp_obj = {
                "id": "msg_mock_1",
                "type": "message",
                "content": [
                    {"type": "thinking", "thinking": "Internal reasoning hidden from final answer."},
                    {"type": "text", "text": "### Mock Anthropic\nVerdict: Add PITR backups first."},
                ],
            }
            out = json.dumps(resp_obj).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return

        self.send_response(404)
        self.end_headers()


class ReusableThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


MOCK_CLI_SCRIPT = r"""
import os
import sys
from pathlib import Path

mode = sys.argv[1]
if mode == "stdin_stdout":
    data = sys.stdin.read()
    # Confirm we run inside an isolated empty working directory
    cwd_files = [p.name for p in Path.cwd().iterdir()]
    print(f"### Mock CLI stdout\nModel={sys.argv[2]}\nLen={len(data)}\nCwdEmpty={len(cwd_files) == 0}")
elif mode == "file_to_file":
    in_path = Path(sys.argv[2])
    out_path = Path(sys.argv[3])
    txt = in_path.read_text(encoding="utf-8")
    out_path.write_text(f"### Mock CLI file\nReceived={len(txt)} chars\nSafeArg={sys.argv[4]}", encoding="utf-8")
elif mode == "sleep":
    import subprocess
    import time
    # Spawn a grandchild process holding inherited stdout/stderr pipes to test tree cleanup
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
    time.sleep(5)
"""


class CouncilTestSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ReusableThreadingServer(("127.0.0.1", 0), MockLLMHandler)
        cls.server.received_requests = []  # type: ignore[attr-defined]
        cls.server.received_gets = []  # type: ignore[attr-defined]
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

        cls.tmp_root = tempfile.TemporaryDirectory(prefix="council_test_")
        cls.tmp_path = Path(cls.tmp_root.name)
        cls.mock_cli = cls.tmp_path / "mock_cli.py"
        cls.mock_cli.write_text(MOCK_CLI_SCRIPT, encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp_root.cleanup()

    def setUp(self) -> None:
        self.server.received_requests.clear()  # type: ignore[attr-defined]
        self.server.received_gets.clear()  # type: ignore[attr-defined]
        council._CLI_AUTH_CACHE.clear()
        self._env_backup = os.environ.copy()
        os.environ["MINDJURY_NO_UPDATE_CHECK"] = "1"

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env_backup)

    def _run_cli(self, args: list[str]) -> tuple[int, str, str]:
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            rc = council.main(args)
        return rc, out_buf.getvalue(), err_buf.getvalue()

    def _write_config(self, cfg: dict, name: str = "cfg.json") -> Path:
        p = self.tmp_path / name
        p.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        return p

    def test_all_three_adapters_parallel_and_auto_html(self) -> None:
        os.environ["TEST_OPENAI_KEY"] = "sk-test-openai-secret-9999"
        os.environ["TEST_ANTHROPIC_KEY"] = "sk-ant-test-secret-8888"

        cfg = {
            "default_preset": "all",
            "presets": {
                "all": ["oai", "oai_parts", "local_ollama", "claude", "cli_stdin", "cli_file"]
            },
            "seats": {
                "oai": {
                    "label": "OpenAI Compat Seat",
                    "adapter": "openai-compat",
                    "base_url": f"{self.base_url}/v1",
                    "api_key_env": "TEST_OPENAI_KEY",
                    "model": "mock-gpt",
                    "efforts": ["low", "medium", "high"],
                    "default_effort": "medium",
                    "extra_headers": {"X-Custom-Seat": "council-test"},
                },
                "oai_parts": {
                    "label": "List Content Seat",
                    "adapter": "openai-compat",
                    "base_url": f"{self.base_url}/v1",
                    "api_key_env": "TEST_OPENAI_KEY",
                    "model": "parts-model",
                },
                "local_ollama": {
                    "label": "Local Keyless Seat",
                    "adapter": "openai-compat",
                    "base_url": f"{self.base_url}/v1",
                    "model": "llama-local",
                },
                "claude": {
                    "label": "Anthropic Seat",
                    "adapter": "anthropic",
                    "base_url": self.base_url,
                    "api_key_env": "TEST_ANTHROPIC_KEY",
                    "model": "claude-mock",
                    "max_tokens": 1024,
                },
                "cli_stdin": {
                    "label": "CLI Stdin Seat",
                    "adapter": "cli",
                    "command": [sys.executable, str(self.mock_cli), "stdin_stdout", "{model}"],
                    "model": "cli-m1",
                    "input_mode": "stdin",
                    "output_mode": "stdout",
                },
                "cli_file": {
                    "label": "CLI File Seat",
                    "adapter": "cli",
                    "command": [
                        sys.executable,
                        str(self.mock_cli),
                        "file_to_file",
                        "{prompt_file}",
                        "{output_file}",
                        "safe&echo_not_executed",
                    ],
                    "model": "cli-m2",
                    "input_mode": "file",
                    "output_mode": "file",
                },
            },
        }
        cfg_path = self._write_config(cfg, "all_adapters.json")
        out_dir = self.tmp_path / "run_all"

        rc, stdout, stderr = self._run_cli(
            [
                "--config",
                str(cfg_path),
                "--effort",
                "high",
                "--prompt",
                "Evaluate our database architecture.",
                "--out-dir",
                str(out_dir),
                "--no-pii-check",
            ]
        )
        self.assertEqual(rc, 0, f"stderr={stderr}\nstdout={stdout}")
        self.assertTrue((out_dir / "summary.json").exists())
        self.assertTrue((out_dir / "report.html").exists())

        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["seats_requested"], 6)
        self.assertEqual(summary["seats_succeeded"], 6)

        # Verify OpenAI reasoning_effort & extra_headers
        oai_txt = (out_dir / "oai.md").read_text(encoding="utf-8")
        self.assertIn("Effort=high", oai_txt)
        self.assertIn("Part two from list content.", (out_dir / "oai_parts.md").read_text(encoding="utf-8"))

        # Verify Anthropic strips thinking block and returns text block
        claude_txt = (out_dir / "claude.md").read_text(encoding="utf-8")
        self.assertIn("Add PITR backups first", claude_txt)
        self.assertNotIn("Internal reasoning hidden", claude_txt)

        # Verify CLI isolated cwd and shell=False literal metacharacter preservation
        cli_stdin_txt = (out_dir / "cli_stdin.md").read_text(encoding="utf-8")
        self.assertIn("CwdEmpty=True", cli_stdin_txt)
        cli_file_txt = (out_dir / "cli_file.md").read_text(encoding="utf-8")
        self.assertIn("SafeArg=safe&echo_not_executed", cli_file_txt)

        # Verify custom header arrived at server
        oai_reqs = [r for r in self.server.received_requests if r["body"].get("model") == "mock-gpt"]  # type: ignore[attr-defined]
        self.assertEqual(oai_reqs[0]["headers"].get("x-custom-seat"), "council-test")

    def test_doctor_and_autoskip_and_strict(self) -> None:
        os.environ["PRESENT_KEY"] = "sk-present-12345"
        os.environ.pop("MISSING_KEY", None)

        cfg = {
            "default_preset": "mix",
            "presets": {"mix": ["ready_http", "missing_env", "missing_cli", "dead_local"]},
            "seats": {
                "ready_http": {
                    "label": "Ready Seat",
                    "adapter": "openai-compat",
                    "base_url": f"{self.base_url}/v1",
                    "api_key_env": "PRESENT_KEY",
                    "model": "mock-gpt",
                },
                "missing_env": {
                    "label": "Missing Env Seat",
                    "adapter": "anthropic",
                    "base_url": self.base_url,
                    "api_key_env": "MISSING_KEY",
                    "model": "claude-mock",
                    "hint": "Export MISSING_KEY first",
                },
                "missing_cli": {
                    "label": "Missing Binary Seat",
                    "adapter": "cli",
                    "command": ["nonexistent_binary_xyz_9999", "-p"],
                    "model": "none",
                },
                "dead_local": {
                    "label": "Unreachable Local Seat",
                    "adapter": "openai-compat",
                    "base_url": "http://127.0.0.1:1/v1",
                    "model": "local-x",
                },
            },
        }
        cfg_path = self._write_config(cfg, "doctor_cfg.json")

        # Compact --doctor shows only READY seats cleanly without MISSING table spam
        rc_doc, out_doc, _ = self._run_cli(["--config", str(cfg_path), "--doctor"])
        self.assertEqual(rc_doc, 0)
        self.assertIn("READY", out_doc)
        self.assertNotIn("MISSING", out_doc)
        self.assertIn("Ready seats: 1/4", out_doc)

        # --doctor --verbose shows full READY + MISSING diagnostic rows
        rc_doc_v, out_doc_v, _ = self._run_cli(["--config", str(cfg_path), "--doctor", "--verbose"])
        self.assertEqual(rc_doc_v, 0)
        self.assertIn("READY", out_doc_v)
        self.assertIn("MISSING", out_doc_v)
        self.assertIn("Ready seats: 1/4", out_doc_v)

        # Default auto-skip runs the 1 ready seat and skips the 3 missing ones
        out_dir = self.tmp_path / "run_autoskip"
        rc_auto, out_auto, _ = self._run_cli(
            [
                "--config",
                str(cfg_path),
                "--prompt",
                "Test auto-skip",
                "--out-dir",
                str(out_dir),
                "--no-pii-check",
                "--no-html",
            ]
        )
        self.assertEqual(rc_auto, 0)
        self.assertIn("[SKIP", out_auto)
        self.assertFalse((out_dir / "report.html").exists())
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["seats_succeeded"], 1)
        self.assertEqual(len(summary["seats_skipped"]), 3)

        # --strict must fail with exit code 2
        rc_strict, _, err_strict = self._run_cli(
            [
                "--config",
                str(cfg_path),
                "--strict",
                "--prompt",
                "Strict mode test",
                "--no-pii-check",
            ]
        )
        self.assertEqual(rc_strict, 2)
        self.assertIn("--strict", err_strict)

        # Zero ready seats -> exit code 2 with --doctor hint
        os.environ.pop("PRESENT_KEY", None)
        rc_zero, _, err_zero = self._run_cli(
            ["--config", str(cfg_path), "--prompt", "No ready seats", "--no-pii-check"]
        )
        self.assertEqual(rc_zero, 2)
        self.assertIn("--doctor", err_zero)

    def test_error_secret_redaction(self) -> None:
        secret_oai = "sk-super-secret-token-ABC123456"
        secret_ant = "sk-ant-super-secret-XYZ987654"
        os.environ["SECRET_OAI"] = secret_oai
        os.environ["SECRET_ANT"] = secret_ant

        cfg = {
            "default_preset": "fail",
            "presets": {"fail": ["oai_err", "ant_err"]},
            "seats": {
                "oai_err": {
                    "label": "OAI Error",
                    "adapter": "openai-compat",
                    "base_url": f"{self.base_url}/v1",
                    "api_key_env": "SECRET_OAI",
                    "model": "fail-secret-echo",
                },
                "ant_err": {
                    "label": "ANT Error",
                    "adapter": "anthropic",
                    "base_url": self.base_url,
                    "api_key_env": "SECRET_ANT",
                    "model": "claude-fail",
                },
            },
        }
        cfg_path = self._write_config(cfg, "err_cfg.json")
        out_dir = self.tmp_path / "run_err"
        rc, stdout, stderr = self._run_cli(
            [
                "--config",
                str(cfg_path),
                "--prompt",
                "Trigger error redaction",
                "--out-dir",
                str(out_dir),
                "--no-pii-check",
            ]
        )
        self.assertEqual(rc, 1)
        combined = stdout + stderr + (out_dir / "summary.json").read_text(encoding="utf-8")
        combined += (out_dir / "oai_err.stderr.log").read_text(encoding="utf-8")
        combined += (out_dir / "ant_err.stderr.log").read_text(encoding="utf-8")
        self.assertNotIn(secret_oai, combined)
        self.assertNotIn(secret_ant, combined)
        self.assertIn("[REDACTED]", combined)

    def test_external_pii_guard(self) -> None:
        os.environ["PII_KEY"] = "sk-pii-test"
        pii_file = self.tmp_path / "my_pii.txt"
        pii_file.write_text("# comment line\nAcme Secret Corp\n555-0199\n", encoding="utf-8")

        cfg = {
            "default_preset": "one",
            "presets": {"one": ["s1"]},
            "seats": {
                "s1": {
                    "label": "Seat 1",
                    "adapter": "openai-compat",
                    "base_url": f"{self.base_url}/v1",
                    "api_key_env": "PII_KEY",
                    "model": "mock-gpt",
                }
            },
        }
        cfg_path = self._write_config(cfg, "pii_cfg.json")

        # Case-insensitive hit via --pii-file blocks dispatch (exit 3) and never prints raw secret
        rc, _, err = self._run_cli(
            [
                "--config",
                str(cfg_path),
                "--pii-file",
                str(pii_file),
                "--prompt",
                "Should acme secret corp acquire a competitor?",
            ]
        )
        self.assertEqual(rc, 3)
        self.assertIn("PII_GUARD_BLOCKED", err)
        self.assertNotIn("Acme Secret Corp", err)
        self.assertEqual(len(self.server.received_requests), 0)  # type: ignore[attr-defined]

        # Extra forbidden term hit
        rc2, _, err2 = self._run_cli(
            [
                "--config",
                str(cfg_path),
                "--extra-forbidden",
                "ProjectOrion",
                "--prompt",
                "Review ProjectOrion budget.",
            ]
        )
        self.assertEqual(rc2, 3)
        self.assertIn("PII_GUARD_BLOCKED", err2)

    def test_debate_from_anonymizes_peer_labels(self) -> None:
        os.environ["DEBATE_KEY"] = "sk-debate-key"
        r1_dir = self.tmp_path / "r1"
        r1_dir.mkdir(exist_ok=True)
        (r1_dir / "alpha.md").write_text("Alpha argues stay on SQLite.", encoding="utf-8")
        (r1_dir / "beta.md").write_text("Beta argues migrate to Postgres.", encoding="utf-8")
        (r1_dir / "summary.json").write_text(
            json.dumps(
                {
                    "results": [
                        {"slug": "alpha", "label": "UniqueBrandAlpha", "ok": True, "md_path": "alpha.md"},
                        {"slug": "beta", "label": "UniqueBrandBeta", "ok": True, "md_path": "beta.md"},
                    ]
                }
            ),
            encoding="utf-8",
        )

        cfg = {
            "default_preset": "one",
            "presets": {"one": ["debater"]},
            "seats": {
                "debater": {
                    "label": "Debater",
                    "adapter": "openai-compat",
                    "base_url": f"{self.base_url}/v1",
                    "api_key_env": "DEBATE_KEY",
                    "model": "mock-gpt",
                }
            },
        }
        cfg_path = self._write_config(cfg, "debate_cfg.json")
        r2_dir = self.tmp_path / "r2"

        rc, _, stderr = self._run_cli(
            [
                "--config",
                str(cfg_path),
                "--debate-from",
                str(r1_dir),
                "--prompt",
                "Focus on cash runway.",
                "--out-dir",
                str(r2_dir),
                "--no-pii-check",
            ]
        )
        self.assertEqual(rc, 0, stderr)
        sent = (r2_dir / "prompt_sent.txt").read_text(encoding="utf-8")
        self.assertIn("--- Seat 1 ---", sent)
        self.assertIn("--- Seat 2 ---", sent)
        self.assertNotIn("UniqueBrandAlpha", sent)
        self.assertNotIn("UniqueBrandBeta", sent)
        self.assertIn("Focus on cash runway.", sent)

        # Verify Round-2 2,500-char excerpt cap
        long_dir = self.tmp_path / "r1_long"
        long_dir.mkdir(exist_ok=True)
        (long_dir / "big.md").write_text("A" * 2500 + "SHOULD_BE_TRUNCATED", encoding="utf-8")
        debate_txt = council.build_debate_prompt(long_dir, "")
        self.assertIn("A" * 2500, debate_txt)
        self.assertNotIn("SHOULD_BE_TRUNCATED", debate_txt)

    def test_cli_timeout_handling(self) -> None:
        cfg = {
            "default_preset": "slow",
            "presets": {"slow": ["sleeper"]},
            "seats": {
                "sleeper": {
                    "label": "Slow CLI",
                    "adapter": "cli",
                    "command": [sys.executable, str(self.mock_cli), "sleep"],
                    "model": "slow",
                    "input_mode": "stdin",
                    "output_mode": "stdout",
                }
            },
        }
        cfg_path = self._write_config(cfg, "timeout_cfg.json")
        out_dir = self.tmp_path / "run_timeout"
        rc, _, _ = self._run_cli(
            [
                "--config",
                str(cfg_path),
                "--timeout",
                "1",
                "--prompt",
                "Timeout test",
                "--out-dir",
                str(out_dir),
                "--no-pii-check",
            ]
        )
        self.assertEqual(rc, 1)
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["results"][0]["rc"], -9)
        self.assertIn("timed out", summary["results"][0]["error"])

    def test_render_report_security_bilingual_and_demo(self) -> None:
        # 1. XSS escaping & path traversal protection
        sec_dir = self.tmp_path / "sec_report"
        sec_dir.mkdir(exist_ok=True)
        outside = self.tmp_path / "secret_outside.txt"
        outside.write_text("TOP_SECRET_OUTSIDE_FILE", encoding="utf-8")

        (sec_dir / "xss.md").write_text(
            "Hello <script>alert(1)</script> [bad](javascript:alert(2)) [good](https://example.com)",
            encoding="utf-8",
        )
        (sec_dir / "summary.json").write_text(
            json.dumps(
                {
                    "created_at": "2026-04-10T10:00:00",
                    "mode": "round1",
                    "total_elapsed_s": 2.5,
                    "seats_requested": 2,
                    "seats_succeeded": 2,
                    "results": [
                        {"slug": "xss", "label": "XSS <img src=x>", "ok": True, "elapsed_s": 1.1, "chars": 80, "md_path": "xss.md"},
                        {"slug": "trav", "label": "Traversal", "ok": True, "elapsed_s": 1.2, "chars": 20, "md_path": "../secret_outside.txt"},
                    ],
                }
            ),
            encoding="utf-8",
        )
        html_en = render_report.build_html(sec_dir, {"title": "Safe <script>Title</script>"}, lang="en")
        self.assertNotIn("<script>alert(1)</script>", html_en)
        self.assertNotIn('href="javascript:', html_en)
        self.assertIn("[bad](javascript:alert(2))", html_en)
        self.assertNotIn("TOP_SECRET_OUTSIDE_FILE", html_en)
        self.assertIn('lang="en"', html_en)
        self.assertIn('href="https://example.com"', html_en)

        # 2. Chinese auto-detection
        html_zh = render_report.build_html(sec_dir, {"title": "中文圆桌会诊测试标题"}, lang="auto")
        self.assertIn('lang="zh-CN"', html_zh)
        self.assertIn("MindJury · AI 陪审团纪要", html_zh)

        # 3. Demo directory renders cleanly
        demo_dir = REPO_ROOT / "examples" / "demo"
        demo_syn = json.loads((demo_dir / "synthesis.json").read_text(encoding="utf-8"))
        demo_html = render_report.build_html(demo_dir, demo_syn, lang="auto")
        self.assertIn('lang="en"', demo_html)
        self.assertIn("SQLite to PostgreSQL", demo_html)
        self.assertIn("GPT-5", demo_html)

    def test_python39_syntax_compatibility(self) -> None:
        import ast

        for py_file in sorted(REPO_ROOT.rglob("*.py")):
            src = py_file.read_text(encoding="utf-8")
            ast.parse(src, filename=str(py_file), feature_version=(3, 9))

    def test_markdown_preserves_decimals_and_parses_ordered_lists(self) -> None:
        md = "98.5% uptime\n\n3.5/10 rating\n\n1. First item\n2. Second item\n\n1、中文第一项\n2、中文第二项\n"
        rendered = render_report.md_to_html(md)
        self.assertIn("<p>98.5% uptime</p>", rendered)
        self.assertIn("<p>3.5/10 rating</p>", rendered)
        self.assertIn("<ol><li>First item</li><li>Second item</li></ol>", rendered)
        self.assertIn("<ol><li>中文第一项</li><li>中文第二项</li></ol>", rendered)

    def test_invalid_default_preset_malformed_port_and_duplicates_rejected(self) -> None:
        # Invalid default_preset must raise SystemExit instead of falling back to all seats
        bad_preset_cfg = self._write_config(
            {
                "default_preset": "typo_preset",
                "presets": {"only_one": ["s1"]},
                "seats": {
                    "s1": {"label": "S1", "adapter": "openai-compat", "base_url": f"{self.base_url}/v1", "model": "m1"},
                    "s2": {"label": "S2", "adapter": "openai-compat", "base_url": f"{self.base_url}/v1", "model": "m2"},
                },
            },
            "bad_default_preset.json",
        )
        with self.assertRaises(SystemExit):
            council.load_config(str(bad_preset_cfg))

        # Explicit null or empty string default_preset must also be rejected
        for bad_val, fname in ((None, "null_default_preset.json"), ("", "empty_default_preset.json")):
            bad_cfg = self._write_config(
                {
                    "default_preset": bad_val,
                    "presets": {"only_one": ["s1"]},
                    "seats": {
                        "s1": {"label": "S1", "adapter": "openai-compat", "base_url": f"{self.base_url}/v1", "model": "m1"},
                        "s2": {"label": "S2", "adapter": "openai-compat", "base_url": f"{self.base_url}/v1", "model": "m2"},
                    },
                },
                fname,
            )
            with self.assertRaises(SystemExit):
                council.load_config(str(bad_cfg))

        # Malformed port must raise SystemExit during validation
        bad_port_cfg = self._write_config(
            {
                "seats": {
                    "s1": {"label": "S1", "adapter": "openai-compat", "base_url": "http://127.0.0.1:notaport/v1", "model": "m1"}
                }
            },
            "bad_port.json",
        )
        with self.assertRaises(SystemExit):
            council.load_config(str(bad_port_cfg))

        # Duplicate slugs in --models rejected with exit code 2
        ok_cfg = self._write_config(
            {
                "default_preset": "one",
                "presets": {"one": ["s1"]},
                "seats": {
                    "s1": {"label": "S1", "adapter": "openai-compat", "base_url": f"{self.base_url}/v1", "model": "m1"}
                },
            },
            "dup_test.json",
        )
        rc, _, err = self._run_cli(["--config", str(ok_cfg), "--models", "s1,s1", "--prompt", "hi", "--no-pii-check"])
        self.assertEqual(rc, 2)
        self.assertIn("Duplicate", err)

    def test_reused_outdir_clears_stale_transcripts_and_relative_cli_output(self) -> None:
        os.environ["STALE_KEY"] = "sk-stale-test"
        cfg_ok = self._write_config(
            {
                "default_preset": "pair",
                "presets": {"pair": ["oai", "cli_file"]},
                "seats": {
                    "oai": {
                        "label": "OAI Seat",
                        "adapter": "openai-compat",
                        "base_url": f"{self.base_url}/v1",
                        "api_key_env": "STALE_KEY",
                        "model": "mock-gpt",
                    },
                    "cli_file": {
                        "label": "CLI File Relative",
                        "adapter": "cli",
                        "command": [
                            sys.executable,
                            str(self.mock_cli),
                            "file_to_file",
                            "{prompt_file}",
                            "{output_file}",
                            "ok_arg",
                        ],
                        "model": "cli-rel",
                        "input_mode": "file",
                        "output_mode": "file",
                    },
                },
            },
            "rel_ok.json",
        )
        # Run 1 using a relative --out-dir from a temp cwd
        orig_cwd = Path.cwd()
        try:
            os.chdir(self.tmp_path)
            rc1, _, err1 = self._run_cli(
                ["--config", str(cfg_ok), "--prompt", "First run", "--out-dir", "rel_out", "--no-pii-check"]
            )
            self.assertEqual(rc1, 0, err1)
            self.assertIn("SafeArg=ok_arg", (self.tmp_path / "rel_out" / "cli_file.md").read_text(encoding="utf-8"))
            self.assertIn("Ship the staged fix", (self.tmp_path / "rel_out" / "oai.md").read_text(encoding="utf-8"))

            # Run 2 in SAME directory where oai fails: stale run-1 text must NOT survive in .md or report.html
            cfg_fail = self._write_config(
                {
                    "default_preset": "pair",
                    "presets": {"pair": ["oai", "cli_file"]},
                    "seats": {
                        "oai": {
                            "label": "OAI Seat",
                            "adapter": "openai-compat",
                            "base_url": f"{self.base_url}/v1",
                            "api_key_env": "STALE_KEY",
                            "model": "fail-secret-echo",
                        },
                        "cli_file": {
                            "label": "CLI File Relative",
                            "adapter": "cli",
                            "command": [
                                sys.executable,
                                str(self.mock_cli),
                                "file_to_file",
                                "{prompt_file}",
                                "{output_file}",
                                "run2_arg",
                            ],
                            "model": "cli-rel",
                            "input_mode": "file",
                            "output_mode": "file",
                        },
                    },
                },
                "rel_fail.json",
            )
            rc2, _, _ = self._run_cli(
                ["--config", str(cfg_fail), "--prompt", "Second run", "--out-dir", "rel_out", "--no-pii-check"]
            )
            self.assertEqual(rc2, 0)
            self.assertEqual((self.tmp_path / "rel_out" / "oai.md").read_text(encoding="utf-8"), "")
            html_r2 = (self.tmp_path / "rel_out" / "report.html").read_text(encoding="utf-8")
            self.assertNotIn("Ship the staged fix", html_r2)
            self.assertIn("SafeArg=run2_arg", html_r2)

            # Run 3 in SAME directory with only cli_file (oai removed): stale oai.md, oai.stderr.log must be removed too
            self.assertTrue((self.tmp_path / "rel_out" / "oai.stderr.log").exists())
            rc3, _, err3 = self._run_cli(
                ["--config", str(cfg_ok), "--models", "cli_file", "--prompt", "Third run", "--out-dir", "rel_out", "--no-pii-check"]
            )
            self.assertEqual(rc3, 0, err3)
            self.assertFalse((self.tmp_path / "rel_out" / "oai.md").exists())
            self.assertFalse((self.tmp_path / "rel_out" / "oai.stderr.log").exists())

            # Run 4: skipped seat's stale files + stale report.html removed when all remaining seats fail
            (self.tmp_path / "rel_out" / "oai.md").write_text("STALE_SKIPPED_TEXT", encoding="utf-8")
            (self.tmp_path / "rel_out" / "oai.stderr.log").write_text("STALE_LOG", encoding="utf-8")
            os.environ.pop("STALE_KEY", None)
            rc4, _, _ = self._run_cli(
                ["--config", str(cfg_fail), "--prompt", "Fourth run", "--out-dir", "rel_out", "--no-pii-check"]
            )
            self.assertEqual(rc4, 0)
            self.assertFalse((self.tmp_path / "rel_out" / "oai.md").exists())
            self.assertFalse((self.tmp_path / "rel_out" / "oai.stderr.log").exists())

            # Run 5: when all seats fail, stale report.html from prior run must be deleted
            os.environ["STALE_KEY"] = "sk-stale-test"
            rc5, _, _ = self._run_cli(
                ["--config", str(cfg_fail), "--models", "oai", "--prompt", "Fifth run fail", "--out-dir", "rel_out", "--no-pii-check"]
            )
            self.assertEqual(rc5, 1)
            self.assertFalse((self.tmp_path / "rel_out" / "report.html").exists())
        finally:
            os.chdir(orig_cwd)

    def test_bom_json_partial_attendance_and_doctor_strict(self) -> None:
        os.environ["BOM_KEY"] = "sk-bom-test"
        os.environ.pop("BOM_MISSING", None)
        bom_cfg = self.tmp_path / "bom_config.json"
        cfg_obj = {
            "default_preset": "mix",
            "presets": {"mix": ["ok_seat", "skip_seat"]},
            "seats": {
                "ok_seat": {
                    "label": "OK Seat",
                    "adapter": "openai-compat",
                    "base_url": f"{self.base_url}/v1",
                    "api_key_env": "BOM_KEY",
                    "model": "mock-gpt",
                },
                "skip_seat": {
                    "label": "Skipped Seat",
                    "adapter": "anthropic",
                    "base_url": self.base_url,
                    "api_key_env": "BOM_MISSING",
                    "model": "claude-mock",
                },
            },
        }
        bom_cfg.write_text("\ufeff" + json.dumps(cfg_obj), encoding="utf-8")

        # --doctor --strict must fail (exit 1) when 1 of 2 seats is missing
        rc_ds, _, _ = self._run_cli(["--config", str(bom_cfg), "--doctor", "--strict"])
        self.assertEqual(rc_ds, 1)

        out_dir = self.tmp_path / "bom_out"
        rc, _, err = self._run_cli(
            ["--config", str(bom_cfg), "--prompt", "Partial attendance check", "--out-dir", str(out_dir), "--no-pii-check"]
        )
        self.assertEqual(rc, 0, err)
        summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["seats_requested"], 2)
        self.assertEqual(summary["seats_attempted"], 1)
        self.assertEqual(summary["seats_succeeded"], 1)
        self.assertEqual(summary["seats_skipped"], ["skip_seat"])
        report_html = (out_dir / "report.html").read_text(encoding="utf-8")
        self.assertIn("Seats 1/2 (1 skipped)", report_html)

    def test_doubao_and_workbuddy_builtin_examples_and_init_doubao(self) -> None:
        from unittest import mock

        with mock.patch("shutil.which", return_value=None):
            builtin = council.build_builtin_config()
        self.assertIn("doubao-cli", builtin["seats"])
        self.assertIn("workbuddy-cli", builtin["seats"])
        self.assertIn("doubao-cli", builtin["presets"]["cli"])
        self.assertIn("workbuddy-cli", builtin["presets"]["cli"])

        # Validate all shipped example configs parse cleanly
        for ex_name in (
            "council.openrouter.json",
            "council.cn-direct.json",
            "council.cli-and-ollama.json",
            "council.doubao-cli.json",
            "council.workbuddy-cli.json",
        ):
            ex_path = REPO_ROOT / "examples" / ex_name
            cfg, _ = council.load_config(str(ex_path))
            self.assertTrue(cfg["seats"], f"Empty seats in {ex_name}")

        # Verify parse_doubao_model_list + select_doubao_council_seats with synthetic output
        sample_out = "\n".join([
            "9  Auto  efforts: low, medium, high",
            "seed-demo-turbo  Doubao Turbo  efforts: low, medium, high",
            "vendor-deepseek-flash  DeepSeek Flash  (default)  efforts: low, medium, high, max",
            "vendor-kimi-pro-highspeed  Kimi Pro Highspeed  efforts: low, medium, high",
            "vendor-kimi-3-2-flash  Kimi 3.2 Flash  efforts: low, high, max",
            "vendor-glm-5-4  GLM 5.4  efforts: low, high, max",
            "vendor-minimax-highspeed  MiniMax Highspeed  efforts: low, medium, high",
        ])
        parsed = council.parse_doubao_model_list(sample_out)
        self.assertEqual(len(parsed), 6)
        picked = council.select_doubao_council_seats(parsed, max_seats=6)
        self.assertEqual(set(picked.keys()), {"deepseek", "kimi", "kimi32", "doubao", "glm", "minimax"})
        self.assertEqual(picked["glm"]["default_effort"], "high")
        self.assertEqual(picked["kimi32"]["default_effort"], "high")
        self.assertEqual(picked["deepseek"]["output_mode"], "jsonl")

        # Verify run_init_doubao writes valid config and protects against accidental overwrite
        out_cfg = self.tmp_path / "generated_council.json"
        fake_proc = mock.Mock(returncode=0, stdout=sample_out, stderr="")
        with mock.patch("shutil.which", return_value="/usr/local/bin/doubao"), mock.patch(
            "subprocess.run", return_value=fake_proc
        ):
            rc = council.run_init_doubao(str(out_cfg), force=False)
            self.assertEqual(rc, 0)
            self.assertTrue(out_cfg.exists())
            loaded, _ = council.load_config(str(out_cfg))
            self.assertNotIn("workbuddy", loaded["seats"])
            self.assertEqual(len(loaded["presets"]["council"]), 6)

            # Second call without --force must fail cleanly (exit 2)
            rc_dup = council.run_init_doubao(str(out_cfg), force=False)
            self.assertEqual(rc_dup, 2)

            # With --force succeeds
            rc_force = council.run_init_doubao(str(out_cfg), force=True)
            self.assertEqual(rc_force, 0)

            # Verify zero-config build_builtin_config auto-expands Doubao multi-vendor seats
            os.environ.pop("OPENROUTER_API_KEY", None)
            with mock.patch("shutil.which", side_effect=lambda b: "/usr/local/bin/doubao" if b == "doubao" else None):
                auto_cfg = council.build_builtin_config()
            self.assertEqual(auto_cfg["default_preset"], "doubao")
            self.assertIn("doubao-deepseek", auto_cfg["seats"])
            self.assertIn("doubao-kimi", auto_cfg["seats"])
            self.assertIn("doubao-main", auto_cfg["seats"])
            self.assertIn("doubao-deepseek", auto_cfg["presets"]["doubao"])
            self.assertNotIn("doubao-cli", auto_cfg["presets"]["doubao"])

        # Verify WorkBuddy CLI (`codebuddy --help`) multi-model parsing, --init-workbuddy, and zero hardcoded codex -m o3
        wb_help = (
            "  --model <model>  Model for the current session. Currently supported: "
            "(hy4std, hy4flash, minimax-m4-highspeed, deepseek-v4.1-flash, kimi-k3.2-flash, glm-5.4, mimo-v2.6-pro, step-5)\n"
        )
        wb_ids = council.parse_workbuddy_help_models(wb_help)
        self.assertIn("deepseek-v4.1-flash", wb_ids)
        self.assertIn("hy4std", wb_ids)
        wb_seats = council.select_workbuddy_council_seats(wb_ids, max_seats=6)
        self.assertEqual(set(wb_seats.keys()), {"deepseek", "kimi", "glm", "minimax", "hunyuan", "mimo"})
        self.assertIn("--no-session-persistence", wb_seats["deepseek"]["command"])

        wb_cfg_path = self.tmp_path / "wb_council.json"
        fake_wb_proc = mock.Mock(returncode=0, stdout=wb_help, stderr="")
        with mock.patch("shutil.which", side_effect=lambda b: "/usr/local/bin/codebuddy" if b == "codebuddy" else None), mock.patch(
            "subprocess.run", return_value=fake_wb_proc
        ):
            rc_wb = council.run_init_workbuddy(str(wb_cfg_path), force=False)
            self.assertEqual(rc_wb, 0)
            self.assertTrue(wb_cfg_path.exists())
            auto_wb_cfg = council.build_builtin_config()
            self.assertEqual(auto_wb_cfg["default_preset"], "workbuddy")
            self.assertIn("wb-deepseek", auto_wb_cfg["presets"]["workbuddy"])
            self.assertIn("wb-hunyuan", auto_wb_cfg["presets"]["workbuddy"])
            self.assertNotIn("-m", auto_wb_cfg["seats"]["codex-cli"]["command"])

    def test_update_check_semver_cache_and_opt_out(self) -> None:
        os.environ.pop("MINDJURY_NO_UPDATE_CHECK", None)
        cache_file = self.tmp_path / "upd_cache.json"

        # 1. Newer remote VERSION triggers update notice & caches result
        latest = council.check_for_updates(cache_path=cache_file, url=f"{self.base_url}/VERSION_NEW", timeout_s=2.0)
        self.assertEqual(latest, "9.9.9")
        self.assertEqual(len(self.server.received_gets), 1)  # type: ignore[attr-defined]

        # 2. Second call within 24h reads cache with ZERO extra HTTP requests
        latest2 = council.check_for_updates(cache_path=cache_file, url=f"{self.base_url}/VERSION_NEW", timeout_s=2.0)
        self.assertEqual(latest2, "9.9.9")
        self.assertEqual(len(self.server.received_gets), 1)  # type: ignore[attr-defined]

        # 3. Fallback mirror works when primary URL returns 404
        cache_fb = self.tmp_path / "upd_cache_fb.json"
        latest_fb = council.check_for_updates(
            cache_path=cache_fb,
            urls=(f"{self.base_url}/MISSING_PRIMARY", f"{self.base_url}/VERSION_NEW"),
            timeout_s=2.0,
        )
        self.assertEqual(latest_fb, "9.9.9")

        # 4. Older/same version stays silent
        cache_old = self.tmp_path / "upd_cache_old.json"
        self.assertIsNone(council.check_for_updates(cache_path=cache_old, url=f"{self.base_url}/VERSION_OLD", timeout_s=2.0))

        # 4. Disabled flag or env var skips check completely
        self.assertIsNone(council.check_for_updates(cache_path=self.tmp_path / "u3.json", url=f"{self.base_url}/VERSION_NEW", disabled=True))
        os.environ["MINDJURY_NO_UPDATE_CHECK"] = "1"
        self.assertIsNone(council.check_for_updates(cache_path=self.tmp_path / "u4.json", url=f"{self.base_url}/VERSION_NEW"))

        # 5. --version flag returns 0 cleanly
        rc_v, out_v, _ = self._run_cli(["--version"])
        self.assertEqual(rc_v, 0)
        self.assertIn("MindJury v1.2.1", out_v)

    def test_builtin_pii_guard_blocks_mobile_id_email_and_keys_by_default(self) -> None:
        os.environ["PII_BUILTIN_KEY"] = "sk-builtin-key-test"
        cfg = {
            "default_preset": "one",
            "presets": {"one": ["s1"]},
            "seats": {
                "s1": {
                    "label": "Seat 1",
                    "adapter": "openai-compat",
                    "base_url": f"{self.base_url}/v1",
                    "api_key_env": "PII_BUILTIN_KEY",
                    "model": "mock-gpt",
                }
            },
        }
        cfg_path = self._write_config(cfg, "pii_builtin_cfg.json")

        # Every high-confidence secret/PII sample must be blocked out of the box with ZERO pii_terms.txt
        samples = [
            ("CN_MOBILE", "Call customer at 13812345678 tomorrow", "13812345678"),
            ("CN_ID_CARD", "Resident ID 32040219900101123X submitted", "32040219900101123X"),
            ("EMAIL", "Reply to founder.private@example.com ASAP", "founder.private@example.com"),
            ("API_KEY_SK", "My key is sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ123456", "ABCDEFGHIJKLMNOPQRSTUVWXYZ123456"),
            ("AWS_ACCESS_KEY", "AWS AKIAIOSFODNN7EXAMPLE leaked", "AKIAIOSFODNN7EXAMPLE"),
            ("GITHUB_TOKEN", "Token ghp_1234567890abcdefghij1234567890abcd", "1234567890abcdefghij"),
            ("GOOGLE_API_KEY", "Key AIzaSyDaGmWKa4JsXZ-HjGw7ISLn_3namBGewQe", "AIzaSyDaGmWKa4JsXZ"),
            ("PRIVATE_KEY", "-----BEGIN RSA PRIVATE KEY-----\nMIIE...", "-----BEGIN RSA PRIVATE KEY-----"),
        ]
        for expected_tag, prompt_txt, raw_secret in samples:
            rc, _, err = self._run_cli(["--config", str(cfg_path), "--prompt", prompt_txt])
            self.assertEqual(rc, 3, f"Expected exit 3 for {expected_tag}, got rc={rc} err={err}")
            self.assertIn("PII_GUARD_BLOCKED", err)
            self.assertIn(expected_tag, err)
            self.assertNotIn(raw_secret, err)
        self.assertEqual(len(self.server.received_requests), 0)  # type: ignore[attr-defined]

        # Normal numeric prompt passes without false positives and sends MindJury/1.2.1 User-Agent
        out_dir = self.tmp_path / "pii_clean_run"
        rc_ok, _, err_ok = self._run_cli(
            [
                "--config",
                str(cfg_path),
                "--prompt",
                "Should a 3-person team at 5000 DAU migrate in 2026?",
                "--out-dir",
                str(out_dir),
            ]
        )
        self.assertEqual(rc_ok, 0, err_ok)
        self.assertEqual(self.server.received_requests[0]["headers"].get("user-agent"), "MindJury/1.2.1")  # type: ignore[attr-defined]

    def test_debate_from_includes_original_question_shuffles_and_rechecks_pii(self) -> None:
        os.environ["DEBATE2_KEY"] = "sk-debate2-key"
        r1_dir = self.tmp_path / "r1_with_orig"
        r1_dir.mkdir(exist_ok=True)
        (r1_dir / "prompt_sent.txt").write_text(
            council.GUARD_HEADER_EN + "Should we price our B2B tool at $49/mo or $199/mo?",
            encoding="utf-8",
        )
        (r1_dir / "a.md").write_text("Option A: start at $49/mo.", encoding="utf-8")
        (r1_dir / "b.md").write_text("Option B: anchor at $199/mo.", encoding="utf-8")
        (r1_dir / "summary.json").write_text(
            json.dumps(
                {
                    "results": [
                        {"slug": "a", "label": "BrandA", "ok": True, "md_path": "a.md"},
                        {"slug": "b", "label": "BrandB", "ok": True, "md_path": "b.md"},
                    ]
                }
            ),
            encoding="utf-8",
        )

        # Original question preserved, guard header stripped
        debate_txt = council.build_debate_prompt(r1_dir, "Focus on churn.", shuffle_seats=False)
        self.assertIn("[Original Round-1 Question]", debate_txt)
        self.assertIn("price our B2B tool at $49/mo or $199/mo?", debate_txt)
        self.assertNotIn("[Roundtable Ground Rules]", debate_txt)

        # Round-2 PII guard blocks if Round-1 prompt_sent.txt contains a mobile number
        r1_pii = self.tmp_path / "r1_pii"
        r1_pii.mkdir(exist_ok=True)
        (r1_pii / "prompt_sent.txt").write_text("Contact 13900001111 for deal terms.", encoding="utf-8")
        (r1_pii / "a.md").write_text("Looks risky.", encoding="utf-8")
        cfg = {
            "default_preset": "one",
            "presets": {"one": ["s1"]},
            "seats": {
                "s1": {
                    "label": "S1",
                    "adapter": "openai-compat",
                    "base_url": f"{self.base_url}/v1",
                    "api_key_env": "DEBATE2_KEY",
                    "model": "mock-gpt",
                }
            },
        }
        cfg_path = self._write_config(cfg, "debate2_cfg.json")
        rc_blk, _, err_blk = self._run_cli(["--config", str(cfg_path), "--debate-from", str(r1_pii)])
        self.assertEqual(rc_blk, 3)
        self.assertIn("CN_MOBILE", err_blk)

    def test_html_report_omits_prompt_by_default_and_supports_include_prompt(self) -> None:
        r_dir = self.tmp_path / "prompt_privacy_report"
        r_dir.mkdir(exist_ok=True)
        secret_brief = "INTERNAL_CONFIDENTIAL_BRIEF_MARKER_9988"
        (r_dir / "prompt_sent.txt").write_text(secret_brief, encoding="utf-8")
        (r_dir / "s1.md").write_text("### Seat 1\nVerdict: Keep it simple.", encoding="utf-8")
        (r_dir / "summary.json").write_text(
            json.dumps(
                {
                    "created_at": "2026-04-10T10:00:00",
                    "mode": "round1",
                    "total_elapsed_s": 1.0,
                    "seats_requested": 1,
                    "seats_succeeded": 1,
                    "results": [{"slug": "s1", "label": "S1", "ok": True, "elapsed_s": 1.0, "chars": 30, "md_path": "s1.md"}],
                }
            ),
            encoding="utf-8",
        )
        # Default build_html omits raw prompt_sent.txt
        html_default = render_report.build_html(r_dir, {"title": "Privacy Check"}, lang="en")
        self.assertNotIn(secret_brief, html_default)

        # Opt-in include_prompt=True embeds it
        html_with = render_report.build_html(r_dir, {"title": "Privacy Check"}, lang="en", include_prompt=True)
        self.assertIn(secret_brief, html_with)

    def test_cli_auth_probe_blocks_unauthenticated_and_windows_cmd_stub(self) -> None:
        from unittest import mock

        # 1. Logged-out doubao CLI must NOT falsely show READY
        doubao_seat = {
            "label": "Doubao CLI",
            "adapter": "cli",
            "command": ["doubao", "-p", "-"],
            "input_mode": "stdin",
            "output_mode": "jsonl",
        }
        logged_out_proc = mock.Mock(returncode=1, stdout="未登录，请运行 doubao login", stderr="")
        with mock.patch("scripts.council.resolve_cli_executable" if "scripts.council" in sys.modules else "council.resolve_cli_executable", return_value="/usr/bin/doubao"), mock.patch(
            "subprocess.run", return_value=logged_out_proc
        ):
            st = council.check_seat_readiness("doubao-cli", doubao_seat)
        self.assertFalse(st["ready"])
        self.assertIn("not logged in", st["detail"])

        # 2. Real Windows .cmd wrapper stub (with decoy extensionless POSIX shim + empty "" arg + UTF-8 stdin)
        if os.name == "nt":
            stub_dir = self.tmp_path / "win_cmd_stub"
            stub_dir.mkdir(exist_ok=True)
            # Extensionless shim (what npm drops alongside .cmd)
            shim = stub_dir / "fakecli"
            shim.write_text("#!/bin/sh\necho wrong\n", encoding="utf-8")
            # Real Windows .cmd wrapper forwarding stdin + args to python
            cmd_stub = stub_dir / "fakecli.cmd"
            py_exe = sys.executable
            cmd_stub.write_text(
                f'@echo off\r\n"{py_exe}" -c "import sys; data=sys.stdin.read(); print(\'CMD_OK:\' + str(len(sys.argv)-1) + \':\' + repr(sys.argv[1:]) + \':\' + data.strip())" %*\r\n',
                encoding="utf-8",
            )
            resolved = council.resolve_cli_executable(str(shim))
            self.assertIsNotNone(resolved)
            self.assertTrue(str(resolved).lower().endswith(".cmd"))

            cfg = {
                "default_preset": "one",
                "presets": {"one": ["win_cmd"]},
                "seats": {
                    "win_cmd": {
                        "label": "Win CMD Stub",
                        "adapter": "cli",
                        "command": [str(shim), "-p", "--tools", "", "--no-session-persistence"],
                        "input_mode": "stdin",
                        "output_mode": "stdout",
                    }
                },
            }
            cfg_path = self._write_config(cfg, "win_cmd_cfg.json")
            out_dir = self.tmp_path / "run_win_cmd"
            rc, _, err = self._run_cli(
                [
                    "--config",
                    str(cfg_path),
                    "--prompt",
                    "Windows CMD test 正常中文",
                    "--out-dir",
                    str(out_dir),
                    "--no-guard-header",
                    "--no-html",
                ]
            )
            self.assertEqual(rc, 0, err)
            out_md = (out_dir / "win_cmd.md").read_text(encoding="utf-8")
            self.assertIn("CMD_OK:", out_md)
            self.assertIn("--no-session-persistence", out_md)
            self.assertIn("Windows CMD test", out_md)

    def test_doctor_makes_zero_update_network_calls(self) -> None:
        os.environ.pop("MINDJURY_NO_UPDATE_CHECK", None)
        os.environ["DOC_KEY"] = "sk-doc-key"
        cfg = {
            "default_preset": "one",
            "presets": {"one": ["s1"]},
            "seats": {
                "s1": {
                    "label": "S1",
                    "adapter": "openai-compat",
                    "base_url": f"{self.base_url}/v1",
                    "api_key_env": "DOC_KEY",
                    "model": "mock-gpt",
                }
            },
        }
        cfg_path = self._write_config(cfg, "doc_offline_cfg.json")
        orig_urls = council.UPDATE_VERSION_URLS
        try:
            council.UPDATE_VERSION_URLS = (f"{self.base_url}/VERSION_NEW",)
            rc, out, _ = self._run_cli(["--config", str(cfg_path), "--doctor"])
            self.assertEqual(rc, 0)
            self.assertIn("READY", out)
            self.assertEqual(len(self.server.received_gets), 0)  # type: ignore[attr-defined]
        finally:
            council.UPDATE_VERSION_URLS = orig_urls


if __name__ == "__main__":
    unittest.main()
