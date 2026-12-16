"""Turns a config into a set of fetches and updates."""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Protocol, runtime_checkable

from .config import (
    IGNORE_ALL,
    Config,
    parse_duration,
    parse_ignore_list,
    parse_installed,
    parse_title_rules,
    parse_version_rules,
)
from .http import FAST_CONCURRENCY, Client, Validator
from .models import UPCOMING, RunError, Target, TitleRules, Update, is_stale, is_upcoming
from .registry import all_sources, canonical_name
from .sources.base import is_versioned, item_noun
from .state import State, stamp
from .versions import Highest, VersionRules, highest, release

# ``(source, key)`` of a target
Key = tuple[str, str]

# Most targets checked at once; the client still sends at most `privacy.concurrency` requests at a time
MAX_WORKERS = 64
# Names the run's worker threads, so the CLI can tell them from any other thread
WORKER_PREFIX = "youpdated-check"
# A target listing this many new items or more may have had more than it lists
GAP_MIN = 5


@dataclass
class _Pending:
    """What a run has to record, see :func:`record`"""

    seen: list[Update]
    validators: list[Validator]
    links: list[tuple[str, str, str]]
    succeeded: dict[Key, Target]
    # Ignore and `match:` rules of each entry fetched cleanly, by key
    rules: dict[Key, list[frozenset[str]]]
    # Highest releases of each target with a `bump:` rule
    highest: list[tuple[str, str, str]]
    keep_targets: set[Key]
    keep_sources: set[str]
    # The newest item of each target fetched
    latest: list[Update] = field(default_factory=list)
    # ``(source, key, message)`` of each failing target
    failed: list[tuple[str, str, str]] = field(default_factory=list)
    # Item before `bump:` target's highest release
    top: list[Update] = field(default_factory=list)
    # Items not out yet
    upcoming: list[Update] = field(default_factory=list)


@dataclass
class RunResult:
    updates: list[Update] = field(default_factory=list)
    errors: list[RunError] = field(default_factory=list)
    targets: list[Target] = field(default_factory=list)
    # Every target fetched this run was new, so nothing was reported
    baseline: bool = False
    # Targets fetched for the first time; their items were recorded, not reported
    baselined: list[Target] = field(default_factory=list)
    # The newest item of each of those
    baseline_items: list[Update] = field(default_factory=list)
    total_fetched: int = 0
    # Items dropped by an `ignore:` rule or `versions: {match:}`, before any new/seen comparison
    ignored: int = 0
    # New items `bump:` or `min:` removed; unlike ignore, theyre recorded as seen
    filtered: int = 0
    # Seen items forgotten this run for passing the `expiry:`
    pruned: int = 0
    # Config that does nothing, not a failure
    warnings: list[str] = field(default_factory=list)
    # Targets whose every listed item was new, by how many: more may have come out than a
    # source lists (a channel's feed shows its last 15 videos), so older ones may be missing
    gaps: dict[Key, int] = field(default_factory=dict)
    # Items not out yet, each tagged `upcoming`
    upcoming: list[Update] = field(default_factory=list)
    # Those found for the first time, with `settings.notify_upcoming`, to report with `updates`
    announced: list[Update] = field(default_factory=list)
    _pending: _Pending | None = field(default=None, repr=False, compare=False)

    @property
    def ok(self) -> bool:
        return not self.errors


@runtime_checkable
class ProgressReporter(Protocol):
    def run_started(self, total: int) -> None:
        """``total`` targets to be fetched."""

    def target_started(self, target: Target) -> None:
        """``target`` has been picked up by a worker."""

    def target_finished(self, target: Target, error: Exception | None) -> None:
        """``target`` is done, with the exception it raised or ``None``."""


# ``--since`` takes the same durations as ``expiry:``
parse_since = parse_duration


def build_targets(config: Config) -> tuple[list[Target], list[RunError]]:
    available = all_sources()
    targets: list[Target] = []
    errors: list[RunError] = []

    for name, entries in config.sources.items():
        canonical = canonical_name(name)
        source = available.get(canonical)
        if source is None:
            errors.append(
                RunError(
                    source=name,
                    target="-",
                    message=f"unknown source `{name}`; known sources: "
                    + ", ".join(sorted(available)),
                )
            )
            continue
        base = config.ignored_tags(canonical)
        base_versions = config.version_rules(canonical)
        if canonical != name:
            # `ignore: {github: [...]}` still covers entries listed under `github:`
            base |= config.ignored_tags(name)
            base_versions = config.version_rules(canonical, name)
        for entry in entries:
            # One bad entry is reported on its own; the rest of the source still runs
            try:
                entry_ignore, entry_versions, installed, titles, cleaned = _split_entry_rules(
                    entry, name
                )
                versions = VersionRules.from_parts({**base_versions, **entry_versions})
                if installed is not None:
                    versions = replace(versions, installed=installed)
                for target in source.targets([cleaned]):
                    target.ignore = base | entry_ignore
                    target.versions = versions
                    target.titles = TitleRules.from_parts(titles)
                    target.track_latest = config.track_latest
                    targets.append(target)
            except Exception as exc:
                errors.append(RunError(source=canonical, target="-", message=str(exc)))

    return targets, errors


def rule_warnings(config: Config) -> list[str]:
    """The config's own warnings, then `ignore:` and `versions:` keys with no source in config"""
    listed = set(config.sources) | {canonical_name(name) for name in config.sources}
    warnings = list(config.warnings)
    for section, names in (("ignore", config.ignore), ("versions", config.versions)):
        for name in names:
            if name == IGNORE_ALL or name in listed:
                continue
            message = (
                f"`{section}.{name}` covers nothing: no entries are listed under `sources.{name}`"
            )
            canonical = canonical_name(name)
            if canonical != name and canonical in listed:
                message += f"; the ones under `sources.{canonical}` need `{section}.{canonical}`"
            warnings.append(message)
    return warnings + _unversioned_warnings(config)


# What `versions:` does with items that have a version
_COMPARING_RULES = ("bump", "min", "match")


def _unversioned_warnings(config: Config) -> list[str]:
    """`versions:` and `installed:` being set on a source whose items have no versions (without `from`)"""
    available = all_sources()
    warnings = []
    for name, entries in config.sources.items():
        canonical = canonical_name(name)
        source = available.get(canonical)
        if source is None or is_versioned(source):
            continue
        own = {**config.versions.get(canonical, {}), **config.versions.get(name, {})}
        reads = "from" in config.version_rules(canonical, name)
        flagged: list[str] = []
        reading = 0
        for entry in entries:
            try:
                _, versions, installed, _, cleaned = _split_entry_rules(entry, name)
            except Exception:  # build_targets reports a bad entry
                continue
            if "from" in versions:
                reading += 1
                continue
            if reads:
                continue
            what = [
                f"`{rule}:`"
                for rule, set_ in (
                    ("versions", bool(set(_COMPARING_RULES) & versions.keys())),
                    ("installed", installed is not None),
                )
                if set_
            ]
            if not what:
                continue
            try:
                keys = [t.key for t in source.targets([cleaned])]
            except Exception:
                keys = []
            flagged.append(" and ".join(what) + (f" on {', '.join(keys)}" if keys else ""))
        if not reads and set(_COMPARING_RULES) & own.keys() and reading < len(entries):
            where = " on entries without `from:`" if reading else ""
            flagged.insert(0, f"`versions.{name}`{where}")
        if flagged:
            warnings.append(
                f"sources.{name}: {item_noun(source, 2)} have no versions to compare, so "
                f"{'; '.join(flagged)} {'does' if len(flagged) == 1 else 'do'} nothing. "
                "Use `ignore:` or `titles:`, or `versions: {from: title}` to read a version "
                "from each title"
            )
    return warnings


# An entry's keys the source never sees
ENTRY_RULE_KEYS = ("ignore", "versions", "installed", "titles")


def _split_entry_rules(
    entry: Any, source: str
) -> tuple[frozenset[str], dict[str, Any], str | None, dict[str, tuple[str, ...]], Any]:
    """Take `ignore:`, `versions:`, `installed:`, and `titles:` off a config entry before the source sees it"""
    if not isinstance(entry, dict) or not set(ENTRY_RULE_KEYS) & entry.keys():
        return frozenset(), {}, None, {}, entry
    cleaned = dict(entry)
    where = f"sources.{source}: "
    tags = parse_ignore_list(cleaned.pop("ignore", None), where, "ignore")
    versions = parse_version_rules(cleaned.pop("versions", None), where, "versions")
    installed = parse_installed(cleaned.pop("installed", None), where)
    titles = parse_title_rules(cleaned.pop("titles", None), where)
    return tags, versions, installed, titles, cleaned


def run(
    config: Config,
    state: State,
    client: Client,
    *,
    only_sources: list[str] | None = None,
    only_targets: list[Key] | None = None,
    show_all: bool = False,
    since: timedelta | None = None,
    save: bool = True,
    progress: ProgressReporter | None = None,
    by: str = "library",
    add_links: bool = False,
) -> RunResult:
    """Fetch every target of ``config``, report what ``state`` hasn't seen, and record it

    ``by`` is what ran the check, recorded with it as :func:`record` does. ``add_links`` fills in
    each update's ``adds`` where its source can, see :mod:`youpdated.addlinks`
    """
    if config.privacy.proxy and client.privacy.proxy != config.privacy.proxy:
        # A Client made without the config's privacy settings would send every request direct
        raise ValueError(
            f"the config sends requests through `settings.privacy.proxy` {config.privacy.proxy}, "
            f"but the client {'uses ' + client.privacy.proxy if client.privacy.proxy else 'has no proxy'}; "
            "make it with Client(config.privacy, ...)"
        )
    configured, errors = build_targets(config)
    for target in configured:
        target.add_links = add_links
    # Sources whose targets could not be listed, so none of their history is known stale
    unlisted = {e.source for e in errors}
    targets = configured
    if only_sources:
        wanted = {canonical_name(name) for name in only_sources}
        targets = [t for t in targets if t.source in wanted]
        errors = [e for e in errors if e.source in wanted]
    if only_targets is not None:
        picked = {(canonical_name(source), key) for source, key in only_targets}
        targets = [t for t in targets if (t.source, t.key) in picked]
        errors = []

    result = RunResult(errors=errors, targets=targets, warnings=rule_warnings(config))
    if not targets:
        return result
    client.check_proxy()

    sources = all_sources()
    fetched: list[Update] = []
    succeeded: dict[Key, Target] = {}
    # Every entry's rules count for its key: a repo can be listed twice with different ones
    rules: dict[Key, list[frozenset[str]]] = {}
    for target in targets:
        rules.setdefault((target.source, target.key), []).append(target.drop_rules)
    succeeded_rules: dict[Key, list[frozenset[str]]] = {}
    # Stored only for targets whose items are recorded, see Client.deferred_validators
    validators: list[Validator] = []
    # (source, target, url) for `State.forget` to find target's validators with
    links: list[tuple[str, str, str]] = []
    # Items an entry's `versions:` and `installed:` rules allowed
    admitted: set[tuple[str, str, str]] = set()
    # Items its `versions:` rules allowed
    showable: set[tuple[str, str, str]] = set()
    # Targets with an upcoming item at the last check, fetched fully
    waiting = state.upcoming_targets()
    # The items behind `bump:` targets' highest releases
    tops = state.latest("top") if any(t.versions.bump for t in targets) else {}

    def work(
        target: Target,
    ) -> tuple[
        Target, list[Update] | Exception, int, list[Update], list[Update], list[Validator], list[str]
    ]:
        # Started once its first request goes out
        announced = False

        def announce() -> None:
            nonlocal announced
            announced = True
            if progress is not None:
                progress.target_started(target)

        outcome: list[Update] | Exception
        dropped = 0
        passed: list[Update] = []
        # What the rules other than `installed:` allow: a target's newest item is shown even when it's installed
        shown: list[Update] = []
        # bound up front so a failure entering the scopes below is still collected
        pending: list[Validator] = []
        urls: list[str] = []
        # A first fetch must see the whole document, same with one thats ignore or `match:` rules changed
        full = (
            not state.is_baselined(target.source, target.key)
            or (target.source, target.key) in waiting
            or state.ignore_rules_changed(
                target.source, target.key, rules[(target.source, target.key)]
            )
        )
        try:
            with (
                client.deferred_validators() as pending,
                client.tracked_urls() as urls,
                client.unconditional() if full else nullcontext(),
                client.first_request(announce),
            ):
                items = list(sources[target.source].fetch(target, client))
            items = target.versions.read(items)
            kept = [u for u in items if target.keeps(u)]
            # Ignored items, and versions `match:` doesn't take, are not recorded as seen
            dropped = len(items) - len(kept)
            previous = None
            if target.versions.bump and not show_all:
                previous = _previous_highest(state, tops, target.source, target.key, kept)
            passed = target.versions.admit(kept, previous)
            shown = passed
            if target.versions.installed is not None:
                shown = replace(target.versions, installed=None).admit(kept, previous)
            outcome = kept
        except Exception as exc:  # collected, non fatal
            outcome = exc
        if not announced:
            announce()
        if progress is not None:
            progress.target_finished(
                target, outcome if isinstance(outcome, Exception) else None
            )
        return target, outcome, dropped, passed, shown, pending, urls

    if progress is not None:
        progress.run_started(len(targets))

    # The client caps requests in flight at `privacy.concurrency`
    # Fast mode allows many more, so it gets FAST_CONCURRENCY more workers than that
    fast = client.max_in_flight() + FAST_CONCURRENCY if client.privacy.fast_mode else 0
    workers = max(1, min(len(targets), max(config.privacy.concurrency, MAX_WORKERS, fast)))
    # run_scope: targets that share an upstream document fetch it once between them
    with client.run_scope():
        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix=WORKER_PREFIX)
        try:
            futures = {i: pool.submit(work, targets[i]) for i in _interleaved(targets)}
            outcomes = [futures[i].result() for i in range(len(targets))]
        except BaseException:
            client.stop()
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        pool.shutdown()
        for target, outcome, dropped, passed, shown, pending, urls in outcomes:
            result.ignored += dropped
            if isinstance(outcome, Exception) and client.test:
                # Nothing was sent, so a source that needs an answer to go on stopped early
                continue
            if isinstance(outcome, Exception):
                result.errors.append(
                    RunError(
                        source=target.source,
                        target=target.display,
                        message=f"{type(outcome).__name__}: {outcome}",
                        key=target.key,
                    )
                )
            else:
                fetched.extend(outcome)
                admitted.update(u.dedupe_key for u in passed)
                showable.update(u.dedupe_key for u in shown)
                validators.extend(pending)
                links.extend((target.source, target.key, url) for url in urls)
                succeeded.setdefault((target.source, target.key), target)
                succeeded_rules.setdefault((target.source, target.key), []).append(target.drop_rules)

    # One repo can be listed twice, e.g. under both `github:` and `git:` while moving over
    fetched = list({u.dedupe_key: u for u in reversed(fetched)}.values())[::-1]
    result.total_fetched = len(fetched)
    now = datetime.now(timezone.utc)
    upcoming = [
        _tagged(u) for u in fetched
        if is_upcoming(u, now) and u.dedupe_key in admitted and not is_stale(u, now)
        and not succeeded[(u.source, u.target)].ignores((UPCOMING,))
    ]
    fetched = [u for u in fetched if not is_upcoming(u, now)]

    fresh = set() if show_all else {
        entry for entry in succeeded if not state.is_baselined(*entry)
    }
    behind = {entry for entry in fresh if succeeded[entry].versions.installed is not None}
    behind_items = [
        u for u in fetched
        if (u.source, u.target) in behind and u.version is not None and u.dedupe_key in admitted
    ]
    behind &= {(u.source, u.target) for u in behind_items}
    silent = fresh - behind
    result.baselined = [t for entry, t in succeeded.items() if entry in silent]
    result.baseline = bool(silent) and len(silent) == len(succeeded)
    # what target's `versions:` rules allow
    latest = _newest(u for u in fetched if u.dedupe_key in showable)
    result.baseline_items = [u for u in latest if (u.source, u.target) in silent]

    known = [u for u in fetched if (u.source, u.target) not in fresh] + behind_items
    new = known if show_all else state.filter_new(known)
    if not show_all:
        listed = Counter((u.source, u.target) for u in known)
        unseen = Counter((u.source, u.target) for u in new)
        result.gaps = {
            key: count
            for key, count in unseen.items()
            if count >= GAP_MIN and count == listed[key] and key not in behind
        }
    # Left out by `versions:` but recorded still
    reported = [u for u in new if u.dedupe_key in admitted]
    result.filtered = len(new) - len(reported)
    new = reported

    # New items --since leaves out stay new, so a run without still reports
    withheld: set[tuple[str, str, str]] = set()
    if since is not None:
        cutoff = datetime.now(timezone.utc) - since

        def recent(update: Update) -> bool:
            return update.published is None or update.published >= cutoff

        withheld = {u.dedupe_key for u in new if not recent(u) and state.is_new(u)}
        new = [u for u in new if recent(u)]

    new.sort(key=lambda u: u.published or datetime.min.replace(tzinfo=timezone.utc), reverse=True)
    result.updates = new
    result.upcoming = upcoming
    if config.notify_upcoming:
        result.announced = [
            u for u in upcoming
            if (u.source, u.target) not in fresh and state.is_new_upcoming(u) and state.is_new(u)
        ]
    seen = [u for u in fetched if u.dedupe_key not in withheld]
    highest_rows, top = _highest_versions(state, tops, seen, targets, succeeded)
    result._pending = _Pending(
        seen=seen,
        validators=validators,
        links=links,
        succeeded=succeeded,
        rules=succeeded_rules,
        highest=highest_rows,
        top=top,
        # Targets not fetched cleanly (failed, or left out by --source) keep history
        keep_targets={(t.source, t.key) for t in configured} - succeeded.keys(),
        keep_sources=unlisted,
        latest=latest,
        upcoming=upcoming,
        failed=list({
            (e.source, e.key): (e.source, e.key, e.message)
            for e in result.errors
            if e.key is not None and (e.source, e.key) not in succeeded
        }.values()),
    )

    if save:
        record(state, result, by=by)

    return result


def _tagged(update: Update) -> Update:
    """``update`` with the `upcoming` tag"""
    if UPCOMING in update.tags:
        return update
    return replace(update, tags=(*update.tags, UPCOMING))


def _newest(updates: Iterable[Update]) -> list[Update]:
    """target's newest item (by date)"""
    newest: dict[Key, Update] = {}
    for update in updates:
        key = (update.source, update.target)
        held = newest.get(key)
        if held is None or (
            update.published is not None
            and (held.published is None or update.published > held.published)
        ):
            newest[key] = update
    return list(newest.values())


def _interleaved(targets: list[Target]) -> list[int]:
    """Indexes of ``targets``, one from each source in turn"""
    by_source: dict[str, list[int]] = {}
    for i, target in enumerate(targets):
        by_source.setdefault(target.source, []).append(i)
    queues = list(by_source.values())
    order: list[int] = []
    for depth in range(max(map(len, queues), default=0)):
        order.extend(queue[depth] for queue in queues if depth < len(queue))
    return order


def _previous_highest(
    state: State, tops: dict[Key, dict[str, Any]], source: str, key: str, updates: list[Update]
) -> Highest | None:
    """A target's highest release from earlier checks, read again from the item behind it when it reads differently now"""
    previous = Highest.parse(state.highest_version(source, key))
    top = tops.get((source, key))
    if previous is None or not top:
        return previous
    version = next(
        (
            u.version for u in updates
            if u.title == top.get("title")
            and (stamp(u.published) if u.published else None) == top.get("published")
        ),
        top.get("version"),
    )
    numbers = release(version)
    if numbers is None or numbers == (previous.final or previous.overall):
        return previous
    return Highest(numbers if previous.final else None, numbers)


def _highest_versions(
    state: State,
    tops: dict[Key, dict[str, Any]],
    seen: list[Update],
    targets: list[Target],
    succeeded: dict[Key, Target],
) -> tuple[list[tuple[str, str, str]], list[Update]]:
    """The highest releases of each target a `bump:` rule applies to, and the items before them"""
    measured = {(t.source, t.key) for t in targets if t.versions.bump} & succeeded.keys()
    by_key: dict[Key, list[Update]] = {key: [] for key in measured}
    for update in seen:
        by_key.get((update.source, update.target), []).append(update)
    rows, items = [], []
    for (source, key), updates in by_key.items():
        top = highest(updates, _previous_highest(state, tops, source, key, updates))
        if top is None:
            continue
        rows.append((source, key, str(top)))
        wanted = top.final or top.overall
        found = next(
            (
                u for u in updates
                if release(u.version) == wanted
                and (top.final is None or "prerelease" not in u.tags)
            ),
            None,
        )
        if found is not None:
            items.append(found)
    return rows, items


def record(state: State, result: RunResult, by: str = "library") -> None:
    """Record what :func:`run` fetched: seen items, validators, and baselines, then prune

    ``by`` is what ran the check: ``cli``, ``app``, or a library host's own name (``library`` unless given).
    `youpdated list` and the apps show only ``cli`` and ``app``
    """
    pending, result._pending = result._pending, None
    if pending is None:
        return
    state.mark_seen(pending.seen)
    for validator in pending.validators:
        state.remember_validators(*validator)
    state.link_urls(pending.links)
    state.mark_baselined(pending.succeeded)
    state.mark_ignore_rules((s, k, pending.rules[(s, k)]) for s, k in pending.succeeded)
    state.mark_highest_versions(pending.highest)
    state.mark_latest(pending.latest)
    state.mark_latest(pending.top, kind="top")
    state.set_upcoming(
        pending.succeeded,
        pending.upcoming,
        {(t.source, t.key): t.display for t in result.targets},
    )
    # Names sources resolved while fetching for `list` and apps
    for target in result.targets:
        if target.label:
            state.cache_set("app", f"label:{target.source}:{target.key}", target.display)
    state.mark_failing(pending.failed, pending.succeeded)
    state.set_last_run(by=by)
    # Prune only after marking
    result.pruned = state.prune(
        keep_targets=pending.keep_targets, keep_sources=pending.keep_sources
    )
