"""Steam builds, from Steam's product info with an anonymous logon"""

from __future__ import annotations

import gzip
import struct
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
import pytest
import respx

from youpdated.config import parse_config
from youpdated.http import FetchError
from youpdated.runner import run
from youpdated.sources import steampics
from youpdated.sources.base import ConfigEntryError
from youpdated.sources.steampics import (
    DIRECTORY,
    HEARTBEAT,
    HELLO,
    LOGOFF,
    LOGON,
    LOGON_RESPONSE,
    MULTI,
    PRODUCT_INFO_REQUEST,
    PRODUCT_INFO_RESPONSE,
    PROTOBUF,
    _bytes,
    _fixed64,
    _uint,
    message,
    parse_keyvalues,
    unpack,
)
from youpdated.versions import version_in_title

from .conftest import fixture, get_source

BUILD = "27196539"


def _answer(emsg: int, body: bytes, job: int | None = None) -> bytes:
    """A message from the CM, answering ``job``"""
    header = _fixed64(1, steampics.ANONYMOUS) + _uint(2, 7)
    if job is not None:
        header += _fixed64(11, job)
    return struct.pack("<II", emsg | PROTOBUF, len(header)) + header + body


def _multi(*messages: bytes) -> bytes:
    inner = b"".join(struct.pack("<I", len(m)) + m for m in messages)
    return _answer(MULTI, _uint(1, len(inner)) + _bytes(2, gzip.compress(inner)))


def _info(appid: int, text: str, *, missing_token: bool = False) -> bytes:
    """A product info answer for one app, with ``text`` as its KeyValues"""
    app = _uint(1, appid) + _uint(3, int(missing_token)) + _bytes(5, text.encode() + b"\x00")
    return _bytes(1, app)


def _branches(build: str = BUILD) -> str:
    return (
        '"appinfo"\n{\n\t"appid"\t\t"5"\n\t"depots"\n\t{\n\t\t"branches"\n\t\t{\n'
        f'\t\t\t"public"\n\t\t\t{{\n\t\t\t\t"buildid"\t\t"{build}"\n'
        '\t\t\t\t"timeupdated"\t\t"1796625531"\n\t\t\t}\n\t\t}\n\t}\n}\n'
    )


class FakeCM:
    """A CM's side of the connection: answers a logon, then each product info request with ``info``"""

    url = "wss://cm.example/cmsocket/"

    def __init__(self, info: bytes | None = None, *, logon: bytes | None = None, multi: bool = False,
                 drop: bool = False) -> None:
        self.info = fixture("steam_pics_620.bin") if info is None else info
        self.logon = fixture("steam_pics_logon.bin") if logon is None else logon
        self.multi = multi
        self.drop = drop
        self.sent: list[tuple[int, bool]] = []
        self.queue: list[bytes] = []
        self.closed = False

    def send(self, data: bytes, *, paced: bool = True) -> None:
        (sent,) = unpack(data)
        self.sent.append((sent.emsg, paced))
        if sent.emsg == LOGON:
            # Something else first, as Steam sends
            self.queue += [_answer(5501, b"\x08\x01"), _answer(LOGON_RESPONSE, self.logon)]
        elif sent.emsg == PRODUCT_INFO_REQUEST:
            if self.drop:
                return
            job = sent.header[10][0]
            answers = [_answer(PRODUCT_INFO_RESPONSE, self.info, job - 1), _answer(PRODUCT_INFO_RESPONSE, self.info, job)]
            self.queue += [_multi(*answers)] if self.multi else answers

    def recv(self) -> bytes:
        if not self.queue:
            raise FetchError(f"{self.url}: the server closed the connection")
        return self.queue.pop(0)

    def close(self) -> None:
        self.closed = True

    def emsgs(self) -> list[int]:
        return [emsg for emsg, _ in self.sent]


@dataclass
class Connections:
    made: list[FakeCM]
    waiting: list[FakeCM]


@pytest.fixture
def cms(client, monkeypatch):
    """The fake CMs connected to, in order. Add some to have the next connections get them"""
    made: list[FakeCM] = []
    waiting: list[FakeCM] = []

    def websocket(url: str) -> FakeCM:
        cm = waiting.pop(0) if waiting else FakeCM()
        cm.url = url
        made.append(cm)
        return cm

    monkeypatch.setattr(client, "websocket", websocket)
    respx.get(DIRECTORY).mock(return_value=httpx.Response(200, content=fixture("steam_cm_list.json")))
    return Connections(made, waiting)


def _target(appid: int = 620, **fields):
    entry = {"appid": appid, "name": "Portal 2", "watch": "builds", **fields}
    (target,) = get_source("steam").targets([entry])
    return target


def _fetch(client, appid: int = 620, **fields):
    return list(get_source("steam").fetch(_target(appid, **fields), client))


def test_only_news_is_watched_by_default():
    (target,) = get_source("steam").targets([620])
    assert target.params == {"watch": ["news"], "branches": ["public"]}


@respx.mock
def test_the_default_logs_on_to_nothing(client, cms):
    respx.get(url__startswith="https://store.steampowered.com/feeds/news/app/620/").mock(
        return_value=httpx.Response(200, content=fixture("steam_news.xml"))
    )
    assert all("news" in u.tags for u in _fetch(client, watch="news"))
    assert cms.made == []


@respx.mock
def test_the_public_build(client, cms):
    (build,) = _fetch(client)
    assert build.uid == f"build:public:{BUILD}"
    assert build.title == f"New build: {BUILD}"
    assert build.url == f"https://steamdb.info/patchnotes/{BUILD}/"
    assert build.published == datetime.fromtimestamp(1796625531, timezone.utc)
    assert build.tags == ("build",) and build.version is None and build.body is None


@respx.mock
def test_each_branch_is_its_own_item_tagged_with_its_name(client, cms):
    public, beta, old = _fetch(client, branches=["public", "beta", "demo_viewer"])
    assert (public.uid, beta.uid) == (f"build:public:{BUILD}", f"build:beta:{BUILD}")
    assert beta.title == f"New build on beta: {BUILD}" and beta.tags == ("build", "beta")
    assert beta.url == "https://steamdb.info/app/620/depots/?branch=beta"
    assert beta.body is None
    assert old.body == "For viewing demos recorded prior to February 2021"


@respx.mock
def test_a_branch_named_upcoming_isnt_tagged_as_not_out_yet(client, cms):
    text = _branches().replace('"public"', '"Upcoming"')
    cms.waiting.append(FakeCM(_info(5, text)))
    (build,) = _fetch(client, 5, branches="Upcoming")
    assert build.tags == ("build",)


@respx.mock
def test_a_build_number_is_not_read_as_a_version_from_the_title(client, cms):
    for build in _fetch(client, branches=["public", "beta"]):
        assert version_in_title(build.title) is None


@respx.mock
def test_an_unknown_branch_lists_the_real_ones(client, cms):
    with pytest.raises(FetchError, match="no `betta` branch; it has beta, demo_viewer, previous_release, public"):
        _fetch(client, branches="betta")


@respx.mock
def test_an_app_steam_doesnt_have(client, cms):
    with pytest.raises(FetchError, match="Steam has no app 999999999"):
        _fetch(client, 999999999)


@respx.mock
def test_an_app_whose_builds_are_for_owners(client, cms):
    cms.waiting.append(FakeCM(_info(5, '"appinfo"\n{\n"appid" "5"\n}\n', missing_token=True)))
    with pytest.raises(FetchError, match="builds only to its owners"):
        _fetch(client, 5)


@respx.mock
def test_an_app_without_builds_is_an_error_not_an_empty_baseline(client, cms):
    cms.waiting.append(FakeCM(_info(5, '"appinfo"\n{\n"appid" "5"\n"depots" { }\n}\n')))
    with pytest.raises(FetchError, match="no builds for app 5"):
        _fetch(client, 5)


@respx.mock
def test_a_gzipped_multi_with_an_older_answer_in_it(client, cms):
    cms.waiting.append(FakeCM(multi=True))
    (build,) = _fetch(client)
    assert build.uid == f"build:public:{BUILD}"


@respx.mock
def test_outside_a_run_it_logs_off_after_the_fetch(client, cms):
    _fetch(client)
    (cm,) = cms.made
    assert cm.emsgs() == [HELLO, LOGON, PRODUCT_INFO_REQUEST, LOGOFF] and cm.closed
    assert [paced for _, paced in cm.sent] == [False, False, True, False]


@respx.mock
def test_a_run_logs_on_once_for_every_steam_target(client, state, cms):
    entries = [{"appid": 620, "name": "Portal 2", "watch": "builds", "branches": branches}
               for branches in ("public", "beta", "demo_viewer")]
    result = run(parse_config({"sources": {"steam": entries}}), state, client)
    assert not result.errors
    (cm,) = cms.made
    assert cm.emsgs().count(LOGON) == 1 and cm.emsgs().count(PRODUCT_INFO_REQUEST) == 3
    assert cm.emsgs()[-1] == LOGOFF and cm.closed


@respx.mock
def test_a_dropped_session_logs_on_again_once(client, cms):
    cms.waiting += [FakeCM(drop=True), FakeCM()]
    (build,) = _fetch(client)
    assert build.uid == f"build:public:{BUILD}"
    assert [cm.closed for cm in cms.made] == [True, True]


@respx.mock
def test_a_session_dropped_twice_fails(client, cms):
    cms.waiting += [FakeCM(drop=True), FakeCM(drop=True)]
    with pytest.raises(FetchError, match="closed the connection"):
        _fetch(client)


@respx.mock
def test_a_refused_logon_tries_other_servers_then_stops_for_the_run(client, state, cms):
    refused = _uint(1, 84)
    cms.waiting += [FakeCM(logon=refused) for _ in range(5)]
    entries = [{"appid": 620, "watch": "builds"}, {"appid": 440, "watch": "builds"}]
    respx.get(url__startswith="https://store.steampowered.com/api/appdetails").mock(
        return_value=httpx.Response(200, json={})
    )
    result = run(parse_config({"sources": {"steam": entries}}), state, client)
    assert len(result.errors) == 2
    assert all("EResult 84 RateLimitExceeded" in e.message for e in result.errors)
    assert len(cms.made) == steampics.SERVERS_TRIED


@respx.mock
def test_a_heartbeat_keeps_a_long_session_up(client, cms, monkeypatch):
    with client.run_scope():
        _fetch(client)
        monkeypatch.setattr(steampics.time, "monotonic", lambda: 10**9)
        _fetch(client)
    (cm,) = cms.made
    assert cm.emsgs() == [HELLO, LOGON, PRODUCT_INFO_REQUEST, HEARTBEAT, PRODUCT_INFO_REQUEST, LOGOFF]


@respx.mock
def test_test_mode_sends_nothing():
    from youpdated.config import PrivacyConfig
    from youpdated.http import Client

    with Client(PrivacyConfig(jitter=(0.0, 0.0)), test=True) as client, client.run_scope():
        assert _fetch(client) == []
        assert _fetch(client) == []
        assert client.requested_urls.count(DIRECTORY) == 1


@respx.mock
def test_a_run_reports_a_new_build_once(client, state, cms):
    config = parse_config({"sources": {"steam": [{"appid": 5, "name": "Game", "watch": ["builds"]}]}})
    builds = ["1", "1", "2", "2"]
    cms.waiting += [FakeCM(_info(5, _branches(f"2730000{b}"))) for b in builds]
    reported = [[u.title for u in run(config, state, client).updates] for _ in builds]
    assert reported == [[], [], ["New build: 27300002"], []]


def test_keyvalues():
    text = '"appinfo"\n{\n\t"a"\t"say \\"hi\\""\n\t// a comment\n\t"b" { "c" "1" [$WIN32] }\n\t"a" "again"\n}\n\x00'
    assert parse_keyvalues(text) == {"appinfo": {"a": "again", "b": {"c": "1"}}}


def test_the_captured_logon_has_no_address_in_it():
    from youpdated.sources.steampics import _fields

    assert set(_fields(fixture("steam_pics_logon.bin"))) == {1, 2, 3, 5, 6}


def test_a_message_round_trips():
    (received,) = unpack(message(HELLO, _uint(1, 65580), job=3))
    assert (received.emsg, received.header[10], received.body) == (HELLO, [3], b"\x08\xac\x80\x04")


def test_a_branch_name_yaml_read_as_a_number():
    assert _target(branches=[1.42, "public", "public"]).params["branches"] == ["1.42", "public"]


@pytest.mark.parametrize(
    "fields,message",
    [
        ({"watch": ["depots"]}, r"unknown watch \['depots'\] for 620"),
        ({"watch": {"builds": True}}, "unknown watch"),
        ({"watch": "news", "branches": ["beta"]}, r"needs `watch: \[news, builds\]`"),
        ({"branches": []}, "must be a branch name or a list"),
        ({"branches": [{"beta": 1}]}, "must be a branch name or a list"),
        ({"branches": [""]}, "must be a branch name or a list"),
    ],
)
def test_bad_entries(fields, message):
    with pytest.raises(ConfigEntryError, match=message):
        _target(**fields)
