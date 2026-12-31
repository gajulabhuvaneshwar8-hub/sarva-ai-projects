"""Standalone, zero-dependency HTTP sandbox worker for SarvaAI Python execution.

MUST run inside a hardened, unprivileged, internet-isolated container:
  --user 10002:10002
  --read-only
  --tmpfs /tmp:size=16m,nosuid,nodev
  --cap-drop ALL
  --security-opt no-new-privileges
  --cpus 0.5
  --memory 256m
  --pids-limit 32
  Docker network with `internal: true` (zero outbound internet access)
"""

import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid

MAX_CODE_BYTES = 32_768
MAX_TIMEOUT_SECONDS = int(os.environ.get("SANDBOX_MAX_TIMEOUT_SECONDS", "10"))
DEFAULT_MEMORY_MB = int(os.environ.get("SANDBOX_MAX_MEMORY_MB", "256"))
DEFAULT_OUTPUT_BYTES = int(os.environ.get("SANDBOX_MAX_OUTPUT_BYTES", "65536"))
DEFAULT_MAX_PROCS = int(os.environ.get("SANDBOX_MAX_PROCS", "16"))
DEFAULT_MAX_FILE_BYTES = int(os.environ.get("SANDBOX_MAX_FILE_BYTES", "1048576"))
AUTH_TOKEN = os.environ.get("SANDBOX_AUTH_TOKEN", "").strip()
PORT = int(os.environ.get("PORT", "8080"))

_PATH_SANITIZE_RE = re.compile(r"/tmp/sbx_[A-Za-z0-9_]+")


def _sanitize_output(raw: bytes, max_bytes: int) -> tuple[str, bool]:
    truncated = len(raw) > max_bytes
    clipped = raw[:max_bytes]
    text = clipped.decode("utf-8", errors="replace")
    text = _PATH_SANITIZE_RE.sub("<sandbox>", text)
    return text, truncated


def _make_rlimit_preexec(timeout_s: int, mem_mb: int):
    """Apply POSIX resource limits inside the isolated Linux child process."""

    def _apply() -> None:
        if sys.platform == "win32":
            return
        import resource

        mem_bytes = mem_mb * 1024 * 1024
        # Soft limit sends SIGXCPU at timeout_s (distinguishable from SIGKILL OOM);
        # hard limit (+1s) remains as a backstop if user code ignores SIGXCPU.
        resource.setrlimit(resource.RLIMIT_CPU, (timeout_s, timeout_s + 1))
        resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
        resource.setrlimit(resource.RLIMIT_FSIZE, (DEFAULT_MAX_FILE_BYTES, DEFAULT_MAX_FILE_BYTES))
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if hasattr(resource, "RLIMIT_NPROC"):
            resource.setrlimit(resource.RLIMIT_NPROC, (DEFAULT_MAX_PROCS, DEFAULT_MAX_PROCS))
        os.setsid()

    return _apply


def execute_python_isolated(
    code: str,
    timeout_s: int,
    mem_mb: int,
    max_output_bytes: int,
) -> dict:
    exec_id = str(uuid.uuid4())
    start = time.perf_counter()

    with tempfile.TemporaryDirectory(prefix="sbx_") as tmpdir:
        script_path = os.path.join(tmpdir, "main.py")
        with open(script_path, "w", encoding="utf-8") as handle:
            handle.write(code)

        # Strict empty environment — ZERO backend or container secrets inherited
        safe_env = {
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONUNBUFFERED": "1",
            "HOME": tmpdir,
            "TMPDIR": tmpdir,
        }

        proc: subprocess.Popen | None = None
        try:
            proc = subprocess.Popen(
                [sys.executable, "-I", "-S", script_path],
                cwd=tmpdir,
                env=safe_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                preexec_fn=_make_rlimit_preexec(timeout_s, mem_mb) if sys.platform != "win32" else None,
            )
            raw_out, raw_err = proc.communicate(timeout=timeout_s)
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            stdout, out_trunc = _sanitize_output(raw_out, max_output_bytes)
            stderr, err_trunc = _sanitize_output(raw_err, max_output_bytes)
            exit_code = proc.returncode

            sigxcpu = getattr(signal, "SIGXCPU", None)
            if exit_code == 0:
                status = "completed"
            elif sigxcpu is not None and exit_code == -sigxcpu:
                status = "timeout"
                stderr = stderr or f"Execution exceeded timeout limit ({timeout_s}s)."
            elif "MemoryError" in stderr or exit_code == -9:
                status = "memory_limit"
            elif "SyntaxError" in stderr:
                status = "syntax_error"
            else:
                status = "runtime_error"

            return {
                "execution_id": exec_id,
                "status": status,
                "stdout": stdout,
                "stderr": stderr,
                "exit_code": exit_code,
                "execution_time_ms": elapsed_ms,
                "language": "python",
                "truncated": out_trunc or err_trunc,
            }
        except subprocess.TimeoutExpired:
            if proc is not None:
                try:
                    if sys.platform != "win32":
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    else:
                        proc.kill()
                except ProcessLookupError:
                    pass
                raw_out, raw_err = proc.communicate()
            else:
                raw_out, raw_err = b"", b""
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            stdout, out_trunc = _sanitize_output(raw_out, max_output_bytes)
            stderr, err_trunc = _sanitize_output(raw_err, max_output_bytes)
            return {
                "execution_id": exec_id,
                "status": "timeout",
                "stdout": stdout,
                "stderr": stderr or f"Execution exceeded timeout limit ({timeout_s}s).",
                "exit_code": None,
                "execution_time_ms": elapsed_ms,
                "language": "python",
                "truncated": out_trunc or err_trunc,
            }


def _parse_bounded_int(
    payload: dict,
    field_name: str,
    default: int,
    *,
    min_val: int,
    max_val: int,
) -> int:
    """Strictly parse and bound an optional integer execution parameter."""
    if field_name not in payload:
        return default
    raw = payload[field_name]
    if raw is None or isinstance(raw, bool) or not isinstance(raw, int):
        raise ValueError(f"'{field_name}' must be an integer between {min_val} and {max_val}.")
    if raw < min_val or raw > max_val:
        raise ValueError(f"'{field_name}' must be between {min_val} and {max_val}.")
    return raw


class SandboxHandler(BaseHTTPRequestHandler):
    # Applied by StreamRequestHandler.setup() to every accepted client connection.
    timeout = 5

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        # Suppress default request logging to avoid leaking submitted code or tokens
        return

    def _drain_small_body(self) -> bool:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return True
        if 0 < length <= MAX_CODE_BYTES + 4096:
            try:
                self.rfile.read(length)
            except (TimeoutError, OSError):
                self.close_connection = True
                return False
        return True

    def _send_json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/health":
            self._send_json(200, {"status": "ok", "languages": ["python"]})
            return
        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/execute":
            if not self._drain_small_body():
                return
            self._send_json(404, {"error": "Not found"})
            return

        if not AUTH_TOKEN:
            if not self._drain_small_body():
                return
            self._send_json(503, {"error": "Sandbox authentication is not configured."})
            return

        auth_header = self.headers.get("Authorization", "")
        expected = f"Bearer {AUTH_TOKEN}"
        if not hmac.compare_digest(auth_header, expected):
            if not self._drain_small_body():
                return
            self._send_json(401, {"error": "Unauthorized"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length"})
            return

        if length <= 0 or length > MAX_CODE_BYTES + 4096:
            self._send_json(413, {"error": "Payload too large or empty"})
            return

        try:
            raw_body = self.rfile.read(length)
        except (TimeoutError, OSError):
            self.close_connection = True
            return

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "Invalid JSON body"})
            return

        language = str(payload.get("language", "")).strip().lower()
        code = payload.get("code")
        if language != "python":
            self._send_json(400, {"error": "Unsupported language. Only 'python' is enabled."})
            return
        if not isinstance(code, str) or not code.strip():
            self._send_json(400, {"error": "Code must be a non-empty string."})
            return
        if len(code.encode("utf-8")) > MAX_CODE_BYTES:
            self._send_json(413, {"error": f"Code exceeds {MAX_CODE_BYTES} byte limit."})
            return

        try:
            timeout_s = _parse_bounded_int(
                payload, "timeout_seconds", MAX_TIMEOUT_SECONDS, min_val=1, max_val=MAX_TIMEOUT_SECONDS
            )
            mem_mb = _parse_bounded_int(
                payload, "max_memory_mb", DEFAULT_MEMORY_MB, min_val=64, max_val=DEFAULT_MEMORY_MB
            )
            max_out = _parse_bounded_int(
                payload, "max_output_bytes", DEFAULT_OUTPUT_BYTES, min_val=1024, max_val=DEFAULT_OUTPUT_BYTES
            )
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return

        result = execute_python_isolated(code, timeout_s, mem_mb, max_out)
        self._send_json(200, result)


def main() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), SandboxHandler)
    server.serve_forever()


if __name__ == "__main__":
    main()
