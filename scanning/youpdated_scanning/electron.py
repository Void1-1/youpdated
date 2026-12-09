"""Electron apps updated from GitHub releases

Apps built with electron-builder have ``app-update.yml``, what its updater (electron-updater) reads:
- macOS: ``Contents/Resources/app-update.yml`` in each app the apps scanner reads, not Setapp's (see macapps)
- Windows: ``resources\\app-update.yml`` in each folder of ``%LOCALAPPDATA%\\Programs`` (a per-user install) and the
  Program Files folders
- Linux: ``resources/app-update.yml`` in each folder of ``/opt``, where its .deb and .rpm packages install

``provider: github`` names the repo (``owner``, ``repo``, and ``host`` for GitHub Enterprise), and its releases are the
app's. ``private: true`` needs a token so it's skipped. Other providers (generic, GitLab by project number, S3) aren't a source Youpdated has.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Any, ClassVar, Iterable, Iterator, Sequence

import yaml

from .base import Installed
from .macapps import _text, app_dirs, bundles, read_plist

GITHUB = "github.com"
_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_HOST_RE = re.compile(r"^[A-Za-z0-9.-]+(?::\d+)?$")


def read_update_config(path: Path) -> dict[str, Any] | None:
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, yaml.YAMLError):
        return None
    return loaded if isinstance(loaded, dict) else None


def github_repo(config: dict[str, Any]) -> str | None:
    """``host/owner/repo`` of a public ``provider: github`` config"""
    if config.get("provider") != "github" or config.get("private") is True:
        return None
    owner, repo = config.get("owner"), config.get("repo")
    host = config.get("host") or GITHUB
    if not all(isinstance(value, str) and _SEGMENT_RE.match(value) for value in (owner, repo)):
        return None
    if not isinstance(host, str) or not _HOST_RE.match(host):
        return None
    host = host.lower()
    # the API's host, for github.com's
    if host == f"api.{GITHUB}":
        host = GITHUB
    return f"{host}/{owner}/{repo}"


def program_dirs() -> list[Path]:
    """Folders apps install into, on this OS"""
    if sys.platform == "win32":
        candidates = [
            Path(os.environ["LOCALAPPDATA"]) / "Programs" if os.environ.get("LOCALAPPDATA") else None,
            *(Path(os.environ[name]) if os.environ.get(name) else None for name in ("PROGRAMFILES", "PROGRAMFILES(X86)")),
        ]
    else:
        candidates = [Path("/opt")]
    found: list[Path] = []
    for path in candidates:
        if path is not None and path.is_dir() and path not in found:
            found.append(path)
    return found


def _children(directory: Path) -> list[Path]:
    try:
        return sorted(child for child in directory.iterdir() if child.is_dir())
    except OSError:
        return []


class ElectronScanner:
    name: ClassVar[str] = "electron"
    summary: ClassVar[str] = "Electron apps updated from GitHub releases"
    sources: ClassVar[tuple[str, ...]] = ("git",)

    def __init__(self, dirs: Sequence[Path] | None = None, platform: str | None = None) -> None:
        self.dirs, self.platform = dirs, platform

    def available(self) -> bool:
        if self.dirs is not None:
            return bool(self.dirs)
        return bool(app_dirs() if (self.platform or sys.platform) == "darwin" else program_dirs())

    def scan(self) -> Iterable[Installed]:
        seen: set[str] = set()
        for item in self._finds():
            key = str(item.entry).lower()
            if key not in seen:
                seen.add(key)
                yield item

    def _finds(self) -> Iterator[Installed]:
        mac = (self.platform or sys.platform) == "darwin"
        for directory in self.dirs if self.dirs is not None else (app_dirs() if mac else program_dirs()):
            if mac:
                for app in bundles(directory):
                    found = self.read_mac(app)
                    if found:
                        yield found
            else:
                for folder in _children(directory):
                    found = self.read_folder(folder)
                    if found:
                        yield found

    def read_mac(self, app: Path) -> Installed | None:
        config = read_update_config(app / "Contents" / "Resources" / "app-update.yml")
        repo = github_repo(config) if config else None
        if repo is None:
            return None
        info = read_plist(app / "Contents" / "Info.plist") or {}
        name = _text(info, "CFBundleDisplayName", "CFBundleName") or app.stem
        version = _text(info, "CFBundleShortVersionString", "CFBundleVersion")
        return Installed("git", repo, name, version, app.resolve())

    def read_folder(self, folder: Path) -> Installed | None:
        config = read_update_config(folder / "resources" / "app-update.yml")
        repo = github_repo(config) if config else None
        return Installed("git", repo, folder.name, None, folder.resolve()) if repo else None
