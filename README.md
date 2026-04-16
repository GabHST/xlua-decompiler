# xlua-decompiler

Convert [xLua](https://github.com/Tencent/xLua) compiled bytecode back to readable Lua source code.

## The Problem

Tencent's xLua framework is widely used in Unity games for hot-updating game logic via Lua scripts. These scripts are compiled into a **custom bytecode format** that standard Lua decompilers cannot read.

If you've ever tried to decompile xLua bytecode with [unluac](https://sourceforge.net/projects/unluac/) and got errors like `The input file does not have the signature of a valid Lua file`, this tool is for you.

## What xLua Changes

xLua's bytecode differs from standard Lua 5.4 in four ways:

| Difference | xLua | Standard Lua 5.4 |
|-----------|------|-------------------|
| **File header** | `?@<source_path>.lua` + `\x80\x80\x00` | `\x1bLua\x54\x00` + integrity checks |
| **Root proto** | Starts with `nupval + maxstacksize` | Includes `source, linedefined, lastlinedefined, numparams, is_vararg, maxstacksize` |
| **Constant types** | `0x03` = integer, `0x13` = float | `0x03` = float, `0x13` = integer |
| **Upvalues** | 3 bytes: `instack, idx, kind` | 2 bytes: `instack, idx` |

This tool handles differences #1 and #2 (header replacement + root proto field injection). Differences #3 and #4 are handled natively by unluac:

- **Constant types**: Use `--typemap` with the included `xlua_typemap.txt`
- **3-byte upvalues**: Supported natively in unluac v1.2.3.569+

## Requirements

- Python 3.10+
- Java 11+ (for unluac)
- [unluac v1.2.3.569+](https://sourceforge.net/projects/unluac/files/Unstable/)

## Installation

```bash
git clone https://github.com/GabHST/xlua-decompiler.git
cd xlua-decompiler
```

Download unluac:

```bash
# Download latest unstable build (recommended)
curl -L -o unluac.jar "https://sourceforge.net/projects/unluac/files/Unstable/unluac_2025_10_20.jar/download"
```

## Usage

### Decompile a single file

```bash
python xlua_decompile.py decompile encrypted_script.lua -o readable.lua --unluac unluac.jar
```

### Batch decompile an entire directory

```bash
python xlua_decompile.py batch ./xlua_scripts/ -o ./decompiled/ --unluac unluac.jar -j 16
```

### Convert only (without decompiling)

```bash
python xlua_decompile.py convert encrypted_script.lua -o standard.luac
```

Then decompile manually:

```bash
java -jar unluac.jar --typemap xlua_typemap.txt standard.luac > readable.lua
```

## How It Works

The conversion is minimal and surgical:

1. **Locate the bytecode** by finding the `\x80\x80\x00` marker after the source path header
2. **Extract** `nupval` and `maxstacksize` from the xLua root proto
3. **Build a standard Lua 5.4 header** with the correct signature, version, and integrity checks
4. **Inject the missing root proto fields** (source string, line info, parameters, vararg flag)
5. **Copy the rest of the bytecode verbatim** (constants, upvalues, nested protos, debug info)

The actual bytecode instructions and data are identical between xLua and standard Lua 5.4. Only the metadata framing differs.

```
xLua format:                          Standard Lua 5.4:
?@path/to/script.lua\x80\x80\x00     \x1bLua\x54\x00... (31 bytes)
[nupval][maxstacksize]                [nupval]
[sizecode][code...]                   [source_str][linedefined][lastlinedefined]
[constants...]                        [numparams][is_vararg][maxstacksize]
[upvalues...]                         [sizecode][code...]
[protos...]                           [constants...]
[debug...]                            [upvalues...]
                                      [protos...]
                                      [debug...]
```

## Comparison with Other Tools

| Tool | xLua Support | Lua 5.4 | Constant Type Fix | Root Proto Fix | Upvalue Fix | Batch | Output |
|------|:---:|:---:|:---:|:---:|:---:|:---:|------|
| **xlua-decompiler** | **Yes** | **Yes** | **Yes** (typemap) | **Yes** | **Yes** (unluac native) | **Yes** | Readable Lua source |
| [unluac](https://sourceforge.net/projects/unluac/) | No | Yes | No | No | Partial | No | Requires standard format input |
| [xLuaDumper](https://github.com/fengberd/xLuaDumper) | Partial | No | No | No | No | No | Dumps bytecode only, no decompilation |
| [luadec](https://github.com/viruscamp/luadec) | No | No (5.1-5.3) | No | No | No | No | Doesn't support Lua 5.4 |
| [LuaDecompy](https://github.com/CPunch/LuaDecompy) | No | No (5.1) | No | No | No | No | Lua 5.1 only, experimental |
| [luajit-decompiler-v2](https://github.com/nickorlow/luajit-decompiler-v2) | No | No (LuaJIT) | N/A | N/A | N/A | Yes | LuaJIT only, different format |
| [RustyLuaDec](https://github.com/dondish/RustyLuaDec) | No | Yes | No | No | No | No | Standard Lua 5.4 only |
| GameGuardian | Manual | No | Manual | Manual | Manual | No | Requires rooted device + manual work |

**Key:** xlua-decompiler is the only tool that handles the full xLua-to-source pipeline automatically. Other tools either don't support xLua's custom format, don't support Lua 5.4, or only perform partial steps.

### Why not just use unluac directly?

unluac is an excellent Lua decompiler, but it expects **standard** Lua bytecode. xLua's custom file header and missing root proto fields cause unluac to reject the file outright. xlua-decompiler acts as a **preprocessor** that transforms xLua bytecode into the standard format that unluac expects.

### Why not xLuaDumper?

[xLuaDumper](https://github.com/fengberd/xLuaDumper) can extract bytecode from xLua, but it focuses on opcode diffing between xLua and standard Lua. It does **not** handle the constant type swap, root proto format differences, or provide a decompilation pipeline. It also requires the game's DLLs to be loaded.

## Typemap

The `xlua_typemap.txt` file tells unluac how to interpret xLua's constant types:

```
.type 0 nil
.type 1 false
.type 17 true
.type 3 integer
.type 19 float
.type 4 short_string
.type 20 long_string
```

In standard Lua 5.4, types `0x03` and `0x13` represent float and integer respectively. xLua swaps these. The typemap corrects this at decompile time without modifying the bytecode.

## Performance

Batch decompilation with parallel workers:

| Files | Workers | Time |
|-------|---------|------|
| 100 | 8 | ~15s |
| 1,000 | 16 | ~90s |
| 2,000 | 16 | ~3min |

Each file spawns a JVM process for unluac. Increase `-j` workers for faster throughput on machines with more cores.

## Compatibility

Tested with:
- xLua bytecode from Unity games using Tencent xLua
- Lua 5.4 bytecode format (xLua's default)
- unluac v1.2.3.569 (October 2025)
- Python 3.10, 3.11, 3.12, 3.13, 3.14
- Windows 10/11, Linux

**Not compatible with:**
- LuaJIT bytecode (use [luajit-decompiler-v2](https://github.com/nickorlow/luajit-decompiler-v2))
- Lua 5.1/5.2/5.3 bytecode (different format)
- xLua with custom encryption (decrypt first, then use this tool)

## Extracting xLua Bytecode from Unity Games

xLua scripts are typically stored inside Unity AssetBundles. To extract them:

1. **Extract AssetBundles** from the APK/IPA using [AssetStudio](https://github.com/Perfare/AssetStudio) or [UnityPy](https://github.com/K0lb3/UnityPy)
2. **Find TextAsset objects** containing Lua bytecode (they start with `?@`)
3. **If encrypted**: Identify and apply the game's decryption (usually XOR-based, key often in `libil2cpp.so` string literals)
4. **Run this tool** on the decrypted bytecode files

## FAQ

**Q: I get "The input file does not have the signature of a valid Lua file"**
A: You're trying to decompile the raw xLua file. Convert it first with this tool.

**Q: I get "Unknown type name" with --typemap**
A: Make sure you're using the `xlua_typemap.txt` from this repo. Type names are case-sensitive and must match unluac's expectations.

**Q: I get "The size of an integer is outside the range"**
A: You need unluac v1.2.3.569 or newer. Older versions don't support 3-byte upvalues.

**Q: Some files fail to convert**
A: Files starting with `local data` are plain-text Lua data tables, not bytecode. They're already readable. The tool skips them automatically.

**Q: Can this decompile any Unity/Lua game?**
A: Only games using Tencent's xLua framework with Lua 5.4 bytecode. Games using plain Lua, LuaJIT, or other Lua bindings have different formats.

## License

MIT

## Acknowledgments

- [unluac](https://sourceforge.net/projects/unluac/) by tehtmi for the Lua decompiler
- [Tencent/xLua](https://github.com/Tencent/xLua) for the xLua framework documentation
- The reverse engineering community for documenting Lua bytecode formats
