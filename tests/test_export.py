"""`export FORMAT`: the watched targets as a file `import` reads"""

from __future__ import annotations

from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from youpdated import crypto
from youpdated.cli import main
from youpdated.config import load_config
from youpdated import exporters
from youpdated.sources.git import GitSource
from youpdated.sources.youtube import CHANNEL_CACHE
from youpdated.state import State

NASA = "UCLA_DiR1FfKNvjuUpBHmylQ"
OTHER = "UCsXVk37bltHxD1rDPwtNM8Q"
PASSPHRASE = "correct horse battery staple"

CONFIG = f"""\
about:
  version: 1
sources:
  feed:
    - https://blog.rust-lang.org/feed.xml
  sparkle:
    - https://www.iterm2.com/appcasts/final_modern.xml
  steam:
    - 440
    - {{appid: 620, watch: builds}}
  itch:
    - https://hempuli.itch.io/baba-is-you
    - {{url: "https://user.itch.io/builds-only", watch: releases}}
  youtube:
    - "{NASA}"
    - "@NASA"
    - "@Unchecked"
    - {{channel: "{OTHER}", include: [videos, live]}}
    - https://www.youtube.com/playlist?list=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf
  git:
    - neovim/neovim
    - {{repo: python/cpython, watch: [releases, tags]}}
    - {{repo: o/r, watch: commits, branch: main}}
    - https://gitlab.com/gitlab-org/cli
  npm:
    - express
    - {{package: typescript, tag: beta}}
  pypi:
    - Django
    - requests
  homebrew:
    - wget
    - cask:firefox
    - python@3.12
"""


@pytest.fixture
def setup(tmp_path) -> tuple[Path, Path]:
    config, state = tmp_path / "youpdated.yaml", tmp_path / "state.sqlite3"
    config.write_text(CONFIG, encoding="utf-8")
    with State(state) as history:
        history.cache_set("app", "label:steam:440", "Team Fortress 2")
        history.cache_set(CHANNEL_CACHE, "@NASA", NASA)
    return config, state


def export(setup, *extra: str) -> tuple[ET.Element, str]:
    config, state = setup
    return _run(["export", "opml", "-c", str(config), "--state", str(state), *extra])


def _run(argv: list[str]) -> tuple[ET.Element, str]:
    out, err = _run_text(argv)
    return ET.fromstring(out), err


def _run_text(argv: list[str]) -> tuple[str, str]:
    """stdout and stderr"""
    import io
    import sys

    out, err = io.StringIO(), io.StringIO()
    real = sys.stdout, sys.stderr
    sys.stdout, sys.stderr = out, err
    try:
        assert main(argv) == 0
    finally:
        sys.stdout, sys.stderr = real
    return out.getvalue(), err.getvalue()


def export_text(setup, kind: str, *extra: str) -> tuple[str, str]:
    config, state = setup
    return _run_text(["export", kind, "-c", str(config), "--state", str(state), *extra])


def body(opml: ET.Element) -> ET.Element:
    found = opml.find("body")
    assert found is not None
    return found


def feeds(opml: ET.Element) -> dict[str | None, list[tuple[str | None, str | None]]]:
    return {
        folder.get("text"): [(o.get("text"), o.get("xmlUrl")) for o in folder]
        for folder in body(opml)
    }


def test_each_target_is_the_feeds_its_source_reads(setup):
    opml, _ = export(setup)
    assert opml.get("version") == "2.0"
    feed = "https://www.youtube.com/feeds/videos.xml"
    assert feeds(opml) == {
        "feed": [("https://blog.rust-lang.org/feed.xml", "https://blog.rust-lang.org/feed.xml")],
        "sparkle": [
            ("https://www.iterm2.com/appcasts/final_modern.xml", "https://www.iterm2.com/appcasts/final_modern.xml")
        ],
        "steam": [("Team Fortress 2", "https://store.steampowered.com/feeds/news/app/440/")],
        "itch": [("baba is you", "https://hempuli.itch.io/baba-is-you/devlog.rss")],
        "youtube": [
            (NASA, f"{feed}?channel_id={NASA}"),
            (f"{OTHER} (videos)", f"{feed}?playlist_id=UULF{OTHER[2:]}"),
            (f"{OTHER} (live)", f"{feed}?playlist_id=UULV{OTHER[2:]}"),
            ("playlist:PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf",
             f"{feed}?playlist_id=PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf"),
        ],
        "git": [
            ("github.com/neovim/neovim", "https://github.com/neovim/neovim/releases.atom"),
            ("github.com/python/cpython", "https://github.com/python/cpython/releases.atom"),
            ("github.com/python/cpython (tags)", "https://github.com/python/cpython/tags.atom"),
            ("github.com/o/r (commits)", "https://github.com/o/r/commits/main.atom"),
        ],
    }


def test_what_has_no_feed_is_listed_on_stderr(setup):
    _, said = export(setup)
    said = " ".join(said.split())
    assert "Exported 12 feeds." in said
    assert "git (1), homebrew (3), itch (1), npm (2), pypi (2)" in said
    assert "youtube @Unchecked" in said and "after a `youpdated check`" in said


def test_source_picks_what_is_exported(setup):
    opml, said = export(setup, "-s", "steam", "-s", "feed")
    assert list(feeds(opml)) == ["feed", "steam"]
    assert "Exported 2 feeds." in said


def test_an_empty_config_exports_an_empty_body(tmp_path):
    config = tmp_path / "youpdated.yaml"
    config.write_text("about:\n  version: 1\nsources: {}\n", encoding="utf-8")
    opml, said = _run(["export", "OPML", "-c", str(config), "--state", str(tmp_path / "state.sqlite3")])
    assert list(body(opml)) == []
    assert "Exported 0 feeds." in said


def test_an_export_imports_back_as_the_same_targets(setup, tmp_path):
    out = tmp_path / "export.opml"
    opml, _ = export(setup)
    out.write_text(ET.tostring(opml, encoding="unicode"), encoding="utf-8")
    fresh = tmp_path / "fresh.yaml"
    fresh.write_text("about:\n  version: 1\nsources: {}\n", encoding="utf-8")
    assert main(["import", "-c", str(fresh), str(out)]) == 0

    def keys(path: Path) -> set[tuple[str, str]]:
        from youpdated.runner import build_targets

        return {(t.source, t.key) for t in build_targets(load_config(path))[0]}

    exported = {k for k in keys(setup[0]) if k[0] not in ("npm", "pypi", "homebrew")} - {
        ("git", "gitlab.com/gitlab-org/cli"),
        ("steam", "620"),  # watches only builds, which have no feed
        ("itch", "user/builds-only"), ("youtube", "@Unchecked"),
        ("youtube", "@NASA"),
        ("youtube", OTHER),
    } | {
        ("youtube", f"playlist:UULF{OTHER[2:]}"), ("youtube", f"playlist:UULV{OTHER[2:]}"),
    }
    assert keys(fresh) == exported


def test_git_entries_import_with_the_kinds_they_export():
    targets = GitSource().targets([{"repo": "python/cpython", "watch": ["releases", "tags"]}])
    found = exporters.feeds_of(targets[0], {})
    assert found == [
        ("", "https://github.com/python/cpython/releases.atom"),
        ("tags", "https://github.com/python/cpython/tags.atom"),
    ]


@pytest.mark.skipif(not crypto.available(), reason="cryptography is not installed")
def test_an_encrypted_setup_warns_that_the_export_is_not(setup, monkeypatch):
    config, state = setup
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["encrypt", "-c", str(config), "--state", str(state)]) == 0
    assert crypto.is_encrypted_file(config)
    opml, said = export(setup)
    assert feeds(opml)["steam"] == [("Team Fortress 2", "https://store.steampowered.com/feeds/news/app/440/")]
    assert "the export is not" in said


def test_a_plain_setup_has_no_warning(setup):
    _, said = export(setup)
    assert "Warning" not in said


def test_a_brewfile_lists_formulae_then_casks(setup):
    text, said = export_text(setup, "Brewfile")
    assert text == 'brew "wget"\nbrew "python@3.12"\ncask "firefox"\n'
    assert "Exported 3 formulae and casks." in said
    assert "A Brewfile holds only homebrew: left out 19 targets of other sources." in said


def test_requirements_list_each_pypi_package_by_its_normalized_name(setup):
    text, said = export_text(setup, "requirements.txt")
    assert text == "django\nrequests\n"
    assert "Exported 2 packages." in said


def test_a_package_json_lists_npm_packages_as_dependencies(setup):
    import json

    text, _ = export_text(setup, "package.json")
    assert json.loads(text) == {"dependencies": {"express": "*", "typescript": "beta"}}


def test_a_source_the_format_cant_hold_is_named_when_picked(setup):
    text, said = export_text(setup, "Brewfile", "-s", "npm", "-s", "homebrew")
    assert text.count("\n") == 3
    assert "Left out, which a Brewfile can't hold: npm (2)" in said


@pytest.mark.parametrize(
    "kind, name, source",
    [("Brewfile", "Brewfile", "homebrew"), ("requirements.txt", "requirements.txt", "pypi"),
     ("package.json", "package.json", "npm")],
)
def test_a_dependency_file_imports_back_as_the_same_targets(setup, tmp_path, kind, name, source):
    from youpdated.runner import build_targets

    text, _ = export_text(setup, kind)
    out = tmp_path / "out" / name
    out.parent.mkdir()
    out.write_text(text, encoding="utf-8")
    fresh = tmp_path / "fresh.yaml"
    fresh.write_text("about:\n  version: 1\nsources: {}\n", encoding="utf-8")
    assert main(["import", "-c", str(fresh), str(out)]) == 0

    def keys(path: Path) -> set[str]:
        return {t.key for t in build_targets(load_config(path))[0] if t.source == source}

    assert keys(fresh) == keys(setup[0])


def test_an_empty_dependency_file_is_still_valid(tmp_path):
    import json

    config = tmp_path / "youpdated.yaml"
    config.write_text("about:\n  version: 1\nsources: {}\n", encoding="utf-8")
    text, said = _run_text(["export", "package.json", "-c", str(config),
                            "--state", str(tmp_path / "state.sqlite3")])
    assert json.loads(text) == {"dependencies": {}}
    assert "Exported 0 packages." in said


@pytest.mark.parametrize("kind", ["brewfile", "BREWFILE", "Brewfile"])
def test_a_format_is_named_in_any_case(setup, kind):
    text, _ = export_text(setup, kind)
    assert text.startswith('brew "wget"')


def test_a_format_must_be_named(setup, capsys):
    config, state = setup
    with pytest.raises(SystemExit):
        main(["export", "-c", str(config), "--state", str(state)])
    assert "FORMAT" in capsys.readouterr().err


def test_an_unknown_format_names_the_ones_there_are(setup, capsys):
    config, state = setup
    with pytest.raises(SystemExit):
        main(["export", "csv", "-c", str(config), "--state", str(state)])
    assert "`csv` is not a format; expected one of OPML, Brewfile" in capsys.readouterr().err
