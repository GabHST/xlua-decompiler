#!/usr/bin/env python3
"""
xlua-decompiler: Convert xLua compiled bytecode to standard Lua 5.4 format for decompilation.

Tencent's xLua framework compiles Lua scripts into a custom bytecode format that standard
decompilers (like unluac) cannot read directly. This tool converts xLua bytecode files into
standard Lua 5.4 binary format, which can then be decompiled with unluac.

xLua bytecode differences from standard Lua 5.4:
  1. Custom file header: "?@<source_path>.lua" + 0x80 0x80 0x00 (instead of standard Lua header)
  2. Root proto omits: source string, linedefined, lastlinedefined, numparams, is_vararg
  3. Constant types swapped: 0x03 = integer, 0x13 = float (standard Lua 5.4 is the opposite)
  4. Upvalues: 3 bytes each (instack, idx, kind) instead of 2 (instack, idx)

This tool handles #1 and #2 (header replacement + root proto field injection).
Issues #3 and #4 are handled by unluac itself:
  - Use --typemap with the provided xlua_typemap.txt for constant type remapping
  - unluac v1.2.3.569+ natively supports 3-byte upvalues

Usage:
    # Convert a single file
    python xlua_decompile.py convert input.lua -o output.luac

    # Convert and decompile a single file
    python xlua_decompile.py decompile input.lua -o output.lua --unluac unluac.jar

    # Batch convert an entire directory
    python xlua_decompile.py batch input_dir/ -o output_dir/ --unluac unluac.jar

Requirements:
    - Python 3.10+
    - Java 11+ (for unluac)
    - unluac v1.2.3.569+ (https://sourceforge.net/projects/unluac/)
"""

import argparse
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

__version__ = "1.0.0"

# Standard Lua 5.4 binary header (31 bytes)
LUA54_HEADER = (
    b"\x1bLua"
    b"\x54"
    b"\x00"
    b"\x19\x93\r\n\x1a\n"
    b"\x04"
    b"\x08"
    b"\x08"
    + struct.pack("<q", 0x5678)
    + struct.pack("<d", 370.5)
)

# xLua bytecode marker that separates the source path header from the bytecode body
XLUA_MARKER = bytes([0x80, 0x80, 0x00])

# Default typemap content for unluac
XLUA_TYPEMAP = """\
.type 0 nil
.type 1 false
.type 17 true
.type 3 integer
.type 19 float
.type 4 short_string
.type 20 long_string
"""


def write_size(value: int) -> bytes:
    """Encode a value as Lua 5.4 DumpSize (big-endian varint, MSB marks last byte)."""
    if value == 0:
        return b"\x80"
    parts = []
    while value > 0:
        parts.append(value & 0x7F)
        value >>= 7
    parts[0] |= 0x80
    return bytes(reversed(parts))


def is_xlua_bytecode(data: bytes) -> bool:
    """Check if file contains xLua bytecode (starts with ?@ and contains the marker)."""
    if not data.startswith(b"?@"):
        return False
    return XLUA_MARKER in data[:512]


def extract_source_path(data: bytes) -> str:
    """Extract the original source file path from the xLua header."""
    if not data.startswith(b"?@"):
        return ""
    idx = data.find(XLUA_MARKER)
    if idx == -1:
        return ""
    return data[2:idx].decode("ascii", errors="replace")


def convert(data: bytes) -> bytes | None:
    """Convert xLua bytecode to standard Lua 5.4 format.

    Returns the converted binary data, or None if the input is not valid xLua bytecode.
    """
    if not is_xlua_bytecode(data):
        return None

    idx = data.find(XLUA_MARKER)
    if idx == -1:
        return None

    bc = data[idx + len(XLUA_MARKER) :]
    if len(bc) < 4:
        return None

    # xLua root proto: nupval(1) + maxstacksize(1) + sizecode + code + ...
    # Standard Lua 5.4: source(DumpString) + linedefined(DumpSize) +
    #   lastlinedefined(DumpSize) + numparams(1) + is_vararg(1) + maxstacksize(1) + ...
    nupval = bc[0]
    maxstacksize = bc[1]
    rest = bc[2:]

    root_header = bytearray()
    root_header.extend(write_size(0))  # NULL source string
    root_header.extend(write_size(0))  # linedefined = 0
    root_header.extend(write_size(0))  # lastlinedefined = 0
    root_header.append(0)  # numparams = 0
    root_header.append(1)  # is_vararg = 1 (main chunk)
    root_header.append(maxstacksize)

    return LUA54_HEADER + bytes([nupval]) + bytes(root_header) + rest


def convert_file(src: Path, dst: Path) -> bool:
    """Convert a single xLua bytecode file. Returns True on success."""
    try:
        data = src.read_bytes()

        # Skip plain-text Lua files (data tables, not bytecode)
        try:
            text = data.decode("utf-8")
            if text.startswith("local data") or text.startswith("local "):
                return False
        except UnicodeDecodeError:
            pass

        result = convert(data)
        if result is None:
            return False

        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(result)
        return True
    except Exception as e:
        print(f"ERROR converting {src.name}: {e}", file=sys.stderr)
        return False


def decompile_file(
    luac_path: Path,
    output_path: Path,
    unluac_jar: str,
    typemap: str | None = None,
    timeout: int = 60,
) -> tuple[bool, str]:
    """Decompile a Lua 5.4 binary using unluac. Returns (success, error_message)."""
    try:
        cmd = ["java", "-jar", unluac_jar]
        if typemap:
            cmd.extend(["--typemap", typemap])
        cmd.append(str(luac_path))

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if result.returncode == 0 and result.stdout.strip():
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(result.stdout, encoding="utf-8")
            return True, ""
        return False, result.stderr[:300] if result.stderr else "empty output"
    except subprocess.TimeoutExpired:
        return False, "timeout"
    except Exception as e:
        return False, str(e)[:300]


def ensure_typemap(path: Path) -> Path:
    """Create the xlua_typemap.txt file if it doesn't exist."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(XLUA_TYPEMAP)
        print(f"Created typemap: {path}")
    return path


def cmd_convert(args: argparse.Namespace) -> None:
    """Handle the 'convert' subcommand."""
    src = Path(args.input)
    dst = Path(args.output) if args.output else src.with_suffix(".luac")

    if not src.exists():
        print(f"ERROR: {src} not found", file=sys.stderr)
        sys.exit(1)

    if convert_file(src, dst):
        print(f"Converted: {src} -> {dst}")
    else:
        print(f"FAILED: {src} (not xLua bytecode or conversion error)", file=sys.stderr)
        sys.exit(1)


def cmd_decompile(args: argparse.Namespace) -> None:
    """Handle the 'decompile' subcommand."""
    src = Path(args.input)
    unluac = args.unluac
    dst = Path(args.output) if args.output else src.with_suffix(".dec.lua")

    if not src.exists():
        print(f"ERROR: {src} not found", file=sys.stderr)
        sys.exit(1)
    if not Path(unluac).exists():
        print(f"ERROR: unluac.jar not found at {unluac}", file=sys.stderr)
        sys.exit(1)

    typemap_path = ensure_typemap(Path(args.typemap))

    # Convert first
    tmp = src.with_suffix(".lua54.tmp")
    if not convert_file(src, tmp):
        print(f"FAILED: {src} (not xLua bytecode)", file=sys.stderr)
        sys.exit(1)

    # Decompile
    ok, err = decompile_file(tmp, dst, unluac, str(typemap_path))
    tmp.unlink(missing_ok=True)

    if ok:
        print(f"Decompiled: {src} -> {dst}")
    else:
        print(f"FAILED: {src}: {err}", file=sys.stderr)
        sys.exit(1)


def cmd_batch(args: argparse.Namespace) -> None:
    """Handle the 'batch' subcommand."""
    input_dir = Path(args.input)
    output_dir = Path(args.output) if args.output else input_dir.parent / "lua_source"
    converted_dir = Path(args.converted) if args.converted else input_dir.parent / "lua54_converted"
    unluac = args.unluac
    workers = args.workers

    if not input_dir.exists():
        print(f"ERROR: {input_dir} not found", file=sys.stderr)
        sys.exit(1)
    if not Path(unluac).exists():
        print(f"ERROR: unluac.jar not found at {unluac}", file=sys.stderr)
        sys.exit(1)

    typemap_path = ensure_typemap(Path(args.typemap))
    converted_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    all_files = sorted(input_dir.glob("*.lua"))
    print(f"Found {len(all_files)} .lua files in {input_dir}")
    print()

    # Step 1: Convert all files
    print("=== Step 1: Converting xLua -> Lua 5.4 ===")
    converted = 0
    skipped = 0
    conv_failed = 0

    for filepath in all_files:
        dst = converted_dir / filepath.name
        if convert_file(filepath, dst):
            converted += 1
        else:
            skipped += 1

    print(f"  Converted: {converted}, Skipped: {skipped}")
    print()

    # Step 2: Smoke test
    test_files = sorted(converted_dir.glob("*.lua"))
    if not test_files:
        print("No converted files to decompile!")
        return

    print("=== Step 2: Smoke test ===")
    test_out = output_dir / test_files[0].name
    ok, err = decompile_file(test_files[0], test_out, unluac, str(typemap_path))
    if ok:
        content = test_out.read_text(encoding="utf-8")
        print(f"  {test_files[0].name}: OK ({len(content.splitlines())} lines)")
    else:
        print(f"  {test_files[0].name}: FAILED - {err}")
        print("  Aborting. Check your unluac version (need v1.2.3.569+).")
        sys.exit(1)
    print()

    # Step 3: Batch decompile
    print(f"=== Step 3: Batch decompile ({workers} workers) ===")
    to_decompile = [f for f in test_files if not (output_dir / f.name).exists()]
    print(f"  Files to decompile: {len(to_decompile)}")

    success = 0
    failed = 0
    failed_files = []

    def do_one(f: Path) -> tuple[str, bool, str]:
        out = output_dir / f.name
        ok, err = decompile_file(f, out, unluac, str(typemap_path))
        return f.name, ok, err

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(do_one, f): f for f in to_decompile}
        for fut in as_completed(futures):
            name, ok, err = fut.result()
            if ok:
                success += 1
            else:
                failed += 1
                failed_files.append((name, err))
            total = success + failed
            if total % 200 == 0:
                print(f"  Progress: {total}/{len(to_decompile)} ({success} OK, {failed} failed)")

    # Count already-done files
    already_done = len(test_files) - len(to_decompile)
    total_source = success + already_done

    print()
    print("=" * 60)
    print("RESULTS")
    print("=" * 60)
    print(f"  Converted:  {converted}")
    print(f"  Decompiled: {total_source}")
    print(f"  Failed:     {failed}")
    print(f"  Output:     {output_dir}")
    if failed_files:
        print()
        print(f"  Failed files ({min(len(failed_files), 10)} shown):")
        for name, err in failed_files[:10]:
            print(f"    {name}: {err.splitlines()[0][:80] if err else 'unknown'}")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="xlua-decompiler",
        description="Convert and decompile xLua bytecode to readable Lua source code.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    subparsers = parser.add_subparsers(dest="command", required=True)

    # convert
    p_convert = subparsers.add_parser("convert", help="Convert a single xLua file to Lua 5.4 format")
    p_convert.add_argument("input", help="Input xLua bytecode file")
    p_convert.add_argument("-o", "--output", help="Output path (default: input.luac)")

    # decompile
    p_decompile = subparsers.add_parser("decompile", help="Convert and decompile a single file")
    p_decompile.add_argument("input", help="Input xLua bytecode file")
    p_decompile.add_argument("-o", "--output", help="Output path (default: input.dec.lua)")
    p_decompile.add_argument("--unluac", default="unluac.jar", help="Path to unluac.jar")
    p_decompile.add_argument("--typemap", default="xlua_typemap.txt", help="Path to typemap file")

    # batch
    p_batch = subparsers.add_parser("batch", help="Batch convert and decompile a directory")
    p_batch.add_argument("input", help="Input directory with xLua bytecode files")
    p_batch.add_argument("-o", "--output", help="Output directory for decompiled source")
    p_batch.add_argument("--converted", help="Directory for intermediate Lua 5.4 files")
    p_batch.add_argument("--unluac", default="unluac.jar", help="Path to unluac.jar")
    p_batch.add_argument("--typemap", default="xlua_typemap.txt", help="Path to typemap file")
    p_batch.add_argument("-j", "--workers", type=int, default=8, help="Parallel workers (default: 8)")

    args = parser.parse_args()

    if args.command == "convert":
        cmd_convert(args)
    elif args.command == "decompile":
        cmd_decompile(args)
    elif args.command == "batch":
        cmd_batch(args)


if __name__ == "__main__":
    main()
