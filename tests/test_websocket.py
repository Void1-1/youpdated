"""Client.websocket(): the upgrade through the client's httpx, then RFC 6455 frames over the stream"""

from __future__ import annotations

import base64
import hashlib
import os

import httpcore
import httpx
import pytest
import respx

from youpdated.http import MAX_WEBSOCKET_MESSAGE, WEBSOCKET_GUID, FetchError

URL = "wss://cm.example:443/cmsocket/"


class FakeStream:
    """The upgraded connection: hands out ``chunks``, keeps what's written"""

    def __init__(self, *chunks: bytes) -> None:
        self.chunks = list(chunks)
        self.written: list[bytes] = []
        self.closed = False

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        if not self.chunks:
            return b""
        chunk = self.chunks.pop(0)
        if isinstance(chunk, Exception):
            raise chunk
        return chunk

    def write(self, data: bytes, timeout: float | None = None) -> None:
        self.written.append(data)

    def close(self) -> None:
        self.closed = True

    def frames(self) -> list[tuple[int, bytes]]:
        """``(opcode, unmasked payload)`` of each frame written"""
        out = []
        for data in self.written:
            assert data[0] & 0x80 and data[1] & 0x80, "a client frame is final and masked"
            size, at = data[1] & 0x7F, 2
            if size == 126:
                size, at = int.from_bytes(data[2:4], "big"), 4
            elif size == 127:
                size, at = int.from_bytes(data[2:10], "big"), 10
            mask, payload = data[at:at + 4], data[at + 4:]
            assert len(payload) == size
            out.append((data[0] & 0x0F, bytes(b ^ mask[i % 4] for i, b in enumerate(payload))))
        return out


def frame(opcode: int, payload: bytes, *, final: bool = True, masked: bool = False) -> bytes:
    """A server's frame"""
    size = len(payload)
    head = bytes([(0x80 if final else 0) | opcode])
    flag = 0x80 if masked else 0
    if size < 126:
        head += bytes([flag | size])
    elif size < 1 << 16:
        head += bytes([flag | 126]) + size.to_bytes(2, "big")
    else:
        head += bytes([flag | 127]) + size.to_bytes(8, "big")
    return head + (b"\0\0\0\0" if masked else b"") + payload


def _upgrade(stream: FakeStream, *, status: int = 101, accept: str | None = None):
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.scheme == "https"
        assert request.headers["upgrade"] == "websocket" and request.headers["sec-websocket-version"] == "13"
        key = request.headers["sec-websocket-key"]
        good = base64.b64encode(hashlib.sha1((key + WEBSOCKET_GUID).encode()).digest()).decode()
        return httpx.Response(
            status, headers={"Sec-WebSocket-Accept": accept or good}, extensions={"network_stream": stream}
        )

    return respx.get("https://cm.example/cmsocket/").mock(side_effect=answer)


@respx.mock
def test_messages_both_ways(client):
    stream = FakeStream(frame(0x2, b"he") + frame(0x2, b"llo")[:1], frame(0x2, b"llo")[1:])
    route = _upgrade(stream)
    socket = client.websocket(URL)
    assert socket is not None and route.called
    socket.send(b"\x00\x01" * 100)
    big = os.urandom(70000)
    socket.send(big)
    assert stream.frames() == [(0x2, b"\x00\x01" * 100), (0x2, big)]
    assert (socket.recv(), socket.recv()) == (b"he", b"llo")


@respx.mock
def test_fragments_and_pings(client):
    stream = FakeStream(
        frame(0x2, b"one ", final=False), frame(0x9, b"you there?"), frame(0x0, b"two", final=False),
        frame(0xA, b"unasked"), frame(0x0, b" three"),
    )
    _upgrade(stream)
    socket = client.websocket(URL)
    assert socket is not None
    assert socket.recv() == b"one two three"
    assert stream.frames() == [(0xA, b"you there?")]


@respx.mock
def test_the_server_closing(client):
    stream = FakeStream(frame(0x8, (1001).to_bytes(2, "big")))
    _upgrade(stream)
    socket = client.websocket(URL)
    assert socket is not None
    with pytest.raises(FetchError, match=r"closed the connection \(1001\)"):
        socket.recv()
    assert stream.closed and stream.frames() == [(0x8, (1000).to_bytes(2, "big"))]
    with pytest.raises(FetchError, match="is closed"):
        socket.send(b"late")


@pytest.mark.parametrize(
    "chunks,error",
    [
        ((), "closed the connection"),
        ((frame(0x2, b"x", masked=True),), "masked frame"),
        ((b"\x82\x7f" + (MAX_WEBSOCKET_MESSAGE + 1).to_bytes(8, "big"),), "a message over"),
        ((httpcore.ReadTimeout("timed out"),), "ReadTimeout"),
    ],
)
@respx.mock
def test_what_fails_a_recv(client, chunks, error):
    _upgrade(FakeStream(*chunks))
    socket = client.websocket(URL)
    assert socket is not None
    with pytest.raises(FetchError, match=error):
        socket.recv()


@pytest.mark.parametrize("status,accept", [(200, None), (101, "wrong")])
@respx.mock
def test_a_server_that_doesnt_upgrade(client, status, accept):
    _upgrade(FakeStream(), status=status, accept=accept)
    with pytest.raises(FetchError, match=f"HTTP {status}, not a WebSocket"):
        client.websocket(URL)


@respx.mock
def test_a_connection_that_fails(client):
    respx.get("https://cm.example/cmsocket/").mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(FetchError, match="ConnectError"):
        client.websocket(URL)


def test_only_wss(client):
    with pytest.raises(ValueError, match="only wss://"):
        client.websocket("ws://cm.example/cmsocket/")


def test_test_mode_opens_nothing():
    from youpdated.http import Client

    with Client(test=True) as client:
        assert client.websocket(URL) is None
        assert client.requested_urls == [URL]


@respx.mock
def test_stopping_and_closing_the_client_close_its_sockets(client):
    streams = [FakeStream(), FakeStream()]
    for stream in streams:
        _upgrade(stream)
        assert client.websocket(URL) is not None
    client.stop()
    assert streams[0].closed and streams[1].closed
    assert not client._sockets


class Shared:
    made = 0

    def __init__(self) -> None:
        Shared.made += 1
        self.closed = False

    def close(self) -> None:
        self.closed = True


def test_shared_lasts_the_run(client):
    Shared.made = 0
    with client.run_scope():
        with client.shared("k", Shared) as first:
            pass
        with client.shared("k", Shared) as second:
            assert second is first and not first.closed
    assert first.closed and Shared.made == 1
    with client.shared("k", Shared) as alone:
        assert alone is not first
    assert alone.closed and Shared.made == 2
