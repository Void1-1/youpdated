"""Optional packages (pyproject's extras), and how to add one to the install that's running

This command depends on how Youpdated was installed: `pipx inject` adds to a pipx venv, and pip or `uv pip` install
into this Python. `uv tool` has no way to add to a tool without installing it again, and that replaces the earlier
extras and `--with` packages.

Only the missing requirements are installed, never Youpdated itself.
"""

from __future__ import annotations

import importlib
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path

from .keystore import is_unlocking_env


@dataclass(frozen=True)
class Extra:
    name: str
    requires: tuple[str, ...]
    summary: str


EXTRAS = (
    Extra(
        "encryption", ("cryptography>=42.0",),
        "Encrypts the config and history with a passphrase: `encrypt`, `passphrase`",
    ),
    Extra(
        "keyring", ("cryptography>=42.0", "keyring>=25"),
        "Keeps an encrypted setup's key in the OS keystore, so it opens without the passphrase: `keystore add`",
    ),
    Extra(
        "scanning", ("youpdated-scanning>=0.1",),
        "Finds installed apps, games, and packages to watch: `scan`",
    ),
)
BY_NAME = {extra.name: extra for extra in EXTRAS}


def _dist_name(requirement: str) -> str:
    return re.split(r"[<>=!~;\[ ]", requirement, maxsplit=1)[0]


def _installed(requirement: str) -> bool:
    """In the environment this copy runs from (on its sys.path), at any version"""
    try:
        metadata.distribution(_dist_name(requirement))
    except metadata.PackageNotFoundError:
        return False
    return True


def missing(*names: str) -> list[str]:
    """What ``names`` need that isn't installed"""
    found: list[str] = []
    for name in names:
        for requirement in BY_NAME[name].requires:
            if requirement not in found and not _installed(requirement):
                found.append(requirement)
    return found


def is_installed(name: str) -> bool:
    return not missing(name)


@dataclass
class Plan:
    """How to install some requirements into this copy's environment"""

    installer: str  # "pipx" | "uv tool" | "uv" | "pip" | "source" | "frozen"
    command: list[str]
    manual: str | None = None
    env: dict[str, str] = field(default_factory=dict)

    @property
    def display(self) -> str:
        return display(self.command)


def display(command: list[str], windows: bool = os.name == "nt") -> str:
    """``command`` as it's typed into this platform's shell"""
    if not windows:
        return shlex.join(command)
    return " ".join(f'"{arg}"' if arg == "" or re.search(r'[\s<>|&^"]', arg) else arg for arg in command)


def plan(names: list[str]) -> Plan:
    """The command that adds extras ``names`` to this copy of Youpdated"""
    from .cleanup import DIST_NAME, find_package

    requirements = missing(*names) or [r for name in names for r in BY_NAME[name].requires]
    if getattr(sys, "frozen", False):
        return Plan("frozen", [], manual="this is the apps' engine, which already includes what the apps use")
    package = find_package()
    if package is None:
        return Plan("source", [sys.executable, "-m", "pip", "install", *requirements])
    if package.installer == "pipx":
        return Plan("pipx", ["pipx", "inject", Path(sys.prefix).name, *requirements], env=package.env)
    if package.installer == "uv tool":
        wanted = [extra.name for extra in EXTRAS if extra.name in names or is_installed(extra.name)]
        return Plan(
            "uv tool",
            ["uv", "tool", "install", f"{DIST_NAME}[{','.join(wanted)}]"],
            manual=(
                "uv adds to a tool by reinstalling it, which drops extras and `--with` packages that "
                "aren't named, so it isn't run from here. Add any `--with` you installed it with"
            ),
            env=package.env,
        )
    if package.installer == "uv":
        return Plan("uv", ["uv", "pip", "install", "--python", sys.executable, *requirements])
    return Plan("pip", [sys.executable, "-m", "pip", "install", *requirements])


def install_hint(name: str, what: str) -> str:
    """What to run when extra ``name`` is missing"""
    try:
        found = plan([name])
    except Exception:
        return f"{what}. Add it with `youpdated extras install {name}`."
    if found.manual is not None:
        if found.installer == "frozen":
            return f"{what}."
        return f"{what}. Add it with `{found.display}`."
    return f"{what}. Add it with `youpdated extras install {name}`, which runs `{found.display}`."


def run(found: Plan) -> str | None:
    """Run ``found``. Returns why it failed, or None"""
    program = shutil.which(found.command[0])
    if program is None:
        return f"{found.command[0]} not found on PATH"
    env = {**{k: v for k, v in os.environ.items() if not is_unlocking_env(k)}, **found.env}
    try:
        result = subprocess.run([program, *found.command[1:]], env=env, stdin=subprocess.DEVNULL, check=False)
    except OSError as exc:
        return str(exc)
    if result.returncode != 0:
        return f"{found.command[0]} exited with status {result.returncode}"
    importlib.invalidate_caches()
    return None
