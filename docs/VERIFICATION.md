# Verification — 29 October 2026

This is the historical live-game report for the packaged candidate below.
The source export has separate [build and packaging validation](SOURCE_VALIDATION.md).

**Candidate status: bounded functional checks completed; development build remains under review.** This is not full-campaign or broad hardware certification.

Candidate executable SHA-256:

`E67B3B6B70F5438B79A42DB9EF3154F16CA978613DA083B43C9BC9A5939DC4CA`

## Current packaged candidate

The hash above matches the local `ACXiNative.exe` and `build-manifest.json`. No runtime source or executable was changed during the final functional check.

### Recent automated and diagnostic results

- **68 release runtime tests** passed for the unchanged build, covering settings persistence/error handling, input, graphics state, audio/time helpers and rumble lifecycle. They were not rerun during the final live check.
- SDL virtual-controller callbacks checked rumble start, stop and recovery after a simulated transient failure. The project owner separately reports successful vibration on their physical controller.
- **140** compiled rumble-hook comparisons passed; **234** native input scenarios and **22** view-action checks passed.
- **108** camera-state comparisons, **6** analog-axis cases and **10** camera-geometry cases passed.
- **67** content/save initialization cases passed.
- **76** isolated ANGLE/Vulkan graphics and filtering checks passed.
- The final asset audit matched all **1,942** original app files to the provided IPA and checked **376** indexed enhanced PNGs plus the enhanced intro checksum. The enhanced assets remain local and are not part of this draft.

## Final live functional check

The same packaged EXE completed four launches totaling about **46.8 minutes**, each closed normally with exit code 0. Much of the time involved attract playback, menus and paused inspection; it was not 46.8 minutes of continuous flight. A separate crash regression used three launches totaling about **25.2 minutes** and observed ten fullscreen changes, also with normal exits. These bounded runs found no crash, fatal graphics error, Vulkan device loss or EGL context loss in their logs. They do not establish that future sessions cannot fail.

Live routes reached the Campaign Continue path, Mission 1 briefing/tutorial/hangar/flight, and the Extra Mission briefing/hangar/flight. Checks included aircraft selection, moving terrain and enemies, HUD/radar/AWACS, gun and missile input, pause/resume, the original in-game pitch setting, visible and hidden mobile controls, F4 settings, F5 overlay, window-size/fullscreen changes and normal shutdown. The Extra Mission results/save screen returned to the Free Mission list, but no successful mission clear was achieved in this pass.

Sampled steady gameplay was about **29.9–30.1 game FPS / 59.9–60 display FPS** on an Intel Core i7-9750H and NVIDIA GeForce GTX 1650. The original game timing was unchanged. This was not a comparative performance benchmark or a low-end hardware test.

The game audio callback queued non-silent 48 kHz stereo PCM; this check did not include a listening or synchronization comparison. Automated mouse input did not establish sustained steering feel. The physical controller rumble result is user-reported; this audit did not measure motor feel or test multiple devices.

## Remaining coverage

- Full campaign completion, successful mission rewards/debriefing and every mission/aircraft/effect.
- Sustained hands-on mouse steering and right-stick feel across devices.
- Audio listening quality and sync against original iOS playback.
- Controller reconnect, device-specific USB/Bluetooth support and motor-strength feel.
- Performance and driver compatibility on Intel HD 520 / low-end ThinkPad hardware.
- Clean-clone build and public source/dependency/license audit.
- A redistributable runtime archive with verified contents.

## ANGLE update to chrome-158 — 5 December 2026

`dependencies/angle.json` moved from the chrome-156 build (`3b89d84`) to the
chrome-158 build (`1f6526a`). The three DLLs change; both license files are
byte-identical. The test swapped only those DLLs into an existing staged
install: the EXE and game files were unchanged.

A scripted run on an NVIDIA GeForce RTX 5070 (driver 621.40) drove the F4 menu
during the intro and attract screens. It made 20 windowed/fullscreen changes
and then stepped 8 times through the output sizes, 2.5 s apart. The window
size was sampled after each change and closed normally afterwards. Both ANGLE
builds produced the same window sizes at every step and exited with code 0.
Neither log showed an error, Vulkan device loss or EGL context loss.

The `swapchainDeferredMemoryAllocation` override in `src/bin.rs` stays. With
the override removed from a test copy of the EXE, chrome-156 also passed the
same run on this machine, so the crash it works around (seen on the GTX 1650)
does not reproduce here. This machine cannot tell whether chrome-158 still
needs it.

Not covered: flight or long sessions on chrome-158, the GTX 1650 that showed
the original crash, and Intel hardware. The Intel depth-clip fix is only in
ANGLE dev builds, not in chrome-158.

## SDL update to 2.32.10 — 5 December 2026

SDL moved from 2.26.4 (touchHLE's `rust-sdl2` fork) to 2.32.10 (`sdl2` and
`sdl2-sys` 0.39.0 from crates.io). The EXE reports `SDL-2.32.10`. This was
also the first game build after the translator changes since 29 October:
per-block tick charging, direct same-page branches, force-inlined helpers and
the VFP fast path.

The full game build passed its 71 runtime tests. With ANGLE chrome-158 on the
same RTX 5070, the scripted F4 run (20 windowed/fullscreen changes, 8
output-size steps, then 60 s more) gave the same window sizes as the
previous build. The intro movie played twice, audio initialised, and the
game quit normally with exit code 0. The log showed no errors, and SDL
accepted 583 extra controller mappings (586 before).

Not covered: no physical controller was connected, so rumble, reconnects and
USB/Bluetooth pads on SDL 2.32 are untested. Flight was not reached.

## OpenAL Soft update to 1.25.2 — 5 December 2026

OpenAL Soft moved from `23c8a35` (January 2023, 1.23 development) to the
1.25.2 release. Neither 1.25.2 nor 1.24.3 builds unchanged with LLVM-MinGW
20261020 (clang 23.1.4): its libc++ rejects 1.25.2's use of the address of
`unique_ptr::operator*`, and 1.24.3's bundled fmt calls `malloc` without
including `<cstdlib>`. The vendored tree is therefore the 1.25.2 export plus
upstream commit `7f9c6de`, which replaces that use. A standalone build of
1.25.2 had this one error only. `dependencies/provenance.json` records the
backport.

The public-only and full game builds each passed the 71 runtime tests, and the
EXE contains 1.25.2. The update was built into an existing target folder whose
CMake cache came from the old version, as a restored CI cache would be. The
wrapper's build script now reruns when the vendored tree changes; before, it
would have linked the old library without an error.

Audio was checked by sampling the game's Windows audio session peak meter
every 250 ms for 45 s from launch, against the previous SDL 2.32 build with
the old OpenAL Soft. Both were silent for the first 20 s, then audible in the
same 5 s window, with 89 audible samples each and peaks of 0.95 and 0.85. The
two logs were identical apart from the version line, and both runs exited
with code 0.

Not covered: nobody has listened to the result, and flight (3D positioned
sound, many sources at once) was not reached.

## Physical controller and input changes — 5 December 2026

The project owner played missions on the SDL 2.32.10 build with a wired Xbox
One controller (USB, `045E:02D1`), with Steam running.

- Flight controls, buttons and the settings chord work when the controller is
  connected before launch. When the controller turned off and on again during
  a session, the game followed each disconnect and reconnect.
- Rumble works. With `ACXI_TRACE_RUMBLE=1`, a short flight sent 27 rumble
  events on SDL's default Windows backend and 67 with
  `SDL_JOYSTICK_RAWINPUT=0`; the controller vibrated in both runs and SDL
  rejected none of them. Under the default RawInput backend, SDL refuses
  rumble until the first button press has matched the controller to its XInput
  slot. The game's existing retry handles this.
- The controller's XInput interface disappeared from Windows several times
  while the USB device stayed present, also with the game closed. This is
  outside the runtime and still unexplained (Steam Input is a suspect).

The stick felt weak. The game's own tilt conversion
(`clAcceleToAnalog::Process`) is linear, has no deadzone, and reaches full
input at 10° of pitch and 18° of roll, or 12.5° and 25° with the alternative
in-game setting (`SetAngleRange`). The runtime already maps full stick to
±30°, so the 15% stick deadzone was what removed the fine control. The
default is now 5%, in 1% steps from 0–25%; saved values above 25% load as 25%.
A trial setting that scaled stick tilt up to 200% made no clear difference and
was dropped.

Other input changes: the Xbox/Guide button no longer opens the settings,
because Steam and Windows Game Bar also react to it (View+Start still does).
Mouse, keyboard and stick now add together; before, a resting stick that read
just outside the deadzone silenced the mouse on that axis.

Not covered: Bluetooth and other controllers, plugging a controller in for
the first time during a session, and mouse flight after the fix.

## Game volume and control remapping — 6 December 2026

The F4 "Game volume" row and the `[bindings]` section of `acxi-settings.ini`
were checked by automated tests only. The public-only build passes 81 runtime
tests, including new ones for the volume bounds and save round trip, and for
binding parsing, defaults, unbinding, inputs bound to several actions, fixed
menu keys and keeping the section when F4 saves. GitHub Actions runs the same
build on every push.

Not covered: neither change has been tried in game. Nobody has listened to the
volume steps, and no remapped layout has been flown.

## Distribution boundary

This report was initially published with the documentation-only repository.
The prepared source edition adds the translator, adapted runtime, build scripts
and dependency notices. Original game files, generated game translations, the
compiled game EXE, saves and private enhanced assets remain outside that source
release. The private playable installation must not be uploaded wholesale.
