"""Steam patch notes, news, and builds for a game.

Config can be an appid; the store name is resolved and cached locally so reports stay readable

Builds (``watch: [news, builds]``) come from Steam's product info, with an anonymous logon (see ``steampics``)
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, ClassVar, Iterable
from urllib.parse import quote

from ..http import Client, FetchError
from ..models import UPCOMING, Target, Update
from ..registry import register
from .base import ConfigEntryError, accepted, entry_fields, require, url_parts
from .feed import parse_feed
from .steampics import PicsSession

NAME_CACHE = "steam_app_names"
# Store event types of update posts: small, regular, and major updates
UPDATE_EVENTS = "12,13,14"
PICS_SESSION = "steam:pics"
VALID_WATCH = ("news", "builds")
PUBLIC = "public"


def _timestamp(value: Any) -> datetime | None:
    """Product info has Unix times as strings"""
    try:
        return datetime.fromtimestamp(int(value), timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _description(branch: dict[str, Any], name: str) -> str | None:
    """Description of a game's branch, unless it's the branch's name again"""
    text = str(branch.get("description") or "").strip()
    return text if text and text.casefold() != name.casefold() else None


@register
class SteamSource:
    name: ClassVar[str] = "steam"
    summary: ClassVar[str] = "Patch notes, news, and builds for Steam games"
    versioned: ClassVar[bool] = False
    noun: ClassVar[str] = "post"
    # Events and release dates are dated ahead
    skip_tags: ClassVar[tuple[str, ...]] = ("upcoming",)
    caches: ClassVar[tuple[str, ...]] = (NAME_CACHE,)

    def claim(self, value: str) -> str | None:
        """plain number, or store, community, or SteamDB page for an app"""
        url = url_parts(value)
        if value.isdigit() or (
            url and url[0] in ("store.steampowered.com", "steamcommunity.com") and "/app/" in url[1]
        ):
            return accepted(self, value)
        match = re.match(r"/app/(\d+)(?:/|$)", url[1]) if url and url[0] == "steamdb.info" else None
        return accepted(self, match.group(1)) if match else None

    def targets(self, entries: list[Any]) -> list[Target]:
        targets = []
        for entry in entries:
            fields = entry_fields(entry, "appid", self.name)
            raw = str(require(fields, "appid", self.name)).strip()
            match = re.fullmatch(r"(\d+)", raw) or re.search(r"(?:^|/)app/(\d+)(?:[/?#]|$)", raw)
            if not match:
                raise ConfigEntryError(
                    f"sources.{self.name}: `{raw}` is not an appid or a store URL"
                )
            appid = match.group(1)

            watch = fields.get("watch") or ["news"]
            if isinstance(watch, str):
                watch = [watch]
            if not isinstance(watch, list) or any(w not in VALID_WATCH for w in watch):
                raise ConfigEntryError(
                    f"sources.{self.name}: unknown watch {watch!r} for {appid}; "
                    f"valid options are {list(VALID_WATCH)}"
                )

            targets.append(
                Target(
                    source=self.name,
                    key=appid,
                    label=fields.get("name"),
                    params={
                        "watch": list(watch),
                        "branches": self._branches(fields.get("branches"), appid, watch),
                    },
                )
            )
        return targets

    def _branches(self, value: Any, appid: str, watch: list[str]) -> list[str]:
        if value is None:
            return [PUBLIC]
        if "builds" not in watch:
            raise ConfigEntryError(
                f"sources.{self.name}: `branches:` for {appid} needs `watch: [news, builds]`"
            )
        names = [str(b).strip() for b in (value if isinstance(value, list) else [value])
                 if isinstance(b, (str, int, float))]
        if not names or not all(names) or (isinstance(value, list) and len(names) != len(value)):
            raise ConfigEntryError(
                f"sources.{self.name}: `branches:` for {appid} must be a branch name or a list "
                f"of them, like [public, beta], not {value!r}"
            )
        return list(dict.fromkeys(names))

    def fetch(self, target: Target, client: Client) -> Iterable[Update]:
        if not target.label:
            target.label = self._app_name(target.key, client)

        watch = target.params.get("watch") or ["news"]
        updates: list[Update] = []
        if "news" in watch:
            updates.extend(self._news(target, client))
        if "builds" in watch:
            updates.extend(self._builds(target, client))
        return updates

    def _news(self, target: Target, client: Client) -> list[Update]:
        url = (
            f"https://store.steampowered.com/feeds/news/app/{target.key}/"
            "?cc=US&l=english"
        )
        fetched = client.get(url, conditional=True)
        if fetched is None:
            return []

        updates = parse_feed(
            fetched.content,
            source=self.name,
            target=target.key,
            tags=("news",),
            add_links=target.add_links,
        )
        updates = [replace(u, body=u.body.replace("\\[", "[")) if u.body else u for u in updates]
        if target.track_latest:
            latest = self._latest_update_post(target, client)
            if latest is not None and all(u.uid != latest.uid for u in updates):
                updates.append(latest)
        return updates

    def _builds(self, target: Target, client: Client) -> list[Update]:
        """The current build of each watched branch"""
        with client.shared(PICS_SESSION, lambda: PicsSession(client)) as pics:
            app = pics.app(int(target.key))
        if app is None:
            return []
        if app.info is None:
            raise FetchError(f"Steam has no app {target.key}")
        depots = app.info.get("depots")
        branches = depots.get("branches") if isinstance(depots, dict) else None
        if not isinstance(branches, dict) or not branches:
            if app.missing_token:
                raise FetchError(f"Steam shows app {target.key}'s builds only to its owners")
            raise FetchError(f"Steam lists no builds for app {target.key}")

        updates = []
        for name in target.params.get("branches") or [PUBLIC]:
            branch = branches.get(name)
            if not isinstance(branch, dict):
                raise FetchError(
                    f"app {target.key} has no `{name}` branch; it has {', '.join(sorted(branches))}"
                )
            build = branch.get("buildid")
            if not build:
                continue
            public = name == PUBLIC
            updates.append(
                Update(
                    source=self.name,
                    target=target.key,
                    uid=f"build:{name}:{build}",
                    title=f"New build: {build}" if public else f"New build on {name}: {build}",
                    # Only a link, not actually fetched from steamdb
                    url=f"https://steamdb.info/patchnotes/{build}/"
                    if public
                    else f"https://steamdb.info/app/{target.key}/depots/?branch={quote(name, safe='')}",
                    published=_timestamp(branch.get("timeupdated"))
                    or _timestamp(branch.get("timebuildupdated")),
                    body=_description(branch, name),
                    tags=("build",) if public or name.casefold() == UPCOMING else ("build", name),
                )
            )
        return updates

    def _latest_update_post(self, target: Target, client: Client) -> Update | None:
        """The newest patch notes post"""
        fetched = client.get(
            "https://store.steampowered.com/events/ajaxgetadjacentpartnerevents/"
            f"?appid={target.key}&count_before=0&count_after=1"
            f"&event_type_filter={UPDATE_EVENTS}&lang_list=0",
            conditional=True,
        )
        if fetched is None:
            return None
        try:
            event = (fetched.json().get("events") or [None])[0]
        except (ValueError, AttributeError):
            return None
        if not isinstance(event, dict) or not event.get("gid"):
            return None
        posted = (event.get("announcement_body") or {}).get("posttime")
        posted = posted or event.get("rtime32_start_time")
        page = f"https://store.steampowered.com/news/app/{target.key}/view/{event['gid']}"
        return Update(
            source=self.name,
            target=target.key,
            uid=page,
            title=str(event.get("event_name") or "").strip() or "(untitled)",
            url=page,
            published=datetime.fromtimestamp(posted, timezone.utc)
            if isinstance(posted, int)
            else None,
            tags=("news",),
        )

    def icon(self, target: Target, client: Client) -> str | None:
        """Store's header image. Newer apps keep it at a hashed path for appdetails"""
        fetched = client.get(
            f"https://store.steampowered.com/api/appdetails?appids={target.key}&l=english"
        )
        if fetched is None:
            return None
        try:
            data = (fetched.json().get(target.key) or {}).get("data") or {}
        except (ValueError, AttributeError):
            return None
        return data.get("header_image") or data.get("capsule_image")

    def _app_name(self, appid: str, client: Client) -> str | None:
        """Resolve store name once then cache"""
        state = client.state
        if state is not None:
            cached = state.cache_get(NAME_CACHE, appid)
            if cached:
                return cached
        try:
            fetched = client.get(
                f"https://store.steampowered.com/api/appdetails?appids={appid}&l=english"
            )
        except FetchError:
            return None
        if fetched is None:
            return None
        try:
            payload = fetched.json().get(appid) or {}
            name = (payload.get("data") or {}).get("name")
        except (ValueError, AttributeError):
            return None
        if name and state is not None:
            state.cache_set(NAME_CACHE, appid, name)
        return name
