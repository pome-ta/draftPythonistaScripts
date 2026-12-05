#!/usr/bin/env python3
"""Run this Pygame launcher once online to install the editable Mario example."""

import ctypes
import hashlib
import http.client
import os
from pathlib import Path, PurePosixPath
import runpy
import stat
import sys
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile


PROJECT = "mario_level_1"
ENTRY = "mario_level_1.py"
ASSET = "mario-level-1-v1.zip"
URL = f"https://pythonide.xin/assets/samples/pygame/{ASSET}"
DOWNLOAD_BYTES = 7_631_300
DOWNLOAD_SHA256 = "6a1526b62a95e8f2f84342a29ae2bf71cc01e472e05afca2746ccda3231c63dd"
MESSAGES = {
    "download": ("下载中…", "Downloading…"),
    "unavailable": ("下载失败", "Download failed"),
    "transfer": (
        "下载失败，请检查网络连接和本地存储空间",
        "Download failed. Check your network connection and available storage.",
    ),
    "integrity": ("校验失败", "Validation failed"),
    "conflict": ("目标位置已存在同名文件夹", "A folder with the same name already exists at the destination"),
}


class InstallError(Exception):
    pass


def text(message):
    key, fallback = MESSAGES[message]
    try:
        from objc_util import ObjCClass
    except ImportError:
        return fallback
    bundle = ObjCClass("NSBundle").mainBundle()
    return str(bundle.localizedStringForKey_value_table_(key, fallback, None))


def local_entry(project):
    if not os.path.lexists(project):
        return None
    entry = project / ENTRY
    if (project.is_symlink() or entry.is_symlink() or not entry.is_file()
            or not (project / "data/main.py").is_file()):
        raise InstallError("conflict")
    return entry


def download(archive_path):
    request = Request(URL, headers={"User-Agent": "PythonIDE-PygameSample/1"})
    digest = hashlib.sha256()
    received = 0
    next_update = 25
    try:
        with urlopen(request, timeout=20) as response, archive_path.open("xb") as stream:
            if not response.geturl().startswith("https://"):
                raise InstallError("integrity")
            while block := response.read(64 * 1024):
                received += len(block)
                if received > DOWNLOAD_BYTES:
                    raise InstallError("integrity")
                digest.update(block)
                stream.write(block)
                progress = received * 100 // DOWNLOAD_BYTES
                if progress >= next_update:
                    print(f"{progress}%", flush=True)
                    next_update = 25 * (progress // 25 + 1)
    except HTTPError as error:
        if error.fp is not None:
            error.close()
        raise InstallError("unavailable" if error.code in (404, 410) else "transfer") from None
    except (URLError, TimeoutError, ConnectionError, http.client.HTTPException):
        raise InstallError("transfer") from None

    if received != DOWNLOAD_BYTES or digest.hexdigest() != DOWNLOAD_SHA256:
        raise InstallError("integrity")


def unpack(archive_path, staging):
    with ZipFile(archive_path) as archive:
        members = archive.infolist()
        if len(members) > 128 or sum(item.file_size for item in members) > 16 * 1024 * 1024:
            raise InstallError("integrity")
        seen = set()
        for item in members:
            name = PurePosixPath(item.filename)
            identity = name.as_posix().casefold()
            if (not name.parts or name.parts[0] != PROJECT or ".." in name.parts
                    or name.as_posix() != item.filename.rstrip("/") or "\\" in item.filename
                    or stat.S_ISLNK(item.external_attr >> 16) or identity in seen):
                raise InstallError("integrity")
            seen.add(identity)
        archive.extractall(staging)

    project = staging / PROJECT
    if not all((project / path).is_file() for path in (
        ENTRY, "data/main.py", "resources/graphics/title_screen.png", "resources/music/main_theme.ogg",
    )):
        raise InstallError("integrity")
    return project


def publish(staged, destination):
    # The same Darwin exclusive rename used by the iPad VSCode launcher.
    rename = ctypes.CDLL(None, use_errno=True).renamex_np
    rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    if rename(os.fsencode(staged), os.fsencode(destination), 4) != 0:  # RENAME_EXCL
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(destination))


def ensure_project(workspace):
    destination = workspace / PROJECT
    entry = local_entry(destination)
    if entry is not None:
        return entry

    print(text("download"), flush=True)
    with TemporaryDirectory(prefix=".pygame-mario-", dir=workspace) as temporary:
        staging = Path(temporary)
        archive = staging / ASSET
        download(archive)
        project = unpack(archive, staging)
        try:
            publish(project, destination)
        except FileExistsError:
            entry = local_entry(destination)
            if entry is None:
                raise InstallError("conflict") from None
            return entry
    return destination / ENTRY


def launch(entry):
    cwd = Path.cwd()
    previous_path = list(sys.path)
    try:
        # The example loads resources at import time.
        os.chdir(entry.parent)
        sys.path.insert(0, str(entry.parent))
        runpy.run_path(str(entry), run_name="__main__")
    finally:
        sys.path[:] = previous_path
        os.chdir(cwd)


def main():
    try:
        entry = ensure_project(Path(__file__).resolve().parent)
    except (InstallError, BadZipFile, OSError) as error:
        message = error.args[0] if isinstance(error, InstallError) else (
            "integrity" if isinstance(error, BadZipFile) else "transfer"
        )
        print(text(message), file=sys.stderr, flush=True)
        raise SystemExit(1) from None
    launch(entry)


if __name__ == "__main__":
    main()
