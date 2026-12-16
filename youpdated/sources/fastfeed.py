"""A fast path through ``feedparser.parse`` for RSS 2.0 and Atom 1.0 feeds

feedparser reads every feed: a SAX layer, a FeedParserDict per lookup, and an HTML sanitizer run over every title and body of every entry.
:func:`parse` gives the same result for the feeds it understands, or ``None`` for feedparser:

* The state machine is feedparser's. An element feedparser has a handler for that isn't ported, 
  an odd document, or anything the port can't follow sends the whole document back to feedparser.
* Values are post-processed in the same way as feedparser's ``pop`` (URI joining, mojibake repair, cp1252),
  with feedparser's own helpers. HTML a body or summary has is resolved and sanitized with
  feedparser's functions when read, see :class:`_Markup`.
* :meth:`Entry.body_text` reads a body's text without sanitizing it when sanitizing can't change the text (:func:`_text_survives`).

``tests/test_fastfeed.py`` checks against feedparser over fixtures and generated feeds.

This system depends on feedparser's internals, so only the versions in ``TESTED`` are read here and any other does all the parsing itself.
"""

from __future__ import annotations

import copy
import html.entities
import logging
import re
import xml.parsers.expat
from typing import TYPE_CHECKING, Any, Callable, Iterator, Sequence

try:
    import feedparser
    from feedparser.datetimes import _parse_date
    from feedparser.html import _cp1252
    from feedparser.mixin import _FeedParserMixin
    from feedparser.api import StrictFeedParser
    from feedparser.sanitizer import _HTMLSanitizer, _sanitize_html
    from feedparser.urls import _urljoin, make_safe_absolute_uri, resolve_relative_uris
except ImportError:  # pragma: no cover
    if TYPE_CHECKING:
        raise
    feedparser = None

if TYPE_CHECKING:
    from _collections_abc import dict_items, dict_values

    class FeedParserDict(dict[Any, Any]):
        """feedparser's has no annotations, and type checkers guess its values wrong"""

        keymap: dict[str, Any]

        def __getattr__(self, key: str) -> Any: ...
        def __hash__(self) -> int: ...  # type: ignore[override]
else:
    try:
        from feedparser.util import FeedParserDict
    except ImportError:  # pragma: no cover
        feedparser = None
        FeedParserDict = dict


_LOG = logging.getLogger("youpdated")

# feedparser versions this gives the same results as
TESTED = frozenset({"6.0.10", "6.0.11", "6.0.12", "6.0.13", "6.0.14"})


class _Unsupported(Exception):
    """Something only feedparser follows"""


ATOM10 = "http://www.w3.org/2005/Atom"

_FEEDPARSER_START: frozenset[str] = frozenset()
_FEEDPARSER_END: frozenset[str] = frozenset()
if feedparser is not None:
    # feedparser's internals, any failure has all default back to feedparser
    try:
        _NAMESPACES = {k.lower(): v for k, v in _FeedParserMixin.namespaces.items()}
        _CAN_BE_RELATIVE_URI = _FeedParserMixin.can_be_relative_uri
        _MARKUP_ELEMENTS = _FeedParserMixin.can_contain_relative_uris | _FeedParserMixin.can_contain_dangerous_markup
        _HTML_TYPES = _FeedParserMixin.html_types
        _looks_like_html = _FeedParserMixin.looks_like_html
        _map_content_type = _FeedParserMixin.map_content_type
        _FEEDPARSER_START = frozenset(n[len("_start_"):] for n in dir(StrictFeedParser) if n.startswith("_start_"))
        _FEEDPARSER_END = frozenset(n[len("_end_"):] for n in dir(StrictFeedParser) if n.startswith("_end_"))
    except Exception:  # pragma: no cover
        if TYPE_CHECKING:
            raise
        feedparser = None


def _mojibake_fixed(output: str) -> str:
    """The end of feedparser's ``pop``: utf-8 read as latin-1, then cp1252's C1 code points"""
    try:
        output = output.encode("iso-8859-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return output.translate(_cp1252)


_C1 = re.compile("[\x80-\x9f]")


def _unchanged_by_fix(text: str) -> bool:
    """:func:`_mojibake_fixed` leaves ``text`` without changes"""
    if text.isascii():
        return True
    if _C1.search(text):
        return False
    try:
        return text.encode("iso-8859-1").decode("utf-8") == text
    except (UnicodeEncodeError, UnicodeDecodeError):
        return True


class _Markup:
    """An HTML value as ``pop`` stored it before resolving and sanitizing"""

    __slots__ = ("raw", "type", "base", "resolve", "sanitize", "_value")

    def __init__(self, raw: str, type_: str, base: str) -> None:
        self.raw = raw
        self.type = type_
        self.base = base
        # feedparser.parse reads these switches when it starts
        self.resolve = feedparser.RESOLVE_RELATIVE_URIS
        self.sanitize = feedparser.SANITIZE_HTML
        self._value: str | None = None

    def value(self) -> str:
        if self._value is None:
            output = self.raw
            if self.resolve:
                output = resolve_relative_uris(output, self.base, "utf-8", self.type)
            if self.sanitize:
                output = _sanitize_html(output, "utf-8", self.type)
            self._value = _mojibake_fixed(output)
        return self._value


class _LazyDict(FeedParserDict):
    """FeedParserDict whose :class:`_Markup` values are worked out on read"""

    def __getitem__(self, key: Any) -> Any:
        value = super().__getitem__(key)
        if type(value) is _Markup:
            value = value.value()
            for real in self._real_keys(key):
                if dict.__contains__(self, real):
                    dict.__setitem__(self, real, value)
                    break
        return value

    def _real_keys(self, key: Any) -> Sequence[Any]:
        real = self.keymap.get(key, key)
        if key == "updated" and not dict.__contains__(self, "updated"):
            return ("published",)
        return real if isinstance(real, list) else (real,)

    def __contains__(self, key: object) -> bool:
        if key in ("updated", "updated_parsed"):
            return dict.__contains__(self, key)
        try:
            FeedParserDict.__getitem__(self, key)
        except KeyError:
            return False
        return True

    def _resolved(self) -> None:
        for key, value in list(dict.items(self)):
            if type(value) is _Markup:
                dict.__setitem__(self, key, value.value())

    def items(self) -> dict_items[Any, Any]:
        self._resolved()
        return super().items()

    def values(self) -> dict_values[Any, Any]:
        self._resolved()
        return super().values()

    def copy(self) -> FeedParserDict:
        self._resolved()
        return FeedParserDict(dict.items(self))

    def __iter__(self) -> Iterator[Any]:
        self._resolved()
        return super().__iter__()

    def __eq__(self, other: object) -> bool:
        self._resolved()
        return super().__eq__(other)

    def __ne__(self, other: object) -> bool:
        self._resolved()
        return super().__ne__(other)

    __hash__ = FeedParserDict.__hash__ if feedparser is not None else object.__hash__

    def __repr__(self) -> str:
        self._resolved()
        return super().__repr__()

    def __reduce__(self) -> str | tuple[Any, ...]:
        self._resolved()
        return super().__reduce__()

    def __deepcopy__(self, memo: dict[int, Any]) -> FeedParserDict:
        self._resolved()
        return FeedParserDict(copy.deepcopy(dict(dict.items(self)), memo))

    def pop(self, *args: Any) -> Any:
        self._resolved()
        return super().pop(*args)

    def popitem(self) -> tuple[Any, Any]:
        self._resolved()
        return super().popitem()


class Entry(_LazyDict):
    """An entry, as feedparser would handle it"""

    def body_text(self, to_text: Callable[[str | None], str | None]) -> str | None:
        """``to_text`` of the entry's body, as :func:`.feed.entry_body` reads it"""
        content = dict.get(self, "content")
        if content and isinstance(content, list):
            first = content[0]
            value = dict.get(first, "value") if isinstance(first, dict) else None
            if type(value) is _Markup:
                if value._value is None and _text_survives(value.raw):
                    if value.raw:
                        return to_text(value.raw)
                elif value.value():
                    return to_text(value.value())
            elif value:
                return to_text(value)
        summary = self._summary()
        if type(summary) is _Markup:
            return _markup_text(summary, to_text)
        return to_text(summary)

    def body_markup(self) -> str | None:
        """The body :meth:`body_text` reads: sanitizing drops links to schemes it doesn't know, like youpdated://"""
        content = dict.get(self, "content")
        if content and isinstance(content, list):
            first = content[0]
            value = dict.get(first, "value") if isinstance(first, dict) else None
            if value:
                return value.raw if type(value) is _Markup else str(value)
        summary = self._summary()
        if type(summary) is _Markup:
            return summary.raw
        return summary if isinstance(summary, str) else None

    def _summary(self) -> Any:
        """What ``get('summary')`` gives, still unresolved"""
        if dict.__contains__(self, "summary"):
            return dict.__getitem__(self, "summary")
        return None


def _markup_text(markup: _Markup, to_text: Callable[[str | None], str | None]) -> str | None:
    if markup._value is None and _text_survives(markup.raw):
        return to_text(markup.raw)
    return to_text(markup.value())


# A body's text is the same once feedparser resolves and sanitizes it when it's made of tags the sanitizer doesn't change
_SAFE_TAG_NAMES = frozenset(
    "a abbr acronym address b big blockquote br caption center cite code col colgroup dd del dfn "
    "div dl dt em figcaption figure font h1 h2 h3 h4 h5 h6 hr i img ins kbd li ol p pre q s samp "
    "small span strike strong sub sup table tbody td tfoot th thead tr tt u ul var".split()
)
_OPEN_TAG = re.compile(
    r"""<([A-Za-z][A-Za-z0-9]*)(?:\s+[A-Za-z_:][-A-Za-z0-9_:.]*(?:\s*=\s*(?:"[^"<>]*"|'[^'<>]*'|[^\s"'=<>`]+))?)*\s*/?>"""
)
_CLOSE_TAG = re.compile(r"</([A-Za-z][A-Za-z0-9]*)\s*>")
_ANY_TAG = re.compile(_OPEN_TAG.pattern + "|" + _CLOSE_TAG.pattern)
_ANY_TAG_TEXT = re.compile("(?:" + _ANY_TAG.pattern.replace("(", "(?:").replace("(?:?:", "(?:") + ")")
_AMPERSAND = re.compile(r"&(?:#([0-9]{1,7});|#[xX]([0-9a-fA-F]{1,6});|([a-zA-Z][-.a-zA-Z0-9]*)(;?)|)")
_SAFE_TAGS: frozenset[str] = frozenset()
if feedparser is not None:
    try:
        _SAFE_TAGS = _SAFE_TAG_NAMES & _HTMLSanitizer.acceptable_elements
    except Exception:  # pragma: no cover
        if TYPE_CHECKING:
            raise
        feedparser = None
_KNOWN_ENTITIES = frozenset(html.entities.name2codepoint) | {"apos"}
# HTML5 names read without a `;`
_BARE_ENTITIES = frozenset(name for name in html.entities.html5 if not name.endswith(";"))
# A name can be as long as the body, so only this much of one is compared
_BARE_LONGEST = max(map(len, _BARE_ENTITIES))


_LOOSE_HASH = re.compile(r"&#(?![0-9]{1,7};|[xX][0-9a-fA-F]{1,6};)")


def _text_survives(raw: str) -> bool:
    """``raw``'s text reads the same once feedparser resolves and sanitizes it"""
    if "\r" in raw or "<!" in raw or "<?" in raw or not _unchanged_by_fix(raw):
        return False
    if "<" in raw:
        tags = _ANY_TAG.findall(raw)
        # Each tag holds a `<`
        if raw.count("<") != len(tags):
            return False
        names = {open_name or close_name for open_name, close_name in tags}
        if not names <= _SAFE_TAGS and not {name.lower() for name in names} <= _SAFE_TAGS:
            return False
        if not raw.isascii() and not all(tag.isascii() for tag in _ANY_TAG_TEXT.findall(raw)):
            return False
    if "&" in raw:
        if _LOOSE_HASH.search(raw):
            return False
        for decimal, hexadecimal, name, semicolon in set(_AMPERSAND.findall(raw)):
            if decimal or hexadecimal:
                value = int(decimal) if decimal else int(hexadecimal, 16)
                if not (0 < value <= 0x10FFFF) or 0x7F <= value <= 0x9F or 0xD800 <= value <= 0xDFFF:
                    return False
            elif name:
                if semicolon:
                    if name not in _KNOWN_ENTITIES:
                        return False
                elif any(name[:end] in _BARE_ENTITIES for end in range(1, min(len(name), _BARE_LONGEST) + 1)):
                    return False
    return True


class Parsed(FeedParserDict):
    """What ``feedparser.parse`` returns for these bytes"""


_XML_DECLARATION = re.compile(rb"^<\?xml[^>]*?>")
_DECLARED_ENCODING = re.compile(rb"""encoding\s*=\s*['"]([^'"]*)['"]""")
_FIRST_ELEMENT = re.compile(rb"<\w")
_DECLARATION = re.compile(rb"<!(?!--)")


def parse(content: bytes) -> Parsed | None:
    """``feedparser.parse(content)`` for an RSS 2.0 or Atom 1.0 feed, else ``None``"""
    if feedparser is None or feedparser.__version__ not in TESTED or not isinstance(content, bytes):
        return None
    declaration = _XML_DECLARATION.match(content)
    if declaration:
        encoding = _DECLARED_ENCODING.search(declaration.group(0))
        if encoding and encoding.group(1).lower() not in (b"utf-8", b"utf8"):
            return None
    elif content[:1] != b"<":
        return None
    # feedparser rewrites a DOCTYPE and its entities
    first = _FIRST_ELEMENT.search(content)
    if first is None or _DECLARATION.search(content, 0, first.start()):
        return None
    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        return None
    machine = _Machine()
    try:
        machine.run(content)
    except (_Unsupported, xml.parsers.expat.ExpatError, RecursionError):
        return None
    except Exception:
        _LOG.debug("fastfeed failed, falling back to feedparser for the feed", exc_info=True)
        return None
    if not machine.rooted:
        return None
    result = Parsed(
        bozo=False,
        entries=machine.entries,
        feed=machine.feeddata,
        headers={},
        encoding="utf-8",
        version=machine.version,
        namespaces=machine.namespaces_in_use,
    )
    return result


# _sync_author_detail's
_AUTHOR_EMAIL = re.compile(r"""(([a-zA-Z0-9\_\-\.\+]+)@((\[[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.)|(([a-zA-Z0-9\-]+\.)+))([a-zA-Z]{2,4}|[0-9]{1,3})(\]?))(\?subject=\S+)?""")


class _Machine:
    """feedparser's ``_FeedParserMixin`` and ``StrictFeedParser``, for the elements in ``_START``"""

    def __init__(self) -> None:
        self.feeddata: FeedParserDict = _LazyDict()
        self.entries: list[Entry] = []
        self.version = ""
        self.namespaces_in_use: dict[str, str] = {}
        self.infeed = self.inentry = self.incontent = self.intextinput = self.inimage = 0
        self.inauthor = self.incontributor = self.inpublisher = self.insource = 0
        self.sourcedata: FeedParserDict = _LazyDict()
        self.contentparams: dict[str, Any] = {}
        self._summaryKey: str | None = None
        self.namespacemap: dict[str | None, str] = {}
        self.elementstack: list[list[Any]] = []
        self.basestack: list[str] = []
        self.langstack: list[str | None] = []
        self.title_depth = -1
        self.depth = 0
        self.hasContent = 0
        self.guidislink = 0
        self.baseuri = ""
        self.lang: str | None = None
        self.property_depth_map: dict[int, dict[str, int]] = {}
        self.rooted = False
        self._seen_root = False
        self._start_names: dict[str, str] = {}
        self._end_names: dict[str, str] = {}

    def run(self, content: bytes) -> None:
        parser = xml.parsers.expat.ParserCreate(None, " ")
        parser.namespace_prefixes = True
        # Text in one piece
        parser.buffer_text = True
        parser.StartElementHandler = self._start_element
        parser.EndElementHandler = self._end_element
        parser.CharacterDataHandler = self.handle_data
        parser.StartNamespaceDeclHandler = self._start_namespace
        parser.SetParamEntityParsing(xml.parsers.expat.XML_PARAM_ENTITY_PARSING_NEVER)
        parser.StartDoctypeDeclHandler = self._doctype
        parser.Parse(content, True)

    def _doctype(self, *_: object) -> None:
        raise _Unsupported("DOCTYPE")

    def _start_namespace(self, prefix: str | None, uri: str | None) -> None:
        if not uri:
            return
        if prefix and uri == "http://www.w3.org/1999/xlink":
            raise _Unsupported("xlink")
        self.track_namespace(prefix or None, uri)
        self._start_names.clear()
        self._end_names.clear()

    def _start_element(self, name: str, attrs: dict[str, str]) -> None:
        tag = self._start_names.get(name)
        if tag is None:
            tag = self._start_names[name] = self._resolve_start(name)
        attrs_d: dict[str, str] = {}
        if not attrs:
            self.unknown_starttag(tag, [])
            return
        qnames = []
        for attrname, attrvalue in attrs.items():
            attr_parts = attrname.split(" ")
            if len(attr_parts) == 1:
                attr_ns, attrlocal, qname = "", attrname, attrname
            elif len(attr_parts) == 3:
                attr_ns, attrlocal, qname = attr_parts[0], attr_parts[1], attr_parts[2] + ":" + attr_parts[1]
            else:
                attr_ns, attrlocal, qname = attr_parts[0], attr_parts[1], attr_parts[1]
            attr_prefix = _NAMESPACES.get(attr_ns.lower(), "")
            if attr_prefix:
                attrlocal = attr_prefix + ":" + attrlocal
            attrs_d[attrlocal.lower()] = attrvalue
            qnames.append((qname, attrvalue))
        for qname, attrvalue in qnames:
            attrs_d[qname.lower()] = attrvalue
        self.unknown_starttag(tag, list(attrs_d.items()))

    def _resolve_start(self, name: str) -> str:
        """StrictFeedParser.startElementNS's name for expat's ``name``"""
        parts = name.split(" ")
        namespace, localname = (parts[0], parts[1]) if len(parts) > 1 else ("", name)
        if not self._seen_root:
            self._seen_root = True
            if not ((namespace == "" and localname == "rss") or (namespace == ATOM10 and localname == "feed")):
                raise _Unsupported("not an RSS 2.0 or Atom 1.0 document")
            self.rooted = True
        lowernamespace = namespace.lower()
        if "backend.userland.com/rss" in lowernamespace:
            raise _Unsupported("userland namespace")
        if localname == "math" or localname == "svg":
            raise _Unsupported("svg or math")
        prefix = _NAMESPACES.get(lowernamespace)
        if prefix:
            localname = prefix.lower() + ":" + localname
        elif namespace:
            for known, value in self.namespaces_in_use.items():
                if known and value == namespace:
                    localname = known + ":" + localname
                    break
        return localname.lower()

    def _end_element(self, name: str) -> None:
        tag = self._end_names.get(name)
        if tag is None:
            tag = self._end_names[name] = self._resolve_end(name)
        self.unknown_endtag(tag)

    def _resolve_end(self, name: str) -> str:
        """StrictFeedParser.endElementNS's name for expat's ``name``"""
        parts = name.split(" ")
        namespace, localname = (parts[0], parts[1]) if len(parts) > 1 else ("", name)
        prefix = _NAMESPACES.get(namespace.lower()) if namespace else ""
        if prefix:
            localname = prefix + ":" + localname
        elif namespace:
            for known, value in self.namespaces_in_use.items():
                if known and value == namespace:
                    localname = known + ":" + localname
                    break
        return localname.lower()

    # _FeedParserMixin

    def track_namespace(self, prefix: str | None, uri: str) -> None:
        loweruri = uri.lower()
        if not self.version:
            if (prefix, loweruri) == (None, "http://my.netscape.com/rdf/simple/0.9/"):
                self.version = "rss090"
            elif loweruri == "http://purl.org/rss/1.0/":
                self.version = "rss10"
            elif loweruri == "http://www.w3.org/2005/atom":
                self.version = "atom10"
        if loweruri.find("backend.userland.com/rss") != -1:
            raise _Unsupported("userland namespace")
        if loweruri in _NAMESPACES:
            self.namespacemap[prefix] = _NAMESPACES[loweruri]
            self.namespaces_in_use[_NAMESPACES[loweruri]] = uri
        else:
            self.namespaces_in_use[prefix or ""] = uri

    @staticmethod
    def _normalize_attributes(kv: tuple[str, str]) -> tuple[str, str]:
        k = kv[0].lower()
        v = kv[1].lower() if k in ("rel", "type") else kv[1]
        return k, v

    def unknown_starttag(self, tag: str, attrs: list[tuple[str, str]]) -> None:
        self.depth += 1
        attrs = [self._normalize_attributes(attr) for attr in attrs]
        attrs_d = dict(attrs)
        baseuri = attrs_d.get("xml:base", attrs_d.get("base")) or self.baseuri
        if self.baseuri:
            self.baseuri = make_safe_absolute_uri(self.baseuri, baseuri) or self.baseuri
        elif baseuri:
            self.baseuri = _urljoin(self.baseuri, baseuri)
        lang = attrs_d.get("xml:lang", attrs_d.get("lang")) if attrs_d else None
        if lang == "":
            lang = None
        elif lang is None:
            lang = self.lang
        if lang:
            if tag in ("feed", "rss", "rdf:RDF"):
                self.feeddata["language"] = lang.replace("_", "-")
        self.lang = lang
        self.basestack.append(self.baseuri)
        self.langstack.append(lang)

        if self.incontent:
            raise _Unsupported("element inside text")

        if tag.find(":") != -1:
            prefix, suffix = tag.split(":", 1)
        else:
            prefix, suffix = "", tag
        prefix = self.namespacemap.get(prefix, prefix)
        if prefix:
            prefix = prefix + "_"

        if (not prefix) and tag not in ("title", "link", "description", "name"):
            self.intextinput = 0
        if (not prefix) and tag not in ("title", "link", "description", "url", "href", "width", "height"):
            self.inimage = 0

        name = prefix + suffix
        handler = _START.get(name)
        if handler is not None:
            handler(self, attrs_d)
            return
        if name in _FEEDPARSER_START:
            raise _Unsupported(f"feedparser handles <{tag}>")
        if name in _AUTHORITATIVE_GENERIC:
            raise _Unsupported(f"<{tag}> would set a key read from the entry")
        if len(attrs_d) == 0:
            self.push(name, 1)
        else:
            context = self._get_context()
            context[name] = attrs_d

    def unknown_endtag(self, tag: str) -> None:
        if tag.find(":") != -1:
            prefix, suffix = tag.split(":", 1)
        else:
            prefix, suffix = "", tag
        prefix = self.namespacemap.get(prefix, prefix)
        if prefix:
            prefix = prefix + "_"
        name = prefix + suffix
        handler = _END.get(name)
        if handler is not None:
            handler(self)
        elif name in _FEEDPARSER_END:
            raise _Unsupported(f"feedparser handles </{tag}>")
        else:
            self.pop(name)

        if self.basestack:
            self.basestack.pop()
            if self.basestack and self.basestack[-1]:
                self.baseuri = self.basestack[-1]
        if self.langstack:
            self.langstack.pop()
            if self.langstack:
                self.lang = self.langstack[-1]
        self.depth -= 1

    def handle_data(self, text: str, escape: int = 1) -> None:
        if not self.elementstack:
            return
        if escape and self.contentparams.get("type") == "application/xhtml+xml":
            raise _Unsupported("xhtml content")
        self.elementstack[-1][2].append(text)

    def resolve_uri(self, uri: str) -> str:
        return _urljoin(self.baseuri or "", uri)

    def push(self, element: str, expecting_text: Any) -> None:
        self.elementstack.append([element, expecting_text, []])

    def pop(self, element: str, strip_whitespace: int = 1) -> Any:
        if not self.elementstack:
            return None
        if self.elementstack[-1][0] != element:
            return None
        element, expecting_text, pieces = self.elementstack.pop()

        if self.version == "atom10" and self.contentparams.get("type", "text") == "application/xhtml+xml":
            raise _Unsupported("xhtml content")

        output: Any = "".join(pieces)
        if strip_whitespace:
            output = output.strip()
        if not expecting_text:
            return output

        if self.contentparams.get("base64", 0):
            raise _Unsupported("base64 content")

        if (element in _CAN_BE_RELATIVE_URI) and output:
            if not element == "id" or self.guidislink:
                output = self.resolve_uri(output)

        if not self.version.startswith("atom") and self.contentparams.get("type") == "text/plain":
            if _looks_like_html(output):
                self.contentparams["type"] = "text/html"

        self.contentparams.pop("mode", None)
        self.contentparams.pop("base64", None)

        is_htmlish = _map_content_type(self.contentparams.get("type", "text/html")) in _HTML_TYPES
        if is_htmlish and element in _MARKUP_ELEMENTS:
            markup = _Markup(output, self.contentparams.get("type", "text/html"), self.baseuri)
            output = markup.value() if element == "title" else markup
        else:
            output = _mojibake_fixed(output)

        if element in ("category", "tags", "itunes_keywords"):
            return output

        if element == "title" and -1 < self.title_depth <= self.depth:
            return output

        if self.inentry and not self.insource:
            if element == "content":
                self.entries[-1].setdefault(element, [])
                contentparams = _LazyDict(self.contentparams)
                contentparams["value"] = output
                self.entries[-1][element].append(contentparams)
            elif element == "link":
                if not self.inimage:
                    output = output.replace("&amp;", "&")
                    output = re.sub("&([A-Za-z0-9_]+);", r"&\g<1>", output)
                    self.entries[-1][element] = output
                    if output:
                        self.entries[-1]["links"][-1]["href"] = output
            else:
                if element == "description":
                    element = "summary"
                old_value_depth = self.property_depth_map.setdefault(id(self.entries[-1]), {}).get(element)
                if old_value_depth is None or self.depth <= old_value_depth:
                    self.property_depth_map[id(self.entries[-1])][element] = self.depth
                    self.entries[-1][element] = output
                if self.incontent:
                    contentparams = _LazyDict(self.contentparams)
                    contentparams["value"] = output
                    self.entries[-1][element + "_detail"] = contentparams
        elif self.infeed or self.insource:
            context = self._get_context()
            if element == "description":
                element = "subtitle"
            context[element] = output
            if element == "link":
                output = re.sub("&([A-Za-z0-9_]+);", r"&\g<1>", output)
                context[element] = output
                context["links"][-1]["href"] = output
            elif self.incontent:
                contentparams = _LazyDict(self.contentparams)
                contentparams["value"] = output
                context[element + "_detail"] = contentparams
        return output

    def push_content(self, tag: str, attrs_d: dict[str, str], default_content_type: str, expecting_text: Any) -> None:
        self.incontent += 1
        if self.lang:
            self.lang = self.lang.replace("_", "-")
        self.contentparams = {
            "type": _map_content_type(attrs_d.get("type", default_content_type)),
            "language": self.lang,
            "base": self.baseuri,
        }
        self.contentparams["base64"] = self._is_base64(attrs_d, self.contentparams)
        self.push(tag, expecting_text)

    def pop_content(self, tag: str) -> Any:
        value = self.pop(tag)
        self.incontent -= 1
        self.contentparams.clear()
        return value

    def _is_base64(self, attrs_d: dict[str, str], contentparams: dict[str, Any]) -> int:
        if attrs_d.get("mode", "") == "base64":
            return 1
        if self.contentparams["type"].startswith("text/"):
            return 0
        if self.contentparams["type"].endswith("+xml"):
            return 0
        if self.contentparams["type"].endswith("/xml"):
            return 0
        return 1

    @staticmethod
    def _enforce_href(attrs_d: dict[str, str]) -> dict[str, str]:
        href = attrs_d.get("url", attrs_d.get("uri", attrs_d.get("href", None)))
        if href:
            attrs_d.pop("url", None)
            attrs_d.pop("uri", None)
            attrs_d["href"] = href
        return attrs_d

    def _save(self, key: str, value: Any, overwrite: bool = False) -> None:
        context = self._get_context()
        if overwrite or key not in context:
            context[key] = value

    def _get_context(self) -> FeedParserDict:
        if self.insource:
            return self.sourcedata
        if self.inimage and dict.__contains__(self.feeddata, "image"):
            return dict.__getitem__(self.feeddata, "image")
        if self.intextinput:
            return dict.__getitem__(self.feeddata, "textinput")
        if self.inentry:
            return self.entries[-1]
        return self.feeddata

    def _save_author(self, key: str, value: Any, prefix: str = "author") -> None:
        context = self._get_context()
        context.setdefault(prefix + "_detail", FeedParserDict())
        context[prefix + "_detail"][key] = value
        self._sync_author_detail()
        context.setdefault("authors", [FeedParserDict()])
        context["authors"][-1][key] = value

    def _save_contributor(self, key: str, value: Any) -> None:
        context = self._get_context()
        context.setdefault("contributors", [FeedParserDict()])
        context["contributors"][-1][key] = value

    def _sync_author_detail(self, key: str = "author") -> None:
        context = self._get_context()
        detail = context.get("%ss" % key, [FeedParserDict()])[-1]
        if detail:
            name = detail.get("name")
            email = detail.get("email")
            if name and email:
                context[key] = "%s (%s)" % (name, email)
            elif name:
                context[key] = name
            elif email:
                context[key] = email
        else:
            author, email = context.get(key), None
            if not author:
                return
            emailmatch = _AUTHOR_EMAIL.search(author)
            if emailmatch:
                email = emailmatch.group(0)
                author = author.replace(email, "")
                author = author.replace("()", "")
                author = author.replace("<>", "")
                author = author.replace("&lt;&gt;", "")
                author = author.strip()
                if author and (author[0] == "("):
                    author = author[1:]
                if author and (author[-1] == ")"):
                    author = author[:-1]
                author = author.strip()
            if author or email:
                context.setdefault("%s_detail" % key, detail)
            if author:
                detail["name"] = author
            if email:
                detail["email"] = email

    def _add_tag(self, term: Any, scheme: Any, label: Any) -> None:
        context = self._get_context()
        tags = context.setdefault("tags", [])
        if (not term) and (not scheme) and (not label):
            return
        value = FeedParserDict(term=term, scheme=scheme, label=label)
        if value not in tags:
            tags.append(value)

    # namespaces/_base.py

    def _start_rss(self, attrs_d: dict[str, str]) -> None:
        versionmap = {"0.91": "rss091u", "0.92": "rss092", "0.93": "rss093", "0.94": "rss094"}
        if not self.version or not self.version.startswith("rss"):
            attr_version = attrs_d.get("version", "")
            version = versionmap.get(attr_version)
            if version:
                self.version = version
            elif attr_version.startswith("2."):
                self.version = "rss20"
            else:
                self.version = "rss"

    def _start_channel(self, attrs_d: dict[str, str]) -> None:
        self.infeed = 1
        self._cdf_common(attrs_d)

    def _cdf_common(self, attrs_d: dict[str, str]) -> None:
        if "lastmod" in attrs_d or "href" in attrs_d:
            raise _Unsupported("CDF attributes")

    def _start_feed(self, attrs_d: dict[str, str]) -> None:
        self.infeed = 1
        versionmap = {"0.1": "atom01", "0.2": "atom02", "0.3": "atom03"}
        if not self.version:
            version = versionmap.get(attrs_d.get("version", ""))
            self.version = version or "atom"

    def _end_channel(self) -> None:
        self.infeed = 0

    def _start_image(self, attrs_d: dict[str, str]) -> None:
        context = self._get_context()
        if not self.inentry:
            context.setdefault("image", _LazyDict())
        self.inimage = 1
        self.title_depth = -1
        self.push("image", 0)

    def _end_image(self) -> None:
        self.pop("image")
        self.inimage = 0

    def _start_textinput(self, attrs_d: dict[str, str]) -> None:
        context = self._get_context()
        context.setdefault("textinput", _LazyDict())
        self.intextinput = 1
        self.title_depth = -1
        self.push("textinput", 0)

    def _end_textinput(self) -> None:
        self.pop("textinput")
        self.intextinput = 0

    def _start_author(self, attrs_d: dict[str, str]) -> None:
        self.inauthor = 1
        self.push("author", 1)
        context = self._get_context()
        context.setdefault("authors", [])
        context["authors"].append(FeedParserDict())

    def _end_author(self) -> None:
        self.pop("author")
        self.inauthor = 0
        self._sync_author_detail()

    def _start_contributor(self, attrs_d: dict[str, str]) -> None:
        self.incontributor = 1
        context = self._get_context()
        context.setdefault("contributors", [])
        context["contributors"].append(FeedParserDict())
        self.push("contributor", 0)

    def _end_contributor(self) -> None:
        self.pop("contributor")
        self.incontributor = 0

    def _start_name(self, attrs_d: dict[str, str]) -> None:
        self.push("name", 0)

    def _end_name(self) -> None:
        value = self.pop("name")
        if self.inpublisher:
            self._save_author("name", value, "publisher")
        elif self.inauthor:
            self._save_author("name", value)
        elif self.incontributor:
            self._save_contributor("name", value)
        elif self.intextinput:
            context = self._get_context()
            context["name"] = value

    def _start_width(self, attrs_d: dict[str, str]) -> None:
        self.push("width", 0)

    def _end_width(self) -> None:
        value = self.pop("width")
        try:
            value = int(value)
        except ValueError:
            value = 0
        if self.inimage:
            context = self._get_context()
            context["width"] = value

    def _start_height(self, attrs_d: dict[str, str]) -> None:
        self.push("height", 0)

    def _end_height(self) -> None:
        value = self.pop("height")
        try:
            value = int(value)
        except ValueError:
            value = 0
        if self.inimage:
            context = self._get_context()
            context["height"] = value

    def _start_url(self, attrs_d: dict[str, str]) -> None:
        self.push("href", 1)

    def _end_url(self) -> None:
        value = self.pop("href")
        if self.inauthor:
            self._save_author("href", value)
        elif self.incontributor:
            self._save_contributor("href", value)

    def _start_email(self, attrs_d: dict[str, str]) -> None:
        self.push("email", 0)

    def _end_email(self) -> None:
        value = self.pop("email")
        if self.inpublisher:
            self._save_author("email", value, "publisher")
        elif self.inauthor:
            self._save_author("email", value)
        elif self.incontributor:
            self._save_contributor("email", value)

    def _start_subtitle(self, attrs_d: dict[str, str]) -> None:
        self.push_content("subtitle", attrs_d, "text/plain", 1)

    def _end_subtitle(self) -> None:
        self.pop_content("subtitle")

    def _start_rights(self, attrs_d: dict[str, str]) -> None:
        self.push_content("rights", attrs_d, "text/plain", 1)

    def _end_rights(self) -> None:
        self.pop_content("rights")

    def _start_item(self, attrs_d: dict[str, str]) -> None:
        self.entries.append(Entry())
        self.push("item", 0)
        self.inentry = 1
        self.guidislink = 0
        self.title_depth = -1
        if attrs_d.get("rdf:about"):
            raise _Unsupported("rdf:about")
        self._cdf_common(attrs_d)

    def _end_item(self) -> None:
        self.pop("item")
        self.inentry = 0
        self.hasContent = 0

    def _start_language(self, attrs_d: dict[str, str]) -> None:
        self.push("language", 1)

    def _end_language(self) -> None:
        self.lang = self.pop("language")

    def _start_webmaster(self, attrs_d: dict[str, str]) -> None:
        self.push("publisher", 1)

    def _end_webmaster(self) -> None:
        self.pop("publisher")
        self._sync_author_detail("publisher")

    def _start_published(self, attrs_d: dict[str, str]) -> None:
        self.push("published", 1)

    def _end_published(self) -> None:
        value = self.pop("published")
        self._save("published_parsed", _parse_date(value), overwrite=True)

    def _start_updated(self, attrs_d: dict[str, str]) -> None:
        self.push("updated", 1)

    def _end_updated(self) -> None:
        value = self.pop("updated")
        self._save("updated_parsed", _parse_date(value), overwrite=True)

    def _start_created(self, attrs_d: dict[str, str]) -> None:
        self.push("created", 1)

    def _end_created(self) -> None:
        value = self.pop("created")
        self._save("created_parsed", _parse_date(value), overwrite=True)

    def _start_expirationdate(self, attrs_d: dict[str, str]) -> None:
        self.push("expired", 1)

    def _end_expirationdate(self) -> None:
        self._save("expired_parsed", _parse_date(self.pop("expired")), overwrite=True)

    def _start_category(self, attrs_d: dict[str, str]) -> None:
        term = attrs_d.get("term")
        scheme = attrs_d.get("scheme", attrs_d.get("domain"))
        label = attrs_d.get("label")
        self._add_tag(term, scheme, label)
        self.push("category", 1)

    def _end_category(self) -> None:
        value = self.pop("category")
        if not value:
            return
        context = self._get_context()
        tags = context["tags"]
        if value and len(tags) and not tags[-1]["term"]:
            tags[-1]["term"] = value
        else:
            self._add_tag(value, None, None)

    def _start_cloud(self, attrs_d: dict[str, str]) -> None:
        self._get_context()["cloud"] = FeedParserDict(attrs_d)

    def _start_link(self, attrs_d: dict[str, str]) -> None:
        attrs_d.setdefault("rel", "alternate")
        if attrs_d["rel"] == "self":
            attrs_d.setdefault("type", "application/atom+xml")
        else:
            attrs_d.setdefault("type", "text/html")
        context = self._get_context()
        attrs_d = self._enforce_href(attrs_d)
        if "href" in attrs_d:
            attrs_d["href"] = self.resolve_uri(attrs_d["href"])
        expecting_text = self.infeed or self.inentry or self.insource
        context.setdefault("links", [])
        if not (self.inentry and self.inimage):
            context["links"].append(FeedParserDict(attrs_d))
        if "href" in attrs_d:
            if attrs_d.get("rel") == "alternate" and _map_content_type(attrs_d.get("type")) in _HTML_TYPES:
                context["link"] = attrs_d["href"]
        else:
            self.push("link", expecting_text)

    def _end_link(self) -> None:
        self.pop("link")

    def _start_guid(self, attrs_d: dict[str, str]) -> None:
        self.guidislink = attrs_d.get("ispermalink", "true") == "true"
        self.push("id", 1)

    def _end_guid(self) -> None:
        value = self.pop("id")
        self._save("guidislink", self.guidislink and "link" not in self._get_context())
        if self.guidislink:
            self._save("link", value)

    def _start_title(self, attrs_d: dict[str, str]) -> None:
        self.push_content("title", attrs_d, "text/plain", self.infeed or self.inentry or self.insource)

    def _end_title(self) -> None:
        value = self.pop_content("title")
        if not value:
            return
        self.title_depth = self.depth

    def _start_description(self, attrs_d: dict[str, str]) -> None:
        context = self._get_context()
        if "summary" in context and not self.hasContent:
            self._summaryKey = "content"
            self._start_content(attrs_d)
        else:
            self.push_content("description", attrs_d, "text/html", self.infeed or self.inentry or self.insource)

    def _start_abstract(self, attrs_d: dict[str, str]) -> None:
        self.push_content("description", attrs_d, "text/plain", self.infeed or self.inentry or self.insource)

    def _end_description(self) -> None:
        if self._summaryKey == "content":
            self._end_content()
        else:
            self.pop_content("description")
        self._summaryKey = None

    def _start_info(self, attrs_d: dict[str, str]) -> None:
        self.push_content("info", attrs_d, "text/plain", 1)

    def _end_info(self) -> None:
        self.pop_content("info")

    def _start_generator(self, attrs_d: dict[str, str]) -> None:
        if attrs_d:
            attrs_d = self._enforce_href(attrs_d)
            if "href" in attrs_d:
                attrs_d["href"] = self.resolve_uri(attrs_d["href"])
        self._get_context()["generator_detail"] = FeedParserDict(attrs_d)
        self.push("generator", 1)

    def _end_generator(self) -> None:
        value = self.pop("generator")
        context = self._get_context()
        if "generator_detail" in context:
            context["generator_detail"]["name"] = value

    def _start_summary(self, attrs_d: dict[str, str]) -> None:
        context = self._get_context()
        if "summary" in context and not self.hasContent:
            self._summaryKey = "content"
            self._start_content(attrs_d)
        else:
            self._summaryKey = "summary"
            self.push_content(self._summaryKey, attrs_d, "text/plain", 1)

    def _end_summary(self) -> None:
        if self._summaryKey == "content":
            self._end_content()
        else:
            self.pop_content(self._summaryKey or "summary")
        self._summaryKey = None

    def _start_enclosure(self, attrs_d: dict[str, str]) -> None:
        attrs_d = self._enforce_href(attrs_d)
        context = self._get_context()
        attrs_d["rel"] = "enclosure"
        context.setdefault("links", []).append(FeedParserDict(attrs_d))

    def _start_source(self, attrs_d: dict[str, str]) -> None:
        if "url" in attrs_d:
            self.sourcedata["href"] = attrs_d["url"]
        self.push("source", 1)
        self.insource = 1
        self.title_depth = -1

    def _end_source(self) -> None:
        self.insource = 0
        value = self.pop("source")
        if value:
            self.sourcedata["title"] = value
        self._get_context()["source"] = copy.deepcopy(self.sourcedata)
        self.sourcedata.clear()

    def _start_content(self, attrs_d: dict[str, str]) -> None:
        self.hasContent = 1
        self.push_content("content", attrs_d, "text/plain", 1)
        src = attrs_d.get("src")
        if src:
            self.contentparams["src"] = src
        self.push("content", 1)

    def _start_content_encoded(self, attrs_d: dict[str, str]) -> None:
        self.hasContent = 1
        self.push_content("content", attrs_d, "text/html", 1)

    def _end_content(self) -> None:
        copy_to_summary = _map_content_type(self.contentparams.get("type")) in ({"text/plain"} | _HTML_TYPES)
        value = self.pop_content("content")
        if copy_to_summary:
            self._save("summary", value)

    # namespaces/dc.py

    def _start_dc_contributor(self, attrs_d: dict[str, str]) -> None:
        self.incontributor = 1
        context = self._get_context()
        context.setdefault("contributors", [])
        context["contributors"].append(FeedParserDict())
        self.push("name", 0)

    def _end_dc_contributor(self) -> None:
        self._end_name()
        self.incontributor = 0

    # namespaces/mediarss.py

    def _start_media_category(self, attrs_d: dict[str, str]) -> None:
        attrs_d.setdefault("scheme", "http://search.yahoo.com/mrss/category_schema")
        self._start_category(attrs_d)

    def _end_media_keywords(self) -> None:
        for term in self.pop("media_keywords").split(","):
            if term.strip():
                self._add_tag(term.strip(), None, None)

    def _end_media_title(self) -> None:
        title_depth = self.title_depth
        self._end_title()
        self.title_depth = title_depth

    def _start_media_group(self, attrs_d: dict[str, str]) -> None:
        pass

    def _start_media_rating(self, attrs_d: dict[str, str]) -> None:
        context = self._get_context()
        context.setdefault("media_rating", attrs_d)
        self.push("rating", 1)

    def _end_media_rating(self) -> None:
        rating = self.pop("rating")
        if rating is not None and rating.strip():
            context = self._get_context()
            context["media_rating"]["content"] = rating

    def _start_media_credit(self, attrs_d: dict[str, str]) -> None:
        context = self._get_context()
        context.setdefault("media_credit", [])
        context["media_credit"].append(attrs_d)
        self.push("credit", 1)

    def _end_media_credit(self) -> None:
        credit = self.pop("credit")
        if credit is not None and credit.strip():
            context = self._get_context()
            context["media_credit"][-1]["content"] = credit

    def _start_media_restriction(self, attrs_d: dict[str, str]) -> None:
        context = self._get_context()
        context.setdefault("media_restriction", attrs_d)
        self.push("restriction", 1)

    def _end_media_restriction(self) -> None:
        restriction = self.pop("restriction")
        if restriction is not None and restriction.strip():
            context = self._get_context()
            context["media_restriction"]["content"] = [cc.strip().lower() for cc in restriction.split(" ")]

    def _start_media_license(self, attrs_d: dict[str, str]) -> None:
        context = self._get_context()
        context.setdefault("media_license", attrs_d)
        self.push("license", 1)

    def _end_media_license(self) -> None:
        license_ = self.pop("license")
        if license_ is not None and license_.strip():
            context = self._get_context()
            context["media_license"]["content"] = license_

    def _start_media_content(self, attrs_d: dict[str, str]) -> None:
        context = self._get_context()
        context.setdefault("media_content", [])
        context["media_content"].append(attrs_d)

    def _start_media_thumbnail(self, attrs_d: dict[str, str]) -> None:
        context = self._get_context()
        context.setdefault("media_thumbnail", [])
        self.push("url", 1)
        context["media_thumbnail"].append(attrs_d)

    def _end_media_thumbnail(self) -> None:
        url = self.pop("url")
        context = self._get_context()
        if url is not None and url.strip():
            if "url" not in context["media_thumbnail"][-1]:
                context["media_thumbnail"][-1]["url"] = url

    def _start_media_player(self, attrs_d: dict[str, str]) -> None:
        self.push("media_player", 0)
        self._get_context()["media_player"] = FeedParserDict(attrs_d)

    def _end_media_player(self) -> None:
        value = self.pop("media_player")
        context = self._get_context()
        context["media_player"]["content"] = value

    # namespaces/itunes.py

    def _start_itunes_owner(self, attrs_d: dict[str, str]) -> None:
        self.inpublisher = 1
        self.push("publisher", 0)

    def _end_itunes_owner(self) -> None:
        self.pop("publisher")
        self.inpublisher = 0
        self._sync_author_detail("publisher")

    def _end_itunes_keywords(self) -> None:
        for term in self.pop("itunes_keywords").split(","):
            if term.strip():
                self._add_tag(term.strip(), "http://www.itunes.com/", None)

    def _start_itunes_category(self, attrs_d: dict[str, str]) -> None:
        self._add_tag(attrs_d.get("text"), "http://www.itunes.com/", None)
        self.push("category", 1)

    def _start_itunes_image(self, attrs_d: dict[str, str]) -> None:
        self.push("itunes_image", 0)
        if attrs_d.get("href"):
            self._get_context()["image"] = FeedParserDict({"href": attrs_d.get("href")})
        elif attrs_d.get("url"):
            self._get_context()["image"] = FeedParserDict({"href": attrs_d.get("url")})

    def _end_itunes_block(self) -> None:
        value = self.pop("itunes_block", 0)
        self._get_context()["itunes_block"] = (value == "yes" or value == "Yes") and 1 or 0

    def _end_itunes_explicit(self) -> None:
        value = self.pop("itunes_explicit", 0)
        self._get_context()["itunes_explicit"] = (None, False, True)[(value == "yes" and 2) or value == "clean" or 0]


_M = _Machine
_START: dict[str, Callable[[_Machine, dict[str, str]], None]] = {
    "rss": _M._start_rss,
    "channel": _M._start_channel,
    "feed": _M._start_feed,
    "image": _M._start_image,
    "textinput": _M._start_textinput,
    "author": _M._start_author,
    "managingeditor": _M._start_author,
    "contributor": _M._start_contributor,
    "name": _M._start_name,
    "width": _M._start_width,
    "height": _M._start_height,
    "url": _M._start_url,
    "homepage": _M._start_url,
    "uri": _M._start_url,
    "email": _M._start_email,
    "subtitle": _M._start_subtitle,
    "tagline": _M._start_subtitle,
    "rights": _M._start_rights,
    "copyright": _M._start_rights,
    "item": _M._start_item,
    "entry": _M._start_item,
    "language": _M._start_language,
    "webmaster": _M._start_webmaster,
    "published": _M._start_published,
    "issued": _M._start_published,
    "pubdate": _M._start_published,
    "updated": _M._start_updated,
    "modified": _M._start_updated,
    "lastbuilddate": _M._start_updated,
    "created": _M._start_created,
    "expirationdate": _M._start_expirationdate,
    "category": _M._start_category,
    "keywords": _M._start_category,
    "cloud": _M._start_cloud,
    "link": _M._start_link,
    "guid": _M._start_guid,
    "id": _M._start_guid,
    "title": _M._start_title,
    "description": _M._start_description,
    "abstract": _M._start_abstract,
    "info": _M._start_info,
    "feedburner_browserfriendly": _M._start_info,
    "generator": _M._start_generator,
    "summary": _M._start_summary,
    "enclosure": _M._start_enclosure,
    "source": _M._start_source,
    "content": _M._start_content,
    "content_encoded": _M._start_content_encoded,
    "fullitem": _M._start_content_encoded,
    # dc
    "dc_author": _M._start_author,
    "dc_creator": _M._start_author,
    "dc_date": _M._start_updated,
    "dc_description": _M._start_description,
    "dc_language": _M._start_language,
    "dc_publisher": _M._start_webmaster,
    "dc_rights": _M._start_rights,
    "dc_subject": _M._start_category,
    "dc_title": _M._start_title,
    "dcterms_created": _M._start_created,
    "dcterms_issued": _M._start_published,
    "dcterms_modified": _M._start_updated,
    "dc_contributor": _M._start_dc_contributor,
    # media
    "media_category": _M._start_media_category,
    "media_title": _M._start_title,
    "media_group": _M._start_media_group,
    "media_rating": _M._start_media_rating,
    "media_credit": _M._start_media_credit,
    "media_description": _M._start_description,
    "media_restriction": _M._start_media_restriction,
    "media_license": _M._start_media_license,
    "media_content": _M._start_media_content,
    "media_thumbnail": _M._start_media_thumbnail,
    "media_player": _M._start_media_player,
    # itunes
    "itunes_author": _M._start_author,
    "itunes_name": _M._start_name,
    "itunes_email": _M._start_email,
    "itunes_subtitle": _M._start_subtitle,
    "itunes_summary": _M._start_summary,
    "itunes_owner": _M._start_itunes_owner,
    "itunes_category": _M._start_itunes_category,
    "itunes_image": _M._start_itunes_image,
    "itunes_link": _M._start_itunes_image,
}
_END: dict[str, Callable[[_Machine], None]] = {
    "channel": _M._end_channel,
    "feed": _M._end_channel,
    "image": _M._end_image,
    "textinput": _M._end_textinput,
    "author": _M._end_author,
    "managingeditor": _M._end_author,
    "contributor": _M._end_contributor,
    "name": _M._end_name,
    "width": _M._end_width,
    "height": _M._end_height,
    "url": _M._end_url,
    "homepage": _M._end_url,
    "uri": _M._end_url,
    "email": _M._end_email,
    "subtitle": _M._end_subtitle,
    "tagline": _M._end_subtitle,
    "rights": _M._end_rights,
    "copyright": _M._end_rights,
    "item": _M._end_item,
    "entry": _M._end_item,
    "language": _M._end_language,
    "webmaster": _M._end_webmaster,
    "published": _M._end_published,
    "issued": _M._end_published,
    "pubdate": _M._end_published,
    "updated": _M._end_updated,
    "modified": _M._end_updated,
    "lastbuilddate": _M._end_updated,
    "created": _M._end_created,
    "expirationdate": _M._end_expirationdate,
    "category": _M._end_category,
    "keywords": _M._end_category,
    "link": _M._end_link,
    "guid": _M._end_guid,
    "id": _M._end_guid,
    "title": _M._end_title,
    "description": _M._end_description,
    "abstract": _M._end_description,
    "info": _M._end_info,
    "feedburner_browserfriendly": _M._end_info,
    "generator": _M._end_generator,
    "summary": _M._end_summary,
    "source": _M._end_source,
    "content": _M._end_content,
    "content_encoded": _M._end_content,
    "fullitem": _M._end_content,
    # dc
    "dc_author": _M._end_author,
    "dc_creator": _M._end_author,
    "dc_date": _M._end_updated,
    "dc_description": _M._end_description,
    "dc_language": _M._end_language,
    "dc_publisher": _M._end_webmaster,
    "dc_rights": _M._end_rights,
    "dc_subject": _M._end_category,
    "dc_title": _M._end_title,
    "dcterms_created": _M._end_created,
    "dcterms_issued": _M._end_published,
    "dcterms_modified": _M._end_updated,
    "dc_contributor": _M._end_dc_contributor,
    # media
    "media_category": _M._end_category,
    "media_keywords": _M._end_media_keywords,
    "media_title": _M._end_media_title,
    "media_rating": _M._end_media_rating,
    "media_credit": _M._end_media_credit,
    "media_description": _M._end_description,
    "media_restriction": _M._end_media_restriction,
    "media_license": _M._end_media_license,
    "media_thumbnail": _M._end_media_thumbnail,
    "media_player": _M._end_media_player,
    # itunes
    "itunes_author": _M._end_author,
    "itunes_category": _M._end_category,
    "itunes_name": _M._end_name,
    "itunes_email": _M._end_email,
    "itunes_subtitle": _M._end_subtitle,
    "itunes_summary": _M._end_summary,
    "itunes_owner": _M._end_itunes_owner,
    "itunes_keywords": _M._end_itunes_keywords,
    "itunes_block": _M._end_itunes_block,
    "itunes_explicit": _M._end_itunes_explicit,
}
for _name in ("media_keywords", "itunes_keywords", "itunes_block", "itunes_explicit"):
    assert _name not in _START
_AUTHORITATIVE_GENERIC = frozenset({
    "published_parsed", "updated_parsed", "created_parsed", "summary_detail", "title_detail",
    "links", "guidislink", "tags", "authors", "author_detail", "content_detail",
})

if feedparser is not None and not (set(_START) <= _FEEDPARSER_START and set(_END) <= _FEEDPARSER_END):
    # pragma: no cover
    if not TYPE_CHECKING:
        feedparser = None
