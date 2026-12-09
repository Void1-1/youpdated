"""macOS apps: Sparkle feeds and App Store apps

Each ``.app`` in ``/Applications`` and ``~/Applications`` (and one folder deep) has a ``Contents/Info.plist``:

- ``Contents/_MASReceipt/receipt`` means it came from the Mac App Store -> ``appstore``, by ``CFBundleIdentifier``.
  Its App Store number, from Spotlight's ``kMDItemAppStoreAdamID``, is an alias, for a config that lists it by number
- ``SUFeedURL`` is the app's Sparkle appcast -> ``sparkle``
- ``CFBundleShortVersionString`` (or ``CFBundleVersion``) is the installed version

Some apps set their feed outside the plist. Those are found when the app has written the feed to its defaults
(``~/Library/Preferences/<bundle id>.plist``). A sandboxed app's defaults are in its container, which macOS asks for confirmation before reading, so those are ignored.

A feed in its defaults belongs to that user's copy of the app, and some apps put a license or install id in its
query string. URLs get printed, so a feed from defaults with a query string, or a user name or password, is skipped
with a note instead of copied into the config. A feed in ``Info.plist`` is the same for every copy, since the plist is
code signed. A plain ``http://`` feed is added with a warning.

Setapp installs its apps in a ``Setapp`` folder in ``/Applications``, and updates them itself. Those are its own builds,
so a feed or ``app-update.yml`` in one is likely a developer's for the copy they sell, with releases Setapp may not
have shipped yet. Every scanner reading apps through ``bundles()`` skips that folder, and this one warns about it.

iPhone and iPad apps installed on an Apple silicon Mac have a ``Wrapper/`` instead of ``Contents/``.
They come from the App Store -> ``appstore``, by bundle id, with the App Store number (``itemId``) as an alias.
"""

from __future__ import annotations

import plistlib
import re
import sys
from pathlib import Path
from typing import Any, ClassVar, Iterable, Iterator, Sequence
from urllib.parse import SplitResult, urlsplit
from xml.parsers.expat import ExpatError

from .base import Installed, ScanError, run

MDLS_TIMEOUT = 10
# The App Store's default storefront
APP_STORE_COUNTRY = "us"
_COUNTRY_RE = re.compile(r"[a-z]{2}")


def app_dirs() -> list[Path]:
    return [path for path in (Path("/Applications"), Path.home() / "Applications") if path.is_dir()]


def bundles(directory: Path) -> Iterator[Path]:
    """The ``.app``s in ``directory`` and in its folders (``Utilities``), except Setapp's"""
    for child in _children(directory):
        if child.suffix == ".app":
            yield child
        elif child.is_dir() and not child.is_symlink() and not _is_setapp(child):
            yield from (grandchild for grandchild in _children(child) if grandchild.suffix == ".app")


def wrapped_bundle(app: Path) -> Path | None:
    """The iPhone app inside an iPhone or iPad app installed on a Mac: ``WrappedBundle`` links to it in ``Wrapper/``"""
    if (app / "WrappedBundle" / "Info.plist").is_file():
        return app / "WrappedBundle"
    return next((child for child in _children(app / "Wrapper") if child.suffix == ".app"), None)


def _is_setapp(folder: Path) -> bool:
    return folder.name.casefold() == "setapp"


def setapp_bundles(directory: Path) -> tuple[Path, list[Path]] | None:
    """Setapp's folder in ``directory`` and the ``.app``s ``bundles()`` passed over in it"""
    for child in _children(directory):
        if _is_setapp(child) and child.is_dir() and not child.is_symlink():
            return child, [app for app in _children(child) if app.suffix == ".app"]
    return None


def _children(directory: Path) -> list[Path]:
    try:
        return sorted(directory.iterdir())
    except OSError:
        return []


def read_plist(path: Path) -> dict[str, Any] | None:
    """A plist file (XML or binary) as a dict"""
    try:
        loaded = plistlib.loads(path.read_bytes())
    except (OSError, ValueError, ExpatError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _private(url: SplitResult) -> str | None:
    """What in ``url`` can be sensitive: a query string, or a user name or password"""
    if url.query:
        return "a query string"
    if url.username is not None or url.password is not None:
        return "a user name or password"
    return None


def _text(info: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = info.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


class MacAppsScanner:
    name: ClassVar[str] = "apps"
    summary: ClassVar[str] = "macOS apps with a Sparkle feed or from the App Store"
    sources: ClassVar[tuple[str, ...]] = ("sparkle", "appstore")

    def __init__(self, dirs: Sequence[Path] | None = None, preferences: Path | None = None) -> None:
        self.dirs, self.preferences = dirs, preferences
        # Feeds the last scan skipped or flagged, for `scan()` to warn with
        self.notes: list[str] = []

    def available(self) -> bool:
        return sys.platform == "darwin" and bool(app_dirs())

    def scan(self) -> Iterable[Installed]:
        self.notes = []
        preferences = self.preferences or Path.home() / "Library" / "Preferences"
        for directory in app_dirs() if self.dirs is None else self.dirs:
            setapp = setapp_bundles(directory)
            if setapp and setapp[1]:
                folder, apps = setapp
                self.notes.append(
                    f"skipped {len(apps)} app{'' if len(apps) == 1 else 's'} in {folder}: Setapp updates its apps itself, "
                    "and their feeds are likely for developers' builds, with releases Setapp may not have published. "
                    "Use `youpdated add` to watch anyway"
                )
            for app in bundles(directory):
                found = self.read(app, preferences)
                if found is not None:
                    yield found

    def read(self, app: Path, preferences: Path) -> Installed | None:
        info = read_plist(app / "Contents" / "Info.plist")
        if info is None:
            return self.read_wrapped(app)
        bundle_id = _text(info, "CFBundleIdentifier")
        name = _text(info, "CFBundleDisplayName", "CFBundleName") or app.stem
        short = _text(info, "CFBundleShortVersionString")
        where = app.resolve()

        if bundle_id and (app / "Contents" / "_MASReceipt" / "receipt").is_file():
            number = self.app_store_number(app)
            # The store lists the short version. A build number compares to nothing there
            return Installed("appstore", bundle_id, name, short, where, (number,) if number else ())
        # A feed without `sparkle:shortVersionString` shows `sparkle:version`, the bundle version, the same way
        version = short or _text(info, "CFBundleVersion")
        feed = _text(info, "SUFeedURL")
        saved = False
        if feed is None and bundle_id and "/" not in bundle_id:
            defaults = read_plist(preferences / f"{bundle_id}.plist")
            feed = _text(defaults, "SUFeedURL") if defaults else None
            saved = feed is not None
        if feed is None:
            return None
        try:
            url = urlsplit(feed)
        except ValueError:
            # Not a URL the sparkle source could read either (`http://[::1`)
            return None
        private = _private(url) if saved else None
        if private:
            # Only where to look
            self.notes.append(
                f"skipped {name}: the feed URL saved in its settings has {private}, which can hold a license "
                f"or install id, so it isn't copied into your config. `defaults read {bundle_id} SUFeedURL` shows it. "
                "Add it with `youpdated add sparkle '<url>'` if desired"
            )
            return None
        if url.scheme == "http" and url.hostname:
            self.notes.append(
                f"the feed for {name} is plain http://, so anyone between you and {url.hostname} can see and change "
                "output. Added anyway. If the feed works over https://, change it in your config"
            )
        return Installed("sparkle", feed, name, version, where)

    def read_wrapped(self, app: Path) -> Installed | None:
        """An iPhone or iPad app from the App Store"""
        metadata = read_plist(app / "Wrapper" / "iTunesMetadata.plist")
        if metadata is None:
            return None
        inner = wrapped_bundle(app)
        info = (read_plist(inner / "Info.plist") if inner else None) or {}
        bundle_id = _text(info, "CFBundleIdentifier") or _text(metadata, "softwareVersionBundleId")
        if bundle_id is None:
            return None
        number = metadata.get("itemId")
        number = str(number) if isinstance(number, int) and not isinstance(number, bool) and number > 0 else None
        country = (_text(metadata, "storefrontCountryCode") or "").lower()
        store = f"{country}/" if _COUNTRY_RE.fullmatch(country) and country != APP_STORE_COUNTRY else ""
        return Installed(
            "appstore",
            f"{store}{bundle_id}",
            _text(info, "CFBundleDisplayName", "CFBundleName") or _text(metadata, "title", "itemName") or app.stem,
            _text(info, "CFBundleShortVersionString") or _text(metadata, "bundleShortVersionString"),
            app.resolve(),
            (f"{store}{number}",) if number else (),
        )

    def app_store_number(self, app: Path) -> str | None:
        """``app``'s App Store number as Spotlight indexed it, if it did. ``mdls`` only reads the local index"""
        try:
            number = run("mdls", "-raw", "-name", "kMDItemAppStoreAdamID", str(app), timeout=MDLS_TIMEOUT).strip()
        except ScanError:
            return None
        return number if number.isdigit() else None
