"""Chrome, Brave, Firefox, Edge, for the browser source

None use Sparkle, so the apps scanner doesn't find them. They update themselves.

- macOS: by bundle id, in ``/Applications`` and ``~/Applications`` as the apps scanner reads them
- Linux: by the ``.desktop`` file their packages install, in ``$XDG_DATA_HOME`` and ``$XDG_DATA_DIRS``
  (Flatpak's are Flathub app ids, which the flatpak scanner finds)
- Windows: winget identifies them, so this doesn't run

Only the stable channel is found
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import ClassVar, Iterable, Sequence

from .base import Installed
from .macapps import _text, app_dirs, bundles, read_plist

BUNDLE_IDS = {
    "com.google.Chrome": "chrome",
    "com.brave.Browser": "brave",
    "org.mozilla.firefox": "firefox",
    "com.microsoft.edgemac": "edge",
}
DESKTOP_FILES = {
    "google-chrome.desktop": "chrome",
    "brave-browser.desktop": "brave",
    "firefox.desktop": "firefox",
    # Ubuntu's Firefox snap
    "firefox_firefox.desktop": "firefox",
    "microsoft-edge.desktop": "edge",
}
NAMES = {"chrome": "Google Chrome", "brave": "Brave", "firefox": "Firefox", "edge": "Microsoft Edge"}
# Brave's bundle version puts its Chromium's major first: 158.1.100.59 is Brave 1.100.59
_BRAVE_RE = re.compile(r"^\d+\.(\d+\.\d+\.\d+)$")


def comparable(browser: str, version: str | None) -> str | None:
    """``version`` as the browser source numbers ``browser``'s releases, or None when it can't be"""
    if version is None or browser != "brave":
        return version
    found = _BRAVE_RE.match(version)
    return found.group(1) if found else None


_CHANNEL_RE = re.compile(r"""pref\(\s*["']app\.update\.channel["']\s*,\s*["']([^"']+)["']""")


def firefox_channel(app: Path) -> str | None:
    """The update channel a Firefox (``.app`` on macOS) was built for"""
    for prefs in (
        app / "Contents" / "Resources" / "defaults" / "pref" / "channel-prefs.js",
        app / "defaults" / "pref" / "channel-prefs.js",
    ):
        try:
            match = _CHANNEL_RE.search(prefs.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if match:
            return match.group(1)
    return None


def desktop_dirs() -> list[Path]:
    """``applications`` in each XDG data folder"""
    home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    shared = (os.environ.get("XDG_DATA_DIRS") or os.pathsep.join(("/usr/local/share", "/usr/share"))).split(os.pathsep)
    found = []
    for directory in (home, *(Path(path) for path in shared if path)):
        if (directory / "applications").is_dir() and directory / "applications" not in found:
            found.append(directory / "applications")
    return found


class BrowsersScanner:
    name: ClassVar[str] = "browsers"
    summary: ClassVar[str] = "Chrome, Brave, Firefox, and Edge"
    sources: ClassVar[tuple[str, ...]] = ("browser",)

    def __init__(self, dirs: Sequence[Path] | None = None, platform: str | None = None) -> None:
        self.dirs, self.platform = dirs, platform

    def available(self) -> bool:
        platform = self.platform or sys.platform
        return platform == "darwin" or platform.startswith("linux")

    def scan(self) -> Iterable[Installed]:
        platform = self.platform or sys.platform
        found = self.scan_mac() if platform == "darwin" else self.scan_linux()
        seen: set[str] = set()
        for item in found:
            if item.entry not in seen:
                seen.add(item.entry)
                yield item

    def scan_mac(self) -> Iterable[Installed]:
        for directory in app_dirs() if self.dirs is None else self.dirs:
            for app in bundles(directory):
                info = read_plist(app / "Contents" / "Info.plist")
                browser = BUNDLE_IDS.get(_text(info, "CFBundleIdentifier") or "") if info else None
                if browser is None or (browser == "firefox" and firefox_channel(app) not in (None, "release")):
                    continue
                version = _text(info, "CFBundleShortVersionString")
                yield Installed("browser", browser, NAMES[browser], comparable(browser, version), app.resolve())

    def scan_linux(self) -> Iterable[Installed]:
        for directory in desktop_dirs() if self.dirs is None else self.dirs:
            for file, browser in DESKTOP_FILES.items():
                if (directory / file).is_file():
                    yield Installed("browser", browser, NAMES[browser])
