"""Passphrase encryption for the config file and the state database.

Encrypts whole files with AES-256-GCM. Nothing written in plaintext: the config is parsed from a decrypted buffer and
the SQLite database is deserialized into memory, so no readable copy on disk even mid-run.

Each setup has a random master key. The passphrase wraps that key, in a slot in each file's header, so the key can be
remembered (by the apps, or a keystore) without the passphrase, and backups can open with just the passphrase.

Container layout (integers big-endian; everything before the ciphertext is the payload's AAD)
    b"YOUPDENC"   8   magic, also how `is_encrypted` recognizes a file
    version       1   container version, currently 1
    role          1   what the payload is: 0 data, 1 config, 2 history (3 reserved)
    key_id        8   names the master key: HKDF(master, info="youpdated/key-id")
    file_salt    16   fresh every write. The payload key is HKDF(master, file_salt, "youpdated/file" + role)
    slot_count    1   1 to 16
    slots       ...   type 1 | length 2 | body. Exactly one passphrase slot (type 1), first; other types are kept
    nonce        12
    ciphertext  ...   AES-256-GCM over the payload, 16-byte tag appended

Passphrase slot body (80 bytes)
    kdf 1 (1 = scrypt) | log2_n 1 | r 1 | p 1 | salt 16 | nonce 12 | the master key, AES-256-GCM wrapped 48

youpdated 0.x wrote a legacy layout with the same magic and version byte: a key derived from the passphrase for each
file. It's identified by shape, read until v1.0.0, and rewritten in this layout the next time the file is written.

Importable separately: ``from youpdated import crypto``. The names in ``__all__`` are library API like
``youpdated.__all__`` (docs/library.md), as docs/encryption.md describes them: ``encrypt(payload, passphrase)``,
``decrypt(blob, passphrase)``, and the rest. Any other argument or name is internal.

Containers follow the history files' rule: one written by any 1.x opens in every later 1.x version. A later release may
write a newer container version, which an older release refuses with an ``EncryptionError``. ``VERSION`` is the
version this release writes.
"""

from __future__ import annotations

import getpass
import hashlib
import hmac
import os
import sys
import tempfile
import threading
from concurrent.futures import Future
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .errors import YoupdatedError

# Library API, pinned by tests/test_crypto.py. `Unlocked` and the rest are internal
__all__ = [
    "EncryptionError",
    "MAGIC",
    "PASSPHRASE_ENV",
    "VERSION",
    "WrongPassphrase",
    "available",
    "decrypt",
    "encrypt",
    "is_encrypted",
    "is_encrypted_file",
    "prompt_passphrase",
    "require_backend",
    "write_private",
]

MAGIC = b"YOUPDENC"
VERSION = 1
KDF_SCRYPT = 1

ROLE_DATA = 0
ROLE_CONFIG = 1
ROLE_HISTORY = 2
# 3 is reserved for a write-only history for checks
_ROLES = {ROLE_DATA: "data", ROLE_CONFIG: "config", ROLE_HISTORY: "history"}

SLOT_PASSPHRASE = 1

_SALT_LEN = 16
_NONCE_LEN = 12
_KEY_LEN = 32
_TAG_LEN = 16
_KEY_ID_LEN = 8
_MAX_SLOTS = 16
_MAX_SLOT_LEN = 1024
# magic, version, role, key_id, file_salt
_FIXED_LEN = len(MAGIC) + 2 + _KEY_ID_LEN + _SALT_LEN
_PASSPHRASE_SLOT_LEN = 4 + _SALT_LEN + _NONCE_LEN + _KEY_LEN + _TAG_LEN
_MAX_HEADER_LEN = _FIXED_LEN + 1 + _MAX_SLOTS * (3 + _MAX_SLOT_LEN) + _NONCE_LEN

# Legacy layout: magic, version, kdf, log2_n, r, p, salt, nonce
_LEGACY_HEADER_LEN = len(MAGIC) + 5 + _SALT_LEN + _NONCE_LEN

# ~0.2s and ~67 MB to derive a key. Raising log2_n stays readable by older versions b/c the cost is stored in the slot,
# up to _MAX_WORK.
_LOG2_N = 16
_R = 8
_P = 1
_MAX_WORK = 16 * (1 << _LOG2_N) * _R * _P

PASSPHRASE_ENV = "YOUPDATED_PASSPHRASE"


def _install_hint() -> str:
    """The command that adds `cryptography` to the install that's running"""
    from .extras import install_hint

    return install_hint("encryption", "encryption needs the `cryptography` package")


class EncryptionError(YoupdatedError):
    """Raised with a message for the user."""


class WrongPassphrase(EncryptionError):
    """The passphrase doesn't open the file, or the file was modified"""


class StaleKey(WrongPassphrase):
    """A stored key doesn't open the file: it was re-keyed (`youpdated passphrase`), or replaced"""


def _aesgcm():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError as exc:
        raise EncryptionError(_install_hint()) from exc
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


def _hkdf(key: bytes, salt: bytes, info: bytes) -> bytes:
    """RFC 5869 HKDF-SHA256 for one 32-byte output, from the stdlib so naming a key needs no backend"""
    prk = hmac.new(salt, key, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()


def _check_cost(log2_n: int, r: int, p: int) -> None:
    if not 1 <= log2_n <= 24 or r < 1 or p < 1:
        raise EncryptionError("encrypted file has invalid key derivation parameters")
    if (1 << log2_n) * r * p > _MAX_WORK:
        raise EncryptionError("encrypted file asks for a key derivation cost above what this build allows")


@dataclass(frozen=True)
class Key:
    """A setup's master key"""

    secret: bytes = field(repr=False)
    key_id: bytes = field(init=False)

    def __post_init__(self) -> None:
        if len(self.secret) != _KEY_LEN:
            raise EncryptionError(f"a key is {_KEY_LEN} bytes, not {len(self.secret)}")
        object.__setattr__(self, "key_id", _hkdf(self.secret, b"", b"youpdated/key-id")[:_KEY_ID_LEN])


Slot = tuple[int, bytes]


@dataclass(frozen=True)
class Header:
    """A container's header, checked"""

    legacy: bool
    # None for legacy
    role: int | None
    key_id: bytes | None
    # (type, body), the passphrase slot first. Legacy: one entry holding the salt
    slots: tuple[Slot, ...]
    # scrypt's (log2_n, r, p), from the passphrase slot or the legacy header
    cost: tuple[int, int, int]
    # Everything before the ciphertext: the AAD
    raw: bytes

    @property
    def salt(self) -> bytes:
        """The passphrase's scrypt salt"""
        body = self.slots[0][1]
        return body if self.legacy else body[4 : 4 + _SALT_LEN]


def _is_slotted(blob: bytes) -> bool:
    """The current layout: a well-formed passphrase slot header where the legacy layout has nonce bytes"""
    at = _FIXED_LEN
    if len(blob) < at + 4:
        return False
    return (
        1 <= blob[at] <= _MAX_SLOTS
        and blob[at + 1] == SLOT_PASSPHRASE
        and int.from_bytes(blob[at + 2 : at + 4], "big") == _PASSPHRASE_SLOT_LEN
    )


def parse_header(blob: bytes) -> Header:
    """The header of a container, checked before deriving a key"""
    if not is_encrypted(blob):
        raise EncryptionError("not an encrypted Youpdated file")
    if len(blob) < len(MAGIC) + 1:
        raise EncryptionError("encrypted file is truncated")
    version = blob[len(MAGIC)]
    if version != VERSION:
        raise EncryptionError(
            f"encrypted with container version {version}, this build understands {VERSION}. Upgrade Youpdated."
        )
    if not _is_slotted(blob):
        return _parse_legacy(blob)

    role = blob[len(MAGIC) + 1]
    if role not in _ROLES:
        raise EncryptionError(f"unknown kind of encrypted file ({role}). Upgrade Youpdated.")
    key_id = blob[len(MAGIC) + 2 : len(MAGIC) + 2 + _KEY_ID_LEN]
    count = blob[_FIXED_LEN]
    at = _FIXED_LEN + 1
    slots: list[Slot] = []
    for _ in range(count):
        if len(blob) < at + 3:
            raise EncryptionError("encrypted file is truncated")
        kind = blob[at]
        length = int.from_bytes(blob[at + 1 : at + 3], "big")
        if length > _MAX_SLOT_LEN:
            raise EncryptionError("encrypted file has an oversized key slot")
        body = blob[at + 3 : at + 3 + length]
        if len(body) != length:
            raise EncryptionError("encrypted file is truncated")
        slots.append((kind, body))
        at += 3 + length
    if sum(kind == SLOT_PASSPHRASE for kind, _ in slots) != 1:
        raise EncryptionError("encrypted file must have exactly one passphrase slot")
    body = slots[0][1]
    if body[0] != KDF_SCRYPT:
        raise EncryptionError(f"unknown key derivation id {body[0]}. Upgrade youpdated.")
    cost = (body[1], body[2], body[3])
    _check_cost(*cost)
    if len(blob) < at + _NONCE_LEN + _TAG_LEN:
        raise EncryptionError("encrypted file is truncated")
    return Header(legacy=False, role=role, key_id=key_id, slots=tuple(slots), cost=cost, raw=blob[: at + _NONCE_LEN])


def _parse_legacy(blob: bytes) -> Header:
    if len(blob) < _LEGACY_HEADER_LEN:
        raise EncryptionError("encrypted file is truncated")
    kdf, log2_n, r, p = blob[len(MAGIC) + 1 : len(MAGIC) + 5]
    if kdf != KDF_SCRYPT:
        raise EncryptionError(f"unknown key derivation id {kdf}. Upgrade Youpdated.")
    _check_cost(log2_n, r, p)
    salt = blob[_LEGACY_HEADER_LEN - _NONCE_LEN - _SALT_LEN : _LEGACY_HEADER_LEN - _NONCE_LEN]
    return Header(
        legacy=True, role=None, key_id=None, slots=((0, salt),), cost=(log2_n, r, p), raw=blob[:_LEGACY_HEADER_LEN]
    )


def header_of(path: str | Path) -> Header | None:
    """The header of the encrypted file at ``path``. None for no file, or a plain one"""
    try:
        with open(path, "rb") as handle:
            head = handle.read(_MAX_HEADER_LEN + _TAG_LEN)
    except OSError:
        return None
    return parse_header(head) if is_encrypted(head) else None


def _slot_aad(key_id: bytes, cost: tuple[int, int, int], salt: bytes) -> bytes:
    return b"youpdated/slot" + bytes([SLOT_PASSPHRASE, KDF_SCRYPT, *cost]) + salt + key_id


def _unwrap(body: bytes, kek: bytes, key_id: bytes) -> Key:
    cost = (body[1], body[2], body[3])
    salt = body[4 : 4 + _SALT_LEN]
    nonce = body[4 + _SALT_LEN : 4 + _SALT_LEN + _NONCE_LEN]
    try:
        key = Key(_aesgcm()(kek).decrypt(nonce, body[4 + _SALT_LEN + _NONCE_LEN :], _slot_aad(key_id, cost, salt)))
    except EncryptionError as exc:
        raise WrongPassphrase("wrong passphrase, or the file has been modified") from exc
    except Exception as exc:
        raise WrongPassphrase("wrong passphrase, or the file has been modified") from exc
    if key.key_id != key_id:
        raise WrongPassphrase("wrong passphrase, or the file has been modified")
    return key


def _file_key(key: Key, header_raw: bytes, role: int) -> bytes:
    file_salt = header_raw[len(MAGIC) + 2 + _KEY_ID_LEN : _FIXED_LEN]
    return _hkdf(key.secret, file_salt, b"youpdated/file" + bytes([role]))


def _seal(payload: bytes, key: Key, role: int, slots: list[Slot]) -> bytes:
    block = bytes([len(slots)]) + b"".join(bytes([kind]) + len(body).to_bytes(2, "big") + body for kind, body in slots)
    nonce = os.urandom(_NONCE_LEN)
    header = MAGIC + bytes([VERSION, role]) + key.key_id + os.urandom(_SALT_LEN) + block + nonce
    return header + _aesgcm()(_file_key(key, header, role)).encrypt(nonce, payload, header)


def _open(blob: bytes, header: Header, aes_key: bytes) -> bytes:
    try:
        return _aesgcm()(aes_key).decrypt(header.raw[-_NONCE_LEN:], blob[len(header.raw) :], header.raw)
    except Exception as exc:
        raise WrongPassphrase("wrong passphrase, or the file has been modified") from exc


class Unlocked:
    """What opens a setup's files: master key, passphrase, or both

    One per setup per run, shared by everything that reads or writes its config and history.
    The passphrase is only needed for a file not yet under that key (new, legacy, or another key's) and to
    make a key. The engine drops it once both files are under the key.
    """

    def __init__(self, passphrase: str | None = None, *, key: Key | bytes | None = None) -> None:
        if passphrase is not None and not passphrase:
            raise EncryptionError("passphrase must not be empty")
        self._lock = threading.Lock()
        self._passphrase = passphrase
        self._key: Key | None = Key(key) if isinstance(key, bytes) else key
        self._slots: list[Slot] | None = None
        # `_slots` replace the files' own: a new key, or the key under a new passphrase
        self._fresh = False
        self._memo: dict[bytes, Future] = {}

    @property
    def key(self) -> Key | None:
        return self._key

    @property
    def passphrase(self) -> str | None:
        return self._passphrase

    def holds_secrets(self) -> bool:
        with self._lock:
            return self._key is not None or self._passphrase is not None or bool(self._memo)

    def drop_passphrase(self) -> None:
        """Keep only the key. Python can't wipe the string, but this stops Youpdated using it"""
        with self._lock:
            self._passphrase = None
            self._memo.clear()

    def forget(self) -> None:
        """Drop the key and the passphrase.

        Python can't wipe the bytes freed, but nothing in Youpdated can decrypt again without the passphrase.
        """
        with self._lock:
            self._passphrase = None
            self._key = None
            self._slots = None
            self._fresh = False
            self._memo.clear()

    def _once(self, entry: bytes, work: Callable[[], bytes]) -> bytes:
        with self._lock:
            future = self._memo.get(entry)
            owner = future is None
            if future is None:
                future = self._memo[entry] = Future()
        if owner:
            try:
                future.set_result(work())
            except BaseException as exc:
                with self._lock:
                    if self._memo.get(entry) is future:
                        del self._memo[entry]
                future.set_exception(exc)
        return future.result()

    def _kek(self, salt: bytes, cost: tuple[int, int, int], what: str) -> bytes:
        passphrase = self._passphrase
        if passphrase is None:
            if self._key is not None:
                raise StaleKey(f"the stored key doesn't open {what}, the passphrase is needed")
            raise EncryptionError(f"{what} is encrypted; a passphrase is required")
        return self._once(bytes(cost) + salt, lambda: _derive(passphrase, salt, *cost))

    def open(self, blob: bytes, role: int | None = None, *, what: str = "the file") -> tuple[bytes, Header]:
        """The payload and the file's header"""
        header = parse_header(blob)
        _aesgcm()
        if header.legacy:
            return _open(blob, header, self._kek(header.salt, header.cost, what)), header

        assert header.role is not None and header.key_id is not None
        if role is not None and header.role not in (ROLE_DATA, role):
            raise EncryptionError(f"{what} holds a {_ROLES[header.role]}, not a {_ROLES[role]}")
        key = self._key
        if key is not None and key.key_id == header.key_id:
            payload = _open(blob, header, _file_key(key, header.raw, header.role))
            with self._lock:
                if self._slots is None:
                    self._slots = list(header.slots)
            return payload, header

        found = _unwrap(header.slots[0][1], self._kek(header.salt, header.cost, what), header.key_id)
        payload = _open(blob, header, _file_key(found, header.raw, header.role))
        with self._lock:
            if self._key is None:
                self._key = found
                self._slots = list(header.slots)
        return payload, header

    def seal(self, payload: bytes, role: int, current: Header | None = None) -> bytes:
        """``payload`` as a file of ``role`` under this setup's key. ``current`` is file's current header

        A file under another key is resealed under this one only with the passphrase.
        Without it, the file was re-keyed since it was read so it raises `StaleKey`.
        """
        key = self._key
        if (
            current is not None and not current.legacy and key is not None
            and current.key_id != key.key_id and self._passphrase is None
        ):
            raise StaleKey("the file was re-keyed since it was read, the passphrase is needed")
        key, slots = self._for_writing(current)
        return _seal(payload, key, role, slots)

    def _for_writing(self, on_disk: Header | None) -> tuple[Key, list[Slot]]:
        with self._lock:
            key, slots, fresh = self._key, self._slots, self._fresh
        if key is None:
            self._new_key()
            with self._lock:
                key, slots, fresh = self._key, self._slots, self._fresh
            assert key is not None
        if on_disk is not None and not on_disk.legacy and on_disk.key_id == key.key_id:
            if not fresh:
                slots = list(on_disk.slots)
            elif slots is not None:
                slots = [slots[0], *(slot for slot in on_disk.slots if slot[0] != SLOT_PASSPHRASE)]
        if slots is None:
            slots = self._new_slots(key)
        elif self._passphrase is not None and _cost(slots) < (_LOG2_N, _R, _P):
            slots = [*self._new_slots(key), *slots[1:]]
        return key, slots

    def _new_key(self) -> None:
        candidate = Key(os.urandom(_KEY_LEN))
        slots = self._new_slots(candidate)
        with self._lock:
            if self._key is None:
                self._key, self._slots, self._fresh = candidate, slots, True

    def _new_slots(self, key: Key) -> list[Slot]:
        cost = (_LOG2_N, _R, _P)
        salt = os.urandom(_SALT_LEN)
        kek = self._kek(salt, cost, "a new file")
        nonce = os.urandom(_NONCE_LEN)
        wrapped = _aesgcm()(kek).encrypt(nonce, key.secret, _slot_aad(key.key_id, cost, salt))
        return [(SLOT_PASSPHRASE, bytes([KDF_SCRYPT, *cost]) + salt + nonce + wrapped)]

    def rewrap(self) -> None:
        """Wrap the current key under this object's passphrase"""
        key = self._key
        if key is None:
            raise EncryptionError("no key to wrap")
        slots = self._new_slots(key)
        with self._lock:
            self._slots, self._fresh = slots, True

    def derive_ahead(self, path: str | Path) -> None:
        """Start the passphrase's scrypt for the file at ``path`` in the background"""
        if self._passphrase is None:
            return
        try:
            header = header_of(path)
        except EncryptionError:
            return
        if header is None:
            return
        key = self._key
        if not header.legacy and key is not None and key.key_id == header.key_id:
            return

        def derive() -> None:
            with suppress(BaseException):
                self._kek(header.salt, header.cost, "the file")

        threading.Thread(target=derive, daemon=True, name="youpdated-derive").start()


def _cost(slots: list[Slot]) -> tuple[int, int, int]:
    body = slots[0][1]
    return (body[1], body[2], body[3])


def unlocked(secret: str | Unlocked) -> Unlocked:
    """``secret`` as an :class:`Unlocked`: a bare passphrase gets one of its own"""
    return secret if isinstance(secret, Unlocked) else Unlocked(secret)


def is_encrypted(blob: bytes) -> bool:
    return blob[: len(MAGIC)] == MAGIC


def is_encrypted_file(path: str | Path) -> bool:
    """if the file exists and carries the container magic"""
    try:
        with open(path, "rb") as handle:
            return handle.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


def encrypt(payload: bytes, passphrase: str) -> bytes:
    """Seal ``payload`` under a new key wrapped by ``passphrase``: a fresh key, salt, and nonce every call"""
    if not passphrase:
        raise EncryptionError("passphrase must not be empty")
    return Unlocked(passphrase).seal(payload, ROLE_DATA)


def decrypt(blob: bytes, passphrase: str) -> bytes:
    """Recover the payload, or raise EncryptionError for a bad passphrase or tampering"""
    return Unlocked(passphrase).open(blob)[0]


def write_private(path: str | Path, blob: bytes) -> None:
    """Replace `path` with `blob` atomically, owner-readable only.

    "Owner-readable only" holds on POSIX. Windows has no permission bits: the mode is
    ignored beyond the read-only flag and access follows the ACL inherited from the
    parent directory.

    A symlink is kept, and the file it points to is replaced: replacing the link itself
    would leave the old contents, plaintext for `encrypt`, at its target.
    """
    path = Path(path).resolve()
    tmp = _stage(path, blob)
    try:
        os.replace(tmp, path)
    except OSError as exc:
        with suppress(OSError):
            os.unlink(tmp)
        raise EncryptionError(f"cannot write {path}: {exc}") from exc


def _stage(path: Path, blob: bytes) -> str:
    """``blob`` written and synced to a temporary file beside ``path``, ready to replace it"""
    tmp: str | None = None
    try:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
            with os.fdopen(fd, "wb") as handle:
                handle.write(blob)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            if tmp is not None:
                with suppress(OSError):
                    os.unlink(tmp)
            raise
    except OSError as exc:
        raise EncryptionError(f"cannot write {path}: {exc}") from exc
    return tmp


def write_together(files: list[tuple[Path, bytes]]) -> None:
    """Replace each file with its blob, like :func:`write_private`"""
    paths = [Path(path).resolve() for path, _ in files]
    originals = [path.read_bytes() if path.is_file() else None for path in paths]
    staged: list[str] = []
    try:
        for path, (_, blob) in zip(paths, files):
            staged.append(_stage(path, blob))
    except BaseException:
        for tmp in staged:
            with suppress(OSError):
                os.unlink(tmp)
        raise

    for done, (path, tmp) in enumerate(zip(paths, staged)):
        try:
            os.replace(tmp, path)
        except OSError as exc:
            for left in staged[done:]:
                with suppress(OSError):
                    os.unlink(left)
            stuck = _put_back(paths[:done], originals[:done])
            message = f"cannot write {path}: {exc}. Nothing was changed"
            if stuck:
                message = (
                    f"cannot write {path}: {exc}, and couldn't put back {', '.join(map(str, stuck))}, which "
                    f"{'is' if len(stuck) == 1 else 'are'} already written. The rest is unchanged"
                )
            raise EncryptionError(message) from exc


def _put_back(paths: list[Path], originals: list[bytes | None]) -> list[Path]:
    """Restore ``paths`` to ``originals``"""
    stuck: list[Path] = []
    for path, original in zip(paths, originals):
        try:
            if original is None:
                path.unlink()
            else:
                write_private(path, original)
        except (OSError, EncryptionError):
            stuck.append(path)
    return stuck


def write_sealed(path: str | Path, payload: bytes, secret: str | Unlocked, role: int) -> None:
    """Seal ``payload`` for the file at ``path`` and write it"""
    write_private(path, unlocked(secret).seal(payload, role, header_of(path)))


def passphrase_env(name: str) -> str:
    """The variable holding a named config's passphrase: ``work-stuff`` -> YOUPDATED_PASSPHRASE_WORK_STUFF"""
    return f"{PASSPHRASE_ENV}_{name.upper().replace('-', '_')}"


def stdin_is_terminal() -> bool:
    """If a passphrase can be typed: stdin is a terminal"""
    stdin = sys.stdin
    try:
        if stdin is None or not stdin.isatty():
            return False
        fd = stdin.fileno()
    except (AttributeError, OSError, ValueError):
        return stdin is not None and stdin.isatty()
    if sys.platform != "win32":
        return True
    import ctypes
    import msvcrt

    mode = ctypes.c_uint32()
    try:
        handle = msvcrt.get_osfhandle(fd)
    except OSError:
        return False
    return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))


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

    if not stdin_is_terminal():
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
