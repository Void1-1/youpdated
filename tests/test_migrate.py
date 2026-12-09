"""`youpdated migrate`"""

from __future__ import annotations

import io
import sqlite3
from contextlib import closing, redirect_stdout
from pathlib import Path

import pytest
import yaml

from youpdated import api, config, crypto
from youpdated.cli import main
from youpdated.config import (
    CONFIG_FORMAT,
    INIT_CONFIG,
    ConfigError,
    load_config,
    parse_config,
    parse_config_text,
)
from youpdated.edit import mark_format, rename_sources
from youpdated.migrate import history_changes, migrate_config_text
from youpdated.state import SCHEMA_VERSION, State

encryption = pytest.mark.skipif(not crypto.available(), reason="cryptography is not installed")

OLD = """\
# my config

privacy:
  jitter: [0, 0]   # keep this comment

sources:
  github:
    - python/cpython
  fake:
    - alpha
"""


@pytest.fixture
def app(tmp_path: Path, monkeypatch) -> Path:
    """The app folder, in a temp dir, with nothing from the real machine or the checkout"""
    directory = tmp_path / "youpdated"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "tool_dir", lambda: tmp_path)
    monkeypatch.setattr(config, "config_dir", lambda: directory)
    monkeypatch.setattr(config, "data_dir", lambda: directory)
    for variable in ("YOUPDATED_CONFIG", "YOUPDATED_PASSPHRASE", "YOUPDATED_PASSPHRASE_VAULT"):
        monkeypatch.delenv(variable, raising=False)
    return directory


def run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out):
        code = main(list(argv))
    return code, " ".join(out.getvalue().split())


def old_history(path: Path) -> None:
    """A history file from v0.3.1: no `last_seen`, `github` rows, no format mark"""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE seen (source TEXT NOT NULL, target TEXT NOT NULL, uid TEXT NOT NULL, "
        "first_seen TEXT NOT NULL, PRIMARY KEY (source, target, uid));"
    )
    conn.execute("INSERT INTO seen VALUES ('github', 'python/cpython', 'release:v3.14.0', '2026-01-01')")
    conn.commit()
    conn.close()


def user_version(path: Path) -> int:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute("PRAGMA user_version").fetchone()[0]


# the config's format


def test_a_config_without_about_has_no_format():
    assert parse_config({"sources": {}}, allow_empty=True).version is None
    assert parse_config({"about": {"version": 1}, "sources": {}}, allow_empty=True).version == 1


@pytest.mark.parametrize("about, message", [
    ("[1]", "`about` must be a mapping"),
    ("{version: one}", "format number"),
    ("{version: true}", "format number"),
    ("{version: 0}", "format number"),
    ("{format: 1}", "unknown `about` option(s): format"),
    ("{version: 2}", "this config is format 2. This version reads format 1"),
])
def test_a_bad_about_is_refused(about, message):
    with pytest.raises(ConfigError, match=None) as error:
        parse_config_text(f"about: {about}\nsources: {{}}\n", allow_empty=True)
    assert message in str(error.value)


def test_an_unknown_top_level_key_is_refused():
    with pytest.raises(ConfigError) as error:
        parse_config_text("privcy:\n  proxy: socks5://127.0.0.1:9050\nsources: {}\n", allow_empty=True)
    assert "unknown top-level section(s): `privcy`" in str(error.value)


def test_settings_at_the_top_level_still_load_until_v1():
    parsed = parse_config_text("expiry: 30d\nsources: {}\n", allow_empty=True)
    assert parsed.expiry is not None and parsed.expiry.days == 30
    assert parsed.warnings == [
        "`expiry` belongs under `settings:`, and will stop working as is in v1.0.0. "
        "Run `youpdated migrate` to fix"
    ]


def test_new_configs_are_the_current_format():
    assert parse_config_text(INIT_CONFIG, allow_empty=True).version == CONFIG_FORMAT
    assert parse_config_text(api.STARTER_CONFIG, allow_empty=True).version == CONFIG_FORMAT
    assert parse_config_text(api._EMPTY_CONFIG, allow_empty=True).version == CONFIG_FORMAT


def test_loading_an_unmarked_config_says_to_migrate(app):
    path = app / "configs" / "default.yaml"
    path.parent.mkdir(parents=True)
    path.write_text("sources:\n  fake: [alpha]\n")
    assert load_config(path).warnings == [
        "this config is from before Youpdated v1, which v1.0.0 won't read. "
        "Run `youpdated migrate` to update it"
    ]
    path.write_text("about:\n  version: 1\nsources:\n  fake: [alpha]\n")
    assert load_config(path).warnings == []


def test_a_project_config_is_told_to_migrate_by_path(app, tmp_path):
    path = tmp_path / "youpdated.yaml"
    path.write_text("sources:\n  fake: [alpha]\n")
    (warning,) = load_config().warnings
    assert f"Run `youpdated migrate -c {path}` to update it" in warning


# config text


def test_an_old_config_is_migrated_in_place():
    text, changes = migrate_config_text(OLD)
    assert changes == [
        "top-level `privacy` --> under `settings:`",
        "`sources.github` --> `sources.git`",
        "marks its format: `about: version: 1`",
    ]
    assert text is not None
    assert text.startswith("# my config\n\nabout:\n  version: 1   # the config's format")
    assert "    jitter: [0, 0]   # keep this comment\n" in text
    assert yaml.safe_load(text) == {
        "about": {"version": 1},
        "settings": {"privacy": {"jitter": [0, 0]}},
        "sources": {"git": ["python/cpython"], "fake": ["alpha"]},
    }
    assert migrate_config_text(text) == (None, [])


def test_line_ends_are_kept():
    text, _ = migrate_config_text(OLD.replace("\n", "\r\n"))
    assert text is not None and "\r\n" in text and "\n" not in text.replace("\r\n", "")


def test_github_entries_join_an_existing_git_list():
    text, changes = rename_sources(
        "sources:\n  git:\n    - a/b\n  github:\n      - c/d\n      # kept\n      - repo: e/f\n        ignore: [prerelease]\n  npm: [x]\n"
    )
    assert changes == ["`sources.github` entries --> under `sources.git`"]
    assert yaml.safe_load(text)["sources"] == {
        "git": ["a/b", "c/d", {"repo": "e/f", "ignore": ["prerelease"]}], "npm": ["x"],
    }
    assert "    # kept\n" in text


def test_rules_for_github_follow_it():
    text, changes = rename_sources(
        "ignore:\n  github: [prerelease]\nversions:\n  github: {bump: minor}\nsources:\n  github: [a/b]\n"
    )
    assert yaml.safe_load(text) == {
        "ignore": {"git": ["prerelease"]},
        "versions": {"git": {"bump": "minor"}},
        "sources": {"git": ["a/b"]},
    }
    assert len(changes) == 3


def test_github_rules_that_would_cover_git_entries_are_left_to_the_user():
    with pytest.raises(ConfigError) as error:
        rename_sources("ignore:\n  github: [prerelease]\nsources:\n  git: [a/b]\n  github: [c/d]\n")
    assert "List the `github:` entries under `git:`" in str(error.value)


@pytest.mark.parametrize("text, expected", [
    ("sources: {}\n", "about:\n  version: 1"),
    ("about:\nsources: {}\n", "about:\n  version: 1\nsources: {}\n"),
    ("# only a comment\n", "# only a comment\n\nabout:\n  version: 1"),
])
def test_the_format_is_marked(text, expected):
    marked, changed = mark_format(text)
    assert changed and marked.startswith(expected)
    assert yaml.safe_load(marked)["about"] == {"version": 1}


def test_a_config_that_does_not_load_is_not_migrated():
    with pytest.raises(ConfigError, match="unknown top-level section"):
        migrate_config_text("sorces:\n  npm: [x]\n")


# history


def test_opening_history_marks_its_format(tmp_path):
    path = tmp_path / "state.sqlite3"
    old_history(path)
    assert user_version(path) == 0
    with State(path):
        pass
    assert user_version(path) == SCHEMA_VERSION
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT source, target FROM seen").fetchall() == [
            ("git", "github.com/python/cpython")
        ]


def test_new_history_is_the_current_format(tmp_path):
    with State(tmp_path / "state.sqlite3"):
        pass
    assert user_version(tmp_path / "state.sqlite3") == SCHEMA_VERSION


def test_history_changes_are_listed_without_writing(tmp_path):
    path = tmp_path / "state.sqlite3"
    old_history(path)
    before = path.read_bytes()
    changes = history_changes(path)
    assert changes[0] == "records when each item was last seen, for expiry"
    assert "Run one check with this version before v1.0.0" in changes[1]
    assert changes[2] == "compacts it, so it takes less space"
    assert changes[3] == "marks it as history format 1, which v1.0.0 reads"
    assert path.read_bytes() == before


# `youpdated migrate`


def test_migrate_moves_and_updates_the_default(app):
    old_config, old_state = app / "config.yaml", app / "state.sqlite3"
    app.mkdir()
    old_config.write_text(OLD)
    old_history(old_state)

    code, out = run("migrate", "--test")
    assert code == 0 and "--test: nothing was changed." in out
    assert "config: moves to" in out and "history: moves to" in out
    assert old_config.read_text() == OLD and user_version(old_state) == 0

    code, out = run("migrate", "-y")
    assert code == 0 and "migrated default" in out
    assert not old_config.exists() and not old_state.exists()
    new_config = app / "configs" / "default.yaml"
    assert parse_config_text(new_config.read_text()).version == 1
    assert user_version(app / "history" / "default-state.sqlite3") == SCHEMA_VERSION

    code, out = run("migrate")
    assert code == 0 and "Everything is in the v1 format already." in out


def test_migrate_covers_every_named_config(app):
    for name in ("default", "work", "home"):
        path = app / "configs" / f"{name}.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("expiry: 30d\nsources:\n  fake: [alpha]\n")
    old_history(app / "history" / "work-state.sqlite3")

    code, out = run("migrate", "-y")

    assert code == 0
    for name in ("default", "work", "home"):
        assert f"migrated {name}" in out
        parsed = parse_config_text((app / "configs" / f"{name}.yaml").read_text())
        assert parsed.version == 1 and parsed.warnings == []
    assert user_version(app / "history" / "work-state.sqlite3") == SCHEMA_VERSION


def test_one_config_that_cannot_migrate_leaves_the_rest_going(app):
    (app / "configs").mkdir(parents=True)
    (app / "configs" / "default.yaml").write_text("sources:\n  fake: [alpha]\n")
    (app / "configs" / "broken.yaml").write_text("sorces:\n  fake: [alpha]\n")

    code, out = run("migrate", "-y")

    assert code == 1
    assert "can't migrate: " in out and "unknown top-level section(s): `sorces`" in out
    assert "migrated default" in out
    assert (app / "configs" / "broken.yaml").read_text() == "sorces:\n  fake: [alpha]\n"


def test_migrate_leaves_a_project_config_unless_named(app, tmp_path):
    project = tmp_path / "youpdated.yaml"
    project.write_text("sources:\n  fake: [alpha]\n")

    code, out = run("migrate", "-y")
    assert code == 0 and "No configs to migrate." in out
    assert project.read_text() == "sources:\n  fake: [alpha]\n"

    code, out = run("migrate", "-y", "-c", str(project))
    assert code == 0 and parse_config_text(project.read_text()).version == 1


def test_migrate_takes_state_only_with_a_config(app):
    code, out = run("migrate", "--state", "x.sqlite3")
    assert code == 1 and "--state goes with -c" in out


@encryption
def test_migrate_keeps_an_encrypted_config_encrypted(app, monkeypatch):
    path = app / "configs" / "vault.yaml"
    path.parent.mkdir(parents=True)
    crypto.write_private(path, crypto.encrypt(b"expiry: 30d\nsources:\n  fake: [alpha]\n", "pw"))
    monkeypatch.setenv("YOUPDATED_PASSPHRASE_VAULT", "pw")

    code, out = run("migrate", "-y")

    assert code == 0 and "migrated vault" in out
    blob = path.read_bytes()
    assert crypto.is_encrypted(blob)
    assert yaml.safe_load(crypto.decrypt(blob, "pw"))["about"] == {"version": 1}


# engine


def test_the_engine_migrates_the_default_on_its_first_op(app):
    app.mkdir()
    (app / "config.yaml").write_text(OLD)
    old_history(app / "state.sqlite3")
    engine = api.Engine()

    assert engine.call({"op": "hello"})["ok"]
    assert (app / "config.yaml").exists()

    assert engine.call({"op": "status"})["ok"]
    assert not (app / "config.yaml").exists()
    assert engine.config_path() == app / "configs" / "default.yaml"
    assert engine.state_path == app / "history" / "default-state.sqlite3"
    assert parse_config_text(engine.config_path().read_text()).version == 1
    assert user_version(engine.state_path) == SCHEMA_VERSION


def test_the_engine_migrates_a_config_given_by_path_where_it_is(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("sources:\n  fake: [alpha]\n")
    engine = api.Engine(path, tmp_path / "state.db")

    assert engine.call({"op": "status"})["ok"]

    assert path.exists() and parse_config_text(path.read_text()).version == 1


def test_the_engine_leaves_a_config_it_cannot_migrate(tmp_path, capsys):
    path = tmp_path / "config.yaml"
    path.write_text("sorces:\n  fake: [alpha]\n")
    engine = api.Engine(path, tmp_path / "state.db")

    engine.call({"op": "status"})

    assert path.read_text() == "sorces:\n  fake: [alpha]\n"
    assert "youpdated: not migrated:" in capsys.readouterr().err


@encryption
def test_the_engine_migrates_an_encrypted_setup_once_unlocked(tmp_path):
    path = tmp_path / "config.yaml"
    crypto.write_private(path, crypto.encrypt(b"sources:\n  fake: [alpha]\n", "pw"))
    engine = api.Engine(path, tmp_path / "state.db")

    assert engine.call({"op": "status"})["ok"]
    assert "about" not in yaml.safe_load(crypto.decrypt(path.read_bytes(), "pw"))

    assert engine.call({"op": "unlock", "passphrase": "pw"})["ok"]
    assert engine.call({"op": "status"})["ok"]
    assert yaml.safe_load(crypto.decrypt(path.read_bytes(), "pw"))["about"] == {"version": 1}


def test_the_engine_tries_again_when_a_check_elsewhere_has_the_history(app):
    app.mkdir()
    (app / "config.yaml").write_text(OLD)
    old_history(app / "state.sqlite3")
    engine = api.Engine(lock_timeout=0.1)

    with State(app / "state.sqlite3"):
        assert engine.call({"op": "privacy.get"})["ok"]
        assert (app / "config.yaml").exists()

    assert engine.call({"op": "status"})["ok"]
    assert not (app / "config.yaml").exists()
    assert engine.state_path == app / "history" / "default-state.sqlite3"
