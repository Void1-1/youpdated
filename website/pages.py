"""Markdown extension that gives docs pages their site metadata from zensical.toml"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from markdown import Extension, Markdown
from markdown.preprocessors import Preprocessor
from zensical.extensions.context import ContextPreprocessor

DOCS = Path(__file__).resolve().parent.parent / "docs"


class _PageMeta(Preprocessor):
    def __init__(self, md: Markdown, pages: dict[str, dict[str, Any]]):
        super().__init__(md)
        self.pages = pages

    def run(self, lines: list[str]) -> list[str]:
        context = ContextPreprocessor.from_markdown(self.md)
        if context is not None:
            for key, value in self.pages.get(context.page.path, {}).items():
                context.page.meta.setdefault(key, value)
        return lines


class PageMetaExtension(Extension):
    def __init__(self, **kwargs: Any):
        self.config = {"pages": [{}, "Metadata for each page, by its path in docs/"]}
        super().__init__(**kwargs)

    def extendMarkdown(self, md: Markdown) -> None:
        missing = sorted(name for name in self.getConfig("pages") if not (DOCS / name).is_file())
        if missing:
            raise ValueError(f"zensical.toml has settings for pages not in docs/: {', '.join(missing)}")
        md.preprocessors.register(_PageMeta(md, self.getConfig("pages")), "site_page_meta", 50)


def makeExtension(**kwargs: Any) -> PageMetaExtension:
    return PageMetaExtension(**kwargs)
