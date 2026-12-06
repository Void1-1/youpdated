"""youpdated://add links, for website/buttons.py and website/feed.py. Standard library only"""

from __future__ import annotations

import shlex
from urllib.parse import quote, unquote

SCHEME = "youpdated://add?"


def add_link(href: str) -> str | None:
    """``href`` with its url= value encoded, or None if it isn't a youpdated://add link with one"""
    if not href.lower().startswith(SCHEME):
        return None
    query = href[len(SCHEME):]
    if query.lower().startswith("url="):
        at = 0
    elif (found := query.lower().find("&url=")) >= 0:
        at = found + 1
    else:
        return None
    value = unquote(query[at + len("url="):]).strip()
    return f"{SCHEME}url={quote(value, safe='')}" if value else None


def command(href: str) -> str | None:
    """The command-line tool's command for the same thing, or None if ``href`` isn't an add link"""
    link = add_link(href)
    if link is None:
        return None
    return "youpdated add " + shlex.quote(unquote(link.split("url=", 1)[1]))
