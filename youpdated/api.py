"""`youpdated api`: for desktop apps, JSON lines over stdio"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib
import json
import os
import queue
import re
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager, suppress
from functools import lru_cache
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import EllipsisType
from urllib.parse import quote
from typing import IO, Any, Callable, Iterator

import yaml

from . import __version__, configs, crypto, icons, merging, notify, preview
from .config import (
    DEFAULT_EXPIRY,
    DEFAULT_NAME,
    NAME_RE,
    NAMED_UA_CONFIRMED,
    PRIORITIES,
    Command,
    Config,
    ConfigError,
    PrivacyConfig,
    Webhook,
    default_config_path,
    default_name,
    default_state_path,
    load_config,
    named_config_path,
    named_state_path,
    names_itself_privately,
    parse_command,
    parse_config,
    parse_version_rules,
    parse_webhook,
    project_config,
    read_config_text,
    recorded_default,
    refuse_old_default,
)
from .configs import Selected, without_name
from .edit import (
    Watching,
    add_to_config,
    claims,
    readers,
    remove_from_config,
    requested_urls,
    set_entry_rules,
    set_installed,
    set_notify,
    set_privacy,
    write_config,
)
from .edit import watching as entries_watching
from .http import Client, ProxyUnavailable, max_in_flight, probe_proxy, request_gap, request_timeout
from .importers import READERS, Found, read_file
from .models import RunError, Target, TitleRules, Update, clean_text
from .registry import all_aliases, all_sources, canonical_name, get_source
from .runner import RunResult, _split_entry_rules, build_targets, record, run
from .sources.base import ConfigEntryError, is_versioned, item_noun, parse_iso, skip_tags
from .state import CONTRIBUTOR_ICONS, LAST_RUN_CLIENT, State, StateBusy, StateError, inbox_id, stamp, state_lock, upcoming_id
from .versions import (
    ANY_BUMP,
    BUMPS,
    VersionRules,
    format_release,
    newer_than,
    suggest_patterns,
)

CONTRACT = 1

OPS = (
    "hello",
    "unlock",
    "lock",
    "key.get",
    "encryption.enable",
    "encryption.change",
    "encryption.disable",
    "status",
    "check",
    "inbox.list",
    "inbox.mark",
    "inbox.snooze",
    "inbox.delete",
    "upcoming.list",
    "targets.list",
    "targets.preview",
    "targets.add",
    "targets.remove",
    "pending.list",
    "pending.add",
    "pending.remove",
    "pending.resolve",
    "import.preview",
    "import.apply",
    "settings.get",
    "settings.set",
    "privacy.get",
    "privacy.set",
    "notify.get",
    "notify.set",
    "notify.test",
    "priority.set",
    "installed.set",
    "filters.get",
    "filters.set",
    "filters.preview",
    "problems.list",
    "icon.get",
    "avatar.get",
    "digest.send",
    "snapshot.write",
    "app.release",
    "config.init",
    "configs.list",
    "configs.set_default",
    "configs.rename",
    "configs.remove",
    "configs.merge",
    "shutdown",
)
# answerable while locked
_OPEN_OPS = frozenset({
    "hello", "status", "unlock", "lock", "shutdown",
    # About every config
    "configs.list", "configs.set_default", "configs.rename", "configs.remove",
})

# app retries later
LOCK_TIMEOUT = 5.0
# `filters.preview` asks a source for its versions again after this long
LISTED_FOR = 600.0
# max versions returned
LISTED_MAX = 30
# longest wait for a proxy that `privacy.set` will save
PROXY_PROBE = 5.0
# `user_agent: youpdated` on an encrypted, proxied setup, before the app or CLI confirmed it
_UNCONFIRMED_UA = (
    "`user_agent: youpdated` names Youpdated in requests, and this setup is encrypted and "
    "uses a proxy. Confirm it in Youpdated, or set `user_agent: rotate`. Nothing was sent."
)
_UNCONFIRMED_UA_SAVE = (
    "`user_agent: youpdated` names Youpdated in requests, and this change makes the setup "
    "encrypted and proxied. Confirm it with `confirm_user_agent`. Nothing was saved."
)
# how long a new check waits for the last one to finish fetchin an icon
ICON_WAIT = 30.0

# This app's releases
_APP_TAGS = {"darwin": "app-macos-v*", "win32": "app-windows-v*"}.get(sys.platform, "app-*")
SELF_WATCH: dict[str, Any] = {
    "repo": "Void1-1/youpdated",
    "ignore": ["prerelease"],
    "versions": {"match": _APP_TAGS},
}
_SELF_TARGET = ("git", "github.com/void1-1/youpdated")
_APP_RELEASE_TAG = re.compile(r"app-(?:macos|windows)-v[0-9][0-9A-Za-z.\-]*")
# "**SHA-256** of `Youpdated-0.11.0-macOS.dmg`: `<hex>`"
_NOTES_SHA256 = re.compile(r"`([^`\s]+)`\s*:\s*`([0-9a-fA-F]{64})`")

STARTER_CONFIG = f"""\
# Written by the Youpdated app. Edit with the app or `youpdated add`;
# options: https://void1-1.github.io/youpdated/configuration/

about:
  version: 1   # the config's format

sources:
  git:
    # Youpdated, so the app can give update notifications
    - repo: Void1-1/youpdated
      ignore: [prerelease]
      versions: {{match: "{_APP_TAGS}"}}
"""
# `config.init` without self-watch
_EMPTY_CONFIG = """\
# Written by the Youpdated app. Edit with the app or `youpdated add`;
# options: https://void1-1.github.io/youpdated/configuration/

about:
  version: 1   # the config's format

sources: {}
"""

CHECK_INTERVALS = (1, 3, 6, 12, 24)
DEFAULT_SETTINGS: dict[str, Any] = {
    "check_interval_hours": 6,
    "digest_time": None,
    "os_notifications": True,
    "self_watch_declined": False,
    "cli_notice_shown": False,
    "show_icons": False,
    "add_buttons": False,
    # the apps' contributors' GitHub pictures, for About and the welcome: turned on and off with show_icons,
    # unless it's set too, and can be changed alone. Off by default, as github.com may be no source the user follows
    "contributor_icons": False,
}
# GitHub's rule for logins: letters, digits, and single hyphens, not at either end
_GITHUB_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
_DIGEST_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# A package-like name, which `targets.preview` offers to every source that reads it
_NAME_RE = re.compile(r"^[\w@][\w.@/+-]*$")
# Newest unread items in the widget's snapshot
SNAPSHOT_ITEMS = 10
_SNAPSHOT_FIELDS = ("id", "source", "display", "title", "url", "found_at")

Key = tuple[str, str]
_EPOCH = datetime.min.replace(tzinfo=timezone.utc)


class ApiError(Exception):
    """A failed op, with a contract error code"""

    def __init__(self, code: str, message: str, **extra: Any):
        super().__init__(message)
        self.code = code
        self.extra = extra

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), **self.extra}


def _bad(message: str) -> ApiError:
    return ApiError("bad_request", message)


_KINDS: dict[str, tuple[Callable[[Any], bool], str]] = {
    "bool": (lambda v: isinstance(v, bool), "true or false"),
    "str": (lambda v: isinstance(v, str), "a string"),
    "str?": (lambda v: v is None or isinstance(v, str), "a string or null"),
    "int": (lambda v: isinstance(v, int) and not isinstance(v, bool), "a whole number"),
    "object": (lambda v: isinstance(v, dict), "an object"),
    "object?": (lambda v: v is None or isinstance(v, dict), "an object or null"),
    "objects": (
        lambda v: isinstance(v, list) and all(isinstance(o, dict) for o in v),
        "a list of objects",
    ),
    "strings": (
        lambda v: isinstance(v, list) and all(isinstance(s, str) for s in v),
        "a list of strings",
    ),
    "target": (
        lambda v: isinstance(v, dict)
        and set(v) == {"source", "key"}
        and all(isinstance(s, str) for s in v.values()),
        "an object with `source` and `key`",
    ),
}


class _Params:
    """op's params"""

    def __init__(self, raw: dict[str, Any]):
        self._raw = dict(raw)

    def __contains__(self, name: str) -> bool:
        return name in self._raw

    def get(self, name: str, kind: str, default: Any = None, *, required: bool = False) -> Any:
        if name not in self._raw:
            if required:
                raise _bad(f"`{name}` is required")
            return default
        value = self._raw.pop(name)
        if kind == "targets":
            check, what = _KINDS["target"]
            if not isinstance(value, list) or not all(check(v) for v in value):
                raise _bad(f"`{name}` must be a list of objects with `source` and `key`")
            return value
        check, what = _KINDS[kind]
        if not check(value):
            raise _bad(f"`{name}` must be {what}")
        return value

    def done(self) -> None:
        if self._raw:
            raise _bad(f"unknown param(s): {', '.join(sorted(self._raw))}")


class _Progress:
    """A check's progress as events"""

    def __init__(self, emit: Callable[[dict[str, Any]], None]):
        self._emit = emit
        self._lock = threading.Lock()
        self._done = 0
        self._of = 0

    def run_started(self, total: int) -> None:
        with self._lock:
            self._of = total
            self._emit({"event": "progress", "done": 0, "of": total})

    def target_started(self, target: Target) -> None:
        pass

    def target_finished(self, target: Target, error: Exception | None) -> None:
        # under lock, so `done` goes out in order
        with self._lock:
            self._done += 1
            self._emit({
                "event": "progress",
                "done": self._done,
                "of": self._of,
                "target": _ref(target),
                "failed": error is not None,
            })


def _ref(target: Target) -> dict[str, str]:
    return {"source": target.source, "key": target.key, "display": target.display}


def _starred(source: str, key: str) -> bool:
    return (source, key.lower()) == _SELF_TARGET


def _commit() -> str | None:
    """The short commit a frozen engine was built from"""
    try:
        build = importlib.import_module(f"{__package__}._build")
    except ImportError:
        return None
    return getattr(build, "COMMIT", None) or None


def _log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _when(raw: str | None) -> str | None:
    """A stored ISO time as the contract writes times"""
    if not raw:
        return None
    try:
        return stamp(datetime.fromisoformat(raw))
    except ValueError:
        return None


def stored_problems(state: State) -> tuple[list[dict[str, str | None]], str | None]:
    """The last app check's problems"""
    raw = state.cache_get("app", "problems")
    if not raw:
        return [], None
    try:
        stored = json.loads(raw)
        problems = [{"key": None, **problem} for problem in stored["problems"]]
        return problems, stored["checked_at"]
    except (ValueError, KeyError, TypeError):
        return [], None


@lru_cache(maxsize=256)
def _add_choice(value: str) -> tuple[str | None, str | None, str]:
    """``(source, key, display)`` an add link's value would follow"""
    try:
        found = claims(value)
        if len(found) != 1:
            return None, None, value
        target = preview.target(*next(iter(found.items())))
    except Exception:
        return None, None, value
    path = target.params.get("path") if target.source == "git" else None
    name = target.label or path or re.sub(r"^https?://", "", target.key).rstrip("/")
    return target.source, target.key, clean_text(name) or value


def add_choices(values: list[str], labels: dict[str, str]) -> list[dict[str, Any]]:
    """An item's `adds`: each value, and what it would follow. ``labels`` are fetched names for what's already followed"""
    choices = []
    for value in values:
        source, key, display = _add_choice(value)
        if source is not None:
            display = labels.get(f"{source}:{key}") or display
        choices.append({"value": value, "source": source, "key": key, "display": display})
    return choices


def target_rows(targets: list[Target], state: State) -> list[dict[str, Any]]:
    """`youpdated list`"""
    labels = state.cache_items("app", "label:")
    priorities = state.priorities()
    baselines = state.cache_items("baseline")
    unread = state.inbox_unread_by_target()
    latest = state.latest()
    # what a `bump:` target shows: its highest release, not its newest
    tops = state.latest("top")
    problems, _ = stored_problems(state)
    sources = all_sources()
    listed = []
    seen: set[Key] = set()
    for t in targets:
        key = (t.source, t.key)
        if key in seen:
            continue
        seen.add(key)
        display = labels.get(f"{t.source}:{t.key}") or t.display
        # by key
        names = {display, t.display, t.key}
        error = next(
            (
                pr["message"] for pr in problems
                if pr["kind"] == "source" and pr["source"] == t.source
                and (pr["key"] == t.key if pr["key"] is not None else pr["target"] in names)
            ),
            None,
        )
        listed.append({
            "source": t.source,
            "key": t.key,
            "display": display,
            "priority": priorities.get(key, "normal"),
            "starred": _starred(*key),
            "last_checked": _when(baselines.get(f"{t.source}:{t.key}")),
            "last_error": error,
            "unread": unread.get(key, 0),
            "latest": latest.get(key),
            "installed": t.versions.installed,
            "update_available": update_available(
                t.versions.installed, latest.get(key), tops.get(key) if t.versions.bump else None
            ),
            # Videos and news posts: no version filters or `installed:`, unless `from:` reads
            # versions from their titles
            "versioned": is_versioned(sources.get(t.source)) or t.versions.read_from is not None,
            "noun": item_noun(sources.get(t.source)),
        })
    return listed


def update_available(installed: str | None, *items: dict[str, Any] | None) -> bool:
    """If any of a target's recorded ``items`` (``{version, ...}``) is a later release than ``installed``"""
    if installed is None:
        return False
    return any(item is not None and newer_than(item.get("version"), installed) for item in items)


def _problem(error: RunError) -> dict[str, str | None]:
    kind = "notify" if error.source == "notify" else "config" if error.target == "-" else "source"
    return {
        "kind": kind,
        "source": error.source,
        "target": error.target,
        "key": error.key if kind == "source" else None,
        "message": error.message,
    }


def _update(row: dict[str, Any]) -> Update:
    """An inbox or upcoming item as the update to notify about"""
    return Update(
        source=row["source"],
        target=row["target"],
        uid=row["uid"],
        title=row["title"],
        url=row["url"],
        published=parse_iso(row["published"]),
        version=row["version"],
        body=row["body"],
        tags=tuple(json.loads(row["tags"])),
    )


@dataclass
class _Filters:
    """A config entry's rules, and general ones"""

    # Why the app can't edit
    locked: str | None
    own_ignore: list[str]
    base_ignore: frozenset[str]
    own: dict[str, Any]
    base: dict[str, Any]
    # Tags the source offers to skip, see sources.base.skip_tags
    offered: tuple[str, ...] = ()

    def reply(self) -> dict[str, Any]:
        rules = VersionRules.from_parts({**self.base, **self.own})
        ignored = self.base_ignore | {tag.strip().lower() for tag in self.own_ignore}
        return {
            "match": [] if rules.match == ("*",) else list(rules.match),
            "skip_prereleases": "prerelease" in ignored,
            "skip_prereleases_inherited": "prerelease" in self.base_ignore,
            "skip_tags": [
                {"tag": tag, "skipped": tag in ignored, "inherited": tag in self.base_ignore}
                for tag in self.offered
            ],
            "bump": rules.bump or ANY_BUMP,
            "min": format_release(rules.min) if rules.min and rules.min != (0,) else None,
            "editable": self.locked is None,
            "reason": self.locked,
        }


def _pattern_label(glob: str) -> str:
    """`app-v*` as `app-v...`, and a line like `v3.12.*` as `v3.12.x`"""
    if glob == "[0-9]*":
        return "No prefix"
    if glob.endswith(".*"):
        return glob[:-1] + "x"
    return glob.removesuffix("*") + "…"


def _check_bump(bump: str) -> None:
    if bump not in (ANY_BUMP, *BUMPS):
        raise _bad(f"bump must be: {', '.join((ANY_BUMP, *BUMPS))}")


class Engine:
    """The app's working files, passphrase after unlock, running check"""

    def __init__(
        self,
        config: str | Path | None = None,
        state: str | Path | None = None,
        *,
        emit: Callable[[dict[str, Any]], None] | None = None,
        lock_timeout: float = LOCK_TIMEOUT,
    ):
        self.config_override = Path(config).expanduser() if config else None
        self.state_override = Path(state).expanduser() if state else None
        # Without `--config`: the default when the engine started
        self._default: Selected | None = None
        with suppress(ConfigError):  # each op that needs it says why
            self._started_with()
        self.emit = emit or (lambda event: None)
        self.lock_timeout = lock_timeout
        # The setup's key once unlocked, and its passphrase until both files are under that key
        self._unlocked: crypto.Unlocked | None = None
        # What `lock` took while a check was running: forgotten once the check is done with the history
        self._forgetting: crypto.Unlocked | None = None
        # `hello`'s client name, recorded with the checks it runs
        self._client: str | None = None
        # versions `filters.preview` had a source list, by target, with when
        self._listed: dict[Key, tuple[float, list[Update]]] = {}
        # running check's history, other ops share until closed
        self._cond = threading.Condition()
        self._shared: State | None = None
        self._opening = False
        self._borrowers = 0
        # held from a check's start until icons fetched, after reply
        self._checking = threading.Lock()
        self._icon_job: tuple[int, Callable[[], None]] | None = None
        self._fetching_icons = False
        self._stop_icons = threading.Event()

    # dispatch

    def call(self, request: dict[str, Any]) -> dict[str, Any]:
        """reply to ``request``, without ``id``"""
        op = request.get("op")
        params = {k: v for k, v in request.items() if k not in ("id", "op")}
        try:
            handler = _HANDLERS.get(op) if isinstance(op, str) else None
            if handler is None:
                if not isinstance(op, str):
                    raise _bad("`op` must be a string")
                raise ApiError("unknown_op", f"unknown op `{op}`")
            if op not in _OPEN_OPS and self.locked():
                raise ApiError("locked", "the config and history are encrypted; unlock first")
            if (
                op not in ("hello", "shutdown") and not str(op).startswith("configs.")
                and self.config_override is None and self._started_with().name == DEFAULT_NAME
            ):
                refuse_old_default()
            reply = handler(self, _Params(params))
            self._settle()
            return {"ok": True, **reply}
        except ApiError as exc:
            error = exc
        except ConfigError as exc:
            error = ApiError("config_error", str(exc))
        except crypto.StaleKey as exc:
            self._lock_now()
            error = ApiError("stale_key", str(exc))
        except crypto.EncryptionError as exc:
            error = ApiError(
                "config_error" if crypto.available() else "encryption_unavailable", str(exc)
            )
        except StateBusy as exc:
            error = ApiError("history_busy", str(exc))
        except ProxyUnavailable as exc:
            error = ApiError("proxy_unreachable", str(exc))
        except (StateError, OSError) as exc:
            error = ApiError("io_error", str(exc))
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            error = ApiError("internal", f"{type(exc).__name__}: {exc}")
        return {"ok": False, "error": error.to_dict()}

    @property
    def checking(self) -> bool:
        return self._checking.locked()

    @property
    def fetching_icons(self) -> bool:
        """A check has replied and is fetching icons"""
        return self._fetching_icons

    # files

    def config_path(self) -> Path:
        """config in use, or where `config.init` would write one"""
        if self.config_override is not None:
            return self.config_override
        return self._started_with().config or project_config() or default_config_path()

    @property
    def state_path(self) -> Path:
        if self.state_override is not None:
            return self.state_override
        return default_state_path() if self.config_override is not None else self._started_with().state

    def _started_with(self) -> Selected:
        if self._default is None:
            self._default = without_name()
        return self._default

    def config_name(self) -> str | None:
        """This engine's config by name"""
        try:
            path = self.config_path()
        except ConfigError:
            return None
        named = NAME_RE.match(path.stem) and path.resolve() == named_config_path(path.stem).resolve()
        return path.stem if named else None

    def encrypted(self) -> dict[str, bool]:
        return {
            "config": crypto.is_encrypted_file(self.config_path()),
            "history": crypto.is_encrypted_file(self.state_path),
        }

    def locked(self) -> bool:
        return self._unlocked is None and any(self.encrypted().values())

    def _passphrase_for(self, path: Path, unlocked: crypto.Unlocked | None | EllipsisType = ...) -> crypto.Unlocked | None:
        """``unlocked`` is a check's key, kept from its start; ``...`` is the engine's now"""
        if unlocked is ...:
            unlocked = self._unlocked
        return unlocked if crypto.is_encrypted_file(path) else None

    def _setup_passphrase(self) -> crypto.Unlocked | None:
        """Like CLI: either file encrypted means both are"""
        return self._unlocked if any(self.encrypted().values()) else None

    def _config(self, unlocked: crypto.Unlocked | None | EllipsisType = ...) -> Config:
        path = self.config_path()
        if not path.is_file():
            raise ApiError("no_config", f"no config at {path}; `config.init` creates one")
        # watching nothing is a state the app shows, not an error
        return load_config(path, passphrase=self._passphrase_for(path, unlocked), allow_empty=True)

    def _config_text(self) -> tuple[Path, str]:
        path = self.config_path()
        if not path.is_file():
            raise ApiError("no_config", f"no config at {path}; `config.init` creates one")
        return path, read_config_text(path, self._passphrase_for(path))

    def _write_config(self, path: Path, text: str) -> None:
        write_config(path, text, self._passphrase_for(path))

    def _names_itself(self, config: Config) -> bool:
        return names_itself_privately(config, self._setup_passphrase() is not None)

    def _named_ua_confirmed(self, config: Config) -> bool:
        if not self.state_path.exists() and self._shared is None:
            return False
        with self._history(config) as state:
            return state.cache_get(*NAMED_UA_CONFIRMED) is not None

    def _require_named_ua_confirmed(self, config: Config) -> None:
        """Before anything is sent, like `youpdated check`"""
        if self._names_itself(config) and not self._named_ua_confirmed(config):
            raise ApiError("user_agent_unconfirmed", _UNCONFIRMED_UA)

    def _open_state(self, config: Config | None, unlocked: crypto.Unlocked | None | EllipsisType = ...) -> State:
        """``unlocked`` as for ``_passphrase_for``"""
        return State(
            self.state_path,
            passphrase=self._setup_passphrase() if unlocked is ... else unlocked,
            expiry=config.expiry if config is not None else DEFAULT_EXPIRY,
            lock_timeout=self.lock_timeout,
        )

    @contextmanager
    def _history(self, config: Config | None = None) -> Iterator[State]:
        """running check's history, or one opened for this op"""
        with self._cond:
            # one opens at a time, or an op could wait out a whole check for the lock
            while self._opening:
                self._cond.wait()
            shared = self._shared
            if shared is not None:
                self._borrowers += 1
            else:
                self._opening = True
        if shared is None:
            try:
                state = self._open_state(config)
            finally:
                with self._cond:
                    self._opening = False
                    self._cond.notify_all()
            with state:
                yield state
            return
        try:
            yield shared
            shared.flush()
        finally:
            with self._cond:
                self._borrowers -= 1
                self._cond.notify_all()

    # what the history keeps for the app

    def _settings(self, state: State) -> dict[str, Any]:
        settings = dict(DEFAULT_SETTINGS)
        for name in settings:
            raw = state.cache_get("app", name)
            if raw is not None:
                try:
                    settings[name] = json.loads(raw)
                except ValueError:
                    pass
        return settings

    def _problems(self, state: State) -> tuple[list[dict[str, str | None]], str | None]:
        return stored_problems(state)

    def _item(
        self,
        row: dict[str, Any],
        priorities: dict[Key, str],
        snoozes: dict[str, str],
        now: str,
        adds: dict[str, str],
        labels: dict[str, str],
    ) -> dict[str, Any]:
        key = (row["source"], row["target"])
        snoozed = snoozes.get(row["id"])
        found = adds.get(row["id"])
        return {
            "id": row["id"],
            "source": row["source"],
            "target": row["target"],
            "display": row["label"],
            "title": row["title"],
            "url": row["url"],
            "version": row["version"],
            "published": row["published"],
            "tags": json.loads(row["tags"]),
            "body": row["body"],
            "found_at": row["found_at"],
            "read": row["read_at"] is not None,
            "baseline": bool(row["baseline"]),
            "priority": priorities.get(key, "normal"),
            "starred": _starred(*key),
            "snoozed_until": snoozed if snoozed and snoozed > now else None,
            "adds": add_choices(json.loads(found), labels) if found else [],
        }

    def _upcoming(self, state: State) -> list[dict[str, Any]]:
        priorities = state.priorities()
        items = []
        for row in state.upcoming():
            key = (row["source"], row["target"])
            items.append({
                "id": row["id"],
                "source": row["source"],
                "target": row["target"],
                "display": row["label"],
                "title": row["title"],
                "url": row["url"],
                "version": row["version"],
                "published": row["published"],
                "due": row["due"],
                "tags": json.loads(row["tags"]),
                "body": row["body"],
                "found_at": row["found_at"],
                "priority": priorities.get(key, "normal"),
                "starred": _starred(*key),
            })
        return items

    def _items(self, state: State, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        priorities = state.priorities()
        snoozes = state.cache_items("app", "snooze:")
        adds = state.cache_items("app", "adds:")
        labels = state.cache_items("app", "label:") if adds else {}
        now = stamp()
        return [self._item(row, priorities, snoozes, now, adds, labels) for row in rows]

    # ops

    def op_hello(self, p: _Params) -> dict[str, Any]:
        client = p.get("client", "object")
        p.done()
        if client is not None and not all(
            isinstance(client.get(k), str) for k in ("name", "version", "platform")
        ):
            raise _bad("`client` needs `name`, `version`, and `platform`")
        self._client = (client["name"].strip() or None) if client is not None else None
        return {
            "engine": __version__,
            "contract": CONTRACT,
            "ops": list(OPS),
            "commit": _commit(),
            "encryption": crypto.available(),
        }

    def op_unlock(self, p: _Params) -> dict[str, Any]:
        passphrase = p.get("passphrase", "str")
        key = p.get("key", "str")
        p.done()
        if (passphrase is None) == (key is None):
            raise _bad("give `passphrase` or `key`")
        if passphrase is not None and not passphrase:
            raise _bad("`passphrase` must not be empty")
        unlocked = crypto.Unlocked(passphrase) if passphrase is not None else crypto.Unlocked(key=_key_param(key))
        encrypted = self.encrypted()
        if not any(encrypted.values()):
            return {"encrypted": encrypted}
        crypto.require_backend()
        try:
            _try_opening(unlocked, self.config_path(), self.state_path)
        except crypto.StaleKey as exc:
            raise ApiError("stale_key", str(exc)) from exc
        except crypto.WrongPassphrase as exc:
            raise ApiError("wrong_passphrase", str(exc)) from exc
        self._unlocked = unlocked
        return {"encrypted": encrypted}

    def _settle(self) -> None:
        """Move both files under the setup's key, then drop the passphrase, so the engine holds just the key"""
        unlocked = self._unlocked
        if unlocked is None or unlocked.passphrase is None:
            return
        path = self.config_path()
        try:
            if not self._under_key(path) and crypto.is_encrypted_file(path):
                write_config(path, read_config_text(path, unlocked), unlocked)
            if not self._under_key(self.state_path) and crypto.is_encrypted_file(self.state_path):
                if self.checking:
                    return
                with self._open_state(None):
                    pass
        except StateBusy:
            return
        except (ConfigError, StateError, OSError, crypto.EncryptionError) as exc:
            print(f"youpdated: not yet under the setup's key: {exc}", file=sys.stderr)
            return
        if all(self._under_key(p) or not crypto.is_encrypted_file(p) for p in (path, self.state_path)):
            unlocked.drop_passphrase()

    def _under_key(self, path: Path) -> bool:
        unlocked = self._unlocked
        try:
            header = crypto.header_of(path)
        except crypto.EncryptionError:
            return False
        key = unlocked.key if unlocked is not None else None
        return header is not None and key is not None and header.key_id == key.key_id

    def op_key_get(self, p: _Params) -> dict[str, Any]:
        """The setup's key, for the app to store for unlocking"""
        p.done()
        unlocked = self._unlocked
        key = unlocked.key if unlocked is not None and any(self.encrypted().values()) else None
        if key is None:
            return {"key": None}
        return {"key": base64.b64encode(key.secret).decode("ascii"), "key_id": key.key_id.hex()}

    def op_lock(self, p: _Params) -> dict[str, Any]:
        p.done()
        self._lock_now()
        self._listed.clear()
        self._stop_icons.set()
        return {"locked": self.locked()}

    def _lock_now(self) -> None:
        unlocked, self._unlocked = self._unlocked, None
        self._forget_keys_if_locked()
        if unlocked is None:
            return
        if self.checking:
            self._forgetting = unlocked
        else:
            unlocked.forget()

    def _forget_keys_if_locked(self) -> None:
        """Forget the key a check was using when `lock` was received, once completed"""
        forgetting = self._forgetting
        if self._unlocked is None and forgetting is not None and not self.checking:
            self._forgetting = None
            forgetting.forget()

    def _take_checking(self) -> None:
        """Hold what a check holds, or refuse with `busy` while one runs"""
        if not self._checking.acquire(blocking=False):
            if not self.fetching_icons:
                raise ApiError("busy", "a check is already running")
            # the last check has replied
            self._stop_icons.set()
            if not self._checking.acquire(timeout=ICON_WAIT):
                raise ApiError("busy", "a check is already running")
        self._stop_icons.clear()

    @contextmanager
    def _rewriting(self) -> Iterator[list[tuple[Path, int]]]:
        """The setup's files, with no check or other process running while they're rewritten"""
        crypto.require_backend()
        if not self.config_path().is_file():
            raise ApiError("no_config", f"no config at {self.config_path()}; `config.init` creates one")
        self._take_checking()
        try:
            with state_lock(self.state_path, timeout=self.lock_timeout):
                yield [
                    (path, role)
                    for path, role in ((self.config_path(), crypto.ROLE_CONFIG), (self.state_path, crypto.ROLE_HISTORY))
                    if path.is_file()
                ]
        finally:
            self._checking.release()

    def _opened(self, files: list[tuple[Path, int]], passphrase: str) -> tuple[crypto.Unlocked, list[tuple[Path, int, bytes]]]:
        """Every encrypted file of the setup, opened with ``passphrase``"""
        unlocked = crypto.Unlocked(passphrase)
        opened = []
        for path, role in files:
            if crypto.is_encrypted_file(path):
                try:
                    opened.append((path, role, unlocked.open(path.read_bytes(), role, what=str(path))[0]))
                except crypto.WrongPassphrase as exc:
                    raise ApiError("wrong_passphrase", str(exc)) from exc
        if not opened:
            raise _bad("the setup isn't encrypted")
        return unlocked, opened

    def _replace_unlocked(self, unlocked: crypto.Unlocked | None, old_key_id: bytes | None) -> None:
        old, self._unlocked = self._unlocked, unlocked
        if old is not None and old is not unlocked:
            old.forget()
        new_key = unlocked.key if unlocked is not None else None
        if old_key_id is not None and (new_key is None or new_key.key_id != old_key_id):
            from . import keystore

            keystore.forget(old_key_id)

    def op_encryption_enable(self, p: _Params) -> dict[str, Any]:
        """Encrypt the setup under a new key, which the passphrase wraps"""
        passphrase = _passphrase_param(p, "passphrase")
        p.done()
        if any(self.encrypted().values()):
            raise _bad("the setup is already encrypted: `encryption.change` changes its passphrase")
        unlocked = crypto.Unlocked(passphrase)
        with self._rewriting() as files:
            crypto.write_together([
                (path, unlocked.seal(path.read_bytes(), role, crypto.header_of(path))) for path, role in files
            ])
        self._replace_unlocked(unlocked, None)
        return {"encrypted": self.encrypted()}

    def op_encryption_change(self, p: _Params) -> dict[str, Any]:
        """A new passphrase and key, like `youpdated passphrase`"""
        current = _passphrase_param(p, "passphrase")
        new = _passphrase_param(p, "new_passphrase")
        p.done()
        with self._rewriting() as files:
            old, opened = self._opened(files, current)
            fresh = crypto.Unlocked(new)
            # Both or neither, as `youpdated passphrase`
            crypto.write_together([
                (path, fresh.seal(payload, role, crypto.header_of(path))) for path, role, payload in opened
            ])
        old_key = old.key
        old.forget()
        self._replace_unlocked(fresh, old_key.key_id if old_key is not None else None)
        return {"encrypted": self.encrypted()}

    def op_encryption_disable(self, p: _Params) -> dict[str, Any]:
        """Write the setup back in plain text"""
        passphrase = _passphrase_param(p, "passphrase")
        p.done()
        with self._rewriting() as files:
            old, opened = self._opened(files, passphrase)
            crypto.write_together([(path, payload) for path, _, payload in opened])
        old_key = old.key
        old.forget()
        self._replace_unlocked(None, old_key.key_id if old_key is not None else None)
        return {"encrypted": self.encrypted()}

    def op_status(self, p: _Params) -> dict[str, Any]:
        p.done()
        path = self.config_path()
        locked = self.locked()
        reply: dict[str, Any] = {
            "locked": locked,
            "encrypted": self.encrypted(),
            "config_path": str(path),
            "config_exists": path.is_file(),
            "config_error": None,
            "history_path": str(self.state_path),
            "last_run": None,
            "last_run_by": None,
            "last_run_client": None,
            "self_watch": None,
            "counts": None,
            "named_user_agent": None,
        }
        if locked or not path.is_file():
            return reply
        config: Config | None = None
        try:
            config = self._config()
        except (ConfigError, crypto.EncryptionError) as exc:
            reply["config_error"] = str(exc)

        settings, unread, problems, confirmed = dict(DEFAULT_SETTINGS), 0, 0, False
        # status doesn't create the history
        if self.state_path.exists() or self._shared is not None:
            with self._history(config) as state:
                last_run = state.last_run()
                by = state.cache_get("app", "last_run_by")
                client_name = state.cache_get(*LAST_RUN_CLIENT)
                settings = self._settings(state)
                unread = state.inbox_unread()
                problems = len(self._problems(state)[0])
                confirmed = state.cache_get(*NAMED_UA_CONFIRMED) is not None
            reply["last_run"] = stamp(last_run) if last_run else None
            reply["last_run_by"] = by if by in ("app", "cli") else None
            # Left over from an earlier engine check when the CLI or a library ran last
            reply["last_run_client"] = client_name if by == "app" else None
        if config is not None:
            targets, _ = build_targets(config)
            keys = {(t.source, t.key.lower()) for t in targets}
            reply["self_watch"] = (
                "watching" if _SELF_TARGET in keys
                else "declined" if settings["self_watch_declined"]
                else "absent"
            )
            reply["counts"] = {
                "targets": len({(t.source, t.key) for t in targets}),
                "unread": unread,
                "problems": problems,
            }
            if self._names_itself(config):
                reply["named_user_agent"] = "confirmed" if confirmed else "unconfirmed"
        return reply

    def op_check(self, p: _Params) -> dict[str, Any]:
        sources = p.get("sources", "strings")
        only = p.get("targets", "targets")
        send = p.get("notify", "bool", True)
        p.done()
        if sources is not None:
            unknown = set(sources) - set(all_sources()) - set(all_aliases())
            if unknown:
                raise _bad(f"unknown source(s): {', '.join(sorted(unknown))}")
        self._take_checking()
        unlocked = self._setup_passphrase()
        try:
            if unlocked is None and self.locked():
                raise ApiError("locked", "the config and history are encrypted; unlock first")
            reply = self._check(
                sources,
                None if only is None else [(t["source"], t["key"]) for t in only],
                send,
                unlocked,
            )
        except BaseException:
            self._checking.release()
            self._forget_keys_if_locked()
            raise
        if self._icon_job is None:
            self._checking.release()
            self._forget_keys_if_locked()
        return reply

    def follow_up(self) -> None:
        """After a check's reply: fetch icons, then next check"""
        if self._icon_job is None or self._icon_job[0] != threading.get_ident():
            return
        job = self._icon_job[1]
        self._icon_job = None
        try:
            job()
        except Exception:  # the reply is out, nothing to answer with
            traceback.print_exc(file=sys.stderr)
        finally:
            self._fetching_icons = False
            self._checking.release()
            self._forget_keys_if_locked()

    def _check(
        self, sources: list[str] | None, only: list[Key] | None, send: bool, unlocked: crypto.Unlocked | None
    ) -> dict[str, Any]:
        config = self._config(unlocked)
        self._require_named_ua_confirmed(config)
        if config.privacy.proxy:
            probe_proxy(config.privacy.proxy, timeout=request_timeout(config.privacy))
        with self._cond:
            while self._opening:
                self._cond.wait()
            self._opening = True
        try:
            state = self._open_state(config, unlocked)
        except BaseException:
            with self._cond:
                self._opening = False
                self._cond.notify_all()
            raise
        with self._cond:
            self._shared = state
            self._opening = False
            self._cond.notify_all()
        # kept open after the reply when icons are fetched
        # The proxy was probed above, before the history was opened
        client = Client(config.privacy, state, proxy_probed=True)
        due: list[Target] = []
        try:
            result = run(
                config,
                state,
                client,
                only_sources=sources,
                only_targets=only,
                save=False,
                progress=_Progress(self.emit),
                add_links=self._settings(state)["add_buttons"],
            )
            failed = {(e.source, e.key) for e in result.errors}
            if client.unreachable and all((t.source, t.key) in failed for t in result.targets):
                reply = self._unreachable(state, result)
            else:
                record(state, result, by="app")
                if self._client is not None:
                    state.cache_set(*LAST_RUN_CLIENT, self._client)
                else:
                    state.cache_delete(LAST_RUN_CLIENT[0], [LAST_RUN_CLIENT[1]])
                reply = self._file(state, config, client, result, send, full=not (sources or only))
                if self._settings(state)["show_icons"]:
                    due = self._icons_due(state, result.targets)
        except BaseException:
            client.close()
            raise
        finally:
            # ops sharing finish first
            with self._cond:
                self._shared = None
                while self._borrowers:
                    self._cond.wait()
            state.close()
        if not due:
            client.close()
            return reply
        self._fetching_icons = True
        self._icon_job = (
            threading.get_ident(),
            lambda: self._fetch_icons(config, client, due),
        )
        return reply

    def _unreachable(self, state: State, result: RunResult) -> dict[str, Any]:
        """Reply to a check that couldn't connect to anything"""
        return {
            "checked_at": stamp(),
            "unreachable": True,
            "new": 0,
            "items": [],
            "baselined": [],
            "errors": [_problem(e) for e in result.errors],
            "warnings": list(result.warnings),
            "notify_failures": [],
            "alerts": [],
            "held": 0,
            "unread": state.inbox_unread(),
        }

    def _file(
        self,
        state: State,
        config: Config,
        client: Client,
        result: RunResult,
        send: bool,
        *,
        full: bool,
    ) -> dict[str, Any]:
        """Put a check's findings in the inbox, and notify"""
        labels = {(t.source, t.key): t.display for t in result.targets}
        new_ids = state.inbox_add(result.updates, labels)
        baseline_ids = state.inbox_add(result.baseline_items, labels, baseline=True)
        if full:
            # Removed from the config
            watched = {(t.source, t.key) for t in result.targets}
            unlisted = {e.source for e in result.errors if e.target == "-"}
            state.inbox_drop_unread(
                key for key in state.inbox_targets() - watched if key[0] not in unlisted
            )

        fresh = set(new_ids)
        added = [u for u in result.updates if inbox_id(*u.dedupe_key) in fresh]
        settings = self._settings(state)
        priorities = state.priorities()
        digest = "hold" if settings["digest_time"] else None
        desktop = notify.Rules() if settings["os_notifications"] else None
        # Held for a digest that's been turned off: send now
        released = state.inbox_held() if send and digest is None else []
        released_upcoming = state.upcoming_held() if send and digest is None else []
        late = [_update(row) for row in released]
        late_upcoming = [_update(row) for row in released_upcoming]
        labels = {
            **{(row["source"], row["target"]): row["label"] for row in [*released, *released_upcoming]},
            **labels,
        }
        alerts: list[dict[str, Any]] = []
        failures: list[RunError] = []
        held = 0
        if send and (added or released or result.announced or released_upcoming):
            endpoints: list[notify.Endpoint] = [*config.notify.webhooks, *config.notify.commands]
            if desktop is not None:
                endpoints.append(desktop)
            holding = [
                u for u in added
                if digest is not None
                and notify.priority_of(u, priorities) != "high"
                and any(
                    e.digest and notify.receives(e, notify.priority_of(u, priorities))
                    for e in endpoints
                )
            ]
            held = len(holding)
            state.inbox_set_notified((inbox_id(*u.dedupe_key) for u in holding), notified=False)
            state.inbox_set_notified(row["id"] for row in released)
            # An upcoming item's notice waits for the digest the same way
            state.upcoming_hold(
                upcoming_id(*u.dedupe_key) for u in result.announced
                if digest is not None
                and notify.priority_of(u, priorities) != "high"
                and any(
                    e.digest and notify.receives(e, notify.priority_of(u, priorities))
                    for e in [*config.notify.webhooks, *config.notify.commands]
                )
            )
            if digest is None:
                state.upcoming_release_held()
            if desktop is not None:
                unread_late = [u for u, row in zip(late, released) if row["read_at"] is None]
                alerts = _alerts(
                    notify.takes(desktop, added, priorities, digest)
                    + notify.takes(desktop, unread_late, priorities, "send"),
                    priorities,
                    labels,
                )
            installed = notify.installed_versions(
                build_targets(config)[0] if late or late_upcoming else result.targets
            )
            # save first
            state.flush()
            failures = notify.send(
                added + result.announced, labels, config.notify, client, priorities, digest=digest,
                installed=installed,
            )
            failures += notify.send(
                late + late_upcoming, labels, config.notify, client, priorities, digest="send",
                installed=installed,
            )

        checked_at = stamp()
        problems = [_problem(e) for e in [*result.errors, *failures]]
        state.cache_set("app", "problems", json.dumps({"checked_at": checked_at, "problems": problems}, separators=(",", ":")))
        rows = state.inbox_get([*new_ids, *baseline_ids, *(row["id"] for row in released)])
        return {
            "checked_at": checked_at,
            "unreachable": False,
            "new": len(added),
            "items": self._items(state, rows),
            "baselined": [_ref(t) for t in result.baselined],
            "errors": [_problem(e) for e in result.errors],
            "warnings": list(result.warnings),
            "notify_failures": [_problem(e) for e in failures],
            "alerts": alerts,
            "held": held,
            "unread": state.inbox_unread(),
        }

    def op_inbox_list(self, p: _Params) -> dict[str, Any]:
        unread = p.get("unread", "bool", False)
        source = p.get("source", "str")
        target = p.get("target", "target")
        sort = p.get("sort", "str", "newest")
        limit = p.get("limit", "int", 100)
        cursor = p.get("cursor", "str?")
        p.done()
        if sort not in ("newest", "priority", "source", "name"):
            raise _bad("sort must be: newest, priority, source, name")
        if not 1 <= limit <= 500:
            raise _bad("limit must be between 1 and 500")
        offset = 0
        if cursor is not None:
            match = re.fullmatch(r"c_(\d+)", cursor)
            if match is None:
                raise _bad("`cursor` is not one this engine gave out")
            offset = int(match.group(1))
        with self._history() as state:
            rows, total = state.inbox_query(
                unread=unread,
                source=None if source is None else canonical_name(source),
                target=None if target is None else (canonical_name(target["source"]), target["key"]),
                sort=sort,
                limit=limit,
                offset=offset,
            )
            end = offset + len(rows)
            return {
                "items": self._items(state, rows),
                "cursor": f"c_{end}" if end < total else None,
                "total": total,
                "unread": state.inbox_unread(),
            }

    def op_inbox_mark(self, p: _Params) -> dict[str, Any]:
        read = p.get("read", "bool", required=True)
        ids = p.get("ids", "strings")
        every = p.get("all", "bool")
        source = p.get("source", "str")
        p.done()
        if (ids is None) == (every is None) or every is False:
            raise _bad("give either `ids` or `all: true`")
        if ids is not None and not ids:
            raise _bad("`ids` must not be empty")
        if source is not None and ids is not None:
            raise _bad("`source` goes with `all`")
        with self._history() as state:
            changed = state.inbox_mark(
                read, ids=ids, source=None if source is None else canonical_name(source)
            )
            return {"changed": changed, "unread": state.inbox_unread()}

    def op_inbox_snooze(self, p: _Params) -> dict[str, Any]:
        ids = p.get("ids", "strings", required=True)
        minutes = p.get("minutes", "int", 60)
        p.done()
        if not ids:
            raise _bad("`ids` must not be empty")
        if not 1 <= minutes <= 10080:
            raise _bad("minutes must be between 1 and 10080")
        until = stamp(datetime.now(timezone.utc) + timedelta(minutes=minutes))
        with self._history() as state:
            found = [row["id"] for row in state.inbox_get(ids)]
            if not found:
                raise ApiError("not_found", "none of these items are in the inbox")
            for item in found:
                state.cache_set("app", f"snooze:{item}", until)
        return {"until": until}

    def op_inbox_delete(self, p: _Params) -> dict[str, Any]:
        ids = p.get("ids", "strings", required=True)
        p.done()
        if not ids:
            raise _bad("`ids` must not be empty")
        with self._history() as state:
            deleted = state.inbox_delete(ids)
            return {"deleted": deleted, "unread": state.inbox_unread()}

    def op_upcoming_list(self, p: _Params) -> dict[str, Any]:
        p.done()
        with self._history() as state:
            return {"items": self._upcoming(state)}

    def op_targets_list(self, p: _Params) -> dict[str, Any]:
        p.done()
        config = self._config()
        targets, _ = build_targets(config)
        with self._history(config) as state:
            listed = target_rows(targets, state)
        return {"targets": listed}

    def op_targets_preview(self, p: _Params) -> dict[str, Any]:
        value = p.get("value", "str", required=True).strip()
        picked = p.get("source", "str")
        retry = p.get("retry", "bool", True)
        p.done()
        if not value:
            raise _bad("`value` must not be empty")
        if picked is not None and get_source(picked) is None:
            raise _bad(f"unknown source `{picked}`")
        best, watching, unreachable = self._look_up(value, picked, retry=retry)
        top = best.newest
        newest = None
        if top is not None:
            newest = {
                "title": top.title,
                "url": top.url,
                "version": top.version,
                "published": stamp(top.published) if top.published else None,
            }
        return {
            "source": best.source,
            "entry": str(best.entry),
            "key": best.target.key,
            "display": best.target.display,
            "already_watching": watching,
            "newest": newest,
            "fetch_error": best.error,
            "unreachable": unreachable,
            "versioned": is_versioned(get_source(best.source)),
        }

    def _look_up(
        self, value: str, picked: str | None, *, retry: bool = True
    ) -> tuple[preview.Option, bool, bool]:
        """The best thing to watch for ``value``, if it's already watched, and if nothing could be connected to

        Without ``retry``, a connection that fails isn't tried again
        """
        resolving = preview.resolver(value, picked)
        name, entry = (resolving, value) if resolving else self._placed(value, picked)
        if resolving is None:
            try:
                preview.target(name, entry)
            except Exception as exc:
                raise ApiError("bad_entry", str(exc)) from exc

        # a bad config might name a proxy
        config = self._config() if self.config_path().is_file() else None
        if config is not None:
            self._require_named_ua_confirmed(config)
        # With no config yet, the engine still defaults to `rotate`, like a parsed config
        with Client(config.privacy if config else PrivacyConfig(user_agent="rotate")) as client:
            client.retry_unsent = retry
            why = None
            if resolving is not None:
                try:
                    entry, why = preview.resolve(resolving, value, client)
                except Exception as exc:
                    if client.unreachable:
                        raise ApiError(
                            "unreachable", f"couldn't connect to look up `{value}`: {exc}"
                        ) from exc
                    raise ApiError("bad_entry", f"couldn't look up `{value}`: {exc}") from exc
            try:
                found = preview.options(
                    name,
                    entry,
                    client,
                    why=why,
                    track_latest=config.track_latest if config is not None else False,
                )
            except Exception as exc:
                raise ApiError("bad_entry", str(exc)) from exc
        best = found[0]
        watching = False
        if config is not None:
            configured, _ = build_targets(config)
            watching = any((t.source, t.key) == (best.source, best.target.key) for t in configured)
        return best, watching, best.error is not None and client.unreachable

    def _placed(self, value: str, picked: str | None) -> tuple[str, str]:
        """``(source, entry)`` for ``value``, as ``picked`` or else the only source it can be"""
        if picked is not None:
            claim = getattr(get_source(picked), "claim", None)
            try:
                entry = (claim(value) if claim is not None else None) or value
            except Exception:  # a plugin's broken claim, or one refusing what was picked
                entry = value
            return canonical_name(picked), entry
        try:
            found = claims(value)
        except ConfigError as exc:  # a GitHub account's page, a Reddit address
            raise ApiError("bad_entry", str(exc)) from exc
        claimed = bool(found)
        if not claimed and _NAME_RE.match(value):
            # A bare name: whichever sources read it, for the user to pick
            found = readers(value)
        if not found:
            raise ApiError("unrecognized", f"source type could not be determined for `{value}`")
        if len(found) > 1 or not claimed:
            raise ApiError(
                "ambiguous", f"`{value}` could be {' or '.join(found)}", choices=list(found)
            )
        return next(iter(found.items()))

    def op_targets_add(self, p: _Params) -> dict[str, Any]:
        source = p.get("source", "str", required=True)
        entries = p.get("entries", "strings", required=True)
        installed = p.get("installed", "str?")
        p.done()
        if not entries:
            raise _bad("`entries` must not be empty")
        if get_source(source) is None:
            raise _bad(f"unknown source `{source}`")
        installed = installed.strip() if installed is not None else None
        if installed and len(entries) != 1:
            raise _bad("`installed` is the version of one entry; add the others separately")
        return self._add(source, entries, installed)

    def _add(self, source: str, entries: list[str], installed: str | None) -> dict[str, Any]:
        handler = get_source(source)
        assert handler is not None
        refs = []
        for entry in entries:
            try:
                refs.append([_ref(t) for t in handler.targets([entry.strip()])])
            except ConfigEntryError as exc:
                raise ApiError("bad_entry", str(exc)) from exc
        path, text = self._config_text()
        change = add_to_config(text, source, entries)
        edited = change.text
        if installed and refs[0]:
            # also when it's already watched, like `add --installed`, and in the same write
            try:
                edited = set_installed(edited, source, refs[0][0]["key"], installed).text
            except ConfigError as exc:
                raise _bad(str(exc)) from exc
        if edited != text:
            self._write_config(path, edited)
        applied = {e.strip() for e in change.applied}
        return {
            "section": change.section,
            "added": change.applied,
            "skipped": change.skipped,
            "targets": [r for entry, rs in zip(entries, refs) if entry.strip() in applied for r in rs],
        }

    def op_targets_remove(self, p: _Params) -> dict[str, Any]:
        source = p.get("source", "str", required=True)
        key = p.get("key", "str", required=True)
        wipe = p.get("wipe", "bool", False)
        p.done()
        handler = get_source(source)
        if handler is None:
            raise _bad(f"unknown source `{source}`")
        name = canonical_name(source)
        config = self._config()
        path, text = self._config_text()
        change = remove_from_config(text, name, [key], by_key=True)
        if not change.applied:
            raise ApiError("not_found", f"not watching {key} under {name}")
        dropped = change.dropped_keys
        wiped = None
        # history first
        if wipe:
            wiped = {"seen": 0, "validators": 0, "inbox": 0}
            if self.state_path.exists() or self._shared is not None:
                with self._history(config) as state:
                    urls = requested_urls(handler, change.dropped, state)
                    wiped["inbox"] = state.forget_inbox(name, dropped)
                    wiped["seen"], wiped["validators"] = state.forget(
                        name,
                        dropped,
                        getattr(handler, "caches", ()),
                        urls,
                        shared=getattr(handler, "shared_caches", ()),
                    )
        elif self.state_path.exists():
            try:
                with self._history(config) as state:
                    state.inbox_drop_unread((name, k) for k in dropped)
            except StateBusy:
                pass  # the app's next check drops them
        self._write_config(path, change.text)
        return {"removed": change.applied, "wiped": wiped}

    def _found(self, p: _Params) -> Found:
        path = p.get("path", "str")
        content = p.get("content", "str")
        kind = p.get("format", "str")
        p.done()
        if (path is None) == (content is None):
            raise _bad("give either `path`, or `content` and `format`")
        found = Found()
        try:
            if path is not None:
                if kind is not None:
                    raise _bad("`format` goes with `content`")
                read_file(Path(path).expanduser(), found)
                return found
            if kind not in READERS:
                raise _bad(f"format must be one of {', '.join(READERS)}")
            with tempfile.TemporaryDirectory(prefix="youpdated-import-") as folder:
                # named after the format
                file = Path(folder) / kind
                file.write_text(content, encoding="utf-8")
                READERS[kind](file, found)
        except ConfigError as exc:
            raise _bad(str(exc)) from exc
        return found

    # Additions made without a connection

    def _pending(self, state: State) -> list[dict[str, Any]]:
        try:
            return json.loads(state.cache_get("app", "pending") or "[]")
        except ValueError:
            return []

    def _set_pending(self, state: State, items: list[dict[str, Any]]) -> None:
        if items:
            state.cache_set("app", "pending", json.dumps(items))
        else:
            state.cache_delete("app", ["pending"])

    def op_pending_list(self, p: _Params) -> dict[str, Any]:
        p.done()
        with self._history() as state:
            return {"items": self._pending(state)}

    def op_pending_add(self, p: _Params) -> dict[str, Any]:
        value = p.get("value", "str", required=True).strip()
        picked = p.get("source", "str")
        priority = p.get("priority", "str", "normal")
        installed = (p.get("installed", "str?") or "").strip() or None
        p.done()
        if not value:
            raise _bad("`value` must not be empty")
        if picked is not None and get_source(picked) is None:
            raise _bad(f"unknown source `{picked}`")
        if priority not in PRIORITIES:
            raise _bad(f"priority must be one of {', '.join(PRIORITIES)}")
        source, display = picked, value
        # What can be refused without asking the source is refused now
        if preview.resolver(value, picked) is None:
            source, value = self._placed(value, picked)
            try:
                display = preview.target(source, value).display
            except Exception as exc:
                raise ApiError("bad_entry", str(exc)) from exc
        item = {
            "id": hashlib.sha256(f"{source}\0{value}".encode()).hexdigest()[:16],
            "value": value,
            "source": source,
            "display": display,
            "priority": priority,
            "installed": installed,
            "added_at": stamp(),
            "error": None,
        }
        with self._history() as state:
            items = [i for i in self._pending(state) if i["id"] != item["id"]] + [item]
            self._set_pending(state, items)
        return {"items": items}

    def op_pending_remove(self, p: _Params) -> dict[str, Any]:
        ids = p.get("ids", "strings")
        p.done()
        with self._history() as state:
            items = [] if ids is None else [i for i in self._pending(state) if i["id"] not in ids]
            self._set_pending(state, items)
        return {"items": items}

    def op_pending_resolve(self, p: _Params) -> dict[str, Any]:
        """Look one up and add it. One at a time"""
        wanted = p.get("item", "str", required=True)
        p.done()
        with self._history() as state:
            item = next((i for i in self._pending(state) if i["id"] == wanted), None)
        if item is None:
            raise ApiError("not_found", "this addition isn't pending anymore")
        targets: list[dict[str, Any]] = []
        error = None
        unreachable = False
        try:
            best, _, unreachable = self._look_up(item["value"], item["source"])
            error = best.error
            if error is None:
                targets = self._add(best.source, [str(best.entry)], item["installed"])["targets"]
        except ApiError as exc:
            if exc.code == "unreachable":
                unreachable = True
            elif exc.code in ("ambiguous", "bad_entry", "bad_request", "unrecognized"):
                error = str(exc)
            else:
                raise
        with self._history() as state:
            items = self._pending(state)
            if not unreachable:
                if error is None:
                    items = [i for i in items if i["id"] != wanted]
                    if item["priority"] != "normal":
                        for target in targets:
                            state.set_priority(target["source"], target["key"], item["priority"])
                else:
                    for held in items:
                        if held["id"] == wanted:
                            held["error"] = error
                self._set_pending(state, items)
        return {"targets": targets, "unreachable": unreachable, "items": items}

    def op_import_preview(self, p: _Params) -> dict[str, Any]:
        found = self._found(p)
        text = self._config_text()[1] if self.config_path().is_file() else None
        add, already = [], []
        for source, entries in found.entries.items():
            if text is None:
                add.append({"source": source, "entries": entries})
                continue
            change = add_to_config(text, source, entries)
            text = change.text
            if change.applied:
                add.append({"source": source, "entries": change.applied})
            if change.skipped:
                already.append({"source": source, "entries": change.skipped})
        return {
            "add": add,
            "already": already,
            "skipped": [{"what": what, "why": why} for what, why in found.skipped],
            "warnings": list(found.warnings),
        }

    def op_import_apply(self, p: _Params) -> dict[str, Any]:
        found = self._found(p)
        path, text = self._config_text()
        edited = text
        added, refs = [], []
        for source, entries in found.entries.items():
            change = add_to_config(edited, source, entries)
            edited = change.text
            if change.applied:
                added.append({"source": source, "entries": change.applied})
                handler = all_sources()[source]
                for entry in change.applied:
                    try:
                        refs += [_ref(t) for t in handler.targets([entry])]
                    except ConfigEntryError:
                        pass
        if edited != text:
            self._write_config(path, edited)
        return {
            "added": added,
            "skipped": [{"what": what, "why": why} for what, why in found.skipped],
            "warnings": list(found.warnings),
            "targets": refs,
        }

    def op_settings_get(self, p: _Params) -> dict[str, Any]:
        p.done()
        with self._history() as state:
            return {"settings": self._settings(state)}

    def op_settings_set(self, p: _Params) -> dict[str, Any]:
        patch = p.get("settings", "object", required=True)
        p.done()
        if not patch:
            raise _bad("`settings` must not be empty")
        for name, value in patch.items():
            if name not in DEFAULT_SETTINGS:
                raise _bad(f"unknown setting `{name}`")
            if name == "check_interval_hours":
                if not _KINDS["int"][0](value) or value not in CHECK_INTERVALS:
                    raise _bad(
                        f"check_interval_hours must be one of {', '.join(map(str, CHECK_INTERVALS))}"
                    )
            elif name == "digest_time":
                if value is not None and not (isinstance(value, str) and _DIGEST_TIME_RE.match(value)):
                    raise _bad("digest_time must be HH:MM, or null for no digest")
            elif not isinstance(value, bool):
                raise _bad(f"{name} must be true or false")
        if "show_icons" in patch:
            patch = {"contributor_icons": patch["show_icons"], **patch}
        with self._history() as state:
            for name, value in patch.items():
                state.cache_set("app", name, json.dumps(value, separators=(",", ":")))
            if patch.get("show_icons") is False:
                state.clear_icons()
            elif patch.get("contributor_icons") is False:
                state.clear_icons(CONTRIBUTOR_ICONS)
            if patch.get("add_buttons") is False:
                state.clear_adds()
            return {"settings": self._settings(state)}

    def op_privacy_get(self, p: _Params) -> dict[str, Any]:
        p.done()
        return {"privacy": _privacy(self._config().privacy)}

    def op_privacy_set(self, p: _Params) -> dict[str, Any]:
        changes: dict[str, Any] = {}
        if "proxy" in p:
            proxy = p.get("proxy", "str?")
            if proxy is not None:
                proxy = proxy.strip()
                if "://" not in proxy:
                    raise _bad("`proxy` must be a URL like socks5://127.0.0.1:9050")
            changes["proxy"] = proxy or None
        if "fast_mode" in p:
            # off is the default
            changes["fast_mode"] = p.get("fast_mode", "bool") or None
        confirm = p.get("confirm_user_agent", "bool", False)
        p.done()
        if not changes and not confirm:
            raise _bad("give `proxy`, `fast_mode`, or `confirm_user_agent`")
        path, text = self._config_text()
        current = self._config().privacy
        if changes.get("fast_mode") and current.slow_mode:
            changes["slow_mode"] = None
        edited = set_privacy(text, changes) if changes else text
        config = parse_config(yaml.safe_load(edited), path, allow_empty=True)
        unconfirmed = self._names_itself(config) and not self._named_ua_confirmed(config)
        if unconfirmed and not confirm:
            raise ApiError("user_agent_unconfirmed", _UNCONFIRMED_UA_SAVE)
        if new_proxy := changes.get("proxy"):
            try:
                probe_proxy(new_proxy, timeout=min(current.timeout, PROXY_PROBE))
            except ProxyUnavailable as exc:
                raise ApiError("proxy_unreachable", str(exc)) from exc
        if edited != text:
            self._write_config(path, edited)
        if unconfirmed:
            with self._history(config) as state:
                state.cache_set(*NAMED_UA_CONFIRMED, datetime.now(timezone.utc).isoformat())
        return {"privacy": _privacy(config.privacy)}

    def op_notify_get(self, p: _Params) -> dict[str, Any]:
        p.done()
        return {"notify": self._notify()}

    def op_notify_set(self, p: _Params) -> dict[str, Any]:
        changes: dict[str, Any] = {}
        if "webhooks" in p:
            raw = p.get("webhooks", "objects")
            hooks = [_webhook_input(hook) for hook in raw]
            changes["webhooks"] = [_webhook_yaml(hook) for hook in hooks] or None
        if "command" in p:
            raw = p.get("command", "object?")
            changes["command"] = None if raw is None else _command_yaml(raw, _command_input(raw))
        p.done()
        if not changes:
            raise _bad("give `webhooks` or `command`")
        path, text = self._config_text()
        edited = set_notify(text, changes)
        parse_config(yaml.safe_load(edited), path, allow_empty=True)
        if edited != text:
            self._write_config(path, edited)
        return {"notify": self._notify()}

    def op_notify_test(self, p: _Params) -> dict[str, Any]:
        hook = p.get("webhook", "object")
        command = p.get("command", "object")
        p.done()
        if (hook is None) == (command is None):
            raise _bad("give one of `webhook` or `command`")
        config = self._config()
        update, labels = _test_update()
        if hook is not None:
            webhook = _webhook_input(hook)
            self._require_named_ua_confirmed(config)
            with Client(config.privacy) as client:
                error = notify.post_webhook(webhook, [update], labels, client)
        else:
            argv = _command_input(command).argv
            error = notify.run_command(argv, [update], labels, config.notify.timeout)
        if error is not None:
            raise ApiError("notify_failed", f"{error.target}: {error.message}")
        return {}

    def _notify(self) -> dict[str, Any]:
        """the config's `notify:` for apps"""
        config = self._config()
        command = None
        if config.notify.commands:
            _, text = self._config_text()
            data = yaml.safe_load(text)
            written = (data.get("settings") or {}).get("notify") or data.get("notify")
            run = written.get("command")
            run = run.get("run") if isinstance(run, dict) else run
            first = config.notify.commands[0]
            command = {
                "run": run.strip() if isinstance(run, str) else _join_argv(first.argv),
                "priority": first.priority,
                "digest": first.digest,
            }
        return {
            "webhooks": [
                {
                    "url": hook.url,
                    "format": hook.format if hook.format_given else None,
                    "sends_as": hook.format,
                    "headers": [{"name": k, "value": v} for k, v in hook.headers.items()],
                    "priority": hook.priority,
                    "digest": hook.digest,
                    "show_installed": hook.show_installed,
                }
                for hook in config.notify.webhooks
            ],
            "command": command,
            "timeout": config.notify.timeout,
        }

    def op_priority_set(self, p: _Params) -> dict[str, Any]:
        source = p.get("source", "str", required=True)
        key = p.get("key", "str", required=True)
        priority = p.get("priority", "str", required=True)
        p.done()
        if priority not in PRIORITIES:
            raise _bad(f"priority must be one of {', '.join(PRIORITIES)}")
        if get_source(source) is None:
            raise _bad(f"unknown source `{source}`")
        with self._history() as state:
            state.set_priority(canonical_name(source), key, priority)
        return {"priority": priority}

    def op_installed_set(self, p: _Params) -> dict[str, Any]:
        name, key = self._watched(p)
        version = p.get("version", "str?", required=True)
        p.done()
        version = version.strip() if version is not None else None
        path, text = self._config_text()
        if not entries_watching(text, name, key):
            raise ApiError("not_found", f"not watching {key} under {name}")
        try:
            change = set_installed(text, name, key, version or None)
        except ConfigError as exc:
            raise _bad(str(exc)) from exc
        if change.applied:
            self._write_config(path, change.text)
        config = self._config()
        targets, _ = build_targets(config)
        with self._history(config) as state:
            row = next(
                (r for r in target_rows(targets, state) if (r["source"], r["key"]) == (name, key)), None
            )
        if row is None:
            raise ApiError("not_found", f"not watching {key} under {name}")
        return {"installed": row["installed"], "update_available": row["update_available"]}

    # filters: an entry's `ignore:` (prereleases and the source's `skip_tags`) and `versions:`

    def _watched(self, p: _Params) -> Key:
        source = p.get("source", "str", required=True)
        key = p.get("key", "str", required=True)
        if get_source(source) is None:
            raise _bad(f"unknown source `{source}`")
        return canonical_name(source), key

    def _filters(self, name: str, key: str) -> _Filters:
        config = self._config()
        _, text = self._config_text()
        found = entries_watching(text, name, key)
        if not found:
            raise ApiError("not_found", f"not watching {key} under {name}")
        hit: Watching = found[0]
        locked = None
        if len(found) > 1:
            locked = "It's listed multiple times in the config, so its filters are edited there."
        elif len(hit.keys) > 1:
            locked = "Its config entry follows other items too, so its filters are edited there."
        _, own, _, _, _ = _split_entry_rules(hit.entry, hit.section)
        listed = hit.entry.get("ignore") if isinstance(hit.entry, dict) else None
        # as build_targets gives them to the entry
        names = tuple(dict.fromkeys((name, hit.section)))
        return _Filters(
            locked=locked,
            own_ignore=[listed] if isinstance(listed, str) else [str(tag) for tag in listed or []],
            base_ignore=frozenset().union(*(config.ignored_tags(n) for n in names)),
            own=own,
            base=config.version_rules(*names),
            offered=skip_tags(get_source(name)),
        )

    def op_filters_get(self, p: _Params) -> dict[str, Any]:
        name, key = self._watched(p)
        p.done()
        return self._filters(name, key).reply()

    def op_filters_set(self, p: _Params) -> dict[str, Any]:
        name, key = self._watched(p)
        match = p.get("match", "strings", required=True)
        skip = p.get("skip_prereleases", "bool", required=True)
        bump = p.get("bump", "str", required=True)
        lowest = (p.get("min", "str?") or "").strip()
        skipped = p.get("skip_tags", "strings")
        p.done()
        _check_bump(bump)
        filters = self._filters(name, key)
        if filters.locked is not None:
            raise _bad(filters.locked)
        if skipped is not None:
            skipped = {tag.strip().lower() for tag in skipped}
            unknown = skipped - set(filters.offered)
            if unknown:
                raise _bad(
                    f"`skip_tags` can't skip {', '.join(sorted(unknown))}; this source offers "
                    f"{', '.join(filters.offered) or 'none'}"
                )
        base = filters.base
        # Only what's different from the source rules
        own: dict[str, Any] = {}
        globs = [glob.strip() for glob in match if glob.strip()]
        if globs and tuple(globs) != base.get("match"):
            own["match"] = globs[0] if len(globs) == 1 else globs
        elif not globs and base.get("match", ("*",)) != ("*",):
            own["match"] = "*"
        if bump != base.get("bump", ANY_BUMP):
            own["bump"] = bump
        if lowest:
            own["min"] = lowest
        elif base.get("min", (0,)) != (0,):
            own["min"] = 0
        if "from" in filters.own:
            # The app doesn't edit `from:`
            own["from"] = filters.own["from"]
        try:
            parsed = parse_version_rules(own, "", "filters")
        except ConfigError as exc:
            raise _bad(str(exc)) from exc
        if lowest and parsed["min"] == base.get("min"):
            del own["min"]
        toggled = {"prerelease", *(filters.offered if skipped is not None else ())}
        ignore = [tag for tag in filters.own_ignore if tag.strip().lower() not in toggled]
        if skip and "prerelease" not in filters.base_ignore:
            ignore.append("prerelease")
        for tag in filters.offered:
            if skipped is not None and tag in skipped and tag not in filters.base_ignore:
                ignore.append(tag)
        path, text = self._config_text()
        change = set_entry_rules(text, name, key, {"ignore": ignore, "versions": own})
        if change.applied:
            self._write_config(path, change.text)
        return self._filters(name, key).reply()

    def _listed_versions(self, name: str, key: str, refresh: bool) -> tuple[list[Update], str | None]:
        """The versions a target's source lists now, newest first, whatever its rules drop"""
        held = self._listed.get((name, key))
        if held is not None and not refresh and time.monotonic() - held[0] < LISTED_FOR:
            return held[1], None
        config = self._config()
        configured, _ = build_targets(config)
        target = next((t for t in configured if (t.source, t.key) == (name, key)), None)
        if target is None:
            raise ApiError("not_found", f"not watching {key} under {name}")
        plain = replace(
            target,
            ignore=frozenset(),
            versions=VersionRules(read_from=target.versions.read_from),
            titles=TitleRules(),
            track_latest=False,
        )
        self._require_named_ua_confirmed(config)
        try:
            with Client(config.privacy) as client:
                items = plain.versions.read(list(all_sources()[name].fetch(plain, client)))
        except Exception as exc:
            return [], f"{type(exc).__name__}: {exc}"
        versions = list({u.version: u for u in reversed(items) if u.version}.values())[::-1]
        versions.sort(key=lambda u: u.published or _EPOCH, reverse=True)
        self._listed[(name, key)] = (time.monotonic(), versions[:LISTED_MAX])
        return versions[:LISTED_MAX], None

    def op_filters_preview(self, p: _Params) -> dict[str, Any]:
        name, key = self._watched(p)
        match = p.get("match", "strings", [])
        skip = p.get("skip_prereleases", "bool", False)
        bump = p.get("bump", "str", ANY_BUMP)
        lowest = (p.get("min", "str?") or "").strip()
        refresh = p.get("refresh", "bool", False)
        p.done()
        _check_bump(bump)
        raw: dict[str, Any] = {"bump": bump}
        if globs := [glob.strip() for glob in match if glob.strip()]:
            raw["match"] = globs
        if lowest:
            raw["min"] = lowest
        try:
            rules = VersionRules.from_parts(parse_version_rules(raw, "", "filters"))
        except ConfigError as exc:
            raise _bad(str(exc)) from exc
        listed, error = self._listed_versions(name, key, refresh)
        fits = [
            update
            for update in listed
            if not (skip and "prerelease" in update.tags) and rules.matches(update.version)
        ]
        kept = {id(update) for update in rules.admit(fits)}
        versions = [
            {
                "version": update.version,
                "prerelease": "prerelease" in update.tags,
                "kept": id(update) in kept,
            }
            for update in listed
        ]
        return {
            "versions": versions,
            "kept": sum(v["kept"] for v in versions),
            "patterns": [
                {"pattern": glob, "label": _pattern_label(glob), "count": count}
                for glob, count in suggest_patterns(v["version"] for v in versions)
            ],
            "fetch_error": error,
        }

    def op_icon_get(self, p: _Params) -> dict[str, Any]:
        source = p.get("source", "str", required=True)
        key = p.get("key", "str", required=True)
        p.done()
        with self._history() as state:
            found = None
            if self._settings(state)["show_icons"]:
                found = state.icon(canonical_name(source), key)
        if found is None:
            return {"icon": None}
        mime, data = found
        return {"icon": {"mime": mime, "data": base64.b64encode(data).decode("ascii")}}

    def op_avatar_get(self, p: _Params) -> dict[str, Any]:
        login = p.get("github", "str", required=True).strip()
        p.done()
        if not _GITHUB_LOGIN.fullmatch(login):
            raise _bad(f"`{login}` isn't a GitHub username")
        key = login.lower()
        with self._history() as state:
            settings = self._settings(state)
            if not settings["contributor_icons"]:
                return {"icon": None}
            kept = state.icon(CONTRIBUTOR_ICONS, key)
            due = bool(state.icons_due([(CONTRIBUTOR_ICONS, key)], icons.REFRESH, icons.RETRY))
        if due:
            kept = self._fetch_avatar(login, key, kept)
        if kept is None:
            return {"icon": None}
        mime, data = kept
        return {"icon": {"mime": mime, "data": base64.b64encode(data).decode("ascii")}}

    def _fetch_avatar(self, login: str, key: str, kept: tuple[str, bytes] | None) -> tuple[str, bytes] | None:
        """The picture from GitHub, through the configured client, saved; ``kept`` if it can't be fetched"""
        config = self._config()
        if self._names_itself(config) and not self._named_ua_confirmed(config):
            return kept
        with Client(config.privacy) as client:
            try:
                found = icons.fetch(f"https://github.com/{quote(login, safe='')}.png?size=128", client)
            except Exception:
                found = None
            offline = client.unreachable
        if found is None:
            if offline or kept is not None:
                return kept
        picture = None if found is None else (found.mime, found.data)
        try:
            with self._history(config) as state:
                state.set_icon(CONTRIBUTOR_ICONS, key, picture)
        except StateError:
            pass
        return picture

    def op_app_release(self, p: _Params) -> dict[str, Any]:
        tag = p.get("tag", "str", required=True).strip()
        p.done()
        if not _APP_RELEASE_TAG.fullmatch(tag):
            raise _bad(f"`{tag}` isn't an app release tag: expected app-macos-v<version> or app-windows-v<version>")
        config = self._config()
        targets, _ = build_targets(config)
        target = next((t for t in targets if (t.source, t.key.lower()) == _SELF_TARGET), None)
        if target is None:
            raise ApiError("not_found", f"not watching {SELF_WATCH['repo']}, so its releases aren't looked up")
        self._require_named_ua_confirmed(config)
        token_env = target.params.get("token_env")
        token = os.environ.get(token_env) if token_env else None
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        url = f"https://api.github.com/repos/{SELF_WATCH['repo']}/releases/tags/{tag}"
        with Client(config.privacy) as client:
            try:
                fetched = client.get(url, headers=headers, soft_statuses=(404,))
            except Exception as exc:
                if client.unreachable:
                    raise ApiError("unreachable", f"couldn't connect to look up {tag}: {exc}") from exc
                raise ApiError("not_found", f"couldn't look up {tag}: {exc}") from exc
        if fetched is None or fetched.status == 404:
            raise ApiError("not_found", f"{SELF_WATCH['repo']} has no release {tag}")
        return {"release": _app_release(fetched.json(), tag)}

    def _icons_due(self, state: State, targets: list[Target]) -> list[Target]:
        """Up to ``icons.PER_CHECK`` targets with no icon, or an old one"""
        sources = all_sources()
        by_key = {
            (t.source, t.key): t
            for t in targets
            if hasattr(sources.get(t.source), "icon") and state.is_baselined(t.source, t.key)
        }
        due = state.icons_due(by_key, icons.REFRESH, icons.RETRY)
        return [by_key[key] for key in due[: icons.PER_CHECK]]

    def _fetch_icons(self, config: Config, client: Client, due: list[Target]) -> None:
        """After a check's reply: ``due``'s icons, one at a time, through the check's client"""
        sources = all_sources()
        client.state = None
        try:
            for target in due:
                if self._stop_icons.is_set():
                    return
                try:
                    found = icons.find(sources[target.source], target, client)
                except Exception:  # asked again after icons.RETRY
                    found = None
                kept = None if found is None else (found.mime, found.data)
                try:
                    with self._history(config) as state:
                        state.set_icon(target.source, target.key, kept)
                except StateError:
                    return
                if found is not None:
                    self.emit(
                        {"event": "icon", "target": {"source": target.source, "key": target.key}}
                    )
        finally:
            client.close()

    def op_problems_list(self, p: _Params) -> dict[str, Any]:
        p.done()
        with self._history() as state:
            problems, checked_at = self._problems(state)
        return {"problems": problems, "checked_at": checked_at}

    def op_digest_send(self, p: _Params) -> dict[str, Any]:
        wait = p.get("wait", "bool", False)
        p.done()
        config = self._config()
        # before anything is marked sent
        self._require_named_ua_confirmed(config)
        with self._history(config) as state:
            rows = state.inbox_held()
            upcoming = state.upcoming_held()
            state.upcoming_release_held()
            if not rows and not upcoming:
                return {"unreachable": False, "items": [], "alerts": [], "notify_failures": []}
            settings = self._settings(state)
            priorities = state.priorities()
            updates = [_update(row) for row in [*rows, *upcoming]]
            labels = {(row["source"], row["target"]): row["label"] for row in [*rows, *upcoming]}
            state.inbox_set_notified(row["id"] for row in rows)
            alerts: list[dict[str, Any]] = []
            if settings["os_notifications"]:
                unread = [_update(row) for row in rows if row["read_at"] is None]
                wanted = notify.takes(notify.Rules(), unread, priorities, "send")
                if wanted:
                    alerts = [{"priority": "normal", "target": None, "item_ids": _ids(wanted)}]
            # save first
            state.flush()
            installed = notify.installed_versions(build_targets(config)[0])
            with Client(config.privacy, state) as client:
                failures = notify.send(
                    updates, labels, config.notify, client, priorities, digest="send",
                    installed=installed, wait=wait,
                )
                unreachable = wait and client.unreachable
            if unreachable:
                state.inbox_set_notified((row["id"] for row in rows), notified=False)
                state.upcoming_hold(row["id"] for row in upcoming)
                return {
                    "unreachable": True,
                    "items": [],
                    "alerts": [],
                    "notify_failures": [_problem(e) for e in failures],
                }
            if failures:
                problems, checked_at = self._problems(state)
                problems += [_problem(e) for e in failures]
                state.cache_set(
                    "app", "problems",
                    json.dumps({"checked_at": checked_at or stamp(), "problems": problems}, separators=(",", ":")),
                )
            return {
                "unreachable": False,
                "items": self._items(state, rows),
                "alerts": alerts,
                "notify_failures": [_problem(e) for e in failures],
            }

    def op_snapshot_write(self, p: _Params) -> dict[str, Any]:
        path = Path(p.get("path", "str", required=True)).expanduser()
        p.done()
        with self._history() as state:
            # History-derived text must stay encrypted/safe
            redacted = state.encrypted
            rows = [] if redacted else state.inbox_query(unread=True, limit=SNAPSHOT_ITEMS)[0]
            last_run = state.last_run()
            snapshot = {
                "version": 1,
                "written_at": stamp(),
                "last_check": stamp(last_run) if last_run else None,
                "unread": state.inbox_unread(),
                "redacted": redacted,
                "items": [
                    {k: row["label"] if k == "display" else row[k] for k in _SNAPSHOT_FIELDS}
                    for row in rows
                ],
            }
        try:
            crypto.write_private(path, json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        except crypto.EncryptionError as exc:
            raise ApiError("io_error", str(exc)) from exc
        return {"path": str(path), "redacted": redacted, "items": len(rows)}

    def op_config_init(self, p: _Params) -> dict[str, Any]:
        self_watch = p.get("self_watch", "bool", True)
        p.done()
        path = self.config_path()
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(STARTER_CONFIG if self_watch else _EMPTY_CONFIG, encoding="utf-8")
            return {"config_path": str(path), "created": True, "self_watch_added": self_watch}
        added = False
        if self_watch:
            path, text = self._config_text()
            change = add_to_config(text, "git", [SELF_WATCH])
            if change.applied:
                self._write_config(path, change.text)
                added = True
        return {"config_path": str(path), "created": False, "self_watch_added": added}

    # every config

    def op_configs_list(self, p: _Params) -> dict[str, Any]:
        p.done()
        default = default_error = None
        try:
            default = recorded_default()
            default_name()
        except ConfigError as exc:
            default_error = str(exc)
        rows = []
        for name in (DEFAULT_NAME, *configs.named()):
            setup = merging.named_setup(name)
            exists, encrypted, error = setup.config.is_file(), setup.encrypted, None
            if exists and not encrypted:
                try:
                    load_config(setup.config, allow_empty=True)
                except ConfigError as exc:
                    error = str(exc)
            rows.append({
                "name": name,
                "exists": exists,
                "encrypted": encrypted,
                "default": name == default,
                "config_path": str(setup.config),
                "history_path": str(setup.state),
                "error": error,
            })
        return {"configs": rows, "default": default, "default_error": default_error}

    def op_configs_set_default(self, p: _Params) -> dict[str, Any]:
        """For the CLI and future engines. This one keeps its config"""
        name = _config_param(p, "name")
        p.done()
        if name != DEFAULT_NAME:
            _require_config(name)
        return {"default": configs.set_default(name)}

    def op_configs_rename(self, p: _Params) -> dict[str, Any]:
        old, new = _config_param(p, "from"), _config_param(p, "to")
        p.done()
        _require_config(old)
        try:
            configs.check_rename(old, new)
        except ConfigError as exc:
            raise _bad(str(exc)) from exc
        own = self.config_name() == old
        if own:
            self._take_checking()
        try:
            configs.rename(old, new, timeout=self.lock_timeout)
            if own:
                self._now_named(old, new)
        except ConfigError as exc:
            raise ApiError("io_error", str(exc)) from exc
        finally:
            if own:
                self._checking.release()
        return {"name": new}

    def _now_named(self, old: str, new: str) -> None:
        if self.config_override is not None:
            self.config_override = named_config_path(new)
        else:
            self._default = Selected(named_config_path(new), named_state_path(new), new)
        if self.state_override is not None and self.state_override.resolve() == named_state_path(old).resolve():
            self.state_override = named_state_path(new)

    def op_configs_remove(self, p: _Params) -> dict[str, Any]:
        name = _config_param(p, "name")
        p.done()
        _require_config(name)
        if name == self.config_name():
            raise _bad(f"`{name}` is the config this engine uses, another engine must remove it")
        try:
            configs.check_remove(name)
        except ConfigError as exc:
            raise _bad(str(exc)) from exc
        failed = configs.remove(name, timeout=self.lock_timeout)
        if failed:
            raise ApiError("io_error", "; ".join(f"can't delete {trace.shown}: {why}" for trace, why in failed))
        return {"removed": name}

    def op_configs_merge(self, p: _Params) -> dict[str, Any]:
        """Merge other configs' items into this engine's"""
        given = p.get("from", "objects", required=True)
        delete = p.get("delete", "bool", False)
        test = p.get("test", "bool", False)
        allow_plaintext = p.get("allow_plaintext", "bool", False)
        p.done()
        if not self.config_path().is_file():
            raise ApiError("no_config", f"no config at {self.config_path()}; `config.init` creates one")
        if not given:
            raise _bad("`from` must name at least one config")
        own = self.config_name()
        sources: list[merging.Setup] = []
        try:
            for raw in given:
                setup = _merge_source(_Params(raw))
                if setup.name == own or setup.name in [s.name for s in sources]:
                    raise _bad(f"`{setup.name}` can't be merged into itself or listed twice")
                if delete and setup.name == DEFAULT_NAME:
                    raise _bad("the config named `default` can't be deleted. Merge it without `delete`")
                sources.append(setup)
            dest = merging.Setup(self.config_path(), self.state_path, own, self._unlocked)
            if not test:
                self._take_checking()
            try:
                merged = merging.merge(
                    dest, sources, allow_plaintext=allow_plaintext, delete=delete, test=test,
                    timeout=self.lock_timeout,
                )
            except merging.PlaintextUnconfirmed as exc:
                raise ApiError("plaintext_unconfirmed", str(exc)) from exc
            finally:
                if not test:
                    self._checking.release()
        finally:
            for setup in sources:
                if setup.unlocked is not None:
                    setup.unlocked.forget()
        return {"merged": [
            {
                "name": m.name,
                "added": [{"source": source, "entry": entry} for source, entry in m.added],
                "skipped": [{"source": source, "entry": entry} for source, entry in m.skipped],
                "settings": m.settings,
                "plaintext": m.plaintext,
                "proxy": m.proxy,
                "deleted": m.deleted,
                "delete_error": "; ".join(f"can't delete {path}: {why}" for path, why in m.failed) or None,
            }
            for m in merged
        ]}

    def op_shutdown(self, p: _Params) -> dict[str, Any]:
        p.done()
        return {}


def _privacy(privacy: PrivacyConfig) -> dict[str, Any]:
    """contract Privacy: `jitter`, `concurrency`, and `timeout` are what checks use, which fast and slow mode change"""
    return {
        "proxy": privacy.proxy,
        "fast_mode": privacy.fast_mode,
        "user_agent": privacy.user_agent,
        "jitter": list(request_gap(privacy)),
        "concurrency": max_in_flight(privacy),
        "timeout": request_timeout(privacy),
    }


def _webhook_input(raw: dict[str, Any]) -> Webhook:
    """contract WebhookInput, `headers` a list of name and value"""
    raw = dict(raw)
    headers = raw.pop("headers", None)
    if headers is not None:
        if not isinstance(headers, list) or not all(
            isinstance(h, dict) and set(h) == {"name", "value"} for h in headers
        ):
            raise _bad("a webhook's `headers` must be a list of objects with `name` and `value`")
        raw["headers"] = {}
        for header in headers:
            if not isinstance(header["name"], str) or not isinstance(header["value"], str):
                raise _bad("a header's `name` and `value` must be strings")
            if header["name"].lower() in (name.lower() for name in raw["headers"]):
                raise _bad(f"header {header['name']} is given twice")
            raw["headers"][header["name"]] = header["value"]
    try:
        return parse_webhook(raw, "")
    except ConfigError as exc:
        raise _bad(str(exc)) from exc


def _command_input(raw: dict[str, Any]) -> Command:
    if not isinstance(raw.get("run"), str):
        raise _bad("a command's `run` must be a string")
    try:
        return parse_command(raw, "")
    except ConfigError as exc:
        raise _bad(str(exc)) from exc


def _webhook_yaml(hook: Webhook) -> str | dict[str, Any]:
    """how `notify.set` writes ``hook``"""
    written: dict[str, Any] = {"url": hook.url}
    # only a chosen format; Automatic keeps following the URL
    if hook.format_given:
        written["format"] = hook.format
    if hook.headers:
        written["headers"] = dict(hook.headers)
    if hook.priority != "normal":
        written["priority"] = hook.priority
    if not hook.digest:
        written["digest"] = False
    if not hook.show_installed:
        written["show_installed"] = False
    return hook.url if len(written) == 1 else written


def _command_yaml(raw: dict[str, Any], command: Command) -> str | dict[str, Any]:
    """the command as typed"""
    run = raw["run"].strip()
    written: dict[str, Any] = {"run": run}
    if command.priority != "normal":
        written["priority"] = command.priority
    if not command.digest:
        written["digest"] = False
    return run if len(written) == 1 else written


def _join_argv(argv: list[str]) -> str:
    return subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)


def _test_update() -> tuple[Update, dict[Key, str]]:
    """for `notify.test`"""
    update = Update(
        source="youpdated",
        target="test",
        uid="test",
        title="Test notification from Youpdated",
        url="https://github.com/Void1-1/youpdated",
        published=datetime.now(timezone.utc).replace(microsecond=0),
        version=__version__,
        body="New updates will display like this.",
        tags=("test",),
    )
    return update, {("youpdated", "test"): "Youpdated"}


def _ids(updates: list[Update]) -> list[str]:
    return [inbox_id(*u.dedupe_key) for u in updates]


def _alerts(
    updates: list[Update], priorities: dict[Key, str], labels: dict[Key, str]
) -> list[dict[str, Any]]:
    """High priority: one alert per target. Normal: one for the remaining"""
    by_target: dict[Key, list[Update]] = {}
    normal = []
    for update in updates:
        if notify.priority_of(update, priorities) == "high":
            by_target.setdefault((update.source, update.target), []).append(update)
        else:
            normal.append(update)
    alerts: list[dict[str, Any]] = [
        {
            "priority": "high",
            "target": {"source": source, "key": key, "display": labels.get((source, key), key)},
            "item_ids": _ids(found),
        }
        for (source, key), found in by_target.items()
    ]
    if normal:
        alerts.append({"priority": "normal", "target": None, "item_ids": _ids(normal)})
    return alerts


def _app_release(data: Any, tag: str) -> dict[str, Any]:
    """`app.release`'s reply from GitHub's release JSON"""
    if not isinstance(data, dict):
        raise ApiError("not_found", f"GitHub's answer for {tag} wasn't a release")
    notes = data.get("body") if isinstance(data.get("body"), str) else None
    listed = {name: digest.lower() for name, digest in _NOTES_SHA256.findall(notes or "")}
    assets = []
    for asset in data.get("assets") or []:
        if not isinstance(asset, dict) or not isinstance(asset.get("name"), str):
            continue
        name = asset["name"]
        url = asset.get("browser_download_url")
        if not isinstance(url, str) or not url.startswith("https://"):
            continue
        digest = asset.get("digest")
        sha256 = (
            digest[len("sha256:"):].lower()
            if isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest)
            else listed.get(name)
        )
        size = asset.get("size")
        assets.append({
            "name": name,
            "url": url,
            "size": size if isinstance(size, int) and not isinstance(size, bool) and size >= 0 else None,
            "sha256": sha256,
        })
    published = parse_iso(data.get("published_at")) if isinstance(data.get("published_at"), str) else None
    name = data.get("name")
    page = data.get("html_url")
    return {
        "tag": tag,
        "name": name.strip() if isinstance(name, str) and name.strip() else tag,
        "notes": notes.replace("\r\n", "\n").strip() or None if notes else None,
        "url": page if isinstance(page, str) and page.startswith("https://") else None,
        "published": stamp(published) if published else None,
        "prerelease": data.get("prerelease") is True,
        "assets": assets,
    }


_HANDLERS: dict[str, Callable[[Engine, _Params], dict[str, Any]]] = {
    op: getattr(Engine, "op_" + op.replace(".", "_")) for op in OPS
}


def serve(engine: Engine, stdin: IO[bytes], stdout: IO[bytes]) -> int:
    """Answer requests from ``stdin`` until `shutdown`"""
    write_lock = threading.Lock()

    def write(message: dict[str, Any]) -> None:
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":")) + "\n"
        with write_lock:
            stdout.write(line.encode("utf-8"))
            stdout.flush()

    engine.emit = write
    lines: queue.Queue[bytes | None] = queue.Queue()

    def read() -> None:
        try:
            for raw in stdin:
                lines.put(raw)
        finally:
            lines.put(None)

    # Requests start in the order they arrive
    threading.Thread(target=read, name="youpdated-api-stdin", daemon=True).start()
    check: threading.Thread | None = None
    while (raw := lines.get()) is not None:
        if not raw.strip():
            continue
        try:
            request = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            write({"id": None, "ok": False, "error": _bad(f"not a JSON line: {exc}").to_dict()})
            continue
        rid = request.get("id") if isinstance(request, dict) else None
        if not isinstance(rid, int) or isinstance(rid, bool) or rid < 1:
            error = _bad("a request is an object with a positive integer `id`")
            write({"id": None, "ok": False, "error": error.to_dict()})
            continue
        if request.get("op") == "check":
            running = (check is not None and check.is_alive()) or engine.checking
            if running and not engine.fetching_icons:
                busy = ApiError("busy", "a check is already running").to_dict()
                write({"id": rid, "ok": False, "error": busy})
                continue

            def answer(request: dict[str, Any] = request, rid: int = rid) -> None:
                write({"id": rid, **engine.call(request)})
                engine.follow_up()

            check = threading.Thread(target=answer, name="youpdated-api-check", daemon=True)
            check.start()
            continue
        if request.get("op") == "notify.test":
            def answer_test(request: dict[str, Any] = request, rid: int = rid) -> None:
                write({"id": rid, **engine.call(request)})

            threading.Thread(target=answer_test, name="youpdated-api-notify-test", daemon=True).start()
            continue
        reply = engine.call(request)
        write({"id": rid, **reply})
        if request.get("op") == "shutdown" and reply["ok"]:
            break
    return 0


def _passphrase_param(p: _Params, name: str) -> str:
    """A passphrase"""
    value = p.get(name, "str", required=True)
    if not value:
        raise _bad(f"`{name}` must not be empty")
    return value


def _config_param(p: _Params, name: str) -> str:
    """A config's name"""
    try:
        return configs.check_name(p.get(name, "str", required=True))
    except ConfigError as exc:
        raise _bad(str(exc)) from exc


def _require_config(name: str) -> None:
    if not configs.exists(name):
        raise ApiError("not_found", f"no config named `{name}`")


def _try_opening(unlocked: crypto.Unlocked, config: Path, state: Path) -> None:
    """Raise unless ``unlocked`` opens whichever of a setup's files are encrypted"""
    for path, role in ((config, crypto.ROLE_CONFIG), (state, crypto.ROLE_HISTORY)):
        if crypto.is_encrypted_file(path):
            unlocked.open(path.read_bytes(), role, what=str(path))


def _merge_source(p: _Params) -> merging.Setup:
    """One of `configs.merge`'s ``from``, unlocked with its passphrase or key"""
    name = _config_param(p, "name")
    passphrase, key = p.get("passphrase", "str"), p.get("key", "str")
    p.done()
    if passphrase is not None and key is not None:
        raise _bad("give a config's `passphrase` or `key`, not both")
    _require_config(name)
    setup = merging.named_setup(name)
    if not setup.encrypted:
        return setup
    crypto.require_backend()
    if not passphrase and key is None:
        raise ApiError("config_locked", f"`{name}` is encrypted: its passphrase is needed to merge it")
    unlocked = crypto.Unlocked(passphrase) if key is None else crypto.Unlocked(key=_key_param(key))
    try:
        _try_opening(unlocked, setup.config, setup.state)
    except crypto.StaleKey as exc:
        raise ApiError("config_locked", f"the saved key no longer opens `{name}`: its passphrase is needed") from exc
    except crypto.WrongPassphrase as exc:
        raise ApiError("wrong_passphrase", str(exc)) from exc
    setup.unlocked = unlocked
    return setup


def _key_param(value: str) -> bytes:
    """``key``: a key from `key.get`"""
    try:
        key = base64.b64decode(value, validate=True)
    except ValueError:
        key = b""
    if len(key) != 32:
        raise _bad("`key` must be a key from `key.get`: 32 bytes, base64")
    return key


def main(args: argparse.Namespace) -> int:
    """`youpdated api serve`, or `youpdated api OP` once"""
    engine = Engine(args.config, args.state)
    if args.op == "serve":
        stdout = sys.stdout.buffer
        sys.stdout = sys.stderr
        code = serve(engine, sys.stdin.buffer, stdout)
        stdout.flush()
        sys.stderr.flush()
        os._exit(code)

    def show(reply: dict[str, Any]) -> int:
        print(json.dumps(reply, ensure_ascii=False))
        return 0 if reply["ok"] else 1

    try:
        params = json.loads(args.params) if args.params else {}
    except ValueError as exc:
        return show({"ok": False, "error": _bad(f"--params: not JSON: {exc}").to_dict()})
    if not isinstance(params, dict):
        return show({"ok": False, "error": _bad("--params must be a JSON object").to_dict()})
    if args.op == "key.get":
        return show({"ok": False, "error": _bad("`key.get` is only answered by `youpdated api serve`").to_dict()})
    try:
        locked = args.op not in _OPEN_OPS and engine.locked()
    except ConfigError:
        locked = False
    if locked:
        from . import keystore

        try:
            found = keystore.unlock(engine.config_name(), engine.config_path(), engine.state_path)
        except crypto.EncryptionError as exc:
            return show({"ok": False, "error": ApiError("locked", str(exc)).to_dict()})
        if found.passphrase is not None:
            request = {"op": "unlock", "passphrase": found.passphrase}
        else:
            assert found.key is not None
            request = {"op": "unlock", "key": base64.b64encode(found.key.secret).decode("ascii")}
        found.forget()
        unlocked = engine.call(request)
        if not unlocked["ok"]:
            return show(unlocked)
    code = show(engine.call({**params, "op": args.op}))
    # check's icons, after reply
    engine.follow_up()
    return code
