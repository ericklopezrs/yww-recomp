# yww-recomp (unofficial)

[Español](README.es.md)

> **Alpha — experimental.** It can crash, render incorrectly or fail in places nobody has tried. See
> [Known issues](#known-issues).

yww-recomp is an early, unofficial native Linux build of *Yoshi's Woolly World* for Wii U. A recompiler translates the
game's PowerPC code into C **on your computer** and links it to a Vulkan renderer and a Cafe OS runtime.

**This project is not affiliated with, endorsed by or sponsored by Nintendo or Good-Feel.** *Yoshi's Woolly
World* and related names are trademarks of their owners. This repository contains no game code, no game
assets and no keys.

It uses its own fork of the runtime,
[yww-recomp-runtime](https://github.com/ericklopezrs/yww-recomp-runtime), pinned to one commit by `yww.py`.

## You need your own copy

Dump the game from your own disc and console, extracted so that it has `code/` and `content/`.

- The only accepted `code/pj023.rpx` has SHA-256
  `b403574f845cb3375444dbd10a3d6c16bf2e916a36079ef803cfe981caaf0005`.
- That digest comes from a **USA v17** base-game dump (title `0005000010184D00`). The original project
  labels the same digest "Japanese v32". **No Japanese dump has been checked with this fork.**
- Use the base game, not the update folder: the update tried here has a different executable.

## Requirements

Linux x86-64, a GPU with a Vulkan 1.3 driver, a gamepad, and:

- Python 3.11+, Git, Clang/Clang++ (C++20), CMake 3.20+, Ninja, pkg-config
- Development files for Vulkan (headers and loader), SDL 3, glslang (with its CMake targets), zlib, LZ4, zstd

Package names for Debian are in the [build guide](docs/BUILD.md).

## Build and play

### With the launcher (alpha)

```sh
python3 launcher.py
```

It opens a page in your browser (Spanish or English) that checks what is missing, takes your game folder,
builds and starts the game. It copies your save before every session and keeps a log of each one. Keep the
terminal open while you use it.

### From the terminal

```sh
python3 yww.py smoke                              # toolchain check, no game needed
python3 yww.py verify "/path/to/extracted-game"
python3 yww.py build  "/path/to/extracted-game"
python3 yww.py run    "/path/to/extracted-game"
```

Saves go to `~/.local/share/woolly-world-recompiled/save` (or `$XDG_DATA_HOME`); use `--save DIR` for another
place. Settings and the shader cache go to `~/.config/tphd/`, a name inherited from the upstream port.
Low on memory while building: set `CMAKE_BUILD_PARALLEL_LEVEL=2`.

## Tested

One machine: CachyOS, Ryzen 5 3400G, RTX 3060 (NVIDIA 620.85.02), Clang 23.1.7, CMake 4.5.2.

- The game builds and is playable. About 20 minutes of play ran at roughly 60 fps (RTX 3060, Ryzen 5 3400G).
  **The full game has not been tested.**
- Sections with about 33-35 stream-out captures per frame went from about 21 fps to 55-60 fps with this
  fork's buffer reuse, with no graphical problems noticed.
- It compiles with Vulkan-Headers 1.4.309 and 1.4.370. The 20-minute session was played on the 1.4.370 build;
  the before/after frame-rate comparison above was measured on a 1.4.309 build.

## Not tested

- Finishing the game, saving and reloading across worlds, co-op, GamePad features.
- AMD or Intel GPUs with this fork's changes, Steam Deck, other distributions.
- Japanese or other regional dumps. macOS, Windows and Switch are not targets.

Expect stutter the first time each shader appears. Save states, warp, aspect-ratio switching and frame
interpolation are leftovers from the upstream Twilight Princess port and are not expected to work. If GamePad
audio sounds doubled, try `WWHD_AUDIO_OUTPUT=tv`.

## Known issues

- **Geometry shaders are not implemented.** The log has shown `geometry shaders are not implemented by this
  Vulkan backend`; something may be missing on screen where the game uses them.
- The full game has not been tested.
- Saving and reloading across worlds has not been tested. Keep a copy of any save you care about.
- Stutter while new shaders compile. Two experimental options that reduce it are on by default, tried on one
  PC and a few levels only. With them something may appear late or render wrong; turn them off by setting
  `WWHD_VK_ASYNC_SHADERS=0` or `WWHD_VK_GENERIC_FETCH=0` before the command.

## Changes over the original runtime

- Stream-out capture buffer is reused instead of allocated on every capture.
- An environment variable is no longer read on every indirect branch.
- Profiler lines (`WWHD_PROFILE=1`) for GPU waits, stream-out and buffer allocations.
- Builds with Vulkan headers that no longer declare the portability subset.

These changes were made with AI assistance (Claude, by Anthropic).

## License and credits

[Mozilla Public License 2.0](LICENSE). Third-party components keep their own licenses. See
[CREDITS.md](CREDITS.md).

Never share dumps, generated C code, compiled game binaries, shader caches, keys or saves, in issues or
pull requests either.
