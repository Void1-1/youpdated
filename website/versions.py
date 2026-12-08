"""Markdown extension: {macos-version} and {windows-version} into the apps' newest stable versions

For the download buttons on the app pages. Building the app pages needs a connection.
"""

from __future__ import annotations

from functools import cache
from typing import Any

from markdown import Extension, Markdown
from markdown.preprocessors import Preprocessor

import youpdated

REPO = "Void1-1/youpdated"
TAGS = {"{macos-version}": "app-macos-v", "{windows-version}": "app-windows-v"}


@cache  # `zensical serve` renders a page again on every edit
def newest_stable(prefix: str) -> str:
    """The highest version released with a ``prefix`` tag, leaving out betas and other pre-releases"""
    found = youpdated.newer(
        "github",
        REPO,
        current="0",
        versions={"match": f"{prefix}*"},
        ignore=["prerelease"],
        product="youpdated-docs",
    )
    if not found or found[0].version is None:
        raise ValueError(f"No stable {prefix}<version> release of {REPO} for the download button")
    return found[0].version.removeprefix(prefix)


class _Versions(Preprocessor):
    def run(self, lines: list[str]) -> list[str]:
        for name, prefix in TAGS.items():
            if any(name in line for line in lines):
                version = newest_stable(prefix)
                lines = [line.replace(name, version) for line in lines]
        return lines


class VersionsExtension(Extension):
    def extendMarkdown(self, md: Markdown) -> None:
        md.preprocessors.register(_Versions(md), "site_versions", 35)


def makeExtension(**kwargs: Any) -> VersionsExtension:
    return VersionsExtension(**kwargs)
