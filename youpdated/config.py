"""Config load validation.

A source entry either bare scalar or a mapping
"""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml
from platformdirs import PlatformDirs

from . import crypto
from .errors import YoupdatedError
from .versions import ANY_BUMP, BUMPS, FROM_TITLE, release

# appauthor=False for Windows: left unset, platformdirs falls back to app name as the author and nests everything under
# AppData\Local\youpdated\youpdated. macOS and Linux are unaffected.
_DIRS = PlatformDirs("youpdated", appauthor=False)

# The config used when none is named
DEFAULT_NAME = "default"
MAX_NAME = 32
# Lowercase only
NAME_RE = re.compile(rf"^[a-z0-9][a-z0-9_-]{{0,{MAX_NAME - 1}}}$")
_OLD_DEFAULT_CONFIG = "config.yaml"


class ConfigError(YoupdatedError):
    """Raised with a message meant to be shown to the user."""


@dataclass(kw_only=True)
class PrivacyConfig:
    proxy: str | None = None
    # Names Youpdated, same as the library; the CLI and engine parse configs with `rotate` instead
    user_agent: str = "youpdated"
    jitter: tuple[float, float] = (0.5, 3.0)
    concurrency: int = 4
    timeout: float = 20.0
    # Shorter gaps, and each host paced on its own instead of each site. See FAST_MODE_WARNING
    fast_mode: bool = False
    # For bad connections and strict rate limits: one request at a time, longer gaps, waits, and timeouts. See SLOW_MODE_NOTE
    slow_mode: bool = False

# More to be added potentially
WEBHOOK_FORMATS = ("json", "discord", "slack", "ntfy")


# target's priority, lowest first
PRIORITIES = ("low", "normal", "high")


@dataclass
class Webhook:
    url: str
    format: str = "json"
    headers: dict[str, str] = field(default_factory=dict)
    priority: str = "normal"
    # follow app's digest if set
    digest: bool = True
    # the config names `format:`
    format_given: bool = False
    # an update's `installed:` version, beside its own
    show_installed: bool = True


@dataclass
class Command:
    # once per update
    argv: list[str]
    priority: str = "normal"
    digest: bool = True


@dataclass
class NotifyConfig:
    webhooks: list[Webhook] = field(default_factory=list)
    commands: list[Command] = field(default_factory=list)
    timeout: float = 30.0

    @property
    def enabled(self) -> bool:
        return bool(self.webhooks or self.commands)


# top-level `ignore:` mapping applied to every source
IGNORE_ALL = "*"

# How long a seen item is kept after it last appeared in a fetch
DEFAULT_EXPIRY = timedelta(days=365)
# Shorter and conditional GETs stop paying off (see ``State.conditional_headers``)
MIN_EXPIRY = timedelta(days=1)

_DURATION_RE = re.compile(r"^(\d+)\s*([smhdwy])$", re.IGNORECASE)
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
MAX_DURATION = timedelta(days=365 * 100)


def parse_duration(value: str) -> timedelta:
    """Parse a window like ``7d``, ``12h``, ``2w``, ``1y``, up to 100y"""
    match = _DURATION_RE.match(value.strip())
    if not match:
        raise ValueError(f"`{value}` is not a duration like 30m, 12h, 7d, 2w, 1y")
    amount, unit = int(match.group(1)), match.group(2).lower()
    seconds = amount * {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "y": 31536000}[unit]
    if seconds > MAX_DURATION.total_seconds():
        raise ValueError(f"`{value}` is longer than 100y")
    if unit == "y":
        return timedelta(days=365 * amount)
    return timedelta(**{_UNITS[unit]: amount})


@dataclass
class Config:
    privacy: PrivacyConfig = field(default_factory=PrivacyConfig)
    sources: dict[str, list[Any]] = field(default_factory=dict)
    # Source name (or ``*``) -> update tags to drop
    ignore: dict[str, frozenset[str]] = field(default_factory=dict)
    # Source name (or ``*``) -> `versions:` rules, see :func:`parse_version_rules`
    versions: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Forget seen items absent from every fetch this long. ``None`` keeps them forever
    expiry: timedelta | None = DEFAULT_EXPIRY
    # Ask every source that can for its latest release, even at a request more per target
    track_latest: bool = False
    # Report items that aren't out yet first found as well as when out
    notify_upcoming: bool = False
    notify: NotifyConfig = field(default_factory=NotifyConfig)
    # editor `youpdated edit` opens
    editor: str | None = None
    # `about: version:`, the config's format
    version: int | None = None
    path: Path | None = None
    # Shown on check and edit, but not errors
    warnings: list[str] = field(default_factory=list)

    def ignored_tags(self, source: str) -> frozenset[str]:
        """The tags ignored for every target of ``source``, before entry rules"""
        return self.ignore.get(IGNORE_ALL, frozenset()) | self.ignore.get(
            source, frozenset()
        )

    def version_rules(self, *sources: str) -> dict[str, Any]:
        """`versions:` rules for every target of ``sources`` """
        merged: dict[str, Any] = {}
        for name in (IGNORE_ALL, *sources):
            merged.update(self.versions.get(name, {}))
        return merged


def config_dir() -> Path:
    return Path(_DIRS.user_config_dir)


def data_dir() -> Path:
    return Path(_DIRS.user_data_dir)


def configs_dir() -> Path:
    """Every config, the default included: ``configs/<name>.yaml``"""
    return config_dir() / "configs"


def history_dir() -> Path:
    """Every config's history: ``history/<name>-state.sqlite3``"""
    return data_dir() / "history"


def named_config_path(name: str) -> Path:
    return configs_dir() / f"{name}.yaml"


def named_state_path(name: str) -> Path:
    return history_dir() / f"{name}-state.sqlite3"


def default_config_path() -> Path:
    """The config *named* `default`. The one used without `-c` is :func:`default_name`'s"""
    return named_config_path(DEFAULT_NAME)


def default_state_path() -> Path:
    """The history of the config named `default`, which configs without a name share"""
    return named_state_path(DEFAULT_NAME)


def default_pointer_path() -> Path:
    """Holds the default config's name"""
    return config_dir() / "default-config"


def recorded_default() -> str:
    """The name ``default-config`` holds"""
    path = default_pointer_path()
    try:
        name = path.read_text(encoding="utf-8").strip().lower()
    except FileNotFoundError:
        return DEFAULT_NAME
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(
            f"can't read {path}, which names the default config: {exc}. "
            "Pick one with `youpdated configs set-default NAME`"
        ) from exc
    if not NAME_RE.match(name):
        raise ConfigError(
            f"{path} should hold a config's name, not {name[:MAX_NAME]!r}. "
            "Pick one with `youpdated configs set-default NAME`"
        )
    return name


def default_name() -> str:
    """The default config: what `youpdated` uses without `-c`"""
    name = recorded_default()
    if name != DEFAULT_NAME and not named_config_path(name).is_file():
        raise ConfigError(
            f"the default config is `{name}`, but there's no config with that name. "
            "Pick another with `youpdated configs set-default NAME`"
        )
    return name


def refuse_old_default() -> None:
    """Raise if 0.x's default config is all there is"""
    old = config_dir() / _OLD_DEFAULT_CONFIG
    if old.is_file() and not default_config_path().is_file():
        raise ConfigError(
            f"{old} is the default config of Youpdated 0.x, which this version doesn't read. "
            f"Run `youpdated migrate` with v0.7.0 first, which moves it to {default_config_path()}"
        )


def tool_dir() -> Path:
    """The folder holding the youpdated package: a checkout's root when run from source."""
    return Path(__file__).resolve().parent.parent


def project_config_paths() -> list[Path]:
    """Config files kept with a project: in the working directory, then beside the tool.

    Beside the tool lets a checkout's config work when run from elsewhere. For a pip install
    that folder is site-packages, which never has one.
    """
    folders = dict.fromkeys([Path.cwd(), tool_dir()])
    return [folder / name for folder in folders for name in ("youpdated.yaml", "youpdated.yml")]


def project_config() -> Path | None:
    """The project config used here, if there is one"""
    return next((path for path in project_config_paths() if path.is_file()), None)


def find_config(explicit: str | Path | None = None) -> Path | None:
    """Resolve the config file to use: --config, then a project config, then the default one."""
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise ConfigError(f"config file not found: {path}")
        return path
    project = project_config()
    if project is not None:
        return project
    name = default_name()
    path = default_config_path() if name == DEFAULT_NAME else named_config_path(name)
    return path if path.is_file() else None


def require_config(explicit: str | Path | None = None) -> Path:
    """:func:`find_config`, or an error that says to run `init`"""
    path = find_config(explicit)
    if path is None:
        refuse_old_default()
    if path is None:
        raise ConfigError(
            "no config file found. Run `youpdated init` to create one at "
            f"{default_config_path()}"
        )
    return path


def load_config(
    explicit: str | Path | None = None,
    passphrase: str | crypto.Unlocked | None = None,
    *,
    allow_empty: bool = False,
) -> Config:
    path = require_config(explicit)
    return parse_config_text(
        read_config_text(path, passphrase), path, allow_empty=allow_empty, require_format=True
    )


def parse_config_text(
    text: str,
    path: Path | None = None,
    *,
    allow_empty: bool = False,
    default_user_agent: str = "rotate",
    fix_hint: bool = True,
    require_format: bool = False,
) -> Config:
    """:func:`parse_config` for YAML text"""
    try:
        raw = yaml.safe_load(text) or {}
    except yaml.YAMLError as exc:
        where = f"{path}: " if path else ""
        raise ConfigError(f"{where}invalid YAML: {exc}") from exc
    return parse_config(
        raw,
        path=path,
        allow_empty=allow_empty,
        default_user_agent=default_user_agent,
        fix_hint=fix_hint,
        require_format=require_format,
    )


def read_config_text(path: Path, passphrase: str | crypto.Unlocked | None = None) -> str:
    """Config as YAML text, decrypting in memory first if it is encrypted."""
    blob = path.read_bytes()
    if crypto.is_encrypted(blob):
        if passphrase is None:
            raise ConfigError(f"{path} is encrypted; a passphrase is required")
        try:
            blob, _ = crypto.unlocked(passphrase).open(blob, crypto.ROLE_CONFIG, what=str(path))
        except crypto.StaleKey:
            # Not a problem with the config: the engine asks for the passphrase again
            raise
        except crypto.EncryptionError as exc:
            raise ConfigError(f"{path}: {exc}") from exc
    try:
        return blob.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(
            f"{path}: not UTF-8 text (byte {exc.start}); save it as UTF-8"
        ) from exc


def parse_config(
    raw: Any,
    path: Path | None = None,
    *,
    allow_empty: bool = False,
    default_user_agent: str = "rotate",
    fix_hint: bool = True,
    require_format: bool = False,
) -> Config:
    """``allow_empty``: a config watching nothing is fine, as it is for the app

    ``default_user_agent``: `settings.privacy.user_agent` when unset.
    The library passes ``youpdated``, so a host's traffic names itself unless changed.
    ``fix_hint``: warnings and errors suggest CLI commands to fix them, which the library turns off
    ``require_format``: refuse a config without `about: version:`
    """
    where = f"{path}: " if path else ""
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}top level must be a mapping")

    version = _parse_about(raw.get("about"), where)
    if require_format and version is None and raw:
        raise ConfigError(
            f"{where}missing `about: version: {CONFIG_FORMAT}`, so it's a config from Youpdated 0.x, "
            "which this version doesn't read. Run `youpdated migrate` with v0.7.0 first"
        )
    _check_sections(raw, where)
    settings = _settings(raw, where)
    privacy = _parse_privacy(settings.get("privacy") or {}, where, default_user_agent)

    sources_raw = raw.get("sources")
    # `sources:` holding only comments, as `init` writes it, is empty rather than missing
    if sources_raw is None and ("sources" in raw or allow_empty):
        sources_raw = {}
    if sources_raw is None:
        raise ConfigError(f"{where}missing required `sources:` section")
    if not isinstance(sources_raw, dict):
        raise ConfigError(f"{where}`sources` must be a mapping of source name -> list")

    sources: dict[str, list[Any]] = {}
    for name, entries in sources_raw.items():
        if entries is None:
            continue
        if not isinstance(entries, list):
            raise ConfigError(f"{where}`sources.{name}` must be a list")
        if entries:
            sources[str(name)] = entries

    if not sources and not allow_empty:
        hint = ": start with `youpdated add`" if fix_hint else ""
        raise ConfigError(f"{where}`sources` has no entries. Nothing to check{hint}")

    return Config(
        privacy=privacy,
        sources=sources,
        ignore=_parse_ignore(raw.get("ignore"), where),
        versions=_parse_versions(raw.get("versions"), where),
        expiry=_parse_expiry(settings.get("expiry", DEFAULT_EXPIRY), where),
        track_latest=_parse_flag(settings.get("track_latest", False), where, "track_latest"),
        notify_upcoming=_parse_flag(
            settings.get("notify_upcoming", False), where, "notify_upcoming"
        ),
        notify=_parse_notify(settings.get("notify"), where),
        editor=_parse_editor(settings.get("editor"), where),
        version=version,
        path=path,
    )


# Run-wide options, under `settings:`. `ignore:`, `versions:`, `sources:` are top level
SETTINGS_KEYS = ("privacy", "notify", "expiry", "track_latest", "notify_upcoming", "editor")
_TOP_LEVEL_KEYS = ("ignore", "versions", "sources")
# Every top-level key a config may have
SECTIONS = ("about", "settings", *_TOP_LEVEL_KEYS)

# The config format, `about: version:`.
CONFIG_FORMAT = 1
ABOUT_KEYS = ("version",)


def _parse_about(raw: Any, where: str) -> int | None:
    """`about: version:`"""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}`about` must be a mapping with `version: {CONFIG_FORMAT}`")
    unknown = set(raw) - set(ABOUT_KEYS)
    if unknown:
        raise ConfigError(
            f"{where}unknown `about` option(s): {', '.join(sorted(map(str, unknown)))}; "
            f"expected {', '.join(ABOUT_KEYS)}"
        )
    version = raw.get("version")
    if version is None:
        return None
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ConfigError(
            f"{where}`about.version` must be the config's format number, {CONFIG_FORMAT}; "
            f"got `{version}`"
        )
    if version > CONFIG_FORMAT:
        raise ConfigError(
            f"{where}this config is format {version}. This version reads "
            f"format {CONFIG_FORMAT}: update Youpdated to use this config."
        )
    return version


def _check_sections(raw: dict[Any, Any], where: str) -> None:
    misplaced = [str(key) for key in raw if key in SETTINGS_KEYS]
    if misplaced:
        raise ConfigError(
            f"{where}{', '.join(f'`{key}`' for key in misplaced)} "
            f"{'goes' if len(misplaced) == 1 else 'go'} under `settings:`, not at the top level"
        )
    unknown = [str(key) for key in raw if key not in SECTIONS]
    if unknown:
        raise ConfigError(
            f"{where}unknown top-level section(s): {', '.join(f'`{key}`' for key in unknown)}; "
            f"expected {', '.join(SECTIONS)}"
        )


def _settings(raw: dict[Any, Any], where: str) -> dict[str, Any]:
    """The `settings:` mapping"""
    section = raw.get("settings")
    if section is None:
        section = {}
    if not isinstance(section, dict):
        raise ConfigError(
            f"{where}`settings` must be a mapping of {', '.join(SETTINGS_KEYS)}"
        )
    misplaced = [str(key) for key in section if key in _TOP_LEVEL_KEYS]
    if misplaced:
        raise ConfigError(
            f"{where}{', '.join(f'`{key}`' for key in misplaced)} go at the top level, "
            "not under `settings:`"
        )
    unknown = set(section) - set(SETTINGS_KEYS)
    if unknown:
        raise ConfigError(
            f"{where}unknown `settings` option(s): {', '.join(sorted(map(str, unknown)))}; "
            f"expected {', '.join(SETTINGS_KEYS)}"
        )
    return section


def _parse_editor(raw: Any, where: str) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ConfigError(f"{where}`settings.editor` must be a command, a program's path, or an app's name")
    return raw.strip()


def _parse_expiry(raw: Any, where: str) -> timedelta | None:
    """Parse top-level ``expiry:``, a duration or ``never``"""
    if isinstance(raw, timedelta):
        return raw
    # YAML reads `off`/`no` as False
    if raw is False or (isinstance(raw, str) and raw.strip().lower() == "never"):
        return None
    message = f"{where}`settings.expiry` must be a duration like 180d, 52w, 1y (100y max), or `never`"
    if not isinstance(raw, str):
        raise ConfigError(message)
    try:
        expiry = parse_duration(raw)
    except ValueError as exc:
        raise ConfigError(message) from exc
    if expiry < MIN_EXPIRY:
        raise ConfigError(f"{where}`settings.expiry` must be at least 1d")
    return expiry


def _parse_flag(raw: Any, where: str, name: str) -> bool:
    if not isinstance(raw, bool):
        raise ConfigError(f"{where}`settings.{name}` must be true or false")
    return raw


def parse_ignore_list(value: Any, where: str, what: str) -> frozenset[str]:
    """Normalize an ``ignore:`` value"""
    if value is None:
        return frozenset()
    values = [value] if isinstance(value, str) else value
    if not isinstance(values, (list, tuple)):
        raise ConfigError(f"{where}`{what}` must be a tag or a list of tags")
    tags = set()
    for item in values:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError(f"{where}`{what}` entries must be non-empty tag names")
        tags.add(item.strip().lower())
    return frozenset(tags)


def _parse_ignore(raw: Any, where: str) -> dict[str, frozenset[str]]:
    """Parse top-level ``ignore:``"""
    if raw is None:
        return {}
    if isinstance(raw, (str, list, tuple)):
        tags = parse_ignore_list(raw, where, "ignore")
        return {IGNORE_ALL: tags} if tags else {}
    if not isinstance(raw, dict):
        raise ConfigError(
            f"{where}`ignore` must be a list of tags, or a mapping of "
            f"source name -> tags (`{IGNORE_ALL}` for every source)"
        )
    parsed: dict[str, frozenset[str]] = {}
    for name, value in raw.items():
        tags = parse_ignore_list(value, where, f"ignore.{name}")
        if tags:
            parsed[str(name)] = tags
    return parsed


VERSION_RULES = ("bump", "min", "match", "from")
_MIN_RE = re.compile(r"^v?\d+(?:\.\d+)*$", re.IGNORECASE)


def parse_version_rules(value: Any, where: str, what: str) -> dict[str, Any]:
    """Normalize a ``versions:`` mapping: ``bump`` a BUMPS name or ``any``, ``min`` a release, ``match`` a tuple of globs"""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(
            f"{where}`{what}` must be a mapping with `bump`, `min`, `match`, and/or `from`"
        )
    unknown = set(value) - set(VERSION_RULES)
    if unknown:
        raise ConfigError(
            f"{where}unknown `{what}` option(s): {', '.join(sorted(map(str, unknown)))}; "
            f"expected {', '.join(VERSION_RULES)}"
        )
    rules: dict[str, Any] = {}
    bump = value.get("bump")
    if bump is not None:
        choices = (*BUMPS, ANY_BUMP)
        if not isinstance(bump, str) or bump.strip().lower() not in choices:
            raise ConfigError(f"{where}`{what}.bump` must be one of {', '.join(choices)}")
        rules["bump"] = bump.strip().lower()
    lowest = value.get("min")
    if lowest is not None:
        rules["min"] = _parse_min(lowest, where, f"{what}.min")
    globs = value.get("match")
    if globs is not None:
        rules["match"] = _parse_match(globs, where, f"{what}.match")
    read_from = value.get("from")
    if read_from is not None:
        rules["from"] = _parse_from(read_from, where, f"{what}.from")
    return rules


def _parse_from(value: Any, where: str, what: str) -> str:
    """`from: title`, or a regex finding the version in a title"""
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(
            f"{where}`{what}` must be `title`, or a pattern in quotes that finds a version in a title"
        )
    text = value.strip()
    if text.lower() == FROM_TITLE:
        return FROM_TITLE
    try:
        re.compile(text)
    except re.error as exc:
        raise ConfigError(f"{where}`{what}` is not a valid pattern ({exc}): {text!r}") from None
    return text


TITLE_RULES = ("match", "ignore")


def parse_title_rules(value: Any, where: str, what: str = "titles") -> dict[str, tuple[str, ...]]:
    """An entry's ``titles:``: ``match`` and/or ``ignore``, each a glob or a list of globs"""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{where}`{what}` must be a mapping with `match` and/or `ignore`")
    unknown = set(value) - set(TITLE_RULES)
    if unknown:
        raise ConfigError(
            f"{where}unknown `{what}` option(s): {', '.join(sorted(map(str, unknown)))}; "
            f"expected {', '.join(TITLE_RULES)}"
        )
    return {
        name: _parse_match(value[name], where, f"{what}.{name}")
        for name in TITLE_RULES
        if value.get(name) is not None
    }


def _parse_match(value: Any, where: str, what: str) -> tuple[str, ...]:
    globs = value if isinstance(value, list) else [value]
    if not globs or not all(isinstance(glob, str) and glob.strip() for glob in globs):
        raise ConfigError(f"{where}`{what}` must be a pattern in quotes, or a list of them")
    return tuple(glob.strip() for glob in globs)


def _parse_min(value: Any, where: str, what: str) -> tuple[int, ...]:
    if isinstance(value, float):
        # 3.10 has already become 3.1 by now
        raise ConfigError(
            f"{where}`{what}` must be in quotes, as YAML reads {value} as a number "
            f'and drops trailing zeros (3.10 becomes 3.1): "{value}"'
        )
    # YAML reads `yes` and `no` as booleans, which are ints too
    readable = isinstance(value, (str, int)) and not isinstance(value, bool)
    text = str(value).strip() if readable else ""
    numbers = release(text) if _MIN_RE.match(text) else None
    if numbers is None:
        raise ConfigError(f'{where}`{what}` must be a version number like 2, "3.13", or "1.4.2"')
    return numbers


def parse_installed(value: Any, where: str, what: str = "installed") -> str | None:
    """An entry's ``installed:`` version as written"""
    if value is None:
        return None
    if isinstance(value, float):
        raise ConfigError(
            f"{where}`{what}` must be in quotes, as YAML reads {value} as a number "
            f'and drops trailing zeros: "{value}"'
        )
    readable = isinstance(value, (str, int)) and not isinstance(value, bool)
    text = str(value).strip() if readable else ""
    if release(text) is None:
        raise ConfigError(
            f"{where}`{what}` must be the version you have, with numbers to compare, like "
            f'"1.4.2" or "v3.13.0"; got {value!r}'
        )
    return text


def _parse_versions(raw: Any, where: str) -> dict[str, dict[str, Any]]:
    """Parse top-level ``versions:``"""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(
            f"{where}`versions` must be a mapping of rules, or of "
            f"source name -> rules (`{IGNORE_ALL}` for every source)"
        )
    rules = [str(key) for key in raw if key in VERSION_RULES]
    if rules:
        names = [str(key) for key in raw if key not in VERSION_RULES]
        if names:
            raise ConfigError(
                f"{where}`versions` mixes rules ({', '.join(rules)}) with source names "
                f"({', '.join(names)}); put the rules under `'{IGNORE_ALL}':`"
            )
        parsed = parse_version_rules(raw, where, "versions")
        return {IGNORE_ALL: parsed} if parsed else {}
    by_source: dict[str, dict[str, Any]] = {}
    for name, value in raw.items():
        parsed = parse_version_rules(value, where, f"versions.{name}")
        if parsed:
            by_source[str(name)] = parsed
    return by_source


def split_command(command: Any, where: str = "", name: str = "`settings.notify.command`") -> list[str]:
    """notify command as argv. A string is split like a shell would"""
    if isinstance(command, list):
        # YAML reads a `yes` or `off` as boolean, which would run as "True"/"False"
        if not command or not all(
            isinstance(part, (str, int, float)) and not isinstance(part, bool) and part != ""
            for part in command
        ):
            raise ConfigError(f"{where}{name} list must hold non-empty strings")
        return [str(part) for part in command]
    if not isinstance(command, str) or not command.strip():
        raise ConfigError(f"{where}{name} must be a command string or a list")
    try:
        if os.name == "nt":
            # posix=False keeps backslashes in Windows paths, but also keeps the quotes
            parts = shlex.split(command, posix=False)
            return [
                p[1:-1] if len(p) > 1 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts
            ]
        return shlex.split(command)
    except ValueError as exc:
        raise ConfigError(f"{where}{name}: {exc}: {command}") from exc


# best guess of a format
def guess_webhook_format(url: str) -> str:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host.removeprefix("ptb.").removeprefix("canary.") in ("discord.com", "discordapp.com"):
        return "discord"
    if host == "hooks.slack.com":
        return "slack"
    if host == "ntfy.sh":
        return "ntfy"
    return "json"


# RFC 9110 token characters. httpx accepted in a header name
_HEADER_NAME_RE = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")
_ENDPOINT_KEYS = {"priority", "digest"}
_WEBHOOK_KEYS = {"url", "format", "headers", "show_installed"} | _ENDPOINT_KEYS
_COMMAND_KEYS = {"run"} | _ENDPOINT_KEYS


def _parse_endpoint_rules(fields: dict[Any, Any], where: str, name: str) -> tuple[str, bool]:
    """An endpoint's `priority:` and `digest:`"""
    priority = fields.get("priority", "normal")
    if not isinstance(priority, str) or priority.strip().lower() not in PRIORITIES:
        raise ConfigError(f"{where}{name} `priority` must be one of {list(PRIORITIES)}")
    digest = fields.get("digest", True)
    if not isinstance(digest, bool):
        raise ConfigError(f"{where}{name} `digest` must be true or false")
    return priority.strip().lower(), digest


def parse_command(raw: Any, where: str) -> Command:
    """`command:` as a string or list, or a mapping with `run:` and options"""
    if not isinstance(raw, dict):
        return Command(split_command(raw, where))
    unknown = set(raw) - _COMMAND_KEYS
    if unknown:
        raise ConfigError(
            f"{where}unknown `settings.notify.command` option(s): "
            f"{', '.join(sorted(map(str, unknown)))}; expected {sorted(_COMMAND_KEYS)}"
        )
    if "run" not in raw:
        raise ConfigError(f"{where}`settings.notify.command` mapping needs `run:`, the command")
    priority, digest = _parse_endpoint_rules(raw, where, "`settings.notify.command`")
    return Command(split_command(raw["run"], where, "`settings.notify.command.run`"), priority, digest)


def parse_webhook(raw: Any, where: str) -> Webhook:
    fields = {"url": raw} if isinstance(raw, str) else raw
    if not isinstance(fields, dict):
        raise ConfigError(f"{where}`settings.notify.webhooks` entries must be a URL or a mapping")
    unknown = set(fields) - _WEBHOOK_KEYS
    if unknown:
        raise ConfigError(
            f"{where}unknown `settings.notify.webhooks` option(s): "
            f"{', '.join(sorted(map(str, unknown)))}; expected {sorted(_WEBHOOK_KEYS)}"
        )
    url = fields.get("url")
    url = url.strip() if isinstance(url, str) else ""
    try:
        parts = urlsplit(url)
    except ValueError:  # like an unclosed IPv6 bracket
        parts = None
    if parts is None or parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError(f"{where}`settings.notify.webhooks` entry needs an http(s) `url`")

    fmt = fields.get("format")
    format_given = fmt is not None
    if fmt is None:
        fmt = guess_webhook_format(url)
    elif not isinstance(fmt, str) or fmt.strip().lower() not in WEBHOOK_FORMATS:
        raise ConfigError(
            f"{where}`settings.notify.webhooks` format must be one of {list(WEBHOOK_FORMATS)}"
        )
    fmt = fmt.strip().lower()
    if fmt == "ntfy" and not parts.path.strip("/"):
        raise ConfigError(
            f"{where}`settings.notify.webhooks` ntfy URL needs a topic: https://ntfy.sh/my-topic"
        )

    headers = fields.get("headers") or {}
    if not isinstance(headers, dict) or not all(
        isinstance(k, str) and isinstance(v, (str, int)) and not isinstance(v, bool)
        for k, v in headers.items()
    ):
        raise ConfigError(f"{where}`settings.notify.webhooks` headers must map names to values")
    for name, value in headers.items():
        if not _HEADER_NAME_RE.fullmatch(name):
            raise ConfigError(f"{where}`settings.notify.webhooks` header name is not valid: {name!r}")
        if any(c in str(value) for c in "\r\n\0"):
            raise ConfigError(
                f"{where}`settings.notify.webhooks` header {name} has a line break in its value"
            )
    priority, digest = _parse_endpoint_rules(fields, where, "`notify.webhooks`")
    show_installed = fields.get("show_installed", True)
    if not isinstance(show_installed, bool):
        raise ConfigError(f"{where}`notify.webhooks` `show_installed` must be true or false")
    return Webhook(
        url=url,
        format=fmt,
        headers={k: str(v) for k, v in headers.items()},
        priority=priority,
        digest=digest,
        format_given=format_given,
        show_installed=show_installed,
    )


def _parse_notify(raw: Any, where: str) -> NotifyConfig:
    """Parse top-level ``notify:``"""
    if raw is None:
        return NotifyConfig()
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}`settings.notify` must be a mapping with `webhooks` and/or `command`")

    notify = NotifyConfig()
    hooks = raw.get("webhooks")
    if hooks is not None:
        for hook in hooks if isinstance(hooks, list) else [hooks]:
            notify.webhooks.append(parse_webhook(hook, where))

    command = raw.get("command")
    if command is not None:
        notify.commands.append(parse_command(command, where))

    timeout = raw.get("timeout")
    if timeout is not None:
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            raise ConfigError(f"{where}`settings.notify.timeout` must be a positive number of seconds")
        notify.timeout = float(timeout)

    unknown = set(raw) - {"webhooks", "command", "timeout"}
    if unknown:
        raise ConfigError(
            f"{where}unknown `settings.notify` option(s): {', '.join(sorted(map(str, unknown)))}"
        )
    return notify


def _parse_privacy(raw: Any, where: str, default_user_agent: str = "rotate") -> PrivacyConfig:
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}`settings.privacy` must be a mapping")

    privacy = PrivacyConfig(user_agent=default_user_agent)

    proxy = raw.get("proxy")
    if proxy is not None:
        if not isinstance(proxy, str) or "://" not in proxy:
            raise ConfigError(
                f"{where}`settings.privacy.proxy` must be a URL like socks5://127.0.0.1:9050"
            )
        privacy.proxy = proxy

    ua = raw.get("user_agent")
    if ua is not None:
        if not isinstance(ua, str) or not ua.strip():
            raise ConfigError(
                f"{where}`settings.privacy.user_agent` must be 'rotate', 'youpdated', or a UA string"
            )
        keyword = ua.strip().lower()
        privacy.user_agent = keyword if keyword in ("rotate", "youpdated") else ua

    jitter = raw.get("jitter")
    if jitter is not None:
        if (
            not isinstance(jitter, (list, tuple))
            or len(jitter) != 2
            or not all(isinstance(v, (int, float)) and v >= 0 for v in jitter)
        ):
            raise ConfigError(f"{where}`settings.privacy.jitter` must be [min, max] non-negative seconds")
        low, high = float(jitter[0]), float(jitter[1])
        if low > high:
            raise ConfigError(f"{where}`settings.privacy.jitter` min must not exceed max")
        privacy.jitter = (low, high)

    fast_mode = raw.get("fast_mode")
    if fast_mode is not None:
        if not isinstance(fast_mode, bool):
            raise ConfigError(f"{where}`settings.privacy.fast_mode` must be true or false")
        privacy.fast_mode = fast_mode

    slow_mode = raw.get("slow_mode")
    if slow_mode is not None:
        if not isinstance(slow_mode, bool):
            raise ConfigError(f"{where}`settings.privacy.slow_mode` must be true or false")
        privacy.slow_mode = slow_mode
    if privacy.fast_mode and privacy.slow_mode:
        raise ConfigError(f"{where}`settings.privacy.fast_mode` and `slow_mode` can't both be on: pick one")

    for name, cast, check in (
        ("concurrency", int, lambda v: v >= 1),
        ("timeout", float, lambda v: v > 0),
    ):
        value = raw.get(name)
        if value is None:
            continue
        if not isinstance(value, (int, float)) or isinstance(value, bool) or not check(cast(value)):
            raise ConfigError(f"{where}`settings.privacy.{name}` must be a positive number")
        setattr(privacy, name, cast(value))

    return privacy


# Shown on every check in fast mode
FAST_MODE_WARNING = (
    "fast mode: each host can get several requests at once, a few started together and the rest up to 0.04s "
    "apart instead of `settings.privacy.jitter`, and hosts of one site are paced apart. Traffic will look automated, so sites may rate limit or block it, "
    "and it's easier to single out and link to you, even through a proxy. See docs/privacy.md."
)


# Shown on every check in slow mode, since it can take many times longer
SLOW_MODE_NOTE = (
    "slow mode: one request at a time, at least 3-10s apart on each site, with longer timeouts, more retries, "
    "and waits of up to 5 minutes when a site asks. Checks take much longer."
)


# `user_agent: youpdated` with encryption and a proxy
NAMED_UA_WARNING = (
    "`user_agent: youpdated` names Youpdated and its version in requests. This setup is "
    "secured with encryption and a proxy, but that setting identifies check traffic. "
    "`user_agent: rotate` blends in more. See docs/privacy.md."
)
NAMED_UA_UNCONFIRMED = (
    "`user_agent: youpdated` on an encrypted and proxied setup must be confirmed before "
    "anything is sent: run `youpdated check` in a terminal, or set `user_agent: rotate`. "
    "Nothing was sent."
)
# kv row in the history: `user_agent: youpdated` was confirmed
NAMED_UA_CONFIRMED = ("meta", "named_user_agent_confirmed")


def names_itself_privately(config: Config, encrypted: bool) -> bool:
    """`user_agent: youpdated` on an encrypted, proxied setup, see :data:`NAMED_UA_WARNING`"""
    return encrypted and bool(config.privacy.proxy) and config.privacy.user_agent == "youpdated"


# What `youpdated init` writes. Everything else is in docs/configuration.md.
INIT_CONFIG = """\
# youpdated config. Add to it with `youpdated add`, or edit it with `youpdated edit`.
# Every option: https://void1-1.github.io/youpdated/configuration/

about:
  version: 1   # the config's format

settings:
  privacy:
    # proxy: socks5://127.0.0.1:9050   # route every request through a proxy, like Tor
    user_agent: rotate     # 'rotate', 'youpdated', or a fixed UA string
    jitter: [0.5, 3.0]     # random delay, in seconds, between hits on one site
    concurrency: 4         # requests in flight at once; fast mode raises 4 or more to at least 64
    timeout: 20            # seconds before a request is given up on

  # Push each run's new updates to webhooks or commands
  # notify:

# Update types to drop, like prereleases
# ignore:

# Versions to report, like only major bumps
# versions:

sources:
  # git:
  #   - Void1-1/youpdated
"""

# A full config, every source and most options for tests and as a reference
EXAMPLE_CONFIG = """\
# youpdated config: every source entry is a bare value or a mapping.

about:
  version: 1   # the config's format

settings:
  privacy:
    # Route every request through a proxy. Works with Tor's default SOCKS port.
    # proxy: socks5://127.0.0.1:9050
    user_agent: rotate     # 'rotate', 'youpdated', or a fixed UA string
    jitter: [0.5, 3.0]     # random delay, in seconds, between hits on one site
    concurrency: 4         # requests in flight at once; fast mode raises 4 or more to at least 64
    timeout: 20
    # Faster checks: much shorter gaps, but traffic can look automated and it is easier
    # to single out and link to you. Read docs/privacy.md before enabling.
    # fast_mode: true
    # Slower checks for a bad connection or a site that rate limits: one request at a
    # time, longer gaps and timeouts, more retries. Can't be combined with fast_mode.
    # slow_mode: true

  # Forget items that haven't appeared in any fetch for this long. Default 1y
  # expiry: 1y

  # Also ask git forges and Steam for the latest release (or update post) of each
  # entry, in case busier ones pushed it out of the list. One more request per entry.
  # track_latest: true

  # Also report any future updates when first found.
  # notify_upcoming: true

  # The editor `youpdated edit` opens: a command, a program's path, or app's name on
  # macOS. Default: $VISUAL, $EDITOR, or the system's text editor.
  # editor: code

  # Push each run's new updates to a webhook and/or a command run once per update.
  # notify:
  #   webhooks:
  #     - https://ntfy.sh/my-private-topic
  #   command: notify-send "{label}" "{title}"

# Drop update types you don't want. A bare list applies
# everywhere; a mapping narrows it to one source ('*' means all).
# ignore:
#   '*': [prerelease]
#   git: [commit]

# Report only some versions: `bump: major` keeps 4.0.0 and drops 3.9.1 (or
# `minor`, `patch`), `min` drops versions below it, and `match: "v3.12.*"` keeps
# only versions the pattern fits. Takes the same forms as ignore:, and an entry
# can have its own.
# versions:
#   npm: {bump: major}

sources:
  # GitHub, GitLab, Codeberg, or any Forgejo/Gitea instance
  git:
    - python/cpython                     # owner/repo means GitHub
    - repo: astral-sh/uv
      watch: [releases, commits]
      # Per-entry rules add to the ones above.
      ignore: [prerelease]
    - https://gitlab.com/gitlab-org/cli
    - codeberg.org/forgejo/forgejo

  npm:
    - express
    - "@types/node"

  homebrew:
    - wget
    - cask:firefox

  pypi:
    - httpx
    - youpdated

  steam:
    - 440
    - appid: 730
      name: Counter-Strike 2

  itch:
    # Watches devlog posts and new builds; most games have one.
    - https://hempuli.itch.io/baba-is-you
    - url: https://aak581.itch.io/engineering-marvels-from-hell
      watch: [devlog, releases]

  youtube:
    - "@NASA"
    # - playlist: PLxxxxxxxxxxxxxxxx

  browser:
    - chrome
    - brave
    - firefox
    - browser: edge
      platform: windows
      channel: beta

  # Anything else with a RSS/Atom feed
  feed:
    - https://blog.rust-lang.org/feed.xml
    - url: https://github.com/obsidianmd/obsidian-releases/releases.atom
      name: Obsidian

  # A JSON or YAML version tracking file:
  # json:
  #   - https://example.com/app/latest.yml

  # Anything without a feed:
  # webpage:
  #   - https://www.videolan.org/vlc/
"""
