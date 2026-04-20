"""Shared pytest fixtures for xlua-decompiler tests."""

from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"

# Synthetic xLua body used across the test suite.
# xLua layout: ``?@<path>`` + ``\x80\x80\x00`` + nupval + maxstacksize + rest.
# Values are arbitrary since the conversion only reshapes framing bytes and
# does not interpret the bytecode instructions themselves.
_XLUA_SOURCE_PATH = b"demo/script.lua"
_XLUA_MARKER = bytes([0x80, 0x80, 0x00])
_XLUA_NUPVAL = 0x01
_XLUA_MAXSTACKSIZE = 0x04
_XLUA_REMAINDER = (
    b"\x82"  # DumpSize sizecode = 2
    b"\x00\x00\x00\x00"  # instruction 1
    b"\x01\x00\x00\x00"  # instruction 2
    b"\x80"  # 0 constants
    b"\x80"  # 0 upvalues
    b"\x80"  # 0 protos
    b"\x80"  # 0 line info
    b"\x80"  # 0 abs line info
    b"\x80"  # 0 local vars
    b"\x80"  # 0 upvalue names
)


@pytest.fixture
def xlua_bytes() -> bytes:
    """Synthetic xLua bytecode blob suitable for conversion tests."""
    return (
        b"?@"
        + _XLUA_SOURCE_PATH
        + _XLUA_MARKER
        + bytes([_XLUA_NUPVAL, _XLUA_MAXSTACKSIZE])
        + _XLUA_REMAINDER
    )


@pytest.fixture
def xlua_file(tmp_path: Path, xlua_bytes: bytes) -> Path:
    """Write the synthetic xLua blob to a temp file and return its path."""
    path = tmp_path / "sample.lua"
    path.write_bytes(xlua_bytes)
    return path


@pytest.fixture
def plaintext_lua(tmp_path: Path) -> Path:
    """Plain-text Lua data table that should be skipped by the converter."""
    path = tmp_path / "data_table.lua"
    path.write_text("local data = { [1] = 'hello' }\n", encoding="utf-8")
    return path
