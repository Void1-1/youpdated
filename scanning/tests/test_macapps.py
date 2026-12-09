"""The apps scanner, against Info.plist files copied from real apps, and an iPhone app's with its iTunesMetadata.plist. Theirs are cut to the keys that say which app and version it is, and
the metadata loses its encrypted ``protectedMetadata`` and the Mac's ``variantID``"""

from __future__ import annotations

import plistlib
import shutil
import subprocess
from pathlib import Path

import pytest

from youpdated.importers import Found
from youpdated_scanning import base
from youpdated_scanning.macapps import MacAppsScanner, read_plist

FIXTURES = Path(__file__).parent / "fixtures" / "macapps"
PROTON_FEED = "https://protonvpn.com/download/macos/updates/v5/sparkle.xml"


def install(where: Path, name: str, plist: str, *, receipt: bool = False) -> Path:
    """``where/name.app`` with the fixture ``plist`` as its Info.plist"""
    app = where / f"{name}.app"
    (app / "Contents").mkdir(parents=True)
    shutil.copyfile(FIXTURES / plist, app / "Contents" / "Info.plist")
    if receipt:
        # Only its being there is read
        (app / "Contents" / "_MASReceipt").mkdir()
        (app / "Contents" / "_MASReceipt" / "receipt").write_bytes(b"receipt")
    return app

# I greatly suggest the Slopes app for use, support their devs if you can!
def install_iphone_app(where: Path, name: str = "Slopes", *, link: bool = True, **metadata) -> Path:
    """``where/name.app`` as macOS installs an iPhone or iPad app, ``metadata`` changed in its iTunesMetadata.plist"""
    app = where / f"{name}.app"
    inner = app / "Wrapper" / f"{name}.app"
    inner.mkdir(parents=True)
    shutil.copyfile(FIXTURES / "Slopes-Info.plist", inner / "Info.plist")
    store = plistlib.loads((FIXTURES / "Slopes-iTunesMetadata.plist").read_bytes())
    for key, value in metadata.items():
        if value is None:
            store.pop(key, None)
        else:
            store[key] = value
    (app / "Wrapper" / "iTunesMetadata.plist").write_bytes(plistlib.dumps(store, fmt=plistlib.FMT_BINARY))
    if link:
        (app / "WrappedBundle").symlink_to(Path("Wrapper") / f"{name}.app", target_is_directory=True)
    return app


@pytest.fixture
def machine(tmp_path):
    """/Applications, ~/Applications, and ~/Library/Preferences"""
    for path in ("Applications", "home/Applications", "Preferences"):
        (tmp_path / path).mkdir(parents=True)
    return tmp_path


class Scanner(MacAppsScanner):
    """Spotlight answering from ``numbers``, by app name"""

    def __init__(self, *args, numbers: dict[str, str] | None = None) -> None:
        super().__init__(*args)
        self.numbers = numbers or {}

    def app_store_number(self, app: Path) -> str | None:
        return self.numbers.get(app.stem)


def scan(machine: Path, numbers: dict[str, str] | None = None) -> list:
    dirs = [machine / "Applications", machine / "home" / "Applications"]
    return list(Scanner(dirs, machine / "Preferences", numbers=numbers).scan())


def test_a_sparkle_feed_in_the_plist(machine):
    app = install(machine / "Applications", "ProtonVPN", "ProtonVPN.plist")
    (item,) = scan(machine)
    assert (item.source, item.entry, item.name, item.version) == ("sparkle", PROTON_FEED, "ProtonVPN", "6.5.2")
    assert item.where == app.resolve()


def test_an_app_store_app_by_bundle_id_one_folder_deep(machine):
    install(machine / "Applications" / "Developer", "Xcode", "Xcode.plist", receipt=True)
    (item,) = scan(machine)
    assert (item.source, item.entry, item.name, item.version) == ("appstore", "com.apple.dt.Xcode", "Xcode", "27.2")


def test_a_feed_from_the_apps_defaults(machine):
    install(machine / "Applications", "UTM", "UTM.plist")
    assert scan(machine) == []
    (machine / "Preferences" / "com.utmapp.UTM.plist").write_bytes(
        plistlib.dumps({"SUFeedURL": "https://example.com/appcast.xml"}, fmt=plistlib.FMT_BINARY)
    )
    (item,) = scan(machine)
    assert (item.source, item.entry, item.version) == ("sparkle", "https://example.com/appcast.xml", "5.0.9")


def test_setapps_folder_is_skipped_with_a_note(machine):
    setapp = machine / "Applications" / "Setapp"
    install(setapp, "ProtonVPN", "ProtonVPN.plist")
    install(machine / "Applications" / "Utilities", "UTM", "UTM.plist")
    scanner = Scanner([machine / "Applications"], machine / "Preferences")
    assert list(scanner.scan()) == []
    assert scanner.notes == [
        f"skipped 1 app in {setapp}: Setapp updates its apps itself, and their feeds are likely for developers' "
        "builds, with releases Setapp may not have published. Use `youpdated add` to watch anyway"
    ]
    install(setapp, "Xcode", "Xcode.plist", receipt=True)
    list(scanner.scan())
    (note,) = scanner.notes
    assert note.startswith(f"skipped 2 apps in {setapp}: ")
    shutil.rmtree(setapp)
    setapp.mkdir()
    install(machine / "Applications" / "Utilities", "ProtonVPN", "ProtonVPN.plist")
    (item,) = scanner.scan()
    assert item.entry == PROTON_FEED and scanner.notes == []


def saved_feed(machine: Path, feed: str) -> None:
    """UTM, with ``feed`` written to its defaults"""
    install(machine / "Applications", "UTM", "UTM.plist")
    (machine / "Preferences" / "com.utmapp.UTM.plist").write_bytes(
        plistlib.dumps({"SUFeedURL": feed}, fmt=plistlib.FMT_BINARY)
    )


@pytest.mark.parametrize(("feed", "why"), [
    ("https://example.com/appcast.xml?license=SECRET-1234", "a query string"),
    ("https://example.com/appcast.xml?SECRET-1234", "a query string"),
    ("https://someone:SECRET-1234@example.com/appcast.xml", "a user name or password"),
])
def test_a_saved_feed_that_can_hold_an_id_is_skipped_with_a_note(machine, feed, why):
    saved_feed(machine, feed)
    scanner = Scanner([machine / "Applications"], machine / "Preferences")
    assert list(scanner.scan()) == []
    (note,) = scanner.notes
    assert note.startswith("skipped UTM: ") and why in note and "`defaults read com.utmapp.UTM SUFeedURL`" in note
    assert "SECRET" not in note and "license=" not in note


def test_a_feed_in_the_plist_keeps_its_query(machine):
    app = install(machine / "Applications", "ProtonVPN", "ProtonVPN.plist")
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    info["SUFeedURL"] = PROTON_FEED + "?channel=stable"
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    scanner = Scanner([machine / "Applications"], machine / "Preferences")
    (item,) = scanner.scan()
    assert item.entry == PROTON_FEED + "?channel=stable"
    assert scanner.notes == []


def test_a_plain_http_feed_is_added_with_a_note(machine):
    saved_feed(machine, "http://example.com/appcast.xml")
    scanner = Scanner([machine / "Applications"], machine / "Preferences")
    (item,) = scanner.scan()
    assert item.entry == "http://example.com/appcast.xml"
    (note,) = scanner.notes
    assert note == (
        "the feed for UTM is plain http://, so anyone between you and example.com can see and change "
        "output. Added anyway. If the feed works over https://, change it in your config"
    )
    # Each scan's own
    (machine / "Preferences" / "com.utmapp.UTM.plist").unlink()
    assert list(scanner.scan()) == [] and scanner.notes == []


def test_a_feed_that_isnt_a_url_is_passed_over(machine):
    saved_feed(machine, "http://[::1/appcast.xml")
    scanner = Scanner([machine / "Applications"], machine / "Preferences")
    assert list(scanner.scan()) == [] and scanner.notes == []


def test_the_notes_reach_youpdated_scan(machine, monkeypatch):
    import youpdated_scanning

    saved_feed(machine, "https://example.com/appcast.xml?id=SECRET")
    scanner = Scanner([machine / "Applications"], machine / "Preferences")
    monkeypatch.setattr(scanner, "available", lambda: True)
    monkeypatch.setitem(youpdated_scanning.SCANNERS, "apps", scanner)
    found = Found()
    assert youpdated_scanning.scan(found, ["apps"]) == []
    (warning,) = found.warnings
    assert warning.startswith("apps: skipped UTM: ") and "SECRET" not in warning
    assert found.entries == {}


def test_a_receipt_wins_over_a_feed(machine):
    install(machine / "Applications", "ProtonVPN", "ProtonVPN.plist", receipt=True)
    (item,) = scan(machine)
    assert (item.source, item.entry) == ("appstore", "ch.protonvpn.mac")


def test_apps_with_neither_or_a_broken_plist_are_passed_over(machine):
    install(machine / "home" / "Applications", "No Man's Sky", "steam-shortcut.plist")
    install(machine / "Applications", "UTM", "UTM.plist")
    (machine / "Applications" / "Empty.app").mkdir()
    (machine / "Applications" / "notes.txt").write_text("not an app")
    assert read_plist(machine / "home" / "Applications" / "No Man's Sky.app" / "Contents" / "Info.plist") is None
    assert scan(machine) == []


def test_only_one_folder_deep_and_not_inside_apps(machine):
    install(machine / "Applications" / "a" / "b", "ProtonVPN", "ProtonVPN.plist")
    install(machine / "Applications" / "UTM.app" / "Contents" / "Library", "ProtonVPN", "ProtonVPN.plist")
    # a missing folder is nothing to scan
    assert list(Scanner([machine / "nope"], machine / "Preferences").scan()) == []
    assert scan(machine) == []


def test_every_find_is_one_its_source_reads(machine):
    install(machine / "Applications", "ProtonVPN", "ProtonVPN.plist")
    install(machine / "Applications", "Xcode", "Xcode.plist", receipt=True)
    found = Found()
    for item in scan(machine):
        found.add(item.source, item.entry)
    assert found.entries == {"appstore": ["com.apple.dt.Xcode"], "sparkle": [PROTON_FEED]}
    assert not found.skipped


def test_an_app_store_apps_number_is_an_alias(machine):
    install(machine / "Applications", "Xcode", "Xcode.plist", receipt=True)
    (item,) = scan(machine, {"Xcode": "497799835"})
    assert (item.entry, item.aliases) == ("com.apple.dt.Xcode", ("497799835",))
    # Spotlight off, or not indexed yet
    (item,) = scan(machine)
    assert item.aliases == ()


@pytest.mark.parametrize(("result", "number"), [
    (subprocess.CompletedProcess([], 0, stdout="497799835", stderr=""), "497799835"),
    (subprocess.CompletedProcess([], 0, stdout="(null)", stderr=""), None),
    (subprocess.CompletedProcess([], 1, stdout="", stderr="could not find /nope"), None),
    (FileNotFoundError(2, "No such file or directory"), None),
])
def test_the_number_comes_from_spotlights_index(monkeypatch, result, number):
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(base.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(base.subprocess, "run", run)
    app = Path("/Applications/Xcode.app")
    assert MacAppsScanner().app_store_number(app) == number
    assert calls == [["/usr/bin/mdls", "-raw", "-name", "kMDItemAppStoreAdamID", str(app)]]


def test_an_iphone_app_from_the_app_store(machine):
    app = install_iphone_app(machine / "Applications")
    (item,) = scan(machine)
    assert (item.source, item.entry, item.name, item.version, item.aliases) == (
        "appstore", "com.consumedbycode.slopes", "Slopes", "2026.21", ("643351983",)
    )
    assert item.where == app.resolve()
    found = Found()
    found.add(item.source, item.entry)
    assert found.entries == {"appstore": ["com.consumedbycode.slopes"]} and not found.skipped


def test_an_iphone_app_from_another_countrys_store_is_looked_up_there(machine):
    install_iphone_app(machine / "Applications", storefrontCountryCode="GB")
    (item,) = scan(machine)
    assert (item.entry, item.aliases) == ("gb/com.consumedbycode.slopes", ("gb/643351983",))
    found = Found()
    found.add(item.source, item.entry)
    assert found.entries == {"appstore": ["gb/com.consumedbycode.slopes"]} and not found.skipped


def test_an_iphone_app_without_its_link_or_store_details(machine):
    install_iphone_app(machine / "Applications", link=False, itemId=None, storefrontCountryCode="not a country")
    (item,) = scan(machine)
    assert (item.entry, item.version, item.aliases) == ("com.consumedbycode.slopes", "2026.21", ())


def test_an_iphone_app_is_read_from_its_metadata_alone(machine):
    app = install_iphone_app(machine / "Applications")
    (app / "Wrapper" / "Slopes.app" / "Info.plist").unlink()
    (item,) = scan(machine)
    assert (item.entry, item.name, item.version) == ("com.consumedbycode.slopes", "Slopes", "2026.21")


def test_a_wrapper_without_store_metadata_is_passed_over(machine):
    app = install_iphone_app(machine / "Applications")
    (app / "Wrapper" / "iTunesMetadata.plist").unlink()
    assert scan(machine) == []


def test_only_a_short_version_compares_with_the_app_store(machine):
    app = install(machine / "Applications", "ProtonVPN", "ProtonVPN.plist", receipt=True)
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    del info["CFBundleShortVersionString"]
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    (item,) = scan(machine)
    assert (item.source, item.version) == ("appstore", None)


def test_a_feed_without_a_short_version_compares_by_build(machine):
    app = install(machine / "Applications", "ProtonVPN", "ProtonVPN.plist")
    info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
    del info["CFBundleShortVersionString"]
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    (item,) = scan(machine)
    # its appcast shows `sparkle:version` the same way
    assert (item.source, item.version) == ("sparkle", "3624198.2610060731")
