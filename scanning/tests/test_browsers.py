"""The browsers scanner, against Chrome's and Brave's real Info.plist files, and the ChannelPrefs.framework binary of a
Firefox build for macOS (Firefox 161.0.1's, from the release channel)"""

from __future__ import annotations

import os
import plistlib
import shutil
from pathlib import Path

import pytest

from youpdated.importers import Found
from youpdated_scanning.browsers import CHANNEL_PREFS, BrowsersScanner, comparable, desktop_dirs, firefox_channel, macho_cstrings

FIXTURES = Path(__file__).parent / "fixtures" / "browsers"


def install(where: Path, name: str, plist: str, bundle_id: str | None = None) -> Path:
    """``where/name.app`` with the fixture ``plist``, its bundle id changed to ``bundle_id``"""
    app = where / f"{name}.app"
    (app / "Contents").mkdir(parents=True)
    if bundle_id is None:
        shutil.copyfile(FIXTURES / plist, app / "Contents" / "Info.plist")
    else:
        info = plistlib.loads((FIXTURES / plist).read_bytes())
        info["CFBundleIdentifier"] = bundle_id
        (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    return app


def mac(tmp_path: Path) -> list:
    return list(BrowsersScanner([tmp_path], platform="darwin").scan())


def compiled_channel(app: Path, channel: str) -> None:
    """``app`` built for ``channel``, as Firefox for macOS records it: the one string of its ChannelPrefs.framework"""
    binary = (FIXTURES / "ChannelPrefs").read_bytes()
    assert len(channel) <= len("release")
    (app / CHANNEL_PREFS).parent.mkdir(parents=True)
    (app / CHANNEL_PREFS).write_bytes(binary.replace(b"release\0", channel.encode().ljust(8, b"\0")))


def test_chrome_and_brave_by_bundle_id(tmp_path):
    chrome = install(tmp_path, "Google Chrome", "Chrome.plist")
    install(tmp_path, "Brave Browser", "Brave.plist")
    finds = mac(tmp_path)
    assert [(item.source, item.entry, item.name, item.version) for item in finds] == [
        ("browser", "brave", "Brave", "1.100.59"),
        ("browser", "chrome", "Google Chrome", "158.0.8127.37"),
    ]
    assert finds[1].where == chrome.resolve()


def test_each_channel_by_its_bundle_id(tmp_path):
    install(tmp_path, "Google Chrome Beta", "Chrome.plist", "com.google.Chrome.beta")
    install(tmp_path, "Google Chrome Canary", "Chrome.plist", "com.google.Chrome.canary")
    install(tmp_path, "Brave Browser Nightly", "Brave.plist", "com.brave.Browser.nightly")
    install(tmp_path, "Microsoft Edge Dev", "Chrome.plist", "com.microsoft.edgemac.Dev")
    assert [(item.entry, item.name, item.version) for item in mac(tmp_path)] == [
        ({"browser": "brave", "channel": "nightly"}, "Brave Nightly", "1.100.59"),
        ({"browser": "chrome", "channel": "beta"}, "Google Chrome Beta", "158.0.8127.37"),
        ({"browser": "chrome", "channel": "canary"}, "Google Chrome Canary", "158.0.8127.37"),
        ({"browser": "edge", "channel": "dev"}, "Microsoft Edge Dev", "158.0.8127.37"),
    ]


def test_a_channel_beside_stable_is_found_too(tmp_path):
    install(tmp_path, "Google Chrome", "Chrome.plist")
    install(tmp_path, "Google Chrome Beta", "Chrome.plist", "com.google.Chrome.beta")
    # in the order of the apps' names
    assert [item.entry for item in mac(tmp_path)] == [{"browser": "chrome", "channel": "beta"}, "chrome"]


def test_firefox_by_its_channel(tmp_path):
    app = install(tmp_path, "Firefox", "Chrome.plist", "org.mozilla.firefox")
    (item,) = mac(tmp_path)
    assert item.entry == "firefox"
    prefs = app / "Contents" / "Resources" / "defaults" / "pref"
    prefs.mkdir(parents=True)
    (prefs / "channel-prefs.js").write_text('pref("app.update.channel", "beta");\n', encoding="utf-8")
    assert firefox_channel(app) == "beta"
    # A beta's bundle version is the release it leads to, so it isn't installed:
    assert [(item.entry, item.name, item.version) for item in mac(tmp_path)] == [
        ({"browser": "firefox", "channel": "beta"}, "Firefox Beta", None)
    ]
    (prefs / "channel-prefs.js").write_text("pref('app.update.channel', 'release');\n", encoding="utf-8")
    assert [item.entry for item in mac(tmp_path)] == ["firefox"]
    # a build of your own
    (prefs / "channel-prefs.js").write_text("pref('app.update.channel', 'default');\n", encoding="utf-8")
    assert mac(tmp_path) == []


def test_firefox_for_macos_by_its_compiled_channel(tmp_path):
    assert macho_cstrings((FIXTURES / "ChannelPrefs").read_bytes()) == [b"release", b"", b"release", b""]
    app = install(tmp_path, "Firefox", "Chrome.plist", "org.mozilla.firefox")
    compiled_channel(app, "release")
    assert firefox_channel(app) == "release"
    assert [(item.entry, item.version) for item in mac(tmp_path)] == [("firefox", "158.0.8127.37")]

    (app / CHANNEL_PREFS).unlink()
    (app / CHANNEL_PREFS).parent.rmdir()
    compiled_channel(app, "esr")
    # 140.6.0 compares with the source's 140.6.0esr
    assert [(item.entry, item.name, item.version) for item in mac(tmp_path)] == [
        ({"browser": "firefox", "channel": "esr"}, "Firefox ESR", "158.0.8127.37")
    ]


def test_firefox_developer_edition_and_nightly(tmp_path):
    install(tmp_path, "Firefox Developer Edition", "Chrome.plist", "org.mozilla.firefoxdeveloperedition")
    nightly = install(tmp_path, "Firefox Nightly", "Chrome.plist", "org.mozilla.nightly")
    compiled_channel(nightly, "nightly")
    assert [(item.entry, item.name, item.version) for item in mac(tmp_path)] == [
        ({"browser": "firefox", "channel": "dev"}, "Firefox Developer Edition", None),
        ({"browser": "firefox", "channel": "nightly"}, "Firefox Nightly", "158.0.8127.37"),
    ]


def test_no_compiled_channel_in_what_isnt_a_mach_o(tmp_path):
    binary = (FIXTURES / "ChannelPrefs").read_bytes()
    assert macho_cstrings(binary[:4096]) == []
    assert macho_cstrings(b"pref('app.update.channel', 'beta');") == []
    app = install(tmp_path, "Firefox", "Chrome.plist", "org.mozilla.firefox")
    (app / CHANNEL_PREFS).parent.mkdir(parents=True)
    (app / CHANNEL_PREFS).write_bytes(b"\xca\xfe\xba\xbe\0\0")
    assert firefox_channel(app) is None
    assert [item.entry for item in mac(tmp_path)] == ["firefox"]


def test_two_copies_are_one_find(tmp_path):
    install(tmp_path / "a", "Google Chrome", "Chrome.plist")
    install(tmp_path / "b", "Google Chrome", "Chrome.plist")
    assert len(list(BrowsersScanner([tmp_path / "a", tmp_path / "b"], platform="darwin").scan())) == 1


def test_linux_by_desktop_file(tmp_path):
    shared = tmp_path / "share" / "applications"
    shared.mkdir(parents=True)
    for name in ("google-chrome.desktop", "google-chrome-unstable.desktop", "firefox_firefox.desktop", "firefox-esr.desktop", "code.desktop"):
        (shared / name).write_text("[Desktop Entry]\n", encoding="utf-8")
    finds = list(BrowsersScanner([shared], platform="linux").scan())
    assert [(item.entry, item.name, item.version, item.where) for item in finds] == [
        ("chrome", "Google Chrome", None, None),
        ({"browser": "chrome", "channel": "dev"}, "Google Chrome Dev", None, None),
        ("firefox", "Firefox", None, None),
        ({"browser": "firefox", "channel": "esr"}, "Firefox ESR", None, None),
    ]


def test_desktop_dirs_follow_xdg(monkeypatch, tmp_path):
    for path in ("home/applications", "a/applications", "b"):
        (tmp_path / path).mkdir(parents=True)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_DATA_DIRS", os.pathsep.join(str(tmp_path / name) for name in "aba"))
    assert desktop_dirs() == [tmp_path / "home" / "applications", tmp_path / "a" / "applications"]


@pytest.mark.parametrize("platform, available", [("darwin", True), ("linux", True), ("win32", False)])
def test_not_on_windows_where_winget_finds_them(platform, available):
    assert BrowsersScanner(platform=platform).available() is available


def test_every_find_is_one_the_browser_source_reads(tmp_path):
    from youpdated_scanning.browsers import BUNDLE_IDS, DESKTOP_FILES

    for bundle_id in BUNDLE_IDS:
        install(tmp_path / "mac", bundle_id, "Chrome.plist", bundle_id)
    for channel in ("beta", "esr"):
        compiled_channel(install(tmp_path / channel, "Firefox", "Chrome.plist", "org.mozilla.firefox"), channel)
    (tmp_path / "linux").mkdir()
    for file in DESKTOP_FILES:
        (tmp_path / "linux" / file).touch()
    finds = [
        *BrowsersScanner([tmp_path / "mac", tmp_path / "beta", tmp_path / "esr"], platform="darwin").scan(),
        *BrowsersScanner([tmp_path / "linux"], platform="linux").scan(),
    ]
    found = Found()
    for item in finds:
        found.add(item.source, item.entry)
    assert not found.skipped
    # Linux's two stable Firefox files are one find
    assert len(finds) == len(BUNDLE_IDS) + 2 + len(DESKTOP_FILES) - 1
    # and Linux finds no channel a Mac doesn't
    assert len(found.entries["browser"]) == len(BUNDLE_IDS) + 2


@pytest.mark.parametrize(
    "browser,version,channel,expected",
    [
        ("brave", "158.1.100.59", "stable", "1.100.59"), ("brave", "158.1.101.12", "nightly", "1.101.12"),
        ("brave", "1.100.59", "stable", None), ("chrome", "158.0.8127.37", "canary", "158.0.8127.37"),
        ("firefox", None, "stable", None), ("firefox", "146.0.1", "stable", "146.0.1"), ("firefox", "140.6.0", "esr", "140.6.0"),
        ("firefox", "147.0", "beta", None), ("firefox", "147.0", "dev", None), ("firefox", "148.0a1", "nightly", "148.0a1"),
    ],
)
def test_versions_compare_with_the_browser_sources(browser, version, channel, expected):
    assert comparable(browser, version, channel) == expected
