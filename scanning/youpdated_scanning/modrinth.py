"""Minecraft modpacks and mods from the Modrinth App, for the modrinth source

- An instance installed from a modpack (``instance_links.link_kind`` ``modrinth_modpack``) adds the pack. Its mods (``source_kind`` ``modrinth_modpack``) update with the pack, so they aren't added
- Each mod, resource pack, or shader added from Modrinth to an instance, the pack's or one of your own
  (``source_kind`` ``local``, with a ``project_id``), is added with the instance's Minecraft version, and a mod with
  its loader, so only versions that fit the instance are reported
- Each is added by slug, which the app's cache of Modrinth's projects has, and otherwise by id. The installed
  version is the ``version_number`` of the version the instance has, without the Minecraft version, as the source
  reports it
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, ClassVar, Iterable

from youpdated.versions import release

from .base import Installed, ScanError

try:
    from youpdated.sources.modrinth import own_version
except ImportError:

    def own_version(number: str, game_versions: Iterable[str]) -> str:
        return number

TABLES = frozenset({"instances", "instance_links", "instance_content_sets", "instance_content_entries", "cache"})
LOADERS = {"quilt": ["quilt", "fabric"]}


def data_dirs(platform: str | None = None) -> list[Path]:
    """Where the Modrinth App keeps its data on ``platform``"""
    platform = platform or sys.platform
    home = Path.home()
    if platform == "darwin":
        return [home / "Library" / "Application Support" / "ModrinthApp"]
    if platform == "win32":
        return [Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming") / "ModrinthApp"]
    return [
        Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "ModrinthApp",
        home / ".var" / "app" / "com.modrinth.ModrinthApp" / "data" / "ModrinthApp",
    ]


def _only_known_tables(action: int, table: str | None, *_: Any) -> int:
    if action == sqlite3.SQLITE_READ and table not in TABLES:
        return sqlite3.SQLITE_DENY
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION):
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def connect(database: Path) -> sqlite3.Connection:
    """``database`` read-only, reading only ``TABLES``"""
    connection = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)
    connection.set_authorizer(_only_known_tables)
    return connection


class ModrinthScanner:
    name: ClassVar[str] = "modrinth"
    summary: ClassVar[str] = "Minecraft modpacks and mods from the Modrinth App"
    sources: ClassVar[tuple[str, ...]] = ("modrinth",)

    def __init__(self, database: Path | None = None) -> None:
        self.database = database

    def _database(self) -> Path | None:
        if self.database is not None:
            return self.database
        return next((path / "app.db" for path in data_dirs() if (path / "app.db").is_file()), None)

    def available(self) -> bool:
        database = self._database()
        return database is not None and database.is_file()

    def scan(self) -> Iterable[Installed]:
        database = self._database()
        if database is None:
            return []
        try:
            connection = connect(database)
            try:
                return list(self.read(connection))
            finally:
                connection.close()
        except sqlite3.Error as exc:
            raise ScanError(f"cannot read the Modrinth App's instances from {database}: {exc}") from None

    def read(self, connection: sqlite3.Connection) -> Iterable[Installed]:
        instances = connection.execute(
            """SELECT i.id, s.game_version, s.loader, l.link_kind, l.modrinth_project_id, l.modrinth_version_id
               FROM instances i
               LEFT JOIN instance_content_sets s ON s.id = i.applied_content_set_id
               LEFT JOIN instance_links l ON l.instance_id = i.id
               ORDER BY i.name, i.id"""
        ).fetchall()
        for instance, game_version, loader, link, pack, pack_version in instances:
            if link == "modrinth_modpack" and pack:
                slug, title = self.project(connection, pack)
                yield Installed(
                    "modrinth", slug or pack, None if slug else title,
                    comparable(self.version(connection, pack_version), game_version),
                )
            added = connection.execute(
                """SELECT e.project_type, e.project_id, e.version_id
                   FROM instance_content_entries e JOIN instances i ON i.applied_content_set_id = e.content_set_id
                   WHERE i.id = ? AND e.source_kind = 'local' AND e.project_id IS NOT NULL AND e.enabled
                   ORDER BY e.project_type, e.added_at, e.id""",
                (instance,),
            ).fetchall()
            for project_type, project, version in added:
                slug, title = self.project(connection, project)
                entry: dict[str, Any] = {"project": slug or project}
                if project_type == "mod" and loader:
                    loaders = LOADERS.get(loader, [loader])
                    entry["loaders"] = loaders if len(loaders) > 1 else loaders[0]
                if game_version:
                    entry["game_versions"] = game_version
                yield Installed(
                    "modrinth", entry, None if slug else title, comparable(self.version(connection, version), game_version)
                )

    def project(self, connection: sqlite3.Connection, project: str) -> tuple[str | None, str | None]:
        """``project``'s slug and title, if the app has it cached"""
        row = connection.execute(
            "SELECT alias, data FROM cache WHERE data_type = 'project' AND id = ?", (project,)
        ).fetchone()
        if row is None:
            return None, None
        alias, data = row
        title = _field(data, "title")
        return (alias if isinstance(alias, str) and alias.strip() else _field(data, "slug")), title

    def version(self, connection: sqlite3.Connection, version: str | None) -> str | None:
        """``version``'s number, as the modrinth source reports it, if the app has it cached"""
        if not version:
            return None
        row = connection.execute("SELECT data FROM cache WHERE data_type = 'version' AND id = ?", (version,)).fetchone()
        return _field(row[0], "version_number") if row else None


def comparable(version: str | None, game_version: str | None) -> str | None:
    """``version`` as the source reports it, unless it reads as the Minecraft version: each release for it would compare as that"""
    if version and game_version:
        version = own_version(version, [game_version])
        if release(version) == release(game_version):
            return None
    return version


def _field(data: Any, key: str) -> str | None:
    """``key`` of a cached record, which the app stores as JSON text"""
    if not isinstance(data, (str, bytes)):
        return None
    try:
        record = json.loads(data)
    except ValueError:
        return None
    value = record.get(key) if isinstance(record, dict) else None
    return value.strip() if isinstance(value, str) and value.strip() else None
