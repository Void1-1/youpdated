"""The electron scanner.

`curseforge-gitlab.yml` and `vernier-generic.yml` are copied from real apps. No app with `provider: github` was
installed where they came from, so that one is written in the shape electron-builder writes it.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from youpdated.importers import Found
from youpdated_scanning.electron import ElectronScanner, github_repo, read_update_config

FIXTURES = Path(__file__).parent / "fixtures" / "electron"
MAC_FIXTURES = Path(__file__).parent / "fixtures" / "macapps"
GITHUB = "owner: someone\nrepo: some-app\nprovider: github\nupdaterCacheDirName: some-app-updater\n"


def mac_app(where: Path, name: str, update: str | None) -> Path:
    """``where/name.app`` with UTM's real Info.plist and ``update`` as its app-update.yml"""
    app = where / f"{name}.app"
    (app / "Contents" / "Resources").mkdir(parents=True)
    shutil.copyfile(MAC_FIXTURES / "UTM.plist", app / "Contents" / "Info.plist")
    if update is not None:
        (app / "Contents" / "Resources" / "app-update.yml").write_text(update, encoding="utf-8")
    return app


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_a_mac_app_updating_from_github(tmp_path):
    app = mac_app(tmp_path, "Some App", GITHUB)
    (item,) = ElectronScanner([tmp_path], platform="darwin").scan()
    assert (item.source, item.entry, item.name, item.version) == ("git", "github.com/someone/some-app", "UTM", "5.0.9")
    assert item.where == app.resolve()


def test_setapps_apps_are_skipped(tmp_path):
    mac_app(tmp_path / "Setapp", "Some App", GITHUB)
    assert list(ElectronScanner([tmp_path], platform="darwin").scan()) == []


def test_other_providers_and_none_are_skipped(tmp_path):
    mac_app(tmp_path, "CurseForge", fixture("curseforge-gitlab.yml"))
    mac_app(tmp_path, "Vernier Graphical Analysis", fixture("vernier-generic.yml"))
    mac_app(tmp_path, "Plain", None)
    mac_app(tmp_path, "Broken", "provider: [github")
    assert list(ElectronScanner([tmp_path], platform="darwin").scan()) == []


def test_a_private_repo_is_skipped():
    assert github_repo({"provider": "github", "owner": "someone", "repo": "app", "private": True}) is None
    assert github_repo({"provider": "github", "owner": "someone", "repo": "app", "private": False}) == "github.com/someone/app"


def test_github_enterprise_and_odd_values():
    assert github_repo({"provider": "github", "owner": "a", "repo": "b", "host": "GitHub.Example.com"}) == "github.example.com/a/b"
    assert github_repo({"provider": "github", "owner": "a", "repo": "b", "host": "api.github.com"}) == "github.com/a/b"
    assert github_repo({"provider": "github", "owner": "a/../x", "repo": "b"}) is None
    assert github_repo({"provider": "github", "owner": "a"}) is None
    assert github_repo({"provider": "github", "owner": "a", "repo": "b", "host": "http://x"}) is None


def test_the_real_configs_read():
    assert read_update_config(FIXTURES / "curseforge-gitlab.yml") == {
        "provider": "gitlab", "updaterCacheDirName": "curseforge-updater",
    }
    vernier = read_update_config(FIXTURES / "vernier-generic.yml")
    assert vernier is not None and vernier["provider"] == "generic"


def test_windows_and_linux_install_folders(tmp_path):
    programs = tmp_path / "Programs"
    (programs / "some-app" / "resources").mkdir(parents=True)
    (programs / "some-app" / "resources" / "app-update.yml").write_text(GITHUB, encoding="utf-8")
    (programs / "other" / "resources").mkdir(parents=True)
    (programs / "notes.txt").write_text("not a program", encoding="utf-8")
    finds = list(ElectronScanner([programs], platform="win32").scan())
    assert [(item.entry, item.name, item.version) for item in finds] == [("github.com/someone/some-app", "some-app", None)]
    assert finds[0].where == (programs / "some-app").resolve()


def test_the_same_repo_in_two_places_is_one_find(tmp_path):
    mac_app(tmp_path / "a", "Some App", GITHUB)
    mac_app(tmp_path / "b", "Some App", GITHUB.replace("someone", "SomeOne"))
    assert len(list(ElectronScanner([tmp_path / "a", tmp_path / "b"], platform="darwin").scan())) == 1


def test_every_find_is_one_the_git_source_reads(tmp_path):
    mac_app(tmp_path, "Some App", GITHUB)
    found = Found()
    for item in ElectronScanner([tmp_path], platform="darwin").scan():
        found.add(item.source, item.entry)
    assert found.entries == {"git": ["github.com/someone/some-app"]} and not found.skipped
