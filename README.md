# Ace Combat Xi — Windows native recompilation

> **This is a fork** of [uzir1127/AC-Xi-Windows-Native-Recompilation](https://github.com/uzir1127/AC-Xi-Windows-Native-Recompilation).
> Its changes are on the `improvements-quick-fixes` branch, on top of upstream
> `main` at `e473387` (29 October 2026). [Changes from upstream](#changes-from-upstream)
> lists what is different. The fork has no release of its own: to play with
> these changes, build from source.

Source project for the Windows x64 port of **Ace Combat Xi: Skies of Incursion 1.1.3**.
The original ARM instructions are translated to C during the build and compiled
to native x64 code. Adapted touchHLE components provide the iOS services the game
uses. Graphics pass through ANGLE's GLES frontend to hardware Vulkan.

**You need your own Ace Combat Xi 1.1.3 IPA to build and play.** This repository
contains the port's source code, build tools and dependencies. It does not include
the original game, its assets or a compiled game executable.

## Download and play

Download **ACXi-Windows-Setup.zip** from the upstream [Releases page](https://github.com/uzir1127/AC-Xi-Windows-Native-Recompilation/releases),
then extract it. That release (`v0.1.0-preview`) is upstream's and does not
include this fork's changes. Double-click `Setup-ACXi.bat` and select your own compatible
IPA. Once the build finishes, double-click `Play-ACXi.bat`.

The download includes the tools needed to build the game. The first build can
take a long time, especially on older PCs; leave the setup window open until it
finishes. You need 64-bit Windows, a Vulkan-capable graphics driver and several
gigabytes of free disk space.

## Build from source

Follow [BUILDING.md](docs/BUILDING.md) to install the required Windows build tools.
Then run these commands, replacing the example paths with your own. The build
checks that your IPA is the supported version.

```powershell
git clone -b improvements-quick-fixes https://github.com/Tzeentchnet/AC-Xi-Windows-Native-Recompilation.git
cd AC-Xi-Windows-Native-Recompilation
python -m pip install -r requirements.txt
.\build.ps1 -IpaPath 'D:\Games\ACXi\game.ipa' -LlvmMingwRoot 'C:\Tools\llvm-mingw' -RunTests
python tools/fetch_angle.py
python tools/stage_local.py --compiler 'C:\Tools\llvm-mingw' --angle local/angle
.\local\player\ACXiNative.exe
```

These commands create the playable game in `local/player` on your own PC, using
your IPA. That folder is created during the build; it is not part of this repository.

Without an IPA, `.\build.ps1 -PublicOnly` builds and tests everything except the
game itself; see [BUILDING.md](docs/BUILDING.md#build-without-the-game-public-only).

## Features

- Original game timing retained, with about 30 game FPS and 60 host presentations
  per second observed on the tested PC. There is no frame-rate unlock.
- Keyboard, mouse and SDL controller input, in-game pitch inversion and
  right-stick free look.
- Controller vibration for gunfire, missile launches, damage, destruction,
  afterburner and stall feedback. Hardware vibration was reported working by the
  project owner; device coverage remains limited.
- F4 settings for output size/fullscreen, internal resolution, filtering,
  mobile-button visibility, keyboard/mouse options, controller stick deadzone
  (0–25%, default 5%), vibration strength and game volume (applies live;
  Windows volume is not touched). Manual Save and optional Auto-save are
  available. Internal resolution/filtering/asset mode apply after restart;
  output-size/fullscreen changes are live.
- Remappable flight controls for keyboard, mouse and controller (see below).
- Mobile flight buttons default Off, with the original HUD and menus retained.
- F5 hardware/API, game/display FPS and frame-time overlay.
- Optional enhanced-asset loading code. The private enhanced texture, text and
  movie pack is excluded; original assets are the default.

## Controls

| Action | Keyboard | Controller |
| --- | --- | --- |
| Pitch / roll | WASD or arrows | Left stick |
| Yaw | Q / E | LB / RB |
| Throttle / brake | Space or Shift / Ctrl | RT / LT |
| Gun / missile | J / L or Enter | A / B |
| Target / radar | T / M or Tab | Y / View |
| Camera cycle | V | R3 |
| Free look | Numpad 4/6/8/2 | Right stick |
| Level flight | G | L3 |
| Pause | Escape / F1 | Start |
| Settings | F4 | View + Start |

Menus use arrows/WASD and Enter/Escape. Pitch inversion for controllers remains
in the original in-game Controller menu. F4 inversion applies to keyboard/mouse.
Pause the original game before spending time in F4: the settings overlay itself
does not pause the simulation. Settings save through F4; Auto-save defaults Off.

Flight controls can be remapped in the `[bindings]` section of
`acxi-settings.ini`, which the first F4 save adds with instructions. Each line
lists every input for one action, for example
`gun = key:J, pad:a, mouse:left` or `brake = key:Left Alt, pad:lt`. A listed
action loses its default inputs, and a listed input does only what it is listed
for; everything else keeps the table above. Keys use SDL key names. The actions
are `gun missile target radar throttle brake yaw_left yaw_right view level
pause`, plus `stick_up/down/left/right` (WASD) and `look_up/down/left/right`
(numpad). Menus, F4, F5 and View + Start are not remappable. Opening F4 reloads
the section; lines it cannot use are listed in `touchHLE_log.txt` and leave
their action at the defaults.

## Status

This is a development project. Bounded live checks reached Mission 1 and Extra
Mission and covered combat, pause/resume, menus, saves, F4/F5 and window changes.
The tested candidate showed no recurrence of the prior Vulkan crash in those
sessions. [Verification notes](docs/VERIFICATION.md) state the exact coverage.

Full campaign completion, all aircraft/missions, sustained mouse steering feel,
audio listening/sync, controller variations and low-end Intel laptop performance
remain unverified. The upstream live checks used an i7-9750H and GTX 1650. The
clean source build validation is recorded separately in [SOURCE_VALIDATION.md](docs/SOURCE_VALIDATION.md).

This fork's dependency updates were checked with scripted runs on an RTX 5070,
and its controller changes with a wired Xbox One controller in flight. The game
volume setting has been checked in game. `[bindings]` remapping passes its
automated tests but has not yet been tried in game. [VERIFICATION.md](docs/VERIFICATION.md) has the
details of each check.

## Changes from upstream

Every change has its own commit with the reasoning and what was checked;
[CHANGES.md](docs/CHANGES.md#fork-changes-since-the-upstream-export) has a summary.

**Player-facing**

- F4 rows for controller deadzone (now 0–25% in 1% steps, default 5% instead of
  15%), vibration strength (0–100%) and game volume (0–100%).
- Key, button and mouse remapping through `[bindings]` in `acxi-settings.ini`.
- Mouse, keyboard and stick input add together on each axis, so a resting stick
  no longer silences the mouse. The Xbox/Guide button no longer opens F4
  (Steam and Game Bar also react to it); View + Start still does.
- Enhanced (HD) assets default Off, matching the public build.
- Readable crash reports for untranslated code: PC, LR and thread with module
  and symbol, and the path to `touchHLE_log.txt`.
- Refreshed GameControllerDB, and the `Setup-ACXi.bat` / `Play-ACXi.bat`
  launchers are now in the source tree (`packaging/windows-setup/`).

**Dependencies**

| Dependency | Upstream | This fork |
| --- | --- | --- |
| ANGLE (prebuilt) | chrome-156 | chrome-158 |
| SDL 2 | 2.26.4 (touchHLE `rust-sdl2` fork) | 2.32.10 (`sdl2` 0.39.0 from crates.io) |
| OpenAL Soft | `23c8a35` (2023) | 1.25.2 plus upstream fix `7f9c6de` |
| stb_image | v2.28 | v2.34 |

**Translator and generated code**

- The translator traps on instruction forms it does not model instead of
  translating them wrongly. A32 data-processing writes to PC now interwork
  correctly (a real bug found by the new differential test).
- The CFG stops at calls to functions that do not return, and follows switch
  tables and SjLj landing pads instead.
- Faster generated code: `restrict` pointers, an inline exclusive-monitor check,
  tick budget charged once per basic block, direct jumps to same-page branch
  targets, force-inlined helpers, and a host fast path for common f32 VFP
  operations when the result is bit-identical. gdb single steps now run to the
  end of a block unless the build uses `-ExactStep`.

**Testing and tooling**

- GitHub Actions CI with a public-only build that needs no game files: runtime
  tests (81), the translator differential test against Unicorn, the block and
  VFP tests, the source audit and a manifest freshness check.
- `audit_release.py` accepts a contributor's own private identifiers
  (`local/private-patterns.txt` or `ACXI_PRIVATE_PATTERNS`).
- Fixes for generating output on a different drive from the source tree, and
  `apply_port_hooks.py` now runs from `main()`.

## Credits

Original game: Project Aces / Namco Bandai. Runtime foundation: touchHLE and its
contributors. Graphics: ANGLE with Vulkan. See [THIRD_PARTY.md](THIRD_PARTY.md)
and the retained notices for dependency origins and licenses. Original game
content is not covered by the source project's license. This is an unofficial
fan project.
