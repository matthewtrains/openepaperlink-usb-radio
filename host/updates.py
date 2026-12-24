"""Updates of this server from its releases on GitHub, started from the settings page.

A new version goes into DATA/updates/VERSION, next to the installed program and never over it. It is tried out on a
copy of the data first. When it then does not keep running, or loses the radio, the server goes back by itself.
"""

from __future__ import annotations

import io
import json
import logging
import os
import pathlib
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

REPO = "matthewtrains/openepaperlink-usb-radio"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
ARCHIVE = f"https://codeload.github.com/{REPO}/zip/refs/tags/"
HERE = pathlib.Path(__file__).resolve().parent
MAX_ARCHIVE = 100 * 1024 * 1024
MAX_FILES = 40 * 1024 * 1024
NEEDED = ("VERSION", "server.py", "updates.py", "www/index.html", "www/modern.html")
STARTS = 3  # a new version gets this many starts to prove itself
ENV = "OEPL_PROGRAM"  # set in a program that was started by the installed one
log = logging.getLogger("updates")


def number(version: str) -> tuple[int, ...]:
    match = re.fullmatch(r"v?(\d{1,6})\.(\d{1,6})\.(\d{1,6})", version.strip())
    if not match:
        raise ValueError("this is not a version number")
    return tuple(int(part) for part in match.groups())


def version_of(folder: pathlib.Path) -> str:
    return ".".join(map(str, number((folder / "VERSION").read_text("utf-8"))))


class Versions:
    """Which version is to run, kept in DATA/updates/state.json. "" stands for the installed program."""

    def __init__(self, data: str | pathlib.Path):
        self.data = pathlib.Path(data).resolve()
        self.folder = self.data / "updates"
        try:
            self.state = json.loads((self.folder / "state.json").read_text("utf-8"))
        except (OSError, ValueError):
            self.state = {}

    def set(self, **values) -> None:
        state = self.state | values
        self.folder.mkdir(exist_ok=True)
        temporary = self.folder / "state.tmp"
        temporary.write_text(json.dumps(state), "utf-8")
        os.replace(temporary, self.folder / "state.json")
        self.state = state

    @property
    def current(self) -> str:
        return self.state.get("current", "")

    def usable(self, name: str) -> bool:
        return bool(name) and (self.folder / name / "server.py").is_file()

    def go_back(self, why: str) -> None:
        log.error("going back from version %s: %s", self.current, why)
        self.set(undone=self.current, current=self.state.get("previous", ""), previous="", confirmed=True,
                 note=f"Version {self.current} was undone: {why}.")


def start_newest(data: str) -> None:
    """Called first by the installed program: continues as the updated one, if there is one."""
    if ENV in os.environ:
        return
    try:
        versions = Versions(data)
        if versions.current and not versions.state.get("confirmed"):
            tries = versions.state.get("tries", 0)
            if tries >= STARTS:
                versions.go_back("it did not keep running")
            else:
                versions.set(tries=tries + 1)
        name = versions.current
        if not versions.usable(name) or number(name) <= number(version_of(HERE)):
            return  # the installed one is newer after another run of install.sh
        program = versions.folder / name / "server.py"
        log.info("continuing as version %s", name)
        os.execve(sys.executable, [sys.executable, "-B", str(program), *sys.argv[1:]], os.environ | {ENV: name})
    except (OSError, ValueError) as err:
        log.error("cannot start the updated version: %s", err)


def fetch(url: str, limit: int) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "oepl-usb-server", "Accept": "*/*"})
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            body = reply.read(limit + 1)
            length = reply.headers.get("Content-Length")
    except urllib.error.HTTPError as err:
        if err.code == 404:
            raise ValueError("no release was found. The project has none yet, or it is private") from err
        if err.code in (403, 429):
            raise ValueError("GitHub allows no more checks for now. Try again in an hour") from err
        raise ValueError(f"GitHub answered with error {err.code}") from err
    except OSError as err:
        raise ValueError("GitHub could not be reached") from err
    if len(body) > limit or length and int(length) != len(body):
        raise ValueError("the download is not complete")
    return body


def unpack(archive: bytes, folder: pathlib.Path) -> None:
    """Takes only the server's own files from GitHub's archive of the project."""
    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            if z.testzip():
                raise ValueError("the download is damaged")
            total = 0
            for info in z.infolist():
                match = re.fullmatch(r"[^/]+/host/((?:www/(?:[\w-]+/)*)?[\w-][\w.-]*)", info.filename)
                if not match or match[1].startswith("test_"):
                    continue
                total += info.file_size
                if total > MAX_FILES:
                    raise ValueError("the download is too large")
                target = folder / match[1]
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(z.read(info))
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as err:
        raise ValueError("the download is damaged") from err


def check_files(folder: pathlib.Path, version: str) -> None:
    missing = [name for name in NEEDED if not (folder / name).is_file()]
    if missing:
        raise ValueError(f"the new version lacks {', '.join(missing)}")
    if version_of(folder) != version:
        raise ValueError("the files are from another version than the release")
    for path in folder.glob("*.py"):
        try:
            compile(path.read_bytes(), path.name, "exec")
        except SyntaxError as err:
            raise ValueError(f"{path.name} has an error") from err


def try_out(folder: pathlib.Path, data: pathlib.Path, seconds: float = 25) -> None:
    """Runs the new version for a moment, without the radio and on a copy of the data."""
    with tempfile.TemporaryDirectory() as copy:
        shutil.copytree(data, copy, dirs_exist_ok=True, ignore=shutil.ignore_patterns("updates", "history.db*"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with tempfile.TemporaryFile() as output:
            process = subprocess.Popen(
                [sys.executable, "-B", str(folder / "server.py"), "--no-radio", "--channel", "203", "--data", copy,
                 "--listen", "127.0.0.1", "--web-port", str(port)],
                env=os.environ | {ENV: "trial"}, stdin=subprocess.DEVNULL, stdout=output, stderr=output)
            try:
                end = time.monotonic() + seconds
                while True:
                    try:
                        for page in ("", "sysinfo", "get_db", "updates"):
                            with urllib.request.urlopen(f"http://127.0.0.1:{port}/{page}", timeout=5) as reply:
                                reply.read()
                        return
                    except OSError as err:
                        if process.poll() is None and time.monotonic() < end:
                            time.sleep(0.2)
                            continue
                        output.seek(0)
                        lines = output.read()[-3000:].decode("utf-8", "replace").strip().splitlines()
                        log.error("trial of the new version failed: %s", "\n".join(lines) or err)
                        reason = lines[-1][:200] if lines and process.poll() is not None else "it does not answer"
                        raise ValueError(f"the new version does not work here ({reason})") from err
            finally:
                process.kill()
                process.wait()


class Updates:
    """What the settings page can do. Everything here blocks, so it is called in a thread."""

    def __init__(self, data: str | pathlib.Path):
        self.versions = Versions(data)
        self.running = version_of(HERE)
        self.name = os.environ.get(ENV, "")
        self.latest: dict | None = None
        self.busy = threading.Lock()

    @property
    def unproven(self) -> bool:
        return bool(self.name) and self.name == self.versions.current and not self.versions.state.get("confirmed")

    def info(self) -> dict:
        state = self.versions.state
        back = self.name and self.name == self.versions.current and not self.unproven
        return {"version": self.running, "latest": self.latest, "busy": self.busy.locked(), "unproven": self.unproven,
                "note": state.get("note", ""), "undone": state.get("undone", ""), "previous": self._previous() if back else ""}

    def _previous(self) -> str:
        name = self.versions.state.get("previous", "")
        return name if self.versions.usable(name) else self.versions.state.get("installed", "")

    def check(self) -> dict:
        release = json.loads(fetch(API, 2 * 1024 * 1024))
        tag = str(release.get("tag_name", ""))
        version = ".".join(map(str, number(tag)))
        self.latest = {"version": version, "tag": tag, "notes": str(release.get("body") or "")[:5000],
                       "newer": number(version) > number(self.running)}
        return self.info()

    def install(self, version: str, radio_online: bool) -> None:
        if not self.busy.acquire(blocking=False):
            raise ValueError("an update is already running")
        try:
            if not self.latest or self.latest["version"] != version or not self.latest["newer"]:
                raise ValueError("check for updates first")
            if self.unproven:
                raise ValueError("the last update is still being checked. Try again in two minutes")
            folder = self.versions.folder
            folder.mkdir(exist_ok=True)
            log.info("updating to version %s", version)
            with tempfile.TemporaryDirectory(dir=folder, prefix="new-") as new:
                program = pathlib.Path(new) / "program"
                program.mkdir()
                unpack(fetch(ARCHIVE + self.latest["tag"], MAX_ARCHIVE), program)
                check_files(program, version)
                try_out(program, self.versions.data)
                self._back_up()
                if (folder / version).exists():
                    shutil.rmtree(folder / version)  # from an update that was undone
                os.replace(program, folder / version)
            previous = self.name if self.name == self.versions.current else ""
            self.versions.set(current=version, previous=previous, installed=self.running, confirmed=False, tries=0,
                              radio=radio_online, note="")
        finally:
            self.busy.release()

    def _back_up(self) -> None:
        backup = self.versions.folder / "backup"
        backup.mkdir(exist_ok=True)
        for name in ("tags.json", "config.json"):
            if (self.versions.data / name).exists():
                shutil.copy2(self.versions.data / name, backup / name)

    def confirm(self) -> None:
        """The new version runs well."""
        self.versions.set(confirmed=True, note=f"Updated to version {self.running}.")
        keep = {self.versions.current, self.versions.state.get("previous", "")}
        for old in self.versions.folder.iterdir():
            if re.fullmatch(r"\d+\.\d+\.\d+", old.name) and old.name not in keep:
                shutil.rmtree(old, ignore_errors=True)

    def undo(self, why: str = "you chose to go back") -> None:
        if self.name != self.versions.current or not self.name:
            raise ValueError("there is no version to go back to")
        self.versions.go_back(why)
