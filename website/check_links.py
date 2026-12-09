"""Checks the built docs site: internal links resolve, and nothing loads from another host.

    python website/check_links.py [build/site]
"""

from __future__ import annotations

import re
import sys
import tomllib
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

LOADS = {
    ("script", "src"),
    ("img", "src"),
    ("iframe", "src"),
    ("source", "src"),
    ("source", "srcset"),
    ("video", "src"),
    ("audio", "src"),
    ("embed", "src"),
    ("object", "data"),
}
# A <link> loads its href unless it's only a pointer
LINK_LOADS = {"stylesheet", "preload", "prefetch", "modulepreload", "icon", "manifest", "preconnect", "dns-prefetch"}
CSS_URL = re.compile(r"""url\(\s*['"]?([^'")]+)""")
CSS_IMPORT = re.compile(r"""@import\s+['"]([^'"]+)""")


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: set[str] = set()
        self.links: list[str] = []
        self.loads: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        for name in ("id", "name"):
            if values.get(name):
                self.ids.add(values[name])
        if tag == "a" and "href" in values:
            self.links.append(values["href"])
        if tag == "link" and set(values.get("rel", "").split()) & LINK_LOADS:
            self.loads.append(values.get("href", ""))
        # The news feed
        if tag == "link" and "alternate" in values.get("rel", "").split() and values.get("href"):
            self.links.append(values["href"])
        for wanted_tag, attribute in LOADS:
            if tag == wanted_tag and values.get(attribute):
                self.loads += [part.split()[0] for part in values[attribute].split(",") if part.strip()]
        if values.get("style"):
            self.loads += CSS_URL.findall(values["style"])


def _external(url: str) -> bool:
    parts = urlsplit(url)
    return bool(parts.netloc) or parts.scheme in {"http", "https"}


def _base_path() -> str:
    """The path the site is served under, from site_url: /youpdated/ on GitHub Pages"""
    config = tomllib.loads((Path(__file__).resolve().parent.parent / "zensical.toml").read_text(encoding="utf-8"))
    return urlsplit(config["project"]["site_url"]).path or "/"


def _target(site: Path, page: Path, href: str, base: str) -> tuple[Path, str] | None:
    """The file and anchor a link within the site points at"""
    parts = urlsplit(href)
    if parts.scheme or parts.netloc:
        return None
    path = unquote(parts.path)
    if not path:
        target = page
    elif path.startswith("/"):
        if not path.startswith(base):
            return site.parent / "outside-the-site", ""
        target = site / path.removeprefix(base)
    else:
        target = page.parent / path
    if path.endswith("/") or target.is_dir():
        target = target / "index.html"
    return target.resolve(), unquote(parts.fragment)


def check(site: Path) -> list[str]:
    site = site.resolve()
    base = _base_path()
    pages: dict[Path, _Page] = {}
    for file in sorted(site.rglob("*.html")):
        parser = _Page()
        parser.feed(file.read_text(encoding="utf-8"))
        pages[file.resolve()] = parser

    problems = []
    for file, parser in pages.items():
        name = file.relative_to(site)
        for url in parser.loads:
            if _external(url):
                problems.append(f"{name}: loads {url} from another host")
        for href in parser.links:
            target = _target(site, file, href, base)
            if target is None:
                continue
            path, anchor = target
            if not path.is_relative_to(site) or not path.exists():
                problems.append(f"{name}: link to {href}, which isn't on the site")
            elif anchor and path in pages and anchor not in pages[path].ids and not (
                path == (site / "add" / "index.html").resolve() and anchor.startswith("url=")
            ):
                problems.append(f"{name}: link to {href}, which has no #{anchor} there")

    for css in sorted(site.rglob("*.css")):
        text = css.read_text(encoding="utf-8")
        for url in CSS_URL.findall(text) + CSS_IMPORT.findall(text):
            if _external(url):
                problems.append(f"{css.relative_to(site)}: loads {url} from another host")
    return problems


def main() -> int:
    site = Path(sys.argv[1] if len(sys.argv) > 1 else "build/site")
    if not (site / "index.html").is_file():
        print(f"{site} has no index.html: build the site first", file=sys.stderr)
        return 2
    problems = check(site)
    for problem in problems:
        print(problem)
    pages = sum(1 for _ in site.rglob("*.html"))
    print(f"{len(problems)} problem(s) in {pages} pages" if problems else f"{pages} pages checked, no problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
