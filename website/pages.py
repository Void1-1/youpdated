"""Markdown extension that gives docs pages their site metadata from zensical.toml

It also fills in tags.md's ``<!-- tags by category -->`` from the tag categories there.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

from markdown import Extension, Markdown
from markdown.preprocessors import Preprocessor
from zensical.extensions.context import ContextPreprocessor  # type: ignore[import-not-found]

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
TAG_LIST = "<!-- tags by category -->"


def tag_categories() -> list[dict[str, Any]]:
    """The categories, from [project.extra], where the page templates can read them"""
    config = tomllib.loads((ROOT / "zensical.toml").read_text(encoding="utf-8"))
    categories = config["project"]["extra"]["tag_categories"]
    tags = [tag for category in categories for tag in category["tags"]]
    repeated = sorted({tag for tag in tags if tags.count(tag) > 1})
    if repeated:
        raise ValueError(f"zensical.toml has duplicate tags in tag_categories: {', '.join(repeated)}")
    return categories


def tag_list(categories: list[dict[str, Any]]) -> list[str]:
    lines = []
    for category in categories:
        include = json.dumps(category["tags"], ensure_ascii=False)
        lines += [f"## {category['name']}", "", f"<!-- material/tags {{ include: {include} }} -->", ""]
    return lines


class _PageMeta(Preprocessor):
    def __init__(self, md: Markdown, pages: dict[str, dict[str, Any]], categories: list[dict[str, Any]]):
        super().__init__(md)
        self.pages = pages
        self.categories = categories

    def run(self, lines: list[str]) -> list[str]:
        context = ContextPreprocessor.from_markdown(self.md)
        if context is not None:
            for key, value in self.pages.get(context.page.path, {}).items():
                context.page.meta.setdefault(key, value)
            known = {tag for category in self.categories for tag in category["tags"]}
            missing = [tag for tag in context.page.meta.get("tags") or [] if tag not in known]
            if missing:
                raise ValueError(
                    f"{context.page.path} has tags that aren't in any of zensical.toml's tag_categories: "
                    f"{', '.join(map(str, missing))}"
                )
        if TAG_LIST in lines:
            at = lines.index(TAG_LIST)
            lines = [*lines[:at], *tag_list(self.categories), *lines[at + 1 :]]
        return lines


class PageMetaExtension(Extension):
    def __init__(self, **kwargs: Any):
        self.config = {"pages": [{}, "Metadata for each page, by its path in docs/"]}
        super().__init__(**kwargs)

    def extendMarkdown(self, md: Markdown) -> None:
        missing = sorted(name for name in self.getConfig("pages") if not (DOCS / name).is_file())
        if missing:
            raise ValueError(f"zensical.toml has settings for pages not in docs/: {', '.join(missing)}")
        md.preprocessors.register(_PageMeta(md, self.getConfig("pages"), tag_categories()), "site_page_meta", 50)


def makeExtension(**kwargs: Any) -> PageMetaExtension:
    return PageMetaExtension(**kwargs)
