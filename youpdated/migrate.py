"""`youpdated migrate`: update configs and history to the v1 format

What changes (0.7.0):
- the default config and history move from where they were before named configs into
  `configs/` and `history/`
- settings still at the top level move under `settings:` (see :func:`edit.move_to_settings`)
- `github:` entries are listed under `git:` (see :func:`edit.rename_sources`)
- `about: version:` marks the config's format (:data:`config.CONFIG_FORMAT`)
- the history is upgraded and marked as its format (:func:`state.upgrade`)
- encrypted files in the layout 0.x wrote (a key derived per file) are encrypted again under a random key the passphrase wraps (:mod:`crypto`)
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import crypto
from .config import (
    DEFAULT_NAME,
    LEGACY_SETTINGS,
    ConfigError,
    legacy_config_path,
    legacy_state_path,
    named_config_path,
    named_state_path,
    parse_config_text,
    read_config_text,
)
from .edit import mark_format, move_to_settings, rename_sources, write_config
from .state import LOCK_TIMEOUT, SCHEMA, State, StateError, lock_path, state_lock, upgrade


@dataclass
class Plan:
    """What migrating one config and its history changes"""

    name: str | None
    config: Path
    state: Path
    passphrase: str | crypto.Unlocked | None = None
    moves: list[tuple[Path, Path]] = field(default_factory=list)
    text: str | None = None
    config_changes: list[str] = field(default_factory=list)
    history_changes: list[str] = field(default_factory=list)
    blocked: str | None = None

    @property
    def needed(self) -> bool:
        return bool(self.moves or self.text is not None or self.history_changes)

    @property
    def new_config(self) -> Path:
        return _moved(self.config, self.moves)

    @property
    def new_state(self) -> Path:
        return _moved(self.state, self.moves)


def _moved(path: Path, moves: list[tuple[Path, Path]]) -> Path:
    return next((new for old, new in moves if old == path), path)


def plan(
    config: Path,
    state: Path,
    *,
    name: str | None,
    passphrase: str | crypto.Unlocked | None = None,
    move: bool = True,
) -> Plan:
    """What migrating ``config`` and its ``state`` would change"""
    secret = crypto.unlocked(passphrase) if passphrase is not None else None
    found = Plan(name=name, config=config, state=state, passphrase=secret)
    try:
        found.moves = _moves(config, state) if move else []
        if config.is_file():
            text = read_config_text(config, secret)
            found.text, found.config_changes = migrate_config_text(text, config)
            if _legacy_layout(config):
                found.text = found.text if found.text is not None else text
                found.config_changes.append(REENCRYPT)
        found.history_changes = history_changes(state, secret)
    except (ConfigError, StateError, crypto.EncryptionError) as exc:
        found.blocked = str(exc)
    return found


def _moves(config: Path, state: Path) -> list[tuple[Path, Path]]:
    """The default config and history, from before named configs"""
    moves = []
    if config == legacy_config_path() and config.is_file():
        moves.append((config, named_config_path(DEFAULT_NAME)))
    if state == legacy_state_path() and state.is_file():
        moves.append((state, named_state_path(DEFAULT_NAME)))
    for old, new in moves:
        if new.exists():
            raise ConfigError(
                f"{new} already exists, so {old} can't move there. Remove or merge one of them first"
            )
    return moves


def migrate_config_text(text: str, path: Path | None = None) -> tuple[str | None, list[str]]:
    """The config ``text`` in the current format"""
    parse_config_text(text, path, allow_empty=True)
    where = f"{path}: " if path else ""
    changes: list[str] = []
    edited, moved = move_to_settings(text)
    if moved:
        named = ", ".join(f"`{key}`" for key in moved)
        changes.append(f"top-level {named} --> under `settings:`")
    elif _has_legacy_settings(text):
        raise ConfigError(
            f"{where}can't move the settings at the top level under `settings:` safely. "
            "Move them by hand, then rerun migrate"
        )
    edited, renamed = rename_sources(edited)
    changes += renamed
    edited, marked = mark_format(edited)
    if marked:
        changes.append("marks its format: `about: version: 1`")
    if edited == text:
        return None, []
    parse_config_text(edited, path, allow_empty=True)
    return edited, changes


def _has_legacy_settings(text: str) -> bool:
    data = yaml.safe_load(text)
    return isinstance(data, dict) and any(key in data for key in LEGACY_SETTINGS)


REENCRYPT = "encrypts it again under a random key the passphrase wraps"


def _legacy_layout(path: Path) -> bool:
    header = crypto.header_of(path)
    return header is not None and header.legacy


def history_changes(path: Path, passphrase: str | crypto.Unlocked | None = None) -> list[str]:
    """What :func:`state.upgrade` will change in the history at ``path``"""
    if not path.is_file():
        return []
    blob = path.read_bytes()
    legacy = False
    if crypto.is_encrypted(blob):
        if passphrase is None:
            raise crypto.EncryptionError(f"{path} is encrypted; a passphrase is required")
        blob, header = crypto.unlocked(passphrase).open(blob, crypto.ROLE_HISTORY, what=str(path))
        legacy = header.legacy
    conn = sqlite3.connect(":memory:")
    try:
        try:
            conn.deserialize(blob)
            # as State opens it
            conn.executescript(SCHEMA)
            return upgrade(conn) + ([REENCRYPT] if legacy else [])
        except sqlite3.DatabaseError as exc:
            raise StateError(f"{path}: not a youpdated history database ({exc})") from exc
    finally:
        conn.close()


def apply(found: Plan, *, lock_timeout: float = LOCK_TIMEOUT) -> None:
    """Make the changes ``found`` lists"""
    if found.blocked is not None:
        raise ConfigError(found.blocked)
    if found.moves:
        old_state = found.state
        with state_lock(old_state, lock_timeout) if old_state.is_file() else nullcontext():
            for old, new in found.moves:
                new.parent.mkdir(parents=True, exist_ok=True)
                os.replace(old, new)
        lock_path(old_state).unlink(missing_ok=True)
    if found.text is not None:
        config = found.new_config
        write_config(config, found.text, found.passphrase if crypto.is_encrypted_file(config) else None)
    state = found.new_state
    if state.is_file():
        encrypted = crypto.is_encrypted_file(state)
        with State(state, passphrase=found.passphrase if encrypted else None, lock_timeout=lock_timeout):
            pass
