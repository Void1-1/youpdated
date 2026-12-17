"""Core data types shared by sources and renderer"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from fnmatch import fnmatchcase
from typing import Any

from .versions import VersionRules

_UNSAFE_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]")
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")


def clean_text(text: Any) -> str:
    """remote text that's safe to print, write as XML, and encode as UTF-8"""
    if text is None:
        return ""
    return _UNSAFE_RE.sub("", text if isinstance(text, str) else str(text))


# This many new items from one target in a run, none with a version, are shown as one line
BURST = 5

UPCOMING = "upcoming"
CLOCK_SKEW = timedelta(minutes=10)
STALE_UPCOMING = timedelta(days=30)


def is_upcoming(update: Update, now: datetime) -> bool:
    """If ``update`` isn't out yet: by its source, or it's dated after ``now``"""
    return UPCOMING in update.tags or due(update, now) is not None


def due(update: Update, now: datetime) -> datetime | None:
    """When an upcoming item goes out, if known: its date, while that's ahead of ``now``"""
    if update.published is not None and update.published > now + CLOCK_SKEW:
        return update.published
    return None


def is_stale(update: Update, now: datetime) -> bool:
    """An upcoming item whose date has passed, see :data:`STALE_UPCOMING`"""
    return update.published is not None and update.published < now - STALE_UPCOMING


def is_burst(updates: list[Update]) -> bool:
    """If ``updates``, one target's new items, show as "12 new videos" instead of one line each.
    Releases keep a line each: their versions are the news"""
    return len(updates) >= BURST and all(u.version is None for u in updates)


@dataclass(frozen=True)
class TitleRules:
    """An entry's `titles:` rules, globs matched against an item's title in any case"""

    # Only titles one of these matches
    match: tuple[str, ...] = ()
    # Titles none of these match
    ignore: tuple[str, ...] = ()

    @classmethod
    def from_parts(cls, parts: dict[str, Any]) -> TitleRules:
        """Rules from parsed config, see :func:`youpdated.config.parse_title_rules`"""
        return cls(
            match=tuple(glob.lower() for glob in parts.get("match") or ()),
            ignore=tuple(glob.lower() for glob in parts.get("ignore") or ()),
        )

    def keeps(self, title: str) -> bool:
        folded = title.lower()
        if self.match and not any(fnmatchcase(folded, glob) for glob in self.match):
            return False
        return not any(fnmatchcase(folded, glob) for glob in self.ignore)

    @property
    def rules(self) -> frozenset[str]:
        """For :attr:`Target.drop_rules`"""
        return frozenset(
            {f"title:{glob}" for glob in self.match} | {f"title-ignore:{glob}" for glob in self.ignore}
        )


# Keyword-only
@dataclass(kw_only=True)
class Target:
    """Target watched, normalized from a config entry.

    ``key`` scopes dedupe and labels the item in reports
    """

    source: str
    key: str
    label: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    # Update tags this target does not want reported
    ignore: frozenset[str] = frozenset()
    # Which versions are reported
    versions: VersionRules = VersionRules()
    # Which titles are reported
    titles: TitleRules = TitleRules()
    # `settings.track_latest`, also ask for the latest release (if it takes another request)
    track_latest: bool = False
    # The apps' `add_buttons` setting, which looks for Add to Youpdated links in item bodies
    add_links: bool = False

    @property
    def display(self) -> str:
        # sources fill the label from remote data
        return clean_text(self.label or self.key)

    def ignores(self, tags: tuple[str, ...]) -> bool:
        """
        If an update carrying ``tags`` should be dropped for this target
        only one matching tag needed
        """
        if not self.ignore:
            return False
        return any(tag.strip().lower() in self.ignore for tag in tags)

    def keeps(self, update: Update) -> bool:
        """If ``update`` is recorded: no ignored tag, a version `match:` takes, and `titles:` allow it"""
        return (
            not self.ignores(update.tags)
            and self.versions.matches(update.version)
            and self.titles.keeps(update.title)
        )

    @property
    def drop_rules(self) -> frozenset[str]:
        """The rules for :meth:`keeps`. When changed the target is fetched in full"""
        return (
            self.ignore
            | {f"match:{glob}" for glob in self.versions.match}
            | self.titles.rules
        )


@dataclass(frozen=True, kw_only=True)
class Update:
    source: str
    target: str
    uid: str
    title: str
    url: str
    published: datetime | None = None
    version: str | None = None
    body: str | None = None
    tags: tuple[str, ...] = ()
    # Older uids this item may already be recorded under; any of them counts as seen
    aliases: tuple[str, ...] = ()
    adds: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        clean = {
            "title": clean_text(self.title),
            "url": clean_text(self.url),
            "version": None if self.version is None else clean_text(self.version),
            "body": None if self.body is None else clean_text(self.body),
            "tags": tuple(clean_text(tag) for tag in self.tags),
            # only what SQLite can't store: a uid or alias with a control character may be recorded
            "uid": _SURROGATE_RE.sub("\ufffd", str(self.uid)),
            "aliases": tuple(_SURROGATE_RE.sub("\ufffd", str(alias)) for alias in self.aliases),
            "adds": tuple(clean_text(value) for value in self.adds),
        }
        for name, value in clean.items():
            object.__setattr__(self, name, value)

    @property
    def dedupe_key(self) -> tuple[str, str, str]:
        return (self.source, self.target, self.uid)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "uid": self.uid,
            "title": self.title,
            "url": self.url,
            "published": self.published.isoformat() if self.published else None,
            "version": self.version,
            "body": self.body,
            "tags": list(self.tags),
        }


@dataclass(kw_only=True)
class RunError:
    """A source failure, collected not raised"""

    source: str
    target: str
    message: str
    key: str | None = None

    def __post_init__(self) -> None:
        self.target = clean_text(self.target)
        self.message = clean_text(self.message)
