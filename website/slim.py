"""Partially compacts the built docs site

    python website/slim.py [build/site]

* Whitespace the templates leave between tags is folded to one newline. Whitespace that
  shows (``<pre>``, ``<textarea>``, and inline ``<code>`` and ``<kbd>``, which the theme
  sets ``white-space: pre-wrap`` on) or is code (``<script>``, ``<style>``) is left alone,
  as is whitespace inside a tag or in text.
* Theme files no page, stylesheet or script names are removed, like the stylesheets of the
  theme variant the site doesn't use. License notices are kept.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_KEPT = re.compile(r"(<(pre|textarea|script|style|code|kbd)\b.*?</\2\s*>)", re.S | re.I)
_BETWEEN_TAGS = re.compile(r">[ \t\r\f\v]*\n\s*<")
_TEXT = {".html", ".css", ".js", ".json", ".xml", ".xsl", ".webmanifest", ".txt"}
_PRUNABLE = {".css", ".js", ".map", ".png", ".svg", ".woff", ".woff2"}


def fold(page: str) -> str:
    parts = _KEPT.split(page)
    out = []
    for index, part in enumerate(parts):
        kind = index % 3
        if kind == 0:
            out.append(_BETWEEN_TAGS.sub(">\n<", part))
        elif kind == 1:
            out.append(part)
    return "".join(out)


def unused(site: Path) -> list[Path]:
    files = [path for path in site.rglob("*") if path.is_file()]
    text = "\n".join(
        path.read_text(encoding="utf-8", errors="replace") for path in files if path.suffix in _TEXT
    )
    return [
        path
        for path in files
        if path.parts[len(site.parts)] == "assets" and path.suffix in _PRUNABLE and path.name not in text
    ]


def main(site: Path) -> None:
    before = sum(path.stat().st_size for path in site.rglob("*") if path.is_file())
    for page in site.rglob("*.html"):
        source = page.read_text(encoding="utf-8")
        folded = fold(source)
        if folded != source:
            page.write_text(folded, encoding="utf-8")
    for path in unused(site):
        path.unlink()
    for folder in sorted((p for p in site.rglob("*") if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        if not any(folder.iterdir()):
            folder.rmdir()
    after = sum(path.stat().st_size for path in site.rglob("*") if path.is_file())
    print(f"{site}: {before:,} -> {after:,} bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "build/site"))
