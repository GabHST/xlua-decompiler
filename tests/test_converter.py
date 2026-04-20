"""Unit tests for the pure conversion layer."""

from __future__ import annotations

from pathlib import Path

import pytest

from xlua_decompiler import (
    LUA54_HEADER,
    XLUA_MARKER,
    convert,
    convert_file,
    extract_source_path,
    is_xlua_bytecode,
    write_size,
)
from xlua_decompiler.converter import ConversionError


class TestWriteSize:
    def test_zero_encodes_as_single_byte_with_msb(self) -> None:
        assert write_size(0) == b"\x80"

    def test_small_value_single_byte(self) -> None:
        # 1 -> [0x01 | 0x80] = 0x81
        assert write_size(1) == b"\x81"

    def test_127_boundary_single_byte(self) -> None:
        assert write_size(127) == bytes([0x7F | 0x80])

    def test_128_spans_two_bytes(self) -> None:
        # 128 -> [0x01, 0x00] -> MSB on 0x00 -> [0x01, 0x80]
        assert write_size(128) == b"\x01\x80"

    def test_big_value_round_trip(self) -> None:
        encoded = write_size(12345)
        # Decode manually to verify symmetry.
        value = 0
        for byte in encoded:
            value = (value << 7) | (byte & 0x7F)
        assert value == 12345

    def test_negative_raises(self) -> None:
        with pytest.raises(ValueError):
            write_size(-1)


class TestDetection:
    def test_detects_valid_xlua(self, xlua_bytes: bytes) -> None:
        assert is_xlua_bytecode(xlua_bytes) is True

    def test_rejects_missing_prefix(self) -> None:
        assert is_xlua_bytecode(b"garbage\x80\x80\x00body") is False

    def test_rejects_missing_marker(self) -> None:
        assert is_xlua_bytecode(b"?@path/to/script.lua") is False

    def test_rejects_empty(self) -> None:
        assert is_xlua_bytecode(b"") is False

    def test_extract_source_path(self, xlua_bytes: bytes) -> None:
        assert extract_source_path(xlua_bytes) == "demo/script.lua"

    def test_extract_source_path_empty_without_prefix(self) -> None:
        assert extract_source_path(b"no prefix") == ""

    def test_extract_source_path_empty_without_marker(self) -> None:
        assert extract_source_path(b"?@no/marker/here") == ""


class TestConvert:
    def test_produces_standard_header(self, xlua_bytes: bytes) -> None:
        out = convert(xlua_bytes)
        assert out.startswith(LUA54_HEADER)

    def test_preserves_nupval(self, xlua_bytes: bytes) -> None:
        out = convert(xlua_bytes)
        # nupval is the byte right after the standard 31-byte header.
        assert out[len(LUA54_HEADER)] == 0x01

    def test_injects_root_proto_fields(self, xlua_bytes: bytes) -> None:
        out = convert(xlua_bytes)
        cursor = len(LUA54_HEADER) + 1  # skip nupval
        # source = NULL (write_size(0) == 0x80)
        assert out[cursor] == 0x80
        cursor += 1
        # linedefined = 0
        assert out[cursor] == 0x80
        cursor += 1
        # lastlinedefined = 0
        assert out[cursor] == 0x80
        cursor += 1
        # numparams = 0
        assert out[cursor] == 0x00
        cursor += 1
        # is_vararg = 1 (main chunk)
        assert out[cursor] == 0x01
        cursor += 1
        # maxstacksize = 0x04 (from fixture)
        assert out[cursor] == 0x04

    def test_raises_on_missing_prefix(self) -> None:
        with pytest.raises(ConversionError, match="missing xLua header"):
            convert(b"\x1bLua\x54")

    def test_raises_on_missing_marker(self) -> None:
        with pytest.raises(ConversionError, match="marker"):
            convert(b"?@path/without/marker")

    def test_raises_on_truncated_body(self) -> None:
        blob = b"?@p" + XLUA_MARKER + b"\x01"  # only 1 byte after marker
        with pytest.raises(ConversionError, match="bytecode body too small"):
            convert(blob)

    def test_raises_on_plaintext_lua(self) -> None:
        with pytest.raises(ConversionError, match="plain-text Lua"):
            convert(b"local data = {}")

    def test_preserves_payload_bytes(self, xlua_bytes: bytes) -> None:
        out = convert(xlua_bytes)
        marker_idx = xlua_bytes.find(XLUA_MARKER)
        # Body after nupval + maxstacksize in input == trailing bytes in output.
        original_tail = xlua_bytes[marker_idx + len(XLUA_MARKER) + 2 :]
        assert out.endswith(original_tail)


class TestConvertFile:
    def test_roundtrip_file(self, xlua_file: Path, tmp_path: Path) -> None:
        dst = tmp_path / "out.luac"
        assert convert_file(xlua_file, dst) is True
        assert dst.read_bytes().startswith(LUA54_HEADER)

    def test_skips_plaintext_lua(self, plaintext_lua: Path, tmp_path: Path) -> None:
        dst = tmp_path / "out.luac"
        assert convert_file(plaintext_lua, dst) is False
        assert not dst.exists()

    def test_handles_missing_source(self, tmp_path: Path) -> None:
        assert convert_file(tmp_path / "missing.lua", tmp_path / "out.luac") is False

    def test_overwrite_false_skips_existing(self, xlua_file: Path, tmp_path: Path) -> None:
        dst = tmp_path / "existing.luac"
        dst.write_bytes(b"previous content")
        assert convert_file(xlua_file, dst, overwrite=False) is False
        assert dst.read_bytes() == b"previous content"

    def test_creates_parent_dirs(self, xlua_file: Path, tmp_path: Path) -> None:
        dst = tmp_path / "nested" / "deep" / "out.luac"
        assert convert_file(xlua_file, dst) is True
        assert dst.exists()


class TestLua54Header:
    def test_header_has_lua_signature(self) -> None:
        assert LUA54_HEADER[:4] == b"\x1bLua"

    def test_header_has_version(self) -> None:
        assert LUA54_HEADER[4] == 0x54

    def test_header_has_format_official(self) -> None:
        assert LUA54_HEADER[5] == 0x00

    def test_header_length_is_31(self) -> None:
        assert len(LUA54_HEADER) == 31
