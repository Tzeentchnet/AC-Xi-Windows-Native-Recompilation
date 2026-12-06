# Publishing the source project

These instructions are for maintaining the repository. To build and play the
game, follow [BUILDING.md](BUILDING.md) instead.

The public upload is this source tree or a source ZIP made by
`tools/audit_release.py`. Run from the root:

```powershell
python tools/audit_release.py --game-ipa 'D:\Games\ACXi\game.ipa' `
  --archive '..\acxi-native-source.zip'
git status --short
```

The optional IPA argument is read only and never added to the archive. The audit
checks paths, dependency hashes, links, credential/private-path patterns and
unexpected compiled/archive payloads. It compares candidate file contents against
the IPA, writes `SOURCE_MANIFEST.json`, verifies ZIP CRC and hashes every archived
member. The archive output must be outside the project and must not already exist.

The private-path check knows only the original author's identifiers. To add your
own, such as your user folder or email address, list them in
`local/private-patterns.txt`, one per line (`#` starts a comment line), or in the
`ACXI_PRIVATE_PATTERNS` environment variable, separated by `;`. Each entry is a
literal string, matched without regard to case, and `/` and `\` match each other.
`local/` is never published, so the list itself stays private:

```text
C:\Users\yourname
you@example.com
```

`local/`, generated pages, caches, saves, settings, original game files and the
private enhanced assets are excluded from the source tree and ZIP. Git ignores
private outputs, but the archive is built from its own checked file list rather
than assuming .gitignore is sufficient.

Building and staging create `local/player` on the builder's own PC. This folder
contains game assets copied from their IPA and an EXE containing recompiled game
instructions. It is not included in this repository or the source ZIP. Keep it
local; each player builds their own copy from their own IPA.

The build, staging and auditing scripts do not upload anything to GitHub.

## Windows setup package

The player package (`ACXi-Windows-Setup.zip` on the Releases page) has this layout:

```text
ACXi-Windows-Setup/
  Setup-ACXi.bat  setup.ps1  Play-ACXi.bat  README.txt   from packaging/windows-setup/
  source/         this repository
  tools-bundle/   python, llvm-mingw, rust, cargo-home, cmake, ninja, angle
```

The four top-level files are kept in `packaging/windows-setup/`. `setup.ps1`
must run on Windows PowerShell 5.1, so keep it ASCII and avoid PowerShell 7
syntax. `.gitattributes` checks the `.bat` files out with CRLF line endings,
which `cmd.exe` needs.

## Refreshing controller mappings

`runtime/gamecontrollerdb.txt` holds the unmodified Windows lines from
[SDL_GameControllerDB](https://github.com/mdqinc/SDL_GameControllerDB). Download
the upstream `gamecontrollerdb.txt`, then run:

```powershell
python tools/update_gamecontrollerdb.py path\to\gamecontrollerdb.txt
```

The header records the upstream Git blob id. Then run the audit again so that
`SOURCE_MANIFEST.json` is up to date.

## Checking translator changes

`tools/aot/difftest.py` tests the ARM-to-C translator against a reference
emulator. It takes every distinct instruction encoding the CFG finds, translates
it with the real emitter, and compiles the result with the generated header and
the vendored SoftFloat. It then runs each encoding from random register, flag,
FPSCR, VFP and memory states, both natively and in Unicorn (QEMU, Cortex-A8). It
compares registers, NZCVQ/GE/T, FPSCR, D0–D31, memory writes and the exit kind.

It needs Unicorn (`python -m pip install unicorn==2.1.4`, only for this check)
and a MinGW-w64 C compiler on PATH or passed with `--cc`. It needs no game
files: by default the corpus is the guest dylibs in `runtime/`. Add the game
with `--image` and the extracted executable or your IPA:

```powershell
$env:PATH = 'C:\Tools\llvm-mingw\bin;' + $env:PATH
python tools/aot/difftest.py --image local/game/ACE-Xi.app/ACE-Xi
```

The exit code is non-zero when any encoding differs. Compiled tests and
`report.json` go to `local/difftest/`. Two groups are reported but do not count
as failures:

- encodings in ARMv7 UNPREDICTABLE classes that compilers do not emit, which
  appear where the CFG walks into data;
- encodings the reference rejects as undefined.

LDREX/STREX are not covered. With the default 8 states per encoding, the full
corpus (about 59,000 encodings) takes about a minute. Run it after any change to
`generate_aot.py` or to the header helpers.

## Checking the VFP fast path

`runtime/src/cpu/aot_wrapper/vfp/acxi_softfloat.c` computes common VFP
operations on the host when that is provably bit-identical to SoftFloat. That
covers f32 arithmetic, compares, and int/float and f32/f64 conversions with
normal or zero operands, under round-to-nearest. Every other case runs
SoftFloat. `tools/aot/vfptest.py` links that file twice: once as shipped, and
once with `ACXI_VFP_NO_FAST` as the pure SoftFloat reference. It then compares
results and the whole FPSCR on random and edge-case operands, in all 16
RMode/FZ/DN combinations, starting with the cumulative flags both set and clear:

```powershell
$env:PATH = 'C:\Tools\llvm-mingw\bin;' + $env:PATH
python tools/aot/vfptest.py                 # 2,000,000 cases per entry point, about 3 s
python tools/aot/vfptest.py --exhaustive    # adds every f32 through the unary paths
```

It needs only a C compiler, not Unicorn or the game. It also prints per-op
timings for both paths. Run it after any change to the wrapper, and run
difftest as well, because difftest covers the wrapper through the translator.

## Checking the block transformation

`generate_blocks.py` turns the translator's per-instruction cases into page
functions with direct jumps, and it charges the tick budget once per basic
block. `tools/aot/blocktest.py` checks that transformation. It generates each
page twice, once with `--exact-step` (a budget check on every instruction) and
once without. It compiles both versions into one test program per page and runs
them from every label, starting from random register, flag, FPSCR and memory
states. For each run it checks:

- Both versions end with the same registers, flags, memory, result and remaining
  ticks.
- A single step (budget 1) in the block version matches the exact version run
  for the length of that block.

Ticks are not compared after a memory error, because that error stops a block
that has already been charged in full. Runs that use up the whole budget are
skipped.

```powershell
$env:PATH = 'C:\Tools\llvm-mingw\bin;' + $env:PATH
python tools/aot/blocktest.py                          # public dylibs, about 30 s
python tools/aot/blocktest.py local/generated-base --work local/blocktest-game
```

By default it tests the public-only translation (`local/generated-public-base`,
written by `build.ps1 -PublicOnly`). It needs no Unicorn. The exit code is
non-zero when any page differs. Run it after any change to `generate_blocks.py`.
Port hooks are not covered, because they are applied after this step.
