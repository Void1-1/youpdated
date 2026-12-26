"""Named configs: which config and history a command uses, and renaming, removing, and choosing the default"""

from __future__ import annotations

import os
import re
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from . import crypto
from .cleanup import Trace, forget_keys, remove_traces, setup_keys
from .config import (
    DEFAULT_NAME,
    MAX_NAME,
    NAME_RE,
    ConfigError,
    configs_dir,
    default_name,
    default_pointer_path,
    default_state_path,
    named_config_path,
    named_state_path,
    project_config,
    recorded_default,
    refuse_old_default,
)
from .state import LOCK_TIMEOUT, lock_path, state_lock

CONFIG_ENV = "YOUPDATED_CONFIG"

# What `-c` takes as a name rather than a path
_NAME_LIKE = re.compile(r"^[^/\\.]+$")


@dataclass(frozen=True)
class Selected:
    """The config and history a command uses"""

    # None for a config given by path, or the default found by the normal lookup
    config: Path | None
    state: Path
    # "default", a config's name, or None for a path
    name: str | None


def looks_like_name(value: str) -> bool:
    return bool(_NAME_LIKE.match(value))


def check_name(value: str) -> str:
    """``value`` as a config name, lowercase"""
    name = value.strip().lower()
    if not NAME_RE.match(name):
        raise ConfigError(
            f"`{value}` is not a config name: use up to {MAX_NAME} letters, digits, `-`, "
            "or `_`, starting with a letter or digit"
        )
    return name


def named() -> list[str]:
    """Every named config, without the default"""
    folder = configs_dir()
    if not folder.is_dir():
        return []
    return sorted(
        path.stem for path in folder.glob("*.yaml")
        if path.is_file() and path.stem != DEFAULT_NAME and NAME_RE.match(path.stem)
    )


def chosen() -> str | None:
    """$YOUPDATED_CONFIG, when set"""
    return os.environ.get(CONFIG_ENV) or None


def without_name(*, create: bool = False) -> Selected:
    """The config used when not specified: a project's, then the default"""
    if not create and project_config() is not None:
        return Selected(None, default_state_path(), DEFAULT_NAME)
    name = default_name()
    if name == DEFAULT_NAME:
        return Selected(None, default_state_path(), DEFAULT_NAME)
    return Selected(named_config_path(name), named_state_path(name), name)


def select(value: str | None, state: str | Path | None = None, *, create: bool = False) -> Selected:
    """The config and history for ``-c VALUE`` (or $YOUPDATED_CONFIG) and ``--state``"""
    if value is None:
        value = chosen()
    state_path = Path(state).expanduser() if state else None

    if value is None:
        found = without_name(create=create)
        return Selected(found.config, state_path or found.state, found.name)

    if looks_like_name(value):
        literal = Path(value).expanduser()
        try:
            name = check_name(value)
        except ConfigError:
            if not create and literal.is_file():
                return Selected(literal, state_path or default_state_path(), None)
            raise
        path = named_config_path(name)
        if create or path.is_file():
            return Selected(path, state_path or named_state_path(name), name)
        if literal.is_file():
            return Selected(literal, state_path or default_state_path(), None)
        if name == DEFAULT_NAME:
            refuse_old_default()
        raise ConfigError(
            f"no config named `{name}`. Create it with `youpdated init {name}`, "
            "or see `youpdated configs`"
        )

    return Selected(Path(value).expanduser(), state_path or default_state_path(), None)


def exists(name: str) -> bool:
    return named_config_path(name).is_file()


def require(value: str) -> str:
    """``value`` as the name of a config that exists"""
    name = check_name(value)
    if not exists(name):
        raise ConfigError(f"no config named `{name}`. See `youpdated configs`")
    return name


def set_default(value: str) -> str:
    """Make a config the default, and return its name"""
    name = check_name(value)
    path = default_pointer_path()
    try:
        if name == DEFAULT_NAME:
            path.unlink(missing_ok=True)
        else:
            crypto.write_private(path, f"{require(name)}\n".encode("ascii"))
    except (OSError, crypto.EncryptionError) as exc:
        raise ConfigError(f"can't change the default config: {exc}") from exc
    return name


def is_default(name: str) -> bool:
    """If ``name`` is the default"""
    try:
        return recorded_default() == name
    except ConfigError:
        return False


def check_rename(old: str, new: str) -> tuple[str, str]:
    """Both names, if `configs rename` can"""
    old, new = check_name(old), check_name(new)
    if old == DEFAULT_NAME:
        raise ConfigError(
            "the config named `default` can't be renamed. Another config can be the default instead: "
            "`youpdated configs set-default NAME`"
        )
    require(old)
    if new == old:
        raise ConfigError(f"`{old}` already has that name")
    if new == DEFAULT_NAME:
        raise ConfigError(
            f"a config can't be renamed to `default`. To use `{old}` without -c, run "
            f"`youpdated configs set-default {old}`"
        )
    if exists(new):
        raise ConfigError(f"there's already a config named `{new}`")
    if named_state_path(new).exists():
        raise ConfigError(f"there's already a history for `{new}`, at {named_state_path(new)}")
    return old, new


def _journal(state: Path) -> Path:
    """SQLite's rollback journal. It's found by the history's name"""
    return state.with_name(state.name + "-journal")


def rename(old: str, new: str, *, timeout: float = LOCK_TIMEOUT) -> None:
    """Rename a config with its history. A saved key still opens it, since keys are found by the files' key id"""
    old, new = check_rename(old, new)
    was_default = is_default(old)
    before, after = named_state_path(old), named_state_path(new)
    with state_lock(before, timeout):
        check_rename(old, new)
        moved: list[tuple[Path, Path]] = []
        try:
            for source, target in (
                (_journal(before), _journal(after)),
                (before, after),
                (named_config_path(old), named_config_path(new)),
            ):
                if source.exists():
                    os.rename(source, target)
                    moved.append((source, target))
            if was_default:
                set_default(new)
        except (OSError, ConfigError) as exc:
            for source, target in reversed(moved):
                with suppress(OSError):
                    os.rename(target, source)
            raise ConfigError(f"can't rename `{old}`: {exc}") from exc
    with suppress(OSError):
        lock_path(before).unlink()


def traces(name: str) -> list[Trace]:
    """The files of a config that exist"""
    state = named_state_path(name)
    return [
        trace for trace in (
            Trace(named_config_path(name), "config", "config file"),
            Trace(state, "state", "history database"),
            Trace(_journal(state), "state", "history database journal"),
            Trace(lock_path(state), "state", "history database lock"),
        )
        if trace.exists
    ]


def remove(value: str, *, timeout: float = LOCK_TIMEOUT) -> list[tuple[Trace, str]]:
    """Delete a config and its history"""
    name = check_remove(value)
    state = named_state_path(name)
    with state_lock(state, timeout):
        failed = remove_files(name)
    return failed + remove_lock(name)


def check_remove(value: str) -> str:
    name = check_name(value)
    if name == DEFAULT_NAME:
        raise ConfigError(
            "the config named `default` is not removed here. Use `youpdated uninstall` to remove everything"
        )
    return require(name)


def remove_files(name: str) -> list[tuple[Trace, str]]:
    """Delete ``name``'s config and history while its lock is held, then `remove_lock` once it isn't"""
    found = [trace for trace in traces(name) if trace.path != lock_path(named_state_path(name))]
    key_ids = setup_keys(found)
    was_default = is_default(name)
    removed, failed = remove_traces(found)
    forget_keys(removed, failed, key_ids)
    if was_default and not exists(name):
        set_default(DEFAULT_NAME)
    return failed


def remove_lock(name: str) -> list[tuple[Trace, str]]:
    return remove_traces([Trace(lock_path(named_state_path(name)), "state", "history database lock")])[1]
