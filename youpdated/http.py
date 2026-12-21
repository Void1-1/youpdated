"""HTTP path for the tool.

All outbound go through :class:`Client`
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import random
import re
import socket
import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any, Callable, Generator, Iterable, Protocol, Sequence, TypeVar, cast
from urllib.parse import urlsplit

import httpcore
import httpx

from . import __version__
from .config import PrivacyConfig
from .errors import YoupdatedError
from .state import State

# failures before the request leaves
UNSENT_ERRORS: tuple[type[Exception], ...] = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.PoolTimeout,
    httpx.ProxyError,
)
NETWORK_ERRORS: tuple[type[Exception], ...]
try:  # ships with httpx[socks]; guard anyway so an HTTP-proxy-only install still imports
    from socksio.exceptions import SOCKSError

    NETWORK_ERRORS = (httpx.HTTPError, SOCKSError)
    UNSENT_ERRORS += (SOCKSError,)
except ImportError:  # pragma: no cover
    NETWORK_ERRORS = (httpx.HTTPError,)

# ``(url, etag, last_modified)`` from a 200, see :meth:`Client.deferred_validators`
Validator = tuple[str, str | None, str | None]

# Small pool of current desktop UAs. Rotating inside a plausible set
# it blends in better, but can be changed here
USER_AGENTS: tuple[str, ...] = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:160.0) Gecko/20100101 Firefox/160.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/27.2 Safari/605.1.15",
)

# `user_agent: youpdated`: states the tool, version, and where to get info
YOUPDATED_USER_AGENT = f"Youpdated/{__version__} (+https://github.com/Void1-1/youpdated)"

# A host's own product token, before Youpdated's: RFC 9110 `product` (`token ["/" token]`), then more products or `(comments)`
_TOKEN = r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
_PRODUCT = rf"{_TOKEN}(?:/{_TOKEN})?"
_COMMENT = r"\([\x20-\x27\x2a-\x5b\x5d-\x7e]*\)"
_PRODUCT_RE = re.compile(rf"{_PRODUCT}(?: (?:{_PRODUCT}|{_COMMENT}))*")

# RFC 6455: the server proves it read the handshake by hashing the key with this
WEBSOCKET_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_WEBSOCKET_MESSAGE = 32 * 1024 * 1024
_STREAM_ERRORS: tuple[type[Exception], ...] = (httpcore.NetworkError, httpcore.TimeoutException, OSError)

# Where :meth:`Client.note` goes when no ``logger`` is given
_LOG = logging.getLogger("youpdated")


def check_product(product: str) -> str:
    """``product`` if it's a valid User-Agent product token, else :class:`ValueError`"""
    if not isinstance(product, str) or not _PRODUCT_RE.fullmatch(product):
        raise ValueError(
            f"product {product!r} is not a User-Agent product token; expected a name and optional version with no spaces, like `MyApp/1.2`, then optionally more of those or a `(comment)` in plain ASCII"
        )
    return product

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
# Statuses whose ``Retry-After`` header is honored (RFC 6585 §4, RFC 9110 §10.2.3).
RETRY_AFTER_STATUSES = frozenset({429, 503})
# A POST is retried only when the server says it did nothing; a 500, 502, or 504 may come
# after the webhook was delivered
POST_RETRY_STATUSES = RETRY_AFTER_STATUSES
# An unexpected refusal (not a ``soft_statuses``) is usually a host-wide block
BLOCKED_STATUSES = frozenset({403})

# httpx's default
MAX_REDIRECTS = 20
# Headers a caller may pass that carry nothing secret, so a redirect to another host keeps them
_PORTABLE_HEADERS = frozenset({"user-agent", "accept", "accept-language"})


def _same_origin(a: httpx.URL, b: httpx.URL) -> bool:
    """same scheme, host, and port, or the same host from http to https"""
    if a.host != b.host:
        return False
    if a.scheme == b.scheme:
        return a.port == b.port
    return (a.scheme, b.scheme) == ("http", "https") and a.port in (None, 80) and b.port in (None, 443)


def retry_after_seconds(value: str | None, now: datetime | None = None) -> float | None:
    """Seconds a ``Retry-After`` header asks for, or ``None`` if absent or unreadable.

    Takes both forms the header allows: delta-seconds (``120``) and an HTTP-date
    """
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:  # HTTP-dates are GMT
        when = when.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return max(0.0, (when - now).total_seconds())


def redact_url(url: str) -> str:
    """``scheme://host/…``: tell endpoints apart without leaking secret paths"""
    parts = urlsplit(url)
    tail = "/…" if parts.path.strip("/") or parts.query else ""
    return f"{parts.scheme}://{parts.netloc.rpartition('@')[2]}{tail}"


class FetchError(YoupdatedError):
    """Network or unexpected-status failure for one URL."""


class Stopped(FetchError):
    """The client was stopped before this request went out. Nothing was sent"""


class ProxyUnavailable(FetchError):
    """The configured proxy could not be reached. Raised before any source runs.

    A :class:`FetchError`, so a host catching failed fetches also catches a proxy that's down
    """


# Where a proxy listens when the URL omits the port.
_DEFAULT_PROXY_PORTS = {"socks5": 1080, "socks4": 1080, "http": 8080, "https": 8080}


def probe_proxy(proxy: str, timeout: float = 5.0) -> None:
    """Open and drop a TCP connection to the proxy, or raise :class:`ProxyUnavailable`."""
    parts = urlsplit(proxy)
    host = parts.hostname
    if not host:
        raise ProxyUnavailable(f"`settings.privacy.proxy` has no host: {proxy}")
    try:
        port = parts.port
    except ValueError as exc:  # out-of-range port in the URL
        raise ProxyUnavailable(f"`settings.privacy.proxy` has an invalid port: {proxy}") from exc
    port = port or _DEFAULT_PROXY_PORTS.get(parts.scheme.lower())
    if port is None:
        raise ProxyUnavailable(
            f"`settings.privacy.proxy` needs an explicit port for scheme `{parts.scheme}`: {proxy}"
        )

    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError as exc:
        raise ProxyUnavailable(
            f"cannot reach the proxy at {host}:{port}: {exc}.\n"
            "Start the proxy or remove `settings.privacy.proxy`."
        ) from exc


# Without a proxy, a connection that hasn't opened in this long stops
CONNECT_TIMEOUT = 8.0
# once it has timed out, it's tried only this many more times
CONNECT_TIMEOUT_RETRIES = 1

# Gaps between the starts of requests to one host in fast mode, instead of `privacy.jitter`
FAST_JITTER: tuple[float, float] = (0.0, 0.04)
FAST_WINDOW_START = 4
FAST_WINDOW_MAX = 8
FAST_GROW_AFTER = 4
FAST_SHARED_WINDOW_MAX = 2
FAST_RATE_FLOOR = 0.5
FAST_RATE_STEP = 0.1
FAST_RATE_SPAN = 4.0
FAST_BACKOFF_EVERY = 1.0
# Fast mode's cap on requests in flight across hosts, unless `privacy.concurrency` is higher, or set below its default
FAST_CONCURRENCY = 64
FAST_BURST = 0.1

# Slow mode, for bad connections and sites with strict rate limits
SLOW_JITTER: tuple[float, float] = (3.0, 10.0)
SLOW_CONCURRENCY = 1
SLOW_TIMEOUT = 60.0
SLOW_EXTRA_RETRIES = 2
SLOW_RETRY_BACKOFF = 5.0
# A site asking to wait longer than this still fails the request
SLOW_RETRY_AFTER_MAX = 300.0

# (Some) platforms that give each user a subdomain, paced as one host
SHARED_HOST_SUFFIXES: frozenset[str] = frozenset({
    "itch.io",
    "github.io",
    "gitlab.io",
    "codeberg.page",
    "substack.com",
    "blogspot.com",
    "wordpress.com",
    "tumblr.com",
    "medium.com",
    "bandcamp.com",
    "neocities.org",
})

# Public suffixes two labels long
_TWO_LABEL_SUFFIXES: frozenset[str] = frozenset({
    "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "ltd.uk", "plc.uk",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "co.nz", "org.nz", "co.jp", "ne.jp", "or.jp", "ac.jp", "co.kr", "or.kr",
    "co.in", "org.in", "co.za", "co.il", "com.br", "com.cn", "com.tw", "com.hk",
    "com.mx", "com.ar", "com.tr", "com.sg", "com.my", "com.pl", "com.ua",
})


def _hostname(netloc: str) -> str:
    """``netloc`` without login, port, or trailing dot, lowercased"""
    host = netloc.rpartition("@")[2].lower()
    if host.startswith("["):  # IPv6 literal
        return host.partition("]")[0] + "]"
    return host.partition(":")[0].rstrip(".")


def site_of(netloc: str) -> str:
    """The site a host belongs to"""
    host = _hostname(netloc)
    if host.startswith("[") or host.replace(".", "").isdigit():
        return host
    labels = host.split(".")
    keep = 3 if ".".join(labels[-2:]) in _TWO_LABEL_SUFFIXES else 2
    return ".".join(labels[-keep:])


def pace_key(netloc: str, *, by_site: bool = True) -> str:
    """What requests to ``netloc`` are paced as"""
    if by_site:
        return site_of(netloc)
    host = _hostname(netloc)
    labels = host.split(".")
    for i in range(1, len(labels) - 1):
        suffix = ".".join(labels[i:])
        if suffix in SHARED_HOST_SUFFIXES:
            return suffix
    return host


def max_in_flight(privacy: PrivacyConfig) -> int:
    """Most requests in flight at once: `privacy.concurrency`, at least FAST_CONCURRENCY in fast mode, SLOW_CONCURRENCY in slow mode

    Under the default (4) was lowered on purpose, so fast mode follows it.
    """
    concurrency = max(1, privacy.concurrency)
    if privacy.slow_mode:
        return min(concurrency, SLOW_CONCURRENCY)
    if not privacy.fast_mode or concurrency < PrivacyConfig.concurrency:
        return concurrency
    return max(concurrency, FAST_CONCURRENCY)


def request_gap(privacy: PrivacyConfig) -> tuple[float, float]:
    """Shortest and longest random gap between requests: `privacy.jitter`, FAST_JITTER in fast mode, or at least SLOW_JITTER in slow mode"""
    if privacy.slow_mode:
        low, high = privacy.jitter
        return max(low, SLOW_JITTER[0]), max(high, SLOW_JITTER[1])
    return FAST_JITTER if privacy.fast_mode else privacy.jitter


def request_timeout(privacy: PrivacyConfig) -> float:
    """Seconds a request waits for an answer: `privacy.timeout`, or at least SLOW_TIMEOUT in slow mode"""
    return max(privacy.timeout, SLOW_TIMEOUT) if privacy.slow_mode else privacy.timeout


class _Host:
    """Pacing state of a host, see :meth:`Client._turn`"""

    __slots__ = (
        "cond", "next_at", "busy", "holds", "active", "window", "window_max", "clean", "rate", "starts", "backed_at",
    )

    def __init__(self, window_max: int = FAST_WINDOW_MAX) -> None:
        self.cond = threading.Condition(threading.Lock())
        self.next_at = 0.0
        # a thread has the next turn and is waiting out the gap
        self.busy = False
        self.holds: dict[str, float] = {}
        # Fast mode only:
        # requests in flight, how many can be in flight, clean answers since last window change, cap on requests/sec after a backoff, latest requests start, host last back off
        self.active = 0
        self.window_max = window_max
        self.window = min(FAST_WINDOW_START, window_max)
        self.clean = 0
        self.rate: float | None = None
        self.starts: deque[float] = deque(maxlen=FAST_WINDOW_MAX * 16)
        self.backed_at = -FAST_BACKOFF_EVERY

    def answered(self) -> None:
        """Clean answers: raise the rate cap a step, and open the window every few"""
        with self.cond:
            if self.rate is not None:
                self.rate += FAST_RATE_STEP
                if self.rate * FAST_JITTER[1] >= 1:
                    self.rate = None
            self.clean += 1
            if self.clean >= FAST_GROW_AFTER:
                self.clean = 0
                if self.window < self.window_max:
                    self.window += 1
                    self.cond.notify_all()

    def back_off(self) -> None:
        """Push back by the host: halve the window, and the requests/second it gets"""
        now = time.monotonic()
        with self.cond:
            if now - self.backed_at < FAST_BACKOFF_EVERY:
                return
            self.backed_at = now
            self.clean = 0
            self.window = max(1, self.window // 2)
            recent = [started for started in self.starts if now - started < FAST_RATE_SPAN]
            # Requests a second, over the time they were sent in (at least a second)
            sent = max(1.0, len(recent) / max(1.0, now - recent[0])) if recent else 1.0
            self.rate = max(FAST_RATE_FLOOR, min(self.rate or sent, sent) / 2)


@dataclass
class Fetched:
    url: str
    status: int
    content: bytes
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        import json

        return json.loads(self.content)


class WebSocket:
    """A WebSocket :meth:`Client.websocket` opened"""

    def __init__(
        self,
        url: str,
        stream: Any,
        response: httpx.Response,
        timeout: float,
        pace: Callable[[], None],
        closed: Callable[["WebSocket"], None],
    ) -> None:
        self.url = url
        self._stream = stream
        self._response = response
        self._timeout = timeout
        self._pace = pace
        self._closed = closed
        self._buffer = b""
        self._open = True

    def send(self, data: bytes, *, paced: bool = True) -> None:
        """Send ``data`` as a binary message. Paced like a request to the host unless ``paced`` is false"""
        if paced:
            self._pace()
        self._frame(0x2, data)

    def recv(self) -> bytes:
        """The next whole message; answers pings on the way"""
        message = b""
        while True:
            first, second = self._read(2)
            size = second & 0x7F
            if size == 126:
                size = int.from_bytes(self._read(2), "big")
            elif size == 127:
                size = int.from_bytes(self._read(8), "big")
            if second & 0x80:
                raise FetchError(f"{self.url}: the server sent a masked frame")
            if len(message) + size > MAX_WEBSOCKET_MESSAGE:
                raise FetchError(f"{self.url}: a message over {MAX_WEBSOCKET_MESSAGE} bytes")
            payload = self._read(size)
            opcode = first & 0x0F
            if opcode == 0x9:
                self._frame(0xA, payload)
            elif opcode == 0x8:
                self.close()
                code = int.from_bytes(payload[:2], "big") if len(payload) >= 2 else None
                raise FetchError(f"{self.url}: the server closed the connection ({code})")
            elif opcode in (0x0, 0x1, 0x2):
                message += payload
                if first & 0x80:
                    return message

    def close(self) -> None:
        if not self._open:
            return
        self._open = False
        try:
            self._frame(0x8, (1000).to_bytes(2, "big"))
        except FetchError:
            pass
        for close in (self._stream.close, self._response.close):
            try:
                close()
            except Exception:
                pass
        self._closed(self)

    def _frame(self, opcode: int, payload: bytes) -> None:
        if not self._open and opcode != 0x8:
            raise FetchError(f"{self.url}: the connection is closed")
        size = len(payload)
        if size < 126:
            head = bytes([0x80 | opcode, 0x80 | size])
        elif size < 1 << 16:
            head = bytes([0x80 | opcode, 0x80 | 126]) + size.to_bytes(2, "big")
        else:
            head = bytes([0x80 | opcode, 0x80 | 127]) + size.to_bytes(8, "big")
        # A client masks every frame (RFC 6455 5.3)
        mask = os.urandom(4)
        masked = (int.from_bytes(payload, "big") ^ int.from_bytes((mask * (size // 4 + 1))[:size], "big"))
        try:
            self._stream.write(head + mask + masked.to_bytes(size, "big"), timeout=self._timeout)
        except _STREAM_ERRORS as exc:
            raise FetchError(f"{self.url}: {type(exc).__name__}: {exc}") from exc

    def _read(self, size: int) -> bytes:
        while len(self._buffer) < size:
            try:
                chunk = self._stream.read(65536, timeout=self._timeout)
            except _STREAM_ERRORS as exc:
                raise FetchError(f"{self.url}: {type(exc).__name__}: {exc}") from exc
            if not chunk:
                self.close()
                raise FetchError(f"{self.url}: the server closed the connection")
            self._buffer += chunk
        data, self._buffer = self._buffer[:size], self._buffer[size:]
        return data


class Closeable(Protocol):
    def close(self) -> None: ...


_Shared = TypeVar("_Shared", bound=Closeable)


class Client:
    """Paced, proxied, no cookie HTTP client with conditional-GET support."""

    def __init__(
        self,
        privacy: PrivacyConfig | None = None,
        state: State | None = None,
        *,
        test: bool = False,
        verbose: bool = False,
        use_conditional: bool = True,
        transport: httpx.BaseTransport | None = None,
        logger=None,
        product: str | None = None,
        proxy_probed: bool = False,
    ):
        """``privacy`` defaults to :class:`PrivacyConfig`'s, which names Youpdated in the User-Agent; CLI and engine pass the config's, `rotate` by default.
        ``product`` is the host's token, sent before Youpdated's with `user_agent: youpdated`.
        ``proxy_probed``: the caller has just probed the proxy, so the next :meth:`check_proxy` doesn't again"""
        self.privacy = privacy or PrivacyConfig()
        self.product = None if product is None else check_product(product)
        self.state = state
        self.test = test
        self.verbose = verbose
        # Conditional GETs save requests, but a 304 doesn't return items
        self.use_conditional = use_conditional
        # See `unreachable`
        self._answered = False
        self._unsent = False
        # False: a request that couldn't connect isn't tried again
        self.retry_unsent = True
        # Seconds multiplied by the attempt number between retries. Tests set
        # this to 0 so a retry path costs no time.
        slow = self.privacy.slow_mode
        self.retry_backoff = SLOW_RETRY_BACKOFF if slow else 1.5
        # Longest ``Retry-After`` the client will wait
        self.retry_after_max = SLOW_RETRY_AFTER_MAX if slow else 60.0
        self._log = logger
        self._proxy_probed = proxy_probed
        self.requested_urls: list[str] = []

        self._hosts: dict[str, _Host] = {}
        # With `user_agent: rotate`, the one each site is sent: a browser keeps its own
        self._agents: dict[str, str] = {}
        self._registry_lock = threading.Lock()
        # See max_in_flight
        self._in_flight = threading.BoundedSemaphore(self.max_in_flight())

        # One upstream document can back several targets: every Brave channel lives
        # in one releases feed, every Firefox channel in one JSON. Bodies fetched
        # during this run are reused so those targets neither re-download the
        # document nor lose it to a validator this same run stored.
        self._run_bodies: dict[tuple[str, tuple[tuple[str, str], ...]], Fetched] = {}
        self._bodies_lock = threading.Lock()
        # Only reuse bodies inside :meth:`run_scope`. A client used directly,
        # outside a run, keeps the plain one-GET-per-call contract.
        self._run_active = False
        # Scopes open, so a nested one (a source calling `newer()` inside `run()`) doesn't end the outer
        self._run_depth = 0
        # GETs in progress, by the same key
        self._flights: dict[tuple[str, tuple[tuple[str, str], ...]], threading.Event] = {}
        # Hosts that gave up on this run (unreachable, rate limited), by pace key
        self._down: dict[str, str] = {}
        # Per worker thread: send no validators, see :meth:`unconditional`
        self._local = threading.local()
        # Set by :meth:`stop`; waits for a turn wake on it
        self._stopped = threading.Event()
        # Open WebSockets, closed by stop() and close()
        self._sockets: set[WebSocket] = set()
        # See shared()
        self._shared: dict[str, Closeable] = {}

        self._client = httpx.Client(
            proxy=self.privacy.proxy,
            timeout=self._timeout(),
            # Followed by hand in _send, so headers can be dropped on the way off-host
            follow_redirects=False,
            limits=httpx.Limits(
                max_connections=max(100, self.max_in_flight()),
                # 20 is httpx's default
                max_keepalive_connections=max(20, self.max_in_flight()) if self.privacy.fast_mode else 20,
            ),
            transport=transport,
            headers={"Accept-Language": "en-US,en;q=0.9"},
            cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
        )

    # lifecycle

    def close(self) -> None:
        self._close_shared()
        self._close_sockets()
        self._client.close()

    def _close_sockets(self) -> None:
        with self._registry_lock:
            sockets = list(self._sockets)
        for opened in sockets:
            opened.close()

    def _close_shared(self) -> None:
        with self._bodies_lock:
            shared = list(self._shared.values())
            self._shared.clear()
        for value in shared:
            try:
                value.close()
            except Exception as exc:
                self.note(f"closing a shared connection: {type(exc).__name__}: {exc}")

    def stop(self) -> None:
        """Send no more requests. Requests waiting for their turn raise :class:`Stopped`.

        A request already prepped and started cannot be stopped. Its thread finishes it, or times out
        """
        self._stopped.set()
        with self._registry_lock:
            hosts = list(self._hosts.values())
        for state in hosts:
            with state.cond:
                state.cond.notify_all()
        self._close_sockets()

    @property
    def stopped(self) -> bool:
        return self._stopped.is_set()

    def _check_stopped(self) -> None:
        if self._stopped.is_set():
            raise Stopped("not sent, the run was stopped")

    def _sleep(self, seconds: float) -> None:
        """Wait for a turn, waking on :meth:`stop`"""
        self._stopped.wait(seconds)
        self._check_stopped()

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def max_in_flight(self) -> int:
        """See :func:`max_in_flight`"""
        return max_in_flight(self.privacy)

    def describe(self) -> str:
        proxy = self.privacy.proxy or "none (direct)"
        ua = "rotating" if self.privacy.user_agent == "rotate" else self.privacy.user_agent
        return (
            f"proxy={proxy} user_agent={ua} "
            f"jitter={self._jitter()[0]}-{self._jitter()[1]}s "
            f"concurrency={self.max_in_flight()} timeout={request_timeout(self.privacy)}s"
        ) + (" fast_mode=on" if self.privacy.fast_mode else "") + (" slow_mode=on" if self.privacy.slow_mode else "")

    def check_proxy(self) -> None:
        """:class:`ProxyUnavailable` if the configured proxy can't be reached, before anything is fetched"""
        if self._proxy_probed:
            # Only the check right after the caller's own probe; a later run asks again
            self._proxy_probed = False
            return
        if self.privacy.proxy and not self.test:
            probe_proxy(self.privacy.proxy, timeout=request_timeout(self.privacy))

    @contextmanager
    def run_scope(self) -> "Generator[Client, None, None]":
        """Reuse each fetched document for the duration of one run.

        Bodies are dropped again when the last open scope exits, so a client reused for a later run never serves stale data.
        Scopes that overlap share a run: a nested scope joins the outer one instead of clearing
        """
        with self._bodies_lock:
            if self._run_depth == 0:
                self._run_bodies.clear()
                self._down.clear()
                self._run_active = True
            self._run_depth += 1
        try:
            yield self
        finally:
            with self._bodies_lock:
                self._run_depth -= 1
                ended = self._run_depth == 0
                if ended:
                    self._run_bodies.clear()
                    self._down.clear()
                    self._run_active = False
            if ended:
                self._close_shared()

    @contextmanager
    def shared(self, key: str, make: Callable[[], _Shared]) -> "Generator[_Shared, None, None]":
        with self._bodies_lock:
            made = self._shared.get(key) if self._run_active else None
            if self._run_active and made is None:
                made = self._shared[key] = make()
        if made is not None:
            yield cast(_Shared, made)
            return
        once = make()
        try:
            yield once
        finally:
            once.close()

    @contextmanager
    def unconditional(self) -> "Generator[Client, None, None]":
        """Send no stored validators from this thread, so every GET returns a body"""
        previous = getattr(self._local, "unconditional", False)
        self._local.unconditional = True
        try:
            yield self
        finally:
            self._local.unconditional = previous

    @contextmanager
    def deferred_validators(self) -> "Generator[list[Validator], None, None]":
        """Collect validators this thread receives instead of storing"""
        previous = getattr(self._local, "pending", None)
        pending: list[Validator] = []
        self._local.pending = pending
        try:
            yield pending
        finally:
            self._local.pending = previous

    @contextmanager
    def tracked_urls(self) -> "Generator[list[str], None, None]":
        """collect conditional URLs this thread asks for"""
        previous = getattr(self._local, "urls", None)
        urls: list[str] = []
        self._local.urls = urls
        try:
            yield urls
        finally:
            self._local.urls = previous

    # internals

    def _user_agent(self, host: str) -> str:
        if self.privacy.user_agent == "youpdated":
            if self.product:
                return f"{self.product} {YOUPDATED_USER_AGENT}"
            return YOUPDATED_USER_AGENT
        if self.privacy.user_agent != "rotate":
            return self.privacy.user_agent
        with self._registry_lock:
            return self._agents.setdefault(self._key(host), random.choice(USER_AGENTS))

    def _key(self, host: str) -> str:
        """The site lane ``host`` is paced in"""
        return pace_key(host, by_site=not self.privacy.fast_mode)

    @staticmethod
    def _held_key(host: str) -> str:
        """What a 429, backoff, or give-up applies to"""
        return pace_key(host, by_site=False)

    def _host(self, host: str) -> _Host:
        host = self._key(host)
        with self._registry_lock:
            state = self._hosts.get(host)
            if state is None:
                shared = self.privacy.fast_mode and host in SHARED_HOST_SUFFIXES
                state = self._hosts[host] = _Host(FAST_SHARED_WINDOW_MAX if shared else FAST_WINDOW_MAX)
            return state

    def _jitter(self) -> tuple[float, float]:
        return request_gap(self.privacy)

    def _gap(self, state: _Host | None = None) -> float:
        low, high = self._jitter()
        gap = random.uniform(low, high)
        if state is not None and state.rate is not None and self.privacy.fast_mode:
            gap = max(gap, 1.0 / state.rate)
        return gap

    def _give_up_on(self, host: str, why: str) -> None:
        """Fail this run's other requests to ``host`` without sending"""
        with self._bodies_lock:
            if self._run_active:
                self._down.setdefault(self._held_key(host), why)

    def _check_up(self, host: str, url: str) -> None:
        with self._bodies_lock:
            why = self._down.get(self._held_key(host)) if self._run_active else None
        if why is not None:
            raise FetchError(f"{url}: not sent, {self._held_key(host)} {why} earlier this run")

    @contextmanager
    def _turn(self, host: str) -> "Generator[None, None, None]":
        """Hold a request slot for one send to ``host``"""
        state = self._host(host)
        held_key = self._held_key(host)
        # Fast mode: the host's window of requests in flight
        windowed = self.privacy.fast_mode
        queued = acquired = counted = False
        try:
            while True:
                self._check_stopped()
                with state.cond:
                    held = state.holds.get(held_key, 0.0)
                wait = held - time.monotonic()
                if wait > 0:
                    self._sleep(wait)
                with state.cond:
                    while state.busy and not self._stopped.is_set():
                        state.cond.wait()
                    self._check_stopped()
                    state.busy = queued = True
                    slot = state.next_at
                wait = slot - time.monotonic()
                if wait > 0:
                    self._sleep(wait)
                if windowed:
                    with state.cond:
                        while state.active >= state.window and not self._stopped.is_set():
                            state.cond.wait()
                        self._check_stopped()
                        state.active += 1
                        counted = True
                while not (acquired := self._in_flight.acquire(timeout=0.25)):
                    self._check_stopped()
                self._check_stopped()
                # Shown before the next gap is measured from now, so it can't eat into it
                announce = getattr(self._local, "announce", None)
                if announce is not None:
                    self._local.announce = None
                    announce()
                with state.cond:
                    state.busy = queued = False
                    state.cond.notify_all()
                    # Unless a 429 pushed this host or the site out while this thread waited
                    if state.next_at == slot and state.holds.get(held_key, 0.0) == held:
                        # A slot in the past means the site has been idle for a gap
                        now = time.monotonic()
                        if windowed:
                            state.starts.append(now)
                            # No banking gaps under a rate cap
                            if state.rate is None:
                                now -= FAST_BURST
                        state.next_at = max(slot, now) + self._gap(state)
                        break
                    if counted:
                        state.active -= 1
                        counted = False
                acquired = False
                self._in_flight.release()
            yield
        finally:
            if acquired:
                self._in_flight.release()
            if queued or counted:
                with state.cond:
                    if queued:
                        state.busy = False
                    if counted:
                        state.active -= 1
                    state.cond.notify_all()

    def _pace(self, host: str) -> None:
        """Wait for ``host``'s next turn, without sending anything in it"""
        with self._turn(host):
            pass

    def _hold_host(self, host: str, seconds: float) -> None:
        """Push the host's next request ``seconds`` out, plus the usual gap"""
        state = self._host(host)
        key = self._held_key(host)
        with state.cond:
            until = time.monotonic() + seconds + self._gap(state)
            state.holds[key] = max(state.holds.get(key, 0.0), until)
            state.cond.notify_all()

    def _fast_answer(self, host: str, status: int | None) -> None:
        """Fast mode: expand the host's window on valid answers, back off on push back"""
        if not self.privacy.fast_mode:
            return
        state = self._host(host)
        if status is None or status in RETRY_STATUSES or status in BLOCKED_STATUSES or status >= 500:
            state.back_off()
        else:
            state.answered()

    @contextmanager
    def first_request(self, callback) -> "Generator[None, None, None]":
        """Call ``callback`` when this thread's next request is about to be sent"""
        previous = getattr(self._local, "announce", None)
        self._local.announce = callback
        try:
            yield
        finally:
            self._local.announce = previous

    def _cached_body(
        self, key: tuple[str, tuple[tuple[str, str], ...]]
    ) -> "Fetched | None":
        """The 200 body already fetched for this key during this run, if any."""
        with self._bodies_lock:
            return self._run_bodies.get(key) if self._run_active else None

    def _timeout(self) -> httpx.Timeout:
        timeout = request_timeout(self.privacy)
        # A slow connection can take longer than CONNECT_TIMEOUT to open
        if self.privacy.proxy or self.privacy.slow_mode:
            return httpx.Timeout(timeout)
        return httpx.Timeout(timeout, connect=min(timeout, CONNECT_TIMEOUT))

    def _retries_after(self, exc: Exception, retries: int) -> int:
        """How many tries ``exc`` leaves of ``retries``"""
        if not self.retry_unsent and isinstance(exc, UNSENT_ERRORS):
            return 0
        if isinstance(exc, httpx.ConnectTimeout) and not self.privacy.proxy and not self.privacy.slow_mode:
            return min(retries, CONNECT_TIMEOUT_RETRIES)
        return retries

    @property
    def unreachable(self) -> bool:
        """Nothing this client asked could be connected to: offline, or something is blocking connections"""
        return self._unsent and not self._answered

    def note(self, message: str) -> None:
        if self._log is None:
            # No CLI listening
            _LOG.debug(message)
        elif self.verbose:
            self._log(message)

    # request method

    def get(
        self,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        conditional: bool = False,
        soft_statuses: Sequence[int] | Iterable[int] = (),
        retries: int = 2,
        follow_redirects: bool = True,
    ) -> Fetched | None:
        """GET ``url``.

        Returns ``None`` when the server answers 304 Not Modified, or with ``test``. 
        Statuses listed in ``soft_statuses`` come back as a :class:`Fetched` for interpretation
        (itch.io answers 404 for a game that simply has no devlog). Without ``follow_redirects``
        a redirect is a status like any other, so list it there to read its ``location``
        """
        self.requested_urls.append(url)
        tracked = getattr(self._local, "urls", None)
        if conditional and tracked is not None:
            tracked.append(url)
        if self.test:
            self.note(f"[test] GET {url}")
            return None

        if self.privacy.slow_mode and retries:
            retries += SLOW_EXTRA_RETRIES
        soft = frozenset(soft_statuses)
        conditional = conditional and self.use_conditional
        cache_key = (url, tuple(sorted((headers or {}).items())))
        cached = self._cached_body(cache_key)
        if cached is not None:
            self.note(f"GET {url} -> reusing the copy already fetched this run")
            return cached

        with self._bodies_lock:
            # The first one may have landed since the check above
            cached = self._run_bodies.get(cache_key) if self._run_active else None
            flight = self._flights.get(cache_key) if self._run_active else None
            leader = cached is None and flight is None and self._run_active
            if leader:
                flight = self._flights[cache_key] = threading.Event()
        if cached is not None:
            self.note(f"GET {url} -> reusing the copy already fetched this run")
            return cached
        if flight is not None and not leader:
            flight.wait()
            cached = self._cached_body(cache_key)
            if cached is not None:
                self.note(f"GET {url} -> reusing the copy already fetched this run")
                return cached
            # The first one's answer had no body to share (304, an error): ask for ourselves
        try:
            return self._fetch(
                url, cache_key, headers, conditional, soft, retries, follow_redirects
            )
        finally:
            if leader and flight is not None:
                with self._bodies_lock:
                    self._flights.pop(cache_key, None)
                flight.set()

    def _fetch(
        self,
        url: str,
        cache_key: tuple[str, tuple[tuple[str, str], ...]],
        headers: dict[str, str] | None,
        conditional: bool,
        soft: frozenset[int],
        retries: int,
        follow_redirects: bool,
    ) -> Fetched | None:
        """The network part of :meth:`get`"""
        host = urlsplit(url).netloc
        request_headers = {"User-Agent": self._user_agent(host)}
        if headers:
            request_headers.update(headers)
        send_validators = not getattr(self._local, "unconditional", False)
        if conditional and send_validators and self.state is not None:
            request_headers.update(self.state.conditional_headers(url))

        last_error: Exception | None = None

        for attempt in range(retries + 1):
            self._check_up(host, url)
            try:
                with self._turn(host):
                    # It may have given up while this one waited its turn
                    self._check_up(host, url)
                    response = self._send(
                        "GET", url, request_headers, private=headers or (), follow=follow_redirects
                    )
            except NETWORK_ERRORS as exc:
                last_error = exc
                if isinstance(exc, UNSENT_ERRORS):
                    self._unsent = True
                else:
                    self._answered = True
                self.note(f"GET {url} -> {type(exc).__name__}: {exc}")
                self._fast_answer(host, None)
                if attempt < self._retries_after(exc, retries):
                    # Every request to the host waits, not just this one
                    self._hold_host(host, self.retry_backoff * (attempt + 1))
                    continue
                self._give_up_on(host, f"didn't answer ({type(exc).__name__})")
                raise FetchError(f"{url}: {type(exc).__name__}: {exc}") from exc

            self.note(f"GET {url} -> {response.status_code}")
            self._fast_answer(host, response.status_code)

            if response.status_code == 304:
                return self._cached_body(cache_key)

            if response.status_code == 200:
                result = Fetched(
                    url=str(response.url),
                    status=response.status_code,
                    content=response.content,
                    headers=dict(response.headers),
                )
                # Cache the body before publishing validator. A thread racing
                # can only be answered 304 once the validator is stored, so this
                # ordering guarantees the body is already there for it to fall back
                # on.
                with self._bodies_lock:
                    if self._run_active:
                        self._run_bodies[cache_key] = result
                if conditional and self.state is not None:
                    validator = (
                        url,
                        response.headers.get("etag"),
                        response.headers.get("last-modified"),
                    )
                    pending = getattr(self._local, "pending", None)
                    if pending is not None:
                        pending.append(validator)
                    else:
                        self.state.remember_validators(*validator)
                return result

            if response.status_code in soft:
                return Fetched(
                    url=str(response.url),
                    status=response.status_code,
                    content=response.content,
                    headers=dict(response.headers),
                )

            if response.status_code in RETRY_STATUSES and attempt < retries:
                self._wait_to_retry(response, attempt, host, "GET", url)
                continue

            if response.status_code in RETRY_AFTER_STATUSES:
                self._give_up_on(host, f"kept answering HTTP {response.status_code}")
            elif response.status_code in BLOCKED_STATUSES:
                self._give_up_on(host, f"refused a request (HTTP {response.status_code})")
            raise FetchError(f"{url}: HTTP {response.status_code}")

        raise FetchError(f"{url}: {last_error}")

    def websocket(self, url: str) -> WebSocket | None:
        """Open a WebSocket to ``url`` (``wss://``), through the proxy and settings.

        Returns ``None`` with ``test``. Each :meth:`WebSocket.send` is paced like a request to the host
        """
        self.requested_urls.append(url)
        if self.test:
            self.note(f"[test] WebSocket {url}")
            return None
        parts = urlsplit(url)
        if parts.scheme != "wss":
            raise ValueError(f"{url}: only wss:// is opened")
        host = parts.netloc
        address = parts._replace(scheme="https").geturl()
        key = base64.b64encode(os.urandom(16)).decode()
        headers = {
            "User-Agent": self._user_agent(host),
            "Connection": "Upgrade",
            "Upgrade": "websocket",
            "Sec-WebSocket-Key": key,
            "Sec-WebSocket-Version": "13",
        }
        self._check_up(host, url)
        try:
            with self._turn(host):
                self._check_up(host, url)
                request = self._client.build_request("GET", address, headers=headers)
                response = self._client.send(request, stream=True)
                self._answered = True
        except NETWORK_ERRORS as exc:
            if isinstance(exc, UNSENT_ERRORS):
                self._unsent = True
            else:
                self._answered = True
            self.note(f"WebSocket {url} -> {type(exc).__name__}: {exc}")
            raise FetchError(f"{url}: {type(exc).__name__}: {exc}") from exc
        self.note(f"WebSocket {url} -> {response.status_code}")
        accept = base64.b64encode(hashlib.sha1((key + WEBSOCKET_GUID).encode()).digest()).decode()
        stream = response.extensions.get("network_stream")
        if response.status_code != 101 or response.headers.get("sec-websocket-accept") != accept or stream is None:
            response.close()
            raise FetchError(f"{url}: HTTP {response.status_code}, not a WebSocket")
        opened = WebSocket(
            url, stream, response, request_timeout(self.privacy),
            pace=lambda: self._pace(host), closed=self._forget_socket,
        )
        with self._registry_lock:
            self._sockets.add(opened)
        if self.stopped:
            opened.close()
            self._check_stopped()
        return opened

    def _forget_socket(self, opened: WebSocket) -> None:
        with self._registry_lock:
            self._sockets.discard(opened)

    def post(
        self,
        url: str,
        *,
        json: Any = None,
        headers: dict[str, str] | None = None,
        retries: int = 2,
    ) -> Fetched | None:
        """POST ``json`` to ``url``. For notifications only

        Webhook URLs carry secret in path, so only the host is logged or raised.
        Returns ``None`` with ``test``
        """
        shown = redact_url(url)
        if self.test:
            self.note(f"[test] POST {shown}")
            return None

        host = urlsplit(url).netloc
        request_headers = {"User-Agent": self._user_agent(host)}
        if headers:
            request_headers.update(headers)

        for attempt in range(retries + 1):
            try:
                with self._turn(host):
                    response = self._send(
                        "POST", url, request_headers, private=headers or (), json=json
                    )
            except NETWORK_ERRORS as exc:
                self.note(f"POST {shown} -> {type(exc).__name__}")
                if isinstance(exc, UNSENT_ERRORS):
                    self._unsent = True
                else:
                    self._answered = True
                self._fast_answer(host, None)
                # A read timeout or dropped connection can come after a delivered notification
                if attempt < retries and isinstance(exc, UNSENT_ERRORS):
                    self._hold_host(host, self.retry_backoff * (attempt + 1))
                    continue
                raise FetchError(f"{shown}: {type(exc).__name__}") from exc

            self.note(f"POST {shown} -> {response.status_code}")
            self._fast_answer(host, response.status_code)
            if 200 <= response.status_code < 300:
                return Fetched(
                    url=shown,
                    status=response.status_code,
                    content=response.content,
                    headers=dict(response.headers),
                )
            if response.status_code in POST_RETRY_STATUSES and attempt < retries:
                self._wait_to_retry(response, attempt, host, "POST", shown)
                continue
            raise FetchError(f"{shown}: HTTP {response.status_code}")

        raise FetchError(f"{shown}: gave up after {retries + 1} attempts")

    def _send(
        self,
        method: str,
        url: str,
        headers: dict[str, str],
        *,
        private: Iterable[str],
        follow: bool = True,
        **kwargs: Any,
    ) -> httpx.Response:
        """Send a request and follow redirects"""
        private = [name for name in private if name.lower() not in _PORTABLE_HEADERS]
        request = self._client.build_request(method, url, headers=headers, **kwargs)
        origin = request.url
        response = self._client.send(request)
        self._answered = True
        if not follow:
            return response
        for _ in range(MAX_REDIRECTS):
            hop = response.next_request
            if hop is None or hop.method != method:
                return response
            if not _same_origin(origin, hop.url):
                for name in private:
                    hop.headers.pop(name, None)
            response.close()
            response = self._client.send(hop)
        if response.next_request is None:
            return response
        raise httpx.TooManyRedirects("Exceeded maximum allowed redirects.", request=response.request)

    def _wait_to_retry(
        self,
        response: httpx.Response,
        attempt: int,
        host: str,
        method: str,
        url: str,
    ) -> None:
        """Wait before retrying with applicable status, or raise if the server asks too much"""
        wait = None
        if response.status_code in RETRY_AFTER_STATUSES:
            wait = retry_after_seconds(response.headers.get("retry-after"))
        if wait is None:
            # Every request to the host waits, not just this one
            self._hold_host(host, self.retry_backoff * (attempt + 1))
        elif wait > self.retry_after_max:
            self._give_up_on(host, f"asked to wait {wait:.0f}s")
            raise FetchError(
                f"{url}: HTTP {response.status_code} (server asked to retry "
                f"after {wait:.0f}s, over the {self.retry_after_max:.0f}s limit)"
            )
        else:
            self.note(f"{method} {url} -> waiting {wait:.0f}s as Retry-After asks")
            # The next _pace sleeps until the held slot
            self._hold_host(host, wait)
