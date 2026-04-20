"""Wrapper around the unluac Java decompiler.

unluac is run as a subprocess (``java -jar unluac.jar ...``) because it is
distributed as a JAR. The wrapper centralizes timeout handling, typemap
argument construction, and stdout capture.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from xlua_decompiler.typemap import write_default_typemap

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 60


class DecompileResult:
    """Outcome of a single unluac invocation."""

    __slots__ = ("ok", "error")

    def __init__(self, ok: bool, error: str = "") -> None:
        self.ok = ok
        self.error = error

    def __bool__(self) -> bool:
        return self.ok

    def __iter__(self):  # type: ignore[no-untyped-def]
        # Backwards-compat: legacy callers unpack as ``ok, err = ...``.
        yield self.ok
        yield self.error


def decompile_file(
    luac_path: Path,
    output_path: Path,
    unluac_jar: str | Path,
    typemap: str | Path | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    java_bin: str = "java",
) -> DecompileResult:
    """Decompile a Lua 5.4 binary using unluac. Return a `DecompileResult`.

    Parameters:
        luac_path: Input standard Lua 5.4 binary file.
        output_path: Output .lua source file. Parent dirs are created.
        unluac_jar: Path to unluac.jar.
        typemap: Optional path to a unluac typemap file.
        timeout: Subprocess timeout in seconds.
        java_bin: Path to the ``java`` executable (override for tests/containers).
    """
    cmd: list[str] = [java_bin, "-jar", str(unluac_jar)]
    if typemap:
        cmd.extend(["--typemap", str(typemap)])
    cmd.append(str(luac_path))

    try:
        proc = subprocess.run(  # noqa: S603 - user-controlled arguments are required
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return DecompileResult(False, f"timeout after {timeout}s")
    except FileNotFoundError as exc:
        return DecompileResult(False, f"{java_bin} not found: {exc}")
    except OSError as exc:
        return DecompileResult(False, f"subprocess error: {exc}")

    if proc.returncode != 0:
        return DecompileResult(False, (proc.stderr or "unluac failed")[:300])
    if not proc.stdout.strip():
        return DecompileResult(False, "unluac produced empty output")

    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(proc.stdout, encoding="utf-8")
    except OSError as exc:
        return DecompileResult(False, f"cannot write {output_path}: {exc}")
    return DecompileResult(True, "")


def ensure_typemap(path: Path) -> Path:
    """Create the default xLua typemap at ``path`` if missing.

    Returns the same path. Thin wrapper around
    :func:`xlua_decompiler.typemap.write_default_typemap`.
    """
    return write_default_typemap(path)
