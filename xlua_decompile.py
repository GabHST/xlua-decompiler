#!/usr/bin/env python3
"""Backwards-compatible entry point for xlua-decompiler.

Prefer ``python -m xlua_decompiler`` or the installed ``xlua-decompiler``
console script. This shim is kept so ``python xlua_decompile.py ...`` continues
to work for anyone following older documentation.
"""

import sys

from xlua_decompiler.cli import main

if __name__ == "__main__":
    sys.exit(main())
