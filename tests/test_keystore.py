"""What unlocks a setup other than the passphrase: keyfiles, the OS keystore through a fake `keyring`, and `keystore`"""

from __future__ import annotations

import base64
import json
import os
import shutil
import sys
import types
from pathlib import Path

import pytest

from youpdated import cleanup, crypto, keystore, notify
from youpdated.cli import main
from youpdated.config import EXAMPLE_CONFIG, load_config
from youpdated.models import Update
from youpdated.state import State

PASSPHRASE = "correct horse battery staple"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "crypto"

pytestmark = pytest.mark.skipif(not crypto.available(), reason="cryptography is not installed")


class FakeBackend:
    """The parts of a `keyring` backend Youpdated uses"""

    priority = 5

    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], str] = {}


class FailBackend(FakeBackend):
    priority = 0


@pytest.fixture
def keyring(monkeypatch) -> types.SimpleNamespace:
    """A fake `keyring`"""
    module = types.ModuleType("keyring")
    backends = types.ModuleType("keyring.backends")
    fail = types.ModuleType("keyring.backends.fail")
    errors = types.ModuleType("keyring.errors")

    class PasswordDeleteError(Exception):
        pass

    fail.Keyring = FailBackend  # type: ignore[attr-defined]
    errors.PasswordDeleteError = PasswordDeleteError  # type: ignore[attr-defined]
    backends.fail = fail  # type: ignore[attr-defined]
    module.backends = backends  # type: ignore[attr-defined]
    module.errors = errors  # type: ignore[attr-defined]
    fake = types.SimpleNamespace(backend=FakeBackend(), reads=0)

    def get_password(service: str, username: str) -> str | None:
        fake.reads += 1
        return fake.backend.entries.get((service, username))

    def delete_password(service: str, username: str) -> None:
        if fake.backend.entries.pop((service, username), None) is None:
            raise PasswordDeleteError(username)

    module.get_keyring = lambda: fake.backend  # type: ignore[attr-defined]
    module.get_password = get_password  # type: ignore[attr-defined]
    module.set_password = lambda s, u, v: fake.backend.entries.__setitem__((s, u), v)  # type: ignore[attr-defined]
    module.delete_password = delete_password  # type: ignore[attr-defined]
    for name, value in (
        ("keyring", module), ("keyring.backends", backends), ("keyring.backends.fail", fail),
        ("keyring.errors", errors),
    ):
        monkeypatch.setitem(sys.modules, name, value)
    return fake


@pytest.fixture
def setup(tmp_path, monkeypatch) -> tuple[Path, Path]:
    """An encrypted config and history, with the passphrase variable unset again"""
    config, state = tmp_path / "youpdated.yaml", tmp_path / "state.sqlite3"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    with State(state) as history:
        history.mark_seen([Update(source="github", target="o/r", uid="v1", title="v1", url="https://e.com/v1")])
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["encrypt", "-c", str(config), "--state", str(state)]) == 0
    monkeypatch.delenv(crypto.PASSPHRASE_ENV)
    for variable in list(os.environ):
        if keystore.is_unlocking_env(variable):
            monkeypatch.delenv(variable)
    return config, state


def _args(setup: tuple[Path, Path]) -> list[str]:
    return ["-c", str(setup[0]), "--state", str(setup[1])]


def _terminal(monkeypatch, *, typed: str | None = None) -> None:
    """A terminal, where nothing may be typed unless ``typed`` is given"""
    import getpass

    def prompt(prompt: str = "") -> str:
        if typed is None:
            raise AssertionError("asked for the passphrase")
        return typed

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(getpass, "getpass", prompt)


def _no_terminal(monkeypatch) -> None:
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)


def _key_of(setup: tuple[Path, Path]) -> crypto.Key:
    unlocked = crypto.Unlocked(PASSPHRASE)
    unlocked.open(setup[0].read_bytes(), crypto.ROLE_CONFIG, what="config")
    assert unlocked.key is not None
    return unlocked.key


def _keyfile(tmp_path: Path, key: crypto.Key, mode: int = 0o600) -> Path:
    path = tmp_path / "key"
    path.write_text(keystore.keyfile_text(key), encoding="ascii")
    path.chmod(mode)
    return path


# keyfiles


def test_export_writes_a_keyfile_that_opens_the_setup_unattended(setup, tmp_path, monkeypatch, capsys):
    _no_terminal(monkeypatch)
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["keystore", "export", *_args(setup)]) == 0
    out = capsys.readouterr()
    assert out.out.startswith(keystore.KEYFILE_HEADER + "\n")
    assert "chmod 600" in out.err
    monkeypatch.delenv(crypto.PASSPHRASE_ENV)

    keyfile = tmp_path / "exported"
    keyfile.write_text(out.out, encoding="ascii")
    keyfile.chmod(0o600)
    monkeypatch.setenv(keystore.KEYFILE_ENV, str(keyfile))
    unlocked = keystore.unlock(None, *setup)
    assert unlocked.passphrase is None
    assert load_config(setup[0], passphrase=unlocked).sources
    assert main(["list", *_args(setup)]) == 0


def test_export_refuses_to_print_the_key_on_a_terminal(setup, monkeypatch, capsys):
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["keystore", "export", *_args(setup)]) == 1
    out = capsys.readouterr()
    assert "redirect it to a file" in out.err
    assert out.out == ""


@pytest.mark.parametrize("passphrase", [None, "not the passphrase"])
def test_a_failed_export_writes_nothing_where_the_keyfile_goes(setup, monkeypatch, capsys, passphrase):
    _no_terminal(monkeypatch)
    if passphrase is not None:
        monkeypatch.setenv(crypto.PASSPHRASE_ENV, passphrase)
    assert main(["keystore", "export", *_args(setup)]) == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert "error" in out.err.lower()


def test_exporting_from_a_setup_with_no_key_writes_nothing_where_the_keyfile_goes(tmp_path, monkeypatch, capsys):
    config = tmp_path / "youpdated.yaml"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    assert main(["keystore", "export", "-c", str(config), "--state", str(tmp_path / "state.sqlite3")]) == 1
    out = capsys.readouterr()
    assert out.out == ""
    assert "Nothing is encrypted" in out.err


def test_a_named_configs_passphrase_comes_before_any_keyfile(setup, tmp_path, monkeypatch):
    monkeypatch.setenv(keystore.KEYFILE_ENV, str(_keyfile(tmp_path, _key_of(setup))))
    monkeypatch.setenv(keystore.keyfile_env("work"), str(_keyfile(tmp_path, _key_of(setup))))
    monkeypatch.setenv(crypto.passphrase_env("work"), PASSPHRASE)
    assert keystore.unlock("work", *setup).passphrase == PASSPHRASE
    monkeypatch.delenv(crypto.passphrase_env("work"))
    assert keystore.unlock("work", *setup).passphrase is None


def test_a_keyfile_for_another_key_is_passed_over_on_a_terminal(setup, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(keystore.KEYFILE_ENV, str(_keyfile(tmp_path, crypto.Key(os.urandom(32)))))
    _terminal(monkeypatch, typed=PASSPHRASE)
    assert keystore.unlock(None, *setup).passphrase == PASSPHRASE


def test_a_keyfile_for_another_key_says_so_without_a_terminal(setup, tmp_path, monkeypatch):
    monkeypatch.setenv(keystore.KEYFILE_ENV, str(_keyfile(tmp_path, crypto.Key(os.urandom(32)))))
    _no_terminal(monkeypatch)
    with pytest.raises(crypto.EncryptionError, match="keyfile in \\$YOUPDATED_KEYFILE is for another key"):
        keystore.unlock(None, *setup)


def test_a_keyfile_stops_working_when_passphrase_makes_a_new_key(setup, tmp_path, monkeypatch, capsys):
    keyfile = _keyfile(tmp_path, _key_of(setup))
    _terminal(monkeypatch, typed="a new passphrase")
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["passphrase", *_args(setup)]) == 0
    assert "keyfiles" in " ".join(capsys.readouterr().out.split())
    monkeypatch.delenv(crypto.PASSPHRASE_ENV)

    monkeypatch.setenv(keystore.KEYFILE_ENV, str(keyfile))
    _no_terminal(monkeypatch)
    assert main(["list", *_args(setup)]) == 1
    assert "for another key" in " ".join(capsys.readouterr().out.split())


@pytest.mark.parametrize("text", ["", "youpdated-key 1\n", "youpdated-key 1\nAAAA\n", "youpdated-key 2\n" + "A" * 44])
def test_anything_but_a_keyfile_is_refused(tmp_path, text):
    path = tmp_path / "key"
    path.write_text(text, encoding="ascii")
    with pytest.raises(crypto.EncryptionError, match="isn't a keyfile"):
        keystore.read_keyfile(path)


@pytest.mark.skipif(os.name != "posix", reason="POSIX permission bits")
def test_a_keyfile_others_can_read_is_warned_about(tmp_path, capsys):
    key = crypto.Key(os.urandom(32))
    assert keystore.read_keyfile(_keyfile(tmp_path, key, 0o600)) == key.secret
    assert capsys.readouterr().err == ""
    keystore.read_keyfile(_keyfile(tmp_path, key, 0o644))
    assert "chmod 600" in capsys.readouterr().err


# the OS keystore


def test_add_keeps_the_key_and_a_terminal_unlocks_without_asking(setup, keyring, monkeypatch, capsys):
    _terminal(monkeypatch, typed=PASSPHRASE)
    assert main(["keystore", "add", *_args(setup)]) == 0
    key = _key_of(setup)
    assert keyring.backend.entries == {
        (keystore.SERVICE, key.key_id.hex()): base64.b64encode(key.secret).decode("ascii")
    }

    _terminal(monkeypatch)
    unlocked = keystore.unlock(None, *setup)
    assert unlocked.passphrase is None
    assert main(["list", *_args(setup)]) == 0
    assert main(["keystore", "status", *_args(setup)]) == 0
    assert "In the OS keystore" in capsys.readouterr().out


def test_the_keystore_is_read_without_a_terminal_only_when_asked(setup, keyring, monkeypatch):
    key = _key_of(setup)
    keystore.store(key)
    _no_terminal(monkeypatch)
    # cron: no unlock dialog may hang it
    with pytest.raises(crypto.EncryptionError):
        keystore.unlock(None, *setup)
    assert keyring.reads == 0
    monkeypatch.setenv(keystore.KEYRING_ENV, "1")
    assert keystore.unlock(None, *setup).key == key


def test_a_stored_key_the_files_arent_under_is_passed_over(setup, keyring, monkeypatch):
    key = _key_of(setup)
    keyring.backend.entries[(keystore.SERVICE, key.key_id.hex())] = base64.b64encode(os.urandom(32)).decode()
    _terminal(monkeypatch, typed=PASSPHRASE)
    assert keystore.unlock(None, *setup).passphrase == PASSPHRASE


@pytest.mark.parametrize("insecure", ["fail", "low priority", "keyrings.alt"])
def test_a_keystore_that_would_keep_the_key_in_plain_sight_is_refused(setup, keyring, monkeypatch, insecure):
    if insecure == "fail":
        keyring.backend = FailBackend()
    elif insecure == "low priority":
        keyring.backend = type("Chainer", (FakeBackend,), {"priority": 0.5})()
    else:
        keyring.backend = type("PlaintextKeyring", (FakeBackend,), {"__module__": "keyrings.alt.file"})()
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    with pytest.raises(crypto.EncryptionError, match="no secure OS keystore"):
        keystore.store(_key_of(setup))
    assert main(["keystore", "add", *_args(setup)]) == 1
    assert keyring.backend.entries == {}


def test_add_without_the_extra_says_how_to_get_it(setup, monkeypatch, capsys):
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["keystore", "add", *_args(setup)]) == 1
    out = " ".join(capsys.readouterr().out.split())
    assert "youpdated extras install keyring" in out


def test_add_on_a_setup_an_older_youpdated_encrypted_asks_for_migrate(tmp_path, keyring, monkeypatch, capsys):
    config = tmp_path / "youpdated.yaml"
    shutil.copy(FIXTURES / "legacy.bin", config)
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, "fixture passphrase")
    assert main(["keystore", "add", "-c", str(config), "--state", str(tmp_path / "s")]) == 1
    assert "youpdated migrate" in capsys.readouterr().out
    assert keyring.backend.entries == {}


def test_remove_and_status(setup, keyring, capsys):
    keystore.store(_key_of(setup))
    assert main(["keystore", "remove", *_args(setup)]) == 0
    assert keyring.backend.entries == {}
    assert main(["keystore", "remove", *_args(setup)]) == 0
    assert main(["keystore", *_args(setup)]) == 0
    out = capsys.readouterr().out
    assert "wasn't in the OS keystore" in out and "Not in the OS keystore" in out
    assert _key_of(setup).key_id.hex() in out


@pytest.mark.parametrize("flags", [[], ["--rotate-only"]])
def test_a_new_key_takes_the_old_one_out_of_the_keystore(setup, keyring, monkeypatch, capsys, flags):
    keystore.store(_key_of(setup))
    _terminal(monkeypatch, typed="a new passphrase")
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["passphrase", *flags, *_args(setup)]) == 0
    assert keyring.backend.entries == {}
    assert "keystore add" in capsys.readouterr().out


def test_keeping_the_key_keeps_it_in_the_keystore(setup, keyring, monkeypatch):
    keystore.store(_key_of(setup))
    before = dict(keyring.backend.entries)
    _terminal(monkeypatch, typed="a new passphrase")
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["passphrase", "--keep-key", *_args(setup)]) == 0
    assert keyring.backend.entries == before


def test_decrypt_takes_the_key_out_of_the_keystore(setup, keyring, monkeypatch):
    keystore.store(_key_of(setup))
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["decrypt", *_args(setup)]) == 0
    assert keyring.backend.entries == {}


def test_deleting_a_setup_takes_its_key_out_unless_a_file_under_it_stays(setup, keyring):
    config, state = setup
    keystore.store(_key_of(setup))
    traces = [cleanup.Trace(config, "config", "config file"), cleanup.Trace(state, "state", "history")]
    key_ids = cleanup.setup_keys(traces)
    assert set(key_ids) == {config, state}

    cleanup.forget_keys([traces[0]], [(traces[1], "busy")], key_ids)
    assert keyring.backend.entries != {}
    cleanup.forget_keys(traces, [], key_ids)
    assert keyring.backend.entries == {}


def test_commands_never_see_what_unlocks_a_setup(monkeypatch):
    for variable in (
        "YOUPDATED_KEYFILE", "YOUPDATED_KEYFILE_WORK", "youpdated_keyfile_home", "YOUPDATED_KEYRING",
        "YOUPDATED_PASSPHRASE_WORK",
    ):
        monkeypatch.setenv(variable, "x")
    monkeypatch.setenv("YOUPDATED_KEYFILES_DIR", "kept")
    env = notify.command_env()
    assert not any(keystore.is_unlocking_env(name) for name in env)
    assert env["YOUPDATED_KEYFILES_DIR"] == "kept"


def test_one_engine_op_unlocks_with_a_keyfile(setup, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv(keystore.KEYFILE_ENV, str(_keyfile(tmp_path, _key_of(setup))))
    _no_terminal(monkeypatch)
    assert main(["api", "status", "--config", str(setup[0]), "--state", str(setup[1])]) == 0
    capsys.readouterr()
    assert main(["api", "settings.get", "--config", str(setup[0]), "--state", str(setup[1])]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]


def test_no_stdin_or_a_stdin_that_isnt_a_terminal_never_prompts(monkeypatch):
    monkeypatch.setattr(sys, "stdin", None)
    assert not crypto.stdin_is_terminal()
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(isatty=lambda: False))
    assert not crypto.stdin_is_terminal()
    monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(isatty=lambda: True))
    assert crypto.stdin_is_terminal()
