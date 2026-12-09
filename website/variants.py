"""Markdown extension for docs pages that read differently on GitHub and on the site

GitHub shows docs/*.md as plain Markdown, and hides HTML comments. So:

    <!-- site-only
    Markdown only the site shows, such as tabs, icons, or a snippet include
    -->

    <!-- github-only -->
    Markdown only GitHub shows
    <!-- /github-only -->

The site unwraps the first and drops the second. This runs before snippets, so a snippet
include inside a site-only block works.
"""

from __future__ import annotations

from typing import Any

from markdown import Extension, Markdown
from markdown.preprocessors import Preprocessor

SITE_START, SITE_END = "<!-- site-only", "-->"
GITHUB_START, GITHUB_END = "<!-- github-only -->", "<!-- /github-only -->"


class _Variants(Preprocessor):
    def run(self, lines: list[str]) -> list[str]:
        out: list[str] = []
        closing: str | None = None
        opened_at = 0
        for number, line in enumerate(lines, 1):
            marker = line.strip()
            if closing is None:
                if marker == SITE_START:
                    closing, opened_at = SITE_END, number
                elif marker == GITHUB_START:
                    closing, opened_at = GITHUB_END, number
                else:
                    out.append(line)
            elif marker == closing:
                closing = None
            elif closing == SITE_END:
                out.append(line)
        if closing is not None:
            kind = "site-only" if closing == SITE_END else "github-only"
            raise ValueError(f"The {kind} block opened on line {opened_at} has no {closing!r} to close it")
        return out


class VariantsExtension(Extension):
    def extendMarkdown(self, md: Markdown) -> None:
        md.preprocessors.register(_Variants(md), "site_variants", 40)


def makeExtension(**kwargs: Any) -> VariantsExtension:
    return VariantsExtension(**kwargs)
