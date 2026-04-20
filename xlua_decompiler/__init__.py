"""xlua-decompiler: Convert xLua bytecode to standard Lua 5.4 for decompilation."""

from xlua_decompiler.converter import (
    LUA54_HEADER,
    XLUA_MARKER,
    convert,
    convert_file,
    extract_source_path,
    is_xlua_bytecode,
    write_size,
)
from xlua_decompiler.decompiler import decompile_file, ensure_typemap
from xlua_decompiler.typemap import XLUA_TYPEMAP

__version__ = "1.1.0"

__all__ = [
    "LUA54_HEADER",
    "XLUA_MARKER",
    "XLUA_TYPEMAP",
    "__version__",
    "convert",
    "convert_file",
    "decompile_file",
    "ensure_typemap",
    "extract_source_path",
    "is_xlua_bytecode",
    "write_size",
]
