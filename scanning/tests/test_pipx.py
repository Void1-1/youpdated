"""The pipx scanner, against `pipx list --json` captured from a real install (home folder renamed)"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from youpdated.importers import Found
from youpdated_scanning import ScanError
from youpdated_scanning.pipx import PipxScanner, from_pypi, parse_list

FIXTURES = Path(__file__).parent / "fixtures" / "pipx"


def listing(**venvs: dict) -> str:
    """The fixture with ``venvs`` added, each a copy of its one venv with ``main_package`` fields changed"""
    doc = json.loads((FIXTURES / "list.json").read_text(encoding="utf-8"))
    template = doc["venvs"]["youpdated"]
    for name, fields in venvs.items():
        venv = copy.deepcopy(template)
        venv["metadata"]["main_package"].update(fields)
        doc["venvs"][name] = venv
    return json.dumps(doc)


class Pipx(PipxScanner):
    def __init__(self, text: str) -> None:
        self.text, self.calls = text, []

    def pipx(self, *args: str) -> str:
        self.calls.append(args)
        return self.text


def test_youpdated_itself_is_left_out():
    scanner = Pipx((FIXTURES / "list.json").read_text(encoding="utf-8"))
    assert list(scanner.scan()) == []
    assert scanner.calls == [("list", "--json")]


def test_apps_from_pypi():
    text = listing(
        black={"package": "black", "package_or_url": "black==24.10.0", "package_version": "24.10.0"},
        httpie={"package": "httpie", "package_or_url": "httpie[socks]", "package_version": "3.2.4"},
        # injected or a suffix, it's still youpdated
        scanning={"package": "youpdated_scanning", "package_or_url": "youpdated-scanning"},
        # the same package under a suffix
        black2={"package": "black", "package_or_url": "black", "suffix": "2", "package_version": "23.1.0"},
    )
    finds = list(Pipx(text).scan())
    assert [(item.source, item.entry, item.version) for item in finds] == [
        ("pypi", "black", "24.10.0"), ("pypi", "httpie", "3.2.4"),
    ]


def test_apps_not_from_pypi_are_passed_over():
    text = listing(
        git={"package": "tool", "package_or_url": "git+https://github.com/someone/tool.git"},
        direct={"package": "other", "package_or_url": "other @ https://example.com/other-1.0.tar.gz"},
        path={"package": "local", "package_or_url": "/Users/someone/src/local"},
        relative={"package": "here", "package_or_url": "./here"},
        wheel={"package": "built", "package_or_url": "built-1.0-py3-none-any.whl"},
        index={"package": "private", "package_or_url": "private", "pip_args": ["--index-url", "https://pkgs.example.com"]},
        short={"package": "private2", "package_or_url": "private2", "pip_args": ["-i", "https://pkgs.example.com"]},
        joined={"package": "private3", "package_or_url": "private3", "pip_args": ["--index-url=https://pkgs.example.com"]},
        attached={"package": "private4", "package_or_url": "private4", "pip_args": ["-ihttps://pkgs.example.com"]},
    )
    assert list(Pipx(text).scan()) == []


def test_an_extra_index_still_installs_from_pypi():
    assert from_pypi("tool", ["--extra-index-url", "https://pkgs.example.com"])
    assert from_pypi("tool>=1.0; python_version >= '3.11'", [])


def test_every_find_is_one_the_pypi_source_reads():
    text = listing(black={"package": "black", "package_or_url": "black"}, ruff={"package": "ruff", "package_or_url": "ruff"})
    found = Found()
    for item in Pipx(text).scan():
        found.add(item.source, item.entry)
    assert found.entries == {"pypi": ["black", "ruff"]} and not found.skipped


def test_output_that_isnt_json_is_a_scan_error():
    with pytest.raises(ScanError, match="other than JSON"):
        parse_list("pipx: command not found")


def test_odd_venvs_are_passed_over():
    assert parse_list(json.dumps({"venvs": {"a": None, "b": {"metadata": {}}, "c": {"metadata": {"main_package": {}}}}})) == []
    assert parse_list("[]") == []
