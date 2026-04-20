"""Command-line interface for xlua-decompiler.

Exposes three subcommands:

* ``convert`` — xLua -> standard Lua 5.4 binary, no Java dependency.
* ``decompile`` — convert + run unluac, returns human-readable Lua source.
* ``batch`` — decompile an entire directory in parallel.

The CLI is pure stdlib (``argparse``) for zero runtime deps beyond ``tqdm``.
"""

from __future__ import annotations

import argparse
import logging
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from tqdm import tqdm

from xlua_decompiler import __version__
from xlua_decompiler.converter import convert_file
from xlua_decompiler.decompiler import decompile_file, ensure_typemap

logger = logging.getLogger("xlua_decompiler")

DEFAULT_WORKERS = 8
DEFAULT_EXTENSIONS = (".lua", ".luac", ".bytes")


def _configure_logging(verbose: int) -> None:
    """Configure root logger based on ``-v`` count."""
    level = logging.WARNING
    if verbose == 1:
        level = logging.INFO
    elif verbose >= 2:
        level = logging.DEBUG
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def _iter_input_files(
    input_dir: Path,
    extensions: tuple[str, ...],
    recursive: bool,
) -> list[Path]:
    """Collect input files from ``input_dir`` matching ``extensions``."""
    glob_fn = input_dir.rglob if recursive else input_dir.glob
    seen: set[Path] = set()
    out: list[Path] = []
    for ext in extensions:
        for p in glob_fn(f"*{ext}"):
            if p.is_file() and p not in seen:
                seen.add(p)
                out.append(p)
    return sorted(out)


def cmd_convert(args: argparse.Namespace) -> int:
    src = Path(args.input)
    dst = Path(args.output) if args.output else src.with_suffix(".luac")

    if not src.exists():
        logger.error("input not found: %s", src)
        return 1
    if not args.overwrite and dst.exists():
        logger.error("output exists (use --overwrite): %s", dst)
        return 1

    if convert_file(src, dst, overwrite=args.overwrite):
        print(f"Converted: {src} -> {dst}")
        return 0
    logger.error("failed to convert %s (not xLua bytecode or I/O error)", src)
    return 1


def cmd_decompile(args: argparse.Namespace) -> int:
    src = Path(args.input)
    unluac = Path(args.unluac)
    dst = Path(args.output) if args.output else src.with_suffix(".dec.lua")

    if not src.exists():
        logger.error("input not found: %s", src)
        return 1
    if not unluac.exists():
        logger.error("unluac.jar not found at %s", unluac)
        return 1
    if not args.overwrite and dst.exists():
        logger.error("output exists (use --overwrite): %s", dst)
        return 1

    typemap_path = ensure_typemap(Path(args.typemap))

    with tempfile.TemporaryDirectory(prefix="xlua_dec_") as tmpdir:
        tmp = Path(tmpdir) / (src.stem + ".lua54")
        if not convert_file(src, tmp, overwrite=True):
            logger.error("failed to convert %s (not xLua bytecode)", src)
            return 1
        result = decompile_file(tmp, dst, unluac, str(typemap_path), timeout=args.timeout)

    if result.ok:
        print(f"Decompiled: {src} -> {dst}")
        return 0
    logger.error("unluac failed for %s: %s", src, result.error)
    return 1


def cmd_batch(args: argparse.Namespace) -> int:
    input_dir = Path(args.input)
    output_dir = Path(args.output) if args.output else input_dir.parent / "lua_source"
    converted_dir = Path(args.converted) if args.converted else input_dir.parent / "lua54_converted"
    unluac = Path(args.unluac)

    if not input_dir.is_dir():
        logger.error("input directory not found: %s", input_dir)
        return 1
    if not unluac.exists():
        logger.error("unluac.jar not found at %s", unluac)
        return 1

    typemap_path = ensure_typemap(Path(args.typemap))
    converted_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    extensions = tuple(args.extensions) if args.extensions else DEFAULT_EXTENSIONS
    all_files = _iter_input_files(input_dir, extensions, args.recursive)
    if not all_files:
        logger.error("no input files found under %s with extensions %s", input_dir, extensions)
        return 1

    print(f"Found {len(all_files)} input files in {input_dir}")

    # Step 1 — convert all xLua files.
    print("Step 1: converting xLua -> Lua 5.4")
    converted = 0
    skipped = 0
    for filepath in tqdm(all_files, unit="file", disable=args.no_progress):
        dst = converted_dir / filepath.name
        if convert_file(filepath, dst, overwrite=args.overwrite):
            converted += 1
        else:
            skipped += 1
    print(f"  converted={converted} skipped={skipped}")

    conv_files = sorted(converted_dir.glob("*.lua")) + sorted(converted_dir.glob("*.luac"))
    conv_files = sorted({p for p in conv_files if p.is_file()})
    if not conv_files:
        logger.error("no converted files available to decompile")
        return 1

    # Step 2 — smoke test a single file before running the full batch.
    print("Step 2: smoke test")
    smoke_out = output_dir / (conv_files[0].stem + ".dec.lua")
    smoke = decompile_file(
        conv_files[0], smoke_out, unluac, str(typemap_path), timeout=args.timeout
    )
    if not smoke.ok:
        logger.error(
            "smoke test failed for %s: %s (check unluac version, need v1.2.3.569+)",
            conv_files[0].name,
            smoke.error,
        )
        return 1
    print(f"  {conv_files[0].name}: OK")

    # Step 3 — parallel decompile everything else.
    print(f"Step 3: decompile ({args.workers} workers)")
    to_decompile = [
        f for f in conv_files if args.overwrite or not (output_dir / (f.stem + ".dec.lua")).exists()
    ]

    success = 0
    failed: list[tuple[str, str]] = []

    def _one(f: Path) -> tuple[str, bool, str]:
        out = output_dir / (f.stem + ".dec.lua")
        res = decompile_file(f, out, unluac, str(typemap_path), timeout=args.timeout)
        return f.name, res.ok, res.error

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(_one, f) for f in to_decompile]
        for fut in tqdm(
            as_completed(futures),
            total=len(futures),
            unit="file",
            disable=args.no_progress,
        ):
            name, ok, err = fut.result()
            if ok:
                success += 1
            else:
                failed.append((name, err))

    print("-" * 60)
    print("Results")
    print(f"  converted:   {converted}")
    print(f"  decompiled:  {success}")
    print(f"  failed:      {len(failed)}")
    print(f"  output:      {output_dir}")
    if failed:
        shown = failed[: args.max_error_display]
        print(f"  first {len(shown)} failures:")
        for name, err in shown:
            line = err.splitlines()[0] if err else "unknown"
            print(f"    {name}: {line[:120]}")
    return 0 if not failed else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xlua-decompiler",
        description=(
            "Convert xLua compiled bytecode to standard Lua 5.4 and decompile with unluac."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="increase verbosity (-v info, -vv debug)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # convert
    p_conv = subparsers.add_parser(
        "convert", help="Convert a single xLua file to standard Lua 5.4 binary"
    )
    p_conv.add_argument("input", help="input xLua bytecode file")
    p_conv.add_argument("-o", "--output", help="output path (default: <input>.luac)")
    p_conv.add_argument(
        "--overwrite",
        action="store_true",
        help="overwrite the output file if it already exists",
    )
    p_conv.set_defaults(func=cmd_convert)

    # decompile
    p_dec = subparsers.add_parser(
        "decompile", help="Convert and decompile a single file via unluac"
    )
    p_dec.add_argument("input", help="input xLua bytecode file")
    p_dec.add_argument("-o", "--output", help="output .lua path (default: <input>.dec.lua)")
    p_dec.add_argument("--unluac", default="unluac.jar", help="path to unluac.jar")
    p_dec.add_argument(
        "--typemap",
        default="xlua_typemap.txt",
        help="typemap file (auto-created if missing)",
    )
    p_dec.add_argument(
        "--timeout", type=int, default=60, help="unluac timeout seconds (default 60)"
    )
    p_dec.add_argument("--overwrite", action="store_true", help="overwrite existing output")
    p_dec.set_defaults(func=cmd_decompile)

    # batch
    p_batch = subparsers.add_parser("batch", help="Batch convert and decompile a directory")
    p_batch.add_argument("input", help="input directory with xLua bytecode files")
    p_batch.add_argument("-o", "--output", help="output directory for decompiled Lua")
    p_batch.add_argument("--converted", help="directory for intermediate Lua 5.4 binaries")
    p_batch.add_argument("--unluac", default="unluac.jar", help="path to unluac.jar")
    p_batch.add_argument(
        "--typemap",
        default="xlua_typemap.txt",
        help="typemap file (auto-created if missing)",
    )
    p_batch.add_argument(
        "-j", "--workers", type=int, default=DEFAULT_WORKERS, help="parallel workers"
    )
    p_batch.add_argument("--recursive", action="store_true", help="recurse into subdirectories")
    p_batch.add_argument(
        "--extensions",
        nargs="+",
        help=f"file extensions to scan (default: {' '.join(DEFAULT_EXTENSIONS)})",
    )
    p_batch.add_argument("--timeout", type=int, default=60, help="per-file unluac timeout seconds")
    p_batch.add_argument(
        "--overwrite",
        action="store_true",
        help="overwrite existing converted/decompiled output",
    )
    p_batch.add_argument("--no-progress", action="store_true", help="disable tqdm progress bar")
    p_batch.add_argument(
        "--max-error-display",
        type=int,
        default=10,
        help="how many failed files to print (default: 10)",
    )
    p_batch.set_defaults(func=cmd_batch)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        logger.warning("interrupted by user")
        return 130


if __name__ == "__main__":
    sys.exit(main())
