"""Chrome, Brave, Firefox, Edge, for the browser source

None use Sparkle, so the apps scanner doesn't find them. They update themselves.

- macOS: by bundle id, in ``/Applications`` and ``~/Applications`` as the apps scanner reads them
- Linux: by the ``.desktop`` file their packages install, in ``$XDG_DATA_HOME`` and ``$XDG_DATA_DIRS``
  (Flatpak's are Flathub app ids, which the flatpak scanner finds)
- Windows: winget identifies them, so this doesn't run

Each channel installed is found: stable and any other with its ``channel:``.
Each of Chrome's, Brave's, and Edge's channels installs as its own app with its own bundle id. Firefox's Beta and ESR
are ``Firefox.app`` with release's bundle id, so its channel is read from the app (see ``firefox_channel()``).
Chrome's extended stable is the stable app held back by a policy, so it's found as stable
"""

from __future__ import annotations

import os
import re
import struct
import sys
from pathlib import Path
from typing import Any, ClassVar, Iterable, Sequence

from .base import Installed
from .macapps import _text, app_dirs, bundles, read_plist

BUNDLE_IDS = {
    "com.google.Chrome": ("chrome", "stable"),
    "com.google.Chrome.beta": ("chrome", "beta"),
    "com.google.Chrome.dev": ("chrome", "dev"),
    "com.google.Chrome.canary": ("chrome", "canary"),
    "com.brave.Browser": ("brave", "stable"),
    "com.brave.Browser.beta": ("brave", "beta"),
    "com.brave.Browser.nightly": ("brave", "nightly"),
    "org.mozilla.firefox": ("firefox", "stable"),
    "org.mozilla.firefoxdeveloperedition": ("firefox", "dev"),
    "org.mozilla.nightly": ("firefox", "nightly"),
    "com.microsoft.edgemac": ("edge", "stable"),
    "com.microsoft.edgemac.Beta": ("edge", "beta"),
    "com.microsoft.edgemac.Dev": ("edge", "dev"),
    "com.microsoft.edgemac.Canary": ("edge", "canary"),
}
DESKTOP_FILES = {
    "google-chrome.desktop": ("chrome", "stable"),
    "google-chrome-beta.desktop": ("chrome", "beta"),
    "google-chrome-unstable.desktop": ("chrome", "dev"),
    "google-chrome-canary.desktop": ("chrome", "canary"),
    "brave-browser.desktop": ("brave", "stable"),
    "brave-browser-beta.desktop": ("brave", "beta"),
    "brave-browser-nightly.desktop": ("brave", "nightly"),
    "firefox.desktop": ("firefox", "stable"),
    "firefox_firefox.desktop": ("firefox", "stable"),
    "firefox-esr.desktop": ("firefox", "esr"),
    "firefox-beta.desktop": ("firefox", "beta"),
    "firefox-devedition.desktop": ("firefox", "dev"),
    "firefox-nightly.desktop": ("firefox", "nightly"),
    "microsoft-edge.desktop": ("edge", "stable"),
    "microsoft-edge-beta.desktop": ("edge", "beta"),
    "microsoft-edge-dev.desktop": ("edge", "dev"),
}
NAMES = {"chrome": "Google Chrome", "brave": "Brave", "firefox": "Firefox", "edge": "Microsoft Edge"}
CHANNEL_NAMES = {"beta": "Beta", "dev": "Dev", "canary": "Canary", "nightly": "Nightly", "esr": "ESR"}
FIREFOX_CHANNELS = {"release": "stable", "beta": "beta", "esr": "esr", "aurora": "dev", "nightly": "nightly"}
# Brave's bundle version puts its Chromium's major first: 158.1.100.59 is Brave 1.100.59
_BRAVE_RE = re.compile(r"^\d+\.(\d+\.\d+\.\d+)$")


def comparable(browser: str, version: str | None, channel: str = "stable") -> str | None:
    """``version`` as the browser source numbers ``browser``'s releases on ``channel``, or None when it can't be"""
    if version is None:
        return None
    if browser == "brave":
        found = _BRAVE_RE.match(version)
        return found.group(1) if found else None
    if browser == "firefox" and channel in ("beta", "dev"):
        return None
    return version


def entry(browser: str, channel: str) -> str | dict[str, Any]:
    """The config entry for ``browser``'s ``channel``"""
    return browser if channel == "stable" else {"browser": browser, "channel": channel}


def name(browser: str, channel: str) -> str:
    if browser == "firefox" and channel == "dev":
        return "Firefox Developer Edition"
    return NAMES[browser] if channel == "stable" else f"{NAMES[browser]} {CHANNEL_NAMES[channel]}"


_CHANNEL_RE = re.compile(r"""pref\(\s*["']app\.update\.channel["']\s*,\s*["']([^"']+)["']""")
CHANNEL_PREFS = Path("Contents") / "Frameworks" / "ChannelPrefs.framework" / "ChannelPrefs"


def firefox_channel(app: Path) -> str | None:
    """The update channel a Firefox (``.app`` on macOS) was built for, or None when it doesn't say"""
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
    try:
        binary = (app / CHANNEL_PREFS).read_bytes()
    except OSError:
        return None
    named = {text.decode("utf-8", errors="replace") for text in macho_cstrings(binary) if text}
    return named.pop() if len(named) == 1 else None


_FAT_MAGIC = b"\xca\xfe\xba\xbe"
_MACHO_64_MAGIC = b"\xcf\xfa\xed\xfe"
_LC_SEGMENT_64 = 0x19


def macho_cstrings(binary: bytes) -> list[bytes]:
    """The C strings (``__TEXT,__cstring``) of each architecture in a 64-bit Mach-O ``binary``, universal or not"""
    try:
        if binary[:4] == _FAT_MAGIC:
            (count,) = struct.unpack_from(">I", binary, 4)
            starts = [struct.unpack_from(">5I", binary, 8 + 20 * index)[2] for index in range(count)]
        else:
            starts = [0]
        return [text for start in starts for text in _slice_cstrings(binary, start)]
    except struct.error:
        return []


def _slice_cstrings(binary: bytes, start: int) -> list[bytes]:
    if binary[start:start + 4] != _MACHO_64_MAGIC:
        return []
    (commands,) = struct.unpack_from("<I", binary, start + 16)
    at = start + 32
    for _ in range(commands):
        command, size = struct.unpack_from("<2I", binary, at)
        if command == _LC_SEGMENT_64:
            (sections,) = struct.unpack_from("<I", binary, at + 64)
            for index in range(sections):
                section = at + 72 + 80 * index
                if binary[section:section + 32] == b"__cstring".ljust(16, b"\0") + b"__TEXT".ljust(16, b"\0"):
                    (length,) = struct.unpack_from("<Q", binary, section + 40)
                    (offset,) = struct.unpack_from("<I", binary, section + 48)
                    return binary[start + offset:start + offset + length].split(b"\0")
        if size <= 0:
            break
        at += size
    return []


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
    summary: ClassVar[str] = "Chrome, Brave, Firefox, and Edge, in each channel"
    sources: ClassVar[tuple[str, ...]] = ("browser",)

    def __init__(self, dirs: Sequence[Path] | None = None, platform: str | None = None) -> None:
        self.dirs, self.platform = dirs, platform

    def available(self) -> bool:
        platform = self.platform or sys.platform
        return platform == "darwin" or platform.startswith("linux")

    def scan(self) -> Iterable[Installed]:
        platform = self.platform or sys.platform
        found = self.scan_mac() if platform == "darwin" else self.scan_linux()
        seen: set[tuple[str, str]] = set()
        for browser, channel, item in found:
            if (browser, channel) not in seen:
                seen.add((browser, channel))
                yield item

    def scan_mac(self) -> Iterable[tuple[str, str, Installed]]:
        for directory in app_dirs() if self.dirs is None else self.dirs:
            for app in bundles(directory):
                info = read_plist(app / "Contents" / "Info.plist")
                if not info:
                    continue
                known = BUNDLE_IDS.get(_text(info, "CFBundleIdentifier") or "")
                if known is None:
                    continue
                browser, channel = known
                if browser == "firefox":
                    built_for = firefox_channel(app)
                    if built_for is not None:
                        channel = FIREFOX_CHANNELS.get(built_for, "")
                    if not channel:
                        continue
                version = comparable(browser, _text(info, "CFBundleShortVersionString"), channel)
                yield browser, channel, Installed(
                    "browser", entry(browser, channel), name(browser, channel), version, app.resolve()
                )

    def scan_linux(self) -> Iterable[tuple[str, str, Installed]]:
        for directory in desktop_dirs() if self.dirs is None else self.dirs:
            for file, (browser, channel) in DESKTOP_FILES.items():
                if (directory / file).is_file():
                    yield browser, channel, Installed("browser", entry(browser, channel), name(browser, channel))
