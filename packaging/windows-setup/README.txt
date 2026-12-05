ACXi Windows setup

1. Extract this entire ZIP to a folder with at least 5 GB of free space.
   Do not run it from inside the ZIP window.
2. Double-click Setup-ACXi.bat and select your own Ace Combat Xi 1.1.3 IPA
   when asked. You can also drag the IPA onto Setup-ACXi.bat.
3. When setup says it is ready, double-click Play-ACXi.bat to play.

The first build can take a long time and may be quiet for several minutes.
Keep the setup window open until it says it is ready. Running setup again
rebuilds the game, for example after you update this package.

Requirements: 64-bit Windows 10 or 11 and a graphics driver with Vulkan
support. This package does not include the game or an IPA.

If setup fails, it saves setup-log.txt next to this file. Include that file
when you report a problem. If the game itself fails, include
source\local\player\touchHLE_log.txt instead.

Settings: press F4 in game. Performance overlay: F5.
Play-ACXi.bat passes extra options to the game, for example:
  Play-ACXi.bat --fullscreen

See source\docs\BUILDING.md for more detail and source\THIRD_PARTY.md for
project credits. Licenses for bundled tools are in tools-bundle\licenses and
the tool directories.
