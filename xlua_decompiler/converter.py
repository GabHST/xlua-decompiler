"""Pure xLua-to-Lua 5.4 bytecode conversion logic.

xLua bytecode differs from standard Lua 5.4 in the file/proto framing:

  1. File header: xLua uses ``?@<source_path>\\x80\\x80\\x00`` instead of the
     standard ``\\x1bLua\\x54\\x00...`` 31-byte header with integrity checks.
  2. Root proto: xLua starts immediately with ``nupval + maxstacksize``;
     standard Lua 5.4 starts with ``source, linedefined, lastlinedefined,
     numparams, is_vararg, maxstacksize``.
  3. Constant types are swapped (0x03/0x13) — handled by unluac ``--typemap``.
  4. Upvalues are 3 bytes — handled natively by unluac v1.2.3.569+.

This module only handles (1) and (2). Everything after the root proto header
(bytecode body, constants, upvalues, nested protos, debug info) is copied
verbatim.
"""

from __future__ import annotations

import logging
import struct
from pathlib import Path

logger = logging.getLogger(__name__)

# Standard Lua 5.4 binary header (31 bytes)
LUA54_HEADER: bytes = (
    b"\x1bLua"  # LUA_SIGNATURE
    b"\x54"  # Version 5.4
    b"\x00"  # Format (official)
    b"\x19\x93\r\n\x1a\n"  # LUAC_DATA conversion check
    b"\x04"  # sizeof(Instruction) = 4
    b"\x08"  # sizeof(lua_Integer) = 8
    b"\x08"  # sizeof(lua_Number) = 8
    + struct.pack("<q", 0x5678)  # LUAC_INT endianness check
    + struct.pack("<d", 370.5)  # LUAC_NUM fp check
)

# xLua bytecode marker: separates the source path header from the bytecode body.
XLUA_MARKER: bytes = bytes([0x80, 0x80, 0x00])

# Minimum byte count for root proto after the marker: nupval + maxstacksize + at least
# 1 byte of sizecode. If fewer bytes remain, the file is truncated/corrupt.
_MIN_ROOT_PROTO_BYTES = 4

# Look ahead this many bytes when detecting the xLua marker inside the header.
# xLua stores a file path followed by ``\x80\x80\x00``. 2048 bytes comfortably
# covers any realistic filesystem path.
_MARKER_SEARCH_WINDOW = 2048


class ConversionError(Exception):
    """Raised when an xLua bytecode file cannot be converted."""


def write_size(value: int) -> bytes:
    """Encode ``value`` as a Lua 5.4 ``DumpSize`` (big-endian varint, MSB marks last byte).

    Raises:
        ValueError: if ``value`` is negative.
    """
    if value < 0:
        raise ValueError(f"DumpSize must be non-negative, got {value}")
    if value == 0:
        return b"\x80"
    parts: list[int] = []
    while value > 0:
        parts.append(value & 0x7F)
        value >>= 7
    parts[0] |= 0x80
    return bytes(reversed(parts))


def is_xlua_bytecode(data: bytes) -> bool:
    """Return True when ``data`` looks like an xLua bytecode file.

    Detection heuristic: starts with ``?@`` and contains the ``\\x80\\x80\\x00``
    marker within the first `_MARKER_SEARCH_WINDOW` bytes.
    """
    if not data.startswith(b"?@"):
        return False
    return XLUA_MARKER in data[:_MARKER_SEARCH_WINDOW]


def extract_source_path(data: bytes) -> str:
    """Return the embedded xLua source path, or an empty string if not present."""
    if not data.startswith(b"?@"):
        return ""
    idx = data.find(XLUA_MARKER)
    if idx == -1:
        return ""
    return data[2:idx].decode("utf-8", errors="replace")


def _looks_like_plaintext_lua(data: bytes) -> bool:
    """Return True when ``data`` is plain-text Lua source, not compiled bytecode.

    Some xLua pipelines embed TextAssets that are actually plain Lua data tables
    beginning with ``local data = {...}``. They should not be converted.
    """
    try:
        text = data[:32].decode("utf-8")
    except UnicodeDecodeError:
        return False
    # Only skip the ``local data`` prefix. The wider ``local `` prefix would
    # false-positive on legitimate xLua files whose source paths happen to start
    # with ``local ``.
    return text.startswith("local data")


def convert(data: bytes) -> bytes:
    """Convert xLua bytecode in ``data`` to standard Lua 5.4 binary format.

    Raises:
        ConversionError: if ``data`` is not recognizable xLua bytecode
                         or the payload is truncated.
    """
    if _looks_like_plaintext_lua(data):
        raise ConversionError("input is plain-text Lua (starts with 'local data')")
    if not data.startswith(b"?@"):
        raise ConversionError("missing xLua header prefix '?@'")
    idx = data.find(XLUA_MARKER)
    if idx == -1:
        raise ConversionError("xLua marker \\x80\\x80\\x00 not found in header")

    bc = data[idx + len(XLUA_MARKER) :]
    if len(bc) < _MIN_ROOT_PROTO_BYTES:
        raise ConversionError(
            f"bytecode body too small ({len(bc)} bytes, need >= {_MIN_ROOT_PROTO_BYTES})"
        )

    # xLua root proto: nupval(1) + maxstacksize(1) + sizecode + code + ...
    nupval = bc[0]
    maxstacksize = bc[1]
    rest = bc[2:]

    # Standard Lua 5.4 root proto injection:
    # source(DumpString) + linedefined(DumpSize) + lastlinedefined(DumpSize) +
    # numparams(1) + is_vararg(1) + maxstacksize(1).
    root_header = bytearray()
    root_header.extend(write_size(0))  # NULL source string
    root_header.extend(write_size(0))  # linedefined = 0
    root_header.extend(write_size(0))  # lastlinedefined = 0
    root_header.append(0)  # numparams = 0
    root_header.append(1)  # is_vararg = 1 (main chunk)
    root_header.append(maxstacksize)

    return LUA54_HEADER + bytes([nupval]) + bytes(root_header) + rest


def convert_file(src: Path, dst: Path, *, overwrite: bool = True) -> bool:
    """Convert a single xLua bytecode file. Return True on success.

    Parameters:
        src: Input xLua bytecode file.
        dst: Output Lua 5.4 binary file.
        overwrite: When False, skip conversion if ``dst`` already exists.

    Returns:
        True on success, False on recoverable failure (logged at WARNING level).
    """
    if not overwrite and dst.exists():
        logger.debug("skip existing output %s", dst)
        return False
    try:
        data = src.read_bytes()
    except OSError as exc:
        logger.warning("cannot read %s: %s", src, exc)
        return False

    try:
        result = convert(data)
    except ConversionError as exc:
        logger.debug("skip %s: %s", src.name, exc)
        return False

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(result)
    except OSError as exc:
        logger.warning("cannot write %s: %s", dst, exc)
        return False
    return True
