"""Encrypted config and state: round-trips, tamper detection, and the CLI"""

from __future__ import annotations

import os
import re
import sqlite3
import stat
import sys
import threading
from pathlib import Path

import pytest

from youpdated import crypto, extras
from youpdated.cli import main
from youpdated.config import EXAMPLE_CONFIG, INIT_CONFIG, ConfigError, load_config
from youpdated.models import Update
from youpdated.state import State

PASSPHRASE = "correct horse battery staple" # lol
REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "crypto"

pytestmark = pytest.mark.skipif(
    not crypto.available(), reason="cryptography is not installed"
)

# Windows has no POSIX permission bits: os.open()'s mode only toggles the read-only
# flag there, and access is governed by the ACL the file inherits from its directory.
# `write_private` cannot deliver 0600 on Windows, so assert it only where it is real
# rather than weakening the check everywhere.
posix_only = pytest.mark.skipif(
    os.name != "posix", reason="POSIX permission bits; Windows uses inherited ACLs"
)


def _header(path: Path) -> crypto.Header:
    found = crypto.header_of(path)
    assert found is not None
    return found


def _key(unlocked: crypto.Unlocked) -> crypto.Key:
    assert unlocked.key is not None
    return unlocked.key


def update(uid: str = "v1") -> Update:
    return Update(source="git", target="github.com/python/cpython", uid=uid, title=uid, url="")


def _no_backend():
    raise crypto.EncryptionError(crypto._install_hint())


# container


def test_public_surface_is_importable_and_real():
    """`crypto.__all__` is library API (docs/encryption.md, docs/library.md)"""
    assert sorted(crypto.__all__) == [
        "EncryptionError", "MAGIC", "PASSPHRASE_ENV", "VERSION", "WrongPassphrase", "available", "decrypt",
        "encrypt", "is_encrypted", "is_encrypted_file", "prompt_passphrase", "require_backend", "write_private",
    ]
    missing = [name for name in crypto.__all__ if not hasattr(crypto, name)]
    assert not missing, f"__all__ names that do not exist: {missing}"


def test_the_module_does_not_pull_in_cryptography_until_used():
    """Encryption is an optional dependency and not an optional package"""
    import subprocess

    probe = (
        "import sys; from youpdated import crypto; "
        "print(any(m.startswith('cryptography') for m in sys.modules))"
    )
    out = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True, text=True, cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
    )
    assert out.stdout.strip() == "False", out.stderr


def test_round_trip():
    blob = crypto.encrypt(b"hello", PASSPHRASE)
    assert crypto.is_encrypted(blob)
    assert crypto.decrypt(blob, PASSPHRASE) == b"hello"

def test_ciphertext_does_not_contain_plaintext():
    blob = crypto.encrypt(b"python/cpython", PASSPHRASE)
    assert b"cpython" not in blob


def test_same_input_encrypts_differently():
    # Fresh salt and nonce every write, so identical configs are not identifiable.
    assert crypto.encrypt(b"x", PASSPHRASE) != crypto.encrypt(b"x", PASSPHRASE)


def test_wrong_passphrase_rejected():
    blob = crypto.encrypt(b"hello", PASSPHRASE)
    with pytest.raises(crypto.EncryptionError, match="wrong passphrase"):
        crypto.decrypt(blob, "not it")


def test_tampered_ciphertext_rejected():
    blob = bytearray(crypto.encrypt(b"hello", PASSPHRASE))
    blob[-1] ^= 0x01
    with pytest.raises(crypto.EncryptionError, match="wrong passphrase"):
        crypto.decrypt(bytes(blob), PASSPHRASE)


def test_tampered_kdf_params_rejected():
    # The header is authenticated, so the cost cannot be dialled down to 2**1.
    blob = bytearray(crypto.encrypt(b"hello", PASSPHRASE))
    blob[crypto._FIXED_LEN + 4 + 1] = 1
    with pytest.raises(crypto.EncryptionError, match="wrong passphrase"):
        crypto.decrypt(bytes(blob), PASSPHRASE)


def _with_kdf(blob: bytes, log2_n: int, r: int, p: int) -> bytes:
    """The passphrase slot's scrypt cost, rewritten"""
    start = crypto._FIXED_LEN + 4 + 1
    return blob[:start] + bytes([log2_n, r, p]) + blob[start + 3 :]


@pytest.mark.parametrize(
    "log2_n,r,p",
    [(24, 255, 255), (24, 8, 1), (21, 8, 1), (16, 255, 1), (16, 8, 255)],
)
def test_inflated_kdf_params_refused_before_deriving(monkeypatch, log2_n, r, p):
    # The cost is read before the tag can be checked, so it must be refused without running
    # scrypt at all: (24, 255, 1) alone would ask for ~510 GiB.
    blob = crypto.encrypt(b"hello", PASSPHRASE)
    monkeypatch.setattr(crypto.hashlib, "scrypt", lambda *a, **k: pytest.fail("scrypt ran"))
    with pytest.raises(crypto.EncryptionError, match="cost above"):
        crypto.decrypt(_with_kdf(blob, log2_n, r, p), PASSPHRASE)


def test_kdf_cost_at_the_ceiling_is_still_derived(monkeypatch):
    # Files from a future build that raises the cost stay readable up to the cap.
    blob = crypto.encrypt(b"hello", PASSPHRASE)
    asked = {}

    def fake_scrypt(password, *, salt, n, r, p, dklen, maxmem):
        asked.update(n=n, r=r, p=p)
        return bytes(dklen)

    monkeypatch.setattr(crypto.hashlib, "scrypt", fake_scrypt)
    with pytest.raises(crypto.EncryptionError, match="wrong passphrase"):
        crypto.decrypt(_with_kdf(blob, 20, 8, 1), PASSPHRASE)
    assert asked == {"n": 1 << 20, "r": 8, "p": 1}


def test_empty_passphrase_rejected():
    with pytest.raises(crypto.EncryptionError, match="must not be empty"):
        crypto.encrypt(b"hello", "")


def test_truncated_file_rejected():
    blob = crypto.encrypt(b"hello", PASSPHRASE)[:20]
    with pytest.raises(crypto.EncryptionError, match="truncated"):
        crypto.decrypt(blob, PASSPHRASE)


def test_plain_file_is_not_encrypted(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    assert not crypto.is_encrypted_file(path)
    assert not crypto.is_encrypted_file(tmp_path / "missing.yaml")


def test_write_private_creates_parents_and_leaves_no_temp_file(tmp_path):
    path = tmp_path / "nested" / "state.sqlite3"
    crypto.write_private(path, b"data")
    assert path.read_bytes() == b"data"
    assert not (tmp_path / "nested" / "state.sqlite3.tmp").exists()


@posix_only
def test_write_private_is_owner_only(tmp_path):
    path = tmp_path / "state.sqlite3"
    crypto.write_private(path, b"data")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@posix_only
def test_write_private_is_owner_only_despite_a_leftover_temp_file(tmp_path):
    path = tmp_path / "state.sqlite3"
    leftover = tmp_path / "state.sqlite3.tmp"
    leftover.write_bytes(b"old")
    leftover.chmod(0o644)
    crypto.write_private(path, b"data")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert sorted(p.name for p in tmp_path.iterdir()) == ["state.sqlite3", "state.sqlite3.tmp"]


def _two_files(tmp_path) -> tuple[Path, Path]:
    config, state = tmp_path / "youpdated.yaml", tmp_path / "state.sqlite3"
    config.write_bytes(b"old config")
    state.write_bytes(b"old history")
    return config, state


def _full_disk_for(monkeypatch, path: Path) -> None:
    """The temporary file for ``path`` can't be made"""
    real = crypto.tempfile.mkstemp

    def fake(*args, **kwargs):
        if kwargs.get("prefix") == f".{path.name}.":
            raise OSError(28, "No space left on device")
        return real(*args, **kwargs)

    monkeypatch.setattr(crypto.tempfile, "mkstemp", fake)


def _rename_fails_for(monkeypatch, path: Path) -> None:
    """Replacing ``path`` fails"""
    real = os.replace

    def fake(src, dst):
        if Path(dst) == path:
            raise OSError(13, "Permission denied")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", fake)


def test_write_together_replaces_every_file(tmp_path):
    config, state = _two_files(tmp_path)
    crypto.write_together([(config, b"new config"), (state, b"new history")])
    assert (config.read_bytes(), state.read_bytes()) == (b"new config", b"new history")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["state.sqlite3", "youpdated.yaml"]


def test_write_together_changes_nothing_when_a_file_cant_be_written(tmp_path, monkeypatch):
    config, state = _two_files(tmp_path)
    _full_disk_for(monkeypatch, state)
    with pytest.raises(crypto.EncryptionError, match="No space left"):
        crypto.write_together([(config, b"new config"), (state, b"new history")])
    assert (config.read_bytes(), state.read_bytes()) == (b"old config", b"old history")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["state.sqlite3", "youpdated.yaml"]


def test_write_together_puts_back_what_it_replaced_when_a_rename_fails(tmp_path, monkeypatch):
    config, state = _two_files(tmp_path)
    _rename_fails_for(monkeypatch, state)
    with pytest.raises(crypto.EncryptionError, match="Nothing was changed"):
        crypto.write_together([(config, b"new config"), (state, b"new history")])
    assert (config.read_bytes(), state.read_bytes()) == (b"old config", b"old history")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["state.sqlite3", "youpdated.yaml"]


def test_write_together_names_a_file_it_couldnt_put_back(tmp_path, monkeypatch):
    config, state = _two_files(tmp_path)
    real = os.replace
    calls = []

    def fake(src, dst):
        calls.append(Path(dst))
        if len(calls) > 1:
            raise OSError(13, "Permission denied")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", fake)
    with pytest.raises(crypto.EncryptionError, match=f"couldn't put back {re.escape(str(config))}, which is already written"):
        crypto.write_together([(config, b"new config"), (state, b"new history")])
    assert state.read_bytes() == b"old history"


@posix_only
def test_encrypt_writes_through_a_symlinked_config(tmp_path, monkeypatch):
    real = tmp_path / "dotfiles" / "youpdated.yaml"
    real.parent.mkdir()
    real.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    link = tmp_path / "config.yaml"
    link.symlink_to(real)
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)

    assert main(["encrypt", "-c", str(link), "--state", str(tmp_path / "s")]) == 0

    assert link.is_symlink() and link.resolve() == real
    assert crypto.is_encrypted_file(real)
    assert b"sources" not in real.read_bytes()


# config


def test_encrypted_config_loads_with_passphrase(tmp_path):
    path = tmp_path / "youpdated.yaml"
    crypto.write_private(path, crypto.encrypt(EXAMPLE_CONFIG.encode(), PASSPHRASE))

    config = load_config(path, passphrase=PASSPHRASE)
    assert "git" in config.sources

    with pytest.raises(ConfigError, match="encrypted"):
        load_config(path)
    with pytest.raises(ConfigError, match="wrong passphrase"):
        load_config(path, passphrase="nope")


def test_plain_config_ignores_passphrase(tmp_path):
    path = tmp_path / "youpdated.yaml"
    path.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    assert "git" in load_config(path, passphrase=PASSPHRASE).sources


# state


def test_encrypted_state_round_trips(tmp_path):
    path = tmp_path / "state.sqlite3"

    with State(path, passphrase=PASSPHRASE) as state:
        state.mark_seen([update("v1")])
        state.set_last_run()
    assert crypto.is_encrypted_file(path)

    with State(path, passphrase=PASSPHRASE) as state:
        assert state.seen_count() == 1
        assert not state.is_new(update("v1"))
        assert state.is_new(update("v2"))
        assert state.last_run() is not None


def test_files_of_one_setup_share_a_key_and_one_scrypt_opens_them(monkeypatch):
    derived = []
    real = crypto._derive
    monkeypatch.setattr(crypto, "_derive", lambda *a: (derived.append(a), real(*a))[1])
    setup = crypto.Unlocked(PASSPHRASE)
    config = setup.seal(b"config", crypto.ROLE_CONFIG)
    history = setup.seal(b"history", crypto.ROLE_HISTORY)
    assert len(derived) == 1

    reader = crypto.Unlocked(PASSPHRASE)
    assert reader.open(config, crypto.ROLE_CONFIG)[0] == b"config"
    assert reader.open(history, crypto.ROLE_HISTORY)[0] == b"history"
    assert len(derived) == 2
    assert crypto.parse_header(config).key_id == crypto.parse_header(history).key_id == _key(setup).key_id


def test_every_write_has_a_fresh_file_salt_and_nonce():
    setup = crypto.Unlocked(PASSPHRASE)
    first, again = setup.seal(b"x", crypto.ROLE_HISTORY), setup.seal(b"x", crypto.ROLE_HISTORY)
    salt = slice(len(crypto.MAGIC) + 2 + 8, crypto._FIXED_LEN)
    assert first[salt] != again[salt] and first[-28:-16] != again[-28:-16]


def test_a_config_and_a_history_cant_be_swapped():
    setup = crypto.Unlocked(PASSPHRASE)
    history = setup.seal(b"x", crypto.ROLE_HISTORY)
    with pytest.raises(crypto.EncryptionError, match="holds a history, not a config"):
        crypto.Unlocked(PASSPHRASE).open(history, crypto.ROLE_CONFIG)
    assert crypto.Unlocked(PASSPHRASE).open(crypto.encrypt(b"x", PASSPHRASE), crypto.ROLE_CONFIG)[0] == b"x"


@pytest.mark.parametrize("at", ["role", "key_id", "file_salt", "slot", "nonce"])
def test_any_change_to_the_header_is_refused(at):
    blob = bytearray(crypto.Unlocked(PASSPHRASE).seal(b"hello", crypto.ROLE_CONFIG))
    offsets = {
        "role": len(crypto.MAGIC) + 1, "key_id": len(crypto.MAGIC) + 3, "file_salt": len(crypto.MAGIC) + 12,
        "slot": crypto._FIXED_LEN + 4 + 30, "nonce": len(blob) - 20,
    }
    blob[offsets[at]] ^= 0x03 if at == "role" else 0x01
    with pytest.raises(crypto.EncryptionError, match="wrong passphrase|modified"):
        crypto.Unlocked(PASSPHRASE).open(bytes(blob))


def _with_slots(blob: bytes, slots: list[tuple[int, bytes]]) -> bytes:
    """``blob`` with other slots in its header. Not re-sealed"""
    header = crypto.parse_header(blob)
    block = bytes([len(slots)]) + b"".join(bytes([k]) + len(b).to_bytes(2, "big") + b for k, b in slots)
    return blob[: crypto._FIXED_LEN] + block + blob[len(header.raw) - 12 :]


def test_slot_counts_and_sizes_are_capped_before_any_scrypt(monkeypatch):
    blob = crypto.encrypt(b"hello", PASSPHRASE)
    slot = crypto.parse_header(blob).slots[0]
    monkeypatch.setattr(crypto.hashlib, "scrypt", lambda *a, **k: pytest.fail("scrypt ran"))
    with pytest.raises(crypto.EncryptionError, match="exactly one passphrase slot"):
        crypto.decrypt(_with_slots(blob, [slot, slot]), PASSPHRASE)
    with pytest.raises(crypto.EncryptionError, match="oversized"):
        crypto.decrypt(_with_slots(blob, [slot, (9, bytes(2000))]), PASSPHRASE)


def test_a_slot_of_an_unknown_type_is_kept_under_the_same_key_and_dropped_for_a_new_one():
    setup = crypto.Unlocked(PASSPHRASE)
    original = setup.seal(b"hello", crypto.ROLE_CONFIG)
    future = (7, b"a later release's slot")
    key = _key(setup)
    with_future = crypto._seal(b"hello", key, crypto.ROLE_CONFIG, [crypto.parse_header(original).slots[0], future])

    reader = crypto.Unlocked(PASSPHRASE)
    payload, header = reader.open(with_future, crypto.ROLE_CONFIG)
    assert future in crypto.parse_header(reader.seal(payload, crypto.ROLE_CONFIG, header)).slots
    rotated = crypto.Unlocked(PASSPHRASE).seal(payload, crypto.ROLE_CONFIG, header)
    assert future not in crypto.parse_header(rotated).slots


def test_a_slot_injected_into_a_file_that_fails_its_tag_is_never_written_forward():
    setup = crypto.Unlocked(PASSPHRASE)
    blob = setup.seal(b"hello", crypto.ROLE_CONFIG)
    slot = crypto.parse_header(blob).slots[0]
    forged = _with_slots(blob, [slot, (7, b"injected")])

    reader = crypto.Unlocked(PASSPHRASE)
    with pytest.raises(crypto.WrongPassphrase):
        reader.open(forged, crypto.ROLE_CONFIG)
    assert reader.key is None
    written = reader.seal(b"next", crypto.ROLE_CONFIG)
    assert (7, b"injected") not in crypto.parse_header(written).slots


def test_a_weaker_slot_is_rewrapped_while_the_passphrase_is_at_hand(monkeypatch):
    monkeypatch.setattr(crypto, "_LOG2_N", 10)
    weak = crypto.Unlocked(PASSPHRASE).seal(b"hello", crypto.ROLE_CONFIG)
    monkeypatch.setattr(crypto, "_LOG2_N", 16)
    reader = crypto.Unlocked(PASSPHRASE)
    payload, header = reader.open(weak, crypto.ROLE_CONFIG)
    assert header.cost == (10, 8, 1)
    assert crypto.parse_header(reader.seal(payload, crypto.ROLE_CONFIG, header)).cost == (16, 8, 1)
    key_only = crypto.Unlocked(key=reader.key)
    assert crypto.parse_header(key_only.seal(payload, crypto.ROLE_CONFIG, header)).cost == (10, 8, 1)


def test_a_key_opens_its_files_without_the_passphrase(monkeypatch):
    setup = crypto.Unlocked(PASSPHRASE)
    blob = setup.seal(b"hello", crypto.ROLE_HISTORY)
    monkeypatch.setattr(crypto, "_derive", lambda *a: pytest.fail("derived"))
    key_only = crypto.Unlocked(key=_key(setup).secret)
    payload, header = key_only.open(blob, crypto.ROLE_HISTORY)
    assert payload == b"hello"
    again = key_only.seal(b"again", crypto.ROLE_HISTORY, header)
    assert crypto.parse_header(again).slots == header.slots
    monkeypatch.undo()
    assert crypto.decrypt(again, PASSPHRASE) == b"again"


def test_another_key_is_stale_and_a_rekeyed_file_isnt_written_back_under_the_old_one():
    setup = crypto.Unlocked(PASSPHRASE)
    blob = setup.seal(b"hello", crypto.ROLE_CONFIG)
    with pytest.raises(crypto.StaleKey):
        crypto.Unlocked(key=os.urandom(32)).open(blob)

    engine = crypto.Unlocked(key=setup.key)
    _, read = engine.open(blob, crypto.ROLE_CONFIG)
    rekeyed = crypto.Unlocked("new passphrase").seal(b"hello", crypto.ROLE_CONFIG, read)
    with pytest.raises(crypto.StaleKey):
        engine.seal(b"edited", crypto.ROLE_CONFIG, crypto.parse_header(rekeyed))


def _legacy(payload: bytes, passphrase: str, log2_n: int = 16) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt, nonce = os.urandom(16), os.urandom(12)
    header = crypto.MAGIC + bytes([1, 1, log2_n, 8, 1]) + salt + nonce
    return header + AESGCM(crypto._derive(passphrase, salt, log2_n, 8, 1)).encrypt(nonce, payload, header)


def test_legacy_files_open_and_are_written_back_in_the_current_layout():
    blob = _legacy(b"from 0.x", PASSPHRASE)
    assert crypto.parse_header(blob).legacy
    assert crypto.decrypt(blob, PASSPHRASE) == b"from 0.x"
    with pytest.raises(crypto.WrongPassphrase):
        crypto.decrypt(blob, "not it")

    setup = crypto.Unlocked(PASSPHRASE)
    payload, header = setup.open(blob, crypto.ROLE_HISTORY)
    written = setup.seal(payload, crypto.ROLE_HISTORY, header)
    assert not crypto.parse_header(written).legacy
    assert crypto.decrypt(written, PASSPHRASE) == b"from 0.x"
    with pytest.raises(crypto.StaleKey):
        crypto.Unlocked(key=setup.key).open(blob)


@pytest.mark.parametrize("name", ["legacy.bin", "current.bin"])
def test_the_layout_is_told_apart_in_fixed_files(name):
    blob = (FIXTURES / name).read_bytes()
    assert crypto.parse_header(blob).legacy == (name == "legacy.bin")
    assert crypto.decrypt(blob, "fixture passphrase") == b"a fixed payload"


def test_a_legacy_file_with_a_low_cost_still_opens(monkeypatch):
    blob = _legacy(b"x", PASSPHRASE, log2_n=10)
    assert crypto.decrypt(blob, PASSPHRASE) == b"x"


def test_derive_ahead_leaves_unreadable_files_to_open(tmp_path):
    setup = crypto.Unlocked(PASSPHRASE)
    setup.derive_ahead(tmp_path / "missing")
    (tmp_path / "plain").write_bytes(b"not a container")
    setup.derive_ahead(tmp_path / "plain")
    crypto.Unlocked(key=os.urandom(32)).derive_ahead(tmp_path / "plain")


def test_derive_ahead_has_the_key_ready_for_open(tmp_path, monkeypatch):
    path = tmp_path / "blob"
    path.write_bytes(crypto.encrypt(b"hello", PASSPHRASE))
    setup = crypto.Unlocked(PASSPHRASE)
    setup.derive_ahead(path)
    for thread in threading.enumerate():
        if thread.name == "youpdated-derive":
            thread.join(timeout=5)
    monkeypatch.setattr(crypto, "_derive", lambda *a: pytest.fail("derived twice"))
    assert setup.open(path.read_bytes())[0] == b"hello"


def test_a_failed_derivation_ahead_prints_nothing(tmp_path, monkeypatch):
    """open reports it; the background thread stays quiet"""
    path = tmp_path / "blob"
    path.write_bytes(crypto.encrypt(b"hello", PASSPHRASE))
    hooked = []
    monkeypatch.setattr(threading, "excepthook", hooked.append)

    def fail(*args):
        raise MemoryError

    monkeypatch.setattr(crypto, "_derive", fail)
    crypto.Unlocked("a passphrase that fails to derive").derive_ahead(path)
    for thread in threading.enumerate():
        if thread.name == "youpdated-derive":
            thread.join(timeout=5)
    assert hooked == []


def test_forget_drops_everything():
    setup = crypto.Unlocked(PASSPHRASE)
    blob = setup.seal(b"hello", crypto.ROLE_CONFIG)
    assert setup.holds_secrets()
    setup.forget()
    assert not setup.holds_secrets()
    with pytest.raises(crypto.EncryptionError, match="a passphrase is required"):
        setup.open(blob)


def test_encrypted_state_stays_under_its_key_across_saves(tmp_path):
    path = tmp_path / "state.sqlite3"
    with State(path, passphrase=PASSPHRASE) as state:
        state.mark_seen([update("v1")])
        state.flush()
        first = _header(path)
        state.mark_seen([update("v2")])
    second = _header(path)

    assert second.key_id == first.key_id and second.slots == first.slots
    with State(path, passphrase=PASSPHRASE) as state:
        assert state.seen_count() == 2
        state.mark_seen([update("v3")])
    assert _header(path).slots == first.slots


def test_a_legacy_history_is_written_back_in_the_current_layout_when_opened(tmp_path):
    path = tmp_path / "state.sqlite3"
    with State(path, passphrase=PASSPHRASE) as state:
        state.mark_seen([update("v1")])
    payload = crypto.decrypt(path.read_bytes(), PASSPHRASE)
    path.write_bytes(_legacy(payload, PASSPHRASE))

    with State(path, passphrase=PASSPHRASE) as state:
        assert state.seen_count() == 1
    assert not _header(path).legacy


def test_encrypted_state_is_not_readable_as_sqlite(tmp_path):
    path = tmp_path / "state.sqlite3"
    with State(path, passphrase=PASSPHRASE) as state:
        state.mark_seen([update("v1")])

    assert b"python/cpython" not in path.read_bytes()
    with sqlite3.connect(path) as conn:
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute("SELECT * FROM seen").fetchall()


def test_encrypted_state_rejects_wrong_passphrase(tmp_path):
    path = tmp_path / "state.sqlite3"
    with State(path, passphrase=PASSPHRASE) as state:
        state.mark_seen([update("v1")])

    with pytest.raises(crypto.EncryptionError, match="wrong passphrase"):
        State(path, passphrase="nope")


def test_encrypted_state_refuses_plaintext_database(tmp_path):
    path = tmp_path / "state.sqlite3"
    State(path).close()  # plain SQLite file

    with pytest.raises(crypto.EncryptionError, match="not encrypted"):
        State(path, passphrase=PASSPHRASE)


def test_read_only_run_leaves_the_file_alone(tmp_path):
    path = tmp_path / "state.sqlite3"
    with State(path, passphrase=PASSPHRASE) as state:
        state.mark_seen([update("v1")])
    before = path.read_bytes()

    with State(path, passphrase=PASSPHRASE) as state:
        state.seen_count()
    assert path.read_bytes() == before


# CLI


def test_encrypt_then_check_then_decrypt(tmp_path, monkeypatch, capsys):
    config = tmp_path / "youpdated.yaml"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    state = tmp_path / "state.sqlite3"
    State(state).close()
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)

    args = ["-c", str(config), "--state", str(state)]
    assert main(["encrypt", *args]) == 0
    assert crypto.is_encrypted_file(config)
    assert crypto.is_encrypted_file(state)

    # `check --test` unlocks the config without sending anything or rewriting state.
    frozen = state.read_bytes()
    assert main(["check", "--test", *args]) == 0
    assert state.read_bytes() == frozen

    assert main(["decrypt", *args]) == 0
    assert not crypto.is_encrypted_file(config)
    assert not crypto.is_encrypted_file(state)
    assert "sources" in config.read_text(encoding="utf-8")


def test_set_encrypted_alias(tmp_path, monkeypatch):
    config = tmp_path / "youpdated.yaml"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)

    assert main(["set-encrypted", "-c", str(config), "--state", str(tmp_path / "s")]) == 0
    assert crypto.is_encrypted_file(config)


def test_encrypt_is_idempotent(tmp_path, monkeypatch, capsys):
    config = tmp_path / "youpdated.yaml"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    args = ["-c", str(config), "--state", str(tmp_path / "s")]

    assert main(["encrypt", *args]) == 0
    blob = config.read_bytes()
    assert main(["encrypt", *args]) == 0
    assert config.read_bytes() == blob  # already locked, left untouched
    assert "Already encrypted" in capsys.readouterr().out


def test_encrypt_refuses_a_mismatched_passphrase(tmp_path, monkeypatch, capsys):
    """A half-converted setup must end up under a single passphrase."""
    config = tmp_path / "youpdated.yaml"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    state = tmp_path / "state.sqlite3"
    State(state).close()
    args = ["-c", str(config), "--state", str(state)]

    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["encrypt", "-c", str(config), "--state", str(tmp_path / "other")]) == 0

    monkeypatch.setenv(crypto.PASSPHRASE_ENV, "a different one")
    assert main(["encrypt", *args]) == 1
    assert "Encryption error" in capsys.readouterr().out
    assert not crypto.is_encrypted_file(state)  # nothing written under the wrong key


def test_decrypt_with_wrong_passphrase_changes_nothing(tmp_path, monkeypatch):
    config = tmp_path / "youpdated.yaml"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    state = tmp_path / "state.sqlite3"
    State(state).close()
    args = ["-c", str(config), "--state", str(state)]

    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["encrypt", *args]) == 0
    before = (config.read_bytes(), state.read_bytes())

    monkeypatch.setenv(crypto.PASSPHRASE_ENV, "nope")
    assert main(["decrypt", *args]) == 1
    assert (config.read_bytes(), state.read_bytes()) == before


def test_init_encrypt_never_writes_plaintext(tmp_path, monkeypatch):
    """The starter config is encrypted from the first byte, not written then converted."""
    config = tmp_path / "youpdated.yaml"
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)

    assert main(["init", "--encrypt", "-c", str(config)]) == 0
    assert crypto.is_encrypted_file(config)
    if os.name == "posix":
        assert stat.S_IMODE(config.stat().st_mode) == 0o600
    assert b"sources" not in config.read_bytes()

    # And it is the starter config once unlocked.
    assert crypto.decrypt(config.read_bytes(), PASSPHRASE).decode("utf-8") == INIT_CONFIG


def test_init_encrypt_respects_force(tmp_path, monkeypatch, capsys):
    config = tmp_path / "youpdated.yaml"
    config.write_text("sources:\n  npm: [express]\n", encoding="utf-8")
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)

    assert main(["init", "--encrypt", "-c", str(config)]) == 1
    assert "already exists" in capsys.readouterr().out
    assert not crypto.is_encrypted_file(config)

    assert main(["init", "--encrypt", "--force", "-c", str(config)]) == 0
    assert crypto.is_encrypted_file(config)


def test_init_encrypt_without_the_backend_writes_nothing(tmp_path, monkeypatch, capsys):
    config = tmp_path / "youpdated.yaml"
    monkeypatch.setattr(crypto, "_aesgcm", _no_backend)

    assert main(["init", "--encrypt", "-c", str(config)]) == 1
    assert not config.exists(), "a half-made setup is worse than none"


def test_plain_init_is_unchanged(tmp_path):
    config = tmp_path / "youpdated.yaml"
    assert main(["init", "-c", str(config)]) == 0
    assert config.read_text(encoding="utf-8") == INIT_CONFIG


def test_missing_backend_reports_the_install_hint(tmp_path, monkeypatch, capsys):
    """No passphrase prompt, and Rich must not eat the `[encryption]` extra as markup."""
    config = tmp_path / "youpdated.yaml"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    monkeypatch.setattr(crypto, "_aesgcm", _no_backend)

    assert main(["encrypt", "-c", str(config), "--state", str(tmp_path / "s")]) == 1
    out = " ".join(capsys.readouterr().out.split())
    assert "youpdated extras install encryption" in out and extras.display(["cryptography>=42.0"]) in out
    assert not crypto.is_encrypted_file(config)


def test_decrypt_when_nothing_is_encrypted(tmp_path, monkeypatch, capsys):
    config = tmp_path / "youpdated.yaml"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)

    assert main(["decrypt", "-c", str(config), "--state", str(tmp_path / "s")]) == 0
    assert config.read_text(encoding="utf-8") == EXAMPLE_CONFIG


# `youpdated passphrase`


def _encrypted_setup(tmp_path, monkeypatch) -> tuple[Path, Path]:
    config, state = tmp_path / "youpdated.yaml", tmp_path / "state.sqlite3"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    with State(state) as history:
        history.mark_seen([update("v1")])
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    assert main(["encrypt", "-c", str(config), "--state", str(state)]) == 0
    return config, state


def _typed(monkeypatch, passphrase: str) -> None:
    import getpass

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": passphrase)


def _key_ids(*paths: Path) -> set[bytes]:
    found = {_header(p).key_id for p in paths}
    assert None not in found
    return {key_id for key_id in found if key_id is not None}


def test_encrypt_puts_the_config_and_history_under_one_key(tmp_path, monkeypatch):
    config, state = _encrypted_setup(tmp_path, monkeypatch)
    assert len(_key_ids(config, state)) == 1
    assert _header(config).role == crypto.ROLE_CONFIG
    assert _header(state).role == crypto.ROLE_HISTORY


def test_passphrase_makes_a_new_key_by_default(tmp_path, monkeypatch, capsys):
    config, state = _encrypted_setup(tmp_path, monkeypatch)
    backup = config.read_bytes()
    before = _key_ids(config, state)
    _typed(monkeypatch, "a new passphrase")

    assert main(["passphrase", "-c", str(config), "--state", str(state)]) == 0
    after = _key_ids(config, state)
    assert len(after) == 1 and after != before
    assert "can no longer give the key" in " ".join(capsys.readouterr().out.split())
    load_config(config, passphrase="a new passphrase")
    with pytest.raises(ConfigError, match="wrong passphrase"):
        load_config(config, passphrase=PASSPHRASE)
    assert crypto.decrypt(backup, PASSPHRASE)
    with State(state, passphrase="a new passphrase") as history:
        assert history.seen_count() == 1


def test_passphrase_keep_key_keeps_remembered_keys_working(tmp_path, monkeypatch, capsys):
    config, state = _encrypted_setup(tmp_path, monkeypatch)
    before = _key_ids(config, state)
    _typed(monkeypatch, "a new passphrase")

    assert main(["passphrase", "--keep-key", "-c", str(config), "--state", str(state)]) == 0
    assert _key_ids(config, state) == before
    assert "still opens with the old passphrase" in " ".join(capsys.readouterr().out.split())
    load_config(config, passphrase="a new passphrase")
    with pytest.raises(ConfigError, match="wrong passphrase"):
        load_config(config, passphrase=PASSPHRASE)


def test_passphrase_changes_neither_file_when_the_history_cant_be_written(tmp_path, monkeypatch):
    config, state = _encrypted_setup(tmp_path, monkeypatch)
    before = (config.read_bytes(), state.read_bytes())
    _typed(monkeypatch, "a new passphrase")
    _rename_fails_for(monkeypatch, state.resolve())

    assert main(["passphrase", "-c", str(config), "--state", str(state)]) == 1
    assert (config.read_bytes(), state.read_bytes()) == before
    load_config(config, passphrase=PASSPHRASE)
    with State(state, passphrase=PASSPHRASE) as history:
        assert history.seen_count() == 1


def test_encrypt_changes_neither_file_when_the_history_cant_be_written(tmp_path, monkeypatch):
    config, state = tmp_path / "youpdated.yaml", tmp_path / "state.sqlite3"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    with State(state) as history:
        history.mark_seen([update("v1")])
    before = (config.read_bytes(), state.read_bytes())
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    _rename_fails_for(monkeypatch, state.resolve())

    assert main(["encrypt", "-c", str(config), "--state", str(state)]) == 1
    assert (config.read_bytes(), state.read_bytes()) == before
    assert not crypto.is_encrypted_file(config) and not crypto.is_encrypted_file(state)


def test_decrypt_changes_neither_file_when_the_history_cant_be_written(tmp_path, monkeypatch):
    config, state = _encrypted_setup(tmp_path, monkeypatch)
    before = (config.read_bytes(), state.read_bytes())
    _rename_fails_for(monkeypatch, state.resolve())

    assert main(["decrypt", "-c", str(config), "--state", str(state)]) == 1
    assert (config.read_bytes(), state.read_bytes()) == before
    load_config(config, passphrase=PASSPHRASE)


def test_passphrase_keep_key_says_a_legacy_setup_had_no_key_to_keep(tmp_path, monkeypatch, capsys):
    config, state = tmp_path / "youpdated.yaml", tmp_path / "state.sqlite3"
    config.write_bytes(_legacy(EXAMPLE_CONFIG.encode("utf-8"), PASSPHRASE))
    monkeypatch.setenv(crypto.PASSPHRASE_ENV, PASSPHRASE)
    _typed(monkeypatch, "a new passphrase")

    assert main(["passphrase", "--keep-key", "-c", str(config), "--state", str(state)]) == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "There was no key to keep" in out and "The key was kept the same" not in out
    assert len(_key_ids(config)) == 1
    load_config(config, passphrase="a new passphrase")


def test_passphrase_rotate_only_keeps_the_passphrase(tmp_path, monkeypatch):
    config, state = _encrypted_setup(tmp_path, monkeypatch)
    before = _key_ids(config, state)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)

    assert main(["passphrase", "--rotate-only", "-c", str(config), "--state", str(state)]) == 0
    assert _key_ids(config, state) != before
    load_config(config, passphrase=PASSPHRASE)


def test_a_new_passphrase_is_never_read_from_the_environment(tmp_path, monkeypatch, capsys):
    config, state = _encrypted_setup(tmp_path, monkeypatch)
    blobs = config.read_bytes(), state.read_bytes()
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)

    assert main(["passphrase", "-c", str(config), "--state", str(state)]) == 1
    assert "typed on a terminal" in " ".join(capsys.readouterr().out.split())
    assert (config.read_bytes(), state.read_bytes()) == blobs


def test_passphrase_on_a_plain_setup_says_so(tmp_path, capsys):
    config = tmp_path / "youpdated.yaml"
    config.write_text(EXAMPLE_CONFIG, encoding="utf-8")
    assert main(["passphrase", "-c", str(config), "--state", str(tmp_path / "s")]) == 1
    assert "Nothing is encrypted" in capsys.readouterr().out


def test_migrate_rewrites_a_legacy_setup_under_one_key(tmp_path):
    from youpdated import migrate as migration
    from youpdated.config import CONFIG_FORMAT

    config, state = tmp_path / "youpdated.yaml", tmp_path / "state.sqlite3"
    text = f"about:\n  version: {CONFIG_FORMAT}\n" + INIT_CONFIG
    with State(state) as history:
        history.mark_seen([update("v1")])
    image = state.read_bytes()
    config.write_bytes(_legacy(text.encode(), PASSPHRASE))
    state.write_bytes(_legacy(image, PASSPHRASE))

    found = migration.plan(config, state, name=None, passphrase=PASSPHRASE, move=False)
    assert migration.REENCRYPT in found.config_changes and migration.REENCRYPT in found.history_changes
    migration.apply(found)

    assert not _header(config).legacy and not _header(state).legacy
    assert len(_key_ids(config, state)) == 1
    assert load_config(config, passphrase=PASSPHRASE, allow_empty=True)
    again = migration.plan(config, state, name=None, passphrase=PASSPHRASE, move=False)
    assert not again.needed
