"""Python apps installed with pipx

``pipx list --json`` reads each venv's ``pipx_metadata.json``
- ``package_or_url`` is what was asked for
- ``pip_args`` with ``--index-url`` (``-i``) is another index and is passed over
- packages injected into a venv are part of that app, not apps of their own

Youpdated is ignored
"""

from __future__ import annotations

import json
import re
import shutil
from typing import Any, ClassVar, Iterable

from .base import Installed, ScanError, run

TIMEOUT = 60
# The packages making up `youpdated scan`, by normalized name
SELF = frozenset({"youpdated", "youpdated-scanning"})
INDEX_ARGS = ("--index-url", "-i")
ARCHIVES = (".whl", ".zip", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz", ".tar")
_SPEC_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*\s*(?:\[[^\]]*\])?\s*(?:[<>=!~;].*)?$")


def normalize(name: str) -> str:
    """A Python package name as PEP 503 compares them"""
    return re.sub(r"[-_.]+", "-", name).lower()


def _sets_index(arg: object) -> bool:
    """``arg`` is ``--index-url URL``'s option, or a short ``-iURL`` with the URL attached"""
    if not isinstance(arg, str):
        return False
    return arg.split("=", 1)[0] in INDEX_ARGS or (arg.startswith("-i") and not arg.startswith("--"))


def from_pypi(spec: str, pip_args: list[Any]) -> bool:
    """``spec`` (``package_or_url``) installed with ``pip_args`` came from PyPI"""
    if any(_sets_index(arg) for arg in pip_args):
        return False
    spec = spec.strip()
    # a wheel or sdist's file name is spelled like a package name
    return bool(_SPEC_RE.match(spec)) and not spec.lower().endswith(ARCHIVES)


def parse_list(text: str) -> list[tuple[str, str | None]]:
    """``pipx list --json`` output as (package, version) of each venv's main package from PyPI"""
    try:
        doc = json.loads(text)
    except ValueError as exc:
        raise ScanError(f"`pipx list --json` gave something other than JSON: {exc}") from None
    venvs = doc.get("venvs") if isinstance(doc, dict) else None
    found = []
    for venv in (venvs or {}).values():
        main = venv.get("metadata", {}).get("main_package") if isinstance(venv, dict) else None
        if not isinstance(main, dict):
            continue
        package, spec = main.get("package"), main.get("package_or_url")
        if not isinstance(package, str) or not package or not isinstance(spec, str):
            continue
        if normalize(package) in SELF or not from_pypi(spec, main.get("pip_args") or []):
            continue
        version = main.get("package_version")
        found.append((package, version if isinstance(version, str) and version else None))
    return found


class PipxScanner:
    name: ClassVar[str] = "pipx"
    summary: ClassVar[str] = "Python apps installed with pipx"
    sources: ClassVar[tuple[str, ...]] = ("pypi",)

    def available(self) -> bool:
        return shutil.which("pipx") is not None

    def pipx(self, *args: str) -> str:
        return run("pipx", *args, timeout=TIMEOUT)

    def scan(self) -> Iterable[Installed]:
        seen: set[str] = set()
        for package, version in parse_list(self.pipx("list", "--json")):
            if normalize(package) not in seen:
                seen.add(normalize(package))
                yield Installed("pypi", package, package, version)
