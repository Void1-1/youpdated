"""youpdated://add links, for website/buttons.py and website/feed.py. Standard library only"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import quote, unquote

SCHEME = "youpdated://add?"
# Needs no quotes in any shell
PLAIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_%+=:./@-]*")
# Safe inside double quotes in any shell
QUOTED = set("-._~:/?#[]@&'()*+,;=")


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
    quoted = shell_quote(unquote(link.split("url=", 1)[1]))
    return None if quoted is None else f"youpdated add {quoted}"


def shell_quote(value: str) -> str | None:
    """``value`` as one argument in sh, PowerShell, and Command Prompt"""
    if value.startswith("-"):
        return None
    is_url = re.match(r"https?://", value, re.IGNORECASE) is not None
    if "%" in value:
        if not is_url or re.search(r"%(?![0-9A-Fa-f]{2})", value):
            return None
        try:
            unquote(value, errors="strict")
        except UnicodeDecodeError:
            return None
    out = []
    for char in value:
        if char in QUOTED or char == "%" or unicodedata.category(char)[0] in "LMN":
            out.append(char)
        elif is_url:
            out.append(quote(char, safe=""))
        elif char == " ":
            out.append(char)
        else:
            return None
    text = "".join(out)
    if "%cd%" in text.lower():
        return None
    return text if PLAIN.fullmatch(text) else f'"{text}"'
