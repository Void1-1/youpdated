"""Passphrase encryption for the config file and the state database.

Encrypts whole files with AES-256-GCM. Nothing written in plaintext: the config is parsed from a decrypted buffer and
the SQLite database is deserialized into memory, so no readable copy on disk even mid-run.

Container layout
    b"YOUPDENC"   8   magic, also how `is_encrypted` recognizes a file
    version       1   container version, currently 1
    kdf           1   KDF id, currently 1 (scrypt)
    log2_n        1   scrypt cost, 2**log2_n
    r             1   scrypt block size
    p             1   scrypt parallelism
    salt         16
    nonce        12
    ciphertext  ...   AES-256-GCM over the payload, 16-byte tag appended

Importable on its own: ``from youpdated import crypto``. Everything in ``__all__`` is a
supported surface, the container format included.
"""

from __future__ import annotations

import getpass
import hashlib
import os
import sys
import tempfile
import threading
from concurrent.futures import Future
from contextlib import suppress
from pathlib import Path

from .errors import YoupdatedError

__all__ = [
    "EncryptionError",
    "KeyCache",
    "MAGIC",
    "PASSPHRASE_ENV",
    "VERSION",
    "WrongPassphrase",
    "available",
    "cache_keys",
    "decrypt",
    "derive_ahead",
    "encrypt",
    "is_encrypted",
    "is_encrypted_file",
    "prompt_passphrase",
    "require_backend",
    "salt_of",
    "write_private",
]

MAGIC = b"YOUPDENC"
VERSION = 1
KDF_SCRYPT = 1

_SALT_LEN = 16
_NONCE_LEN = 12
_KEY_LEN = 32
_HEADER_LEN = len(MAGIC) + 5 + _SALT_LEN + _NONCE_LEN

# ~0.2s and ~67 MB to derive a key. Raising log2_n stays readable by older versions b/c the cost is stored in the header,
# up to _MAX_WORK.
_LOG2_N = 16
_R = 8
_P = 1
_MAX_WORK = 16 * (1 << _LOG2_N) * _R * _P

PASSPHRASE_ENV = "YOUPDATED_PASSPHRASE"

_INSTALL_HINT = (
    "encryption needs the `cryptography` package. Install it with "
    "`pip install youpdated[encryption]`."
)


class EncryptionError(YoupdatedError):
    """Raised with a message for the user."""


class WrongPassphrase(EncryptionError):
    """The passphrase doesn't open the file, or the file was modified"""


def _aesgcm():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        raise EncryptionError(_INSTALL_HINT) from exc
    return AESGCM


def require_backend() -> None:
    """Raise the install hint"""
    _aesgcm()


def available() -> bool:
    """Whether encryption can be used in this environment."""
    try:
        require_backend()
    except EncryptionError:
        return False
    return True


def _derive(passphrase: str, salt: bytes, log2_n: int, r: int, p: int) -> bytes:
    n = 1 << log2_n
    # OpenSSL's default memory ceiling is  below what n=2**16 needs, so ask for
    # the working set plus a little slack.
    maxmem = 128 * n * r + (1 << 20)
    try:
        return hashlib.scrypt(
            passphrase.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=_KEY_LEN,
            maxmem=maxmem,
        )
    except ValueError as exc:
        raise EncryptionError(f"cannot derive key: {exc}") from exc


class KeyCache:
    """Keys derived in a long-lived process"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._keys: dict[tuple[str, bytes, int, int, int], bytes] = {}
        # salt to encrypt with, per passphrase
        self._salts: dict[str, bytes] = {}

    def key(self, passphrase: str, salt: bytes, log2_n: int, r: int, p: int) -> bytes:
        entry = (passphrase, salt, log2_n, r, p)
        with self._lock:
            key = self._keys.get(entry)
        if key is None:
            key = _derive(passphrase, salt, log2_n, r, p)
            with self._lock:
                self._keys[entry] = key
        return key

    def salt(self, passphrase: str) -> bytes | None:
        with self._lock:
            return self._salts.get(passphrase)

    def remember(self, passphrase: str, salt: bytes, log2_n: int, r: int, p: int) -> None:
        """``salt`` worked for ``passphrase``. encrypt with it from now on"""
        if (log2_n, r, p) == (_LOG2_N, _R, _P):
            with self._lock:
                self._salts.setdefault(passphrase, salt)

    def clear(self) -> None:
        with self._lock:
            self._keys.clear()
            self._salts.clear()


# Off for CLI
_cache: KeyCache | None = None


def cache_keys(enabled: bool = True) -> None:
    """Keep derived keys in memory for the rest of the process"""
    global _cache
    if _cache is not None:
        _cache.clear()
    _cache = KeyCache() if enabled else None


def _key(passphrase: str, salt: bytes, log2_n: int, r: int, p: int) -> bytes:
    """The API's :class:`KeyCache` when it's on, otherwise the keys this run derived"""
    cache = _cache
    if cache is not None:
        return cache.key(passphrase, salt, log2_n, r, p)
    return _run_key(passphrase, salt, log2_n, r, p)


def is_encrypted(blob: bytes) -> bool:
    return blob[: len(MAGIC)] == MAGIC


def is_encrypted_file(path: str | Path) -> bool:
    """if the file exists and carries the container magic"""
    try:
        with open(path, "rb") as handle:
            return handle.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


def encrypt(payload: bytes, passphrase: str, *, salt: bytes | None = None) -> bytes:
    """Seal ``payload``. fresh nonce every call; fresh salt unless one is given"""
    if not passphrase:
        raise EncryptionError("passphrase must not be empty")
    cache = _cache
    if salt is None:
        # In the API's process, the salt this passphrase last opened a file with
        salt = (cache.salt(passphrase) if cache is not None else None) or os.urandom(_SALT_LEN)
    elif len(salt) != _SALT_LEN:
        raise EncryptionError(f"salt must be {_SALT_LEN} bytes")
    aesgcm = _aesgcm()
    nonce = os.urandom(_NONCE_LEN)
    header = MAGIC + bytes([VERSION, KDF_SCRYPT, _LOG2_N, _R, _P]) + salt + nonce
    key = _key(passphrase, salt, _LOG2_N, _R, _P)
    if cache is not None:
        cache.remember(passphrase, salt, _LOG2_N, _R, _P)
    return header + aesgcm(key).encrypt(nonce, payload, header)


def _header(blob: bytes) -> tuple[bytes, bytes, bytes, int, int, int]:
    """``(header, salt, nonce, log2_n, r, p)`` of a container, checked"""
    if not is_encrypted(blob):
        raise EncryptionError("not an encrypted Youpdated file")
    if len(blob) < _HEADER_LEN:
        raise EncryptionError("encrypted file is truncated")

    version, kdf, log2_n, r, p = blob[len(MAGIC) : len(MAGIC) + 5]
    if version != VERSION:
        raise EncryptionError(
            f"encrypted with container version {version}, this build understands {VERSION}. "
            "Upgrade youpdated."
        )
    if kdf != KDF_SCRYPT:
        raise EncryptionError(f"unknown key derivation id {kdf}. Upgrade youpdated.")
    if not 1 <= log2_n <= 24 or r < 1 or p < 1:
        raise EncryptionError("encrypted file has invalid key derivation parameters")
    if (1 << log2_n) * r * p > _MAX_WORK:
        raise EncryptionError(
            "encrypted file asks for a key derivation cost above what this build allows"
        )

    header = blob[:_HEADER_LEN]
    nonce = blob[_HEADER_LEN - _NONCE_LEN : _HEADER_LEN]
    salt = blob[_HEADER_LEN - _NONCE_LEN - _SALT_LEN : _HEADER_LEN - _NONCE_LEN]
    return header, salt, nonce, log2_n, r, p


def salt_of(blob: bytes) -> bytes:
    """The salt a container was sealed with"""
    return _header(blob)[1]


def decrypt(blob: bytes, passphrase: str) -> bytes:
    """Recover the payload, or raise EncryptionError for a bad passphrase or tampering"""
    header, salt, nonce, log2_n, r, p = _header(blob)
    aesgcm = _aesgcm()
    key = _key(passphrase, salt, log2_n, r, p)
    try:
        payload = aesgcm(key).decrypt(nonce, blob[_HEADER_LEN:], header)
    except Exception as exc:  # InvalidTag, and anything else the backend raises
        raise WrongPassphrase("wrong passphrase, or the file has been modified") from exc
    cache = _cache
    if cache is not None:
        cache.remember(passphrase, salt, log2_n, r, p)
    return payload


def derive_ahead(path: str | Path, passphrase: str) -> None:
    """Start deriving the key for the file at ``path`` in the background"""
    try:
        with open(path, "rb") as handle:
            _, salt, _, log2_n, r, p = _header(handle.read(_HEADER_LEN))
    except (OSError, EncryptionError):
        return
    if not passphrase:
        return
    def derive() -> None:
        # A failure is raised again, cleanly, by the decrypt that waits
        with suppress(BaseException):
            _key(passphrase, salt, log2_n, r, p)

    threading.Thread(target=derive, daemon=True, name="youpdated-derive").start()


_KEYS_KEPT = 8
_keys: dict[tuple[str, bytes, int, int, int], Future] = {}
_keys_lock = threading.Lock()


def _run_key(passphrase: str, salt: bytes, log2_n: int, r: int, p: int) -> bytes:
    entry = (passphrase, salt, log2_n, r, p)
    with _keys_lock:
        future = _keys.get(entry)
        owner = future is None
        if owner:
            future = _keys[entry] = Future()
            while len(_keys) > _KEYS_KEPT:
                del _keys[next(iter(_keys))]
    if owner:
        try:
            future.set_result(_derive(passphrase, salt, log2_n, r, p))
        except BaseException as exc:
            with _keys_lock:
                if _keys.get(entry) is future:
                    del _keys[entry]
            future.set_exception(exc)
    return future.result()


def write_private(path: str | Path, blob: bytes) -> None:
    """Replace `path` with `blob` atomically, owner-readable only.

    "Owner-readable only" holds on POSIX. Windows has no permission bits: the mode is
    ignored beyond the read-only flag and access follows the ACL inherited from the
    parent directory.

    A symlink is kept, and the file it points to is replaced: replacing the link itself
    would leave the old contents, plaintext for `encrypt`, at its target.
    """
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp: str | None = None
    try:
        try:
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
            with os.fdopen(fd, "wb") as handle:
                handle.write(blob)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        except BaseException:
            if tmp is not None:
                with suppress(OSError):
                    os.unlink(tmp)
            raise
    except OSError as exc:
        raise EncryptionError(f"cannot write {path}: {exc}") from exc


def passphrase_env(name: str) -> str:
    """The variable holding a named config's passphrase: ``work-stuff`` -> YOUPDATED_PASSPHRASE_WORK_STUFF"""
    return f"{PASSPHRASE_ENV}_{name.upper().replace('-', '_')}"


def is_passphrase_env(variable: str) -> bool:
    """``YOUPDATED_PASSPHRASE``, or a named config's"""
    variable = variable.upper()
    return variable == PASSPHRASE_ENV or variable.startswith(f"{PASSPHRASE_ENV}_")


def prompt_passphrase(
    prompt: str = "Passphrase: ", *, confirm: bool = False, name: str | None = None
) -> str:
    """Read a passphrase from the environment, else from the terminal.

    The environment allows cron jobs and scripts. For a named config its own variable comes first,
    so `check --all-configs` can unlock configs with different passphrases.
    """
    if name == "default":
        name = None
    names = ([passphrase_env(name)] if name else []) + [PASSPHRASE_ENV]
    for variable in names:
        from_env = os.environ.get(variable)
        if from_env:
            return from_env
    if name:
        prompt = f"{prompt.removesuffix(': ')} for `{name}`: "

    if not sys.stdin.isatty():
        raise EncryptionError(
            "a passphrase is required but there is no terminal to ask on. "
            f"Set ${names[0]} instead."
        )

    try:
        passphrase = getpass.getpass(prompt)
        if not passphrase:
            raise EncryptionError("passphrase must not be empty")
        if confirm and getpass.getpass("Confirm passphrase: ") != passphrase:
            raise EncryptionError("passphrases did not match")
    except (EOFError, KeyboardInterrupt) as exc:
        raise EncryptionError("canceled") from exc
    return passphrase
