"""Drops the pages search engines don't get from the sitemap

    python website/sitemap.py [build/site]
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path
from urllib.parse import unquote, urlsplit

SITEMAP = "sitemap.xml"
_URL = re.compile(r"[ \t]*<url>.*?</url>[ \t]*\n?", re.S)
_LOC = re.compile(r"<loc>\s*([^<]*?)\s*</loc>")
_NOINDEX = re.compile(r"""<meta\s+name=["']robots["']\s+content=["'][^"']*\bnoindex\b""", re.I)


def _site_url() -> str:
    config = tomllib.loads((Path(__file__).resolve().parent.parent / "zensical.toml").read_text(encoding="utf-8"))
    return config["project"]["site_url"]


def page_file(site: Path, loc: str, site_url: str) -> Path | None:
    """The built file ``loc`` serves, or None if it isn't under ``site_url``"""
    if not loc.startswith(site_url):
        return None
    path = unquote(urlsplit(loc[len(site_url):]).path)
    if path == "" or path.endswith("/"):
        path += "index.html"
    return site / path


def prune(sitemap: str, site: Path, site_url: str) -> tuple[str, list[str]]:
    """``sitemap`` without its noindex pages, and the URLs it dropped"""
    dropped: list[str] = []

    def url(match: re.Match[str]) -> str:
        loc = _LOC.search(match[0])
        if loc is None:
            return match[0]
        page = page_file(site, loc[1], site_url)
        if page is not None and page.is_file() and _NOINDEX.search(page.read_text(encoding="utf-8")):
            dropped.append(loc[1])
            return ""
        return match[0]

    return _URL.sub(url, sitemap), dropped


def main(argv: list[str]) -> int:
    site = Path(argv[1]) if len(argv) > 1 else Path("build/site")
    path = site / SITEMAP
    if not path.is_file():
        print(f"{path} not found: build the site first", file=sys.stderr)
        return 1
    pruned, dropped = prune(path.read_text(encoding="utf-8"), site, _site_url())
    path.write_text(pruned, encoding="utf-8")
    for loc in dropped:
        print(f"Left out of the sitemap (noindex): {loc}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
