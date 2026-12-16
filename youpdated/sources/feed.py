"""Shared RSS/Atom handling

Steam, itch, GitHub, and YouTube all publish feeds, so entry to update mapping is here
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any, Callable

import feedparser

from ..addlinks import find_adds, strip_adds
from ..http import FetchError
from ..models import Update
from . import fastfeed
from .base import url_parts

BODY_LIMIT = 400
# Any untitled entry's title is the beginning of the text
UNTITLED_LIMIT = 80
_UNDATED = datetime(1970, 1, 1, tzinfo=timezone.utc)
_FEED_SUFFIXES = (".xml", ".rss", ".atom", ".rdf")
_FEED_NAMES = {"feed", "rss", "atom"}


def is_feed_url(value: str) -> bool:
    """if ``value`` is an http(s) URL whose path ends how feeds do"""
    url = url_parts(value)
    if url is None:
        return False
    path = url[1].rstrip("/").lower()
    return path.endswith(_FEED_SUFFIXES) or path.rsplit("/", 1)[-1] in _FEED_NAMES


class _Enough(Exception):
    """The amount of text requested already settles html_to_text's answer"""


def _flatten(text: str) -> str:
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


class _TextExtractor(HTMLParser):
    def __init__(self, limit: int | None = None) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0
        self.limit = limit
        self.text: str | None = None
        self._size = 0
        self._check_at = limit or 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in {"script", "style"}:
            self._skip += 1
        elif tag in {"br", "p", "div", "li", "tr", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)
            if self.limit:
                self._size += len(data)
                if self._size > self._check_at:
                    self._check()

    def _check(self) -> None:
        text = _flatten("".join(self.parts).rstrip())
        if self.limit and len(text) > self.limit:
            self.text = text
            raise _Enough
        self._check_at = 2 * self._size


def html_to_text(html: str | None, limit: int | None = BODY_LIMIT) -> str | None:
    """Flatten feed HTML into plain-text summary"""
    if not html:
        return None
    if "<" not in html and "&" not in html:
        text = _flatten(html)
    else:
        stop_early = limit and "<!" not in html.replace("<!--", "")
        parser = _TextExtractor(limit if stop_early else None)
        try:
            parser.feed(html)
            parser.close()
        except _Enough:
            pass
        except Exception:
            parser.parts = [re.sub(r"<[^>]+>", " ", html)]
        text = parser.text if parser.text is not None else _flatten("".join(parser.parts))
    if not text:
        return None
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def entry_datetime(entry: Any) -> datetime | None:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        parsed = entry.get(key)
        if parsed:
            # feedparser normalizes struct_time to UTC
            return datetime(*parsed[:6], tzinfo=timezone.utc)
    return None


def entry_body(entry: Any) -> str | None:
    if isinstance(entry, fastfeed.Entry):
        # Same text, without sanitizing a body when that can't change it
        return entry.body_text(html_to_text)
    content = entry.get("content")
    if content and isinstance(content, list) and content[0].get("value"):
        return html_to_text(content[0]["value"])
    return html_to_text(entry.get("summary"))


def entry_adds(entry: Any) -> tuple[str, ...]:
    """What the entry's Add to Youpdated links add, see :mod:`youpdated.addlinks`"""
    return find_adds(_entry_markup(entry))


def _entry_markup(entry: Any) -> str | None:
    if isinstance(entry, fastfeed.Entry):
        return entry.body_markup()
    content = entry.get("content")
    if content and isinstance(content, list) and content[0].get("value"):
        return content[0]["value"]
    return entry.get("summary")


def body_and_adds(markup: str | None, add_links: bool) -> tuple[str | None, tuple[str, ...]]:
    """The text of a body, with ``add_links`` what its add links add"""
    adds = find_adds(markup) if add_links else ()
    return html_to_text(strip_adds(markup) if adds and markup else markup), adds


def parse_document(content: bytes) -> Any:
    """Parse feed bytes once.

    Anything that needs both a feed's metadata and entries parses once and passes the result to
    :func:`parse_entries`. Raises :class:`FetchError` for a body that is not a feed at all
    """
    # What feedparser.parse would give for the RSS and Atom feeds it follows, just much faster
    parsed = fastfeed.parse(content)
    if parsed is None:
        parsed = feedparser.parse(content)
    if not parsed.get("version") and not parsed.entries:
        raise FetchError("the address did not return an RSS or Atom feed (a web page instead?)")
    return parsed


def feed_title(parsed: Any) -> str | None:
    """The title the feed publishes for itself, or None if it has none."""
    title = (parsed.feed or {}).get("title")
    return title.strip() or None if title else None


def parse_entries(
    parsed: Any,
    *,
    source: str,
    target: str,
    limit: int | None = 20,
    version_of: Callable[[Any], str | None] | None = None,
    tags: tuple[str, ...] = (),
    add_links: bool = False,
) -> list[Update]:
    """Turn an already-parsed feed into Updates, newest first. ``add_links`` fills in their
    ``adds``"""
    updates: list[Update] = []
    # Sort before truncating: some feeds list oldest first. Undated entries sort last
    entries = sorted(
        parsed.entries, key=lambda e: entry_datetime(e) or _UNDATED, reverse=True
    )

    for entry in entries[: limit or None]:
        link = entry.get("link") or ""
        title = (entry.get("title") or "").strip() or "(untitled)"
        uid = entry.get("id") or link or f"{title}|{entry.get('published', '')}"
        adds = entry_adds(entry) if add_links else ()
        body = html_to_text(strip_adds(_entry_markup(entry) or "")) if adds else entry_body(entry)
        if title == "(untitled)" and body:
            line = body.split("\n", 1)[0].strip()
            if len(line) > UNTITLED_LIMIT:
                line = line[: UNTITLED_LIMIT - 1].rstrip() + "…"
            title = line or title
        updates.append(
            Update(
                source=source,
                target=target,
                uid=str(uid),
                title=title,
                url=link,
                published=entry_datetime(entry),
                version=version_of(entry) if version_of else None,
                body=body,
                tags=tags,
                adds=adds,
            )
        )

    return updates


def parse_feed(
    content: bytes,
    *,
    source: str,
    target: str,
    limit: int | None = 20,
    version_of: Callable[[Any], str | None] | None = None,
    tags: tuple[str, ...] = (),
    add_links: bool = False,
) -> list[Update]:
    """Turn feed bytes into Updates, newest first."""
    return parse_entries(
        parse_document(content),
        source=source,
        target=target,
        limit=limit,
        version_of=version_of,
        tags=tags,
        add_links=add_links,
    )
