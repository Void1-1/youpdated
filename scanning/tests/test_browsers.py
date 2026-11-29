"""The browsers scanner, against Chrome's and Brave's real Info.plist files"""

from __future__ import annotations

import os
import plistlib
import shutil
from pathlib import Path

import pytest

from youpdated.importers import Found
from youpdated_scanning.browsers import BrowsersScanner, comparable, desktop_dirs, firefox_channel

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


def test_chrome_and_brave_by_bundle_id(tmp_path):
    chrome = install(tmp_path, "Google Chrome", "Chrome.plist")
    install(tmp_path, "Brave Browser", "Brave.plist")
    finds = mac(tmp_path)
    assert [(item.source, item.entry, item.name, item.version) for item in finds] == [
        ("browser", "brave", "Brave", "1.100.59"),
        ("browser", "chrome", "Google Chrome", "158.0.8127.37"),
    ]
    assert finds[1].where == chrome.resolve()


def test_other_channels_arent_stable(tmp_path):
    install(tmp_path, "Google Chrome Beta", "Chrome.plist", "com.google.Chrome.beta")
    install(tmp_path, "Google Chrome Canary", "Chrome.plist", "com.google.Chrome.canary")
    install(tmp_path, "Brave Browser Nightly", "Brave.plist", "com.brave.Browser.nightly")
    assert mac(tmp_path) == []


def test_firefox_by_its_channel(tmp_path):
    app = install(tmp_path, "Firefox", "Chrome.plist", "org.mozilla.firefox")
    (item,) = mac(tmp_path)
    assert item.entry == "firefox"
    prefs = app / "Contents" / "Resources" / "defaults" / "pref"
    prefs.mkdir(parents=True)
    (prefs / "channel-prefs.js").write_text('pref("app.update.channel", "beta");\n', encoding="utf-8")
    assert firefox_channel(app) == "beta"
    assert mac(tmp_path) == []
    (prefs / "channel-prefs.js").write_text("pref('app.update.channel', 'release');\n", encoding="utf-8")
    assert [item.entry for item in mac(tmp_path)] == ["firefox"]


def test_two_copies_are_one_find(tmp_path):
    install(tmp_path / "a", "Google Chrome", "Chrome.plist")
    install(tmp_path / "b", "Google Chrome", "Chrome.plist")
    assert len(list(BrowsersScanner([tmp_path / "a", tmp_path / "b"], platform="darwin").scan())) == 1


def test_linux_by_desktop_file(tmp_path):
    shared = tmp_path / "share" / "applications"
    shared.mkdir(parents=True)
    for name in ("google-chrome.desktop", "google-chrome-beta.desktop", "firefox_firefox.desktop", "code.desktop"):
        (shared / name).write_text("[Desktop Entry]\n", encoding="utf-8")
    finds = list(BrowsersScanner([shared], platform="linux").scan())
    assert [(item.entry, item.version, item.where) for item in finds] == [("chrome", None, None), ("firefox", None, None)]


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
    install(tmp_path, "Google Chrome", "Chrome.plist")
    install(tmp_path, "Brave Browser", "Brave.plist")
    install(tmp_path, "Firefox", "Chrome.plist", "org.mozilla.firefox")
    install(tmp_path, "Microsoft Edge", "Chrome.plist", "com.microsoft.edgemac")
    found = Found()
    for item in mac(tmp_path):
        found.add(item.source, item.entry)
    # in the order of the apps' names
    assert found.entries == {"browser": ["brave", "firefox", "chrome", "edge"]} and not found.skipped


@pytest.mark.parametrize(
    "browser,version,expected",
    [("brave", "158.1.100.59", "1.100.59"), ("brave", "1.100.59", None), ("chrome", "158.0.8127.37", "158.0.8127.37"), ("firefox", None, None)],
)
def test_versions_compare_with_the_browser_sources(browser, version, expected):
    assert comparable(browser, version) == expected
