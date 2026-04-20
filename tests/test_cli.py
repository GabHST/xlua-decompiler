"""Smoke tests for the CLI surface."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from xlua_decompiler import __version__
from xlua_decompiler.cli import build_parser, main
from xlua_decompiler.decompiler import DecompileResult


def test_version_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_help_exits_zero() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == 0


def test_parser_requires_command() -> None:
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([])


def test_convert_happy_path(xlua_file: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.luac"
    rc = main(["convert", str(xlua_file), "-o", str(out)])
    assert rc == 0
    assert out.exists()


def test_convert_rejects_missing_input(tmp_path: Path) -> None:
    rc = main(["convert", str(tmp_path / "nope.lua"), "-o", str(tmp_path / "out.luac")])
    assert rc == 1


def test_convert_refuses_overwrite_by_default(xlua_file: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.luac"
    out.write_bytes(b"existing")
    rc = main(["convert", str(xlua_file), "-o", str(out)])
    assert rc == 1
    assert out.read_bytes() == b"existing"


def test_convert_with_overwrite(xlua_file: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.luac"
    out.write_bytes(b"existing")
    rc = main(["convert", str(xlua_file), "-o", str(out), "--overwrite"])
    assert rc == 0
    assert out.read_bytes() != b"existing"


def test_decompile_fails_without_unluac(xlua_file: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.lua"
    rc = main(
        [
            "decompile",
            str(xlua_file),
            "-o",
            str(out),
            "--unluac",
            str(tmp_path / "missing.jar"),
        ]
    )
    assert rc == 1


def test_batch_requires_directory(tmp_path: Path) -> None:
    fake_jar = tmp_path / "u.jar"
    fake_jar.write_bytes(b"PK\x03\x04")
    rc = main(
        [
            "batch",
            str(tmp_path / "doesnotexist"),
            "--unluac",
            str(fake_jar),
            "--no-progress",
        ]
    )
    assert rc == 1


def test_decompile_invokes_unluac_with_typemap(xlua_file: Path, tmp_path: Path) -> None:
    jar = tmp_path / "unluac.jar"
    jar.write_bytes(b"PK\x03\x04")
    typemap = tmp_path / "xlua_typemap.txt"
    captured: dict[str, Any] = {}

    def fake_decompile(
        luac_path: Path,
        output_path: Path,
        unluac_jar: Any,
        typemap: Any = None,
        timeout: int = 60,
        java_bin: str = "java",
    ) -> DecompileResult:
        captured["typemap"] = typemap
        output_path.write_text("return 1\n", encoding="utf-8")
        return DecompileResult(True, "")

    with patch("xlua_decompiler.cli.decompile_file", side_effect=fake_decompile):
        rc = main(
            [
                "decompile",
                str(xlua_file),
                "-o",
                str(tmp_path / "out.lua"),
                "--unluac",
                str(jar),
                "--typemap",
                str(typemap),
            ]
        )

    assert rc == 0
    assert str(typemap) in str(captured["typemap"])
    assert typemap.exists()  # auto-created by ensure_typemap


def test_batch_smoke(xlua_file: Path, tmp_path: Path) -> None:
    jar = tmp_path / "unluac.jar"
    jar.write_bytes(b"PK\x03\x04")

    input_dir = tmp_path / "inputs"
    input_dir.mkdir()
    # Two files: the real xlua fixture and a copy so we exercise the loop.
    (input_dir / "a.lua").write_bytes(xlua_file.read_bytes())
    (input_dir / "b.lua").write_bytes(xlua_file.read_bytes())

    def fake_decompile(
        luac_path: Path,
        output_path: Path,
        unluac_jar: Any,
        typemap: Any = None,
        timeout: int = 60,
        java_bin: str = "java",
    ) -> DecompileResult:
        output_path.write_text("-- fake\nreturn 1\n", encoding="utf-8")
        return DecompileResult(True, "")

    with patch("xlua_decompiler.cli.decompile_file", side_effect=fake_decompile):
        rc = main(
            [
                "batch",
                str(input_dir),
                "-o",
                str(tmp_path / "out"),
                "--converted",
                str(tmp_path / "conv"),
                "--unluac",
                str(jar),
                "--typemap",
                str(tmp_path / "typemap.txt"),
                "--no-progress",
                "-j",
                "2",
            ]
        )

    assert rc == 0
    out_files = list((tmp_path / "out").glob("*.dec.lua"))
    assert len(out_files) == 2
