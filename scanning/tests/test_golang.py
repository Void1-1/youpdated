"""The go scanner, against build info cut from real Go programs.

`hello-v1.2.3.bin` is from a one-file module built with Go 1.27 at a `v1.2.3` tag, which stamps the version as
`go install module@v1.2.3` does. `gh-devel.bin` is from Homebrew's `gh`, built from a checkout. Each is the build info
header and its two strings, with 64 bytes of the binary before it and 16 after.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from youpdated.importers import Found
from youpdated_scanning import golang
from youpdated_scanning.golang import GoScanner, build_info, gobin, main_module

FIXTURES = Path(__file__).parent / "fixtures" / "golang"


def program(directory: Path, name: str, fixture: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    # junk before it, as a binary has its code first
    path.write_bytes(b"\x7fELF" + b"\x00" * 4000 + (FIXTURES / fixture).read_bytes())
    return path


def test_build_info_as_go_version_m_prints_it():
    info = build_info((FIXTURES / "hello-v1.2.3.bin").read_bytes())
    assert info is not None
    version, modinfo = info
    assert version == "go1.27.3"
    assert modinfo.startswith("path\texample.com/hello\nmod\texample.com/hello\tv1.2.3\t\n")
    assert main_module(modinfo) == ("example.com/hello", "v1.2.3")


def test_a_checkout_build_is_devel():
    info = build_info((FIXTURES / "gh-devel.bin").read_bytes())
    assert info is not None
    version, modinfo = info
    assert version == "go1.27.4"
    assert main_module(modinfo) == ("github.com/cli/cli/v2", "(devel)")
    # all of it, as `go version -m` printed it: 153 dependencies, then the build settings
    assert modinfo.count("\ndep\t") == 153
    assert modinfo.splitlines()[-1] == "build\tGOARM64=v8.0"


def test_installed_programs_less_checkout_builds(tmp_path):
    program(tmp_path, "hello", "hello-v1.2.3.bin")
    program(tmp_path, "gh", "gh-devel.bin")
    (tmp_path / "notes.txt").write_text("not a program", encoding="utf-8")
    (tmp_path / "empty").touch()
    (tmp_path / "folder").mkdir()
    (item,) = GoScanner(tmp_path).scan()
    assert (item.source, item.entry, item.name, item.version) == ("go", "example.com/hello", "hello", "v1.2.3")
    assert item.where == (tmp_path / "hello").resolve()


def test_one_module_with_several_programs_is_one_find(tmp_path):
    program(tmp_path, "hello", "hello-v1.2.3.bin")
    program(tmp_path, "hello2", "hello-v1.2.3.bin")
    assert [item.entry for item in GoScanner(tmp_path).scan()] == ["example.com/hello"]


def test_a_cut_off_header_is_passed_over():
    data = (FIXTURES / "hello-v1.2.3.bin").read_bytes()
    at = data.find(golang.MAGIC)
    assert build_info(data[: at + 20]) is None
    # the pointer format of Go before 1.18
    old = bytearray(data)
    old[at + len(golang.MAGIC) + 1] = 0
    assert build_info(bytes(old)) is None


def test_gobin_order(monkeypatch, tmp_path):
    for key in ("GOBIN", "GOPATH"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("GOENV", str(tmp_path / "env"))
    assert gobin() == Path.home() / "go" / "bin"
    (tmp_path / "env").write_text(f"GOPATH={tmp_path / 'file-path'}\n", encoding="utf-8")
    assert gobin() == tmp_path / "file-path" / "bin"
    monkeypatch.setenv("GOPATH", f"{tmp_path / 'a'}{golang.os.pathsep}{tmp_path / 'b'}")
    assert gobin() == tmp_path / "a" / "bin"
    (tmp_path / "env").write_text(f"GOBIN={tmp_path / 'file-bin'}\n", encoding="utf-8")
    assert gobin() == tmp_path / "file-bin"
    monkeypatch.setenv("GOBIN", str(tmp_path / "bin"))
    assert gobin() == tmp_path / "bin"
    monkeypatch.setenv("GOENV", "off")
    monkeypatch.delenv("GOBIN")
    assert gobin() == tmp_path / "a" / "bin"


def test_go_is_never_run(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: pytest.fail(f"ran {args}"))
    program(tmp_path, "hello", "hello-v1.2.3.bin")
    assert len(list(GoScanner(tmp_path).scan())) == 1


def test_every_find_is_one_the_go_source_reads(tmp_path):
    program(tmp_path, "hello", "hello-v1.2.3.bin")
    found = Found()
    for item in GoScanner(tmp_path).scan():
        found.add(item.source, item.entry)
    assert found.entries == {"go": ["example.com/hello"]} and not found.skipped
