"""Find what's installed on this machine, for `youpdated scan`"""

from __future__ import annotations

__version__ = "0.1.0"

from pathlib import Path
from typing import TYPE_CHECKING, Iterable, cast

from .base import AsksFirst, Installed, ScanError, Scanner
from .browsers import BrowsersScanner
from .cargo import CargoScanner
from .dotnet import DotnetScanner
from .electron import ElectronScanner
from .flatpak import FlatpakScanner
from .golang import GoScanner
from .homebrew import HomebrewScanner
from .macapps import MacAppsScanner
from .modrinth import ModrinthScanner
from .npm import NpmScanner
from .pipx import PipxScanner
from .steam import SteamScanner
from .uv import UvScanner
from .winget import WingetScanner

if TYPE_CHECKING:
    from youpdated.importers import Found

__all__ = ["Installed", "SCANNERS", "ScanError", "Scanner", "__version__", "scan"]

# In the order they run. Package managers come first: an app one installed is watched through it, and later scanners
# pass over what an earlier one found at the same place. Then the browsers, before an app's feed
SCANNERS: dict[str, Scanner] = {
    scanner.name: scanner
    for scanner in (
        SteamScanner(), ModrinthScanner(), HomebrewScanner(), WingetScanner(), FlatpakScanner(),
        PipxScanner(), UvScanner(), NpmScanner(), CargoScanner(), GoScanner(), DotnetScanner(),
        BrowsersScanner(), MacAppsScanner(), ElectronScanner(),
    )
}


def scan(found: Found, only: Iterable[str] | None = None) -> list[Installed]:
    """Run the available scanners (or ``only``) into ``found``. Returns everything found, versions included"""
    chosen = list(SCANNERS) if only is None else list(only)
    unknown = [name for name in chosen if name not in SCANNERS]
    if unknown:
        raise ValueError(f"no scanner named {', '.join(unknown)}; expected one of {', '.join(SCANNERS)}")
    # SCANNERS' order, whatever order --only gave
    names = [name for name in SCANNERS if name in chosen]

    installed: list[Installed] = []
    claimed: set[Path] = set()
    for name in names:
        scanner = SCANNERS[name]
        if not scanner.available():
            continue
        try:
            if only is not None and getattr(scanner, "asks_first", False):
                finds = list(cast(AsksFirst, scanner).scan(guarded_too=True))
            else:
                finds = list(scanner.scan())
            for note in getattr(scanner, "notes", ()):
                found.warn(f"{name}: {note}")
        except ScanError as exc:
            found.warn(f"{name}: {exc}")
            continue
        except Exception as exc:
            found.warn(f"{name} failed: {type(exc).__name__}: {exc}")
            continue
        finds = [item for item in finds if item.where is None or item.where not in claimed]
        claimed.update(item.where for item in finds if item.where is not None)
        for item in finds:
            found.add(item.source, item.entry)
            installed.append(item)
    return installed
