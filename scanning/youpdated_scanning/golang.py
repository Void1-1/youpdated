"""Go programs installed with ``go install``

``go install module@version`` puts the program in ``GOBIN``, else the first ``GOPATH``'s ``bin``, else ``~/go/bin``.
Either can be set in the environment or in ``go env -w``'s file (``$GOENV``, else ``go/env`` in the user config folder).

Each Go program carries its build info, the text ``go version -m`` prints, behind the ``\\xff Go buildinf:`` header.
"""

from __future__ import annotations

import mmap
import os
import sys
from pathlib import Path
from typing import ClassVar, Iterable

from .base import Installed

MAGIC = b"\xff Go buildinf:"
HEADER = 32
FLAG_INLINE = 0x2
SENTINEL = 16
DEVEL = "(devel)"


def _config_dir() -> Path:
    """Go's os.UserConfigDir()"""
    home = Path.home()
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    if sys.platform == "darwin":
        return home / "Library" / "Application Support"
    return Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")


def go_env_file() -> dict[str, str]:
    """What ``go env -w`` set"""
    where = os.environ.get("GOENV")
    if where == "off":
        return {}
    path = Path(where) if where else _config_dir() / "go" / "env"
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    values = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip():
            values[key.strip()] = value.strip()
    return values


def gobin() -> Path:
    file = go_env_file()
    setting = lambda key: os.environ.get(key) or file.get(key)  # noqa: E731
    if setting("GOBIN"):
        return Path(setting("GOBIN")).expanduser()
    paths = [path for path in (setting("GOPATH") or "").split(os.pathsep) if path]
    return Path(paths[0]).expanduser() / "bin" if paths else Path.home() / "go" / "bin"


def _uvarint(data: bytes | mmap.mmap, at: int) -> tuple[int, int]:
    value = shift = 0
    while at < len(data):
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, at
        shift += 7
        if shift > 63:
            break
    raise ValueError("bad varint")


def build_info(data: bytes | mmap.mmap) -> tuple[str, str] | None:
    """(Go version, ``go version -m`` text) from a Go program's bytes"""
    at = data.find(MAGIC)
    while at != -1:
        if at + HEADER <= len(data) and data[at + len(MAGIC) + 1] & FLAG_INLINE:
            try:
                length, start = _uvarint(data, at + HEADER)
                version = bytes(data[start:start + length]).decode("utf-8", "replace")
                length, start = _uvarint(data, start + length)
                modinfo = bytes(data[start:start + length]).decode("utf-8", "replace")
            except ValueError:
                modinfo = None
            if modinfo is not None:
                if len(modinfo) >= 2 * SENTINEL + 1 and modinfo[-SENTINEL - 1] == "\n":
                    modinfo = modinfo[SENTINEL:-SENTINEL]
                return version, modinfo
        at = data.find(MAGIC, at + 1)
    return None


def main_module(modinfo: str) -> tuple[str, str] | None:
    """(module path, version) from the ``mod`` line"""
    for line in modinfo.splitlines():
        fields = line.split("\t")
        if len(fields) >= 3 and fields[0] == "mod" and fields[1]:
            return fields[1], fields[2]
    return None


def read_program(path: Path) -> tuple[str, str] | None:
    try:
        with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
            info = build_info(data)
    except (OSError, ValueError):
        # ValueError: an empty file can't be mapped
        return None
    return main_module(info[1]) if info else None


class GoScanner:
    name: ClassVar[str] = "go"
    summary: ClassVar[str] = "Go programs installed with go install"
    sources: ClassVar[tuple[str, ...]] = ("go",)

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory

    def available(self) -> bool:
        return (self.directory or gobin()).is_dir()

    def scan(self) -> Iterable[Installed]:
        seen: set[str] = set()
        directory = self.directory or gobin()
        try:
            programs = sorted(directory.iterdir())
        except OSError:
            return
        for program in programs:
            if not program.is_file():
                continue
            found = read_program(program)
            if found is None or found[1] == DEVEL or found[0] in seen:
                continue
            seen.add(found[0])
            yield Installed("go", found[0], program.stem, found[1], program.resolve())
