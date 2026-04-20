"""Default typemap for unluac --typemap flag.

xLua swaps the constant type bytes compared to standard Lua 5.4:
  - Standard Lua 5.4: 0x03 = float, 0x13 = integer
  - xLua:             0x03 = integer, 0x13 = float

unluac supports a --typemap flag that remaps constant types at decompile time
without modifying the bytecode. This module centralizes the xLua mapping.
"""

from pathlib import Path

XLUA_TYPEMAP = """\
.type 0 nil
.type 1 false
.type 17 true
.type 3 integer
.type 19 float
.type 4 short_string
.type 20 long_string
"""


def write_default_typemap(path: Path) -> Path:
    """Write the default xLua typemap to `path` if it does not already exist."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(XLUA_TYPEMAP, encoding="utf-8")
    return path
