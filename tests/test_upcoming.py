"""Items that aren't out yet"""

from __future__ import annotations

import io
import re
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx
from rich.console import Console

from youpdated import newer, notify
from youpdated.config import ConfigError, PrivacyConfig, Webhook, parse_config
from youpdated.models import STALE_UPCOMING, UPCOMING, Update, due, is_upcoming
from youpdated.render import json_out, rss_out, terminal
from youpdated.runner import run

from .conftest import fixture, get_source
from .fake_source import write_items
from .test_api import Engine, make_config


def _config(sources, **settings):
    config = parse_config({"sources": sources, "settings": settings})
    config.privacy = PrivacyConfig(jitter=(0.0, 0.0), concurrency=1)
    return config


def _at(days=0.0):
    return datetime.now(timezone.utc) + timedelta(days=days)


def _item(uid, days=-1.0, **extra):
    """A fake item ``days`` from now"""
    return {"uid": uid, "title": f"Item {uid}", "version": None, "published": _at(days).isoformat(), **extra}


def _uids(updates):
    return [u.uid for u in updates]


def _update(published=None, tags=()):
    return Update(source="fake", target="x", uid="1", title="t", url="u", published=published, tags=tags)


def test_an_item_dated_ahead_is_upcoming_until_then():
    now = _at()
    assert is_upcoming(_update(now + timedelta(days=1)), now)
    assert due(_update(now + timedelta(days=1)), now) == now + timedelta(days=1)
    assert not is_upcoming(_update(now - timedelta(days=1)), now)
    assert not is_upcoming(_update(None), now)


def test_a_few_minutes_ahead_is_clock_drift_not_upcoming():
    now = _at()
    assert not is_upcoming(_update(now + timedelta(minutes=5)), now)


def test_a_source_can_say_an_item_is_upcoming_without_a_date():
    now = _at()
    tagged = _update(now - timedelta(days=3), tags=("video", UPCOMING))
    assert is_upcoming(tagged, now)
    assert due(tagged, now) is None


# the runner


def test_an_upcoming_item_is_reported_once_its_out(state, client, fake):
    config = _config({"fake": ["chan"]})
    write_items(fake, {"chan": [_item("old")]})
    run(config, state, client)

    write_items(fake, {"chan": [_item("old"), _item("soon", 2)]})
    first = run(config, state, client)
    assert first.updates == []
    assert _uids(first.upcoming) == ["soon"]
    assert UPCOMING in first.upcoming[0].tags
    assert state.is_new(first.upcoming[0])

    assert run(config, state, client).updates == []

    write_items(fake, {"chan": [_item("old"), _item("soon", -0.01)]})
    out = run(config, state, client)
    assert _uids(out.updates) == ["soon"]
    assert out.upcoming == []
    assert run(config, state, client).updates == []


def test_a_tagged_item_waits_for_its_source_to_drop_the_tag(state, client, fake):
    config = _config({"fake": ["chan"]})
    write_items(fake, {"chan": [_item("old")]})
    run(config, state, client)

    write_items(fake, {"chan": [_item("old"), _item("stream", tags=["video", "upcoming"])]})
    assert run(config, state, client).updates == []

    write_items(fake, {"chan": [_item("old"), _item("stream", tags=["video"])]})
    assert _uids(run(config, state, client).updates) == ["stream"]


def test_an_upcoming_item_on_a_first_check_is_reported_when_its_out(state, client, fake):
    config = _config({"fake": ["chan"]})
    write_items(fake, {"chan": [_item("old"), _item("soon", 2)]})
    first = run(config, state, client)
    assert first.baseline and _uids(first.upcoming) == ["soon"]
    # the newest item out, not upcoming
    assert _uids(first.baseline_items) == ["old"]

    write_items(fake, {"chan": [_item("old"), _item("soon", -0.01)]})
    assert _uids(run(config, state, client).updates) == ["soon"]


def test_one_taken_down_before_its_out_leaves_quietly(state, client, fake):
    config = _config({"fake": ["chan"]})
    write_items(fake, {"chan": [_item("old"), _item("soon", 2)]})
    run(config, state, client)
    assert [row["uid"] for row in state.upcoming()] == ["soon"]

    write_items(fake, {"chan": [_item("old")]})
    result = run(config, state, client)

    assert result.updates == [] and result.upcoming == []
    assert state.upcoming() == []


def test_a_failed_check_keeps_the_targets_upcoming_items(state, client, fake):
    config = _config({"fake": ["chan"]})
    write_items(fake, {"chan": [_item("soon", 2)]})
    run(config, state, client)

    write_items(fake, {"chan": "fail"})
    run(config, state, client)

    assert [row["uid"] for row in state.upcoming()] == ["soon"]


def test_upcoming_items_are_stored_with_when_theyre_due(state, client, fake):
    config = _config({"fake": ["chan"]})
    write_items(fake, {"chan": [
        _item("dated", 2),
        _item("stream", -3, tags=["video", "upcoming"]),
        _item("sooner", 1),
    ]})
    run(config, state, client)

    rows = state.upcoming()
    assert [row["uid"] for row in rows] == ["sooner", "dated", "stream"]
    assert rows[0]["due"] is not None and rows[2]["due"] is None
    assert UPCOMING in json.loads(rows[2]["tags"])


def test_one_scheduled_long_ago_drops_off_the_list_but_is_still_reported(state, client, fake):
    config = _config({"fake": ["chan"]})
    write_items(fake, {"chan": [_item("old")]})
    run(config, state, client)
    stale = STALE_UPCOMING.days + 5

    write_items(fake, {"chan": [_item("old"), _item("never", -stale, tags=["upcoming"])]})
    result = run(config, state, client)
    assert result.upcoming == [] and result.updates == []

    write_items(fake, {"chan": [_item("old"), _item("never", -stale)]})
    assert _uids(run(config, state, client).updates) == ["never"]


def test_ignoring_upcoming_hides_them_until_theyre_out(state, client, fake):
    config = _config({"fake": [{"name": "chan", "ignore": ["upcoming"]}]})
    write_items(fake, {"chan": [_item("old")]})
    run(config, state, client)

    write_items(fake, {"chan": [_item("old"), _item("stream", tags=["upcoming"])]})
    assert run(config, state, client).upcoming == []

    write_items(fake, {"chan": [_item("old"), _item("stream", tags=[])]})
    assert _uids(run(config, state, client).updates) == ["stream"]

    # Upcoming by its date alone
    write_items(fake, {"chan": [_item("old"), _item("stream", tags=[]), _item("dated", 2)]})
    assert run(config, state, client).upcoming == []
    write_items(fake, {"chan": [_item("old"), _item("stream", tags=[]), _item("dated", -0.01)]})
    assert _uids(run(config, state, client).updates) == ["dated"]


RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>Events</title><link>https://example.com/</link>
<item><title>Past</title><link>https://example.com/past</link><guid>past</guid>
<pubDate>{past}</pubDate></item>
<item><title>Next</title><link>https://example.com/next</link><guid>next</guid>
<pubDate>{future}</pubDate></item>
</channel></rss>"""


@respx.mock
def test_a_target_with_an_upcoming_item_is_fetched_in_full(state, client):
    rss = RSS.format(
        past=_at(-2).strftime("%a, %d %b %Y %H:%M:%S +0000"),
        future=_at(2).strftime("%a, %d %b %Y %H:%M:%S +0000"),
    )
    route = respx.get("https://example.com/events.xml").mock(
        return_value=httpx.Response(200, text=rss, headers={"ETag": '"v1"'})
    )
    config = _config({"feed": ["https://example.com/events.xml"]})

    first = run(config, state, client)
    second = run(config, state, client)

    assert _uids(first.upcoming) == _uids(second.upcoming) and len(second.upcoming) == 1
    assert "if-none-match" not in route.calls[-1].request.headers


# reporting them


def test_notify_upcoming_reports_each_once(state, client, fake):
    config = _config({"fake": ["chan"]}, notify_upcoming=True)
    write_items(fake, {"chan": [_item("old"), _item("early", 3)]})
    assert run(config, state, client).announced == []

    write_items(fake, {"chan": [_item("old"), _item("early", 3), _item("soon", 2)]})
    result = run(config, state, client)
    assert _uids(result.announced) == ["soon"] and result.updates == []

    assert run(config, state, client).announced == []
    write_items(fake, {"chan": [_item("old"), _item("early", 3), _item("soon", -0.01)]})
    assert _uids(run(config, state, client).updates) == ["soon"]


def test_upcoming_items_arent_reported_without_the_setting(state, client, fake):
    config = _config({"fake": ["chan"]})
    write_items(fake, {"chan": [_item("old")]})
    run(config, state, client)
    write_items(fake, {"chan": [_item("old"), _item("soon", 2)]})

    result = run(config, state, client)

    assert result.announced == [] and len(result.upcoming) == 1
    assert json.loads(json_out.render(result))["upcoming"] == []
    assert "upcoming" not in _terminal(result)


def _announced(state, client, fake):
    config = _config({"fake": ["chan"]}, notify_upcoming=True)
    write_items(fake, {"chan": [_item("old")]})
    run(config, state, client)
    write_items(fake, {"chan": [_item("old"), _item("soon", 2.5)]})
    return run(config, state, client)


def _terminal(result) -> str:
    out = io.StringIO()
    terminal.render(result, console=Console(file=out, width=200, color_system=None))
    return out.getvalue()


def test_the_cli_shows_announced_items_apart(state, client, fake):
    result = _announced(state, client, fake)

    shown = _terminal(result)
    assert "upcoming" in shown and "Item soon" in shown and "in 2d" in shown
    payload = json.loads(json_out.render(result))
    assert payload["counts"]["upcoming"] == 1 and payload["updates"] == []
    (item,) = payload["upcoming"]
    assert item["uid"] == "soon" and "upcoming" in item["tags"]
    feed = rss_out.render(result)
    assert "Upcoming: Item soon" in feed


def test_webhooks_people_read_mark_upcoming_items(state, client, fake):
    (update,) = _announced(state, client, fake).announced
    labels = {("fake", "chan"): "Chan"}

    (ntfy,) = notify.webhook_payloads(Webhook(url="https://ntfy.sh/t", format="ntfy"), [update], labels)
    assert ntfy["message"] == "Upcoming: Item soon"
    (body,) = notify.webhook_payloads(Webhook(url="https://example.com/h", format="json"), [update], labels)
    assert body["updates"][0]["title"] == "Item soon" and "upcoming" in body["updates"][0]["tags"]


def test_upcoming_items_dont_join_a_burst():
    now = _at()
    items = [
        Update(source="youtube", target="c", uid=str(n), title=f"V{n}", url=f"u{n}", published=now - timedelta(hours=n))
        for n in range(4)
    ] + [Update(source="youtube", target="c", uid="s", title="Soon", url="us", tags=(UPCOMING,))]

    assert len(notify.collapsed(items)) == 5


def test_newer_leaves_out_an_announced_release(fake):
    write_items(fake, {"app": [
        {"uid": "2.0", "published": _at(5).isoformat()},
        {"uid": "1.5", "published": _at(-1).isoformat()},
    ]})

    assert [u.version for u in newer("fake", "app", current="1.0")] == ["1.5"]


def test_notify_upcoming_is_a_setting():
    assert parse_config({"sources": {"npm": ["x"]}, "settings": {"notify_upcoming": True}}).notify_upcoming
    assert not parse_config({"sources": {"npm": ["x"]}}).notify_upcoming
    with pytest.raises(ConfigError, match="`settings.notify_upcoming` must be true or false"):
        parse_config({"sources": {"npm": ["x"]}, "settings": {"notify_upcoming": "yes"}})


@respx.mock
def test_the_feed_marks_a_stream_with_no_views_upcoming(client):
    respx.get(url__startswith="https://www.youtube.com/feeds/videos.xml").mock(
        return_value=httpx.Response(200, content=fixture("youtube_feed.xml"))
    )
    source = get_source("youtube")
    (target,) = source.targets(["UCLA_DiR1FfKNvjuUpBHmylQ"])
    tags = {u.uid: u.tags for u in source.fetch(target, client)}

    assert tags["yt:video:yW-VAhqVJok"] == ("video", "upcoming")
    assert [uid for uid, found in tags.items() if "upcoming" in found] == ["yt:video:yW-VAhqVJok"]


@respx.mock
def test_a_feed_with_no_views_anywhere_holds_nothing_back(client):
    feed = fixture("youtube_feed.xml").decode()
    feed = re.sub(r'views="\d+"', 'views="0"', feed)
    respx.get(url__startswith="https://www.youtube.com/feeds/videos.xml").mock(
        return_value=httpx.Response(200, content=feed.encode())
    )
    source = get_source("youtube")
    (target,) = source.targets(["UCLA_DiR1FfKNvjuUpBHmylQ"])

    assert not any("upcoming" in u.tags for u in source.fetch(target, client))


def test_invidious_dates_a_premiere_by_when_it_starts():
    from youpdated.sources.youtube import _invidious_date

    premiere = {"isUpcoming": True, "premiereTimestamp": 1796400000, "published": 1796000000}
    assert _invidious_date(premiere) == datetime.fromtimestamp(1796400000, tz=timezone.utc)
    # every Short has 0
    short = {"isUpcoming": False, "premiereTimestamp": 0, "published": 1796000000}
    assert _invidious_date(short) == datetime.fromtimestamp(1796000000, tz=timezone.utc)
    assert _invidious_date({"isUpcoming": True, "premiereTimestamp": 0, "published": 1796000000}) == (
        datetime.fromtimestamp(1796000000, tz=timezone.utc)
    )


# apps


def test_the_engine_lists_upcoming_items_apart_from_the_inbox(tmp_path, fake):
    engine = Engine(make_config(tmp_path), tmp_path / "state.db")
    write_items(fake, {"alpha": [_item("1.0")], "_labels": {"alpha": "Alpha"}})
    engine("check")
    write_items(fake, {"alpha": [_item("1.0"), _item("2.0", 2, version="2.0")], "_labels": {"alpha": "Alpha"}})

    reply = engine("check")
    assert reply["new"] == 0 and reply["items"] == []

    (item,) = engine("upcoming.list")["items"]
    assert (item["display"], item["version"], item["priority"]) == ("Alpha", "2.0", "normal")
    assert item["due"] == item["published"] and "upcoming" in item["tags"]
    assert item["id"].startswith("u_")


@respx.mock
def test_the_engine_sends_upcoming_items_with_updates_and_minds_the_digest(tmp_path, fake):
    config = make_config(
        tmp_path,
        "notify_upcoming: true\n"
        "notify:\n"
        "  webhooks:\n"
        "    - https://example.com/digest\n"
        "    - {url: https://example.com/now, digest: false}\n",
        entries=("alpha", "beta"),
    )
    digest = respx.post("https://example.com/digest").mock(return_value=httpx.Response(204))
    now = respx.post("https://example.com/now").mock(return_value=httpx.Response(204))
    engine = Engine(config, tmp_path / "state.db")
    write_items(fake, {"alpha": [_item("a0")], "beta": [_item("b0")]})
    engine("check")
    engine("priority.set", source="fake", key="alpha", priority="high")
    engine("settings.set", settings={"digest_time": "18:00"})
    write_items(fake, {
        "alpha": [_item("a0"), _item("a-soon", 2)],
        "beta": [_item("b0"), _item("b1"), _item("b-soon", 2)],
    })

    assert engine("check")["notify_failures"] == []

    # One request with the update and both upcoming items
    assert now.call_count == 1
    sent = json.loads(now.calls.last.request.content)["updates"]
    assert sorted(u["uid"] for u in sent) == ["a-soon", "b-soon", "b1"]
    # Waiting for the digest: only the high priority upcoming item, the rest are held
    assert [u["uid"] for u in json.loads(digest.calls.last.request.content)["updates"]] == ["a-soon"]

    sent = engine("digest.send")

    assert [i["title"] for i in sent["items"]] == ["Item b1"]
    assert [u["uid"] for u in json.loads(digest.calls.last.request.content)["updates"]] == ["b1", "b-soon"]
    assert now.call_count == 1
    assert engine("digest.send")["items"] == [] and digest.call_count == 2


def _digest_engine(tmp_path, fake):
    config = make_config(
        tmp_path,
        "notify_upcoming: true\nnotify:\n  webhooks:\n    - https://example.com/digest\n",
    )
    route = respx.post("https://example.com/digest").mock(return_value=httpx.Response(204))
    engine = Engine(config, tmp_path / "state.db")
    write_items(fake, {"alpha": [_item("a0")]})
    engine("check")
    engine("settings.set", settings={"digest_time": "18:00"})
    write_items(fake, {"alpha": [_item("a0"), _item("a-soon", 2)]})
    engine("check")
    assert route.call_count == 0
    return engine, route


@respx.mock
def test_a_digest_leaves_out_an_upcoming_item_released_since(tmp_path, fake):
    engine, route = _digest_engine(tmp_path, fake)
    write_items(fake, {"alpha": [_item("a0"), _item("a-soon", -0.01)]})
    engine("check")

    engine("digest.send")

    # Only the release, not its notice as well
    sent = json.loads(route.calls.last.request.content)["updates"]
    assert [(u["uid"], "upcoming" in u["tags"]) for u in sent] == [("a-soon", False)]


@respx.mock
def test_turning_the_digest_off_sends_held_upcoming_notices_next_check(tmp_path, fake):
    engine, route = _digest_engine(tmp_path, fake)
    engine("settings.set", settings={"digest_time": None})

    engine("check")

    sent = json.loads(route.calls.last.request.content)["updates"]
    assert [(u["uid"], "upcoming" in u["tags"]) for u in sent] == [("a-soon", True)]
    engine("check")
    assert route.call_count == 1


def test_removing_a_target_drops_its_upcoming_items(tmp_path, fake):
    engine = Engine(make_config(tmp_path, entries=("alpha", "beta")), tmp_path / "state.db")
    write_items(fake, {"alpha": [_item("1.0", 2)], "beta": [_item("3.0", 2)]})
    engine("check")
    assert len(engine("upcoming.list")["items"]) == 2

    assert engine("targets.remove", source="fake", key="beta")["removed"]

    assert [i["target"] for i in engine("upcoming.list")["items"]] == ["alpha"]


def test_hello_offers_upcoming_list(tmp_path):
    assert "upcoming.list" in Engine(tmp_path / "config.yaml", tmp_path / "state.db")("hello")["ops"]
