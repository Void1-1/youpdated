"""Add to Youpdated links in items, for the apps' `add_buttons`"""

from __future__ import annotations

from pathlib import Path

import pytest

from youpdated.addlinks import MAX_ADDS, find_adds, strip_adds
from youpdated.api import add_choices
from youpdated.models import Target
from youpdated.sources.feed import entry_adds, parse_feed
from youpdated.sources.git import _forgejo_release, _github_release, _gitlab_release

from .fake_source import write_items
from .test_api import Engine, item, make_config

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    "text, adds",
    [
        ("youpdated://add?url=https%3A%2F%2Fgithub.com%2Fa%2Fb", ("https://github.com/a/b",)),
        ("youpdated://add?url=https://example.com/feed?x=1&y=2", ("https://example.com/feed?x=1&y=2",)),
        ("YOUPDATED:add?url=express", ("express",)),
        ("youpdated://add?from=readme&url=express", ("express",)),
        ("[Follow us](youpdated://add?url=https://github.com/a/b){ .cli }", ("https://github.com/a/b",)),
        ("Follow youpdated://add?url=express.", ("express",)),
        ("(see youpdated://add?url=express)", ("express",)),
        ("<youpdated://add?url=express>", ("express",)),
        ("**youpdated://add?url=express**", ("express",)),
        ('<a href="youpdated://add?url=https://example.com/f?a=1&amp;b=2">Add</a>', ("https://example.com/f?a=1&b=2",)),
        # The docs site's page
        (
            "[![Add to Youpdated](https://void1-1.github.io/youpdated/assets/badges/add-to-youpdated.svg)]"
            "(https://void1-1.github.io/youpdated/add/#url=https%3A%2F%2Fgithub.com%2Fowner%2Frepo)",
            ("https://github.com/owner/repo",),
        ),
        ("https://void1-1.github.io/youpdated/add/index.html#url=my+app", ("my app",)),
        ("youpdated://add?url=b youpdated://add?url=a youpdated://add?url=b", ("b", "a")),
    ],
)
def test_finds_what_each_link_adds(text, adds):
    assert find_adds(text) == adds


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "Add it with youpdated add express",
        "youpdated://open",
        "youpdated://check?url=express",
        "youpdated://add",
        "youpdated://add?url=",
        "youpdated://add?url=%20%20",
        "youpdated://add?name=express",
        "https://void1-1.github.io/youpdated/add/",
        "https://void1-1.github.io/youpdated/add/#name=express",
        "https://example.com/youpdated/add/#url=express",
        "http://void1-1.github.io/youpdated/add/#url=express",
        "youpdated://add?url=express%E2%80%AEtxt.exe",
        "youpdated://add?url=a%0Ab",
        "youpdated://add?url=" + "a" * 2001,
    ],
)
def test_finds_nothing_in(text):
    assert find_adds(text) == ()


def test_keeps_only_the_first_few():
    text = " ".join(f"youpdated://add?url=a{n}" for n in range(10))
    assert find_adds(text) == tuple(f"a{n}" for n in range(MAX_ADDS))


def test_a_feed_only_looks_when_asked():
    content = (FIXTURES / "youpdated_news.xml").read_bytes()

    assert all(u.adds == () for u in parse_feed(content, source="feed", target="t"))
    found = {u.title: u.adds for u in parse_feed(content, source="feed", target="t", add_links=True)}

    assert found["Add to Youpdated buttons"] == ("https://github.com/Void1-1/youpdated",)
    assert found["Youpdated has a news page"] == ("https://void1-1.github.io/youpdated/news.xml",)
    assert found["Youpdated v0.7.0, the final beta"] == ()


def test_a_feed_body_is_read_before_sanitizing_empties_its_youpdated_hrefs():
    content = (
        b'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title><item><title>a</title>'
        b"<guid>a</guid><description>&lt;p&gt;&lt;a href=&quot;youpdated://add?url=express&quot;&gt;"
        b"Add&lt;/a&gt;&lt;/p&gt;</description></item></channel></rss>"
    )
    (update,) = parse_feed(content, source="feed", target="t", add_links=True)
    assert update.adds == ("express",)
    assert update.body is None
    (off,) = parse_feed(content, source="feed", target="t")
    assert off.body == "Add"


@pytest.mark.parametrize(
    "text, left",
    [
        ('<p>Follow us: <a href="youpdated://add?url=a">Add to Youpdated</a></p>', "<p>Follow us: </p>"),
        ('<a class="b" href="https://void1-1.github.io/youpdated/add/#url=b"><img alt="Add"></a> next', " next"),
        ("New [Add to Youpdated](youpdated://add?url=https://x/y){ .cli } here", "New  here"),
        (
            "[![Add to Youpdated](https://void1-1.github.io/youpdated/assets/badges/add-to-youpdated.svg)]"
            "(https://void1-1.github.io/youpdated/add/#url=https%3A%2F%2Fgithub.com%2Fo%2Fr)",
            "",
        ),
        ("<youpdated://add?url=express>", ""),
        ("Follow youpdated://add?url=express. Thanks (or youpdated://add?url=x)", "Follow . Thanks (or )"),
        ('<a href="https://example.com">Site</a>', '<a href="https://example.com">Site</a>'),
    ],
)
def test_the_text_leaves_out_what_the_buttons_show(text, left):
    assert strip_adds(text) == left


def test_a_feedparser_entry_has_only_what_sanitizing_left():
    entry = {"summary": '<a href="">Add</a> https://void1-1.github.io/youpdated/add/#url=express'}
    assert entry_adds(entry) == ("express",)


@pytest.mark.parametrize("on", [False, True])
def test_git_release_notes(on):
    target = Target(source="git", key="github.com/a/b", add_links=on)
    notes = "## New\n\n[Add to Youpdated](youpdated://add?url=https://github.com/a/plugin)"
    expected = ("https://github.com/a/plugin",) if on else ()

    github = _github_release("git", target, {"id": 1, "tag_name": "v1", "body": notes})
    gitlab = _gitlab_release("git", target, "https://gitlab.com/a/b", {"tag_name": "v1", "description": notes})
    forgejo = _forgejo_release("git", target, "https://codeberg.org/a/b", {"tag_name": "v1", "body": notes})

    for update in (github, gitlab, forgejo):
        assert update is not None and update.adds == expected
        assert update.body == ("## New" if on else "## New\n[Add to Youpdated](youpdated://add?url=https://github.com/a/plugin)")


@pytest.mark.parametrize(
    "value, choice",
    [
        ("https://github.com/lumen/plugins", ("git", "github.com/lumen/plugins", "lumen/plugins")),
        ("https://pypi.org/project/youpdated-scanning/", ("pypi", "youpdated-scanning", "youpdated-scanning")),
        ("https://lumen.example/blog/feed.xml", ("feed", "https://lumen.example/blog/feed.xml", "lumen.example/blog/feed.xml")),
        ("express", (None, None, "express")),
        ("not a thing to follow", (None, None, "not a thing to follow")),
    ],
)
def test_what_each_link_follows_is_worked_out_without_fetching(value, choice):
    (found,) = add_choices([value], {})
    assert (found["source"], found["key"], found["display"]) == choice
    assert found["value"] == value


def test_a_followed_links_name_is_the_one_it_was_fetched_with():
    (found,) = add_choices(["https://github.com/lumen/plugins"], {"git:github.com/lumen/plugins": "Lumen Plugins"})
    assert found["display"] == "Lumen Plugins"


@pytest.fixture
def engine(tmp_path, fake):
    return Engine(make_config(tmp_path), tmp_path / "state.db")


BODY = "Our plugin has its own releases: youpdated://add?url=https://github.com/a/plugin"


def test_off_by_default(engine, fake):
    assert engine("settings.get")["settings"]["add_buttons"] is False
    write_items(fake, {"alpha": [item("1.1", body=BODY)]})

    (baseline,) = engine("check")["items"]

    assert baseline["adds"] == []
    assert baseline["body"] == BODY


def test_a_check_finds_them_while_it_is_on(engine, fake):
    engine("settings.set", settings={"add_buttons": True})
    write_items(fake, {"alpha": [item("1.1", body=BODY)]})
    engine("check")
    write_items(fake, {"alpha": [item("1.1", body=BODY), item("1.2", body=BODY), item("1.3")]})

    reply = engine("check")

    plugin = {"value": "https://github.com/a/plugin", "source": "git", "key": "github.com/a/plugin", "display": "a/plugin"}
    adds = {i["title"]: i["adds"] for i in reply["items"]}
    assert adds == {"alpha 1.2": [plugin], "alpha 1.3": []}
    listed = {i["title"]: i["adds"] for i in engine("inbox.list")["items"]}
    assert listed["alpha 1.1"] == [plugin]
    assert listed["alpha 1.2"] == [plugin]


def test_turning_it_off_forgets_them(engine, fake):
    engine("settings.set", settings={"add_buttons": True})
    write_items(fake, {"alpha": [item("1.1", body=BODY)]})
    engine("check")

    engine("settings.set", settings={"add_buttons": False})

    (listed,) = engine("inbox.list")["items"]
    assert listed["adds"] == []
    engine("check")
    assert engine("inbox.list")["items"][0]["adds"] == []


def test_deleting_an_item_deletes_its_adds(engine, fake):
    engine("settings.set", settings={"add_buttons": True})
    write_items(fake, {"alpha": [item("1.1", body=BODY)]})
    (baseline,) = engine("check")["items"]

    engine("inbox.delete", ids=[baseline["id"]])

    with engine._history() as state:
        assert state.cache_items("app", "adds:") == {}
