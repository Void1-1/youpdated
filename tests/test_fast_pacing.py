"""Fast mode's window of requests in flight per host, and how a host's answers affect it"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from youpdated import http
from youpdated.config import PrivacyConfig
from youpdated.http import Client, Stopped


class _Host:
    """A transport answering after ``delay``, counting requests in flight per host"""

    def __init__(self, delay: float = 0.03, status=lambda n: 200):
        self.delay = delay
        self.status = status
        self.lock = threading.Lock()
        self.open: dict[str, int] = {}
        self.peak: dict[str, int] = {}
        self.total = 0
        self.count = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        with self.lock:
            self.count += 1
            number = self.count
            self.open[host] = self.open.get(host, 0) + 1
            self.peak[host] = max(self.peak.get(host, 0), self.open[host])
            self.total = max(self.total, sum(self.open.values()))
        try:
            time.sleep(self.delay)
            status = self.status(number)
            headers = {"retry-after": "0"} if status == 429 else {}
            return httpx.Response(status, text="ok", headers=headers)
        finally:
            with self.lock:
                self.open[host] -= 1


def _fetch_all(client: Client, urls: list[str]) -> None:
    with ThreadPoolExecutor(max_workers=len(urls)) as pool:
        list(pool.map(client.get, urls))


def test_a_host_gets_several_requests_at_once_but_no_more_than_its_window():
    net = _Host()
    client = Client(PrivacyConfig(jitter=(5.0, 5.0), fast_mode=True), transport=httpx.MockTransport(net))
    with client:
        started = time.monotonic()
        _fetch_all(client, [f"https://one.example/{i}" for i in range(24)])
        took = time.monotonic() - started
    assert 2 <= net.peak["one.example"] <= http.FAST_WINDOW_MAX
    assert took < 5.0


def test_a_stopped_client_sends_nothing_that_was_waiting_for_the_hosts_window():
    """Ctrl+C while a host's whole window is taken by slow answers"""
    sent = []
    full = threading.Event()
    release = threading.Event()

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request.url.path)
        if len(sent) == http.FAST_WINDOW_START:
            full.set()
        release.wait(timeout=10)
        return httpx.Response(200, text="ok")

    client = Client(PrivacyConfig(fast_mode=True), transport=httpx.MockTransport(answer))
    with client, ThreadPoolExecutor(max_workers=http.FAST_WINDOW_START + 2) as pool:
        try:
            for i in range(http.FAST_WINDOW_START):
                pool.submit(client.get, f"https://one.example/{i}")
            assert full.wait(timeout=5)
            waiting = [pool.submit(client.get, f"https://one.example/late{i}") for i in range(2)]
            time.sleep(0.2)
            client.stop()
            for future in waiting:
                assert isinstance(future.exception(timeout=2), Stopped)
        finally:
            release.set()
    assert len(sent) == http.FAST_WINDOW_START


def test_fast_mode_lets_more_hosts_than_concurrency_be_fetched_at_once():
    net = _Host(delay=0.05)
    client = Client(PrivacyConfig(concurrency=4, fast_mode=True), transport=httpx.MockTransport(net))
    assert client.max_in_flight() == http.FAST_CONCURRENCY
    assert f"concurrency={http.FAST_CONCURRENCY}" in client.describe()
    with client:
        _fetch_all(client, [f"https://h{i}.example/" for i in range(16)])
    assert net.total > 4


def test_fast_mode_follows_a_lowered_concurrency():
    net = _Host(delay=0.01)
    client = Client(PrivacyConfig(concurrency=1, fast_mode=True), transport=httpx.MockTransport(net))
    assert "concurrency=1 " in client.describe()
    with client:
        _fetch_all(client, [f"https://h{i}.example/" for i in range(8)])
    assert net.count == 8 and net.total == 1


@pytest.mark.parametrize(
    "fast,concurrency,expected",
    [(False, 1, 1), (False, 4, 4), (False, 100, 100), (True, 1, 1), (True, 3, 3), (True, 4, 64), (True, 100, 100)],
)
def test_requests_in_flight_cap(fast, concurrency, expected):
    assert Client(PrivacyConfig(concurrency=concurrency, fast_mode=fast)).max_in_flight() == expected


@pytest.mark.parametrize("concurrency", [1, 4, 100])
def test_slow_mode_sends_one_request_at_a_time(concurrency):
    assert Client(PrivacyConfig(concurrency=concurrency, slow_mode=True)).max_in_flight() == 1


def test_clean_answers_open_the_window_up_to_its_max():
    host = http._Host()
    assert host.window == http.FAST_WINDOW_START
    for _ in range(http.FAST_GROW_AFTER * 20):
        host.answered()
    assert host.window == http.FAST_WINDOW_MAX


def test_a_backoff_halves_the_window_and_caps_the_rate_at_half_what_was_sent():
    host = http._Host()
    now = time.monotonic()
    host.starts.extend([now - http.FAST_RATE_SPAN - 1] * 50 + [now - 0.5] * 10)
    host.back_off()
    assert host.window == http.FAST_WINDOW_START // 2
    # 10 requests a second, counting only the last FAST_RATE_SPAN
    assert host.rate == 5.0


def test_a_slow_hosts_rate_is_measured_over_its_bursts():
    host = http._Host()
    now = time.monotonic()
    host.starts.extend([now - 3.0] * 4 + [now - 1.5] * 4)
    host.back_off()
    assert host.rate == pytest.approx(8 / 3 / 2, rel=1e-3)


def test_a_host_backs_off_once_for_the_requests_already_out():
    host = http._Host()
    host.starts.extend([time.monotonic()] * 10)
    host.back_off()
    host.back_off()
    host.back_off()
    assert host.rate == 5.0 and host.window == http.FAST_WINDOW_START // 2
    host.backed_at -= http.FAST_BACKOFF_EVERY
    host.back_off()
    assert host.rate == 2.5 and host.window == 1


def test_the_rate_cap_has_a_floor_and_is_lifted_after_clean_answers():
    host = http._Host()
    for _ in range(20):
        host.backed_at = -http.FAST_BACKOFF_EVERY
        host.back_off()
    assert host.rate == http.FAST_RATE_FLOOR and host.window == 1
    for _ in range(10):
        host.answered()
    assert host.rate == pytest.approx(http.FAST_RATE_FLOOR + 10 * http.FAST_RATE_STEP)
    for _ in range(2000):
        host.answered()
    assert host.rate is None and host.window == http.FAST_WINDOW_MAX


def test_the_rate_cap_lifts_once_it_no_longer_slows_anything():
    host = http._Host()
    host.rate = 1 / http.FAST_JITTER[1] - http.FAST_RATE_STEP / 2
    host.answered()
    assert host.rate is None


def _fast_client(net: _Host) -> Client:
    client = Client(PrivacyConfig(fast_mode=True), transport=httpx.MockTransport(net))
    client.retry_backoff = 0.0
    return client


@pytest.mark.parametrize("status", [429, 403, 500])
def test_a_push_back_the_caller_reads_itself_still_backs_off(status):
    net = _Host(delay=0.0, status=lambda n: status)
    with _fast_client(net) as client:
        client.get("https://one.example/a", soft_statuses=(403, 404, 429, 500), retries=0)
    state = client._host("one.example")
    assert state.window < http.FAST_WINDOW_START and state.rate is not None


def test_a_last_failed_attempt_backs_off():
    def fail(request):
        raise httpx.ConnectError("refused", request=request)

    client = Client(PrivacyConfig(fast_mode=True), transport=httpx.MockTransport(fail))
    with client, pytest.raises(http.FetchError):
        client.get("https://one.example/a", retries=0)
    assert client._host("one.example").rate is not None


def test_a_not_found_is_a_clean_answer():
    net = _Host(delay=0.0, status=lambda n: 404)
    with _fast_client(net) as client:
        for i in range(http.FAST_GROW_AFTER):
            client.get(f"https://one.example/{i}", soft_statuses=(404,))
    state = client._host("one.example")
    assert state.window == http.FAST_WINDOW_START + 1 and state.rate is None


def test_subdomains_paced_as_one_site_share_a_small_window():
    net = _Host()
    with _fast_client(net) as client:
        assert client._host("a.itch.io") is client._host("b.itch.io")
        assert client._host("a.itch.io").window_max == http.FAST_SHARED_WINDOW_MAX
        _fetch_all(client, [f"https://u{i}.itch.io/" for i in range(12)])
    assert net.total <= http.FAST_SHARED_WINDOW_MAX


def test_gaps_keep_to_the_rate_cap_in_fast_mode_only():
    fast = Client(PrivacyConfig(fast_mode=True))
    state = fast._host("one.example")
    state.rate = 4.0
    assert all(fast._gap(state) == 0.25 for _ in range(50))
    state.rate = None
    assert all(fast._gap(state) <= http.FAST_JITTER[1] for _ in range(50))
    slow = Client(PrivacyConfig(jitter=(1.0, 1.0)))
    state = slow._host("one.example")
    state.rate = 0.5
    assert slow._gap(state) == 1.0


def test_a_rate_limit_shrinks_the_hosts_window_in_fast_mode():
    net = _Host(delay=0.005, status=lambda n: 429 if n % 3 == 0 else 200)
    client = Client(PrivacyConfig(fast_mode=True), transport=httpx.MockTransport(net))
    client.retry_backoff = 0.0
    with client:
        client.get("https://one.example/a")
        client.get("https://one.example/b")
        client.get("https://one.example/c")
    state = client._host("one.example")
    assert state.window < http.FAST_WINDOW_START
    assert state.rate is not None


def test_a_rate_limit_leaves_default_pacing_alone():
    net = _Host(delay=0.0, status=lambda n: 429 if n == 1 else 200)
    client = Client(PrivacyConfig(jitter=(0.0, 0.0)), transport=httpx.MockTransport(net))
    client.retry_backoff = 0.0
    with client:
        client.get("https://one.example/a")
    state = client._host("one.example")
    assert (state.window, state.rate) == (http.FAST_WINDOW_START, None)


@pytest.mark.parametrize(
    "fast,concurrency,targets,expected",
    [(True, 4, 500, 128), (True, 4, 20, 20), (False, 4, 500, 64), (True, 300, 1000, 364)],
)
def test_fast_mode_runs_more_workers_than_requests_in_flight(monkeypatch, fast, concurrency, targets, expected):
    import respx

    from youpdated import runner
    from youpdated.config import Config
    from youpdated.state import State

    seen = {}

    class Pool(ThreadPoolExecutor):
        def __init__(self, max_workers=None, **kwargs):
            seen["workers"] = max_workers
            super().__init__(max_workers=max_workers, **kwargs)

    monkeypatch.setattr(runner, "ThreadPoolExecutor", Pool)
    monkeypatch.setattr(http, "FAST_JITTER", (0.0, 0.0))
    privacy = PrivacyConfig(jitter=(0.0, 0.0), concurrency=concurrency, fast_mode=fast)
    config = Config(sources={"git": [f"o/r{i}" for i in range(targets)]}, privacy=privacy)
    with respx.mock, State(None) as state, Client(privacy, state) as client:
        respx.get(url__regex=r".*").mock(
            return_value=httpx.Response(200, text="<feed xmlns='http://www.w3.org/2005/Atom'/>")
        )
        runner.run(config, state, client)
    assert seen["workers"] == expected


def test_the_connection_pool_has_room_for_every_request_in_flight():
    for fast, concurrency in [(False, 4), (True, 1), (True, 4), (False, 300), (True, 300)]:
        client = Client(PrivacyConfig(concurrency=concurrency, fast_mode=fast))
        transport = client._client._transport
        assert isinstance(transport, httpx.HTTPTransport)
        pool = transport._pool
        assert pool._max_connections >= client.max_in_flight()
        assert pool._max_keepalive_connections == (max(20, client.max_in_flight()) if fast else 20)
        client.close()
