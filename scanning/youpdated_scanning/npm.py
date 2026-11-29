"""global npm packages (``npm install -g``)

Skipped:
- a symlink, which ``npm link`` leaves for a package being worked on
- npm and corepack, which come with Node.js
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import ClassVar, Iterable, Iterator

from .base import Installed, run

ENV = {
    "NPM_CONFIG_UPDATE_NOTIFIER": "false", "NPM_CONFIG_OFFLINE": "true",
    "NPM_CONFIG_FUND": "false", "NPM_CONFIG_AUDIT": "false",
}
TIMEOUT = 60
WITH_NODE = frozenset({"npm", "corepack"})


def packages(root: Path) -> Iterator[Path]:
    """The package folders in ``root``, a ``node_modules``"""
    for child in _children(root):
        if child.name.startswith("."):
            continue
        if child.name.startswith("@") and child.is_dir() and not child.is_symlink():
            yield from (scoped for scoped in _children(child) if not scoped.name.startswith("."))
        else:
            yield child


def _children(directory: Path) -> list[Path]:
    try:
        return sorted(directory.iterdir())
    except OSError:
        return []


def read(folder: Path) -> tuple[str, str | None] | None:
    """(name, version) of the package in ``folder``"""
    if folder.is_symlink() or not folder.is_dir():
        return None
    try:
        manifest = json.loads((folder / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None
    name, version = manifest.get("name"), manifest.get("version")
    if not isinstance(name, str) or not name or name in WITH_NODE:
        return None
    return name, version if isinstance(version, str) and version else None


class NpmScanner:
    name: ClassVar[str] = "npm"
    summary: ClassVar[str] = "global npm packages"
    sources: ClassVar[tuple[str, ...]] = ("npm",)

    def available(self) -> bool:
        return shutil.which("npm") is not None

    def npm(self, *args: str) -> str:
        return run("npm", *args, timeout=TIMEOUT, env=ENV)

    def scan(self) -> Iterable[Installed]:
        root = Path(self.npm("root", "-g").strip())
        for folder in packages(root):
            found = read(folder)
            if found is not None:
                yield Installed("npm", found[0], found[0], found[1], folder.resolve())
