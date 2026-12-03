"""Sources whose items have no versions"""

from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx
from rich.console import Console

from youpdated import notify
from youpdated.config import ConfigError, PrivacyConfig, Webhook, parse_config
from youpdated.models import BURST, TitleRules, Update, is_burst
from youpdated.render import json_out, terminal
from youpdated.runner import GAP_MIN, build_targets, rule_warnings, run
from youpdated.sources.base import is_versioned, item_noun
from youpdated.versions import VersionRules, version_in_title

from .conftest import fixture, get_source
from .fake_source import write_items
from .test_api import Engine, engine, make_config  # noqa: F401  (engine is a fixture)


def _config(sources, **extra):
    config = parse_config({"sources": sources, **extra})
    config.privacy = PrivacyConfig(jitter=(0.0, 0.0), concurrency=1)
    return config


def _post(uid, minutes=0, **extra):
    """A fake item without a version, ``minutes`` old"""
    when = datetime(2026, 11, 1, tzinfo=timezone.utc) - timedelta(minutes=minutes)
    return {"uid": uid, "title": f"Post {uid}", "version": None, "published": when.isoformat(), **extra}


# which sources


def test_videos_and_news_posts_have_no_versions():
    assert not is_versioned(get_source("youtube"))
    assert not is_versioned(get_source("steam"))
    # a post whose title names a version has it
    assert is_versioned(get_source("feed"))
    assert is_versioned(get_source("npm"))


def test_items_are_named_by_their_source():
    assert item_noun(get_source("youtube")) == "video"
    assert item_noun(get_source("youtube"), 12) == "videos"
    assert item_noun(get_source("steam"), 2) == "posts"
    assert item_noun(get_source("npm"), 3) == "updates"
    assert item_noun(None) == "update"


# warning when `versions:` does nothing


def test_versions_on_a_channel_warn():
    config = parse_config({"sources": {"youtube": [{"channel": "@x", "versions": {"bump": "major"}}]}})

    (warning,) = rule_warnings(config)
    assert warning.startswith("sources.youtube: videos have no versions to compare, so `versions:` on @x does nothing.")
    assert "`ignore:` or `titles:`" in warning
    assert "versions: {from: title}" in warning


def test_installed_on_a_steam_game_warns():
    config = parse_config({"sources": {"steam": [{"appid": 570, "installed": "7.36"}]}})

    (warning,) = rule_warnings(config)
    assert "posts have no versions to compare, so `installed:` on 570 does nothing" in warning


def test_the_sources_own_versions_warn_but_every_sources_dont():
    config = parse_config({
        "sources": {"youtube": ["@x"], "npm": ["react"]},
        "versions": {"youtube": {"min": 2}},
    })
    (warning,) = rule_warnings(config)
    assert "`versions.youtube`" in warning

    config = parse_config({
        "sources": {"youtube": ["@x"], "npm": ["react"]},
        "versions": {"*": {"bump": "major"}},
    })
    assert rule_warnings(config) == []


def test_reading_versions_from_titles_silences_the_warning():
    entry = {"channel": "@x", "versions": {"bump": "major", "from": "title"}}
    assert rule_warnings(parse_config({"sources": {"youtube": [entry]}})) == []

    config = parse_config({
        "sources": {"youtube": [{"channel": "@x", "versions": {"bump": "major"}}]},
        "versions": {"youtube": {"from": "title"}},
    })
    assert rule_warnings(config) == []

    # `from:` for every source
    config = parse_config({
        "sources": {"youtube": [{"channel": "@x", "versions": {"bump": "major"}}]},
        "versions": {"*": {"from": "title"}, "youtube": {"min": 2}},
    })
    assert rule_warnings(config) == []


def test_the_sources_versions_warn_only_for_entries_without_from():
    reading = {"channel": "@a", "versions": {"from": "title"}}
    config = parse_config({
        "sources": {"youtube": [reading, "@b"]},
        "versions": {"youtube": {"bump": "minor"}},
    })
    (warning,) = rule_warnings(config)
    assert "`versions.youtube` on entries without `from:` does nothing" in warning

    # Every entry reads one, so the source's rules all work
    config = parse_config({
        "sources": {"youtube": [reading]},
        "versions": {"youtube": {"bump": "minor"}},
    })
    assert rule_warnings(config) == []


def test_versioned_sources_never_warn():
    config = parse_config({"sources": {"npm": [{"package": "react", "versions": {"bump": "major"}}]}})
    assert rule_warnings(config) == []


# `versions: {from:}`


@pytest.mark.parametrize(
    "title, version",
    [
        ("Update 1.4 trailer", "1.4"),
        ("Patch 12 is out", "12"),
        ("Hotfix #3", "3"),
        ("v7 devlog", "7"),
        ("Version 2.0.1-beta notes", "2.0.1-beta"),
        ("A day at the studio", None),
        ("", None),
        # a date is not a version: as the highest one seen, it would hold back every later bump
        ("Recap 2025.12", None),
        ("Patch 2026", None),
        ("Dev diary 12.05.2026", None),
        ("2026.01 recap: Update 2.1", "2.1"),
        ("Update 3 - March 2026", "3"),
    ],
)
def test_a_title_names_its_version(title, version):
    assert version_in_title(title) == version


def test_a_dated_title_doesnt_hold_back_a_bump(state, client, fake):
    config = _config({"fake": [{"name": "chan", "versions": {"bump": "major", "from": "title"}}]})
    write_items(fake, {"chan": [_post("a", 30, title="Update 1.0"), _post("b", 20, title="Recap 2025.12")]})
    run(config, state, client)

    write_items(fake, {"chan": [_post("c", title="Update 2.0")]})

    assert [u.uid for u in run(config, state, client).updates] == ["c"]


def test_a_pattern_finds_the_version_by_its_first_group():
    assert version_in_title("Season 3 Episode 4", r"Season (\d+)") == "3"
    assert version_in_title("S3E4", r"\d+") == "3"
    assert version_in_title("Nothing here", r"Season (\d+)") is None


def test_a_pattern_with_alternatives_takes_the_group_that_matched():
    pattern = r"Flight (\d+)|Patch (\d+)"
    assert version_in_title("Flight 9 recap", pattern) == "9"
    assert version_in_title("Patch 7 notes", pattern) == "7"
    assert version_in_title("Patch notes", r"Patch(?: (\d+))?") is None


def test_from_parses_title_or_a_pattern():
    config = parse_config({
        "sources": {"youtube": ["@x"]},
        "versions": {"youtube": {"from": " Title "}, "steam": {"from": r"Update (\d+)"}},
    })
    assert config.versions == {"youtube": {"from": "title"}, "steam": {"from": r"Update (\d+)"}}


@pytest.mark.parametrize("value", ["", 3, ["title"], "Update (\\d+"])
def test_a_bad_from_is_an_error(value):
    with pytest.raises(ConfigError, match=r"versions\.youtube\.from"):
        parse_config({"sources": {"youtube": ["@x"]}, "versions": {"youtube": {"from": value}}})


def test_from_gives_only_items_without_a_version_one():
    rules = VersionRules(read_from="title")
    plain = Update(source="s", target="t", uid="1", title="Update 1.4", url="")
    own = Update(source="s", target="t", uid="2", title="Update 1.4", url="", version="9.0")

    read = rules.read([plain, own])
    assert [u.version for u in read] == ["1.4", "9.0"]
    assert VersionRules().read([plain]) == [plain]


def test_bump_works_on_versions_read_from_titles(state, client, fake):
    config = _config({"fake": [{"name": "chan", "versions": {"bump": "major", "from": "title"}}]})
    write_items(fake, {"chan": [_post("a", title="Update 1.0")]})
    run(config, state, client)

    write_items(fake, {"chan": [
        _post("a", 30, title="Update 1.0"),
        _post("b", 20, title="Update 1.1 trailer"),
        _post("c", 10, title="Update 2.0 is here"),
        _post("d", title="Behind the scenes"),
    ]})
    reported = run(config, state, client).updates

    # 1.1 is no major bump, and a title without a version passes as before
    assert sorted(u.uid for u in reported) == ["c", "d"]
    assert next(u for u in reported if u.uid == "c").version == "2.0"


def test_filters_set_keeps_a_from_it_doesnt_edit(tmp_path, fake):
    config = make_config(tmp_path, entries=("{name: alpha, versions: {from: title}}",))
    engine = Engine(config, tmp_path / "state.db")

    engine("filters.set", source="fake", key="alpha", match=[], skip_prereleases=False, bump="major", min=None)

    assert "versions: {bump: major, from: title}" in config.read_text()


# `titles:`


def test_titles_parse_and_reach_the_target():
    config = parse_config({"sources": {"youtube": [
        {"channel": "@x", "titles": {"match": "*Devlog*", "ignore": ["*#shorts*", "*live*"]}},
    ]}})
    (target,), errors = build_targets(config)

    assert errors == []
    assert target.titles == TitleRules(match=("*devlog*",), ignore=("*#shorts*", "*live*"))
    assert "title:*devlog*" in target.drop_rules
    assert "title-ignore:*#shorts*" in target.drop_rules


@pytest.mark.parametrize(
    "titles, message",
    [
        ("*devlog*", "must be a mapping"),
        ({"skip": "*x*"}, "unknown `titles` option"),
        ({"match": [""]}, "must be a pattern"),
    ],
)
def test_bad_titles_fail_only_their_entry(titles, message):
    config = parse_config({"sources": {"youtube": [{"channel": "@x", "titles": titles}, "@y"]}})
    (target,), (error,) = build_targets(config)

    assert target.key == "@y"
    assert message in error.message


def test_titles_match_in_any_case():
    rules = TitleRules.from_parts({"match": ("*DEVLOG*",), "ignore": ("*#Shorts*",)})

    assert rules.keeps("Devlog 12: new maps")
    assert not rules.keeps("Devlog 13 #shorts")
    assert not rules.keeps("A trailer")
    assert TitleRules().keeps("anything")


def test_titles_drop_items_as_ignore_does(state, client, fake):
    config = _config({"fake": [{"name": "chan", "titles": {"ignore": "*#shorts*"}}]})
    write_items(fake, {"chan": [_post("a")]})
    run(config, state, client)

    write_items(fake, {"chan": [_post("a", 20), _post("b", 10, title="Quick one #Shorts"), _post("c")]})
    result = run(config, state, client)

    assert [u.uid for u in result.updates] == ["c"]
    assert result.ignored == 1


# older items may be missing


def test_a_list_that_is_all_new_may_be_missing_some(state, client, fake):
    config = _config({"fake": ["chan", "calm"]})
    write_items(fake, {"chan": [_post("old")], "calm": [_post("x")]})
    run(config, state, client)

    write_items(fake, {
        "chan": [_post(str(n), n) for n in range(GAP_MIN)],
        # one new beside one seen: nothing went missing
        "calm": [_post("x", 60)] + [_post(f"y{n}", n) for n in range(GAP_MIN)],
    })
    result = run(config, state, client)

    assert result.gaps == {("fake", "chan"): GAP_MIN}
    assert '"gaps": [\n    {\n      "source": "fake",\n      "key": "chan",\n      "new": 5' in json_out.render(result)
    assert f"{GAP_MIN}+ new: older updates may be missing" in _terminal(result)


def test_a_short_list_or_a_first_check_has_no_gap(state, client, fake):
    config = _config({"fake": ["chan"]})
    write_items(fake, {"chan": [_post(str(n), n) for n in range(GAP_MIN)]})
    assert run(config, state, client).gaps == {}

    write_items(fake, {"chan": [_post(f"new{n}", n) for n in range(GAP_MIN - 1)]})
    assert run(config, state, client).gaps == {}


# bursts


def _updates(count, target="chan", version=None):
    return [
        Update(
            source="youtube",
            target=target,
            uid=f"{target}{n}",
            title=f"Video {n}",
            url=f"https://www.youtube.com/watch?v={target}{n}",
            published=datetime(2026, 11, 1, tzinfo=timezone.utc) - timedelta(hours=n),
            version=version,
            tags=("video",),
        )
        for n in range(count)
    ]


def test_a_burst_is_many_items_without_versions():
    assert is_burst(_updates(BURST))
    assert not is_burst(_updates(BURST - 1))
    assert not is_burst(_updates(BURST, version="1.0"))


def _terminal(result, verbose=False) -> str:
    out = io.StringIO()
    terminal.render(result, Console(file=out, width=200, color_system=None), verbose=verbose)
    return out.getvalue()


def test_the_terminal_shows_a_burst_as_one_line():
    from youpdated.runner import RunResult

    updates = _updates(12) + _updates(2, target="calm")
    result = RunResult(updates=updates, targets=[])

    shown = _terminal(result)
    assert "12 new videos, newest: Video 0" in shown
    assert "Video 5" not in shown
    assert "calm1" in shown
    assert "Video 5" in _terminal(result, verbose=True)


def test_webhooks_people_read_get_a_burst_as_one_line():
    updates = _updates(12) + _updates(1, target="calm")
    labels = {("youtube", "chan"): "Chan", ("youtube", "calm"): "Calm"}

    (slack,) = notify.webhook_payloads(Webhook(url="https://hooks.slack.com/x", format="slack"), updates, labels)
    lines = slack["text"].splitlines()
    assert lines[0] == "*13 new updates*"
    assert lines[1].endswith("|Chan: 12 new videos, newest: Video 0>")
    assert len(lines) == 3

    (discord,) = notify.webhook_payloads(
        Webhook(url="https://discord.com/api/webhooks/1/x", format="discord"), updates, labels
    )
    assert discord["content"] == "13 new updates"
    assert len(discord["embeds"]) == 2

    ntfy = notify.webhook_payloads(Webhook(url="https://ntfy.sh/topic", format="ntfy"), _updates(12), labels)
    assert ntfy == [{
        "topic": "topic",
        "title": "Chan",
        "message": "12 new videos, newest: Video 0",
        "click": "https://www.youtube.com/watch?v=chan0",
    }]


def test_json_webhooks_still_get_every_item():
    (payload,) = notify.webhook_payloads(
        Webhook(url="https://example.com/hook", format="json"), _updates(12), {}
    )
    assert payload["count"] == 12
    assert len(payload["updates"]) == 12


# YouTube tags


@respx.mock
def test_the_feed_tags_shorts(client):
    respx.get(url__startswith="https://www.youtube.com/feeds/videos.xml").mock(
        return_value=httpx.Response(200, content=fixture("youtube_feed.xml"))
    )
    source = get_source("youtube")
    (target,) = source.targets(["UCLA_DiR1FfKNvjuUpBHmylQ"])
    tags = {u.uid: u.tags for u in source.fetch(target, client)}

    assert tags["yt:video:myZ9kn9MIWQ"] == ("video", "short")
    assert tags["yt:video:I_GUQdY01b0"] == ("video",)


def test_invidious_tags_live_and_upcoming_videos():
    from youpdated.sources.youtube import _invidious_tags

    assert _invidious_tags({"liveNow": True}) == ("video", "live")
    assert _invidious_tags({"isUpcoming": True, "premiereTimestamp": 1}) == ("video", "upcoming")
    assert _invidious_tags({"liveNow": False, "isUpcoming": "yes"}) == ("video",)


# the apps


def test_target_rows_say_whether_items_have_versions(tmp_path, fake):
    config = make_config(tmp_path)
    config.write_text(config.read_text() + "  youtube:\n    - '@x'\n", encoding="utf-8")
    rows = {row["source"]: row for row in Engine(config, tmp_path / "state.db")("targets.list")["targets"]}

    assert (rows["youtube"]["versioned"], rows["youtube"]["noun"]) == (False, "video")
    assert (rows["fake"]["versioned"], rows["fake"]["noun"]) == (True, "update")


@pytest.mark.parametrize("where", ["entry", "source", "every source"])
def test_a_target_reading_versions_from_titles_is_versioned(tmp_path, where):
    config = make_config(tmp_path)
    reads = "{from: title}"
    entry = f"    - {{channel: '@x', versions: {reads}}}\n" if where == "entry" else "    - '@x'\n"
    rules = {"source": f"versions:\n  youtube: {reads}\n", "every source": f"versions:\n  '*': {reads}\n"}
    config.write_text(
        rules.get(where, "") + config.read_text() + "  youtube:\n" + entry + "    - '@y'\n" * (where == "entry"),
        encoding="utf-8",
    )
    rows = {row["key"]: row for row in Engine(config, tmp_path / "state.db")("targets.list")["targets"]}

    assert rows["@x"]["versioned"] is True and rows["@x"]["noun"] == "video"
    if where == "entry":
        assert rows["@y"]["versioned"] is False


@respx.mock
def test_preview_says_a_channel_has_no_versions_even_when_its_fetch_fails(tmp_path):
    respx.get(url__startswith="https://").mock(return_value=httpx.Response(503))
    engine = Engine(tmp_path / "config.yaml", tmp_path / "state.db")

    reply = engine("targets.preview", value="UCLA_DiR1FfKNvjuUpBHmylQ", source="youtube")

    assert reply["fetch_error"] and reply["newest"] is None
    assert reply["versioned"] is False


def test_preview_of_a_package_is_versioned(engine, fake):
    write_items(fake, {"down": "fail"})
    assert engine("targets.preview", value="down", source="fake")["versioned"] is True


def _channel_engine(tmp_path, entry="    - '@x'\n", rules=""):
    config = make_config(tmp_path)
    config.write_text(rules + config.read_text() + "  youtube:\n" + entry, encoding="utf-8")
    return config, Engine(config, tmp_path / "state.db")


def test_filters_offer_a_channels_tags_to_skip(tmp_path):
    _, engine = _channel_engine(tmp_path, "    - {channel: '@x', ignore: [short]}\n")

    reply = engine("filters.get", source="youtube", key="@x")

    assert reply["skip_tags"] == [
        {"tag": "short", "skipped": True, "inherited": False},
        {"tag": "upcoming", "skipped": False, "inherited": False},
    ]


def test_filters_set_writes_the_skipped_tags_to_ignore(tmp_path):
    config, engine = _channel_engine(tmp_path, "    - {channel: '@x', ignore: [short, live]}\n")

    reply = engine(
        "filters.set", source="youtube", key="@x", match=[], skip_prereleases=False, bump="any",
        skip_tags=["upcoming"],
    )

    assert [t["tag"] for t in reply["skip_tags"] if t["skipped"]] == ["upcoming"]
    assert engine("filters.get", source="youtube", key="@x")["skip_tags"][0]["skipped"] is False
    assert "live" in config.read_text() and "short" not in config.read_text()


def test_filters_set_without_skip_tags_leaves_them(tmp_path):
    config, engine = _channel_engine(tmp_path, "    - {channel: '@x', ignore: [short]}\n")

    engine("filters.set", source="youtube", key="@x", match=[], skip_prereleases=False, bump="any")

    assert "short" in config.read_text()


def test_a_source_wide_skip_is_inherited_not_written(tmp_path):
    config, engine = _channel_engine(tmp_path, rules="ignore:\n  youtube: [upcoming]\n")

    reply = engine(
        "filters.set", source="youtube", key="@x", match=[], skip_prereleases=False, bump="any",
        skip_tags=["upcoming"],
    )

    assert {"tag": "upcoming", "skipped": True, "inherited": True} in reply["skip_tags"]
    assert "'@x'" in config.read_text()


def test_filters_set_refuses_a_tag_it_doesnt_offer(tmp_path):
    _, engine = _channel_engine(tmp_path)

    reply = engine(
        "filters.set", source="youtube", key="@x", match=[], skip_prereleases=False, bump="any",
        skip_tags=["video"],
    )

    assert reply["error"]["code"] == "bad_request" and "can't skip video" in reply["error"]["message"]


def test_a_package_offers_no_tags(engine):
    assert engine("filters.get", source="fake", key="alpha")["skip_tags"] == []


def test_sources_offer_tags_every_fetch_path_sets():
    from youpdated.registry import get_source as registered
    from youpdated.sources.base import skip_tags

    assert skip_tags(registered("youtube")) == ("short", "upcoming")
    assert skip_tags(registered("steam")) == ("upcoming",)
    assert skip_tags(registered("feed")) == ("upcoming",)
    assert skip_tags(registered("npm")) == ()
