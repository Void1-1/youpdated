"""Markdown extension for the docs site"""

from __future__ import annotations

import posixpath
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree.ElementTree import Element

from markdown import Extension, Markdown
from markdown.treeprocessors import Treeprocessor

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
REPO = "https://github.com/Void1-1/youpdated"
SITE = "https://void1-1.github.io/youpdated/"

PAGES = {
    "README.md": "index.md",
    "CHANGELOG.md": "changelog.md",
    "CONTRIBUTING.md": "contributing.md",
    "ADDING_SOURCES.md": "adding-sources.md",
    "SECURITY.md": "security.md",
}


def rewrite(href: str) -> str:
    """The site's link for ``href``, or ``href`` unchanged if it already works."""
    if href.startswith(SITE):
        return _from_site(href) or href

    # The README links docs by absolute GitHub URL, because PyPI displays it too
    for prefix in (f"{REPO}/blob/main/", f"{REPO}/tree/main/"):
        if href.startswith(prefix):
            repo_path, _, fragment = href[len(prefix):].partition("#")
            return _to_site(repo_path, fragment) or href

    parts = urlsplit(href)
    if parts.scheme or parts.netloc or not parts.path or href.startswith("/"):
        return href

    path, fragment = parts.path, parts.fragment
    # A page in docs/ already resolves
    if not path.startswith("../") and (DOCS / path).exists():
        return href
    repo_path = posixpath.normpath(f"docs/{path}" if path.startswith("../") else path)
    return _to_site(repo_path, fragment) or href


def _from_site(href: str) -> str | None:
    """A docs page for a link to this site, as a path in docs/"""
    path, _, fragment = href[len(SITE):].partition("#")
    if "?" in path or not (path == "" or path.endswith("/")):
        return None
    page = path.rstrip("/")
    for name in (f"{page}.md", f"{page}/index.md") if page else ("index.md",):
        if (DOCS / name).is_file():
            return f"{name}#{fragment}" if fragment else name
    return None


def _to_site(repo_path: str, fragment: str) -> str | None:
    target = ROOT / repo_path
    if repo_path.startswith("../") or not target.exists():
        return None
    if repo_path.startswith("docs/") and target.is_file():
        link = repo_path.removeprefix("docs/")
    elif repo_path in PAGES:
        link = PAGES[repo_path]
    else:
        kind = "tree" if target.is_dir() else "blob"
        link = f"{REPO}/{kind}/main/{repo_path.rstrip('/')}"
    return f"{link}#{fragment}" if fragment else link


class _LinkRewriter(Treeprocessor):
    def run(self, root: Element) -> None:
        for anchor in root.iter("a"):
            href = anchor.get("href")
            if href:
                anchor.set("href", rewrite(href))


class SiteLinksExtension(Extension):
    def extendMarkdown(self, md: Markdown) -> None:
        md.treeprocessors.register(_LinkRewriter(md), "youpdated_site_links", 5)


def makeExtension(**kwargs: object) -> SiteLinksExtension:
    return SiteLinksExtension(**kwargs)
