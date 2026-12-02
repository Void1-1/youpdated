"""A channel's `include:`: YouTube's filtered uploads playlists (UULF, UUSH, UULV)"""

from __future__ import annotations

import json
import re

import httpx
import pytest
import respx

from youpdated.sources.base import ConfigEntryError
from youpdated.sources.youtube import _invidious_tags

from .conftest import fixture, get_source

CHANNEL = "UCLA_DiR1FfKNvjuUpBHmylQ"
FEED = "https://www.youtube.com/feeds/videos.xml"
INVIDIOUS = "https://inv.example"
DATA_API = "https://www.googleapis.com/youtube/v3/playlistItems"


def _target(include):
    (target,) = get_source("youtube").targets([{"channel": CHANNEL, "include": include}])
    return target


def _feeds(**by_playlist: bytes):
    """The official feed answers each playlist named, and 404s the rest"""
    def answer(request):
        playlist = request.url.params.get("playlist_id", "")
        content = by_playlist.get(playlist[:4])
        return httpx.Response(200, content=content) if content else httpx.Response(404)
    return respx.get(url__startswith=FEED).mock(side_effect=answer)


def _invidious():
    respx.get("https://api.invidious.io/instances.json").mock(
        return_value=httpx.Response(200, json=[[INVIDIOUS, {"type": "https", "api": True, "uri": INVIDIOUS}]])
    )


# config


@pytest.mark.parametrize(
    "include, params",
    [
        ("videos", ("videos",)),
        (["Shorts", "videos"], ("videos", "shorts")),
        (["live"], ("live",)),
        (["videos", "shorts", "live"], None),
    ],
)
def test_include_is_read_in_a_fixed_order(include, params):
    assert _target(include).params.get("include") == params


@pytest.mark.parametrize("include", [[], ["streams"], 3, [None]])
def test_a_bad_include_is_an_error(include):
    with pytest.raises(ConfigEntryError, match="include"):
        _target(include)


def test_include_is_for_channels():
    with pytest.raises(ConfigEntryError, match="not a playlist's"):
        get_source("youtube").targets([{"playlist": "PLabcdefghijkl", "include": "videos"}])


def test_include_keeps_the_channels_key():
    assert _target("videos").key == CHANNEL


# the official feed


@respx.mock
def test_the_feed_reads_each_included_playlist(client):
    route = _feeds(UULF=fixture("youtube_feed_long_form.xml"), UUSH=fixture("youtube_feed_shorts.xml"))
    target = _target(["videos", "shorts"])

    updates = list(get_source("youtube").fetch(target, client))

    asked = sorted(call.request.url.params["playlist_id"] for call in route.calls)
    assert asked == ["UULF" + CHANNEL[2:], "UUSH" + CHANNEL[2:]]
    assert len(updates) == 30
    shorts = [u for u in updates if "short" in u.tags]
    assert len(shorts) == 15 and all("/shorts/" in u.url for u in shorts)
    assert target.label == "NASA"


@respx.mock
def test_only_shorts_are_tagged_short(client):
    _feeds(UULF=fixture("youtube_feed_long_form.xml"))

    updates = list(get_source("youtube").fetch(_target("videos"), client))

    assert len(updates) == 15
    assert all(u.tags == ("video",) for u in updates)


@respx.mock
def test_an_uploads_playlist_listed_by_hand_is_newest_first_too(client):
    _feeds(UULF=fixture("youtube_feed_long_form.xml"))
    (target,) = get_source("youtube").targets([{"playlist": "UULF" + CHANNEL[2:]}])

    assert len(list(get_source("youtube").fetch(target, client))) == 15
    assert target.label == "Videos"


# Invidious


@respx.mock
def test_invidious_is_asked_for_the_channels_tabs(client):
    _feeds()
    _invidious()
    tabs = {
        "videos": json.loads(fixture("invidious_channel_videos.json")),
        "shorts": json.loads(fixture("invidious_channel_shorts.json")),
    }
    route = respx.get(url__regex=rf"^{INVIDIOUS}/api/v1/channels/{CHANNEL}/(videos|shorts)$").mock(
        side_effect=lambda request: httpx.Response(200, json=tabs[request.url.path.rsplit("/", 1)[1]])
    )
    target = _target(["videos", "shorts"])

    updates = list(get_source("youtube").fetch(target, client))

    assert route.call_count == 2
    assert len(updates) == 30
    videos = [u for u in updates if "short" not in u.tags]
    assert len(videos) == 15 and all(u.published is not None for u in videos)
    assert sum("short" in u.tags for u in updates) == 15
    assert target.label == "NASA"


def test_invidious_names_live_and_upcoming_as_captured():
    videos = json.loads(fixture("invidious_channel_latest.json"))["videos"]
    assert all(isinstance(v["liveNow"], bool) and isinstance(v["isUpcoming"], bool) for v in videos)
    assert {_invidious_tags(v) for v in videos} == {("video",)}
    assert _invidious_tags({**videos[0], "liveNow": True}) == ("video", "live")
    assert _invidious_tags({**videos[0], "isUpcoming": True}) == ("video", "upcoming")


# Data API


@respx.mock
def test_the_data_api_reads_the_start_of_each_playlist(client, monkeypatch):
    monkeypatch.setenv("YOUTUBE_API_KEY", "AIza-secret")
    _feeds()
    _invidious()
    respx.get(url__startswith=f"{INVIDIOUS}/").mock(return_value=httpx.Response(503))
    item = {"snippet": {"title": "A launch", "channelTitle": "NASA", "resourceId": {"videoId": "abcdefghijk"}}}
    route = respx.get(url__startswith=DATA_API).mock(
        # a next page that's never read: new videos are at the start
        return_value=httpx.Response(200, json={"items": [item], "nextPageToken": "more"})
    )
    target = _target("live")

    updates = list(get_source("youtube").fetch(target, client))

    assert [u.uid for u in updates] == ["yt:video:abcdefghijk"]
    assert route.call_count == 1
    params = route.calls.last.request.url.params
    assert params["playlistId"] == "UULV" + CHANNEL[2:]
    assert params["maxResults"] == "15"
    assert target.label == "NASA"


def test_the_fixtures_are_the_filtered_playlists():
    long_form = fixture("youtube_feed_long_form.xml").decode()
    shorts = fixture("youtube_feed_shorts.xml").decode()
    assert f"playlist_id=UULF{CHANNEL[2:]}" in long_form
    assert f"playlist_id=UUSH{CHANNEL[2:]}" in shorts
    assert not re.search(r"/shorts/", long_form)
