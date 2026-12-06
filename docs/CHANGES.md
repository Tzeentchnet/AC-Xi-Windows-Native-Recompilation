# Port changes and source export

The runtime starts from touchHLE commit
`ca1de89c578e79746f33c1332e28efd106c334ba`. Upstream notices and contributor
credits remain in the files. ACXi port development and this export were prepared
27–29 October 2026. `dependencies/provenance.json` records the affected upstream
paths and dependency revisions.

The port replaces the CPU backend with an ahead-of-time native bridge and a
build-time ARM-to-C translator. It retains the iOS framework/ABI and memory
services used by the game. Unknown code stops explicitly; general ARM execution
fallback is absent. The unused app picker, Dynarmic bridge and desktop GL2
backend were removed from this game-specific fork.

The Windows host forces ANGLE hardware Vulkan, provides software movie decoding,
adds F4/F5 settings and telemetry, and snapshots game frames on the GPU where
supported. The packaged swapchain workaround disables ANGLE's deferred memory
allocation option before graphics initialization and retains the EGL surface
during native window changes.

Port hooks integrate native flight buttons, camera/free-look input, mobile UI
visibility, menu navigation, rumble events and the requested original bonus
content ownership flags. The original simulation timer and frame-rate limit
remain unchanged.

The publication export adds path-independent preparation/build/staging scripts,
validates supplied game identity, keeps generated game instructions private,
retains dependency provenance/notices, and creates source archives from an
audited file list. This export does not include the game's translated C,
compiled EXE or enhancement assets.

## Fork changes since the upstream export

This fork (`Tzeentchnet/AC-Xi-Windows-Native-Recompilation`, branch
`improvements-quick-fixes`) builds on upstream `main` at `e473387`. The changes
below were made 4–6 December 2026. Each commit message gives the reasoning and
what was checked; [VERIFICATION.md](VERIFICATION.md) records the live runs.

Settings and input:

- `hd_assets` defaults to `false`, so a missing settings file no longer shows
  "Enhanced" with no pack installed.
- F4 rows for controller stick deadzone, vibration strength and game volume.
  The deadzone runs 0–25% in 1% steps with a 5% default (was 15%); saved values
  above 25% load as 25%. The volume (0–100% in 5% steps, `game_volume`) scales
  the listener gain of every OpenAL context the runtime creates, applies live
  and leaves the Windows volume alone.
- Flight controls can be remapped in a `[bindings]` section of
  `acxi-settings.ini`. Menus, F4, F5, Alt+F4 and View + Start stay fixed. F4
  saves keep the section as written and reload it when opened.
- Mouse, keyboard and stick input add together on each axis. The Xbox/Guide
  button no longer opens the settings.
- Untranslated code (`-5`) is reported as `CpuError::UntranslatedCode`, with
  PC, LR and thread annotated by image, section and nearest symbol, and the
  crash box gives the full `touchHLE_log.txt` path.
- The GameControllerDB is refreshed (`tools/update_gamecontrollerdb.py`), and
  the Windows setup and play launchers are in `packaging/windows-setup/`.

Dependencies:

- ANGLE chrome-156 → chrome-158. The `swapchainDeferredMemoryAllocation`
  override stays.
- SDL 2.26.4 → 2.32.10, built from crates.io `sdl2`/`sdl2-sys` 0.39.0 instead
  of touchHLE's `rust-sdl2` fork. `runtime/vendor/SDL` holds the matching headers.
- OpenAL Soft `23c8a35` → 1.25.2, with upstream commit `7f9c6de` backported so
  it builds with LLVM-MinGW 20261020.
- stb_image v2.28 → v2.34.

Translator and generated code:

- The translator fails closed on forms it does not model (LDM/STM with `^`,
  SPSR access, fixed-point `vcvt`, NEON data types and similar). All new traps
  are in linear-sweep-only bytes; CFG-reachable traps remain 0.
- A32 data-processing writes to PC interwork (`mov pc, lr` back to Thumb);
  flag-setting PC writes trap as exception returns.
- The CFG stops at calls to known noreturn functions and follows GCC switch
  tables and SjLj landing pads.
- Generated pages use `restrict` pointers, an inline exclusive-monitor check on
  stores, a tick budget charged once per basic block, direct jumps to
  same-page branch targets and force-inlined header helpers. A gdb single step
  runs to the end of a block unless the build uses `build.ps1 -ExactStep`.
- `acxi_softfloat.c` computes common f32 operations, compares and conversions
  on the host when the result is provably bit-identical, and falls back to
  SoftFloat otherwise.

Testing and tooling:

- `tools/aot/difftest.py` (generated C against Unicorn), `blocktest.py` (block
  against per-instruction output) and `vfptest.py` (fast path against
  SoftFloat), documented in [PUBLISHING.md](PUBLISHING.md).
- `build.ps1 -PublicOnly` builds without game files. GitHub Actions runs it
  with the 81 runtime tests, the three translator tests, the source audit and
  a `SOURCE_MANIFEST.json` freshness check.
- `audit_release.py` reads extra private identifiers from
  `local/private-patterns.txt` and `ACXI_PRIVATE_PATTERNS`.
- Generation works when the output is on another drive, and
  `apply_port_hooks.py` runs from `main()`.
