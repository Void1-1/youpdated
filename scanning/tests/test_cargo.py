"""The cargo scanner.

`path-install.*` are what cargo 1.99 wrote for `cargo install --path` (the path renamed). Installs from crates.io are
the same records with crates.io's index as the source, in its git (`registry+`) and sparse (`sparse+`) spellings.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from youpdated.importers import Found
from youpdated_scanning.cargo import CargoScanner, install_root, parse_package_id

FIXTURES = Path(__file__).parent / "fixtures" / "cargo"
RIPGREP = "ripgrep 14.1.1 (registry+https://github.com/rust-lang/crates.io-index)"
BAT = "bat 0.25.0 (sparse+https://index.crates.io/)"
GIT = "zola 0.20.0 (git+https://github.com/getzola/zola#4a1e2b3c)"
OTHER = "internal 1.0.0 (sparse+https://cargo.example.com/index/)"


@pytest.fixture
def root(tmp_path):
    """An install root with the path install and crates.io installs beside it"""
    doc = json.loads((FIXTURES / "path-install.crates2.json").read_text(encoding="utf-8"))
    (record,) = doc["installs"].values()
    for package_id in (RIPGREP, BAT, GIT, OTHER):
        doc["installs"][package_id] = {**record, "bins": [package_id.split()[0]]}
    (tmp_path / ".crates2.json").write_text(json.dumps(doc), encoding="utf-8")
    return tmp_path


def test_crates_io_installs(root):
    finds = list(CargoScanner(root).scan())
    assert [(item.source, item.entry, item.version) for item in finds] == [
        ("crates", "ripgrep", "14.1.1"), ("crates", "bat", "0.25.0"),
    ]


def test_the_old_record_when_theres_no_new_one(tmp_path):
    shutil.copyfile(FIXTURES / "path-install.crates.toml", tmp_path / ".crates.toml")
    assert CargoScanner(tmp_path).available()
    assert list(CargoScanner(tmp_path).scan()) == []
    with (tmp_path / ".crates.toml").open("a", encoding="utf-8") as file:
        file.write(f'"{RIPGREP}" = ["rg"]\n')
    assert [item.entry for item in CargoScanner(tmp_path).scan()] == ["ripgrep"]


def test_an_empty_record_is_nothing_installed(tmp_path):
    # what cargo leaves after the last `cargo uninstall`
    (tmp_path / ".crates2.json").write_text("", encoding="utf-8")
    assert CargoScanner(tmp_path).available()
    assert list(CargoScanner(tmp_path).scan()) == []


def test_nothing_installed_isnt_available(tmp_path):
    assert not CargoScanner(tmp_path).available()


def test_install_root_order(monkeypatch, tmp_path):
    monkeypatch.delenv("CARGO_INSTALL_ROOT", raising=False)
    monkeypatch.delenv("CARGO_HOME", raising=False)
    assert install_root() == Path.home() / ".cargo"
    monkeypatch.setenv("CARGO_HOME", str(tmp_path / "home"))
    assert install_root() == tmp_path / "home"
    monkeypatch.setenv("CARGO_INSTALL_ROOT", str(tmp_path / "root"))
    assert install_root() == tmp_path / "root"


def test_parse_package_id():
    assert parse_package_id(RIPGREP) == ("ripgrep", "14.1.1")
    assert parse_package_id(GIT) is None
    assert parse_package_id(OTHER) is None
    assert parse_package_id("not an id") is None


def test_every_find_is_one_the_crates_source_reads(root):
    found = Found()
    for item in CargoScanner(root).scan():
        found.add(item.source, item.entry)
    assert found.entries == {"crates": ["ripgrep", "bat"]} and not found.skipped
