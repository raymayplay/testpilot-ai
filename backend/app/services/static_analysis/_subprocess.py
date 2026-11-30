"""Hardened subprocess invocation for external *static* analysers.

Ruff and Pylint only read source text — they never import or execute it —
so they may run on the host. They still receive untrusted input, so every
invocation is defensive:

* argument vector only (``shell=False``), never string interpolation;
* a hard wall-clock timeout;
* a scrubbed environment: no inherited credentials, tokens, proxies,
  ``PYTHONPATH`` or tool config variables (e.g. ``PYLINTRC``);
* an isolated, throw-away working directory so no project configuration
  files are discovered from the caller's location.

Executing *user code* (tests) is a different trust level and is handled by
the Docker sandbox in a later milestone — never by this module.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

_ALLOWED_ENV_KEYS = ("PATH", "SYSTEMROOT", "TMPDIR", "TEMP", "TMP")


@dataclass(frozen=True, slots=True)
class ProcessOutput:
    """Captured result of a finished process."""

    returncode: int
    stdout: str
    stderr: str


class ToolTimeoutError(Exception):
    """The external tool exceeded its time budget."""


def scrubbed_env(home: Path) -> dict[str, str]:
    """Minimal environment for analyser subprocesses."""
    env = {key: os.environ[key] for key in _ALLOWED_ENV_KEYS if key in os.environ}
    env.update(
        {
            "HOME": str(home),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONNOUSERSITE": "1",
            "PYTHONSAFEPATH": "1",
            "PYTHONIOENCODING": "utf-8",
            "NO_COLOR": "1",
        }
    )
    return env


def run_tool(
    argv: list[str],
    *,
    cwd: Path,
    timeout: float,
    stdin: str | None = None,
) -> ProcessOutput:
    """Run ``argv`` with a scrubbed environment and a timeout.

    Raises:
        ToolTimeoutError: if the process does not finish within ``timeout``.
        OSError: if the executable cannot be started.
    """
    try:
        completed = subprocess.run(
            argv,
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=cwd,
            env=scrubbed_env(cwd),
            timeout=timeout,
            check=False,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ToolTimeoutError(f"{Path(argv[0]).name} timed out after {timeout:.0f}s") from exc
    return ProcessOutput(completed.returncode, completed.stdout, completed.stderr)
