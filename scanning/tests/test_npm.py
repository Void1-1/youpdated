"""The npm scanner, against a global node_modules laid out as npm leaves it"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from youpdated.importers import Found
from youpdated_scanning import base
from youpdated_scanning.npm import NpmScanner


def package(root: Path, name: str, version: str = "1.0.0") -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "package.json").write_text(json.dumps({"name": name, "version": version}), encoding="utf-8")
    return folder


class Npm(NpmScanner):
    def __init__(self, root: Path) -> None:
        self.root, self.calls = root, []

    def npm(self, *args: str) -> str:
        self.calls.append(args)
        return f"{self.root}\n"


@pytest.fixture
def root(tmp_path):
    """What a Node.js 24 install with `npm install -g pm2 @angular/cli` has"""
    root = tmp_path / "lib" / "node_modules"
    package(root, "corepack", "0.36.0")
    package(root, "npm", "11.21.1")
    package(root, "pm2", "6.0.14")
    package(root, "@angular/cli", "21.0.1")
    (root / ".bin").mkdir()
    return root


def test_global_packages_less_what_comes_with_node(root):
    scanner = Npm(root)
    finds = list(scanner.scan())
    assert [(item.source, item.entry, item.version) for item in finds] == [
        ("npm", "@angular/cli", "21.0.1"), ("npm", "pm2", "6.0.14"),
    ]
    assert finds[1].where == (root / "pm2").resolve()
    assert scanner.calls == [("root", "-g")]


def test_a_linked_package_is_passed_over(root, tmp_path):
    work = package(tmp_path / "src", "mine")
    try:
        (root / "mine").symlink_to(work, target_is_directory=True)
    except OSError:
        pytest.skip("can't make symlinks here")
    assert "mine" not in [item.entry for item in Npm(root).scan()]


def test_broken_or_missing_package_json_is_passed_over(root):
    (root / "broken").mkdir()
    (root / "broken" / "package.json").write_text("{", encoding="utf-8")
    (root / "empty").mkdir()
    (root / "list").mkdir()
    (root / "list" / "package.json").write_text("[]", encoding="utf-8")
    assert [item.entry for item in Npm(root).scan()] == ["@angular/cli", "pm2"]


def test_no_global_folder_is_nothing(tmp_path):
    assert list(Npm(tmp_path / "nope").scan()) == []


def test_every_find_is_one_the_npm_source_reads(root):
    found = Found()
    for item in Npm(root).scan():
        found.add(item.source, item.entry)
    assert found.entries == {"npm": ["@angular/cli", "pm2"]} and not found.skipped


def test_npm_runs_without_checking_for_a_newer_npm(monkeypatch, root):
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0, stdout=f"{root}\n", stderr="")

    monkeypatch.setattr(base.shutil, "which", lambda name: "/usr/local/bin/npm")
    monkeypatch.setattr(base.subprocess, "run", run)
    assert NpmScanner().npm("root", "-g").strip() == str(root)
    (_, kwargs), = calls
    assert kwargs["env"]["NPM_CONFIG_UPDATE_NOTIFIER"] == "false"
    assert kwargs["env"]["NPM_CONFIG_OFFLINE"] == "true"
