"""Makes news feed links work in feed readers, and deletes the rss plugin's second feed

    python website/feed.py [build/site]
"""

from __future__ import annotations

import html
import re
import sys
import tomllib
from pathlib import Path
from urllib.parse import urljoin, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
from addlink import add_link  # noqa: E402

FEED = "news.xml"
UPDATED_FEED = "feed_rss_updated.xml"
_ITEM = re.compile(r"<item>.*?</item>", re.S)
_LINK = re.compile(r"<link>([^<]*)</link>")
_DESCRIPTION = re.compile(r"(<description>)(.*?)(</description>)", re.S)
_ATTRIBUTE = re.compile(r'\b(href|src)="([^"]*)"')
_COPY = re.compile(r'<button\b[^>]*\bdata-yp-copy="([^"]*)"[^>]*>.*?</button>', re.S)


def _site_url() -> str:
    config = tomllib.loads((Path(__file__).resolve().parent.parent / "zensical.toml").read_text(encoding="utf-8"))
    return config["project"]["site_url"]


def absolute(value: str, page: str, site_url: str) -> str:
    """``value`` as a link that works from anywhere"""
    add = add_link(value)
    if add is not None:
        # add_link already encoded the value
        return urljoin(site_url, "add/") + "#url=" + add.split("url=", 1)[1]
    if urlsplit(value).scheme:
        return value
    return urljoin(page, value)


def _rewrite(post: str, page: str, site_url: str) -> str:
    """A post's HTML with its links absolute"""
    post = _COPY.sub(lambda m: f" <code>{m[1]}</code>", post)
    return _ATTRIBUTE.sub(lambda m: f'{m[1]}="{html.escape(absolute(html.unescape(m[2]), page, site_url))}"', post)


def fix(feed: str, site_url: str) -> str:
    def item(match: re.Match[str]) -> str:
        text = match[0]
        link = _LINK.search(text)
        if link is None:
            return text
        page = html.unescape(link[1]).strip()

        def description(m: re.Match[str]) -> str:
            body = m[2]
            if body.startswith("<![CDATA[") and body.endswith("]]>"):
                post = _rewrite(body[len("<![CDATA["):-len("]]>")], page, site_url)
                return m[1] + "<![CDATA[" + post.replace("]]>", "]]]]><![CDATA[>") + "]]>" + m[3]
            return m[1] + html.escape(_rewrite(html.unescape(body), page, site_url), quote=True) + m[3]

        return _DESCRIPTION.sub(description, text)

    return _ITEM.sub(item, feed)


def main(argv: list[str]) -> int:
    site = Path(argv[1]) if len(argv) > 1 else Path("build/site")
    path = site / FEED
    if not path.is_file():
        print(f"{path} not found: build the site first", file=sys.stderr)
        return 1
    path.write_text(fix(path.read_text(encoding="utf-8"), _site_url()), encoding="utf-8")
    (site / UPDATED_FEED).unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
