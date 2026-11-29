""".NET tools installed with ``dotnet tool install -g``

``dotnet tool list -g --format json`` gives each tool's NuGet package id and version
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import ClassVar, Iterable

from .base import Installed, ScanError, run

ENV = {
    "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
    "DOTNET_NOLOGO": "1",
    "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
    "DOTNET_GENERATE_ASPNET_CERTIFICATE": "false",
    "DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE": "1",
    "DOTNET_CLI_UI_LANGUAGE": "en",
}
TIMEOUT = 60


def tools_dir() -> Path:
    """Where global tools go: ``.dotnet/tools`` in ``$DOTNET_CLI_HOME``, else the home folder"""
    return Path(os.environ.get("DOTNET_CLI_HOME") or Path.home()) / ".dotnet" / "tools"


def parse_list(text: str) -> list[tuple[str, str | None]]:
    """(package id, version) from ``dotnet tool list --format json``"""
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise ScanError(f"`dotnet tool list -g --format json` gave something other than JSON: {exc}") from None
    tools = doc.get("data") if isinstance(doc, dict) else None
    found = []
    for tool in tools if isinstance(tools, list) else ():
        package, version = (tool.get("packageId"), tool.get("version")) if isinstance(tool, dict) else (None, None)
        if isinstance(package, str) and package:
            found.append((package, version if isinstance(version, str) and version else None))
    return found


class DotnetScanner:
    name: ClassVar[str] = "dotnet"
    summary: ClassVar[str] = ".NET tools installed globally"
    sources: ClassVar[tuple[str, ...]] = ("nuget",)

    def available(self) -> bool:
        return shutil.which("dotnet") is not None and tools_dir().is_dir()

    def dotnet(self, *args: str) -> str:
        return run("dotnet", *args, timeout=TIMEOUT, env=ENV)

    def scan(self) -> Iterable[Installed]:
        for package, version in parse_list(self.dotnet("tool", "list", "-g", "--format", "json")):
            yield Installed("nuget", package, package, version)
