"""fastfeed returns what feedparser.parse does, for every key, or falls back"""

from __future__ import annotations

import random
import time
from pathlib import Path
from xml.sax.saxutils import escape

import feedparser
import pytest

from youpdated.sources import fastfeed
from youpdated.sources.feed import entry_body, html_to_text, parse_document

FIXTURES = Path(__file__).parent / "fixtures"
FEEDS = sorted(
    p.name for p in FIXTURES.iterdir() if p.suffix in (".xml", ".atom", ".rss") and p.name != "maven_guava.xml"
)


def _plain(value):
    """``value`` with every lazy value worked out, as plain dicts and lists"""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _fast(data: bytes) -> fastfeed.Parsed:
    """``fastfeed.parse`` for a feed it takes"""
    parsed = fastfeed.parse(data)
    assert parsed is not None
    return parsed


def compare(data: bytes) -> bool:
    """Whether fastfeed took ``data``; fails if what it gave differs from feedparser"""
    fast = fastfeed.parse(data)
    if fast is None:
        return False
    full = feedparser.parse(data)
    assert [e.body_text(html_to_text) for e in fast.entries] == [entry_body(e) for e in full.entries]
    assert fast["version"] == full["version"]
    assert fast["bozo"] == full["bozo"]
    assert _plain(fast.feed) == _plain(full.feed)
    assert len(fast.entries) == len(full.entries)
    for ours, theirs in zip(fast.entries, full.entries):
        assert _plain(ours) == _plain(theirs)
    return True


@pytest.mark.parametrize("name", FEEDS)
def test_fixtures_take_the_fast_path_and_match(name):
    assert compare((FIXTURES / name).read_bytes())


def test_parse_document_uses_the_fast_path():
    parsed = parse_document((FIXTURES / "github_releases.atom").read_bytes())
    assert isinstance(parsed, fastfeed.Parsed)


@pytest.mark.parametrize(
    "data",
    [
        b"\xef\xbb\xbf<?xml version='1.0'?><rss version='2.0'><channel/></rss>",
        b"<?xml version='1.0' encoding='iso-8859-1'?><rss version='2.0'><channel/></rss>",
        b"<!DOCTYPE rss [<!ENTITY x 'y'>]><rss version='2.0'><channel/></rss>",
        b"<!-- <a --><!DOCTYPE rss [<!ENTITY x 'y'>]><rss version='2.0'><channel><title>&x;</title></channel></rss>",
        b"<?pi <a?><!DOCTYPE rss><rss version='2.0'><channel/></rss>",
        b"<rdf:RDF xmlns:rdf='http://www.w3.org/1999/02/22-rdf-syntax-ns#'/>",
        b"<rss version='2.0'><channel><item><title>a &nbsp; b</title></item></channel></rss>",
        b"<rss version='2.0'><channel><item><georss:point xmlns:georss='http://www.georss.org/georss'>1 2</georss:point></item></channel></rss>",
        b"<feed xmlns='http://www.w3.org/2005/Atom'><entry><content type='xhtml'><div>x</div></content></entry></feed>",
        b"<html><body>not a feed</body></html>",
        b"<rss version='2.0'><channel><item><title>unclosed</channel></rss>",
    ],
)
def test_what_only_feedparser_follows_goes_to_it(data):
    assert fastfeed.parse(data) is None


def test_a_feedparser_without_an_internal_leaves_feeds_to_it():
    """Sources still load, and feeds go to feedparser whole"""
    import subprocess
    import sys

    code = (
        "import feedparser.mixin as m; del m._FeedParserMixin.map_content_type\n"
        "import youpdated.sources\n"
        "from youpdated.sources import fastfeed\n"
        "assert fastfeed.parse(b\"<rss version='2.0'><channel/></rss>\") is None\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_a_long_entity_name_is_not_compared_at_every_length():
    """At every length, this took hours"""
    name = "a" * 5_000_000
    started = time.process_time()
    assert fastfeed._text_survives(f"<p>&{name}</p>")
    assert time.process_time() - started < 10
    assert not fastfeed._text_survives("<p>&frac12" + name)


def test_an_untested_feedparser_reads_feeds_itself(monkeypatch):
    data = (FIXTURES / "github_releases.atom").read_bytes()
    monkeypatch.setattr(feedparser, "__version__", "6.0.9")
    assert fastfeed.parse(data) is None
    assert parse_document(data).entries


def test_a_bug_in_the_fast_path_is_logged_and_left_to_feedparser(monkeypatch, caplog):
    def broken(self, content):
        raise KeyError("bug")

    monkeypatch.setattr(fastfeed._Machine, "run", broken)
    with caplog.at_level("DEBUG", logger="youpdated"):
        assert parse_document((FIXTURES / "github_releases.atom").read_bytes()).entries
    assert "fastfeed failed" in caplog.text and "KeyError" in caplog.text


def test_a_feed_only_feedparser_follows_is_not_logged_as_a_bug(caplog):
    with caplog.at_level("DEBUG", logger="youpdated"):
        assert fastfeed.parse(b"<rss version='2.0'><channel><item><title>unclosed</channel></rss>") is None
    assert not caplog.records


def test_a_body_whose_text_sanitizing_changes_is_sanitized():
    data = (
        b"<rss version='2.0'><channel><item><description>&lt;applet&gt;x&lt;/applet&gt;ok &amp;foo;"
        b"</description></item></channel></rss>"
    )
    assert compare(data)
    entry = _fast(data).entries[0]
    assert entry.body_text(html_to_text) == "ok &foo"


def test_lazy_values_read_like_plain_ones():
    data = (FIXTURES / "steam_news.xml").read_bytes()
    fast, full = _fast(data), feedparser.parse(data)
    entry, theirs = fast.entries[0], full.entries[0]
    assert entry.summary == theirs.summary
    assert entry["description"] == theirs["description"]
    assert "summary" in entry and entry.get("summary_detail") == theirs.get("summary_detail")
    assert dict(_fast(data).entries[0]) == dict(theirs)
    assert not (_fast(data).entries[0] != dict(theirs))


BODIES = [
    "<p>Hello <b>world</b></p>", "Q&A https://x.com/?a=1&b=2", "AT&T &copy; 2020", "&foo; bar",
    "a < b > c", "<script>x()</script>y", "<applet>a</applet>b", "line1&#13;\nline2", "<p>a<br/>b</p>",
    "<!-- c -->x", "<img src='/rel.png' alt='x'>text", '<a href="/x">rel link</a>', "<div>x<div>y</div></div>",
    "<svg><text>s</text></svg>t", "&#128; euro &#x9f;", "café ☕", "Ã©t mojibake", "<pre>code &lt;tag&gt;</pre>",
    "<P>UPPER</P><BR>", "<table><tr><td>a</td></tr></table>", "&nbsp;lead", "<ul><li>1</li><li>2</li></ul>",
    "&amp;amp; double", "<iframe>frame</iframe>", "<noscript>ns</noscript>", "text &#x26; and &#38;",
    "<font color=red>f</font>", "emoji 😀 &#128512;", "<b>unclosed", "</p>stray close",
    "<a href='x?a=1&amp;b=2'>q</a>", "&notit;", "&not it", "&ampx", "&lt;script&gt;", "", "   ",
    "<p>" + "long text " * 80 + "</p>", "<h1>Head</h1><p>para</p>", "<span style='color:red'>s</span>",
    "<a.b>odd</a.b>", "&a.b; c", "<p<b>broken", "<video src=x>v</video>", "x\u0085y",
    "<em>é</em>Ã<b>©</b>", "<br>", "<math><mi>x</mi></math>", "<textarea><b>t</b></textarea>",
]
TITLES = [
    "Release 1.0", "v2.3.4-rc.1", "A &amp; B", "&lt;b&gt;bold&lt;/b&gt;", "<b>raw</b>", "Café", "Ã©",
    "", "  padded  ", "x &#150; y", "<![CDATA[cdata <i>x</i>]]>", "AT&amp;T", "&lt;script&gt;x&lt;/script&gt;",
    "1 &lt; 2", "&amp;copy; 2020",
]
DATES = [
    "2024-03-01T12:00:00Z", "Tue, 10 Jun 2003 04:00:00 GMT", "2024-03-01", "garbage", "",
    "2024-03-01T12:00:00.123456+02:00", "Mon, 32 Foo 2003",
]
URLS = ["https://example.com/a", "/relative/path", "https://example.com/q?a=1&amp;b=2", "", " https://e.com/sp ",
        "http:///x", "tag:github.com,2008:Repository/1/v1.0", "javascript:alert(1)", "https://ex.com/a&amp;amp;b"]


def _text(rng: random.Random, value: str) -> str:
    if value.startswith("<![CDATA["):
        return value
    if rng.random() < 0.15 and "]]>" not in value and "&#" not in value:
        return f"<![CDATA[{value}]]>"
    return escape(value).replace("&amp;#", "&#")


def _type(rng):
    return rng.choice(["", " type='html'", " type='text'", " type='text/html'", " type='TEXT/PLAIN'", " type='image/png'" if rng.random() < 0.1 else ""])


def _atom_entry(rng):
    parts = []
    for _ in range(rng.randint(0, 9)):
        kind = rng.randrange(17)
        if kind == 0:
            parts.append(f"<id>{escape(rng.choice(URLS)).replace('&amp;amp;', '&amp;')}</id>")
        elif kind == 1:
            parts.append(f"<title{_type(rng)}>{_text(rng, rng.choice(TITLES))}</title>")
        elif kind == 2:
            attrs = rng.choice(["", " rel='alternate'", " rel='self'", " rel='enclosure'", " rel='ALTERNATE'"])
            attrs += rng.choice(["", " type='text/html'", " type='application/atom+xml'", " type='TEXT/HTML'"])
            href = rng.choice(["href", "url", "uri"])
            if rng.random() < 0.1:
                parts.append(f"<link{attrs}>{escape(rng.choice(URLS))}</link>")
            else:
                parts.append(f"<link{attrs} {href}='{escape(rng.choice(URLS))}'/>")
        elif kind in (3, 4, 5):
            tag = ("published", "updated", "created")[kind - 3]
            parts.append(f"<{tag}>{escape(rng.choice(DATES))}</{tag}>")
        elif kind == 6:
            src = " src='https://e.com/s'" if rng.random() < 0.05 else ""
            base = " xml:base='https://base.example/dir/'" if rng.random() < 0.1 else ""
            parts.append(f"<content{_type(rng)}{src}{base}>{_text(rng, rng.choice(BODIES))}</content>")
        elif kind == 7:
            parts.append(f"<summary{_type(rng)}>{_text(rng, rng.choice(BODIES))}</summary>")
        elif kind == 8:
            inner = rng.choice(["<name>Ann</name>", "<name>Ann</name><email>a@e.com</email>", "<email>a@e.com</email>",
                                "<name>Ann</name><uri>https://ann.example</uri>", ""])
            parts.append(f"<author>{inner}</author>")
        elif kind == 9:
            parts.append(rng.choice(["<category term='x'/>", "<category>y</category>", "<category term='a' label='b'/>"]))
        elif kind == 10:
            group = "".join(rng.sample([
                f"<media:title>{_text(rng, rng.choice(TITLES))}</media:title>",
                f"<media:description>{_text(rng, rng.choice(BODIES))}</media:description>",
                "<media:thumbnail url='https://i.example/t.jpg' width='1' height='2'/>",
                "<media:content url='https://v.example/v' type='application/x-shockwave-flash'/>",
                f"<media:community><media:starRating count='3'/><media:statistics views='{rng.choice(['0', '12', ''])}'/></media:community>",
            ], rng.randint(0, 5)))
            parts.append(f"<media:group>{group}</media:group>")
        elif kind == 11:
            parts.append(f"<yt:videoId>{rng.choice(['abc', ' padded ', ''])}</yt:videoId>")
        elif kind == 12:
            parts.append(rng.choice(["<foo>bar</foo>", "<foo attr='1'/>", "<x:thing xmlns:x='urn:x'>t</x:thing>", "<date>2020</date>"]))
        elif kind == 13:
            parts.append(f"<source><title>{_text(rng, rng.choice(TITLES))}</title><id>urn:s</id></source>")
        elif kind == 14:
            parts.append(f"<media:thumbnail url='https://i.example/{rng.randrange(9)}.jpg'/>")
        elif kind == 15:
            parts.append(f"<rights{_type(rng)}>{_text(rng, rng.choice(BODIES))}</rights>")
        else:
            parts.append(f"<dc:date>{escape(rng.choice(DATES))}</dc:date>")
    lang = rng.choice(["", " xml:lang='en'", " xml:lang=''"])
    base = " xml:base='https://base.example/'" if rng.random() < 0.1 else ""
    return f"<entry{lang}{base}>" + "".join(parts) + "</entry>"


def _rss_item(rng):
    parts = []
    for _ in range(rng.randint(0, 9)):
        kind = rng.randrange(16)
        if kind == 0:
            parts.append(f"<title>{_text(rng, rng.choice(TITLES))}</title>")
        elif kind == 1:
            parts.append(f"<link>{escape(rng.choice(URLS)).replace('&amp;amp;', '&amp;')}</link>")
        elif kind == 2:
            parts.append(f"<description>{_text(rng, rng.choice(BODIES))}</description>")
        elif kind == 3:
            perma = rng.choice(["", " isPermaLink='false'", " isPermaLink='true'", " isPermaLink='FALSE'"])
            parts.append(f"<guid{perma}>{escape(rng.choice(URLS))}</guid>")
        elif kind == 4:
            parts.append(f"<pubDate>{escape(rng.choice(DATES))}</pubDate>")
        elif kind == 5:
            parts.append(f"<dc:date>{escape(rng.choice(DATES))}</dc:date>")
        elif kind == 6:
            parts.append(f"<content:encoded>{_text(rng, rng.choice(BODIES))}</content:encoded>")
        elif kind == 7:
            parts.append(rng.choice(["<dc:creator>Ann</dc:creator>", "<dc:creator></dc:creator>"]))
        elif kind == 8:
            parts.append(rng.choice(["<category>x</category>", "<category domain='d'>y</category>", "<comments>https://e.com/c</comments>"]))
        elif kind == 9:
            parts.append("<enclosure url='https://e.com/a.mp3' length='1' type='audio/mpeg'/>")
        elif kind == 10:
            parts.append(f"<atom:link rel='{rng.choice(['self', 'alternate'])}' href='{escape(rng.choice(URLS))}'/>")
        elif kind == 11:
            parts.append(f"<itunes:summary>{_text(rng, rng.choice(BODIES))}</itunes:summary>")
        elif kind == 12:
            parts.append(rng.choice(["<itunes:duration>1:00</itunes:duration>", "<itunes:explicit>yes</itunes:explicit>",
                                     "<itunes:image href='https://e.com/i.png'/>", "<itunes:keywords>a, b</itunes:keywords>"]))
        elif kind == 13:
            parts.append(f"<media:content url='https://e.com/v'><media:title>{_text(rng, rng.choice(TITLES))}</media:title>"
                         f"<media:description>{_text(rng, rng.choice(BODIES))}</media:description></media:content>")
        elif kind == 14:
            parts.append(f"<source url='https://src.example/feed'>{_text(rng, rng.choice(TITLES))}</source>")
        else:
            parts.append(rng.choice(["<foo>bar</foo>", "<slash:comments>3</slash:comments>", "<wfw:commentRss>https://e.com/r</wfw:commentRss>"]))
    return "<item>" + "".join(parts) + "</item>"


NS = ("xmlns:media='http://search.yahoo.com/mrss/' xmlns:yt='http://www.youtube.com/xml/schemas/2015' "
      "xmlns:dc='http://purl.org/dc/elements/1.1/' xmlns:content='http://purl.org/rss/1.0/modules/content/' "
      "xmlns:itunes='http://www.itunes.com/dtds/podcast-1.0.dtd' xmlns:atom='http://www.w3.org/2005/Atom' "
      "xmlns:slash='http://purl.org/rss/1.0/modules/slash/' xmlns:wfw='http://wellformedweb.org/commentAPI/'")


def generated(seed: int) -> bytes:
    rng = random.Random(seed)
    declaration = rng.choice(["<?xml version='1.0' encoding='UTF-8'?>\n", "<?xml version=\"1.0\"?>", "",
                              "<?xml version='1.0' encoding='utf-8'?><!-- made by hand -->\n"])
    if rng.random() < 0.5:
        head = []
        for _ in range(rng.randint(0, 6)):
            head.append(rng.choice([
                f"<title{_type(rng)}>{_text(rng, rng.choice(TITLES))}</title>",
                f"<subtitle>{_text(rng, rng.choice(BODIES))}</subtitle>",
                "<author><name>Chan</name><uri>https://c.example</uri></author>",
                "<author><name>Chan</name><email>c@e.com</email></author>",
                "<link rel='alternate' href='https://c.example/'/>", "<link rel='self' href='https://c.example/feed'/>",
                "<yt:channelId>UC1</yt:channelId>", "<generator uri='https://g.example' version='1'>Gen</generator>",
                "<icon>/icon.png</icon>", "<logo>https://l.example/l.png</logo>", f"<updated>{rng.choice(DATES)}</updated>",
            ]))
        entries = "".join(_atom_entry(rng) for _ in range(rng.randint(0, 5)))
        lang = rng.choice(["", " xml:lang='en-US'"])
        body = f"<feed xmlns='http://www.w3.org/2005/Atom' {NS}{lang}>" + "".join(head) + entries + "</feed>"
    else:
        head = []
        for _ in range(rng.randint(0, 6)):
            head.append(rng.choice([
                f"<title>{_text(rng, rng.choice(TITLES))}</title>", "<link>https://c.example/</link>",
                f"<description>{_text(rng, rng.choice(BODIES))}</description>", "<language>en</language>",
                "<image><url>https://c.example/i.png</url><title>Img</title><link>https://c.example/</link></image>",
                "<image><url>https://c.example/i.png</url><foo>x</foo><title>Img</title></image>",
                f"<lastBuildDate>{rng.choice(DATES)}</lastBuildDate>", "<generator>Gen</generator>",
                "<atom:link rel='self' href='https://c.example/rss'/>", "<itunes:author>Pod</itunes:author>",
                "<itunes:owner><itunes:name>O</itunes:name><itunes:email>o@e.com</itunes:email></itunes:owner>",
                "<textInput><title>T</title><name>n</name><link>https://c.example/s</link></textInput>",
                "<managingEditor>ed@e.com (Ed)</managingEditor>", "<ttl>60</ttl>",
            ]))
        items = "".join(_rss_item(rng) for _ in range(rng.randint(0, 5)))
        version = rng.choice(["2.0", "0.92", "2.01", ""])
        body = f"<rss version='{version}' {NS}><channel>" + "".join(head) + items + "</channel></rss>"
    return (declaration + body).encode("utf-8")


@pytest.mark.parametrize("chunk", range(8))
def test_generated_feeds_match_feedparser(chunk):
    taken = 0
    for seed in range(chunk * 250, (chunk + 1) * 250):
        data = generated(seed)
        try:
            taken += compare(data)
        except AssertionError:
            pytest.fail(f"seed {seed} differs:\n{data.decode()}")
    assert taken > 125


def _full_html_to_text(html: str | None, limit: int | None = 400) -> str | None:
    """html_to_text as it used to function, parsing everything"""
    import re

    from youpdated.sources.feed import _TextExtractor

    if not html:
        return None
    parser = _TextExtractor()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        parser.parts = [re.sub(r"<[^>]+>", " ", html)]
    text = "".join(parser.parts)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    if not text:
        return None
    if limit and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


PIECES = BODIES + [
    " ", "\n", "\n\n", "\t \r\n", " ", " ", "word", "<p>", "</p>", "<br>", "<li>", "<script>", "</script>",
    "<style>p{}</style>", "<!DOCTYPE html>", "<![CDATA[x]]>", "<!bogus>", "<?pi?>", "&amp", "&", "&#", "&#x2028;",
    "<!--", "-->", "<", ">", "<div\n>", "x" * 50, "longer words here " * 5,
]


def _bodies():
    for name in FEEDS:
        parsed = feedparser.parse((FIXTURES / name).read_bytes())
        for entry in parsed.entries:
            for key in ("summary", "description"):
                if entry.get(key):
                    yield entry[key]
            for content in entry.get("content", []):
                yield content.get("value")
    rng = random.Random(7)
    for _ in range(6000):
        yield "".join(rng.choice(PIECES) for _ in range(rng.randint(0, 120)))


def test_html_to_text_matches_the_full_parse():
    for body in _bodies():
        for limit in (400, 40, 1, None):
            assert html_to_text(body, limit) == _full_html_to_text(body, limit), (body, limit)
