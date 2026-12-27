"""Keeps the coach up to date. No window code here.

Downloaded copies ask GitHub for the latest release and install it when the player says so.
A git checkout never downloads anything; it only notices when its own files change.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

VERSION = "0.14.0"  # must match the release's tag
REPO = "Mr-neiN/rocket-league-coach"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
TOP = "rocket-league-coach/"  # the folder inside the zip
LIMIT = 20_000_000  # bytes; a release is about 0.1 MB
# Only these are ever replaced, so saved tries and settings can't be.
ALLOWED = re.compile(r"[A-Za-z_]+\.(py|pyw|md|dll)|LICENSE")
PLUGIN = Path(os.environ.get("APPDATA", "")) / "bakkesmod" / "bakkesmod" / "plugins" / "FlipCoach.dll"


class UpdateError(Exception):
    """Something the player can be told."""


def is_checkout(folder):
    return (folder / ".git").exists()


def _numbers(version):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return tuple(map(int, m.groups())) if m else (0, 0, 0)


def _get(url, limit):
    request = urllib.request.Request(url, headers={"User-Agent": "rocket-league-coach"})
    with urllib.request.urlopen(request, timeout=15) as reply:
        if not reply.geturl().startswith("https://"):
            raise UpdateError("The download wasn't secure.")
        data = reply.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("The download was too big.")
    return data


def newer(get=_get):
    """{"version", "url", "sha256"} for a newer release, or None. Never raises."""
    try:
        release = json.loads(get(LATEST, 1_000_000))
        version = release["tag_name"].lstrip("v")
        if _numbers(version) <= _numbers(VERSION):
            return None
        asset = next(a for a in release["assets"] if a["name"].endswith(".zip"))
        kind, _, digest = asset["digest"].partition(":")
        if kind != "sha256" or not asset["browser_download_url"].startswith(DOWNLOADS):
            return None
        return {"version": version, "url": asset["browser_download_url"], "sha256": digest}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration, UpdateError):
        return None  # offline, or nothing usable


def works(folder):
    """Does the coach in this folder load? Runs it separately, so a broken one can't hurt this one."""
    try:
        return subprocess.run([sys.executable, "-B", str(folder / "coach.pyw"), "--check"], cwd=folder, timeout=30,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=subprocess.CREATE_NO_WINDOW).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _unpack(data, sha256):
    if hashlib.sha256(data).hexdigest() != sha256:
        raise UpdateError("The download was damaged.")
    files = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for item in z.infolist():
            name = item.filename.removeprefix(TOP)
            if item.is_dir():
                continue
            if not item.filename.startswith(TOP) or not ALLOWED.fullmatch(name) or item.file_size > LIMIT:
                raise UpdateError("The update has files that don't belong in it.")
            files[name] = z.read(item)
    if "coach.pyw" not in files:
        raise UpdateError("The update is incomplete.")
    return files


def _replace(folder, files):
    """Swaps the files in, or puts every old one back if any of them fails."""
    backup = folder / "previous"
    shutil.rmtree(backup, ignore_errors=True)
    backup.mkdir()
    done = []
    try:
        for name, content in files.items():
            old, fresh = folder / name, folder / (name + ".new")
            fresh.write_bytes(content)
            if old.exists():
                shutil.copy2(old, backup / name)
            done.append(name)
            os.replace(fresh, old)
    except OSError:
        for name in done:
            (folder / (name + ".new")).unlink(missing_ok=True)
            if (backup / name).exists():
                shutil.copy2(backup / name, folder / name)
            else:
                (folder / name).unlink(missing_ok=True)
        raise


def _update_plugin(files, plugin):
    """Only if it's installed. The game may be using it: Windows lets it be renamed, not replaced."""
    new = files.get("FlipCoach.dll")
    if not new or not plugin.is_file() or plugin.read_bytes() == new:
        return
    old = plugin.with_name(f"FlipCoach-{time.strftime('%Y%m%d-%H%M%S')}.old")
    plugin.rename(old)
    try:
        plugin.write_bytes(new)
    except OSError:
        plugin.unlink(missing_ok=True)
        old.rename(plugin)
        raise


def install(release, folder, get=_get, plugin=PLUGIN, check=works):
    """Downloads, checks and installs a release. Raises UpdateError, with nothing changed, if it can't."""
    if is_checkout(folder):
        raise UpdateError("This is a git checkout. Use git to update it.")
    try:
        files = _unpack(get(release["url"], LIMIT), release["sha256"])
        with tempfile.TemporaryDirectory() as trial:
            for name, content in files.items():
                (Path(trial) / name).write_bytes(content)
            if not check(Path(trial)):
                raise UpdateError("The new version doesn't start on this PC.")
        _replace(folder, files)
    except zipfile.BadZipFile:
        raise UpdateError("The download was damaged.") from None
    except PermissionError:
        raise UpdateError("Windows wouldn't let the coach change its own folder.") from None
    except OSError:
        raise UpdateError("The download didn't work. Check your internet connection.") from None
    try:
        _update_plugin(files, plugin)
    except OSError:
        raise UpdateError("The coach is updated, but the plugin isn't. Close Rocket League and copy "
                          "FlipCoach.dll yourself.") from None


class Changes:
    """Notices when the coach's own files have changed and then settled."""

    def __init__(self, folder):
        self.folder = folder
        self.start = self.seen = self.look()

    def look(self):
        out = {}
        for f in (*self.folder.glob("*.py"), *self.folder.glob("*.pyw")):
            if not f.name.startswith("test_"):
                try:
                    out[f.name] = f.stat().st_mtime_ns
                except OSError:
                    pass  # being replaced this very moment
        return out

    def settled(self):
        """True once files differ from the start and haven't changed since the last call."""
        now, before = self.look(), self.seen
        self.seen = now
        return now == before and now != self.start

    def forget(self):
        """Treats the files as they are as the new start, such as when they don't work yet."""
        self.start = self.seen
