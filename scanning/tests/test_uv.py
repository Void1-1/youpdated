"""The uv scanner.

uv isn't installed where the other fixtures came from, so its output here is written in the shape `uv tool list`
prints (``name vX.Y.Z`` then ``- command`` lines) and receipts in the shape of ``uv-receipt.toml``.
"""

from __future__ import annotations

from pathlib import Path

from youpdated.importers import Found
from youpdated_scanning import uv
from youpdated_scanning.uv import UvScanner, parse_list

LISTED = """\
black v24.10.0
- black
- blackd
ruff v0.8.0
- ruff
youpdated v0.7.0b2
- youpdated
mytool v0.1.0
- mytool
"""


class Uv(UvScanner):
    def __init__(self, listed: str, root: Path) -> None:
        self.listed, self.root, self.calls = listed, root, []

    def uv(self, *args: str) -> str:
        self.calls.append(args)
        return self.listed if args == ("tool", "list") else f"{self.root}\n"


def receipt(root: Path, tool: str, requirement: str) -> None:
    (root / tool).mkdir(parents=True)
    (root / tool / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{requirement}]\nentrypoints = [{{ name = "{tool}", from = "{tool}" }}]\n',
        encoding="utf-8",
    )


def test_tools_from_pypi_and_not_youpdated(tmp_path):
    receipt(tmp_path, "black", '{ name = "black" }')
    receipt(tmp_path, "ruff", '{ name = "ruff", specifier = ">=0.8" }')
    receipt(tmp_path, "mytool", '{ name = "mytool", git = "https://github.com/someone/mytool" }')
    finds = list(Uv(LISTED, tmp_path).scan())
    assert [(item.source, item.entry, item.version) for item in finds] == [
        ("pypi", "black", "24.10.0"), ("pypi", "ruff", "0.8.0"),
    ]


def test_each_way_a_tool_isnt_from_pypi(tmp_path):
    for key in uv.NOT_PYPI:
        receipt(tmp_path / key, "ruff", f'{{ name = "ruff", {key} = "x" }}')
        assert not uv.from_pypi(tmp_path / key / "ruff" / "uv-receipt.toml", "ruff"), key


def test_a_missing_or_broken_receipt_is_taken_as_pypi(tmp_path):
    (tmp_path / "ruff").mkdir()
    (tmp_path / "ruff" / "uv-receipt.toml").write_text("not = [toml", encoding="utf-8")
    assert uv.from_pypi(tmp_path / "ruff" / "uv-receipt.toml", "ruff")
    assert uv.from_pypi(tmp_path / "nope" / "uv-receipt.toml", "nope")


def test_no_tools_doesnt_ask_for_the_folder(tmp_path):
    scanner = Uv("No tools installed\n", tmp_path)
    assert list(scanner.scan()) == []
    assert scanner.calls == [("tool", "list")]


def test_uv_stays_offline():
    assert uv.ENV["UV_OFFLINE"] == "1"
    assert uv.ENV["UV_PYTHON_DOWNLOADS"] == "never"


def test_parse_list_reads_only_tool_lines():
    assert parse_list("warning: something\nblack v24.10.0 [required: >=24]\n- black\n") == [("black", "24.10.0")]


def test_every_find_is_one_the_pypi_source_reads(tmp_path):
    found = Found()
    for item in Uv(LISTED, tmp_path).scan():
        found.add(item.source, item.entry)
    assert found.entries == {"pypi": ["black", "ruff", "mytool"]} and not found.skipped
