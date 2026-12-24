"""Updates of the server, with a stand-in for GitHub. Run: python3 -m unittest test_updates"""

import asyncio
import http.server
import io
import json
import logging
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest import mock

import server
import store
import updates

HOST = pathlib.Path(__file__).resolve().parent
logging.disable(logging.CRITICAL)
CRASH_LATER = b"import os\nif os.environ.get('OEPL_PROGRAM') != 'trial':\n    raise SystemExit('broken')\n"


def archive(version="9.1.0", change=None, without=(), extra=None):
    """The project's archive as GitHub makes it, with changed files."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        files = {p.relative_to(HOST).as_posix(): p.read_bytes() for p in [*HOST.glob("*.py"), *HOST.glob("www/*")] if p.is_file()}
        files |= {"VERSION": version.encode()} | (change or {})
        for name, body in files.items():
            if name not in without:
                z.writestr("project-1/host/" + name, body)
        z.writestr("project-1/README.md", "not wanted")
        for name, body in (extra or {}).items():
            z.writestr(name, body)
    return out.getvalue()


class GitHub(http.server.BaseHTTPRequestHandler):
    release, body, status = {}, b"", 200

    def do_GET(self):
        body = json.dumps(self.release).encode() if self.path == "/latest" else GitHub.body
        self.send_response(GitHub.status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class UpdateTest(unittest.TestCase):
    def setUp(self):
        self.github = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GitHub)
        threading.Thread(target=self.github.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d/" % self.github.server_port
        GitHub.release, GitHub.body, GitHub.status = {"tag_name": "v9.1.0", "body": "- Better"}, archive(), 200
        for name, value in (("API", self.url + "latest"), ("ARCHIVE", self.url + "zip/")):
            patch = mock.patch.object(updates, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.data = pathlib.Path(self.folder.name)
        (self.data / "tags.json").write_text("{}")
        self.updates = updates.Updates(self.data)
        self.process = None

    def tearDown(self):
        if self.process:
            self.process.kill()
            self.process.wait()
            self.log.close()
        self.github.shutdown()
        self.github.server_close()
        self.folder.cleanup()

    def refused(self, text):
        self.updates.check()
        with self.assertRaisesRegex(ValueError, text):
            self.updates.install("9.1.0", False)
        self.assertEqual(self.updates.versions.state, {})
        self.assertEqual(list((self.data / "updates").glob("*")), [])
        self.assertFalse(self.updates.busy.locked())

    def test_check(self):
        info = self.updates.check()
        self.assertEqual(info["latest"], {"version": "9.1.0", "tag": "v9.1.0", "notes": "- Better", "newer": True})
        for tag, newer in ((f"v{self.updates.running}", False), ("v0.0.1", False)):
            GitHub.release = {"tag_name": tag, "body": None}
            self.assertEqual(self.updates.check()["latest"]["newer"], newer)
            with self.assertRaises(ValueError):
                self.updates.install(self.updates.latest["version"], False)
        for tag in ("nightly", "../9.1.0", ""):
            GitHub.release = {"tag_name": tag}
            self.assertRaises(ValueError, self.updates.check)
        GitHub.status = 404
        with self.assertRaisesRegex(ValueError, "private"):
            self.updates.check()

    def test_bad_downloads(self):
        good = GitHub.body
        for body, text in ((good[:len(good) // 2], "damaged"), (b"<html>", "damaged"), (archive("9.2.0"), "another version"),
                           (archive(without=("server.py",)), "lacks server.py"), (archive(change={"store.py": b"def x(:"}), "store.py has an error")):
            GitHub.body = body
            self.refused(text)

    def test_version_that_does_not_start(self):
        GitHub.body = archive(change={"store.py": b"import a_module_nobody_has\n"})
        self.refused("a_module_nobody_has")

    def test_only_own_files_are_unpacked(self):
        out = self.data / "out" / "in"
        out.mkdir(parents=True)
        updates.unpack(archive(extra={"p/host/../../evil.py": "", "p/host/www/../../evil.py": "", "/host/evil.py": "", "p/host/sub/evil.py": "",
                                      "p/host/test_x.py": ""}), out)
        names = {p.relative_to(self.data / "out").as_posix() for p in (self.data / "out").rglob("*") if p.is_file()}
        self.assertFalse([n for n in names if "evil" in n or "test_" in n or "README" in n])
        self.assertIn("in/www/modern.html", names)

    def test_radio_decides(self):
        """An updated version that does not reach the radio is undone, and one that does is kept."""
        for connected in (False, True):
            versions = updates.Versions(self.data)
            for name in ("9.0.0", "9.1.0"):
                (versions.folder / name).mkdir(parents=True, exist_ok=True)
                (versions.folder / name / "server.py").write_text("")
            versions.set(current="9.1.0", previous="", confirmed=False, radio=True, tries=1)

            async def go():
                with mock.patch.dict(os.environ, {updates.ENV: "9.1.0"}), mock.patch.multiple(server, SETTLE_S=0.1, CONFIRM_S=0.5):
                    kept = store.Store(self.data)
                    s = server.Server(kept, mock.Mock(state={"connected": connected}))
                    await asyncio.wait_for(s.prove_update(), 5)
                    kept.history.close()
                    return s
            s = asyncio.run(go())
            self.assertEqual((s.stop.is_set(), s.updates.versions.current), (not connected, "9.1.0" if connected else ""))
            self.assertEqual((versions.folder / "9.0.0").exists(), not connected)  # older ones are cleared

    # --- the whole way, with the program itself --------------------------------------------------

    def serve(self):
        """Runs the server as systemd does: started again whenever it ends."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        code = (f"import sys; sys.path.insert(0, {str(HOST)!r}); import updates; updates.API = {self.url + 'latest'!r}; "
                f"updates.ARCHIVE = {self.url + 'zip/'!r}; import server; server.main()")
        args = ["--no-radio", "--channel", "203", "--data", str(self.data), "--listen", "127.0.0.1", "--web-port", str(self.port)]
        self.log = open(self.data / "log.txt", "wb")
        loop = (f"import os, subprocess, sys, time\nwhile True:\n    subprocess.run({[sys.executable, '-B', '-c', code, *args]!r})\n    time.sleep(0.2)\n")
        self.process = subprocess.Popen([sys.executable, "-c", loop], stdout=self.log, stderr=self.log, start_new_session=True)
        self.addCleanup(self.end)

    def end(self):
        try:
            os.killpg(self.process.pid, 9)
        except (OSError, AttributeError):
            pass

    def ask(self, path, **form):
        data = "&".join(f"{k}={v}" for k, v in form.items()).encode() if form or path.startswith("update_") else None
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/{path}", data=data, timeout=40) as reply:
            return reply.read().decode()

    def until(self, condition, seconds=25):
        end = time.monotonic() + seconds
        while True:
            try:
                info = json.loads(self.ask("updates"))
                if condition(info):
                    return info
            except OSError:
                info = "no answer"
            self.assertLess(time.monotonic(), end, info)
            time.sleep(0.1)

    @unittest.skipIf(os.name == "nt", "needs exec as on Linux")
    def test_update_and_back(self):
        self.serve()
        old = self.until(lambda i: True)["version"]
        self.ask("update_check")
        self.ask("update_install", version="9.1.0")
        info = self.until(lambda i: i["version"] == "9.1.0")
        self.assertTrue(info["unproven"])
        info = self.until(lambda i: not i["unproven"])
        self.assertEqual((info["note"], info["previous"]), ("Updated to version 9.1.0.", old))
        self.assertTrue((self.data / "updates" / "backup" / "tags.json").exists())
        self.ask("reboot", x=1)
        time.sleep(1)
        self.until(lambda i: i["version"] == "9.1.0")  # stays after a restart
        self.ask("update_undo")
        info = self.until(lambda i: i["version"] == old)
        self.assertEqual((info["undone"], info["previous"]), ("9.1.0", ""))
        self.end()

    @unittest.skipIf(os.name == "nt", "needs exec as on Linux")
    def test_version_that_ends_after_the_trial(self):
        GitHub.body = archive(change={"store.py": CRASH_LATER + (HOST / "store.py").read_bytes().replace(b"from __future__ import annotations", b"")})
        self.serve()
        old = self.until(lambda i: True)["version"]
        self.ask("update_check")
        self.ask("update_install", version="9.1.0")
        info = self.until(lambda i: i["undone"] == "9.1.0")
        self.assertEqual((info["version"], info["note"]), (old, "Version 9.1.0 was undone: it did not keep running."))
        self.end()


if __name__ == "__main__":
    unittest.main()
