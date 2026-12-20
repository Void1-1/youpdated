from __future__ import annotations

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from youpdated import cleanup, crypto, extras, keystore
from youpdated.cli import main

PYPROJECT = Path(__file__).resolve().parent.parent / "pyproject.toml"
# For working on Youpdated and not for using it
NOT_LISTED = {"dev", "publish", "lint"}


@pytest.fixture
def have(monkeypatch):
    """Distributions installed, as far as `extras` can tell"""
    present: set[str] = set()
    monkeypatch.setattr(extras, "_installed", lambda requirement: extras._dist_name(requirement) in present)
    return present


def installed_with(monkeypatch, installer: str | None, env: dict[str, str] | None = None) -> None:
    package = None if installer is None else cleanup.Package("0.7.0", installer, ["x"], env or {})
    monkeypatch.setattr(cleanup, "find_package", lambda: package)


@pytest.fixture
def ran(monkeypatch, have):
    """The commands `extras.run` runs"""
    calls: list[tuple[list[str], dict[str, str]]] = []

    def fake_run(command, env, stdin, check):
        calls.append((command, env))
        have.update(extras._dist_name(arg) for arg in command if ">=" in arg)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(extras.shutil, "which", lambda program: f"/bin/{program}")
    monkeypatch.setattr(extras.subprocess, "run", fake_run)
    return calls


def test_the_extras_listed_are_pyprojects():
    declared = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["optional-dependencies"]
    listed = {extra.name: list(extra.requires) for extra in extras.EXTRAS}
    assert listed == {name: requires for name, requires in declared.items() if name not in NOT_LISTED}


def test_only_whats_missing_is_installed(have):
    have.add("cryptography")
    assert extras.missing("encryption") == []
    assert extras.missing("keyring", "encryption", "scanning") == ["keyring>=25", "youpdated-scanning>=0.1"]


def test_pipx_injects_into_its_venv(monkeypatch, have):
    installed_with(monkeypatch, "pipx", {"PIPX_HOME": "/pipx"})
    monkeypatch.setattr(sys, "prefix", "/pipx/venvs/youpdated2")
    found = extras.plan(["keyring"])
    assert found.command == ["pipx", "inject", "youpdated2", "cryptography>=42.0", "keyring>=25"]
    assert found.env == {"PIPX_HOME": "/pipx"} and found.manual is None


@pytest.mark.parametrize(
    ("installer", "start"),
    [
        ("pip", [sys.executable, "-m", "pip", "install"]),
        (None, [sys.executable, "-m", "pip", "install"]),
        ("uv", ["uv", "pip", "install", "--python", sys.executable]),
    ],
)
def test_pip_and_uv_install_into_this_python(monkeypatch, have, installer, start):
    installed_with(monkeypatch, installer)
    assert extras.plan(["scanning"]).command == [*start, "youpdated-scanning>=0.1"]


def test_a_uv_tool_is_shown_with_every_extra_it_has_not_run(monkeypatch, have):
    installed_with(monkeypatch, "uv tool")
    have.add("youpdated-scanning")
    found = extras.plan(["encryption"])
    assert found.command == ["uv", "tool", "install", "youpdated[encryption,scanning]"]
    assert found.manual is not None and "--with" in found.manual


def test_the_apps_engine_installs_nothing(monkeypatch, have):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert extras.plan(["encryption"]).command == []
    assert extras.install_hint("encryption", "encryption needs X") == "encryption needs X."


def test_commands_are_shown_quoted_for_the_shell():
    command = ["pipx", "inject", "youpdated", "keyring>=25"]
    assert extras.display(command, windows=False) == "pipx inject youpdated 'keyring>=25'"
    assert extras.display(command, windows=True) == 'pipx inject youpdated "keyring>=25"'
    assert extras.display(["C:\\Program Files\\python.exe", "-m"], windows=True) == '"C:\\Program Files\\python.exe" -m'


@pytest.mark.parametrize(
    ("hint", "name"),
    [(crypto._install_hint, "encryption"), (keystore.install_hint, "keyring")],
)
def test_hints_name_the_command_and_what_it_runs(monkeypatch, have, hint, name):
    installed_with(monkeypatch, "pipx")
    monkeypatch.setattr(sys, "prefix", "/pipx/venvs/youpdated")
    text = hint()
    assert f"`youpdated extras install {name}`, which runs `pipx inject youpdated " in text


def test_a_uv_tool_hint_gives_the_uv_command(monkeypatch, have):
    installed_with(monkeypatch, "uv tool")
    uv = extras.display(["uv", "tool", "install", "youpdated[encryption]"])
    assert f"Add it with `{uv}`." in crypto._install_hint()


def test_the_list_says_whats_installed_and_how_to_add_the_rest(monkeypatch, have, capsys):
    installed_with(monkeypatch, "pipx")
    monkeypatch.setattr(sys, "prefix", "/pipx/venvs/youpdated")
    have.add("cryptography")
    assert main(["extras"]) == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "encryption installed" in out and "keyring not installed" in out
    pipx = extras.display(["pipx", "inject", "youpdated", "keyring>=25"])
    assert f"youpdated extras install keyring (runs {pipx})" in out
    assert "install encryption" not in out


def test_install_shows_asks_then_runs(monkeypatch, ran, capsys):
    installed_with(monkeypatch, "pipx", {"PIPX_HOME": "/pipx"})
    monkeypatch.setattr(sys, "prefix", "/pipx/venvs/youpdated")
    monkeypatch.setenv("YOUPDATED_PASSPHRASE", "pw")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "y")

    assert main(["extras", "install", "encryption"]) == 0
    [(command, env)] = ran
    assert command == ["/bin/pipx", "inject", "youpdated", "cryptography>=42.0"]
    assert env["PIPX_HOME"] == "/pipx" and "YOUPDATED_PASSPHRASE" not in env
    out = " ".join(capsys.readouterr().out.split())
    pipx = extras.display(["pipx", "inject", "youpdated", "cryptography>=42.0"])
    assert f"This runs: {pipx}" in out and "Added encryption." in out
    assert out.index("Youpdated's proxy setting doesn't apply") < out.index("Added")


def test_the_proxy_warning_names_the_installer_even_with_test(monkeypatch, have, capsys):
    installed_with(monkeypatch, "uv")
    assert main(["extras", "install", "scanning", "--test"]) == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "passes the command to uv, which downloads the packages itself. Youpdated's proxy setting doesn't apply" in out


def test_install_runs_nothing_when_declined_tested_or_installed(monkeypatch, ran, have, capsys):
    installed_with(monkeypatch, "pip")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert main(["extras", "install", "scanning"]) == 1
    assert main(["extras", "install", "scanning", "--test"]) == 0
    have.add("youpdated-scanning")
    assert main(["extras", "install", "scanning"]) == 0
    assert ran == []
    assert "Already installed: scanning." in capsys.readouterr().out


def test_install_needs_yes_without_a_terminal(monkeypatch, ran, capsys):
    installed_with(monkeypatch, "pip")
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert main(["extras", "install", "scanning"]) == 1
    assert "pass --yes" in capsys.readouterr().out
    assert ran == []
    assert main(["extras", "install", "scanning", "--yes"]) == 0
    assert len(ran) == 1


def test_a_uv_tool_install_is_not_run(monkeypatch, ran, capsys):
    installed_with(monkeypatch, "uv tool")
    assert main(["extras", "install", "keyring", "--yes"]) == 1
    out = " ".join(capsys.readouterr().out.split())
    assert "Not run:" in out and extras.display(["uv", "tool", "install", "youpdated[keyring]"]) in out
    assert ran == []


def test_an_install_that_lands_elsewhere_is_an_error(monkeypatch, ran, have, capsys):
    installed_with(monkeypatch, "pip")
    monkeypatch.setattr(extras, "_installed", lambda requirement: False)
    assert main(["extras", "install", "scanning", "--yes"]) == 1
    assert "isn't where this copy of Youpdated runs from" in " ".join(capsys.readouterr().out.split())


def test_an_installer_that_fails_is_reported(monkeypatch, have, capsys):
    installed_with(monkeypatch, "pipx")
    monkeypatch.setattr(extras.shutil, "which", lambda program: None)
    assert main(["extras", "install", "scanning", "--yes"]) == 1
    assert "pipx not found on PATH" in capsys.readouterr().out


def test_unknown_extras_are_refused(capsys):
    with pytest.raises(SystemExit):
        main(["extras", "install", "telemetry"])
    assert "invalid choice" in capsys.readouterr().err
