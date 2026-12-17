"""Tests for the Tokoflux server (stdlib unittest, no external dependencies)."""
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock
from functools import partial
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen

import server


class ParseSelectionTests(unittest.TestCase):
    def test_default_repeats(self):
        selection = server.parse_selection({"models": ["m1"], "mode": "warm"})
        self.assertEqual(selection["repeats"], 3)
        self.assertEqual(selection["context"], server.CONTEXT)
        self.assertEqual(selection["models"], ["m1"])
        self.assertEqual(selection["mode"], "warm")

    def test_accepts_repeats_bounds(self):
        self.assertEqual(
            server.parse_selection({"models": ["m1"], "mode": "warm", "repeats": 1})["repeats"], 1)
        self.assertEqual(
            server.parse_selection({"models": ["m1"], "mode": "warm", "repeats": 5})["repeats"], 5)

    def test_backwards_compatible_without_repeats(self):
        selection = server.parse_selection(
            {"models": ["a", "b"], "mode": "cold", "context": 4096})
        self.assertEqual(selection["repeats"], 3)
        self.assertEqual(selection["context"], 4096)
        self.assertEqual(selection["models"], ["a", "b"])

    def test_rejects_invalid_repeats(self):
        for bad in (0, 6, 1.5, "3", True, False, None):
            with self.assertRaises(ValueError):
                server.parse_selection({"models": ["m1"], "mode": "warm", "repeats": bad})

    def test_rejects_invalid_fields(self):
        cases = [
            {"models": [], "mode": "warm"},
            {"models": ["a", "b", "c"], "mode": "warm"},
            {"models": ["a", "a"], "mode": "warm"},
            {"models": [1], "mode": "warm"},
            {"models": [""], "mode": "warm"},
            {"models": ["a"], "mode": "hot"},
            {"models": ["a"], "mode": "warm", "context": 1000},
        ]
        for data in cases:
            with self.assertRaises(ValueError):
                server.parse_selection(data)

    def test_default_repeats_tracks_constant(self):
        # The default repeats come from DEFAULT_REPEATS, not an inline literal,
        # so changing the constant changes the default (issue #71).
        with mock.patch.object(server, "DEFAULT_REPEATS", 2):
            self.assertEqual(
                server.parse_selection({"models": ["m1"], "mode": "warm"})["repeats"], 2)

    def test_repeats_bounds_track_constants(self):
        # The accepted range comes from MIN_REPEATS/MAX_REPEATS, not literals.
        with mock.patch.object(server, "MAX_REPEATS", 7):
            self.assertEqual(
                server.parse_selection({"models": ["m1"], "mode": "warm", "repeats": 7})["repeats"], 7)
        with mock.patch.object(server, "MIN_REPEATS", 2):
            with self.assertRaises(ValueError):
                server.parse_selection({"models": ["m1"], "mode": "warm", "repeats": 1})


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self._save = server.save
        self._ollama_json = server.ollama_json
        self._upstream = server.upstream
        self._sandbox = server.run_tests_sandboxed
        server.JOB.update(status="idle", model=None, error=None)
        self.saved = []
        self.sandbox_calls = []
        self.final_packet = {
            "done": True,
            "done_reason": "stop",
            "load_duration": 500_000_000,
            "prompt_eval_count": 120,
            "prompt_eval_duration": 300_000_000,
            "eval_count": 300,
            "eval_duration": 6_000_000_000,
            "prompt_eval_cached_count": 0,
        }

    def tearDown(self):
        server.save = self._save
        server.ollama_json = self._ollama_json
        server.upstream = self._upstream
        server.run_tests_sandboxed = self._sandbox
        server.JOB.update(status="idle", model=None, error=None)

    def _patch(self):
        final = self.final_packet
        server.save = lambda run, session, position: self.saved.append((run, session, position))
        server.run_tests_sandboxed = lambda code, timeout=server.SANDBOX_TIMEOUT: (
            self.sandbox_calls.append(code) or {"correct": True, "passed": 4, "total": 4, "quality_error": None})

        def fake_ollama_json(path, data=None, timeout=5):
            if path == "/api/ps":
                return {"models": [
                    {"name": "m1", "size": 100, "size_vram": 100, "context_length": 8192},
                    {"name": "m2", "size": 100, "size_vram": 100, "context_length": 8192},
                ]}
            return {}

        class Response:
            def __enter__(self):
                return iter([json.dumps({"response": "x"}).encode(),
                             json.dumps(final).encode()])
            def __exit__(self, *exc):
                return False

        server.ollama_json = fake_ollama_json
        server.upstream = lambda path, data=None, timeout=5: Response()

    def test_repeats_per_model(self):
        self._patch()
        server.benchmark(["m1", "m2"], "warm", "session-1", 8192, repeats=3)
        self.assertEqual(len(self.saved), 6)
        self.assertEqual([run["model"] for run, _, _ in self.saved],
                         ["m1", "m1", "m1", "m2", "m2", "m2"])
        self.assertEqual([position for _, _, position in self.saved], [0, 1, 2, 3, 4, 5])
        self.assertEqual({session for _, session, _ in self.saved}, {"session-1"})

    def test_position_not_reset_between_models(self):
        self._patch()
        server.benchmark(["m1", "m2"], "warm", "session-4", 8192, repeats=2)
        self.assertEqual([p for _, _, p in self.saved], [0, 1, 2, 3])

    def test_single_run_default(self):
        self._patch()
        server.benchmark(["m1"], "warm", "session-2", 8192)
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.saved[0][2], 0)

    def test_each_run_keeps_own_metrics_no_aggregation(self):
        self._patch()
        server.benchmark(["m1", "m2"], "warm", "session-3", 8192, repeats=2)
        self.assertEqual(len(self.saved), 4)
        for run, _, _ in self.saved:
            self.assertIsNotNone(run["decode"])
            self.assertIn("date", run)
            self.assertIn("first", run)
            self.assertIn("total", run)
            for key in ("median", "min", "max", "spread", "repeats", "mean"):
                self.assertNotIn(key, run)
        self.assertEqual(server.JOB["status"], "complete")

    def _run_capturing_preload(self, mode):
        """Run one benchmark and return the preload/unload /api/generate call."""
        final = self.final_packet
        self.generate_calls = []
        server.save = lambda run, session, position: self.saved.append((run, session, position))
        server.run_tests_sandboxed = lambda code, timeout=server.SANDBOX_TIMEOUT: (
            self.sandbox_calls.append(code) or {"correct": True, "passed": 4, "total": 4, "quality_error": None})

        def fake_ollama_json(path, data=None, timeout=5):
            if path == "/api/generate":
                self.generate_calls.append(data)
            if path == "/api/ps":
                return {"models": [
                    {"name": "m1", "size": 100, "size_vram": 100, "context_length": 8192},
                ]}
            return {}

        class Response:
            def __enter__(self):
                return iter([json.dumps({"response": "x"}).encode(),
                             json.dumps(final).encode()])
            def __exit__(self, *exc):
                return False

        server.ollama_json = fake_ollama_json
        server.upstream = lambda path, data=None, timeout=5: Response()
        server.benchmark(["m1"], mode, "sess", 8192, repeats=1)
        return self.generate_calls[0]

    def test_warm_preload_does_not_generate(self):
        # The warm preload must load the model, not run a hidden full generation.
        preload = self._run_capturing_preload("warm")
        self.assertEqual(preload["options"]["num_predict"], 0)

    def test_cold_preload_does_not_generate(self):
        # The cold preload must load then unload, not generate 2048 tokens.
        preload = self._run_capturing_preload("cold")
        self.assertEqual(preload["options"]["num_predict"], 0)

    def _capture_all_generate_calls(self, models, mode, repeats):
        """Run a benchmark and record every /api/generate request in call order,
        tagged with its transport (preload/unload via ollama_json vs the timed
        streaming request via upstream)."""
        final = self.final_packet
        self.generate_calls = []  # list of (kind, data), kind in {"preload", "timed"}
        server.save = lambda run, session, position: self.saved.append((run, session, position))
        server.run_tests_sandboxed = lambda code, timeout=server.SANDBOX_TIMEOUT: (
            self.sandbox_calls.append(code) or {"correct": True, "passed": 4, "total": 4, "quality_error": None})

        def fake_ollama_json(path, data=None, timeout=5):
            if path == "/api/generate":
                self.generate_calls.append(("preload", data))
            if path == "/api/ps":
                return {"models": [
                    {"name": "m1", "size": 100, "size_vram": 100, "context_length": 8192},
                    {"name": "m2", "size": 100, "size_vram": 100, "context_length": 8192},
                ]}
            return {}

        class Response:
            def __enter__(self):
                return iter([json.dumps({"response": "x"}).encode(),
                             json.dumps(final).encode()])
            def __exit__(self, *exc):
                return False

        def fake_upstream(path, data=None, timeout=5):
            if path == "/api/generate":
                self.generate_calls.append(("timed", data))
            return Response()

        server.ollama_json = fake_ollama_json
        server.upstream = fake_upstream
        server.benchmark(models, mode, "sess", 8192, repeats=repeats)

    def test_cold_unloads_between_every_repeat(self):
        # Issue #40: in cold mode every repeat must start from an unloaded model.
        # The model is unloaded once before the loop today, but each timed request
        # then keeps it resident (keep_alive "5m"), so repeats 2..N run warm.
        self._capture_all_generate_calls(["m1"], "cold", repeats=3)
        timed = [i for i, (kind, _) in enumerate(self.generate_calls) if kind == "timed"]
        unloads = [i for i, (_, data) in enumerate(self.generate_calls) if data.get("keep_alive") == 0]
        self.assertEqual(len(timed), 3)
        for k, t in enumerate(timed):
            prev = timed[k - 1] if k else -1
            self.assertTrue(any(prev < u < t for u in unloads),
                            f"timed run #{k} is not preceded by an unload")

    def test_warm_keeps_model_resident_between_repeats(self):
        # Warm mode must keep the model resident across repeats: no unload
        # (keep_alive 0) is ever sent, and every timed request stays at "5m".
        self._capture_all_generate_calls(["m1"], "warm", repeats=3)
        timed = [data for kind, data in self.generate_calls if kind == "timed"]
        unloads = [data for _, data in self.generate_calls if data.get("keep_alive") == 0]
        self.assertEqual(len(timed), 3)
        self.assertEqual(unloads, [])
        self.assertTrue(all(data.get("keep_alive") == "5m" for data in timed))

    def test_cold_unloads_previous_model_before_next(self):
        # Issue #40: the first model's last timed run leaves it resident, so the
        # second model's cold start is measured with the first still in memory.
        self._capture_all_generate_calls(["m1", "m2"], "cold", repeats=1)
        timed = [(i, data) for i, (kind, data) in enumerate(self.generate_calls)
                 if kind == "timed"]
        self.assertEqual(len(timed), 2)
        first_timed_idx, second_timed_idx = timed[0][0], timed[1][0]
        # The previous model (m1) must be unloaded after its timed run, before m2's.
        unloads_m1 = [i for i, (_, data) in enumerate(self.generate_calls)
                      if data.get("keep_alive") == 0 and data.get("model") == "m1"]
        self.assertTrue(any(first_timed_idx < u < second_timed_idx for u in unloads_m1),
                        "m1 is not unloaded before m2's cold run")


class ValidatePromptTests(unittest.TestCase):
    def test_accepts_a_normal_prompt(self):
        self.assertEqual(server.validate_prompt("hello"), "hello")

    def test_accepts_the_maximum_length(self):
        value = "x" * server.MAX_PROMPT_LENGTH
        self.assertEqual(server.validate_prompt(value), value)

    def test_rejects_empty_string(self):
        with self.assertRaises(ValueError):
            server.validate_prompt("")

    def test_rejects_whitespace_only(self):
        with self.assertRaises(ValueError):
            server.validate_prompt("   \n\t ")

    def test_rejects_non_string_int(self):
        with self.assertRaises(ValueError):
            server.validate_prompt(123)

    def test_rejects_non_string_list(self):
        with self.assertRaises(ValueError):
            server.validate_prompt(["a", "b"])

    def test_rejects_non_string_none(self):
        with self.assertRaises(ValueError):
            server.validate_prompt(None)

    def test_rejects_oversized_prompt(self):
        with self.assertRaises(ValueError):
            server.validate_prompt("x" * (server.MAX_PROMPT_LENGTH + 1))


class PromptSuiteValidationTests(unittest.TestCase):
    """#85: `prompts` is an additive, optional list field; each entry is validated
    exactly like the single `prompt`, and the list is capped at MAX_PROMPTS."""

    def test_validate_prompts_accepts_a_list(self):
        self.assertEqual(server.validate_prompts(["a", "b"]), ["a", "b"])

    def test_parse_selection_accepts_prompts_list(self):
        sel = server.parse_selection({"models": ["m1"], "mode": "warm", "prompts": ["a", "b"]})
        self.assertEqual(sel["prompts"], ["a", "b"])
        self.assertIsNone(sel["prompt"])

    def test_parse_selection_single_prompt_path_unchanged(self):
        sel = server.parse_selection({"models": ["m1"], "mode": "warm", "prompt": "custom"})
        self.assertEqual(sel["prompt"], "custom")
        self.assertIsNone(sel["prompts"])

    def test_rejects_empty_prompts_list(self):
        with self.assertRaises(ValueError):
            server.parse_selection({"models": ["m1"], "mode": "warm", "prompts": []})

    def test_rejects_non_string_entry(self):
        with self.assertRaises(ValueError):
            server.parse_selection({"models": ["m1"], "mode": "warm", "prompts": ["ok", 123]})

    def test_rejects_blank_entry(self):
        with self.assertRaises(ValueError):
            server.parse_selection({"models": ["m1"], "mode": "warm", "prompts": ["ok", "   "]})

    def test_rejects_oversized_entry(self):
        with self.assertRaises(ValueError):
            server.parse_selection({"models": ["m1"], "mode": "warm",
                                    "prompts": ["x" * (server.MAX_PROMPT_LENGTH + 1)]})

    def test_rejects_too_many_prompts(self):
        with self.assertRaises(ValueError):
            server.parse_selection({"models": ["m1"], "mode": "warm",
                                    "prompts": ["p"] * (server.MAX_PROMPTS + 1)})

    def test_rejects_non_list_prompts(self):
        with self.assertRaises(ValueError):
            server.parse_selection({"models": ["m1"], "mode": "warm", "prompts": "not a list"})

    def test_max_prompts_bound_tracks_constant(self):
        with mock.patch.object(server, "MAX_PROMPTS", 2):
            server.parse_selection({"models": ["m1"], "mode": "warm", "prompts": ["a", "b"]})
            with self.assertRaises(ValueError):
                server.parse_selection({"models": ["m1"], "mode": "warm", "prompts": ["a", "b", "c"]})


class PromptSuiteBenchmarkTests(unittest.TestCase):
    """#85: benchmark() iterates models × prompts × repeats and tags every saved
    run with a short `prompt_id` (0 = built-in default, 1..N = Nth custom prompt),
    never the prompt text."""

    def setUp(self):
        self._save = server.save
        self._ollama_json = server.ollama_json
        self._upstream = server.upstream
        self._sandbox = server.run_tests_sandboxed
        server.JOB.update(status="idle", model=None, error=None, cancelled=False)
        self.saved = []
        self.sandbox_calls = []

    def tearDown(self):
        server.save = self._save
        server.ollama_json = self._ollama_json
        server.upstream = self._upstream
        server.run_tests_sandboxed = self._sandbox
        server.JOB.update(status="idle", model=None, error=None, cancelled=False)

    def _patch(self):
        final = {
            "done": True,
            "done_reason": "stop",
            "load_duration": 500_000_000,
            "prompt_eval_count": 120,
            "prompt_eval_duration": 300_000_000,
            "eval_count": 300,
            "eval_duration": 6_000_000_000,
            "prompt_eval_cached_count": 0,
        }
        server.save = lambda run, session, position: self.saved.append(run)
        server.run_tests_sandboxed = lambda code, timeout=server.SANDBOX_TIMEOUT: (
            self.sandbox_calls.append(code)
            or {"correct": True, "passed": 4, "total": 4, "quality_error": None})

        def fake_ollama_json(path, data=None, timeout=5):
            return {"models": []} if path == "/api/ps" else {}

        class Response:
            def __enter__(self):
                return iter([json.dumps({"response": "x"}).encode(),
                             json.dumps(final).encode()])
            def __exit__(self, *exc):
                return False

        server.ollama_json = fake_ollama_json
        server.upstream = lambda path, data=None, timeout=5: Response()

    def test_suite_runs_each_prompt_against_each_model(self):
        self._patch()
        server.benchmark(["m1", "m2"], "warm", "session-1", 8192, repeats=2,
                         prompts=["first prompt", "second prompt"])
        self.assertEqual(len(self.saved), 8)
        self.assertEqual([run["model"] for run in self.saved],
                         ["m1", "m1", "m1", "m1", "m2", "m2", "m2", "m2"])
        self.assertEqual([run["prompt_id"] for run in self.saved],
                         [1, 1, 2, 2, 1, 1, 2, 2])

    def test_suite_prompts_are_speed_only(self):
        self._patch()
        server.benchmark(["m1"], "warm", "session-2", 8192, repeats=2,
                         prompts=["p1", "p2"])
        self.assertEqual(self.sandbox_calls, [], "no correctness check for custom prompts")
        for run in self.saved:
            self.assertIsNone(run["quality"])

    def test_suite_never_persists_prompt_text(self):
        self._patch()
        server.benchmark(["m1"], "warm", "session-3", 8192, repeats=1,
                         prompts=["SECRET-PROMPT-ONE", "SECRET-PROMPT-TWO"])
        blob = json.dumps(self.saved)
        self.assertNotIn("SECRET-PROMPT-ONE", blob)
        self.assertNotIn("SECRET-PROMPT-TWO", blob)
        for run in self.saved:
            self.assertNotIn("prompt_text", run)

    def test_default_prompt_keeps_correctness_and_id_zero(self):
        self._patch()
        server.benchmark(["m1"], "warm", "session-4", 8192, repeats=1,
                         prompt=server.DEFAULT_PROMPT)
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.saved[0]["prompt_id"], 0)
        self.assertEqual(len(self.sandbox_calls), 1)
        self.assertIsNotNone(self.saved[0]["quality"])

    def test_single_custom_prompt_is_id_one_and_speed_only(self):
        self._patch()
        server.benchmark(["m1"], "warm", "session-5", 8192, repeats=1,
                         prompt="custom prompt")
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.saved[0]["prompt_id"], 1)
        self.assertEqual(self.sandbox_calls, [], "no correctness check for a custom prompt")
        self.assertIsNone(self.saved[0]["quality"])


class PromptApiTests(unittest.TestCase):
    """End-to-end tests against a real ThreadingHTTPServer on 127.0.0.1."""

    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), partial(server.Handler, directory=str(server.ROOT)))
        cls.port = cls.httpd.server_port
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        # Reset the in-memory prompt and job state so tests stay independent.
        server.PROMPT = server.DEFAULT_PROMPT
        with server.LOCK:
            server.JOB.update(status="idle", model=None, error=None, cancelled=False)

    def get(self, path):
        with urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=5) as response:
            return response.status, json.load(response)

    def post(self, path, payload):
        body = json.dumps(payload).encode()
        request = Request(f"http://127.0.0.1:{self.port}{path}", data=body, method="POST",
                          headers={"Content-Type": "application/json",
                                   "Origin": f"http://127.0.0.1:{self.port}"})
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except Exception as error:  # HTTPError carries the status/body for 4xx.
            if hasattr(error, "code"):
                return error.code, json.loads(error.read().decode())
            raise

    def test_get_returns_default_prompt(self):
        status, payload = self.get("/api/prompt")
        self.assertEqual(status, 200)
        self.assertEqual(payload["prompt"], server.DEFAULT_PROMPT)
        self.assertEqual(payload["default"], server.DEFAULT_PROMPT)

    def test_post_persists_custom_prompt(self):
        custom = "Explain the CAP theorem in three bullet points."
        status, payload = self.post("/api/prompt", {"prompt": custom})
        self.assertEqual(status, 200)
        self.assertEqual(payload["prompt"], custom)
        self.assertEqual(server.PROMPT, custom)
        # A following GET reflects the persisted prompt.
        _, fetched = self.get("/api/prompt")
        self.assertEqual(fetched["prompt"], custom)
        self.assertEqual(fetched["default"], server.DEFAULT_PROMPT)

    def test_reset_app_restores_default_prompt(self):
        custom = "A custom prompt that must not survive a reset."
        self.post("/api/prompt", {"prompt": custom})
        self.assertEqual(server.PROMPT, custom)
        # "Reset app" clears history and resets the prompt, then reloads, which
        # re-fetches the prompt. It must reset the prompt back to the default.
        self.post("/api/history/clear", {})
        status, payload = self.post("/api/prompt/reset", {})
        self.assertEqual(status, 200)
        self.assertEqual(payload["prompt"], server.DEFAULT_PROMPT)
        self.assertEqual(payload["default"], server.DEFAULT_PROMPT)
        self.assertEqual(server.PROMPT, server.DEFAULT_PROMPT)
        _, fetched = self.get("/api/prompt")
        self.assertEqual(fetched["prompt"], server.DEFAULT_PROMPT)

    def test_reset_requires_origin(self):
        request = Request(f"http://127.0.0.1:{self.port}/api/prompt/reset", data=b"", method="POST")
        try:
            with urlopen(request, timeout=5) as response:
                self.fail("expected 403")
        except Exception as error:
            self.assertEqual(getattr(error, "code", None), 403)

    def test_post_rejects_empty_prompt(self):
        status, _ = self.post("/api/prompt", {"prompt": ""})
        self.assertEqual(status, 400)

    def test_post_rejects_whitespace_prompt(self):
        status, _ = self.post("/api/prompt", {"prompt": "   "})
        self.assertEqual(status, 400)

    def test_post_rejects_non_string_prompt(self):
        status, _ = self.post("/api/prompt", {"prompt": {"nested": True}})
        self.assertEqual(status, 400)

    def test_post_rejects_oversized_prompt(self):
        status, _ = self.post("/api/prompt", {"prompt": "x" * (server.MAX_PROMPT_LENGTH + 1)})
        self.assertEqual(status, 400)

    def test_post_requires_origin(self):
        body = json.dumps({"prompt": "hi"}).encode()
        request = Request(f"http://127.0.0.1:{self.port}/api/prompt", data=body, method="POST",
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=5) as response:
                self.fail("expected 403")
        except Exception as error:
            self.assertEqual(getattr(error, "code", None), 403)

    def test_benchmarks_rejects_oversized_prompt_before_ollama(self):
        # Validated before any Ollama call, so no Ollama is needed.
        status, payload = self.post("/api/benchmarks", {
            "models": ["m"], "mode": "warm",
            "prompt": "x" * (server.MAX_PROMPT_LENGTH + 1),
        })
        self.assertEqual(status, 400)

    def test_benchmarks_passes_optional_prompt_to_benchmark(self):
        captured = []
        done = threading.Event()

        def fake_benchmark(models, mode, session, context, repeats=1, prompt=server.PROMPT):
            captured.append(prompt)
            with server.LOCK:
                server.JOB.update(status="complete", model=None)
            done.set()

        original_benchmark, original_installed = server.benchmark, server.installed_models
        server.benchmark, server.installed_models = fake_benchmark, lambda: ["m"]
        try:
            status, _ = self.post("/api/benchmarks", {"models": ["m"], "mode": "warm", "prompt": "custom prompt"})
            self.assertEqual(status, 202)
            self.assertTrue(done.wait(timeout=2), "benchmark thread did not run")
            self.assertEqual(captured, ["custom prompt"])
        finally:
            server.benchmark, server.installed_models = original_benchmark, original_installed

    def test_benchmarks_uses_current_prompt_when_omitted(self):
        captured = []
        done = threading.Event()

        def fake_benchmark(models, mode, session, context, repeats=1, prompt=server.PROMPT):
            captured.append(prompt)
            with server.LOCK:
                server.JOB.update(status="complete", model=None)
            done.set()

        original_benchmark, original_installed = server.benchmark, server.installed_models
        server.benchmark, server.installed_models = fake_benchmark, lambda: ["m"]
        try:
            # Set a session prompt, then omit `prompt` on the benchmark call.
            server.PROMPT = "session prompt"
            status, _ = self.post("/api/benchmarks", {"models": ["m"], "mode": "warm"})
            self.assertEqual(status, 202)
            self.assertTrue(done.wait(timeout=2), "benchmark thread did not run")
            self.assertEqual(captured, ["session prompt"])
        finally:
            server.benchmark, server.installed_models = original_benchmark, original_installed

    def test_benchmarks_passes_prompts_to_benchmark(self):
        captured = []
        done = threading.Event()

        def fake_benchmark(models, mode, session, context, repeats=1, prompt=server.PROMPT, prompts=None):
            captured.append(prompts)
            with server.LOCK:
                server.JOB.update(status="complete", model=None)
            done.set()

        original_benchmark, original_installed = server.benchmark, server.installed_models
        server.benchmark, server.installed_models = fake_benchmark, lambda: ["m"]
        try:
            status, _ = self.post("/api/benchmarks", {"models": ["m"], "mode": "warm", "prompts": ["p1", "p2"]})
            self.assertEqual(status, 202)
            self.assertTrue(done.wait(timeout=2), "benchmark thread did not run")
            self.assertEqual(captured, [["p1", "p2"]])
        finally:
            server.benchmark, server.installed_models = original_benchmark, original_installed

    def test_benchmarks_rejects_empty_prompts_list(self):
        status, payload = self.post("/api/benchmarks", {"models": ["m"], "mode": "warm", "prompts": []})
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "invalid_selection")

    def test_benchmarks_rejects_non_string_prompt_entry(self):
        status, payload = self.post("/api/benchmarks", {"models": ["m"], "mode": "warm", "prompts": ["ok", 123]})
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "invalid_selection")

    def test_benchmarks_rejects_oversized_prompt_entry(self):
        status, payload = self.post("/api/benchmarks", {
            "models": ["m"], "mode": "warm",
            "prompts": ["x" * (server.MAX_PROMPT_LENGTH + 1)],
        })
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "invalid_selection")

    def test_benchmarks_rejects_too_many_prompts(self):
        status, payload = self.post("/api/benchmarks", {
            "models": ["m"], "mode": "warm",
            "prompts": ["p"] * (server.MAX_PROMPTS + 1),
        })
        self.assertEqual(status, 400)
        self.assertEqual(payload["error"], "invalid_selection")

    def test_cancel_endpoint_sets_flag(self):
        status, payload = self.post("/api/benchmarks/cancel", {})
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"cancelled": True})
        with server.LOCK:
            self.assertTrue(server.JOB["cancelled"])

    def test_cancel_endpoint_requires_origin(self):
        request = Request(f"http://127.0.0.1:{self.port}/api/benchmarks/cancel",
                          data=b"{}", method="POST",
                          headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=5) as response:
                self.fail("expected 403")
        except Exception as error:
            self.assertEqual(getattr(error, "code", None), 403)

    def test_benchmark_start_resets_cancelled_flag(self):
        with server.LOCK:
            server.JOB["cancelled"] = True
        done = threading.Event()

        def fake_benchmark(models, mode, session, context, repeats=1, prompt=server.PROMPT):
            with server.LOCK:
                server.JOB.update(status="complete", model=None)
            done.set()

        original_benchmark, original_installed = server.benchmark, server.installed_models
        server.benchmark, server.installed_models = fake_benchmark, lambda: ["m"]
        try:
            status, _ = self.post("/api/benchmarks", {"models": ["m"], "mode": "warm"})
            self.assertEqual(status, 202)
            self.assertTrue(done.wait(timeout=2), "benchmark thread did not run")
            with server.LOCK:
                self.assertFalse(server.JOB["cancelled"])
        finally:
            server.benchmark, server.installed_models = original_benchmark, original_installed


class ConfigApiTests(unittest.TestCase):
    """GET /api/config exposes the benchmark options the frontend builds its
    context and repeats selectors from (issue #71)."""

    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(server.Handler, directory=str(server.ROOT)))
        cls.port = cls.httpd.server_port
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_config_exposes_contexts_and_repeat_bounds(self):
        with urlopen(f"http://127.0.0.1:{self.port}/api/config", timeout=5) as response:
            status, payload = response.status, json.load(response)
        self.assertEqual(status, 200)
        self.assertEqual(payload, {
            "contexts": list(server.ALLOWED_CONTEXTS),
            "default_context": server.CONTEXT,
            "repeat_min": server.MIN_REPEATS,
            "repeat_max": server.MAX_REPEATS,
            "default_repeats": server.DEFAULT_REPEATS,
            "prompt_max": server.MAX_PROMPTS,
        })

    def test_config_reads_module_constants_not_literals(self):
        # server.config() must reflect a change to the constants, so the
        # frontend and parse_selection stay in sync from this single source.
        with mock.patch.object(server, "ALLOWED_CONTEXTS", (1024, 2048)), \
                mock.patch.object(server, "MAX_REPEATS", 9):
            cfg = server.config()
            self.assertEqual(cfg["contexts"], [1024, 2048])
            self.assertEqual(cfg["repeat_max"], 9)


class HandlerEndpointTests(unittest.TestCase):
    """Handler-level coverage for the endpoints and origin/Host checks that were
    previously untested: /api/health, /api/status (online/offline),
    /api/shutdown, /api/history/clear, the valid_host rejection of a foreign
    Host header and the 404 for unknown POST paths."""

    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(server.Handler, directory=str(server.ROOT)))
        cls.port = cls.httpd.server_port
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        self._db = server.DB
        self._ollama_models = server.ollama_models
        self._ollama_json = server.ollama_json
        self._shutdown_server = server.shutdown_server
        self._tmp = tempfile.TemporaryDirectory()
        server.PROMPT = server.DEFAULT_PROMPT
        with server.LOCK:
            server.JOB.update(status="idle", model=None, error=None, cancelled=False)

    def tearDown(self):
        server.DB = self._db
        server.ollama_models = self._ollama_models
        server.ollama_json = self._ollama_json
        server.shutdown_server = self._shutdown_server
        self._tmp.cleanup()

    def request(self, method, path, body=b"", headers=None):
        request = Request(f"http://127.0.0.1:{self.port}{path}", data=body, method=method,
                          headers=headers or {})
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, response.read()
        except Exception as error:  # HTTPError carries the status/body for 4xx.
            if hasattr(error, "code"):
                return error.code, error.read()
            raise

    def get_json(self, path, headers=None):
        status, body = self.request("GET", path, headers=headers)
        return status, json.loads(body)

    def post_json(self, path, headers=None):
        merged = {"Content-Type": "application/json",
                  "Origin": f"http://127.0.0.1:{self.port}"}
        merged.update(headers or {})
        status, body = self.request("POST", path, headers=merged)
        return status, json.loads(body)

    def test_health_returns_app_and_version(self):
        status, payload = self.get_json("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"app": "Tokoflux", "version": server.VERSION})

    def test_status_reports_online_when_ollama_reachable(self):
        server.ollama_models = lambda: [{"name": "m1", "size": 100}]
        server.ollama_json = lambda path, data=None, timeout=5: {
            "models": [{"name": "m1", "size": 100, "size_vram": 50}]}
        status, payload = self.get_json("/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(payload["online"])
        self.assertEqual(payload["models"], [{"name": "m1", "size": 100}])
        self.assertEqual(payload["running"], [{"name": "m1", "size": 100, "size_vram": 50}])

    def test_status_reports_offline_when_ollama_unreachable(self):
        server.ollama_models = mock.Mock(side_effect=OSError("offline"))
        status, payload = self.get_json("/api/status")
        self.assertEqual(status, 200)
        self.assertFalse(payload["online"])
        self.assertEqual(payload["models"], [])
        self.assertEqual(payload["running"], [])

    def test_shutdown_schedules_server_shutdown(self):
        called = threading.Event()
        server.shutdown_server = lambda: called.set()
        status, payload = self.post_json("/api/shutdown")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"stopping": True})
        self.assertTrue(called.wait(timeout=2), "shutdown_server was not called")

    def test_shutdown_requires_origin(self):
        status, body = self.request("POST", "/api/shutdown",
                                    headers={"Content-Type": "application/json"})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body), {"error": "invalid_origin"})

    def test_history_clear_clears_history(self):
        server.DB = Path(self._tmp.name) / "history.sqlite3"
        with closing(server.connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS runs "
                       "(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            server.migrate(db)
        server.save({"model": "m1", "total": 1.0}, "s1", 0)
        self.assertEqual(len(server.history()), 1)
        status, payload = self.post_json("/api/history/clear")
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"cleared": True})
        self.assertEqual(server.history(), [])

    def test_benchmarks_returns_history_rows(self):
        server.DB = Path(self._tmp.name) / "history.sqlite3"
        with closing(server.connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS runs "
                       "(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            server.migrate(db)
        server.save({"model": "m1", "total": 1.0}, "s1", 0)
        server.save({"model": "m2", "total": 2.0}, "s2", 1)
        status, payload = self.get_json("/api/benchmarks")
        self.assertEqual(status, 200)
        self.assertEqual([run["model"] for run in payload["runs"]], ["m2", "m1"])

    def test_benchmarks_skips_corrupt_row(self):
        server.DB = Path(self._tmp.name) / "history.sqlite3"
        with closing(server.connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS runs "
                       "(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            server.migrate(db)
        server.save({"model": "good", "total": 1.0}, "s1", 0)
        with closing(server.connect()) as db, db:
            db.execute("INSERT INTO runs (payload, session, position) VALUES (?, ?, ?)",
                       ("{not valid json", "s2", 1))
        status, payload = self.get_json("/api/benchmarks")
        self.assertEqual(status, 200)
        self.assertEqual([run["model"] for run in payload["runs"]], ["good"])

    def test_history_clear_requires_origin(self):
        status, body = self.request("POST", "/api/history/clear",
                                    headers={"Content-Type": "application/json"})
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(body), {"error": "invalid_origin"})

    def test_foreign_host_header_is_rejected(self):
        status, body = self.request("GET", "/api/health",
                                    headers={"Host": "evil.example.com"})
        self.assertEqual(status, 403)
        self.assertNotEqual(body, b'{"error": "invalid_origin"}')

    def test_unknown_post_path_returns_not_found(self):
        status, body = self.request("POST", "/api/unknown",
                                    headers={"Content-Type": "application/json",
                                             "Origin": f"http://127.0.0.1:{self.port}"})
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body), {"error": "not_found"})


class SandboxTests(unittest.TestCase):
    """The runner executes generated unittest cases in a child Python process."""

    PASSING = '''
import unittest


def merge(intervals):
    if not intervals:
        return []
    out = []
    for start, end in sorted(intervals):
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


class TestMerge(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(merge([]), [])

    def test_unsorted(self):
        self.assertEqual(merge([[5, 7], [1, 3]]), [[1, 3], [5, 7]])

    def test_touching(self):
        self.assertEqual(merge([[1, 2], [2, 3]]), [[1, 3]])

    def test_separate(self):
        self.assertEqual(merge([[1, 2], [4, 5]]), [[1, 2], [4, 5]])
'''

    FAILING = '''
import unittest


def merge(intervals):
    return []


class TestMerge(unittest.TestCase):
    def test_non_empty(self):
        self.assertEqual(merge([[1, 2]]), [[1, 2]])

    def test_empty(self):
        self.assertEqual(merge([]), [])
'''

    def test_passing_sample(self):
        result = server.run_tests_sandboxed(self.PASSING)
        self.assertTrue(result["correct"])
        self.assertEqual(result["passed"], 4)
        self.assertEqual(result["total"], 4)
        self.assertIsNone(result["quality_error"])
        self.assertIsInstance(result["confined"], bool)

    def test_deliberately_failing_sample(self):
        result = server.run_tests_sandboxed(self.FAILING)
        self.assertFalse(result["correct"])
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["passed"], 1)
        self.assertIsNone(result["quality_error"])

    def test_non_code_sample(self):
        result = server.run_tests_sandboxed("x = 42")
        self.assertIsNone(result["correct"])
        self.assertEqual(result["quality_error"], "no_tests")

    def test_prose_refusal_reported_as_no_tests(self):
        result = server.run_tests_sandboxed("Sorry, I cannot generate that.")
        self.assertIsNone(result["correct"])
        self.assertEqual(result["quality_error"], "no_tests")

    def test_syntax_error_sample(self):
        result = server.run_tests_sandboxed("def broken(:")
        self.assertIsNone(result["correct"])
        self.assertEqual(result["quality_error"], "syntax")

    def test_timeout_sample(self):
        code = ("import unittest\n"
                "class T(unittest.TestCase):\n"
                "    def test_a(self):\n"
                "        while True:\n"
                "            pass\n")
        result = server.run_tests_sandboxed(code, timeout=1)
        self.assertIsNone(result["correct"])
        self.assertEqual(result["quality_error"], "timeout")

    @unittest.skipUnless(os.name == "nt", "job-object confinement is Windows-only")
    def test_cannot_spawn_child_processes(self):
        # The child runs in a Job Object with ACTIVE_PROCESS = 1, so any attempt
        # to spawn a subprocess fails (CreateProcess -> ERROR_NOT_ENOUGH_QUOTA).
        # The test passes only when that spawn is blocked.
        code = ("import subprocess, sys, unittest\n"
                "class T(unittest.TestCase):\n"
                "    def test_no_spawn(self):\n"
                "        try:\n"
                "            subprocess.run([sys.executable, '-c', 'pass'], timeout=5)\n"
                "        except Exception:\n"
                "            return  # confinement blocked the spawn\n"
                "        self.fail('generated code spawned a child process')\n")
        result = server.run_tests_sandboxed(code)
        self.assertTrue(result["correct"], result)
        self.assertEqual(result["passed"], 1)
        self.assertEqual(result["total"], 1)

    def test_never_crashes_on_garbage(self):
        for sample in ("", "   ", "\x00\x01\x02", "\ud800"):
            result = server.run_tests_sandboxed(sample)
            self.assertIn("quality_error", result)
            self.assertIsNone(result["correct"])


class ConfinementWarningTests(unittest.TestCase):
    """#30: a Windows run that falls back to unconfined execution logs a warning."""

    class _FakeJob:
        def __init__(self, assign_result):
            self.assign_result = assign_result
            self.assigned = []

        def assign(self, pid):
            self.assigned.append(pid)
            return self.assign_result

        def close(self):
            pass

    def test_non_windows_is_silent(self):
        with mock.patch.object(server.os, "name", "posix"), \
                mock.patch.object(server, "_warn_unconfined") as warn:
            self.assertIsNone(server._confine_process())
            warn.assert_not_called()

    def test_confine_failure_warns_once(self):
        with mock.patch.object(server, "_WindowsJob", side_effect=OSError("boom")), \
                mock.patch.object(server, "_warn_unconfined") as warn:
            self.assertIsNone(server._confine_process())
            warn.assert_called_once()

    def test_assign_failure_warns_and_still_runs(self):
        with mock.patch.object(server, "_confine_process",
                               return_value=self._FakeJob(False)), \
                mock.patch.object(server, "_warn_unconfined") as warn:
            result = server.run_tests_sandboxed(SandboxTests.PASSING)
        self.assertTrue(result["correct"], result)
        self.assertEqual(result["passed"], 4)
        self.assertIsNone(result["quality_error"])
        self.assertIs(result["confined"], False)
        warn.assert_called_once()

    def test_assign_success_is_silent(self):
        with mock.patch.object(server, "_confine_process",
                               return_value=self._FakeJob(True)), \
                mock.patch.object(server, "_warn_unconfined") as warn:
            result = server.run_tests_sandboxed(SandboxTests.PASSING)
        self.assertTrue(result["correct"], result)
        self.assertIs(result["confined"], True)
        warn.assert_not_called()

    def test_unconfined_when_no_job(self):
        # `_confine_process` returns None on non-Windows and when the Job Object
        # cannot be created/configured; the run proceeds but is not confined.
        with mock.patch.object(server, "_confine_process", return_value=None), \
                mock.patch.object(server, "_warn_unconfined") as warn:
            result = server.run_tests_sandboxed(SandboxTests.PASSING)
        self.assertTrue(result["correct"], result)
        self.assertIs(result["confined"], False)


class CorrectnessPersistenceTests(unittest.TestCase):
    """The benchmark stores the correctness result and never the generated text."""

    def setUp(self):
        self._sandbox = server.run_tests_sandboxed
        self._save = server.save
        self._ollama_json = server.ollama_json
        self._upstream = server.upstream
        server.JOB.update(status="idle", model=None, error=None)
        self.saved = []

    def tearDown(self):
        server.run_tests_sandboxed = self._sandbox
        server.save = self._save
        server.ollama_json = self._ollama_json
        server.upstream = self._upstream
        server.JOB.update(status="idle", model=None, error=None)

    def _run_with(self, text):
        server.save = lambda run, session, position: self.saved.append(run)
        server.run_tests_sandboxed = lambda code, timeout=server.SANDBOX_TIMEOUT: (
            {"correct": True, "passed": 4, "total": 4, "quality_error": None, "confined": False})

        def fake_ollama_json(path, data=None, timeout=5):
            return {"models": []} if path == "/api/ps" else {}

        class Response:
            def __enter__(self):
                return iter([json.dumps({"response": text}).encode(),
                             json.dumps({"done": True, "done_reason": "stop",
                                         "eval_count": 10, "eval_duration": 1_000_000_000,
                                         "prompt_eval_count": 1, "prompt_eval_duration": 1_000_000_000}).encode()])
            def __exit__(self, *exc):
                return False

        server.ollama_json = fake_ollama_json
        server.upstream = lambda path, data=None, timeout=5: Response()
        server.benchmark(["m1"], "warm", "sess", 8192, repeats=1, prompt=server.DEFAULT_PROMPT)

    def test_correctness_fields_persisted(self):
        self._run_with("def merge(x): return x")
        run = self.saved[0]
        self.assertIn("quality", run)
        quality = run["quality"]
        self.assertIn("correct", quality)
        self.assertIn("passed", quality)
        self.assertIn("total", quality)
        self.assertIn("quality_error", quality)
        self.assertIn("confined", quality)
        self.assertIs(quality["correct"], True)
        self.assertEqual(quality["passed"], 4)
        self.assertEqual(quality["total"], 4)
        self.assertIs(quality["confined"], False)

    def test_generated_text_is_not_persisted(self):
        self._run_with("SECRET-GENERATED-TEXT-12345")
        run = self.saved[0]
        blob = json.dumps(run)
        self.assertNotIn("SECRET-GENERATED-TEXT-12345", blob)
        for key in ("response", "text", "code", "prompt_text"):
            self.assertNotIn(key, run)


class TotalExcludesSandboxTests(unittest.TestCase):
    """#13: `total` must measure only generation time, not the sandbox run."""

    def setUp(self):
        self._save = server.save
        self._sandbox = server.run_tests_sandboxed
        self._perf = server.perf_counter
        self._ollama_json = server.ollama_json
        self._upstream = server.upstream
        server.JOB.update(status="idle", model=None, error=None)
        self.saved = []

    def tearDown(self):
        server.save = self._save
        server.run_tests_sandboxed = self._sandbox
        server.perf_counter = self._perf
        server.ollama_json = self._ollama_json
        server.upstream = self._upstream
        server.JOB.update(status="idle", model=None, error=None)

    def test_total_excludes_sandbox_duration(self):
        # Deterministic clock: it only advances while the sandbox runs, so any
        # time `total` picks up beyond generation is sandbox time.
        clock = {"t": 0.0}
        sandbox_time = 5.0
        server.perf_counter = lambda: clock["t"]
        server.run_tests_sandboxed = lambda code, timeout=server.SANDBOX_TIMEOUT: (
            clock.update(t=clock["t"] + sandbox_time)
            or {"correct": True, "passed": 4, "total": 4, "quality_error": None})
        server.save = lambda run, session, position: self.saved.append(run)

        def fake_ollama_json(path, data=None, timeout=5):
            return {"models": []} if path == "/api/ps" else {}

        class Response:
            def __enter__(self):
                return iter([json.dumps({"response": "x"}).encode(),
                             json.dumps({"done": True, "done_reason": "stop",
                                         "eval_count": 10, "eval_duration": 1_000_000_000,
                                         "prompt_eval_count": 1,
                                         "prompt_eval_duration": 1_000_000_000}).encode()])
            def __exit__(self, *exc):
                return False

        server.ollama_json = fake_ollama_json
        server.upstream = lambda path, data=None, timeout=5: Response()

        server.benchmark(["m1"], "warm", "sess", 8192, repeats=1, prompt=server.DEFAULT_PROMPT)

        self.assertEqual(len(self.saved), 1)
        total = self.saved[0]["total"]
        self.assertLess(
            total, sandbox_time,
            f"total={total} includes the sandbox duration (issue #13): "
            "elapsed must be captured before run_tests_sandboxed")


class SandboxOncePerModelTests(unittest.TestCase):
    """#18: `run_tests_sandboxed` runs once per model, not once per repeat."""

    def setUp(self):
        self._save = server.save
        self._sandbox = server.run_tests_sandboxed
        self._ollama_json = server.ollama_json
        self._upstream = server.upstream
        server.JOB.update(status="idle", model=None, error=None)
        self.saved = []
        self.sandbox_calls = []

    def tearDown(self):
        server.save = self._save
        server.run_tests_sandboxed = self._sandbox
        server.ollama_json = self._ollama_json
        server.upstream = self._upstream
        server.JOB.update(status="idle", model=None, error=None)

    def _run(self, repeats, models):
        final = {
            "done": True,
            "done_reason": "stop",
            "load_duration": 500_000_000,
            "prompt_eval_count": 120,
            "prompt_eval_duration": 300_000_000,
            "eval_count": 300,
            "eval_duration": 6_000_000_000,
            "prompt_eval_cached_count": 0,
        }
        server.save = lambda run, session, position: self.saved.append(run)
        server.run_tests_sandboxed = lambda code, timeout=server.SANDBOX_TIMEOUT: (
            self.sandbox_calls.append(code)
            or {"correct": True, "passed": 4, "total": 4, "quality_error": None})

        def fake_ollama_json(path, data=None, timeout=5):
            return {"models": []} if path == "/api/ps" else {}

        class Response:
            def __enter__(self):
                return iter([json.dumps({"response": "x"}).encode(),
                             json.dumps(final).encode()])
            def __exit__(self, *exc):
                return False

        server.ollama_json = fake_ollama_json
        server.upstream = lambda path, data=None, timeout=5: Response()
        server.benchmark(models, "warm", "sess", 8192, repeats=repeats,
                         prompt=server.DEFAULT_PROMPT)

    def test_sandbox_once_when_repeats_three(self):
        self._run(repeats=3, models=["m1"])
        self.assertEqual(
            len(self.sandbox_calls), 1,
            f"run_tests_sandboxed called {len(self.sandbox_calls)} times, expected 1")
        # Every repeat's saved run still carries the same correctness result.
        self.assertEqual(len(self.saved), 3)
        for run in self.saved:
            self.assertEqual(
                run["quality"],
                {"correct": True, "passed": 4, "total": 4, "quality_error": None})

    def test_sandbox_once_per_model(self):
        self._run(repeats=2, models=["m1", "m2"])
        self.assertEqual(len(self.sandbox_calls), 2)
        self.assertEqual(len(self.saved), 4)
        for run in self.saved:
            self.assertEqual(
                run["quality"],
                {"correct": True, "passed": 4, "total": 4, "quality_error": None})


class TruncatedRunTests(unittest.TestCase):
    """#31: a length-truncated generation is inconclusive, not a quality failure."""

    def setUp(self):
        self._save = server.save
        self._sandbox = server.run_tests_sandboxed
        self._ollama_json = server.ollama_json
        self._upstream = server.upstream
        server.JOB.update(status="idle", model=None, error=None)
        self.saved = []
        self.sandbox_calls = []

    def tearDown(self):
        server.save = self._save
        server.run_tests_sandboxed = self._sandbox
        server.ollama_json = self._ollama_json
        server.upstream = self._upstream
        server.JOB.update(status="idle", model=None, error=None)

    def _run_with_reason(self, done_reason):
        final = {
            "done": True,
            "done_reason": done_reason,
            "load_duration": 500_000_000,
            "prompt_eval_count": 120,
            "prompt_eval_duration": 300_000_000,
            "eval_count": 300,
            "eval_duration": 6_000_000_000,
            "prompt_eval_cached_count": 0,
        }
        server.save = lambda run, session, position: self.saved.append(run)
        server.run_tests_sandboxed = lambda code, timeout=server.SANDBOX_TIMEOUT: (
            self.sandbox_calls.append(code)
            or {"correct": None, "passed": None, "total": None, "quality_error": "syntax"})

        def fake_ollama_json(path, data=None, timeout=5):
            return {"models": []} if path == "/api/ps" else {}

        class Response:
            def __enter__(self):
                return iter([json.dumps({"response": "def merge(intervals):"}).encode(),
                             json.dumps(final).encode()])
            def __exit__(self, *exc):
                return False

        server.ollama_json = fake_ollama_json
        server.upstream = lambda path, data=None, timeout=5: Response()
        server.benchmark(["m1"], "warm", "sess", 8192, repeats=1,
                         prompt=server.DEFAULT_PROMPT)

    def test_length_truncation_records_no_quality_verdict(self):
        self._run_with_reason("length")
        self.assertEqual(
            self.sandbox_calls, [],
            "run_tests_sandboxed must not run on a length-truncated generation")
        self.assertEqual(len(self.saved), 1)
        self.assertIsNone(self.saved[0]["quality"], self.saved[0])
        self.assertEqual(self.saved[0]["stop"], "length")

    def test_stop_reason_still_records_a_verdict(self):
        self._run_with_reason("stop")
        self.assertEqual(len(self.sandbox_calls), 1)
        self.assertEqual(len(self.saved), 1)
        self.assertEqual(self.saved[0]["quality"],
                         {"correct": None, "passed": None, "total": None,
                          "quality_error": "syntax"})


class PersistenceTests(unittest.TestCase):
    """The real SQLite persistence layer, against a temporary database.

    server.connect/save/history/clear_history all route through the module-level
    ``server.DB`` path, so patching it redirects every call to a temp file and
    never touches the user's real history under %LOCALAPPDATA%\\Tokoflux.
    """

    def setUp(self):
        self._db = server.DB
        self._tmp = tempfile.TemporaryDirectory()
        server.DB = Path(self._tmp.name) / "history.sqlite3"

    def tearDown(self):
        server.DB = self._db
        self._tmp.cleanup()

    def _init(self):
        """Create the runs table and migrate it, mirroring server.main()."""
        with closing(server.connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS runs "
                       "(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            server.migrate(db)

    @staticmethod
    def _columns(db):
        return {row[1] for row in db.execute("PRAGMA table_info(runs)")}

    def test_save_history_round_trip(self):
        self._init()
        run = {
            "date": "2026-01-01T00:00:00+00:00",
            "model": "m1",
            "mode": "warm",
            "first": 0.5,
            "total": 2.0,
            "tokens": 300,
            "quality": {"correct": True, "passed": 4, "total": 4, "quality_error": None},
        }
        server.save(run, "session-1", 3)
        rows = server.history()
        self.assertEqual(len(rows), 1)
        saved = rows[0]
        for key, value in run.items():
            self.assertEqual(saved[key], value, f"payload field {key!r} lost fidelity")
        self.assertEqual(saved["session"], "session-1")
        self.assertEqual(saved["position"], 3)
        self.assertIsInstance(saved["id"], int)

    def test_history_skips_corrupt_payload_row(self):
        self._init()
        server.save({"model": "m1", "total": 1.0}, "s1", 0)
        with closing(server.connect()) as db, db:
            db.execute("INSERT INTO runs (payload, session, position) VALUES (?, ?, ?)",
                       ("{not valid json", "s2", 1))
        rows = server.history()
        self.assertEqual([row["model"] for row in rows], ["m1"])

    def test_migrate_adds_columns_and_is_idempotent(self):
        with closing(server.connect()) as db, db:
            db.execute("CREATE TABLE runs (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            server.migrate(db)
            columns = self._columns(db)
            self.assertIn("session", columns)
            self.assertIn("position", columns)
            # Running it again must not raise or add a duplicate column.
            server.migrate(db)
            self.assertEqual(self._columns(db), columns)

    def test_clear_history_empties_table(self):
        self._init()
        server.save({"model": "m1", "total": 1.0}, "s1", 0)
        server.save({"model": "m2", "total": 2.0}, "s2", 1)
        self.assertEqual(len(server.history()), 2)
        server.clear_history()
        self.assertEqual(server.history(), [])


class CancelTests(unittest.TestCase):
    """#64: a running benchmark stops at the next repeat/model boundary on cancel."""

    def setUp(self):
        self._save = server.save
        self._ollama_json = server.ollama_json
        self._upstream = server.upstream
        self._sandbox = server.run_tests_sandboxed
        server.JOB.update(status="idle", model=None, error=None, cancelled=False)
        self.saved = []

    def tearDown(self):
        server.save = self._save
        server.ollama_json = self._ollama_json
        server.upstream = self._upstream
        server.run_tests_sandboxed = self._sandbox
        server.JOB.update(status="idle", model=None, error=None, cancelled=False)

    def _final(self):
        return {
            "done": True,
            "done_reason": "stop",
            "load_duration": 500_000_000,
            "prompt_eval_count": 120,
            "prompt_eval_duration": 300_000_000,
            "eval_count": 300,
            "eval_duration": 6_000_000_000,
            "prompt_eval_cached_count": 0,
        }

    def _run_cancelling_after_first_repeat(self):
        """Cancel from inside the first repeat's /api/ps call, mid-benchmark."""
        final = self._final()
        self.generate_calls = []
        self.ps_calls = []
        self.stream_calls = []
        server.save = lambda run, session, position: self.saved.append(run)
        server.run_tests_sandboxed = lambda code, timeout=server.SANDBOX_TIMEOUT: (
            {"correct": True, "passed": 4, "total": 4, "quality_error": None})

        def fake_ollama_json(path, data=None, timeout=5):
            if path == "/api/generate":
                self.generate_calls.append(path)
                return {}
            if path == "/api/ps":
                self.ps_calls.append(path)
                with server.LOCK:
                    server.JOB["cancelled"] = True
                return {"models": [{"name": "m1", "size": 100, "size_vram": 100,
                                    "context_length": 8192}]}
            return {}

        class Response:
            def __enter__(self):
                return iter([json.dumps({"response": "x"}).encode(),
                             json.dumps(final).encode()])
            def __exit__(self, *exc):
                return False

        server.ollama_json = fake_ollama_json
        server.upstream = lambda path, data=None, timeout=5: (self.stream_calls.append(path) or Response())
        server.benchmark(["m1"], "warm", "sess", 8192, repeats=3,
                         prompt=server.DEFAULT_PROMPT)

    def test_cancel_stops_after_current_repeat(self):
        self._run_cancelling_after_first_repeat()
        self.assertEqual(len(self.saved), 1, "only the finished repeat is saved")
        self.assertEqual(len(self.stream_calls), 1, "no further generation after cancel")
        self.assertEqual(len(self.ps_calls), 1, "no further /api/ps after cancel")
        self.assertEqual(server.JOB["status"], "cancelled")

    def test_cancel_before_start_runs_nothing(self):
        with server.LOCK:
            server.JOB["cancelled"] = True
        calls = []
        server.save = lambda run, session, position: self.saved.append(run)
        server.ollama_json = lambda path, data=None, timeout=5: (calls.append(path) or {})
        server.upstream = lambda path, data=None, timeout=5: calls.append(path)
        server.run_tests_sandboxed = lambda code, timeout=server.SANDBOX_TIMEOUT: self.fail(
            "sandbox must not run on a cancelled benchmark")
        server.benchmark(["m1"], "warm", "sess", 8192, repeats=3,
                         prompt=server.DEFAULT_PROMPT)
        self.assertEqual(self.saved, [])
        self.assertEqual(calls, [])
        self.assertEqual(server.JOB["status"], "cancelled")


class BenchmarkFailureTests(unittest.TestCase):
    """#70: a mid-run failure must record a specific, stable reason in JOB["error"]
    instead of the generic "benchmark_failed" the user cannot act on."""

    def setUp(self):
        self._save = server.save
        self._ollama_json = server.ollama_json
        self._upstream = server.upstream
        self._sandbox = server.run_tests_sandboxed
        server.JOB.update(status="idle", model=None, error=None, cancelled=False)

    def tearDown(self):
        server.save = self._save
        server.ollama_json = self._ollama_json
        server.upstream = self._upstream
        server.run_tests_sandboxed = self._sandbox
        server.JOB.update(status="idle", model=None, error=None, cancelled=False)

    def _final(self):
        return {
            "done": True,
            "done_reason": "stop",
            "load_duration": 500_000_000,
            "prompt_eval_count": 120,
            "prompt_eval_duration": 300_000_000,
            "eval_count": 300,
            "eval_duration": 6_000_000_000,
            "prompt_eval_cached_count": 0,
        }

    def _patch_stream(self, stream_lines, ps_models=True):
        """Patch save/sandbox/ollama_json/upstream so the timed run streams the
        given lines (each a JSON packet)."""
        final = self._final()

        def fake_ollama_json(path, data=None, timeout=5):
            if path == "/api/ps":
                return {"models": [{"name": "m1", "size": 100, "size_vram": 100,
                                    "context_length": 8192}]}
            return {}

        class Response:
            def __init__(self, lines):
                self._lines = lines

            def __enter__(self):
                return iter(self._lines)

            def __exit__(self, *exc):
                return False

        server.save = lambda run, session, position: None
        server.run_tests_sandboxed = lambda code, timeout=server.SANDBOX_TIMEOUT: (
            {"correct": True, "passed": 4, "total": 4, "quality_error": None})
        server.ollama_json = fake_ollama_json
        server.upstream = lambda path, data=None, timeout=5: Response(stream_lines)
        return final

    def test_save_failure_records_save_failed(self):
        self._patch_stream([json.dumps({"response": "x"}).encode(),
                            json.dumps(self._final()).encode()])
        server.save = lambda run, session, position: (_ for _ in ()).throw(
            sqlite3.Error("database is locked"))
        server.benchmark(["m1"], "warm", "sess", 8192, repeats=1)
        self.assertEqual(server.JOB["status"], "error")
        self.assertEqual(server.JOB["error"], "save_failed")

    def test_incomplete_response_records_incomplete_response(self):
        # No `done` packet: the streaming response ends without a final packet.
        self._patch_stream([json.dumps({"response": "x"}).encode()])
        server.benchmark(["m1"], "warm", "sess", 8192, repeats=1)
        self.assertEqual(server.JOB["status"], "error")
        self.assertEqual(server.JOB["error"], "incomplete_response")

    def test_ollama_connection_error_records_ollama_error(self):
        self._patch_stream([])

        def failing_upstream(path, data=None, timeout=5):
            raise OSError("connection reset by Ollama mid-run")

        server.upstream = failing_upstream
        server.benchmark(["m1"], "warm", "sess", 8192, repeats=1)
        self.assertEqual(server.JOB["status"], "error")
        self.assertEqual(server.JOB["error"], "ollama_error")

    def test_unknown_exception_still_records_benchmark_failed(self):
        self._patch_stream([])

        def failing_upstream(path, data=None, timeout=5):
            raise RuntimeError("something unexpected")

        server.upstream = failing_upstream
        server.benchmark(["m1"], "warm", "sess", 8192, repeats=1)
        self.assertEqual(server.JOB["status"], "error")
        self.assertEqual(server.JOB["error"], "benchmark_failed")

    def test_bench_error_code_mapping(self):
        self.assertEqual(server.bench_error_code(sqlite3.Error("locked")), "save_failed")
        self.assertEqual(
            server.bench_error_code(json.JSONDecodeError("bad", "x", 0)),
            "incomplete_response")
        self.assertEqual(
            server.bench_error_code(ValueError("Incomplete Ollama response")),
            "incomplete_response")
        self.assertEqual(server.bench_error_code(ValueError("model not found")),
                         "ollama_error")
        self.assertEqual(server.bench_error_code(OSError("reset")), "ollama_error")
        self.assertEqual(server.bench_error_code(RuntimeError("unexpected")),
                         "benchmark_failed")


if __name__ == "__main__":
    unittest.main()
