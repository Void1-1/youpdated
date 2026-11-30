"""Python tools installed with ``uv tool install``

``uv tool list`` gives each tool's package and version, one ``name v1.2.3`` line each, followed by commands

``UV_OFFLINE`` keeps uv from the network, and Youpdated itself is ignored
"""

from __future__ import annotations

import re
import shutil
import tomllib
from pathlib import Path
from typing import ClassVar, Iterable

from .base import Installed, run
from .pipx import SELF, normalize

ENV = {"UV_OFFLINE": "1", "UV_NO_PROGRESS": "1", "UV_PYTHON_DOWNLOADS": "never", "NO_COLOR": "1"}
TIMEOUT = 60
_TOOL_RE = re.compile(r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*) v(?P<version>\S+)")
NOT_PYPI = ("git", "url", "path", "directory", "editable", "index")


def parse_list(text: str) -> list[tuple[str, str]]:
    """``uv tool list`` output as (package, version)"""
    tools = []
    for line in text.splitlines():
        match = _TOOL_RE.match(line.strip())
        if match:
            tools.append((match["name"], match["version"]))
    return tools


def from_pypi(receipt: Path, package: str) -> bool:
    """``package``'s requirement in ``receipt`` is from PyPI. A receipt that can't be read is PyPI"""
    try:
        doc = tomllib.loads(receipt.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    requirements = doc.get("tool", {}).get("requirements")
    for requirement in requirements if isinstance(requirements, list) else ():
        if isinstance(requirement, dict) and normalize(str(requirement.get("name", ""))) == normalize(package):
            return not any(key in requirement for key in NOT_PYPI)
    return True


class UvScanner:
    name: ClassVar[str] = "uv"
    summary: ClassVar[str] = "Python tools installed with uv"
    sources: ClassVar[tuple[str, ...]] = ("pypi",)

    def available(self) -> bool:
        return shutil.which("uv") is not None

    def uv(self, *args: str) -> str:
        return run("uv", *args, timeout=TIMEOUT, env=ENV)

    def scan(self) -> Iterable[Installed]:
        tools = parse_list(self.uv("tool", "list"))
        if not tools:
            return
        root = Path(self.uv("tool", "dir").strip())
        for package, version in tools:
            # each tool's folder is its normalized name
            if normalize(package) in SELF or not from_pypi(root / normalize(package) / "uv-receipt.toml", package):
                continue
            yield Installed("pypi", package, package, version)
