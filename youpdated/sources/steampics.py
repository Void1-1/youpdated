"""Steam's product info (PICS) for an app, from Steam with an anonymous logon"""

from __future__ import annotations

import gzip
import itertools
import re
import struct
import threading
import time
import zlib
from dataclasses import dataclass
from typing import Any, Iterator

from ..http import Client, FetchError, WebSocket

DIRECTORY = (
    "https://api.steampowered.com/ISteamDirectory/GetCMListForConnect/v1/?cellid=0&cmtype=websockets"
)
PROTOCOL = 65580
# Universe 1 (public), account type 10 (anonymous user), no account id
ANONYMOUS = 0x01A0000000000000
SERVERS_TRIED = 3
MAX_UNZIPPED = 64 * 1024 * 1024
MAX_SKIPPED = 200

PROTOBUF = 0x80000000
MULTI = 1
HEARTBEAT = 703
LOGOFF = 706
LOGON_RESPONSE = 751
LOGGED_OFF = 757
LOGON = 5514
HELLO = 9805
PRODUCT_INFO_REQUEST = 8903
PRODUCT_INFO_RESPONSE = 8904

OK = 1
ERESULTS = {2: "Fail", 3: "NoConnection", 20: "ServiceUnavailable", 48: "TryAnotherCM", 84: "RateLimitExceeded"}


# protobuf

def _varint(value: int) -> bytes:
    out = bytearray()
    while True:
        byte, value = value & 0x7F, value >> 7
        out.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(out)


def _uint(field: int, value: int) -> bytes:
    return _varint(field << 3) + _varint(value)


def _fixed64(field: int, value: int) -> bytes:
    return _varint(field << 3 | 1) + struct.pack("<Q", value)


def _bytes(field: int, value: bytes) -> bytes:
    return _varint(field << 3 | 2) + _varint(len(value)) + value


def _read_varint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        if at >= len(data) or shift > 63:
            raise ValueError("a cut-off varint")
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return value, at


def _fields(data: bytes) -> dict[int, list[Any]]:
    found: dict[int, list[Any]] = {}
    at = 0
    while at < len(data):
        key, at = _read_varint(data, at)
        number, wire = key >> 3, key & 7
        value: Any
        if wire == 0:
            value, at = _read_varint(data, at)
        elif wire == 1:
            (value,) = struct.unpack_from("<Q", data, at)
            at += 8
        elif wire == 2:
            size, at = _read_varint(data, at)
            value = data[at:at + size]
            if len(value) != size:
                raise ValueError("a cut-off field")
            at += size
        elif wire == 5:
            (value,) = struct.unpack_from("<I", data, at)
            at += 4
        else:
            raise ValueError(f"wire type {wire}")
        found.setdefault(number, []).append(value)
    return found


def _first(fields: dict[int, list[Any]], number: int, default: Any = None) -> Any:
    values = fields.get(number)
    return values[0] if values else default


def _uints(fields: dict[int, list[Any]], number: int) -> list[int]:
    """A repeated number field, packed or not"""
    out: list[int] = []
    for value in fields.get(number, []):
        if isinstance(value, bytes):
            at = 0
            while at < len(value):
                item, at = _read_varint(value, at)
                out.append(item)
        else:
            out.append(value)
    return out


def message(emsg: int, body: bytes, *, steamid: int = ANONYMOUS, session: int = 0, job: int | None = None) -> bytes:
    """A CM message: EMsg with the protobuf flag, header length, CMsgProtoBufHeader, body"""
    header = _fixed64(1, steamid) + _uint(2, session)
    if job is not None:
        header += _fixed64(10, job)
    return struct.pack("<II", emsg | PROTOBUF, len(header)) + header + body


@dataclass(frozen=True)
class Received:
    emsg: int
    header: dict[int, list[Any]]
    body: bytes


def unpack(data: bytes, depth: int = 0) -> Iterator[Received]:
    """The messages in ``data``, one, or those held by a  ``Multi``"""
    if len(data) < 8:
        raise ValueError("a message shorter than its header")
    emsg, size = struct.unpack_from("<II", data)
    if not emsg & PROTOBUF:
        return
    emsg &= ~PROTOBUF
    header = _fields(data[8:8 + size])
    body = data[8 + size:]
    if emsg != MULTI:
        yield Received(emsg, header, body)
        return
    if depth:
        raise ValueError("a Multi inside a Multi")
    multi = _fields(body)
    inner = _first(multi, 2, b"")
    if _first(multi, 1, 0):
        inner = _gunzip(inner, MAX_UNZIPPED)
    at = 0
    while at + 4 <= len(inner):
        (length,) = struct.unpack_from("<I", inner, at)
        yield from unpack(inner[at + 4:at + 4 + length], depth + 1)
        at += 4 + length


def _gunzip(data: bytes, limit: int) -> bytes:
    inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
    out = inflater.decompress(data, limit + 1)
    if len(out) > limit:
        raise ValueError(f"over {limit} bytes unzipped")
    return out


# Valve's KeyValues text

_KV_TOKEN_RE = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*|([^\s{}"]+)|\s+', re.S)
_KV_ESCAPES = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


def parse_keyvalues(text: str) -> dict[str, Any]:
    """``"key" "value"`` and ``"key" { ... }`` as nested dicts"""
    root: dict[str, Any] = {}
    stack = [root]
    key: str | None = None
    for match in _KV_TOKEN_RE.finditer(text.rstrip("\x00")):
        quoted, brace, bare = match.groups()
        if brace == "{":
            child: dict[str, Any] = {}
            if key is not None:
                stack[-1][key] = child
            stack.append(child)
            key = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            key = None
        elif quoted is not None or bare is not None:
            word = re.sub(r"\\(.)", lambda m: _KV_ESCAPES.get(m.group(1), m.group(0)), quoted) if quoted is not None else bare
            if bare is not None and bare.startswith("[$"):
                continue
            if key is None:
                key = word
            else:
                stack[-1][key] = word
                key = None
    return root


@dataclass(frozen=True)
class AppInfo:
    appid: int
    info: dict[str, Any] | None
    missing_token: bool = False


class PicsSession:
    """An anonymous logon, for any number of :meth:`app` calls from any thread"""

    def __init__(self, client: Client) -> None:
        self._client = client
        self._lock = threading.Lock()
        self._socket: WebSocket | None = None
        self._steamid = ANONYMOUS
        self._session = 0
        self._heartbeat = 30.0
        self._sent = 0.0
        self._jobs = itertools.count(1)
        self._failed: str | None = None
        self._testing = False

    def app(self, appid: int) -> AppInfo | None:
        """``appid``'s product info"""
        with self._lock:
            if self._failed is not None:
                raise FetchError(self._failed)
            if self._testing:
                return None
            for attempt in range(2):
                if self._socket is None and not self._connect():
                    return None
                assert self._socket is not None
                try:
                    return self._ask(appid)
                except FetchError:
                    self._drop()
                    if attempt:
                        raise
        raise AssertionError("unreachable")

    def close(self) -> None:
        with self._lock:
            if self._socket is not None:
                try:
                    self._socket.send(message(LOGOFF, b"", steamid=self._steamid, session=self._session), paced=False)
                except FetchError:
                    pass
            self._drop()

    def _drop(self) -> None:
        if self._socket is not None:
            self._socket.close()
            self._socket = None

    def _connect(self) -> bool:
        fetched = self._client.get(DIRECTORY)
        if fetched is None:
            self._testing = True
            return False
        try:
            servers = [
                str(server["endpoint"])
                for server in fetched.json()["response"]["serverlist"]
                if server.get("type") == "websockets" and server.get("endpoint")
            ]
        except (ValueError, KeyError, TypeError) as exc:
            raise FetchError(f"{DIRECTORY}: not a list of Steam's servers") from exc
        if not servers:
            self._failed = "Steam listed no servers to log on to"
            raise FetchError(self._failed)
        why = ""
        for endpoint in servers[:SERVERS_TRIED]:
            socket = None
            try:
                socket = self._client.websocket(f"wss://{endpoint}/cmsocket/")
                if socket is None:
                    self._testing = True
                    return False
                self._logon(socket)
                self._socket = socket
                return True
            except FetchError as exc:
                why = str(exc)
                if socket is not None:
                    socket.close()
                if self._client.stopped:
                    raise
        self._failed = f"couldn't log on to Steam anonymously: {why}"
        raise FetchError(self._failed)

    def _logon(self, socket: WebSocket) -> None:
        socket.send(message(HELLO, _uint(1, PROTOCOL)), paced=False)
        socket.send(message(LOGON, _uint(1, PROTOCOL)), paced=False)
        self._sent = time.monotonic()
        for received in self._incoming(socket):
            if received.emsg != LOGON_RESPONSE:
                continue
            body = _fields(received.body)
            result = _first(body, 1, 0)
            if result != OK:
                name = ERESULTS.get(result, "")
                raise FetchError(f"{socket.url}: Steam refused the logon (EResult {result}{' ' + name if name else ''})")
            self._steamid = _first(received.header, 1, ANONYMOUS)
            self._session = _first(received.header, 2, 0)
            self._heartbeat = float(_first(body, 3) or _first(body, 2) or 30)
            return

    def _ask(self, appid: int) -> AppInfo:
        assert self._socket is not None
        socket = self._socket
        if time.monotonic() - self._sent > self._heartbeat / 2:
            socket.send(message(HEARTBEAT, b"", steamid=self._steamid, session=self._session), paced=False)
        job = next(self._jobs)
        request = _bytes(2, _uint(1, appid)) + _uint(7, 1)
        socket.send(message(PRODUCT_INFO_REQUEST, request, steamid=self._steamid, session=self._session, job=job))
        self._sent = time.monotonic()
        apps: list[dict[int, list[Any]]] = []
        unknown: list[int] = []
        http_host = None
        for received in self._incoming(socket):
            if received.emsg != PRODUCT_INFO_RESPONSE or _first(received.header, 11) != job:
                continue
            body = _fields(received.body)
            apps += [_fields(app) for app in body.get(1, [])]
            unknown += _uints(body, 2)
            http_host = _first(body, 8) or http_host
            if not _first(body, 6, 0):
                break
        for app in apps:
            if _first(app, 1) == appid:
                return AppInfo(appid, self._info(app, http_host), bool(_first(app, 3, 0)))
        if appid in unknown:
            return AppInfo(appid, None)
        raise FetchError(f"Steam's answer had no app {appid}")

    def _incoming(self, socket: WebSocket) -> Iterator[Received]:
        for _ in range(MAX_SKIPPED):
            data = socket.recv()
            try:
                received = list(unpack(data))
            except (ValueError, struct.error, zlib.error) as exc:
                raise FetchError(f"{socket.url}: a message that isn't Steam's ({exc})") from exc
            for one in received:
                if one.emsg == LOGGED_OFF:
                    result = _first(_fields(one.body), 1, 0)
                    raise FetchError(f"{socket.url}: Steam logged the session off (EResult {result})")
                yield one
        raise FetchError(f"{socket.url}: no answer in {MAX_SKIPPED} messages")

    def _info(self, app: dict[int, list[Any]], http_host: Any) -> dict[str, Any]:
        buffer = _first(app, 5, b"")
        sha = _first(app, 4, b"")
        if not buffer and isinstance(http_host, bytes) and sha:
            fetched = self._client.get(
                f"https://{http_host.decode()}/appinfo/{_first(app, 1)}/sha/{sha.hex()}.txt.gz"
            )
            if fetched is None:
                return {}
            buffer = fetched.content
            if buffer[:2] == b"\x1f\x8b":
                try:
                    buffer = gzip.decompress(buffer)
                except (OSError, EOFError) as exc:
                    raise FetchError(f"{fetched.url}: not gzip") from exc
        parsed = parse_keyvalues(buffer.decode("utf-8", errors="replace"))
        info = parsed.get("appinfo")
        return info if isinstance(info, dict) else {}
