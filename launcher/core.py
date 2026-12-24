# SPDX-License-Identifier: MPL-2.0
"""Launcher logic without any user interface: dependencies, game folder, saves, build and play.

Errors carry a code and parameters; strings.json turns them into Spanish or English text.
Commands are always run as argument lists, never through a shell.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

import yww

APP = "yww-recomp"
MARKER = ".yww-backup.json"
CREATOR = "yww-recomp-launcher"
KEEP_BACKUPS = 10
MAX_SAVE_BYTES = 200 * 1024 * 1024
MAX_SAVE_FILES = 5000
SCALES = (1.0, 1.5, 2.0, 3.0)
BACKUP_NAME = re.compile(r"\d{8}-\d{6}(-\d+)?")
BASE_TITLE_PREFIX, UPDATE_PREFIX, DLC_PREFIX = "00050000", "0005000E", "0005000C"
SUPPORTED_TITLE = "0005000010184D00"
DISC_IMAGES = {".wud", ".wux", ".wua", ".iso", ".rpx", ".zip", ".7z", ".rar"}


class LauncherError(Exception):
    def __init__(self, code, **params):
        super().__init__(code, params)
        self.code = code
        self.params = params

    def as_dict(self):
        return {"code": self.code, "params": self.params}


# ---------------------------------------------------------------- places

def _xdg(variable, fallback):
    value = os.environ.get(variable, "")
    return Path(value) if os.path.isabs(value) else Path.home() / fallback


def config_file():
    return _xdg("XDG_CONFIG_HOME", ".config") / APP / "launcher.json"


def log_dir():
    return _xdg("XDG_STATE_HOME", ".local/state") / APP / "logs"


def backup_dir():
    return _xdg("XDG_DATA_HOME", ".local/share") / APP / "backups"


def default_save():
    """The same default as `yww.py run`."""
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "woolly-world-recompiled/save"


def timestamp():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def new_log(kind):
    directory = log_dir()
    directory.mkdir(parents=True, exist_ok=True)
    stamp, n = timestamp(), 1
    while True:
        path = directory / (f"{kind}-{stamp}.log" if n == 1 else f"{kind}-{stamp}-{n}.log")
        try:
            path.touch(exist_ok=False)
            return path
        except FileExistsError:
            n += 1


def latest_log(kind):
    logs = sorted(log_dir().glob(f"{kind}-*.log"), key=lambda p: (p.stat().st_mtime, p.name))
    return logs[-1] if logs else None


# ---------------------------------------------------------------- configuration

def load_config():
    config = {"game": "", "save": str(default_save()), "scale": 1.0, "lang": ""}
    try:
        stored = json.loads(config_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return config
    if not isinstance(stored, dict):
        return config
    for key in ("game", "save", "lang"):
        if isinstance(stored.get(key), str) and (stored[key] or key != "save"):
            config[key] = stored[key]
    if stored.get("scale") in SCALES:
        config["scale"] = float(stored["scale"])
    return config


def save_config(config):
    path = config_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(config, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def user_path(text):
    """A path typed or pasted by a person: newlines, surrounding quotes and ~ are accepted."""
    text = text.strip("\r\n")
    if len(text) > 1 and text[0] == text[-1] and text[0] in "'\"" and not os.path.exists(text):
        text = text[1:-1]
    if not text:
        raise LauncherError("path_empty")
    path = Path(os.path.expanduser(text))
    if not path.is_absolute():
        raise LauncherError("path_relative", path=text)
    return path


# ---------------------------------------------------------------- game folder

def title_info(folder):
    """(title id, version) from the folder's metadata, or (None, None)."""
    for relative in ("meta/meta.xml", "code/app.xml"):
        try:
            with (folder / relative).open("rb") as stream:
                text = stream.read(65536).decode("utf-8", "replace")
        except OSError:
            continue
        title = re.search(r"<title_id\b[^>]*>\s*([0-9A-Fa-f]{16})\s*<", text)
        version = re.search(r"<title_version\b[^>]*>\s*([0-9A-Fa-f]+)\s*<", text)
        if title:
            return title[1].upper(), version[1] if version else None
    return None, None


def looks_like_game(folder):
    return (folder / "code").is_dir() and ((folder / "content").is_dir() or (folder / "meta").is_dir())


def check_game(folder):
    """Raises LauncherError unless `folder` is the supported extracted game."""
    folder = Path(folder)
    try:
        if not folder.exists():
            raise LauncherError("game_missing", path=str(folder))
        if folder.is_file():
            code = "game_image" if folder.suffix.lower() in DISC_IMAGES else "game_is_file"
            raise LauncherError(code, path=str(folder))
        rpx = folder / "code" / "pj023.rpx"
        if not rpx.is_file():
            if folder.name.lower() in ("code", "content", "meta") and looks_like_game(folder.parent):
                raise LauncherError("game_inside", path=str(folder.parent))
            children = sorted(c for c in folder.iterdir() if c.is_dir() and looks_like_game(c))
            if children:
                raise LauncherError("game_parent", folders=", ".join(c.name for c in children))
        title, version = title_info(folder)
        if title and title.startswith(DLC_PREFIX):
            raise LauncherError("game_dlc", title=title)
        digest = None
        if rpx.is_file():
            with rpx.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != yww.RPX_SHA256:
            if title and title.startswith(UPDATE_PREFIX):
                raise LauncherError("game_update", title=title, version=version or "?")
            if title and title != SUPPORTED_TITLE:
                raise LauncherError("game_other_title", title=title)
            if digest is None:
                raise LauncherError("game_no_rpx", path=str(folder))
            raise LauncherError("game_wrong_hash", digest=digest[:12], version=version or "?")
        if not (folder / "content").is_dir():
            raise LauncherError("game_no_content", path=str(folder))
    except OSError as error:
        raise LauncherError("game_unreadable", detail=str(error))
    return folder


# ---------------------------------------------------------------- saves

def _within(path, parent):
    return path == parent or parent in path.parents


def check_save_folder(save, game=None):
    """Raises LauncherError for folders that must not be used as the save folder."""
    real = Path(os.path.realpath(save))
    home = Path(os.path.realpath(Path.home()))
    if real == Path("/") or _within(home, real):
        raise LauncherError("save_too_broad", path=str(save))
    if real.exists() and not real.is_dir():
        raise LauncherError("save_not_folder", path=str(save))
    if game and _within(real, Path(os.path.realpath(game))):
        raise LauncherError("save_in_game", path=str(save))
    backups = Path(os.path.realpath(backup_dir()))
    if _within(real, backups) or _within(backups, real):
        raise LauncherError("save_holds_backups", path=str(save))
    inner = real / "save"
    if inner.is_dir() and not (real / "user").is_dir() and ((inner / "user").is_dir() or (inner / "common").is_dir()):
        raise LauncherError("save_one_level_up", path=str(Path(save) / "save"))
    return Path(save)


def _measure(save):
    """(files, bytes) under `save`; refuses anything that cannot be copied faithfully."""
    files = total = 0
    pending = [save]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    pending.append(entry.path)
                elif entry.is_file():  # follows links to files: the data itself is copied
                    files += 1
                    total += entry.stat().st_size
                else:
                    raise LauncherError("backup_odd_file", path=entry.path)
                if files > MAX_SAVE_FILES or total > MAX_SAVE_BYTES:
                    raise LauncherError("backup_too_big", path=str(save))
    return files, total


def own_backups(source=None):
    """Backups this launcher made (optionally of one save folder), oldest first."""
    found = []
    root = backup_dir()
    if not root.is_dir():
        return found
    for path in root.iterdir():
        if path.is_symlink() or not path.is_dir() or not BACKUP_NAME.fullmatch(path.name):
            continue
        try:
            marker = json.loads((path / MARKER).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(marker, dict) and marker.get("creator") == CREATOR:
            if source is None or marker.get("source") == source:
                found.append(path)

    def order(path):
        stamp, _, n = path.name[9:].partition("-")
        return path.name[:8], stamp, int(n or 1)

    return sorted(found, key=order)


def backup_save(save):
    """Copies the save folder. Returns the backup, or None when there is nothing to copy yet.

    Only reads the save folder. Raises LauncherError when the copy could not be made.
    """
    save = Path(save)
    try:
        if not save.exists():
            return None
        source = os.path.realpath(save)
        check_save_folder(save)
        files, _ = _measure(source)
        if not files:
            return None
        root = backup_dir()
        root.mkdir(parents=True, exist_ok=True)
        stamp = timestamp()
        # number after the highest one in use: a freed lower number would make the newest copy look oldest
        used = [int(p.name[len(stamp) + 1:] or 1) for p in root.glob(f"{stamp}*") if BACKUP_NAME.fullmatch(p.name)]
        n = max(used, default=0) + 1
        target = root / (stamp if n == 1 else f"{stamp}-{n}")
        partial = Path(tempfile.mkdtemp(prefix="partial-", dir=root))
        try:
            shutil.copytree(source, partial / "save")
            (partial / MARKER).write_text(json.dumps({"creator": CREATOR, "source": source}), encoding="utf-8")
            os.rename(partial, target)
        except BaseException:
            shutil.rmtree(partial, ignore_errors=True)  # made by this call just above
            raise
    except (OSError, shutil.Error) as error:
        raise LauncherError("backup_error", detail=str(error)[:500])
    for old in own_backups(source)[:-KEEP_BACKUPS]:
        if old != target:  # never the copy just made, even if the clock went backwards
            shutil.rmtree(old, ignore_errors=True)
    return target


# ---------------------------------------------------------------- dependencies

PACKAGES = {  # what: (Arch, Debian, Fedora)
    "python": ("python", "python3", "python3"),
    "git": ("git", "git", "git"),
    "clang": ("clang", "clang", "clang"),
    "cmake": ("cmake", "cmake", "cmake"),
    "ninja": ("ninja", "ninja-build", "ninja-build"),
    "pkg-config": ("pkgconf", "pkg-config", "pkgconf-pkg-config"),
    "vulkan": ("vulkan-headers vulkan-icd-loader", "libvulkan-dev", "vulkan-headers vulkan-loader-devel"),
    "glslang": ("glslang", "glslang-dev glslang-tools", "glslang-devel"),
    "sdl3": ("sdl3", "libsdl3-dev", "SDL3-devel"),
    "zlib": ("zlib", "zlib1g-dev", "zlib-devel"),
    "lz4": ("lz4", "liblz4-dev", "lz4-devel"),
    "zstd": ("zstd", "libzstd-dev", "libzstd-devel"),
}
INSTALL = {"arch": (0, "sudo pacman -S --needed "), "debian": (1, "sudo apt install "),
           "fedora": (2, "sudo dnf install ")}

# The same lookups as the runtime's CMake files, so that "found" here means found there.
PROBE = """cmake_minimum_required(VERSION 3.20)
project(yww_probe C CXX)
macro(report name)
  message(STATUS "YWW ${name} ${ARGN}")
endmacro()
find_package(Vulkan 1.3 QUIET)
if(Vulkan_FOUND)
  report(vulkan ok)
endif()
find_package(glslang CONFIG QUIET)
if(TARGET glslang::glslang)
  report(glslang ok)
endif()
find_package(SDL3 CONFIG QUIET)
if(TARGET SDL3::SDL3)
  report(sdl3 ok)
endif()
find_package(ZLIB QUIET)
if(ZLIB_FOUND)
  report(zlib ok)
endif()
find_path(LZ4_INCLUDE_DIR lz4.h)
find_library(LZ4_LIBRARY NAMES lz4)
if(LZ4_INCLUDE_DIR AND LZ4_LIBRARY)
  report(lz4 ok)
endif()
find_package(zstd CONFIG QUIET)
if(TARGET zstd::libzstd OR TARGET zstd::libzstd_shared OR TARGET zstd::libzstd_static)
  report(zstd ok)
else()
  find_package(PkgConfig QUIET)
  if(PKG_CONFIG_FOUND)
    pkg_check_modules(PROBE_ZSTD QUIET libzstd)
    if(PROBE_ZSTD_FOUND)
      report(zstd ok)
    endif()
  endif()
endif()
"""
LIBRARIES = ("vulkan", "glslang", "sdl3", "zlib", "lz4", "zstd")


def distro(os_release="/etc/os-release"):
    try:
        text = Path(os_release).read_text(encoding="utf-8")
    except OSError:
        return None
    fields = dict(re.findall(r'^(ID|ID_LIKE)="?([^"\n]*)"?$', text, re.MULTILINE))
    for name in [fields.get("ID", "")] + fields.get("ID_LIKE", "").split():
        if name in ("arch", "cachyos"):
            return "arch"
        if name in ("debian", "ubuntu"):
            return "debian"
        if name in ("fedora", "rhel"):
            return "fedora"
    return None


def install_command(missing, family):
    if not missing or family not in INSTALL:
        return ""
    column, command = INSTALL[family]
    return command + " ".join(PACKAGES[name][column] for name in missing)


def vulkan_driver_present():
    if os.environ.get("VK_DRIVER_FILES") or os.environ.get("VK_ICD_FILENAMES"):
        return True
    roots = ["/usr/share", "/etc", "/usr/local/share", str(_xdg("XDG_DATA_HOME", ".local/share"))]
    return any(any(Path(root, "vulkan/icd.d").glob("*.json")) for root in roots)


def _cmake_version():
    try:
        output = subprocess.run(["cmake", "--version"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    match = re.search(r"(\d+)\.(\d+)", output)
    return (int(match[1]), int(match[2])) if match else None


def _probe_libraries():
    with tempfile.TemporaryDirectory(prefix="yww-probe-") as directory:
        Path(directory, "CMakeLists.txt").write_text(PROBE, encoding="utf-8")
        try:
            run = subprocess.run(["cmake", "-S", directory, "-B", str(Path(directory, "build")), "-G", "Ninja",
                                  "-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++"],
                                 capture_output=True, text=True, errors="replace", timeout=180)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if run.returncode:
            return None
        return set(re.findall(r"YWW (\S+) ok", run.stdout))


def check_dependencies():
    missing = [name for name in ("git", "ninja", "pkg-config") if not shutil.which(name)]
    if not (shutil.which("clang") and shutil.which("clang++")):
        missing.append("clang")
    version = _cmake_version() if shutil.which("cmake") else None
    if not version or version < (3, 20):
        missing.append("cmake")
    found = None
    if not {"clang", "cmake", "ninja"} & set(missing):
        found = _probe_libraries()
    unknown = []
    if found is None:
        unknown = list(LIBRARIES)  # cannot be checked until the tools work
    else:
        missing += [name for name in LIBRARIES if name not in found]
    family = distro()
    return {"missing": missing, "unknown": unknown, "driver": vulkan_driver_present(), "distro": family,
            "command": install_command(missing + unknown, family),
            "packages": {name: PACKAGES[name][INSTALL.get(family, (0,))[0]] for name in missing + unknown},
            "ok": not missing and not unknown}


# ---------------------------------------------------------------- build state

def binary():
    return yww.WORK / "jp-v32/cmake/wwhd"


def stamp_file():
    return yww.WORK / "jp-v32/launcher-build.json"


def build_state():
    """none, ready or outdated (built from another runtime commit)."""
    if not binary().is_file():
        return "none"
    try:
        revision = json.loads(stamp_file().read_text(encoding="utf-8")).get("revision")
    except (OSError, ValueError, AttributeError):
        return "ready"  # built with yww.py from the command line
    return "ready" if revision == yww.REVISION else "outdated"


def runtime_state():
    """ok (usable or not downloaded yet), other (another commit) or dirty."""
    runtime = yww.RUNTIME
    if not (runtime / ".git").is_dir():
        return "ok" if not runtime.exists() else "dirty"
    git = ["git", "-C", str(runtime)]
    try:
        head = subprocess.run(git + ["rev-parse", "--verify", "HEAD"], capture_output=True, text=True)
        if head.returncode:
            return "ok"  # interrupted download: yww.py fetches again
        if head.stdout.strip() != yww.REVISION:
            return "other"
        status = subprocess.run(git + ["status", "--porcelain"], capture_output=True)
    except OSError:
        return "ok"  # no git: reported by the dependency check
    return "dirty" if status.returncode or status.stdout.strip() else "ok"


def set_runtime_aside():
    """Renames (never deletes) a runtime checkout that yww.py would refuse."""
    target = yww.RUNTIME.with_name(f"runtime-old-{timestamp()}")
    os.rename(yww.RUNTIME, target)
    return target


def build_jobs():
    cpus = os.cpu_count() or 1
    try:
        total = int(re.search(r"MemTotal:\s*(\d+)", Path("/proc/meminfo").read_text())[1]) * 1024
    except (OSError, TypeError):
        return min(cpus, 4)
    return max(1, min(cpus, int(total // (2 * 1024 ** 3))))


def free_space():
    """Free bytes on the disk that will hold the build."""
    place = yww.WORK
    while not place.exists():
        place = place.parent
    return shutil.disk_usage(place).free


def game_running():
    """True when a game built here is running, also one started by an earlier launcher."""
    wanted = str(binary())
    for entry in Path("/proc").glob("[0-9]*/exe"):
        try:
            if os.readlink(entry) == wanted:
                return True
        except OSError:
            pass
    return False


# ---------------------------------------------------------------- jobs

class Jobs:
    """At most one build or one game at a time."""

    def __init__(self, yww_script=None):
        self.script = str(yww_script or yww.ROOT / "yww.py")
        self.lock = threading.RLock()
        self.build_process = None
        self.game_process = None
        self.build = {"state": "idle", "stage": "", "done": 0, "total": 0}
        self.game = {"state": "idle", "code": 0}

    def busy(self):
        return self.build["state"] == "running" or self.game["state"] == "running"

    def _require_idle(self):
        if self.busy() or game_running():
            raise LauncherError("busy")

    def start_build(self, game):
        with self.lock:
            self._require_idle()
            game = check_game(game)
            if runtime_state() != "ok":
                raise LauncherError("runtime_" + runtime_state())
            need = (1 if binary().is_file() else 3) * 1024 ** 3
            if free_space() < need:
                raise LauncherError("disk_full", need=need // 1024 ** 3, path=str(yww.WORK))
            log = new_log("build")
            env = dict(os.environ, PYTHONUNBUFFERED="1")
            env.setdefault("CMAKE_BUILD_PARALLEL_LEVEL", str(build_jobs()))
            self.build_process = subprocess.Popen(
                [sys.executable, "-u", self.script, "build", str(game)], cwd=str(yww.ROOT), env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True)
            self.build = {"state": "running", "stage": "fetch", "done": 0, "total": 0}
            threading.Thread(target=self._follow_build, args=(self.build_process, log), daemon=True).start()

    def _follow_build(self, process, log):
        with log.open("wb") as out, process.stdout:
            for raw in process.stdout:
                out.write(raw)
                out.flush()
                self.parse_build_line(raw.decode("utf-8", "replace"))
        code = process.wait()
        with self.lock:
            if self.build["state"] == "cancelling":
                self.build["state"] = "cancelled"
            elif code or not binary().is_file():
                self.build["state"] = "failed"
            else:
                stamp_file().write_text(json.dumps({"revision": yww.REVISION}), encoding="utf-8")
                self.build["state"] = "done"

    def parse_build_line(self, line):
        counter = re.match(r"\[(\d+)/(\d+)\]", line)
        if counter:
            self.build.update(stage="compile", done=int(counter[1]), total=int(counter[2]))
        elif line.startswith("Runtime ") and self.build["stage"] == "fetch":
            self.build["stage"] = "translate"
        elif line.startswith("-- ") and self.build["stage"] == "translate":
            self.build["stage"] = "configure"

    def cancel_build(self):
        with self.lock:
            process = self.build_process
            if self.build["state"] != "running" or process is None:
                return
            self.build["state"] = "cancelling"
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(process.pid, sig)  # the whole group started above: cmake, ninja, compilers
            except ProcessLookupError:
                return
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                continue

    def play(self, config, without_backup=False):
        with self.lock:
            self._require_idle()
            game = check_game(config["game"])
            if build_state() == "none":
                raise LauncherError("not_built")
            save = check_save_folder(user_path(config["save"]), game)
            backup = None
            if not without_backup:
                backup = backup_save(save)  # raises: the caller asks before playing without a copy
            log = new_log("game")
            scale = config.get("scale", 1.0)
            with log.open("w", encoding="utf-8", errors="replace") as out:
                out.write(f"yww-recomp launcher (alpha) | {datetime.datetime.now():%Y-%m-%d %H:%M:%S}\n"
                          f"runtime {yww.REVISION} | scale {scale:g} | "
                          f"backup {backup.name if backup else 'skipped' if without_backup else 'nothing to copy'}\n")
                out.flush()
                env = dict(os.environ, WWHD_RES_SCALE=f"{scale:g}", PYTHONUNBUFFERED="1")
                self.game_process = subprocess.Popen(
                    [sys.executable, "-u", self.script, "run", str(game), "--save", str(save)], cwd=str(yww.ROOT),
                    env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
            self.game = {"state": "running", "code": 0}
            threading.Thread(target=self._follow_game, args=(self.game_process, log), daemon=True).start()
            return backup

    def _follow_game(self, process, log):
        code = process.wait()
        with log.open("a", encoding="utf-8") as out:
            out.write(f"\nexit code {code}\n")
        with self.lock:
            self.game = {"state": "ended", "code": code}
