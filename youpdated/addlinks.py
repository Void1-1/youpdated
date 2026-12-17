"""Add to Youpdated links in items' bodies for the apps' to display

Only run when the apps' `add_buttons` setting is on (see ``Target.add_links``)
"""

from __future__ import annotations

import html
import re
import unicodedata
from urllib.parse import parse_qsl, unquote

MAX_ADDS = 3
MAX_LENGTH = 2000

# youpdated://add?url=..., or youpdated:add?url=...
_SCHEME = re.compile(r"youpdated:(?://)?add\?", re.IGNORECASE)
_PAGE = re.compile(r"https://void1-1\.github\.io/youpdated/add/(?:index\.html)?#", re.IGNORECASE)
_LINK = re.compile(
    # Braces aren't in URLs unencoded, and Markdown attributes follow links in braces
    rf"(?:{_SCHEME.pattern}|{_PAGE.pattern})[^\s\"'<>`\\{{}}]+", re.IGNORECASE
)
_TRAILING = ".,;:!?*"
_HREF = rf"(?:{_SCHEME.pattern}|{_PAGE.pattern})"
# Markdown attributes after a link, as in the docs' { .cli }
_ATTRS = r"(?:[ \t]*\{[^}\n]*\})?"
# The buttons stand in for these: an HTML link, a Markdown badge or link, an autolink, a bare link
_MARKUP = [
    re.compile(rf"<a\b[^>]*\bhref\s*=\s*[\"']?\s*{_HREF}[^>]*>.*?</a\s*>", re.IGNORECASE | re.DOTALL),
    re.compile(rf"\[!\[[^\]\n]*\]\([^)\s]*\)\]\(\s*{_LINK.pattern}\s*\){_ATTRS}", re.IGNORECASE),
    re.compile(rf"\[[^\]\n]*\]\(\s*{_LINK.pattern}\s*\){_ATTRS}", re.IGNORECASE),
    re.compile(rf"<{_LINK.pattern}>", re.IGNORECASE),
]
_BARE = re.compile(rf"({_LINK.pattern}){_ATTRS}", re.IGNORECASE)


def find_adds(text: str | None) -> tuple[str, ...]:
    """What the add links in ``text``, HTML or Markdown, would add"""
    if not text or "add" not in text.lower():
        return ()
    found: list[str] = []
    for match in _LINK.finditer(html.unescape(text)):
        value = _value(_trimmed(match.group()))
        if value is not None and value not in found:
            found.append(value)
            if len(found) == MAX_ADDS:
                break
    return tuple(found)


def strip_adds(text: str) -> str:
    """``text`` without its add links, label and all, which the apps show as buttons instead"""
    for pattern in _MARKUP:
        text = pattern.sub("", text)
    # A bare link keeps the sentence's punctuation after it
    return _BARE.sub(lambda m: m.group(1)[len(_trimmed(m.group(1))):], text)


def _trimmed(link: str) -> str:
    """``link`` with wrappers stripped"""
    while link:
        if link[-1] in _TRAILING:
            link = link[:-1]
        elif link[-1] == ")" and link.count("(") < link.count(")"):
            link = link[:-1]
        elif link[-1] == "]" and link.count("[") < link.count("]"):
            link = link[:-1]
        else:
            break
    return link


def _value(link: str) -> str | None:
    if (page := _PAGE.match(link)) is not None:
        pairs = parse_qsl(link[page.end():], keep_blank_values=True)
        value = next((v for k, v in pairs if k == "url"), "")
    elif (scheme := _SCHEME.match(link)) is not None:
        query = link[scheme.end():]
        lowered = query.lower()
        if lowered.startswith("url="):
            at = 0
        elif (found := lowered.find("&url=")) >= 0:
            at = found + 1
        else:
            return None
        value = unquote(query[at + len("url="):])
    else:
        return None
    value = value.strip()
    if not value or len(value) > MAX_LENGTH:
        return None
    if any(unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp") for char in value):
        return None
    return value
