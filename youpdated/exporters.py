"""write the watched targets as a file another tool reads: `youpdated export`"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import format_datetime
from typing import Callable, Mapping
from xml.etree import ElementTree as ET

from .models import Target
from .sources.youtube import CHANNEL_ID_RE, INCLUDE

YOUTUBE_FEED = "https://www.youtube.com/feeds/videos.xml"


@dataclass
class Exported:
    """what a format holds, by source, and what was left out"""

    entries: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    # source -> how many of its targets the format can't hold
    left_out: dict[str, int] = field(default_factory=dict)
    # targets the format holds that can't be named offline yet
    unresolved: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return sum(len(entries) for entries in self.entries.values())

    def leave_out(self, target: Target) -> None:
        self.left_out[target.source] = self.left_out.get(target.source, 0) + 1


@dataclass(frozen=True)
class Format:
    """one kind of file `export` writes"""

    noun: tuple[str, str]
    entries: Callable[[Target, Mapping[str, str]], list[tuple[str, str]] | None]
    render: Callable[[Exported], str]
    # the sources it can hold, or None for any with a feed
    sources: tuple[str, ...] | None = None


def collect(
    kind: str, targets: list[Target], labels: Mapping[str, str], channel_ids: Mapping[str, str]
) -> Exported:
    """``targets`` as format ``kind`` holds them. ``labels`` by ``source:key`` and ``channel_ids`` by YouTube ref, as the history caches them"""
    fmt = FORMATS[kind]
    exported = Exported()
    seen: set[tuple[str, str]] = set()
    written: set[object] = set()
    for target in targets:
        if (target.source, target.key) in seen:
            continue
        seen.add((target.source, target.key))
        found = fmt.entries(target, channel_ids)
        if found is None:
            exported.unresolved.append(f"{target.source} {target.key}")
            continue
        if not found:
            exported.leave_out(target)
            continue
        title = labels.get(f"{target.source}:{target.key}") or target.display
        for name, value in found:
            ident = value if fmt.sources is None else (name, value)
            if ident in written:
                continue
            written.add(ident)
            if fmt.sources is None:
                name = f"{title} ({name})" if name else title
            exported.entries.setdefault(target.source, []).append((name, value))
    return exported


def render(kind: str, exported: Exported) -> str:
    return FORMATS[kind].render(exported)

# OPML


def feeds_of(target: Target, channel_ids: Mapping[str, str]) -> list[tuple[str, str]] | None:
    """``(title suffix, URL)`` of each feed ``target``'s source reads"""
    params = target.params
    if target.source in ("feed", "sparkle"):
        return [("", target.key)]
    if target.source == "steam":
        if "news" not in params["watch"]:
            return []
        return [("", f"https://store.steampowered.com/feeds/news/app/{target.key}/")]
    if target.source == "itch":
        return [("", f"{params['page']}/devlog.rss")] if "devlog" in params["watch"] else []
    if target.source == "youtube":
        return _youtube(params, channel_ids)
    if target.source == "git" and params["forge"] == "github":
        return _github(params)
    return []


def _youtube(params: dict, channel_ids: Mapping[str, str]) -> list[tuple[str, str]] | None:
    if params["kind"] == "playlist":
        return [("", f"{YOUTUBE_FEED}?playlist_id={params['id']}")]
    ref = params["ref"]
    channel_id = ref if CHANNEL_ID_RE.match(ref) else channel_ids.get(ref)
    if channel_id is None:
        return None
    include = params.get("include")
    if not include:
        return [("", f"{YOUTUBE_FEED}?channel_id={channel_id}")]
    return [(kind, f"{YOUTUBE_FEED}?playlist_id={INCLUDE[kind]}{channel_id[2:]}") for kind in include]


def _github(params: dict) -> list[tuple[str, str]]:
    repo = f"{params['base']}/{params['path']}"
    found = []
    for kind in params.get("watch") or ["releases"]:
        if kind == "releases":
            found.append(("", f"{repo}/releases.atom"))
        elif kind == "tags":
            found.append(("tags", f"{repo}/tags.atom"))
        elif kind == "commits":
            branch = params.get("branch")
            found.append(("commits", f"{repo}/commits/{branch}.atom" if branch else f"{repo}/commits.atom"))
    return found


def render_opml(exported: Exported, title: str = "Youpdated") -> str:
    """OPML 2.0, a folder per source"""
    opml = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = title
    ET.SubElement(head, "dateCreated").text = format_datetime(datetime.now(timezone.utc))
    body = ET.SubElement(opml, "body")
    for source, feeds in exported.entries.items():
        folder = ET.SubElement(body, "outline", {"text": source, "title": source})
        for name, url in feeds:
            ET.SubElement(folder, "outline", {"type": "rss", "text": name, "title": name, "xmlUrl": url})
    ET.indent(opml, space="  ")
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(opml, encoding="unicode") + "\n"

# Brewfile


def _brew(target: Target, _: Mapping[str, str]) -> list[tuple[str, str]]:
    if target.source != "homebrew":
        return []
    # `brew "wget"` or `cask "firefox"`, as `brew bundle dump` writes them
    return [(target.params["name"], "brew" if target.params["kind"] == "formula" else "cask")]


def render_brewfile(exported: Exported) -> str:
    """formulae, then casks, like `brew bundle dump`"""
    entries = exported.entries.get("homebrew", [])
    lines = [f'{kind} "{name}"' for want in ("brew", "cask") for name, kind in entries if kind == want]
    return "".join(f"{line}\n" for line in lines)

# requirements.txt


def _pypi(target: Target, _: Mapping[str, str]) -> list[tuple[str, str]]:
    return [(target.key, "")] if target.source == "pypi" else []


def render_requirements(exported: Exported) -> str:
    return "".join(f"{name}\n" for name, _ in exported.entries.get("pypi", []))

# package.json


def _npm(target: Target, _: Mapping[str, str]) -> list[tuple[str, str]]:
    if target.source != "npm":
        return []
    return [(target.key, target.params.get("tag") or "*")]


def render_package_json(exported: Exported) -> str:
    dependencies = dict(exported.entries.get("npm", []))
    return json.dumps({"dependencies": dependencies}, indent=2, ensure_ascii=False) + "\n"


FORMATS: dict[str, Format] = {
    "OPML": Format(("feed", "feeds"), feeds_of, render_opml),
    "Brewfile": Format(("formula or cask", "formulae and casks"), _brew, render_brewfile, ("homebrew",)),
    "requirements.txt": Format(("package", "packages"), _pypi, render_requirements, ("pypi",)),
    "package.json": Format(("package", "packages"), _npm, render_package_json, ("npm",)),
}
