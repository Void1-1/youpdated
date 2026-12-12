"""Where the CLI finds what unlocks a setup before asking for the passphrase

A setup's files are under a random key the passphrase wraps (:mod:`crypto`). The key can stand in for the
passphrase: from the OS keystore (`youpdated keystore add`, with the ``youpdated[keyring]`` extra) or from a keyfile
(`youpdated keystore export`, named by ``$YOUPDATED_KEYFILE``) for unattended runs. Either holds the key, never the
passphrase, and stops working when `youpdated passphrase` makes a new key.

Youpdated never writes a keyfile itself: `export` prints it, and where it's kept is up to whoever redirects it.
"""

from __future__ import annotations

import base64
import os
import stat
import sys
from pathlib import Path
from typing import Any

from . import crypto

SERVICE = "youpdated-cli"
KEYFILE_ENV = "YOUPDATED_KEYFILE"
# Read the keystore without a terminal
KEYRING_ENV = "YOUPDATED_KEYRING"
KEYFILE_HEADER = "youpdated-key 1"


def install_hint() -> str:
    from .extras import install_hint

    return install_hint("keyring", "the OS keystore needs the `keyring` package")


def keyfile_env(name: str | None) -> str:
    """``YOUPDATED_KEYFILE``, or a named config's: ``work-stuff`` -> YOUPDATED_KEYFILE_WORK_STUFF"""
    if name in (None, "default"):
        return KEYFILE_ENV
    return f"{KEYFILE_ENV}_{name.upper().replace('-', '_')}"


def is_unlocking_env(variable: str) -> bool:
    """A variable that unlocks a setup: kept out of commands Youpdated runs"""
    variable = variable.upper()
    return crypto.is_passphrase_env(variable) or variable == KEYRING_ENV or (
        variable == KEYFILE_ENV or variable.startswith(f"{KEYFILE_ENV}_")
    )


# keyring


def _keyring() -> Any:
    """The OS keystore, refusing anything that would store the key in a plain file"""
    try:
        import keyring
        from keyring.backends import fail
    except ImportError as exc:
        raise crypto.EncryptionError(install_hint()) from exc
    backend = keyring.get_keyring()
    module = type(backend).__module__
    if (
        isinstance(backend, fail.Keyring)
        or module.startswith("keyrings.alt")
        or getattr(backend, "priority", 0) < 1
    ):
        raise crypto.EncryptionError(
            f"no secure OS keystore to keep the key in ({type(backend).__name__}). "
            f"Use a keyfile instead: `youpdated keystore export > FILE`, then ${KEYFILE_ENV}=FILE"
        )
    return keyring


def keyring_installed() -> bool:
    try:
        import keyring  # noqa: F401
    except ImportError:
        return False
    return True


def store(key: crypto.Key) -> None:
    _keyring().set_password(SERVICE, key.key_id.hex(), base64.b64encode(key.secret).decode("ascii"))


def stored(key_id: bytes) -> bytes | None:
    value = _keyring().get_password(SERVICE, key_id.hex())
    if not value:
        return None
    try:
        return base64.b64decode(value, validate=True)
    except ValueError:
        return None


def remove(key_id: bytes) -> bool:
    """False if there's nothing to remove"""
    keyring = _keyring()
    from keyring.errors import PasswordDeleteError

    try:
        keyring.delete_password(SERVICE, key_id.hex())
    except PasswordDeleteError:
        return False
    return True


def forget(key_id: bytes | None) -> bool:
    """Remove a key that no longer opens anything, if there's a keystore to remove it from"""
    if key_id is None or not keyring_installed():
        return False
    try:
        return remove(key_id)
    except Exception:
        return False


# keyfiles


def keyfile_text(key: crypto.Key) -> str:
    return f"{KEYFILE_HEADER}\n{base64.b64encode(key.secret).decode('ascii')}\n"


def read_keyfile(path: Path) -> bytes:
    try:
        lines = path.read_text(encoding="ascii").split()
        mode = path.stat().st_mode
    except (OSError, UnicodeDecodeError) as exc:
        raise crypto.EncryptionError(f"can't read the keyfile {path}: {exc}") from exc
    if lines[:2] != KEYFILE_HEADER.split() or len(lines) != 3:
        raise crypto.EncryptionError(f"{path} isn't a keyfile from `youpdated keystore export`")
    try:
        secret = base64.b64decode(lines[2], validate=True)
    except ValueError:
        secret = b""
    if len(secret) != 32:
        raise crypto.EncryptionError(f"{path} isn't a keyfile from `youpdated keystore export`")
    if os.name == "posix" and mode & (stat.S_IRWXG | stat.S_IRWXO):
        print(f"youpdated: warning: other users can read the keyfile {path}; `chmod 600` it", file=sys.stderr)
    return secret


# finding what unlocks a setup


def key_id_of(*paths: Path | None) -> bytes | None:
    """The key the first of ``paths`` in the current layout is under"""
    for path in paths:
        if path is None:
            continue
        try:
            header = crypto.header_of(path)
        except crypto.EncryptionError:
            continue
        if header is not None and not header.legacy:
            return header.key_id
    return None


def unlock(name: str | None, *paths: Path | None) -> crypto.Unlocked:
    """What opens the setup of config ``name``, whose files are ``paths`` (the config first)

    In order: passphrase variable, keyfile variable, shared ones, OS keystore, then the terminal prompt
    """
    if name == "default":
        name = None
    key_id = key_id_of(*paths)
    stale: str | None = None
    for passphrase_var, keyfile_var in (
        *([(crypto.passphrase_env(name), keyfile_env(name))] if name else []),
        (crypto.PASSPHRASE_ENV, KEYFILE_ENV),
    ):
        if os.environ.get(passphrase_var):
            return crypto.Unlocked(os.environ[passphrase_var])
        keyfile = os.environ.get(keyfile_var)
        if keyfile:
            secret = read_keyfile(Path(keyfile).expanduser())
            if key_id is None or crypto.Key(secret).key_id == key_id:
                return crypto.Unlocked(key=secret)
            stale = f"the keyfile in ${keyfile_var} is for another key: `youpdated passphrase` made a new one"

    interactive = crypto.stdin_is_terminal()
    if key_id is not None and keyring_installed() and (interactive or os.environ.get(KEYRING_ENV) == "1"):
        try:
            secret = stored(key_id)
        except crypto.EncryptionError:
            secret = None
        if secret is not None and crypto.Key(secret).key_id == key_id:
            return crypto.Unlocked(key=secret)

    if stale is not None and not interactive:
        variable = crypto.passphrase_env(name) if name else crypto.PASSPHRASE_ENV
        raise crypto.EncryptionError(f"{stale}. Export it again, or set ${variable}")
    return crypto.Unlocked(crypto.prompt_passphrase(name=name))
