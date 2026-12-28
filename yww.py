#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""Build the supported Wii U executable with the pinned Linux/Vulkan runtime."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def work_directory(root):
    """root/.build, unless the path holds characters that CMake's file(GLOB) reads as a pattern."""
    if not set("[]*?") & set(str(root)):
        return root / ".build"
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
    return data / "yww-recomp" / ("build-" + hashlib.sha256(os.fsencode(root)).hexdigest()[:12])


WORK = work_directory(ROOT)
RUNTIME = WORK / "runtime"
REMOTE = "https://github.com/ericklopezrs/yww-recomp-runtime"
REVISION = "fcc0fc291efb8d4b1753a0eda34ec59c42961af4"
# The one accepted executable. The original project labels it "JP v32"; a USA v17 base-game dump
# has the same digest. No Japanese dump has been checked with this fork.
RPX_SHA256 = "b403574f845cb3375444dbd10a3d6c16bf2e916a36079ef803cfe981caaf0005"


def verify(game):
    rpx = game / "code" / "pj023.rpx"
    if not rpx.is_file() or not (game / "content").is_dir():
        raise ValueError("Expected an extracted game directory with code/pj023.rpx and content/.")
    with rpx.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != RPX_SHA256:
        raise ValueError(f"Unsupported executable ({digest}). See README for the supported digest.")
    print("Matched the supported executable.", flush=True)
    return rpx


def fetch_runtime():
    WORK.mkdir(parents=True, exist_ok=True)
    if not RUNTIME.exists():
        subprocess.run(["git", "init", "-q", str(RUNTIME)], check=True)
    if not (RUNTIME / ".git").is_dir():
        raise ValueError("The runtime directory must be a Git checkout.")
    git = ["git", "-C", str(RUNTIME)]
    head = subprocess.run(git + ["rev-parse", "--verify", "HEAD"], capture_output=True, text=True)
    if head.returncode:
        subprocess.run(git + ["fetch", "--depth=1", REMOTE, REVISION], check=True)
        subprocess.run(git + ["checkout", "--detach", REVISION], check=True)
    elif head.stdout.strip() != REVISION:
        raise ValueError("Unexpected runtime revision. Move .build/runtime aside and retry.")
    if subprocess.check_output(git + ["status", "--porcelain"]).strip():
        raise ValueError("Use a clean runtime checkout. Keep local changes in a separate directory.")
    print(f"Runtime {REVISION}", flush=True)


def build(game):
    rpx = verify(game) if game is not None else None
    fetch_runtime()
    mode = "jp-v32" if rpx else "smoke"
    build_dir = WORK / mode
    generated = build_dir / "generated"
    generated.mkdir(parents=True, exist_ok=True)
    if rpx:
        # The shared runtime's default hook list belongs to another game.
        # Stage its translator with the module layout intact and an empty hook set.
        tools = build_dir / "tools"
        translator = tools / "recomp"
        translator.mkdir(parents=True, exist_ok=True)
        for module in ("analyze.py", "ppc2c.py", "recomp.py"):
            shutil.copyfile(RUNTIME / "tools" / "recomp" / module, translator / module)
        shutil.copyfile(RUNTIME / "tools" / "rpx.py", tools / "rpx.py")
        if list(translator.glob("hooks*.txt")):
            raise ValueError("Unexpected hook list in the title translator directory.")
        subprocess.run([sys.executable, str(translator / "recomp.py"), str(rpx), str(generated)], check=True)
    else:
        subprocess.run([sys.executable, str(RUNTIME / "tools/recomp/stubgen.py"), str(generated)], check=True)
    binary_dir = build_dir / "cmake"
    subprocess.run(["cmake", "-S", str(RUNTIME), "-B", str(binary_dir), "-G", "Ninja",
                    "-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++",
                    "-DCMAKE_BUILD_TYPE=Release", "-DWWHD_RENDERER=VULKAN",
                    f"-DGEN_DIR={generated}"], check=True)
    subprocess.run(["cmake", "--build", str(binary_dir), "--target", "wwhd"], check=True)
    print(binary_dir / "wwhd")


def run(game, save):
    verify(game)
    binary = WORK / "jp-v32/cmake/wwhd"
    if not binary.is_file():
        raise ValueError("Build this title first with: python3 yww.py build GAME")
    save.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, WWHD_RPX="pj023.rpx", WWHD_INTERP="0",
               WWHD_GAME_UI_ONLY="1", WWHD_PRO_CONTROLLER="1", WWHD_VIEW_BUTTON="0")
    env.setdefault("WWHD_RES_SCALE", "1")
    # Experimental stutter reductions, on by default; set either to 0 to turn it off.
    env.setdefault("WWHD_VK_ASYNC_SHADERS", "1")
    env.setdefault("WWHD_VK_GENERIC_FETCH", "1")
    state = save.parent / "runtime"
    state.mkdir(parents=True, exist_ok=True)
    os.chdir(state)
    os.execve(binary, [str(binary), "--game", str(game), "--save", str(save)], env)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("fetch", help="fetch and check the pinned public runtime")
    sub.add_parser("smoke", help="compile a placeholder runtime without game data")
    for name in ("verify", "build", "run"):
        cmd = sub.add_parser(name)
        cmd.add_argument("game", type=Path, help="root of your extracted base game")
        if name == "run":
            data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
            cmd.add_argument("--save", type=Path, default=data / "woolly-world-recompiled/save")
    args = parser.parse_args()
    if args.action == "fetch":
        fetch_runtime()
    elif args.action == "smoke":
        build(None)
    elif args.action == "build":
        build(args.game.resolve())
    elif args.action == "verify":
        verify(args.game.resolve())
    else:
        run(args.game.resolve(), args.save.resolve())


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
