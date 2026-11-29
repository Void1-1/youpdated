"""Rust programs installed with ``cargo install``

cargo records them in ``.crates2.json`` in its install root: ``$CARGO_INSTALL_ROOT``, else ``$CARGO_HOME``, else ``~/.cargo``.

The file is read instead of running ``cargo install --list``

An install root set with ``install.root`` in a cargo config file isn't followed.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path
from typing import ClassVar, Iterable

from .base import Installed

CRATES_IO = ("registry+https://github.com/rust-lang/crates.io-index", "sparse+https://index.crates.io/")
_PACKAGE_ID_RE = re.compile(r"^(?P<name>\S+) (?P<version>\S+) \((?P<source>[^)]*)\)$")


def install_root() -> Path:
    for variable in ("CARGO_INSTALL_ROOT", "CARGO_HOME"):
        if os.environ.get(variable):
            return Path(os.environ[variable]).expanduser()
    return Path.home() / ".cargo"


def package_ids(root: Path) -> list[str]:
    """The package ids cargo installed into ``root``"""
    try:
        text = (root / ".crates2.json").read_text(encoding="utf-8")
    except OSError:
        text = None
    if text is not None:
        try:
            installs = json.loads(text).get("installs") if text.strip() else {}
        except (ValueError, AttributeError):
            installs = None
        if isinstance(installs, dict):
            return list(installs)
    try:
        v1 = tomllib.loads((root / ".crates.toml").read_text(encoding="utf-8")).get("v1")
    except (OSError, ValueError):
        return []
    return list(v1) if isinstance(v1, dict) else []


def parse_package_id(package_id: str) -> tuple[str, str] | None:
    """(name, version) of a crates.io package id"""
    match = _PACKAGE_ID_RE.match(package_id)
    if match is None or match["source"] not in CRATES_IO:
        return None
    return match["name"], match["version"]


class CargoScanner:
    name: ClassVar[str] = "cargo"
    summary: ClassVar[str] = "Rust programs installed with cargo install"
    sources: ClassVar[tuple[str, ...]] = ("crates",)

    def __init__(self, root: Path | None = None) -> None:
        self.root = root

    def available(self) -> bool:
        root = self.root or install_root()
        return (root / ".crates2.json").is_file() or (root / ".crates.toml").is_file()

    def scan(self) -> Iterable[Installed]:
        for package_id in package_ids(self.root or install_root()):
            found = parse_package_id(package_id)
            if found is not None:
                yield Installed("crates", found[0], found[0], found[1])
