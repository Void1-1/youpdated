"""Merging configs

`youpdated configs merge` and the engine's `configs.merge` both use :func:`merge`.
"""

from __future__ import annotations

import os
import stat
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any, Iterable, Sequence

from . import configs, crypto, edit
from .config import DEFAULT_NAME, Config, ConfigError, load_config, read_config_text
from .registry import canonical_name, get_source
from .runner import build_targets
from .sources.base import scalar_key
from .state import LOCK_TIMEOUT, State, state_lock
from .versions import VersionRules, format_release


@dataclass
class Setup:
    """A config to merge"""

    config: Path
    state: Path
    # Its name, or None for a config by path
    name: str | None = None
    unlocked: crypto.Unlocked | None = None

    @property
    def shown(self) -> str:
        return self.name or str(self.config)

    @property
    def encrypted(self) -> bool:
        return any(crypto.is_encrypted_file(path) for path in (self.config, self.state))

    def read(self) -> tuple[str, Config, State]:
        """Its config text, the config, and history"""
        if not self.config.is_file():
            raise ConfigError(f"no config at {self.config}")
        unlocked = self.unlocked if self.encrypted else None
        config_key = unlocked if crypto.is_encrypted_file(self.config) else None
        text = read_config_text(self.config, config_key)
        config = load_config(self.config, config_key, allow_empty=True)
        return text, config, State(self.state, passphrase=unlocked, read_only=True)


def named_setup(name: str) -> Setup:
    return Setup(configs.named_config_path(name), configs.named_state_path(name), name)


@dataclass
class Merged:
    name: str
    added: list[tuple[str, str]] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    settings: list[str] = field(default_factory=list)
    plaintext: bool = False
    proxy: bool = False
    deleted: bool = False
    failed: list[tuple[str, str]] = field(default_factory=list)


class PlaintextUnconfirmed(ConfigError):
    """An encrypted config would be written into an unencrypted one"""


def merge(
    dest: Setup,
    sources: Sequence[Setup],
    *,
    allow_plaintext: bool = False,
    delete: bool = False,
    test: bool = False,
    timeout: float = LOCK_TIMEOUT,
) -> list[Merged]:
    """Merge ``sources`` into ``dest``"""
    _check(dest, sources)
    if delete and any(setup.name in (None, DEFAULT_NAME) for setup in sources):
        raise ConfigError("the config named `default` can't be deleted, so merge it without deleting it")
    setups = [dest, *sources]
    with ExitStack() as locks:
        if not test:
            for setup in sorted(setups, key=lambda s: str(s.state)):
                locks.enter_context(state_lock(setup.state, timeout))
        results = _merge(dest, sources, allow_plaintext=allow_plaintext, test=test)
        if delete and not test:
            for setup, result in zip(sources, results):
                assert setup.name is not None
                was_default = configs.is_default(setup.name)
                _note(result, configs.remove_files(setup.name))
                if was_default and dest.name is not None and not configs.exists(setup.name):
                    configs.set_default(dest.name)
    if delete and not test:
        for setup, result in zip(sources, results):
            assert setup.name is not None
            _note(result, configs.remove_lock(setup.name))
            result.deleted = not configs.exists(setup.name)
    return results


def _note(result: Merged, failed: Iterable[tuple[Any, str]]) -> None:
    result.failed += [(trace.shown, why) for trace, why in failed]


def _check(dest: Setup, sources: Sequence[Setup]) -> None:
    if not sources:
        raise ConfigError("name at least one config to merge")
    seen = {dest.config.resolve(), dest.state.resolve()}
    for setup in sources:
        for path in (setup.config.resolve(), setup.state.resolve()):
            if path in seen:
                raise ConfigError(f"`{setup.shown}` can't be merged into itself or listed twice")
            seen.add(path)


def _merge(dest: Setup, sources: Sequence[Setup], *, allow_plaintext: bool, test: bool) -> list[Merged]:
    encrypted = dest.encrypted
    # The two files can differ: a config replaced by hand is plain beside a history that's still encrypted
    config_encrypted = crypto.is_encrypted_file(dest.config)

    def exposes(setup: Setup) -> bool:
        """If something encrypted in ``setup`` would be written unencrypted"""
        return (
            crypto.is_encrypted_file(setup.config) and not config_encrypted
            or crypto.is_encrypted_file(setup.state) and not encrypted
        )

    exposed = [setup.shown for setup in sources if exposes(setup)]
    if exposed and not allow_plaintext and not test:
        raise PlaintextUnconfirmed(
            f"{', '.join(f'`{name}`' for name in exposed)} {'is' if len(exposed) == 1 else 'are'} encrypted and "
            f"{_plain_part(dest)} isn't, so merging would write what "
            f"{'it follows' if len(exposed) == 1 else 'they follow'}{'' if encrypted else ' and the history'} "
            "unencrypted. Nothing was merged"
        )

    text, config, state = dest.read()
    with state:
        history = state.copied()
    followed = _followed(config)
    results = []
    with history:
        for setup in sources:
            _, other, other_state = setup.read()
            with other_state:
                theirs = _followed(other)
                filtered = {
                    key for key, rules in theirs.items()
                    if key in followed and rules != followed[key] and any(_leaves_out(rule) for rule in rules)
                }
                history.absorb(other_state, followed, filtered)
            followed = {**theirs, **followed}
            result = Merged(
                setup.shown,
                settings=_differing(other, config),
                plaintext=exposes(setup),
                proxy=bool(other.privacy.proxy) and other.privacy.proxy != config.privacy.proxy,
            )
            text = _add_entries(text, config, other, result)
            results.append(result)
        image = history.image()
    if test:
        return results

    files = [
        _sealed(dest.config, text.encode("utf-8"), dest.unlocked if config_encrypted else None,
                crypto.ROLE_CONFIG),
        _sealed(dest.state, image, dest.unlocked if encrypted else None, crypto.ROLE_HISTORY),
    ]
    modes = {path: stat.S_IMODE(path.stat().st_mode) for path, _ in files if path.exists()}
    crypto.write_together(files)
    for path, mode in modes.items():
        with suppress(OSError):
            os.chmod(path, mode)
    return results


def _plain_part(dest: Setup) -> str:
    return f"the config file of `{dest.shown}`" if dest.encrypted else f"`{dest.shown}`"


def _followed(config: Config) -> dict[tuple[str, str], list[VersionRules]]:
    """Each target's `versions:` rules, from every entry it's listed in"""
    found: dict[tuple[str, str], list[VersionRules]] = {}
    for target in build_targets(config)[0]:
        found.setdefault((target.source, target.key), []).append(target.versions)
    return found


def _leaves_out(rules: VersionRules) -> bool:
    """If they can leave out an item that's recorded as seen: what `match:` doesn't take isn't recorded"""
    return any(rule is not None for rule in (rules.bump, rules.min, rules.installed))


def _sealed(path: Path, payload: bytes, unlocked: crypto.Unlocked | None, role: int) -> tuple[Path, bytes]:
    return path, payload if unlocked is None else unlocked.seal(payload, role, crypto.header_of(path))


def _add_entries(text: str, config: Config, other: Config, result: Merged) -> str:
    """``text`` with ``other``'s entries it doesn't follow yet"""
    for name, entries in other.sources.items():
        values = [_with_general_rules(entry, name, config, other) for entry in entries]
        try:
            change = edit.add_to_config(text, name, values)
        except ConfigError as exc:
            raise ConfigError(f"can't merge `{result.name}`: {exc}. Nothing was merged") from exc
        text = change.text
        source = canonical_name(name)
        result.added += [(source, value) for value in change.applied]
        result.skipped += [(source, value) for value in change.skipped]
    return text


def _with_general_rules(entry: Any, listed: str, config: Config, other: Config) -> str | dict[str, Any]:
    """``entry`` with the rules it ran under from ``other``'s top-level `ignore:` and `versions:`"""
    source = canonical_name(listed)
    ignore = other.ignored_tags(source) | other.ignored_tags(listed)
    ignore -= config.ignored_tags(source)
    theirs, ours = other.version_rules(source, listed), config.version_rules(source)
    versions = {
        rule: _written(rule, value) for rule, value in theirs.items() if ours.get(rule) != value
    }
    if isinstance(entry, dict):
        fields_ = dict(entry)
    elif not ignore and not versions:
        return str(entry)
    else:
        handler = get_source(listed)
        name = scalar_key(handler, entry) if handler is not None else None
        if name is None:
            raise ConfigError(
                f"can't merge `{edit.entry_text(entry)}` under `sources: {listed}:`: it can't take the rules in "
                f"{other.path}'s `ignore:` or `versions:`. Add it by hand first. Nothing was merged"
            )
        fields_ = {name: entry}
    if ignore:
        own = fields_.get("ignore") or []
        own = [own] if isinstance(own, str) else list(own)
        have = {str(tag).strip().lower() for tag in own}
        fields_["ignore"] = own + sorted(ignore - have)
    if versions:
        fields_["versions"] = {**versions, **(fields_.get("versions") or {})}
    return fields_


def _written(rule: str, value: Any) -> Any:
    """A parsed `versions:` rule"""
    if rule == "min":
        return format_release(value)
    if rule == "match":
        return value[0] if len(value) == 1 else list(value)
    return value


def _differing(other: Config, config: Config) -> list[str]:
    """Settings ``other`` has that ``config`` doesn't have, by name"""
    found = [
        f"{section}.{f.name}"
        for section in ("privacy", "notify")
        for f in fields(getattr(other, section))
        if getattr(getattr(other, section), f.name) != getattr(getattr(config, section), f.name)
    ]
    found = ["notify.command" if name == "notify.commands" else name for name in found]
    return found + [
        name for name in ("expiry", "track_latest", "notify_upcoming", "editor")
        if getattr(other, name) != getattr(config, name)
    ]
