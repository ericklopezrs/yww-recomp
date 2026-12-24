#!/usr/bin/env python3
# SPDX-License-Identifier: MPL-2.0
"""yww-recomp launcher (alpha): opens a local page in your browser to build and play."""
import sys

if sys.version_info < (3, 11):
    sys.exit("Se necesita Python 3.11 o posterior. / Python 3.11 or later is required.")

import argparse
import fcntl
import threading
import webbrowser

from launcher import core, server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true", help="only print the address")
    args = parser.parse_args()

    core.log_dir().mkdir(parents=True, exist_ok=True)
    lock = (core.log_dir().parent / "launcher.lock").open("w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("El launcher ya está abierto. / The launcher is already running.")

    launcher = server.Launcher()
    print("yww-recomp launcher (ALPHA)\n"
          f"  {launcher.url}\n"
          "Deja esta terminal abierta. / Keep this terminal open. (Ctrl+C: salir / quit)", flush=True)
    threading.Thread(target=launcher.watch_idle, daemon=True).start()
    if not args.no_browser:
        threading.Thread(target=webbrowser.open, args=(launcher.url,), daemon=True).start()
    try:
        launcher.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        launcher.jobs.cancel_build()
        launcher.server_close()


if __name__ == "__main__":
    main()
