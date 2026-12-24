# SPDX-License-Identifier: MPL-2.0
"""Launcher tests with synthetic folders and a stand-in yww.py. No game, no real saves.

Run from the repository root: python3 -m unittest discover -s tests -v
"""
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import yww  # noqa: E402
from launcher import core, server  # noqa: E402

AWKWARD = "Mis juegos [prueba] ñandú 'x' $(y)"
RPX = b"not a real executable, only test bytes"

FAKE_YWW = """
import json, os, subprocess, sys, time
from pathlib import Path
here = Path(__file__).parent
mode = (here / "mode").read_text() if (here / "mode").exists() else ""
if sys.argv[1] == "build":
    print("Matched the supported executable.")
    print("Runtime abc")
    print("-- Configuring")
    print("[1/2] Building", flush=True)
    if mode == "slow":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        (here / "child").write_text(str(child.pid))
        time.sleep(60)
    if mode == "fail":
        sys.exit("boom")
    target = here / "work/jp-v32/cmake/wwhd"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("fake")
    print("[2/2] Linking")
else:
    save = Path(sys.argv[sys.argv.index("--save") + 1])
    (here / "seen.json").write_text(json.dumps({"argv": sys.argv[1:], "scale": os.environ["WWHD_RES_SCALE"]}))
    print("fake game output")
    (save / "user" / "slot").write_text("written during the session")
    sys.exit(int(mode or 0))
"""


def tree(folder):
    return {str(p.relative_to(folder)): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in sorted(Path(folder).rglob("*")) if p.is_file()}


def wait_for(condition, seconds=15):
    end = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > end:
            raise AssertionError("timed out")
        time.sleep(0.02)


class Sandbox(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name).resolve() / AWKWARD
        self.home = self.tmp / "home"
        self.home.mkdir(parents=True)
        work = self.tmp / "work"
        for patch in (
                mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / "cfg"),
                                             "XDG_STATE_HOME": str(self.home / "state"),
                                             "XDG_DATA_HOME": str(self.home / "data")}),
                mock.patch.object(yww, "RPX_SHA256", hashlib.sha256(RPX).hexdigest()),
                mock.patch.object(yww, "WORK", work),
                mock.patch.object(yww, "RUNTIME", work / "runtime")):
            patch.start()
            self.addCleanup(patch.stop)

    def game(self, name="Juego [base]", rpx=RPX, title=core.SUPPORTED_TITLE, content=True):
        folder = self.tmp / name
        (folder / "code").mkdir(parents=True)
        (folder / "meta").mkdir()
        if content:
            (folder / "content").mkdir()
        if rpx is not None:
            (folder / "code" / "pj023.rpx").write_bytes(rpx)
        (folder / "meta" / "meta.xml").write_text(
            f'<menu><title_id type="hexBinary" length="8">{title}</title_id>'
            '<title_version type="unsignedInt" length="4">32</title_version></menu>')
        return folder

    def save(self, name="Partida [1] á"):
        folder = self.tmp / name
        (folder / "user").mkdir(parents=True)
        (folder / "common").mkdir()
        (folder / "user" / "slot").write_text("original")
        return folder

    def code(self, function, *args):
        with self.assertRaises(core.LauncherError) as caught:
            function(*args)
        return caught.exception.code


class GameFolder(Sandbox):
    def test_supported_game(self):
        folder = self.game()
        self.assertEqual(core.check_game(folder), folder)

    def test_wrong_choices(self):
        base = self.game()
        other = b"something else"
        cases = {
            "game_missing": self.tmp / "no existe",
            "game_inside": base / "code",
            "game_parent": self.tmp,
            "game_update": self.game("[Update]", other, "0005000E10184D00"),
            "game_dlc": self.game("dlc", None, "0005000C10184D00"),
            "game_other_title": self.game("otra", other, "0005000010184E00"),
            "game_wrong_hash": self.game("dañado", other),
            "game_no_content": self.game("sin content", content=False),
        }
        for expected, folder in cases.items():
            with self.subTest(expected):
                self.assertEqual(self.code(core.check_game, folder), expected)
        image = self.tmp / "disco.wux"
        image.write_bytes(b"x")
        self.assertEqual(self.code(core.check_game, image), "game_image")

    def test_typed_paths(self):
        self.assertEqual(core.user_path(f"'{self.tmp}'\n"), self.tmp)
        self.assertEqual(core.user_path("~/x y"), self.home / "x y")
        self.assertEqual(self.code(core.user_path, "relativa/x"), "path_relative")


class Saves(Sandbox):
    def test_unsuitable_save_folders(self):
        game = self.game()
        save = self.save("contenedor/save")
        self.assertEqual(self.code(core.check_save_folder, Path("/")), "save_too_broad")
        self.assertEqual(self.code(core.check_save_folder, self.home), "save_too_broad")
        self.assertEqual(self.code(core.check_save_folder, game / "content", game), "save_in_game")
        self.assertEqual(self.code(core.check_save_folder, core.backup_dir() / "x"), "save_holds_backups")
        self.assertEqual(self.code(core.check_save_folder, save.parent), "save_one_level_up")
        core.check_save_folder(save, game)

    def test_backup_copies_and_leaves_the_save_alone(self):
        save = self.save()
        before = tree(save)
        backup = core.backup_save(save)
        self.assertEqual(tree(save), before)
        self.assertEqual((backup / "save/user/slot").read_text(), "original")

    def test_nothing_to_copy(self):
        self.assertIsNone(core.backup_save(self.tmp / "todavía no"))
        (self.tmp / "vacía/user").mkdir(parents=True)
        self.assertIsNone(core.backup_save(self.tmp / "vacía"))

    def test_rotation_only_removes_own_copies(self):
        save, other = self.save(), self.save("otra partida")
        root = core.backup_dir()
        root.mkdir(parents=True)
        manual = root / "20000101-000000"  # looks like ours, has no marker
        manual.mkdir()
        (manual / "mine").write_text("keep")
        (root / "notas.txt").write_text("keep")
        (root / "20000101-000001").symlink_to(save)
        of_other = core.backup_save(other)
        made = [core.backup_save(save) for _ in range(core.KEEP_BACKUPS + 3)]
        self.assertEqual(core.own_backups(os.path.realpath(save)), made[3:])
        self.assertTrue(of_other.is_dir())
        self.assertEqual((manual / "mine").read_text(), "keep")
        self.assertTrue((root / "notas.txt").exists())
        self.assertTrue((save / "user/slot").exists())

    def test_failures_leave_no_partial_copy(self):
        save = self.save()
        with mock.patch("shutil.copytree", side_effect=OSError("disco lleno")):
            self.assertEqual(self.code(core.backup_save, save), "backup_error")
        self.assertEqual(list(core.backup_dir().iterdir()), [])
        (save / "enlace").symlink_to(self.home)
        self.assertEqual(self.code(core.backup_save, save), "backup_odd_file")
        (save / "enlace").unlink()
        with mock.patch.object(core, "MAX_SAVE_BYTES", 3):
            self.assertEqual(self.code(core.backup_save, save), "backup_too_big")


class Config(Sandbox):
    def test_remembered_and_tolerant(self):
        self.assertEqual(core.load_config()["save"], str(core.default_save()))
        core.save_config({"game": str(self.tmp), "save": "/x [y]", "scale": 2.0, "lang": "en"})
        self.assertEqual(core.load_config(), {"game": str(self.tmp), "save": "/x [y]", "scale": 2.0, "lang": "en"})
        core.config_file().write_text("{broken")
        self.assertEqual(core.load_config()["game"], "")


class ProjectPath(Sandbox):
    def test_build_directory_avoids_cmake_patterns(self):
        plain = Path("/x/Mis juegos ñ (1)/yww")
        self.assertEqual(yww.work_directory(plain), plain / ".build")
        moved = yww.work_directory(Path("/x/[roms]/yww"))
        self.assertEqual(moved.parent, self.home / "data/yww-recomp")
        self.assertNotRegex(moved.name, r"[\[\]*?]")


class Jobs(Sandbox):
    def setUp(self):
        super().setUp()
        self.script = self.tmp / "yww.py"
        self.script.write_text(FAKE_YWW)
        self.jobs = core.Jobs(self.script)
        self.addCleanup(self.jobs.cancel_build)

    def config(self):
        return {"game": str(self.game()), "save": str(self.save()), "scale": 1.5}

    def build(self, mode=""):
        (self.tmp / "mode").write_text(mode)
        self.jobs.start_build(self.game("compilar [x]"))

    def built(self):
        core.binary().parent.mkdir(parents=True, exist_ok=True)
        core.binary().write_text("fake")

    def test_build_progress_log_and_failure(self):
        self.build()
        wait_for(lambda: self.jobs.build["state"] != "running")
        self.assertEqual(self.jobs.build, {"state": "done", "stage": "compile", "done": 2, "total": 2})
        self.assertEqual(core.build_state(), "ready")
        self.assertIn("[2/2] Linking", core.latest_log("build").read_text())
        core.stamp_file().write_text('{"revision": "old"}')
        self.assertEqual(core.build_state(), "outdated")

    def test_build_failure(self):
        self.build("fail")
        wait_for(lambda: self.jobs.build["state"] != "running")
        self.assertEqual(self.jobs.build["state"], "failed")
        self.assertIn("boom", core.latest_log("build").read_text())

    def test_cancel_stops_the_whole_process_group(self):
        self.build("slow")
        wait_for(lambda: (self.tmp / "child").exists() and (self.tmp / "child").read_text())
        child = int((self.tmp / "child").read_text())
        self.jobs.cancel_build()
        wait_for(lambda: self.jobs.build["state"] == "cancelled")

        def gone():
            try:
                return Path(f"/proc/{child}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
            except OSError:
                return True
        wait_for(gone)

    def test_play_backs_up_first_and_logs(self):
        self.built()
        config = self.config()
        backup = self.jobs.play(config)
        wait_for(lambda: self.jobs.game["state"] == "ended")
        self.assertEqual((backup / "save/user/slot").read_text(), "original")  # before the session wrote
        seen = json.loads((self.tmp / "seen.json").read_text())
        self.assertEqual(seen, {"argv": ["run", config["game"], "--save", config["save"]], "scale": "1.5"})
        log = core.latest_log("game")
        self.assertRegex(log.name, r"^game-\d{8}-\d{6}(-\d+)?\.log$")
        self.assertIn("fake game output", log.read_text())
        self.assertIn("exit code 0", log.read_text())

    def test_no_game_without_backup_unless_confirmed(self):
        self.built()
        config = self.config()
        with mock.patch("shutil.copytree", side_effect=OSError("disco lleno")):
            self.assertEqual(self.code(self.jobs.play, config), "backup_error")
            self.assertFalse((self.tmp / "seen.json").exists())
            self.assertEqual(self.jobs.game["state"], "idle")
            (self.tmp / "mode").write_text("3")
            self.assertIsNone(self.jobs.play(config, without_backup=True))
        wait_for(lambda: self.jobs.game["state"] == "ended")
        self.assertEqual(self.jobs.game["code"], 3)
        self.assertIn("backup skipped", core.latest_log("game").read_text())

    def test_play_needs_a_build(self):
        self.assertEqual(self.code(self.jobs.play, self.config()), "not_built")

    def test_foreign_runtime_is_renamed_not_deleted(self):
        yww.RUNTIME.mkdir(parents=True)
        (yww.RUNTIME / "file").write_text("keep")
        self.assertEqual(core.runtime_state(), "dirty")
        moved = core.set_runtime_aside()
        self.assertEqual((moved / "file").read_text(), "keep")
        self.assertEqual(core.runtime_state(), "ok")


class Server(Sandbox):
    def setUp(self):
        super().setUp()
        self.server = server.Launcher()
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, **changes):
        headers = {"Host": self.server.host, "X-Token": self.server.token, "Origin": self.server.origin,
                   "Content-Type": "application/json"}
        headers.update(changes)
        headers = {k: v for k, v in headers.items() if v is not None}
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=20)
        connection.putrequest(method, path, skip_host=True)
        data = body if isinstance(body, bytes) else json.dumps(body or {}).encode() if method == "POST" else b""
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.putheader("Content-Length", str(len(data)))
        connection.endheaders(data)
        response = connection.getresponse()
        text = response.read()
        connection.close()
        return response.status, text

    def test_loopback_only(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        port = self.server.server_address[1]
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.2", port), timeout=2)

    def test_requests_that_are_refused(self):
        port = self.server.server_address[1]
        for name, changes in {
                "no token": {"X-Token": None}, "wrong token": {"X-Token": "x" * 43},
                "other host": {"Host": f"evil.example:{port}"}, "localhost name": {"Host": f"localhost:{port}"},
                "no host": {"Host": None}, "other origin": {"Origin": "http://evil.example"},
                "null origin": {"Origin": "null"}}.items():
            for method, path in (("GET", "/api/status"), ("POST", "/api/quit")):
                with self.subTest(name=name, method=method):
                    self.assertEqual(self.request(method, path, **changes)[0], 403)
        self.assertEqual(self.request("POST", "/api/quit", Origin=None)[0], 403)
        self.assertEqual(self.request("GET", "/", Host="evil.example")[0], 403)
        self.assertEqual(self.request("GET", "/")[0], 200)  # still alive: no refused quit got through

    def test_every_action_needs_the_token(self):
        actions = [n[4:].replace("_", "-") for n in dir(server.Handler) if n.startswith("api_")]
        self.assertGreater(len(actions), 10)
        for action in actions:
            with self.subTest(action):
                self.assertEqual(self.request("POST", "/api/" + action, **{"X-Token": None})[0], 403)

    def test_page_and_actions(self):
        status, page = self.request("GET", "/", **{"X-Token": None, "Origin": None})
        self.assertEqual(status, 200)
        self.assertNotIn(self.server.token.encode(), page)
        self.assertNotIn(b"__NONCE__", page)
        self.assertEqual(self.request("GET", "/api/status", Origin=None)[0], 200)
        game, save = self.game(), self.save()
        reply = json.loads(self.request("POST", "/api/set-game", {"path": str(game)})[1])
        self.assertTrue(reply["game"]["ok"])
        self.request("POST", "/api/set-save", {"path": str(save)})
        reply = json.loads(self.request("POST", "/api/config")[1])
        self.assertEqual((reply["config"]["game"], reply["config"]["save"]), (str(game), str(save)))
        reply = json.loads(self.request("POST", "/api/list", {"path": str(self.tmp)})[1])
        self.assertIn(game.name, reply["folders"])
        reply = json.loads(self.request("POST", "/api/play")[1])
        self.assertEqual(reply["error"]["code"], "not_built")

    def test_bad_requests(self):
        self.assertEqual(self.request("POST", "/api/options", b"[1]")[0], 400)
        self.assertEqual(self.request("POST", "/api/options", b"x" * 70000)[0], 400)
        self.assertEqual(self.request("POST", "/api/options", {}, **{"Content-Type": "text/plain"})[0], 400)
        self.assertEqual(self.request("POST", "/api/nothing")[0], 404)
        self.assertEqual(self.request("GET", "/../core.py")[0], 404)


class Sources(unittest.TestCase):
    def test_translations_are_complete(self):
        strings = json.loads((ROOT / "launcher/strings.json").read_text(encoding="utf-8"))
        self.assertEqual(set(strings["es"]), set(strings["en"]))
        sources = "".join((ROOT / "launcher" / n).read_text() for n in ("core.py", "server.py"))
        codes = set(re.findall(r'LauncherError\("(\w+)"', sources)) - {"runtime_"}
        codes |= set(re.findall(r'"code": "(\w+)"', sources))
        codes |= {"game_image", "game_is_file", "runtime_other", "runtime_dirty"}
        page = (ROOT / "launcher/index.html").read_text()
        keys = {"error_" + c for c in codes} | set(re.findall(r'data-t="(\w+)"', page))
        keys |= set(re.findall(r'\bt\("(\w+)"[,)]', page))
        self.assertEqual(sorted(keys - set(strings["es"])), [])

    def test_no_shell(self):
        for path in [ROOT / "launcher.py", *ROOT.glob("launcher/*.py")]:
            self.assertNotRegex(path.read_text(), r"shell\s*=\s*True|os\.system|os\.popen", str(path))


if __name__ == "__main__":
    unittest.main()
