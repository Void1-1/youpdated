"""The dotnet scanner.

`none.json` is `dotnet tool list -g --format json` from a real SDK (10.0.403) with no tools. The listing with tools is
written in the same shape, with each tool's `packageId`, `version`, and `commands`.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from youpdated.importers import Found
from youpdated_scanning import ScanError, base, dotnet
from youpdated_scanning.dotnet import DotnetScanner, parse_list

FIXTURES = Path(__file__).parent / "fixtures" / "dotnet"
TOOLS = json.dumps({"version": 1, "data": [
    {"packageId": "dotnet-ef", "version": "10.0.0", "commands": ["dotnet-ef"]},
    {"packageId": "csharpier", "version": "1.2.1", "commands": ["csharpier"]},
]})


def test_no_tools():
    assert parse_list((FIXTURES / "none.json").read_text(encoding="utf-8")) == []


def test_tools_by_package_id():
    class Dotnet(DotnetScanner):
        def dotnet(self, *args):
            assert args == ("tool", "list", "-g", "--format", "json")
            return TOOLS

    finds = list(Dotnet().scan())
    assert [(item.source, item.entry, item.version) for item in finds] == [
        ("nuget", "dotnet-ef", "10.0.0"), ("nuget", "csharpier", "1.2.1"),
    ]
    found = Found()
    for item in finds:
        found.add(item.source, item.entry)
    assert found.entries == {"nuget": ["dotnet-ef", "csharpier"]}


def test_an_old_sdks_table_is_a_scan_error():
    with pytest.raises(ScanError, match="other than JSON"):
        parse_list("Package Id      Version      Commands\n-------------------------------------\n")


def test_only_with_a_tools_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(dotnet.shutil, "which", lambda name: "/usr/local/bin/dotnet")
    monkeypatch.setenv("DOTNET_CLI_HOME", str(tmp_path))
    assert not DotnetScanner().available()
    (tmp_path / ".dotnet" / "tools").mkdir(parents=True)
    assert DotnetScanner().available()


def test_dotnet_runs_without_telemetry_or_update_checks(monkeypatch):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, stdout=TOOLS, stderr="")

    monkeypatch.setattr(base.shutil, "which", lambda name: "/usr/local/bin/dotnet")
    monkeypatch.setattr(base.subprocess, "run", run)
    DotnetScanner().dotnet("tool", "list")
    (_, kwargs), = calls
    env = SimpleNamespace(**{key.lower(): value for key, value in kwargs["env"].items() if key.startswith("DOTNET_")})
    assert env.dotnet_cli_telemetry_optout == "1"
    assert env.dotnet_cli_workload_update_notify_disable == "1"
    assert env.dotnet_skip_first_time_experience == "1"
