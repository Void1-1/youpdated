"""An entry's `installed:` version: only later releases are reported, and a first check reports them"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from youpdated.cli import main
from youpdated.config import ConfigError, load_config, parse_config, parse_installed
from youpdated.edit import set_entry_rules, set_installed
from youpdated.runner import build_targets, run
from youpdated.state import State
from youpdated.versions import VersionRules, newer_than

from .fake_source import write_items
from .test_api import Engine, make_config


def item(uid: str, **fields: Any) -> dict[str, Any]:
    return {"uid": uid, "published": f"2026-10-{int(uid.split('.')[-1]) + 1:02d}T12:00:00Z", **fields}


def write_config(tmp_path: Path, *entries: str) -> Path:
    config = tmp_path / "config.yaml"
    listed = "".join(f"    - {e}\n" for e in entries)
    config.write_text(
        f"about:\n  version: 1\nsettings:\n  privacy:\n    jitter: [0, 0]\nsources:\n  fake:\n{listed}", encoding="utf-8"
    )
    return config


def check(config: Path, tmp_path: Path, *extra: str) -> int:
    return main(["check", "-c", str(config), "--state", str(tmp_path / "state.db"), "--no-notify", *extra])


def checked_json(config: Path, tmp_path: Path, capsys) -> dict[str, Any]:
    capsys.readouterr()
    assert check(config, tmp_path, "--json") == 0
    return json.loads(capsys.readouterr().out)


def versions(report: dict[str, Any]) -> list[str]:
    return sorted(u["version"] for u in report["updates"])


# comparing


@pytest.mark.parametrize(
    "version,installed,later",
    [
        ("1.5.0", "1.4.2", True),
        ("1.4.2", "1.4.2", False),
        ("v1.4.2", "1.4.2", False),
        ("1.4.1", "1.4.2", False),
        ("1.5.0rc1", "1.4.2", True),
        ("1.4.2", "1.4.2rc1", True),
        ("1.4.2rc1", "1.4.2", False),
        ("2.0-nightly", "2.0", False),
        ("app-v1.1.0", "1.0.9", True),
        ("stable", "1.0", False),
        (None, "1.0", False),
    ],
)
def test_a_release_is_later_than_the_installed_one(version, installed, later):
    assert newer_than(version, installed) is later


def test_a_prerelease_tag_counts_without_a_prerelease_word():
    # Brave's "Beta v1.94.112" isn't PEP 440, so the source's tag is what says it's a beta
    assert newer_than("Release v1.94.112", "Beta v1.94.112")
    assert not newer_than("Beta v1.94.112", "1.94.112", prerelease=True)


# config


def test_installed_is_read_off_the_entry(fake):
    targets, errors = build_targets(parse_config(yaml.safe_load(
        "sources:\n  fake:\n    - {name: alpha, installed: '1.4.2', versions: {bump: minor}}\n    - beta\n"
    )))
    assert not errors
    alpha, beta = targets
    assert alpha.versions == VersionRules(bump="minor", installed="1.4.2")
    assert beta.versions.installed is None


@pytest.mark.parametrize("value", [1.4, True, "stable", "", ["1.0"]])
def test_an_installed_version_needs_numbers(value):
    with pytest.raises(ConfigError, match="installed"):
        parse_installed(value, "sources.fake: ")


def test_a_whole_number_is_a_version():
    assert parse_installed(10, "") == "10" and parse_installed(" v3.13.0 ", "") == "v3.13.0"


def test_a_bad_installed_version_is_reported_for_its_entry(fake):
    _, errors = build_targets(parse_config(yaml.safe_load(
        "sources:\n  fake:\n    - {name: alpha, installed: latest}\n    - beta\n"
    )))
    (error,) = errors
    assert error.source == "fake" and "`installed` must be the version you have" in error.message


# checking


def test_the_first_check_reports_what_is_after_the_installed_version(tmp_path, fake, capsys):
    config = write_config(tmp_path, "{name: alpha, installed: '1.2'}", "beta")
    write_items(fake, {
        "alpha": [item("1.1"), item("1.2"), item("1.3"), item("1.4"), item("1.5", version=None)],
        "beta": [item("2.1")],
    })
    report = checked_json(config, tmp_path, capsys)
    # 1.5 has no version: a first check reports only releases
    assert versions(report) == ["1.3", "1.4"]
    assert report["baseline"] is False
    assert report["baselined"] == [{"source": "fake", "key": "beta"}]
    assert report["counts"]["filtered"] == 0
    assert {"source": "fake", "key": "alpha", "label": "alpha", "installed": "1.2"} in report["targets"]

    write_items(fake, {"alpha": [item("1.4"), item("1.6"), item("1.7", version="1.1.9")], "beta": [item("2.1")]})
    report = checked_json(config, tmp_path, capsys)
    assert versions(report) == ["1.6"] and report["counts"]["filtered"] == 1


def test_notifications_name_the_installed_version(tmp_path, fake):
    record = tmp_path / "record.py"
    record.write_text(
        "import json, sys\n"
        "with open(sys.argv[1], 'a') as f:\n"
        "    f.write(json.dumps([sys.argv[2], json.load(sys.stdin)['installed']]) + '\\n')\n"
    )
    out = tmp_path / "calls.jsonl"
    config = tmp_path / "config.yaml"
    config.write_text(
        "about:\n  version: 1\nsettings:\n  privacy:\n    jitter: [0, 0]\n"
        f"  notify:\n    command: {json.dumps([sys.executable, str(record), str(out), '{installed} -> {version}'])}\n"
        "sources:\n  fake:\n    - {name: alpha, installed: '1.2'}\n",
        encoding="utf-8",
    )
    write_items(fake, {"alpha": [item("1.2"), item("1.3")]})

    assert main(["check", "-c", str(config), "--state", str(tmp_path / "state.db")]) == 0

    assert [json.loads(line) for line in out.read_text().splitlines()] == [["1.2 -> 1.3", "1.2"]]


def test_an_installed_target_up_to_date_is_a_silent_baseline(tmp_path, fake, capsys):
    config = write_config(tmp_path, "{name: alpha, installed: '1.2'}")
    write_items(fake, {"alpha": [item("1.1"), item("1.2")]})
    report = checked_json(config, tmp_path, capsys)
    assert report["updates"] == [] and report["baseline"] is True


def test_the_terminal_names_the_installed_version(tmp_path, fake, capsys):
    config = write_config(tmp_path, "{name: alpha, installed: '1.2'}")
    write_items(fake, {"alpha": [item("1.2"), item("1.3")]})
    capsys.readouterr()
    assert check(config, tmp_path) == 0
    out = capsys.readouterr().out
    assert "alpha  installed 1.2" in out and "1.3" in out and "first run" not in out


def test_a_target_still_shows_its_newest_release_when_installed(tmp_path, fake, capsys):
    config = write_config(tmp_path, "{name: alpha, installed: '1.3'}", "{name: beta, installed: '1.0'}")
    write_items(fake, {"alpha": [item("1.2"), item("1.3")], "beta": [item("1.1")]})
    assert check(config, tmp_path) == 0
    capsys.readouterr()
    assert main(["list", "-c", str(config), "--state", str(tmp_path / "state.db"), "--json"]) == 0
    alpha, beta = json.loads(capsys.readouterr().out)["targets"]
    assert alpha["latest"]["version"] == "1.3" and alpha["installed"] == "1.3"
    assert alpha["update_available"] is False
    assert beta["latest"]["version"] == "1.1" and beta["update_available"] is True

    assert main(["list", "-c", str(config), "--state", str(tmp_path / "state.db")]) == 0
    out = capsys.readouterr().out
    assert "1.3 installed" in out and "1.0 → 1.1" in out


def test_the_library_run_applies_it_too(tmp_path, fake):
    from youpdated.config import PrivacyConfig
    from youpdated.http import Client

    config = parse_config(yaml.safe_load("sources:\n  fake:\n    - {name: alpha, installed: '2.0'}\n"))
    write_items(fake, {"alpha": [item("1.9"), item("2.0"), item("2.1")]})
    with State(None) as state, Client(PrivacyConfig(jitter=(0.0, 0.0)), state) as client:
        result = run(config, state, client)
    assert [u.version for u in result.updates] == ["2.1"]


# config edits


CONFIG = """\
about:
  version: 1
sources:
  fake:
    - alpha   # mine
    - name: beta
      ignore: [prerelease]
"""


def test_setting_and_clearing_keeps_the_rest_of_the_entry(fake):
    edited = set_installed(CONFIG, "fake", "alpha", "1.2").text
    assert "    - name: alpha   # mine\n      installed: \"1.2\"\n" in edited
    edited = set_installed(edited, "fake", "beta", "10").text
    assert yaml.safe_load(edited)["sources"]["fake"][1] == {
        "name": "beta", "ignore": ["prerelease"], "installed": "10",
    }
    # the app's filters leave it alone
    edited = set_entry_rules(edited, "fake", "beta", {"ignore": [], "versions": {"bump": "major"}}).text
    assert yaml.safe_load(edited)["sources"]["fake"][1] == {
        "name": "beta", "installed": "10", "versions": {"bump": "major"},
    }
    edited = set_installed(edited, "fake", "beta", None).text
    assert yaml.safe_load(edited)["sources"]["fake"][1] == {"name": "beta", "versions": {"bump": "major"}}


def test_only_listed_leaves_an_entry_without_one_alone(fake):
    change = set_installed(CONFIG, "fake", "alpha", "1.2", only_listed=True)
    assert change.text == CONFIG and change.skipped == ["alpha"]
    listed = set_installed(CONFIG, "fake", "alpha", "1.2").text
    assert "installed: \"1.3\"" in set_installed(listed, "fake", "alpha", "1.3", only_listed=True).text


# `youpdated installed`


def installed(config: Path, tmp_path: Path, *words: str) -> int:
    return main(["installed", "-c", str(config), "--state", str(tmp_path / "state.db"), *words])


def test_the_command_sets_and_clears_it(tmp_path, fake, capsys):
    config = write_config(tmp_path, "alpha  # the first")
    assert installed(config, tmp_path, "fake", "alpha", "1.2") == 0
    assert "alpha under fake is installed at 1.2" in " ".join(capsys.readouterr().out.split())
    text = config.read_text(encoding="utf-8")
    assert "- name: alpha  # the first\n      installed: \"1.2\"" in text
    assert load_config(config).sources["fake"] == [{"name": "alpha", "installed": "1.2"}]

    assert installed(config, tmp_path, "fake", "alpha", "1.2") == 0
    assert "already installed at 1.2" in capsys.readouterr().out

    assert installed(config, tmp_path, "fake", "alpha", "--clear") == 0
    assert "Cleared the installed version of alpha" in capsys.readouterr().out
    assert load_config(config).sources["fake"] == [{"name": "alpha"}]


def test_the_command_says_when_a_later_release_was_seen(tmp_path, fake, capsys):
    config = write_config(tmp_path, "alpha")
    write_items(fake, {"alpha": [item("1.2"), item("1.4")]})
    assert check(config, tmp_path) == 0
    capsys.readouterr()
    assert installed(config, tmp_path, "fake:alpha", "1.2") == 0
    assert "1.4 is out" in capsys.readouterr().out
    assert installed(config, tmp_path, "fake:alpha", "1.4") == 0
    assert "Up to date with 1.4" in capsys.readouterr().out


def test_the_command_writes_nothing_with_test(tmp_path, fake, capsys):
    config = write_config(tmp_path, "alpha")
    before = config.read_text(encoding="utf-8")
    assert installed(config, tmp_path, "--test", "fake", "alpha", "1.2") == 0
    out = capsys.readouterr().out
    assert '+    - name: alpha' in out and "nothing was written" in out
    assert config.read_text(encoding="utf-8") == before


def test_the_command_refuses_what_it_cannot_do(tmp_path, fake, capsys):
    config = write_config(tmp_path, "alpha")
    before = config.read_text(encoding="utf-8")
    assert installed(config, tmp_path, "fake", "beta", "1.2") == 1
    assert "youpdated add fake beta --installed 1.2" in " ".join(capsys.readouterr().out.split())
    assert installed(config, tmp_path, "fake", "alpha", "stable") == 1
    assert "VERSION` must be the version you have" in capsys.readouterr().out
    assert installed(config, tmp_path, "fake:alpha") == 1
    assert installed(config, tmp_path, "fake", "alpha", "beta", "1.2") == 1
    assert config.read_text(encoding="utf-8") == before


# `youpdated add --installed`


def add(config: Path, tmp_path: Path, *words: str) -> int:
    return main(["add", "-c", str(config), *words])


def test_add_sets_the_installed_version(tmp_path, fake, capsys):
    config = write_config(tmp_path, "alpha")
    assert add(config, tmp_path, "fake", "beta", "--installed", "2.0") == 0
    out = capsys.readouterr().out
    assert "Added beta under fake" in out and "fake beta is installed at 2.0" in out
    assert "reported right away" in out
    assert load_config(config).sources["fake"] == ["alpha", {"name": "beta", "installed": "2.0"}]

    # something watched already gets it too
    assert add(config, tmp_path, "fake", "alpha", "--installed", "1.0") == 0
    assert load_config(config).sources["fake"][0] == {"name": "alpha", "installed": "1.0"}


def test_add_installed_takes_one_entry_and_a_real_version(tmp_path, fake, capsys):
    config = write_config(tmp_path, "alpha")
    before = config.read_text(encoding="utf-8")
    assert add(config, tmp_path, "fake", "beta", "gamma", "--installed", "2.0") == 1
    assert "version of one entry" in capsys.readouterr().out
    assert add(config, tmp_path, "fake", "beta", "--installed", "latest") == 1
    assert config.read_text(encoding="utf-8") == before


# `youpdated scan`


@pytest.fixture
def scanning(monkeypatch):
    module = SimpleNamespace(SCANNERS={"fake": None}, finds=[])

    def scan(found, only=None):
        for source, entry, version in module.finds:
            found.add(source, entry)
        return [
            SimpleNamespace(source=s, entry=e, name=None, aliases=(), version=v) for s, e, v in module.finds
        ]

    module.scan = scan
    monkeypatch.setitem(sys.modules, "youpdated_scanning", module)
    return module


def test_scan_writes_versions_and_refreshes_only_the_ones_listed(tmp_path, fake, scanning, capsys):
    config = write_config(tmp_path, "alpha", "{name: beta, installed: '1.0'}")
    scanning.finds = [("fake", "alpha", "3.0"), ("fake", "beta", "1.1"), ("fake", "gamma", "0.9"), ("fake", "delta", None)]
    assert main(["scan", "-c", str(config)]) == 0
    assert load_config(config).sources["fake"] == [
        # it didn't have one, and the user may not want one
        "alpha",
        {"name": "beta", "installed": "1.1"},
        {"name": "gamma", "installed": "0.9"},
        "delta",
    ]
    out = " ".join(capsys.readouterr().out.split())
    assert "fake beta is installed at 1.1" in out and "fake gamma is installed at 0.9" in out

    # nothing new, nothing changed: nothing written
    before = config.read_text(encoding="utf-8")
    assert main(["scan", "-c", str(config)]) == 0
    assert config.read_text(encoding="utf-8") == before


# engine


@pytest.fixture
def engine(tmp_path, fake):
    return Engine(make_config(tmp_path, entries=("alpha", "beta")), tmp_path / "state.db")


def test_installed_set_writes_the_entry(engine, fake, tmp_path):
    write_items(fake, {"alpha": [item("1.2"), item("1.4")]})
    engine("check")
    reply = engine("installed.set", source="fake", key="alpha", version="1.2")
    assert reply == {"ok": True, "installed": "1.2", "update_available": True}
    alpha, beta = engine("targets.list")["targets"]
    assert alpha["installed"] == "1.2" and alpha["update_available"] is True
    assert beta["installed"] is None and beta["update_available"] is False

    assert engine("installed.set", source="fake", key="alpha", version="1.4")["update_available"] is False
    # an empty version clears it, like null
    assert engine("installed.set", source="fake", key="alpha", version="")["installed"] is None
    assert load_config(tmp_path / "config.yaml").sources["fake"][0] == {"name": "alpha"}


def test_installed_set_refuses_what_it_cannot_do(engine):
    bad = engine("installed.set", source="fake", key="alpha", version="latest")["error"]
    assert bad["code"] == "bad_request" and "with numbers to compare" in bad["message"]
    assert engine("installed.set", source="fake", key="nope", version="1.0")["error"]["code"] == "not_found"
    assert engine("installed.set", source="fake", key="alpha")["error"]["code"] == "bad_request"


def test_targets_add_writes_the_installed_version_with_the_entry(engine, tmp_path):
    reply = engine("targets.add", source="fake", entries=["gamma"], installed=" 1.0 ")
    assert reply["added"] == ["gamma"]
    assert load_config(tmp_path / "config.yaml").sources["fake"][2] == {"name": "gamma", "installed": "1.0"}

    # already watched: set anyway, like `add --installed`
    reply = engine("targets.add", source="fake", entries=["alpha"], installed="1.2")
    assert reply["added"] == [] and reply["skipped"] == ["alpha"]
    assert load_config(tmp_path / "config.yaml").sources["fake"][0] == {"name": "alpha", "installed": "1.2"}

    assert engine("targets.add", source="fake", entries=["delta"], installed="")["added"] == ["delta"]
    assert load_config(tmp_path / "config.yaml").sources["fake"][3] == "delta"


def test_targets_add_writes_nothing_for_a_bad_installed_version(engine, tmp_path):
    before = (tmp_path / "config.yaml").read_text()
    bad = engine("targets.add", source="fake", entries=["gamma"], installed="latest")["error"]
    assert bad["code"] == "bad_request" and "with numbers to compare" in bad["message"]
    many = engine("targets.add", source="fake", entries=["gamma", "delta"], installed="1.0")["error"]
    assert many["code"] == "bad_request" and "one entry" in many["message"]
    assert (tmp_path / "config.yaml").read_text() == before


def test_filters_set_keeps_the_installed_version(engine, tmp_path):
    engine("installed.set", source="fake", key="alpha", version="1.2")
    engine("filters.set", source="fake", key="alpha", match=[], skip_prereleases=True, bump="major")
    assert load_config(tmp_path / "config.yaml").sources["fake"][0] == {
        "name": "alpha", "ignore": ["prerelease"], "installed": "1.2", "versions": {"bump": "major"},
    }
