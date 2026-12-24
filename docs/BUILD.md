# Linux build

The target is x86-64 Linux with Vulkan 1.3 and a standard gamepad. Build in a Linux development environment with the following installed:

- Python 3.11 or later and Git
- Clang and Clang++ with C++20 support, CMake 3.20 or later and Ninja
- Vulkan headers and loader, SDL 3 development files, glslang with the CMake targets for SPIR-V and default resource limits, zlib, LZ4 and zstd development files

On Debian 13 (trixie) x86-64, these are the package names for the build environment:

```sh
sudo apt install build-essential python3 git clang cmake ninja-build pkg-config \
    libvulkan-dev libsdl3-dev glslang-dev glslang-tools zlib1g-dev liblz4-dev libzstd-dev
```

The Debian and SteamOS notes on this page come from the original author and predate this fork. The original SteamOS development builds used a Fedora build environment. The game needs a working Vulkan graphics driver at run time. When memory is limited, set `CMAKE_BUILD_PARALLEL_LEVEL=2` before building. Keep the game and compiler output on a filesystem with space for the generated C and object files.

## What each command does

1. `python3 yww.py verify GAME` checks the executable's SHA-256 and the presence of the content directory. This is an executable revision check. Missing or damaged files inside the content tree can still cause errors.
2. `python3 yww.py fetch` fetches the pinned public runtime into `.build/runtime/`. Subsequent builds use that checkout offline. Local edits or a different revision produce a diagnostic; move the checkout aside if you wish to retain those changes.
3. `python3 yww.py build GAME` performs both checks and recompiles the local executable. It stages the translator without the Zelda-specific hooks. The runtime contains weak stand-ins for Zelda-only linkage. The game executable is `.build/jp-v32/cmake/wwhd`; the filename is inherited from upstream.
If the path of this project contains `[`, `]`, `*` or `?`, CMake would read it as a pattern, so everything that would go in `.build/` goes to `~/.local/share/yww-recomp/build-<id>/` instead (or under `$XDG_DATA_HOME`). The game, save and log paths may contain these characters freely.

4. `python3 yww.py run GAME` verifies the input again, sets the RPX name and Pro Controller mode, and starts the locally built binary. Saves default to `$XDG_DATA_HOME/woolly-world-recompiled/save` or `~/.local/share/woolly-world-recompiled/save`. For a separate save, append `--save /path/to/test/save`.

For Steam Game Mode, add the system Python 3 executable as a non-Steam game and set the launch arguments to the absolute path to `yww.py`, then `run`, then the absolute game directory. Quote paths that contain spaces. For instance:

```text
"/path/to/yww-recomp/yww.py" run "/path/to/extracted-game"
```

## Development without game data

Run `python3 yww.py smoke` to generate placeholder functions and compile the host renderer and runtime. The output goes to `.build/smoke/`, separate from the game build. A successful link verifies toolchain compatibility. On a machine with a Vulkan display, the resulting binary also accepts `--renderer-smoke` for upstream's hardware checks. Neither check establishes title compatibility.

The original author built and linked the placeholder executable from a fresh public checkout on Debian 13 with Clang 19.1.7. They also ran the renderer checks using Mesa lavapipe and SDL's offscreen driver. Texture uploads, depth copies, triangle drawing and swapchain presentation passed. To repeat on Debian 13, install `mesa-vulkan-drivers` and run from the repository root:

```sh
python3 yww.py smoke
SDL_VIDEO_DRIVER=offscreen SDL_VIDEODRIVER=offscreen \
    VK_DRIVER_FILES=/usr/share/vulkan/icd.d/lvp_icd.json \
    .build/smoke/cmake/wwhd --renderer-smoke
```

This exercises the shared renderer using software Vulkan. The title-specific translation, physical controller and in-game behavior require a separate check with a supported local copy of the game.

The source distribution contains only the small build driver, license and documentation. Publishing changes to the shared runtime should preserve its license and attribution. Submit the source change or link the upstream PR, and update the pinned revision once the relevant scene has been checked.
