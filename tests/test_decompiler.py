"""Unit tests for the unluac subprocess wrapper."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import patch

from xlua_decompiler.decompiler import DecompileResult, decompile_file, ensure_typemap
from xlua_decompiler.typemap import XLUA_TYPEMAP


class _CompletedProcess:
    def __init__(self, returncode: int, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class TestDecompileResult:
    def test_truthy_when_ok(self) -> None:
        assert bool(DecompileResult(True, "")) is True

    def test_falsy_when_not_ok(self) -> None:
        assert bool(DecompileResult(False, "oops")) is False

    def test_unpacks_as_tuple(self) -> None:
        ok, err = DecompileResult(True, "x")
        assert ok is True
        assert err == "x"


class TestDecompileFile:
    def test_writes_stdout_on_success(self, tmp_path: Path) -> None:
        out = tmp_path / "out.lua"

        def fake_run(*_args: Any, **_kwargs: Any) -> _CompletedProcess:
            return _CompletedProcess(0, stdout="-- decompiled\nreturn 1\n")

        with patch("xlua_decompiler.decompiler.subprocess.run", side_effect=fake_run):
            result = decompile_file(tmp_path / "in.luac", out, "unluac.jar")

        assert result.ok is True
        assert out.read_text(encoding="utf-8").startswith("-- decompiled")

    def test_propagates_stderr_on_non_zero_exit(self, tmp_path: Path) -> None:
        def fake_run(*_args: Any, **_kwargs: Any) -> _CompletedProcess:
            return _CompletedProcess(1, stderr="parse error")

        with patch("xlua_decompiler.decompiler.subprocess.run", side_effect=fake_run):
            result = decompile_file(tmp_path / "in.luac", tmp_path / "out.lua", "unluac.jar")

        assert result.ok is False
        assert "parse error" in result.error

    def test_empty_stdout_reported_as_error(self, tmp_path: Path) -> None:
        def fake_run(*_args: Any, **_kwargs: Any) -> _CompletedProcess:
            return _CompletedProcess(0, stdout="   \n")

        with patch("xlua_decompiler.decompiler.subprocess.run", side_effect=fake_run):
            result = decompile_file(tmp_path / "in.luac", tmp_path / "out.lua", "unluac.jar")

        assert result.ok is False
        assert "empty" in result.error

    def test_timeout_returns_friendly_error(self, tmp_path: Path) -> None:
        def fake_run(*_args: Any, **_kwargs: Any) -> _CompletedProcess:
            raise subprocess.TimeoutExpired(cmd="java", timeout=1)

        with patch("xlua_decompiler.decompiler.subprocess.run", side_effect=fake_run):
            result = decompile_file(
                tmp_path / "in.luac", tmp_path / "out.lua", "unluac.jar", timeout=1
            )

        assert result.ok is False
        assert "timeout" in result.error

    def test_file_not_found_when_java_missing(self, tmp_path: Path) -> None:
        def fake_run(*_args: Any, **_kwargs: Any) -> _CompletedProcess:
            raise FileNotFoundError("java")

        with patch("xlua_decompiler.decompiler.subprocess.run", side_effect=fake_run):
            result = decompile_file(tmp_path / "in.luac", tmp_path / "out.lua", "unluac.jar")

        assert result.ok is False
        assert "not found" in result.error

    def test_typemap_argument_is_passed(self, tmp_path: Path) -> None:
        captured: dict[str, Any] = {}

        def fake_run(cmd: list[str], **_kwargs: Any) -> _CompletedProcess:
            captured["cmd"] = cmd
            return _CompletedProcess(0, stdout="return 1\n")

        with patch("xlua_decompiler.decompiler.subprocess.run", side_effect=fake_run):
            decompile_file(
                tmp_path / "in.luac",
                tmp_path / "out.lua",
                "unluac.jar",
                typemap="typemap.txt",
            )

        assert "--typemap" in captured["cmd"]
        assert "typemap.txt" in captured["cmd"]


class TestEnsureTypemap:
    def test_creates_file_if_missing(self, tmp_path: Path) -> None:
        target = tmp_path / "xlua_typemap.txt"
        ensure_typemap(target)
        assert target.exists()
        assert target.read_text(encoding="utf-8") == XLUA_TYPEMAP

    def test_does_not_overwrite_existing(self, tmp_path: Path) -> None:
        target = tmp_path / "xlua_typemap.txt"
        target.write_text("custom content", encoding="utf-8")
        ensure_typemap(target)
        assert target.read_text(encoding="utf-8") == "custom content"
