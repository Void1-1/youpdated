"""Markdown extension: a youpdated://add link into the Add to Youpdated button

    youpdated://add?url=https://github.com/owner/repo
    [Follow our releases](youpdated://add?url=https://github.com/owner/repo)

The first is labeled "Add to Youpdated". The button gets the icon from docs/assets/icons/youpdated/add.svg. 

Every add button has the command-line tool's command as its tooltip, unless the link has a title of its own.

With { .cli }, the button is split with "CLI", which copies the command (docs/assets/buttons.js).

    youpdated://add?url=https://github.com/owner/repo
    { .cli }

Several add links in one paragraph, with nothing else in it, are a row of buttons on one line.
{ .cli } under them splits them all. A row can have other buttons in it too, written with { .md-button }.

    youpdated://add?url=https://github.com/owner/repo
    [Add to Youpdated](youpdated://add?url=https://github.com/owner/repo){ .cli }
    [RSS feed](feed.xml){ .md-button }

Inside a sentence either type of button is a smaller and inline.

    I found this project, and you should all follow it youpdated://add?url=https://github.com/owner/repo
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element

from markdown import Extension, Markdown
from markdown.treeprocessors import Treeprocessor

from website.addlink import add_link, command

ICON = Path(__file__).resolve().parent.parent / "docs" / "assets" / "icons" / "youpdated" / "add.svg"
LABEL = "Add to Youpdated"
CLI = "cli"
# Where a bare add link in a sentence would only be text
SKIP = {"a", "code", "pre", "kbd", "script", "style"}
BARE = re.compile(r"youpdated://add\?[^\s\x02\x03<>\"]+")


class _Buttons(Treeprocessor):
    def __init__(self, md: Markdown):
        super().__init__(md)
        self.icon = ICON.read_text(encoding="utf-8").strip()

    def run(self, root: Element) -> None:
        for p in list(root.iter("p")):
            split = _take_class(p, CLI)
            row = _row(p, split)
            if row is None:
                if split:
                    _put_class(p, CLI)
                continue
            p.text = None
            for child in list(p):
                p.remove(child)
            for a, cli in row:
                part = a if cli is None else self._button(a, cli)
                part.tail = " "
                p.append(part)
            p[-1].tail = None
            if len(row) > 1:
                _put_class(p, "yp-buttons")
        self._inline(root)
        for a in root.iter("a"):
            if "md-button" in (a.get("class") or "").split() and not a.get("title"):
                tooltip = command(a.get("href", ""))
                if tooltip:
                    a.set("title", tooltip)

    def _inline(self, el: Element) -> None:
        """Make the add links left in running text, under ``el``, small buttons in the line"""
        if el.tag in SKIP:
            return
        children = list(el)
        for child in children:
            el.remove(child)
        el.text = self._bare(el, el.text)
        for child in children:
            tail, child.tail = child.tail, None
            if child.tag == "a" and _plain_add_link(child):
                child = self._inline_button(child, _take_class(child, CLI))
            else:
                self._inline(child)
            el.append(child)
            child.tail = self._bare(el, tail)

    def _bare(self, el: Element, text: str | None) -> str | None:
        """Append to ``el`` a button for each bare add link in ``text``"""
        if not text:
            return text
        lead: str | None = None
        last: Element | None = None
        end = 0
        for match in BARE.finditer(text):
            found = _trim(match.group(0))
            href = add_link(found)
            if not href:
                continue
            before = text[end:match.start()]
            if last is None:
                lead = before
            else:
                last.tail = before
            a = Element("a", {"href": href})
            a.text = LABEL
            last = self._inline_button(a, False)
            el.append(last)
            end = match.start() + len(found)
        if last is None:
            return text
        last.tail = text[end:] or None
        return lead

    def _inline_button(self, a: Element, split: bool) -> Element:
        a.set("href", add_link(a.get("href", "")) or "")
        part = self._button(a, split)
        _put_class(part, "yp-inline")
        return part

    def _button(self, a: Element, split: bool) -> Element:
        """The button for an add link: the link itself, or with ``split`` the link and "CLI" """
        a.set("class", "md-button md-button--primary")
        if not (a.text or "").strip() and not len(a):
            a.text = LABEL
        if not any(child.get("class") == "twemoji" for child in a):
            icon = Element("span", {"class": "twemoji", "aria-hidden": "true"})
            icon.text = self.md.htmlStash.store(self.icon)
            icon.tail = " " + (a.text or "")
            a.text = None
            a.insert(0, icon)
        if not split:
            return a
        run = command(a.get("href", ""))
        if run is None:
            raise ValueError(f"{a.get('href')} can't have {{ .cli }}: its value isn't safe to paste in every shell")
        group = Element("span", {"class": "yp-split"})
        group.append(a)
        copy = Element("button", {
            "type": "button",
            "class": "md-button md-button--primary yp-split__cli",
            "data-yp-copy": run,
            "title": f"Copy: {run}",
            "aria-label": f"Copy the command: {run}",
        })
        copy.text = "CLI"
        group.append(copy)
        return group


def _row(p: Element, split: bool) -> list[tuple[Element, bool | None]] | None:
    """The add links a paragraph holds"""
    pieces: list[str] = []
    for text in [p.text, *(child.tail for child in p)]:
        pieces.extend(line.strip() for line in (text or "").splitlines() if line.strip())
    adds = len(pieces)
    for child in p:
        if child.tag != "a":
            return None
        if _plain_add_link(child):
            adds += 1
        elif "md-button" not in (child.get("class") or "").split():
            return None
    for piece in pieces:
        if not add_link(piece):
            return None
    if not adds:
        return None
    row: list[tuple[Element, bool | None]] = []
    for text, child in zip([p.text, *(c.tail for c in p)], [*p, None]):
        for line in (text or "").splitlines():
            if line.strip():
                a = Element("a", {"href": add_link(line.strip()) or ""})
                a.text = LABEL
                row.append((a, split))
        if child is not None and not _plain_add_link(child):
            child.tail = None
            row.append((child, None))
        elif child is not None:
            on_link = _take_class(child, CLI)
            child.set("href", add_link(child.get("href", "")) or "")
            child.tail = None
            row.append((child, split or on_link))
    return row


def _plain_add_link(a: Element) -> bool:
    """If a link is an add link with no classes but { .cli }, so it becomes a button"""
    return bool(add_link(a.get("href", ""))) and not set((a.get("class") or "").split()) - {CLI}


def _trim(found: str) -> str:
    """A bare link without the punctuation that ends its sentence"""
    while found and found[-1] in ".,;:!?'\"":
        found = found[:-1]
    while found.endswith(")") and found.count(")") > found.count("("):
        found = found[:-1]
    return found


def _take_class(el: Element, name: str) -> bool:
    """Remove ``name`` from an element's classes"""
    classes = (el.get("class") or "").split()
    if name not in classes:
        return False
    classes.remove(name)
    if classes:
        el.set("class", " ".join(classes))
    else:
        del el.attrib["class"]
    return True


def _put_class(el: Element, name: str) -> None:
    """Give back a class this didn't use"""
    el.set("class", " ".join([*(el.get("class") or "").split(), name]))


class ButtonsExtension(Extension):
    def extendMarkdown(self, md: Markdown) -> None:
        md.treeprocessors.register(_Buttons(md), "site_buttons", 7)


def makeExtension(**kwargs: Any) -> ButtonsExtension:
    return ButtonsExtension(**kwargs)
