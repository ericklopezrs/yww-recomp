# SPDX-License-Identifier: MPL-2.0
"""Local web server of the launcher. Listens on 127.0.0.1 only.

Every request needs the exact Host; every /api/ request also needs the session token, and a
foreign Origin is refused (POST requests must send ours).
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import threading
import time

from . import core

HERE = Path(__file__).resolve().parent
MAX_BODY = 64 * 1024
IDLE_EXIT = 600  # seconds without any request (background tabs poll slowly)


class Launcher(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port=0, jobs=None):
        super().__init__(("127.0.0.1", port), Handler)
        self.token = secrets.token_urlsafe(32)
        self.host = f"127.0.0.1:{self.server_address[1]}"
        self.origin = f"http://{self.host}"
        self.jobs = jobs or core.Jobs()
        self.last_request = time.monotonic()

    @property
    def url(self):
        return f"{self.origin}/#{self.token}"  # the fragment is never sent in a request

    def stop(self):
        threading.Thread(target=self.shutdown, daemon=True).start()

    def watch_idle(self):
        while True:
            time.sleep(15)
            if time.monotonic() - self.last_request > IDLE_EXIT and not self.jobs.busy():
                self.stop()
                return


def picker_command(title, start):
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return None
    kde = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "")
    for name in (("kdialog", "zenity") if kde else ("zenity", "kdialog")):
        if shutil.which(name):
            if name == "zenity":
                return ["zenity", "--file-selection", "--directory", f"--title={title}", f"--filename={start}/"]
            return ["kdialog", "--title", title, "--getexistingdirectory", start]
    return None


def pick_folder(title, start):
    """The chosen folder, "" if cancelled, or None when there is no system dialog."""
    command = picker_command(title, start if os.path.isdir(start) else str(Path.home()))
    if not command:
        return None
    run = subprocess.run(command, capture_output=True)
    if run.returncode == 1:
        return ""
    if run.returncode:
        return None
    return os.fsdecode(run.stdout).rstrip("\n")


def list_folder(text):
    path = core.user_path(text) if text else Path.home()
    try:
        names = sorted((e.name for e in os.scandir(path) if e.is_dir() and not e.name.startswith(".")),
                       key=str.lower)
    except OSError as error:
        raise core.LauncherError("path_unreadable", detail=str(error))
    return {"path": str(path), "parent": str(path.parent), "folders": names}


def game_status(folder):
    if not folder:
        return {"ok": False, "error": None}
    try:
        core.check_game(folder)
    except core.LauncherError as error:
        return {"ok": False, "error": error.as_dict()}
    return {"ok": True, "error": None}


class Handler(BaseHTTPRequestHandler):
    server_version = "yww-launcher"
    sys_version = ""
    timeout = 30

    def log_message(self, *args):
        pass  # requests are not logged: nothing personal ends up in the terminal

    def send(self, status, body, kind="application/json", nonce=""):
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         f"default-src 'none'; connect-src 'self'; script-src 'nonce-{nonce}'; "
                         f"style-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, data, status=200):
        self.send(status, json.dumps(data).encode("ascii"))

    def allowed(self, api, post):
        if self.headers.get("Host") != self.server.host:
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin != self.server.origin:
            return False
        if post and origin is None:
            return False
        if api:
            token = self.headers.get("X-Token", "")
            return secrets.compare_digest(token.encode("utf-8", "replace"), self.server.token.encode())
        return True

    def do_GET(self):
        api = self.path.startswith("/api/")
        if not self.allowed(api, False):
            return self.send_json({"error": {"code": "forbidden", "params": {}}}, 403)
        self.server.last_request = time.monotonic()
        if self.path == "/":
            nonce = secrets.token_urlsafe(16)
            page = (HERE / "index.html").read_text(encoding="utf-8").replace("__NONCE__", nonce)
            return self.send(200, page.encode(), "text/html", nonce)
        if self.path == "/strings.json":
            return self.send(200, (HERE / "strings.json").read_bytes())
        if self.path == "/api/status":
            jobs = self.server.jobs
            return self.send_json({"build": jobs.build, "game": jobs.game, "built": core.build_state(),
                                   "runtime": core.runtime_state()})
        self.send_json({"error": {"code": "not_found", "params": {}}}, 404)

    def do_POST(self):
        if not self.allowed(True, True):
            return self.send_json({"error": {"code": "forbidden", "params": {}}}, 403)
        self.server.last_request = time.monotonic()
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= MAX_BODY or self.headers.get("Content-Type") != "application/json":
                raise ValueError
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict) or not all(isinstance(v, (str, bool, int, float)) for v in data.values()):
                raise ValueError
        except ValueError:
            return self.send_json({"error": {"code": "bad_request", "params": {}}}, 400)
        action = getattr(self, "api_" + self.path.removeprefix("/api/").replace("-", "_"), None)
        if not self.path.startswith("/api/") or action is None:
            return self.send_json({"error": {"code": "not_found", "params": {}}}, 404)
        try:
            self.send_json(action(data) or {})
        except core.LauncherError as error:
            self.send_json({"error": error.as_dict()})
        except Exception as error:  # shown to the person instead of a silent failure
            self.send_json({"error": {"code": "internal", "params": {"detail": f"{type(error).__name__}: {error}"}}}, 500)

    # ---- actions

    def api_config(self, data):
        config = core.load_config()
        return {"config": config, "game": game_status(config["game"]), "default_save": str(core.default_save()),
                "scales": core.SCALES, "backups": str(core.backup_dir()), "logs": str(core.log_dir())}

    def api_dependencies(self, data):
        return core.check_dependencies()

    def api_options(self, data):
        config = core.load_config()
        if data.get("lang") in ("es", "en"):
            config["lang"] = data["lang"]
        if "scale" in data:
            if data["scale"] not in core.SCALES:
                raise core.LauncherError("bad_request")
            config["scale"] = float(data["scale"])
        core.save_config(config)

    def api_set_game(self, data):
        path = core.user_path(str(data.get("path", "")))
        status = game_status(str(path))
        config = core.load_config()
        if status["ok"]:
            config["game"] = str(path)
            core.save_config(config)
        return {"path": str(path), "game": status}

    def api_set_save(self, data):
        config = core.load_config()
        text = str(data.get("path", ""))
        path = core.user_path(text) if text else core.default_save()
        core.check_save_folder(path, config["game"] or None)
        config["save"] = str(path)
        core.save_config(config)
        return {"path": str(path)}

    def api_pick(self, data):
        chosen = pick_folder(str(data.get("title", "")), str(data.get("start", "")))
        return {"path": chosen, "dialog": chosen is not None}

    def api_list(self, data):
        return list_folder(str(data.get("path", "")))

    def api_build(self, data):
        self.server.jobs.start_build(core.load_config()["game"])

    def api_cancel(self, data):
        self.server.jobs.cancel_build()

    def api_reset_runtime(self, data):
        if self.server.jobs.busy():
            raise core.LauncherError("busy")
        if core.runtime_state() != "ok":
            return {"moved": str(core.set_runtime_aside())}

    def api_play(self, data):
        try:
            backup = self.server.jobs.play(core.load_config(), without_backup=data.get("without_backup") is True)
        except core.LauncherError as error:
            if error.code.startswith("backup_"):
                return {"confirm_no_backup": error.as_dict()}
            raise
        return {"backup": str(backup) if backup else ""}

    def api_log(self, data):
        path = self.log_path(data)
        if not path:
            return {"path": "", "text": ""}
        with path.open("rb") as stream:
            stream.seek(max(0, path.stat().st_size - 16000))
            return {"path": str(path), "text": stream.read().decode("utf-8", "replace")}

    def api_open(self, data):
        if data.get("kind") == "folder":
            path = core.log_dir()
            path.mkdir(parents=True, exist_ok=True)
        else:
            path = self.log_path(data)
        if not path:
            raise core.LauncherError("no_log")
        if not shutil.which("xdg-open"):
            raise core.LauncherError("no_opener", path=str(path))
        subprocess.Popen(["xdg-open", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)

    def api_quit(self, data):
        self.server.jobs.cancel_build()
        self.server.stop()

    def log_path(self, data):
        if data.get("kind") not in ("build", "game"):
            raise core.LauncherError("bad_request")
        return core.latest_log(data["kind"])
