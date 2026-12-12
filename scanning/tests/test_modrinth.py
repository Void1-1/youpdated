"""The Modrinth scanner, against a database built from the Modrinth App's schema (fixtures/modrinth/schema.sql)"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Iterator

import pytest

from youpdated.importers import Found
from youpdated_scanning import ScanError
from youpdated_scanning.modrinth import ModrinthScanner, comparable, connect, data_dirs

SCHEMA = Path(__file__).parent / "fixtures" / "modrinth" / "schema.sql"

TEMP = "local:bc4a645c-5dfd-4761-80cf-cb60c9172fc3"
PACK = "local:d9092c11-88d6-4aaa-9773-bece2ac12513"
# (id, slug, title), cached
PROJECTS = [
    ("LNytGWDc", "create", "Create"),
    ("1bokaNcj", "xaeros-minimap", "Xaero's Minimap"),
    ("1KVo5zza", "fabulously-optimized", "Fabulously Optimized"),
]
# (id, project, version_number), cached
VERSIONS = [
    ("UjX6dr61", "LNytGWDc", "6.0.10+mc1.21.1"),
    ("irjR7dHk", "1bokaNcj", "neoforge-1.21.1-26.6.0"),
    ("uAKA6Laj", "EsAfCjCV", "3.0.9+mc1.21"),
    ("KARNmH1O", "1KVo5zza", "15.0.0-beta.5"),
    ("8qcmuwZa", "m5T5xmUy", "1.8.8+fabric.26.3"),
]


class Database:
    """An app.db with the app's schema"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.connection = sqlite3.connect(path)
        self.connection.executescript(SCHEMA.read_text(encoding="utf-8"))
        self.rows = 0
        for project, slug, title in PROJECTS:
            self.cache("project", project, {"id": project, "slug": slug, "title": title}, alias=slug)
        for version, project, number in VERSIONS:
            self.cache("version", version, {"id": version, "project_id": project, "version_number": number})

    def cache(self, kind: str, key: str, data: dict, alias: str | None = None) -> None:
        self.run("INSERT INTO cache VALUES (?, ?, ?, ?, ?)", key, kind, alias, json.dumps(data), 1796499250)

    def instance(self, instance: str, name: str, link: str, *, loader: str, game_version: str, pack: tuple[str, str] | None = None) -> str:
        content_set = f"content-set:{name}"
        self.run(
            "INSERT INTO instances (id, path, applied_content_set_id, install_stage, launcher_feature_version, name, created, modified) "
            "VALUES (?, ?, ?, 'installed', 'migrated_launch_hooks', ?, 0, 0)",
            instance, name, content_set, name,
        )
        self.run(
            "INSERT INTO instance_content_sets (id, instance_id, name, source_kind, status, game_version, loader, created, modified) "
            "VALUES (?, ?, 'Default', ?, 'available', ?, ?, 0, 0)",
            content_set, instance, "modrinth_modpack" if pack else "local", game_version, loader,
        )
        self.run(
            "INSERT INTO instance_links (instance_id, link_kind, modrinth_project_id, modrinth_version_id) VALUES (?, ?, ?, ?)",
            instance, link, *(pack or (None, None)),
        )
        return content_set

    def content(self, instance: str, project: str | None, version: str | None, *, kind: str = "local", type: str = "mod", enabled: bool = True, content_set: str | None = None) -> None:
        self.rows += 1
        (applied,) = self.connection.execute("SELECT applied_content_set_id FROM instances WHERE id = ?", (instance,)).fetchone()
        self.run(
            "INSERT INTO instance_content_entries (id, instance_id, content_set_id, project_type, project_id, version_id, source_kind, "
            "server_requirement, client_requirement, enabled, added_at, modified_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'required', 'required', ?, ?, 0)",
            f"content:{self.rows}", instance, content_set or applied, type, project, version, kind, int(enabled), self.rows,
        )

    def run(self, sql: str, *args) -> None:
        self.connection.execute(sql, args)
        self.connection.commit()


@pytest.fixture
def database(tmp_path) -> Iterator[Database]:
    made = Database(tmp_path / "app.db")
    yield made
    made.connection.close()


def temp(database: Database) -> None:
    database.instance(TEMP, "Temp", "unmanaged", loader="neoforge", game_version="1.21.1")
    database.content(TEMP, "LNytGWDc", "UjX6dr61")
    database.content(TEMP, "1bokaNcj", "irjR7dHk")


def fabulously_optimized(database: Database) -> None:
    database.instance(PACK, "Fabulously Optimized", "modrinth_modpack", loader="fabric", game_version="26.3", pack=("1KVo5zza", "KARNmH1O"))
    database.content(PACK, "m5T5xmUy", "8qcmuwZa", kind="modrinth_modpack")
    database.content(PACK, "tN4E9NfV", "ffA5QMKH", kind="modrinth_modpack", type="resourcepack")
    # one in the pack that isn't on Modrinth
    database.content(PACK, None, None, kind="modrinth_modpack", type="resourcepack")


def scan(database: Database) -> list:
    return list(ModrinthScanner(database.path).scan())


def test_an_instance_of_your_own_adds_each_mod_for_its_loader_and_minecraft(database):
    temp(database)
    assert [(item.source, item.entry, item.name, item.version) for item in scan(database)] == [
        ("modrinth", {"project": "create", "loaders": "neoforge", "game_versions": "1.21.1"}, None, "6.0.10"),
        ("modrinth", {"project": "xaeros-minimap", "loaders": "neoforge", "game_versions": "1.21.1"}, None, "neoforge-26.6.0"),
    ]


def test_a_modpack_adds_the_pack_and_not_its_mods(database):
    fabulously_optimized(database)
    assert [(item.entry, item.name, item.version) for item in scan(database)] == [
        ("fabulously-optimized", None, "15.0.0-beta.5"),
    ]


def test_what_you_add_to_a_modpack_is_added_too(database):
    fabulously_optimized(database)
    database.content(PACK, "LNytGWDc", "UjX6dr61")
    database.content(PACK, "yfDziwn1", "FlcDHEv4", type="resourcepack")
    assert [item.entry for item in scan(database)] == [
        "fabulously-optimized",
        {"project": "create", "loaders": "fabric", "game_versions": "26.3"},
        # Resource packs aren't for a loader
        {"project": "yfDziwn1", "game_versions": "26.3"},
    ]


def test_by_id_and_title_when_the_app_hasnt_cached_the_project(database):
    temp(database)
    database.content(TEMP, "EsAfCjCV", "uAKA6Laj")
    database.content(TEMP, "zV5r3pPn", "GJTnQGfe")
    database.run("UPDATE cache SET alias = NULL WHERE id = 'LNytGWDc'")
    finds = scan(database)
    assert [(item.entry["project"], item.name, item.version) for item in finds] == [
        ("create", None, "6.0.10"),
        ("xaeros-minimap", None, "neoforge-26.6.0"),
        ("EsAfCjCV", None, "3.0.9"),
        ("zV5r3pPn", None, None),
    ]
    database.run("DELETE FROM cache WHERE id = 'LNytGWDc' AND data_type = 'project'")
    database.cache("project", "LNytGWDc", {"id": "LNytGWDc", "title": "Create"})
    assert (scan(database)[0].entry["project"], scan(database)[0].name) == ("LNytGWDc", "Create")


def test_disabled_and_inactive_content_isnt_added(database):
    content_set = database.instance(TEMP, "Temp", "unmanaged", loader="neoforge", game_version="1.21.1")
    database.content(TEMP, "LNytGWDc", "UjX6dr61", enabled=False)
    database.run(
        "INSERT INTO instance_content_sets (id, instance_id, name, source_kind, status, game_version, loader, created, modified) "
        "VALUES ('content-set:other', ?, 'Other', 'local', 'available', '1.20.1', 'forge', 0, 0)", TEMP,
    )
    database.content(TEMP, "1bokaNcj", "irjR7dHk", content_set="content-set:other")
    assert content_set != "content-set:other"
    assert scan(database) == []


def test_a_quilt_instance_takes_fabric_mods(database):
    database.instance(TEMP, "Temp", "unmanaged", loader="quilt", game_version="1.21.1")
    database.content(TEMP, "LNytGWDc", None)
    (item,) = scan(database)
    assert (item.entry, item.version) == ({"project": "create", "loaders": ["quilt", "fabric"], "game_versions": "1.21.1"}, None)


def test_every_find_is_one_the_modrinth_source_reads(database):
    temp(database)
    fabulously_optimized(database)
    database.content(TEMP, "EsAfCjCV", "uAKA6Laj")
    database.content(PACK, "LNytGWDc", "UjX6dr61")
    found = Found()
    for item in scan(database):
        found.add(item.source, item.entry)
    assert not found.skipped
    # Create is in both, and is watched once, as the first instance by name has it
    assert found.entries == {"modrinth": [
        "fabulously-optimized",
        {"project": "create", "loaders": "fabric", "game_versions": "26.3"},
        {"project": "xaeros-minimap", "loaders": "neoforge", "game_versions": "1.21.1"},
        {"project": "EsAfCjCV", "loaders": "neoforge", "game_versions": "1.21.1"},
    ]}


def test_only_the_instance_tables_and_cache_can_be_read(database):
    temp(database)
    database.run("CREATE TABLE minecraft_users (uuid TEXT, access_token TEXT)")
    database.run("INSERT INTO minecraft_users VALUES ('uuid', 'secret')")
    connection = connect(database.path)
    with pytest.raises(sqlite3.DatabaseError, match="prohibited"):
        connection.execute("SELECT access_token FROM minecraft_users").fetchall()
    with pytest.raises(sqlite3.DatabaseError, match="prohibited|not authorized"):
        connection.execute("SELECT * FROM instances JOIN minecraft_users").fetchall()
    # and nothing written, if read-only mode didn't stop it
    with pytest.raises(sqlite3.DatabaseError, match="not authorized|readonly"):
        connection.execute("DELETE FROM cache")
    assert connection.execute("SELECT count(*) FROM instances").fetchone() == (1,)
    connection.close()


def test_a_schema_it_doesnt_know_is_a_scan_error(database):
    temp(database)
    database.run("ALTER TABLE instance_links RENAME COLUMN link_kind TO kind")
    with pytest.raises(ScanError, match="link_kind"):
        scan(database)


def test_available_where_the_app_keeps_its_database(tmp_path, monkeypatch):
    assert not ModrinthScanner(tmp_path / "app.db").available()
    Database(tmp_path / "app.db").connection.close()
    assert ModrinthScanner(tmp_path / "app.db").available()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    assert data_dirs("darwin") == [tmp_path / "Library" / "Application Support" / "ModrinthApp"]
    assert data_dirs("win32") == [tmp_path / "Roaming" / "ModrinthApp"]
    assert data_dirs("linux") == [
        tmp_path / ".local" / "share" / "ModrinthApp", tmp_path / ".var" / "app" / "com.modrinth.ModrinthApp" / "data" / "ModrinthApp",
    ]


@pytest.mark.parametrize(
    "version,game_version,expected",
    [
        ("neoforge-1.21.1-26.6.0", "1.21.1", "neoforge-26.6.0"), ("mc26.3-0.9.3-neoforge", "26.3", "0.9.3-neoforge"),
        ("1.21-2.0", "1.21.0", "2.0"), ("6.0.10+mc1.21.1", "1.21.1", "6.0.10"), ("26.3.1", "26.3", "26.3.1"),
        ("15.0.0-beta.5", "26.3", "15.0.0-beta.5"), ("1.21.1", "1.21.1", None), ("fabric-1.21.1", "1.21.1", None),
        (None, "1.21.1", None), ("1.12.2", None, "1.12.2"),
    ],
)
def test_a_version_is_installed_without_minecrafts(version, game_version, expected):
    assert comparable(version, game_version) == expected
