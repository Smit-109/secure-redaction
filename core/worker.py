"""Isolated subprocess worker execution with resource limits and sanitized env."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

from core.errors import ErrorCode, RedactionError
from core.limits import DEFAULT_LIMITS, ResourceLimits


def _sanitized_env() -> dict[str, str]:
    """Minimal environment preventing proxy/network leakage and arbitrary library injection."""
    env: dict[str, str] = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LC_ALL": "C.UTF-8",
        "LANG": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        # Disable network proxies and force offline ONNX/HF caches if any library checks
        "NO_PROXY": "*",
        "no_proxy": "*",
        "HTTP_PROXY": "",
        "HTTPS_PROXY": "",
        "http_proxy": "",
        "https_proxy": "",
    }
    if "VIRTUAL_ENV" in os.environ:
        env["VIRTUAL_ENV"] = os.environ["VIRTUAL_ENV"]
    return env


def _preexec_limits(limits: ResourceLimits, apply_as_limit: bool) -> Any:
    """Return a preexec_fn for POSIX subprocesses enforcing CPU/FSIZE/(optional)AS limits."""
    if os.name != "posix":
        return None

    import resource

    def _apply() -> None:
        # New session isolates process group for clean timeout kill
        os.setsid()
        resource.setrlimit(resource.RLIMIT_CPU, (limits.worker_cpu_sec, limits.worker_cpu_sec))
        resource.setrlimit(resource.RLIMIT_FSIZE, (limits.worker_fsize_bytes, limits.worker_fsize_bytes))
        if apply_as_limit:
            try:
                soft, hard = resource.getrlimit(resource.RLIMIT_AS)
                target = limits.worker_memory_bytes
                if hard != resource.RLIM_INFINITY:
                    target = min(target, hard)
                resource.setrlimit(resource.RLIMIT_AS, (target, hard))
            except (OSError, ValueError):
                pass

    return _apply


def sandbox_capabilities() -> dict[str, object]:
    """Report OS-level isolation capabilities honestly."""
    is_posix = os.name == "posix"
    return {
        "platform": platform.system(),
        "posix_rlimits": is_posix,
        "network_disabled_at_os_layer": False,  # App-level env isolation unless containerized
        "read_only_quarantine": True,
        "private_workdir": True,
    }


def run_isolated_subprocess(
    cmd: list[str],
    *,
    cwd: Path,
    limits: ResourceLimits = DEFAULT_LIMITS,
    timeout_sec: int | None = None,
    apply_as_limit: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    """Execute a command with shell=False, sanitized env, timeout, and POSIX rlimits."""
    timeout = timeout_sec or limits.worker_timeout_sec
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=_sanitized_env(),
            capture_output=True,
            shell=False,
            timeout=timeout,
            preexec_fn=_preexec_limits(limits, apply_as_limit=apply_as_limit),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RedactionError(
            ErrorCode.WORKER_TIMEOUT,
            f"Isolated worker timed out after {timeout}s",
            details={"timeout_sec": timeout},
        ) from exc
    except OSError as exc:
        raise RedactionError(
            ErrorCode.WORKER_FAILED,
            f"Failed to launch isolated worker: {exc}",
        ) from exc
    return proc


def run_python_worker(
    module: str,
    payload: dict[str, Any],
    *,
    cwd: Path,
    limits: ResourceLimits = DEFAULT_LIMITS,
    timeout_sec: int | None = None,
    apply_as_limit: bool = False,
) -> dict[str, Any]:
    """Run a repository Python worker module in an isolated subprocess via stdin/stdout JSON."""
    repo_root = str(Path(__file__).resolve().parent.parent)
    env = _sanitized_env()
    existing_pp = os.environ.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{repo_root}:{existing_pp}" if existing_pp else repo_root
    timeout = timeout_sec or limits.worker_timeout_sec
    try:
        proc = subprocess.run(
            [sys.executable, "-m", module],
            input=json.dumps(payload).encode("utf-8"),
            cwd=str(cwd),
            env=env,
            capture_output=True,
            shell=False,
            timeout=timeout,
            preexec_fn=_preexec_limits(limits, apply_as_limit=apply_as_limit),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RedactionError(
            ErrorCode.WORKER_TIMEOUT,
            f"Worker module {module} timed out after {timeout}s",
        ) from exc
    except OSError as exc:
        raise RedactionError(
            ErrorCode.WORKER_FAILED,
            f"Failed to launch worker module {module}: {exc}",
        ) from exc

    if proc.returncode != 0:
        # Attempt structured error decode without logging untrusted file content
        try:
            err_obj = json.loads(proc.stdout.decode("utf-8", errors="replace"))
            if isinstance(err_obj, dict) and "error_code" in err_obj:
                raise RedactionError(
                    ErrorCode(err_obj["error_code"]),
                    str(err_obj.get("message", "Worker failed")),
                    details=err_obj.get("details") if isinstance(err_obj.get("details"), dict) else {},
                )
        except (ValueError, KeyError):
            pass
        raise RedactionError(
            ErrorCode.WORKER_FAILED,
            f"Worker {module} exited with code {proc.returncode}",
            details={"returncode": proc.returncode},
        )

    try:
        result = json.loads(proc.stdout.decode("utf-8"))
    except ValueError as exc:
        raise RedactionError(
            ErrorCode.WORKER_FAILED,
            f"Worker {module} returned invalid JSON",
        ) from exc
    if not isinstance(result, dict):
        raise RedactionError(ErrorCode.WORKER_FAILED, f"Worker {module} returned non-object JSON")
    return result
