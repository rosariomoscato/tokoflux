"""Tokoflux local server. Requires only the Python standard library."""
import argparse
import ctypes
from contextlib import closing
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from threading import Lock, Thread, Timer
from time import perf_counter
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler, Request
import uuid
import webbrowser

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "frontend" / "dist"
OLLAMA = "http://127.0.0.1:11434"
DB = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share")) / "Tokoflux" / "history.sqlite3"
VERSION = "0.2.0"
DEFAULT_PROMPT = ("Write a Python function that merges closed overlapping intervals without "
                  "mutating its input. Include four unittest cases: empty input, unsorted "
                  "intervals, touching endpoints, and separate intervals. Return code only.")
PROMPT = DEFAULT_PROMPT
MAX_PROMPT_LENGTH = 20000
MAX_PROMPTS = 8
# Upper bound on a /api/benchmarks request body: up to MAX_PROMPTS prompts, each at
# most MAX_PROMPT_LENGTH characters. The 4x covers the worst case of a character
# that is 4-byte UTF-8 (and the JSON overhead of the surrounding fields); the real
# per-prompt length limits are enforced by validate_prompt/validate_prompts after
# the body is decoded. The /api/prompt endpoint keeps its single-prompt bound.
MAX_BODY_LENGTH = MAX_PROMPTS * MAX_PROMPT_LENGTH * 4 + 4096
CONTEXT = 8192
MAX_TOKENS = 2048
ALLOWED_CONTEXTS = (2048, 4096, 8192, 16384, 32768)
MIN_REPEATS = 1
MAX_REPEATS = 5
DEFAULT_REPEATS = 3
OPENER = build_opener(ProxyHandler({}))
LOCK = Lock()
SANDBOX_TIMEOUT = 10.0
# Runs the generated code's unittest cases in a child `python -I` process with a
# timeout, a minimal environment and a disposable temp working directory, confined
# in a Windows Job Object so it can no longer spawn child processes (any process it
# does start is killed when the job ends). This is process confinement, NOT a
# security sandbox: the generated code is exec'd with the user's own privileges and
# can still read or write files or open sockets. The generated text arrives on
# stdin, is never written to disk by Tokoflux, and only counts or a short status
# leave the child. The child prints one JSON line to the real stdout; the runner
# parses it in the parent.
HARNESS = '''
import io
import json
import sys
import unittest


def strip_fences(text):
    lines = text.splitlines()
    out = []
    inside = False
    for line in lines:
        if line.strip().startswith("```"):
            inside = not inside
            continue
        if inside:
            out.append(line)
    if not out:
        return text
    return "\\n".join(out)


def looks_like_code(text):
    low = text.lower()
    return ("```" in low or "def " in low or "class " in low
            or "import " in low or "unittest" in low)


def emit(payload):
    sys.__stdout__.write(json.dumps(payload) + "\\n")
    sys.__stdout__.flush()


raw = sys.stdin.read()
src = strip_fences(raw)
try:
    compiled = compile(src, "<generated>", "exec")
except (SyntaxError, ValueError):
    # Unparseable text: a genuine code syntax error vs. a non-code answer.
    emit({"error": "syntax" if looks_like_code(raw) else "no_tests"})
    raise SystemExit(0)

ns = {"__name__": "__generated__"}
stdout, stderr = sys.stdout, sys.stderr
sys.stdout = io.StringIO()
sys.stderr = io.StringIO()
try:
    exec(compiled, ns)
except SystemExit:
    pass
except BaseException:
    emit({"error": "exec"})
    raise SystemExit(0)
finally:
    sys.stdout, sys.stderr = stdout, stderr

cases = [obj for obj in ns.values()
         if isinstance(obj, type) and issubclass(obj, unittest.TestCase)
         and obj is not unittest.TestCase]
if not cases:
    emit({"error": "no_tests"})
    raise SystemExit(0)

suite = unittest.TestSuite()
for case in cases:
    suite.addTests(unittest.TestLoader().loadTestsFromTestCase(case))
stream = io.StringIO()
result = unittest.TextTestRunner(stream=stream, verbosity=0).run(suite)
emit({"passed": result.testsRun - len(result.failures) - len(result.errors),
      "total": result.testsRun})
'''
JOB = {"status": "idle", "model": None, "error": None, "cancelled": False}
SERVER = None


def validate_prompt(value):
    """Return `value` if it is a valid prompt, otherwise raise ValueError."""
    if not isinstance(value, str):
        raise ValueError("prompt must be a string")
    if not value.strip():
        raise ValueError("prompt must not be empty")
    if len(value) > MAX_PROMPT_LENGTH:
        raise ValueError("prompt too long")
    return value


def validate_prompts(values):
    """Return `values` if it is a valid prompt suite, otherwise raise ValueError.

    A suite is a non-empty list of at most MAX_PROMPTS prompts, each validated
    exactly like the single `prompt` field (non-empty string, length-capped at
    MAX_PROMPT_LENGTH). The prompt text itself is never persisted.
    """
    if not isinstance(values, list) or not values:
        raise ValueError("prompts must be a non-empty list")
    if len(values) > MAX_PROMPTS:
        raise ValueError("too many prompts")
    for value in values:
        validate_prompt(value)
    return values


def upstream(path, data=None, timeout=5):
    body = json.dumps(data).encode() if data is not None else None
    return OPENER.open(Request(OLLAMA + path, data=body,
                               headers={"Content-Type": "application/json"}), timeout=timeout)


def ollama_json(path, data=None, timeout=5):
    with upstream(path, data, timeout) as response:
        return json.load(response)


def ollama_models():
    return [{"name": item["name"], "size": item.get("size", 0)}
            for item in ollama_json("/api/tags")["models"]
            if not (item.get("remote_host") or item.get("remote_model")
                    or item["name"].endswith((":cloud", "-cloud")))]


def installed_models():
    return [item["name"] for item in ollama_models()]


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(DB)


def migrate(db):
    columns = {row[1] for row in db.execute("PRAGMA table_info(runs)")}
    if "session" not in columns:
        db.execute("ALTER TABLE runs ADD COLUMN session TEXT")
    if "position" not in columns:
        db.execute("ALTER TABLE runs ADD COLUMN position INTEGER")


def history():
    with closing(connect()) as db:
        runs = []
        for id_, session, position, payload in db.execute(
                "SELECT id, session, position, payload FROM runs ORDER BY id DESC LIMIT 100"):
            try:
                run = json.loads(payload)
            except ValueError:
                print(f"Skipping corrupt run {id_}: invalid JSON payload", flush=True)
                continue
            if not isinstance(run, dict):
                print(f"Skipping corrupt run {id_}: payload is not an object", flush=True)
                continue
            run.update(id=id_, session=session, position=position)
            runs.append(run)
        return runs


def save(run, session, position):
    with closing(connect()) as db, db:
        db.execute("INSERT INTO runs (payload, session, position) VALUES (?, ?, ?)",
                   (json.dumps(run), session, position))


def clear_history():
    with closing(connect()) as db, db:
        db.execute("DELETE FROM runs")


def shutdown_server():
    if SERVER is not None:
        SERVER.shutdown()


def rate(tokens, ns):
    return round(tokens * 1e9 / ns, 2) if ns and tokens is not None else None


def _sandbox_env():
    """A minimal environment for the correctness child process: only what Windows
    needs to start a fresh Python, without inheriting user environment variables.
    It reduces configuration leakage but is not a security boundary."""
    env = {}
    for key in ("SystemRoot", "SYSTEMROOT", "WINDIR", "windir"):
        if key in os.environ:
            env[key] = os.environ[key]
    if "SystemRoot" not in env and "SYSTEMROOT" in os.environ:
        env["SystemRoot"] = os.environ["SYSTEMROOT"]
    return env


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


_JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JOBOBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_TERMINATE = 0x0001


class _WindowsJob:
    """A Win32 Job Object that confines the correctness child process.

    Enforces two process limits (this is process confinement, not a security
    sandbox — the filesystem and the network are not isolated):

    * ``JOB_OBJECT_LIMIT_ACTIVE_PROCESS`` = 1 — the child cannot start any
      further process: ``subprocess`` / ``os.system`` calls inside the generated
      code fail.
    * ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` — closing the handle kills every
      process still in the job, so a timed-out child and any descendant it
      started are always reaped.
    """

    def __init__(self):
        self._k = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k.CreateJobObjectW.restype = ctypes.c_void_p
        self._k.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        self._k.SetInformationJobObject.restype = ctypes.c_int32
        self._k.SetInformationJobObject.argtypes = [
            ctypes.c_void_p, ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint32]
        self._k.AssignProcessToJobObject.restype = ctypes.c_int32
        self._k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self._k.OpenProcess.restype = ctypes.c_void_p
        self._k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int32, ctypes.c_uint32]
        self._k.CloseHandle.restype = ctypes.c_int32
        self._k.CloseHandle.argtypes = [ctypes.c_void_p]
        self._job = self._k.CreateJobObjectW(None, None)
        if not self._job:
            raise OSError("CreateJobObjectW failed")
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = (
            _JOB_OBJECT_LIMIT_ACTIVE_PROCESS | _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
        info.BasicLimitInformation.ActiveProcessLimit = 1
        if not self._k.SetInformationJobObject(
                self._job, _JOBOBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                ctypes.byref(info), ctypes.sizeof(info)):
            self._k.CloseHandle(self._job)
            self._job = None
            raise OSError("SetInformationJobObject failed")

    def assign(self, pid):
        """Attach the child (by PID) to the job, before it runs its code."""
        process = self._k.OpenProcess(
            _PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)
        if not process:
            return False
        try:
            return bool(self._k.AssignProcessToJobObject(self._job, process))
        finally:
            self._k.CloseHandle(process)

    def close(self):
        """Close the handle; KILL_ON_JOB_CLOSE terminates any stragglers."""
        if self._job:
            self._k.CloseHandle(self._job)
            self._job = None


def _warn_unconfined(reason):
    """Log that the correctness check is about to run unconfined.

    Observability only: the run still proceeds (the child is not failed), so a
    user who trusts the README/UI guarantee that the check "can no longer start
    other processes" sees that the Job Object was not actually in force.
    """
    print(f"Warning: correctness check running unconfined: {reason}", flush=True)


def _confine_process():
    """Return a Job Object for the correctness child, or None when unavailable
    (non-Windows, or if the job could not be created/configured). The runner
    then executes the child unconfined instead of failing."""
    if os.name != "nt":
        return None
    try:
        return _WindowsJob()
    except OSError:
        _warn_unconfined("could not create or configure the Job Object")
        return None


def run_tests_sandboxed(code, timeout=SANDBOX_TIMEOUT):
    """Execute the generated code's unittest cases in a child Python process and
    return a correctness result. Never raises; failures map to `quality_error`.

    The child runs ``python -I`` (isolated mode) with a timeout, a minimal
    environment and a disposable temp working directory, confined in a Windows
    Job Object (``JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 1`` and
    ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE``): the generated code can no longer
    start child processes, and any process it does start is killed when the job
    ends. This is process confinement, not a security sandbox: the code runs
    with the user's own privileges and can still read or write files or open
    sockets. The generated text is passed on stdin, is never written to disk by
    Tokoflux, and only pass/total counts or a short status code are returned.

    Returns ``{"correct", "passed", "total", "quality_error", "confined"}``
    where ``correct`` is True only when all discovered tests pass,
    ``quality_error`` is one of ``"timeout"``, ``"syntax"``, ``"no_tests"``,
    ``"exec"`` (or None on success), and ``confined`` is True only when the
    child actually ran inside the Job Object (False when confinement was
    unavailable or failed — the run still proceeds, unconfined).
    """
    if not isinstance(code, str) or not code.strip():
        return {"correct": None, "passed": None, "total": None,
                "quality_error": "no_tests", "confined": False}
    job = _confine_process()
    confined = False
    with tempfile.TemporaryDirectory() as workdir:
        try:
            process = subprocess.Popen(
                [sys.executable, "-I", "-c", HARNESS],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, cwd=workdir, env=_sandbox_env(),
            )
        except OSError:
            if job:
                job.close()
            return {"correct": None, "passed": None, "total": None,
                    "quality_error": "exec", "confined": False}
        if job:
            if job.assign(process.pid):
                confined = True
            else:
                # e.g. the child is already inside another Job Object (Tokoflux
                # launched from a CI runner, a debugger or Windows Sandbox), so
                # the ACTIVE_PROCESS / KILL_ON_JOB_CLOSE limits are not enforced.
                # The child still runs; we only tell the user it is unconfined.
                _warn_unconfined("could not assign the child process to the Job Object")
        try:
            try:
                stdout, _ = process.communicate(
                    input=code.encode("utf-8", "replace"), timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                return {"correct": None, "passed": None, "total": None,
                        "quality_error": "timeout", "confined": confined}
        finally:
            if job:
                job.close()
    try:
        lines = stdout.decode("utf-8", "replace").strip().splitlines()
        result = json.loads(lines[-1])
    except (ValueError, IndexError):
        return {"correct": None, "passed": None, "total": None,
                "quality_error": "exec", "confined": confined}
    error = result.get("error")
    if error in ("syntax", "no_tests", "exec", "timeout"):
        return {"correct": None, "passed": None, "total": None,
                "quality_error": error, "confined": confined}
    if error:
        return {"correct": None, "passed": None, "total": None,
                "quality_error": "exec", "confined": confined}
    passed, total = result.get("passed", 0), result.get("total", 0)
    return {"correct": bool(total > 0 and passed == total),
            "passed": passed, "total": total, "quality_error": None,
            "confined": confined}


def config():
    """The benchmark options the server accepts, exposed to the frontend so the
    context and repeats selectors are built from this single source of truth."""
    return {
        "contexts": list(ALLOWED_CONTEXTS),
        "default_context": CONTEXT,
        "repeat_min": MIN_REPEATS,
        "repeat_max": MAX_REPEATS,
        "default_repeats": DEFAULT_REPEATS,
        "prompt_max": MAX_PROMPTS,
    }


def parse_selection(data):
    """Validate a benchmark request body and return a normalized selection.

    Accepts an optional `prompts` list (a suite of custom prompts, each validated
    exactly like the single `prompt` field) in addition to the existing single
    `prompt` field. When `prompts` is present it wins and the single `prompt` is
    None; otherwise the single `prompt` (or the in-memory default) is used, keeping
    the public contract stable. Raises ValueError on any invalid field; the HTTP
    handler maps it to a 400.
    """
    models = data["models"]
    mode = data["mode"]
    context = data.get("context", CONTEXT)
    repeats = data.get("repeats", DEFAULT_REPEATS)
    prompts = data.get("prompts")
    if prompts is not None:
        prompts = validate_prompts(prompts)
        prompt = None
    else:
        prompt = data.get("prompt")
        prompt = validate_prompt(prompt) if prompt is not None else PROMPT
    if (not isinstance(models, list) or not 1 <= len(models) <= 2
            or any(not isinstance(model, str) or not model for model in models)
            or len(set(models)) != len(models) or mode not in ("warm", "cold")
            or context not in ALLOWED_CONTEXTS
            or not isinstance(repeats, int) or isinstance(repeats, bool)
            or not MIN_REPEATS <= repeats <= MAX_REPEATS):
        raise ValueError()
    return {"models": models, "mode": mode, "context": context, "repeats": repeats,
            "prompt": prompt, "prompts": prompts}


def bench_error_code(error):
    """Map a mid-run benchmark exception to a short, stable, safe error code.

    The code is the only thing persisted in JOB (and shown to the user); the raw
    exception message — which may contain model output or stack details — is only
    printed to the server console, never stored. Unknown exceptions fall back to
    the generic "benchmark_failed".
    """
    if isinstance(error, sqlite3.Error):
        return "save_failed"
    # json.JSONDecodeError is a ValueError subclass, so it must be checked first:
    # a garbled streaming line is an incomplete response, not an Ollama error.
    if isinstance(error, json.JSONDecodeError):
        return "incomplete_response"
    if isinstance(error, ValueError) and str(error) == "Incomplete Ollama response":
        return "incomplete_response"
    # OSError (Ollama offline / connection dropped / model unloaded mid-run) and
    # ValueError raised for an error packet in the streaming response.
    if isinstance(error, (OSError, ValueError)):
        return "ollama_error"
    return "benchmark_failed"


def benchmark(models, mode, session, context, repeats=1, prompt=PROMPT, prompts=None):
    # A single prompt (the existing path) or a suite of custom prompts. Each item
    # is a (prompt_id, text) pair: 0 is the built-in default prompt (correctness
    # applies), 1..N are the Nth custom prompt (speed-only). The prompt text is
    # only ever sent to Ollama; only the integer id is persisted on each run.
    if prompts is None:
        items = [(0 if prompt == DEFAULT_PROMPT else 1, prompt)]
    else:
        items = [(index, text) for index, text in enumerate(prompts, start=1)]
    options = {"num_ctx": context, "num_predict": MAX_TOKENS, "temperature": 0}
    position = 0
    try:
        for model in models:
            if JOB.get("cancelled"):
                break
            with LOCK:
                JOB.update(model=model)
            request = {"model": model, "options": options, "stream": False}
            # Load (warm) or load-then-unload (cold) the model without generating:
            # num_predict 0 loads the weights and returns immediately instead of
            # running a hidden 2048-token completion before the timed run.
            load_request = {**request, "options": {**options, "num_predict": 0}}
            ollama_json("/api/generate", {**load_request,
                                          "keep_alive": 0 if mode == "cold" else "5m"}, 120)
            for prompt_id, text in items:
                if JOB.get("cancelled"):
                    break
                runs = []
                generated = ""
                truncated = False
                for _ in range(repeats):
                    if JOB.get("cancelled"):
                        break
                    start, first, final = perf_counter(), None, None
                    parts = []
                    request.update(prompt=text, stream=True, keep_alive="5m")
                    with upstream("/api/generate", request, 300) as response:
                        for line in response:
                            packet = json.loads(line)
                            if packet.get("error"):
                                raise ValueError(packet["error"])
                            if packet.get("response"):
                                parts.append(packet["response"])
                            if first is None and (packet.get("response") or packet.get("thinking")):
                                first = round(perf_counter() - start, 3)
                            if packet.get("done"):
                                final = packet
                                break
                    if final is None:
                        raise ValueError("Incomplete Ollama response")
                    # `total` measures only the model's response: it is captured the
                    # moment streaming ends (the `done` packet), before the
                    # correctness sandbox runs (up to SANDBOX_TIMEOUT), so sandbox
                    # time is excluded from the speed metric (#13).
                    elapsed = round(perf_counter() - start, 3)
                    if not generated:
                        generated = "".join(parts)
                        # `generated` is the text of the first repeat; its `done_reason`
                        # decides whether that text was cut off by the output limit.
                        truncated = final.get("done_reason") == "length"
                    try:
                        active = next((item for item in ollama_json("/api/ps")["models"]
                                       if item["name"] == model), {})
                    except (OSError, ValueError, KeyError):
                        active = {}
                    size, vram = active.get("size"), active.get("size_vram")
                    prompt_tokens = final.get("prompt_eval_count")
                    cached = final.get("prompt_eval_cached_count")
                    # Ollama versions exposing a separate cache counter report newly evaluated
                    # tokens in prompt_eval_count. Legacy versions expose only that count.
                    runs.append({
                        "date": datetime.now(timezone.utc).isoformat(), "model": model,
                        "mode": mode, "first": first, "total": elapsed,
                        "load": round(final["load_duration"] / 1e9, 3) if "load_duration" in final else None,
                        "prompt": rate(prompt_tokens, final.get("prompt_eval_duration")),
                        "decode": rate(final.get("eval_count"), final.get("eval_duration")),
                        "cached": cached, "gpu": round(100 * vram / size) if size and vram is not None else None,
                        "context": active.get("context_length"), "tokens": final.get("eval_count"),
                        "stop": final.get("done_reason"), "prompt_id": prompt_id,
                    })
                    # Cold mode: unload the model after the timed run (and after the
                    # /api/ps read that needs it resident) so the next repeat — and the
                    # next model — starts from a genuine cold state (#40). The warm
                    # preload keep_alive "5m" already leaves it resident, so warm mode
                    # is unaffected.
                    if mode == "cold":
                        ollama_json("/api/generate", {**load_request, "keep_alive": 0}, 120)
                # Correctness applies only to the built-in coding prompt (prompt_id 0);
                # custom prompts are speed-only. The generated text is effectively
                # identical across repeats (temperature 0, same prompt and context), so
                # it is checked once per model per prompt (#18) and the same result is
                # recorded on every repeat's run.
                # The generated text is executed in a child process with limited isolation
                # (not a security sandbox); only the pass/total result is persisted, never
                # the text.
                # A length-truncated answer is inconclusive, not a correctness failure:
                # skip the sandbox and record no quality verdict so the UI shows only the
                # "limit reached" warning (#31).
                # `runs` guards the case where the benchmark was cancelled before the
                # first repeat finished: there is no generated text to check.
                quality = (run_tests_sandboxed(generated)
                           if (prompt_id == 0 and not truncated and runs) else None)
                for run in runs:
                    run["quality"] = quality
                    save(run, session, position)
                    position += 1
        with LOCK:
            if JOB.get("cancelled"):
                JOB.update(status="cancelled", model=None)
            else:
                JOB.update(status="complete", model=None)
    except Exception as error:
        print(f"Benchmark error: {error}", flush=True)
        with LOCK:
            JOB.update(status="error", error=bench_error_code(error))


class Handler(SimpleHTTPRequestHandler):
    def json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def valid_host(self):
        return self.headers.get("Host") in {
            f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"
        }

    def list_directory(self, path):
        self.send_error(404)
        return None

    def do_GET(self):
        if not self.valid_host():
            return self.send_error(403)
        path = urlsplit(self.path).path
        if path == "/api/health":
            return self.json({"app": "Tokoflux", "version": VERSION})
        if path == "/api/config":
            return self.json(config())
        if path == "/api/prompt":
            return self.json({"prompt": PROMPT, "default": DEFAULT_PROMPT})
        if path == "/api/status":
            try:
                models = ollama_models()
                running = ollama_json("/api/ps")["models"]
                return self.json({"online": True, "models": models, "running": running})
            except (OSError, ValueError, KeyError):
                return self.json({"online": False, "models": [], "running": []})
        if path == "/api/benchmarks":
            with LOCK:
                job = JOB.copy()
            return self.json({"job": job, "runs": history()})
        return super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/shutdown":
            if not self.valid_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
                return self.json({"error": "invalid_origin"}, 403)
            self.json({"stopping": True})
            Timer(0.3, shutdown_server).start()
            return
        if path == "/api/history/clear":
            if not self.valid_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
                return self.json({"error": "invalid_origin"}, 403)
            clear_history()
            return self.json({"cleared": True})
        if path == "/api/prompt":
            if not self.valid_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
                return self.json({"error": "invalid_origin"}, 403)
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_PROMPT_LENGTH + 4096:
                    raise ValueError()
                data = json.loads(self.rfile.read(length))
                prompt = validate_prompt(data["prompt"])
            except (ValueError, KeyError, TypeError):
                return self.json({"error": "invalid_prompt"}, 400)
            global PROMPT
            PROMPT = prompt
            return self.json({"prompt": PROMPT})
        if path == "/api/prompt/reset":
            if not self.valid_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
                return self.json({"error": "invalid_origin"}, 403)
            PROMPT = DEFAULT_PROMPT
            return self.json({"prompt": PROMPT, "default": DEFAULT_PROMPT})
        if path == "/api/benchmarks/cancel":
            if not self.valid_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
                return self.json({"error": "invalid_origin"}, 403)
            with LOCK:
                JOB["cancelled"] = True
            return self.json({"cancelled": True})
        if path != "/api/benchmarks":
            return self.json({"error": "not_found"}, 404)
        if not self.valid_host() or self.headers.get("Origin") != f"http://{self.headers.get('Host')}":
            return self.json({"error": "invalid_origin"}, 403)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY_LENGTH:
                raise ValueError()
            data = json.loads(self.rfile.read(length))
            selection = parse_selection(data)
        except (ValueError, KeyError, TypeError):
            return self.json({"error": "invalid_selection"}, 400)
        models, mode, context, repeats = (selection["models"], selection["mode"],
                                          selection["context"], selection["repeats"])
        with LOCK:
            if JOB["status"] == "running":
                return self.json({"error": "already_running"}, 409)
            try:
                installed = set(installed_models())
            except (OSError, ValueError, KeyError):
                return self.json({"error": "ollama_offline"}, 503)
            if not set(models) <= installed:
                return self.json({"error": "model_missing"}, 400)
            JOB.update(status="running", model=models[0], error=None, cancelled=False)
            if selection["prompts"] is not None:
                Thread(target=benchmark, args=(models, mode, str(uuid.uuid4()), context, repeats),
                       kwargs={"prompts": selection["prompts"]}, daemon=True).start()
            else:
                Thread(target=benchmark, args=(models, mode, str(uuid.uuid4()), context, repeats,
                                               selection["prompt"]), daemon=True).start()
        return self.json({"accepted": True}, 202)

    def log_message(self, fmt, *args):
        if not self.path.startswith("/api/"):
            super().log_message(fmt, *args)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    if not (DIST / "index.html").is_file():
        raise SystemExit("Frontend build missing. Run npm ci and npm run build in frontend.")
    with closing(connect()) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        migrate(db)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=str(DIST)))
    except OSError:
        try:
            with OPENER.open(url + "/api/health", timeout=2) as response:
                already_running = json.load(response).get("app") == "Tokoflux"
        except (OSError, ValueError):
            already_running = False
        if not already_running:
            raise SystemExit(f"Port {args.port} is unavailable.")
        if not args.no_browser:
            webbrowser.open(url)
        return
    global SERVER
    SERVER = server
    print(f"Tokoflux · {url}", flush=True)
    if not args.no_browser:
        Timer(0.25, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    print("Tokoflux arrestato.", flush=True)


if __name__ == "__main__":
    main()
