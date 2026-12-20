# Adding your own source

A source is one class with two methods. This guide builds a complete, working one: a `pypi` source that reports new releases of a Python package.

> Youpdated now ships a fuller `pypi` source ([youpdated/sources/pypi.py](youpdated/sources/pypi.py)).
> The version here is kept short to teach the contract. If you build it to follow along, give it
> another `name`: duplicate named plugins are ignored.

- [The contract](#the-contract)
- [Two ways to add one](#two-ways-to-add-one)
- [Step 1: normalize config into targets](#step-1-normalize-config-into-targets)
- [Step 2: fetch updates](#step-2-fetch-updates)
- [The complete source](#the-complete-source)
- [Notes](#notes)
- [Testing it](#testing-it)
- [Shipping it as a package](#shipping-it-as-a-package)
- [Checklist](#checklist)

## The contract

From [youpdated/sources/base.py](youpdated/sources/base.py):

```python
class Source(Protocol):
    name: ClassVar[str]      # the key users write under `sources:` in config
    summary: ClassVar[str]   # one line shown by `youpdated sources`

    def targets(self, entries: list[Any]) -> list[Target]:
        """Normalize raw config entries into targets."""

    def fetch(self, target: Target, client: Client) -> Iterable[Update]:
        """Fetch current items for one target."""
```

The split matters: `targets()` is pure config parsing and never touches the network, so `youpdated check --test` can validate a config without sending a request. `fetch()` does the network work and is called once per target, possibly on several threads at once.

Import everything a source needs from `youpdated` itself. That contract (`name`, `summary`, `targets()`, `fetch()`, `caches`, `shared_caches`, the `Client.get()` arguments, and the helpers shown) is provisional in 1.0: until at least 1.1, a minor release may change it, and the [changelog](CHANGELOG.md) will say how. A plugin should allow only the minor release it was tested with, like `youpdated>=1.0,<1.1`. The same goes for the hooks for `youpdated add` under [Recognizing your entries](#recognizing-your-entries) and [Values only a fetch can place](#values-only-a-fetch-can-place), which may stay provisional for longer. See [what the library promises](docs/library.md#provisional-writing-sources).

## Two ways to add one

**In-tree** for a source you want in the project itself:

1. Create `youpdated/sources/yourname.py`
2. Decorate the class with `@register`
3. Import it in [youpdated/sources/\_\_init\_\_.py](youpdated/sources/__init__.py)

**As a separate package**: for a source you want to distribute without forking. Declare a
`youpdated.sources` entry point and Youpdated finds it automatically; see
[Shipping it as a package](#shipping-it-as-a-package).

## Step 1: normalize config into targets

Every source accepts two config shapes: a bare value and a mapping:

```yaml
sources:
  pypi:
    - httpx                    # bare
    - package: rich            # mapping
      name: Rich
```

`entry_fields()` collapses both into a dict, so you never branch on the shape yourself:

```python
from youpdated import ConfigEntryError, Target, entry_fields, require


def targets(self, entries: list[Any]) -> list[Target]:
    targets = []
    for entry in entries:
        # "httpx" becomes {"package": "httpx"}; a mapping passes through.
        fields = entry_fields(entry, "package", self.name)
        package = str(require(fields, "package", self.name)).strip()
        if "/" in package or not package:
            raise ConfigEntryError(f"sources.{self.name}: `{package}` is not a package name")
        targets.append(
            Target(source=self.name, key=package, label=fields.get("name"), params={})
        )
    return targets
```

A `Target` has four fields you set, by keyword like every field of `Target` and `Update`:

| Field | Purpose |
| --- | --- |
| `source` | Your source's `name`. |
| `key` | **Stable identity.** Scopes deduplication and appears in reports. Never let it vary between runs for the same thing. |
| `label` | Optional friendly name. Falls back to `key`. May be filled in during `fetch()` once you learn it. |
| `params` | Anything `fetch()` needs (resolved URLs, watch lists, channel names) |

Raise `ConfigEntryError` for anything you can't parse. The message is shown to the user verbatim,
so name the offending value and say what was expected.

## Step 2: fetch updates

`fetch()` gets one target and the shared `Client`. **Always use that client** never `httpx` or `requests` directly. It applies the user's proxy, rotates user agents, paces requests per host, and keeps no cookies.

```python
def fetch(self, target: Target, client: Client) -> Iterable[Update]:
    fetched = client.get(f"https://pypi.org/pypi/{target.key}/json", conditional=True)
    if fetched is None:          # 304 Not Modified, or --test mode
        return []
    doc = fetched.json()
    ...
```

`client.get()` returns a `Fetched` (with `.content`, `.text`, `.json()`, `.status`) or `None`.
Useful arguments:

| Argument | Use for |
| --- | --- |
| `conditional=True` | Send ETag/Last-Modified and get `None` on a 304. Use it for anything polled repeatedly. |
| `soft_statuses=(404,)` | Return the response instead of raising, when a status is expected. itch answers 404 for a game with no devlog. |
| `headers={...}` | Extra request headers. The user agent is added for you. These are dropped on a redirect to another host, so put a key or token here, never in the URL, which `-v`, `--test`, and errors print. |
| `retries=0` | Skip retries when you're probing a fallback and want to fail fast. |

Any other non-200 raises `FetchError`, which the runner catches and reports without killing.

If the feed is RSS or Atom, don't parse it yourself:

```python
from youpdated import parse_feed

return parse_feed(fetched.content, source=self.name, target=target.key, tags=("release",))
```

A body that isn't a feed, such as a web page, raises `FetchError` instead of reading as an empty feed. A fetch that returns nothing counts as a target with nothing in it, and a first fetch records that as its baseline, so raise rather than return `[]` when you can't tell what the target holds.

Update fields are cleaned when an `Update` is made: control characters and lone surrogates are dropped and a non-string title becomes text, so the terminal, `--rss`, and `--json` are safe from what a site sends.

## The complete source

```python
"""A example Youpdated source for PyPI package releases."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, ClassVar, Iterable

from youpdated import (
    Client,
    ConfigEntryError,
    Target,
    Update,
    entry_fields,
    parse_iso,
    register,
    require,
)

MAX_VERSIONS = 10


@register
class PyPISource:
    name: ClassVar[str] = "pypi"
    summary: ClassVar[str] = "New releases of a PyPI package"

    def targets(self, entries: list[Any]) -> list[Target]:
        targets = []
        for entry in entries:
            fields = entry_fields(entry, "package", self.name)
            package = str(require(fields, "package", self.name)).strip()
            if "/" in package or not package:
                raise ConfigEntryError(f"sources.{self.name}: `{package}` is not a package name")
            targets.append(
                Target(source=self.name, key=package, label=fields.get("name"), params={})
            )
        return targets

    def fetch(self, target: Target, client: Client) -> Iterable[Update]:
        fetched = client.get(f"https://pypi.org/pypi/{target.key}/json", conditional=True)
        if fetched is None:
            return []

        doc = fetched.json()
        latest = doc["info"]["version"]

        dated = []
        for version, files in (doc.get("releases") or {}).items():
            if not files or all(f.get("yanked") for f in files):
                continue
            dated.append((version, parse_iso(files[0].get("upload_time_iso_8601"))))
        dated.sort(
            key=lambda pair: pair[1] or datetime.min.replace(tzinfo=timezone.utc), reverse=True
        )

        return [
            Update(
                source=self.name,
                target=target.key,
                uid=f"version:{version}",
                title=f"{target.key} {version}",
                url=f"https://pypi.org/project/{target.key}/{version}/",
                published=published,
                version=version,
                body=doc["info"].get("summary"),
                tags=("release",) + (("latest",) if version == latest else ()),
            )
            for version, published in dated[:MAX_VERSIONS]
        ]
```

`parse_iso()` reads an API's ISO 8601 timestamp, taking one with no zone as UTC, and returns `None` for anything it can't read.

## Notes

### The uid is the deduplication system

`uid` decides whether an item is "new".

- **Stable** across runs for the same item. Derive it from an upstream id, version, or permalink.
- **Don't** derive it from anything that changes on its own: a timestamp, a position in a list, a relative date, a view count, `hash()` (randomized per process).
- Unique **within a target** only. Deduplication is scoped to `(source, target, uid)`, so two packages can both use `version:1.0`.

```python
uid=f"version:{version}"        # good: stable, tied to the item
uid=f"{datetime.now()}"         # broken: new every run, reports forever
uid=str(index)                  # broken: shifts as items are added
```

When an upstream gives you no id at all, fingerprint the content: hash the fields that define the item. [itch.py](youpdated/sources/itch.py) does this for game builds: filenames, sizes, and the update timestamp hash into one uid.

### Tags are what users filter on

`tags`: a user's `ignore:` rules match against them, so a type
untagged is not able to be hidden. Tag each update with what it *is*,
using the vocabulary already in use where it fits: `release`, `prerelease`,
`tag`, `commit`, `latest`, `devlog`, `news`, `video`, `item`, and add your own
where needed.

```python
tags=("release",) + (("prerelease",) if item["draft_or_rc"] else ())
```

Tags are additive, and an update is dropped if **any** of its tags is ignored.
So describing an item from several angles at once is the point: tagging a
release candidate `("release", "prerelease")` lets one user ignore every
release and another ignore only the candidates.

You do not need to handle `ignore` yourself. It is lifted off the config entry
before `targets()` ever sees it, and applied to whatever you return.

### Set `version` on anything versioned

`version`: a user's `versions:` rules (only major bumps, only versions above
`3.13`) compare it, so set it on every item that is a version, even when the
title repeats it. Pass it as upstream writes it (`v3.15.0rc1`, `1.25.0_2`);
only its numbers are compared. Leave it `None` on items that aren't versions,
such as posts and commits, which the rules never filter. Like `ignore`,
`versions` is lifted off the config entry before `targets()` sees it. A
`match:` pattern is compared with the whole of `version`, which is another
reason to pass it as upstream writes it.
Tag prereleases `prerelease`: `bump` counts only the first one toward a
version, and an untagged version counts as a final release.

### Listing the latest release

If your source lists only the newest few items, a busy upstream can push a
release off the list before it's seen. When the latest release is in the
document you already fetch, list it always. When it takes a request of its
own, ask only if `target.track_latest` is set, and add it only if it isn't
listed already, under the uid it would have there.

### Filling in a label during fetch

Sometimes the friendly name is only available from the response. Assign it to `target.label`; the renderers pick it up:

```python
if not target.label:
    target.label = doc["info"].get("name")
```

### Caching a resolved value

`client.state` is a small key-value store for things that are expensive to resolve and never change: the Steam source caches appid to name there, so it looks it up once:

```python
cached = client.state.cache_get("my_namespace", key) if client.state else None
if cached is None:
    cached = expensive_lookup()
    if client.state:
        client.state.cache_set("my_namespace", key, cached)
```

`client.state` may be `None`: [`newer()`](docs/library.md) and in-memory library use fetch without history, so a source must still work without its cache.

If the key is the target's `key`, list the namespace on the source so `youpdated rm --wipe` forgets it with the rest of the target's history:

```python
caches: ClassVar[tuple[str, ...]] = ("my_namespace",)
```

A namespace shared by every target, like YouTube's list of Invidious instances, goes in `shared_caches` instead; `--wipe` on any of the source's targets clears it whole:

```python
shared_caches: ClassVar[tuple[str, ...]] = ("my_shared_namespace",)
```

### Recognizing your entries

`youpdated add <value>` works without a source when only one source claims the value. To use, add an optional `claim()` returning the config entry for a value that can only be yours, or `None`. `accepted()` returns the entry if your `targets()` reads it, and `url_parts()` splits a URL.

These hooks, and the ones in the next section, serve `youpdated add` and the apps' preview. They may still change in a minor release, so `accepted()` lives with them in `youpdated.sources.base` rather than in `youpdated`. A plugin that uses them should pin a compatible range, like `youpdated>=1.2,<1.3`:

```python
from youpdated import url_parts
from youpdated.sources.base import accepted

def claim(self, value: str) -> str | None:
    """A project page on pypi.org"""
    url = url_parts(value)
    if url and url[0] == "pypi.org" and url[1].startswith("/project/"):
        return accepted(self, url[1].split("/")[2])
    return None
```

Claim only what is distinguishable and unique: a host you own, or a shape no other source uses. A bare name like `httpx` could be several sources' entry, and two sources claiming a value stops both from getting it. Like `targets()`, `claim()` must not touch the network.

A source that can read anything of a shape, like `webpage` reading any URL, sets `fallback`. Its claim counts only when no other source claims the value. It never claims a GitHub or itch.io URL away from the source made for it:

```python
fallback: ClassVar[bool] = True
```

A source whose items never have a version, like videos or news posts, sets `versioned` false so `check` warns when an entry gives it `versions:` or `installed:` rules, which would do nothing, and the apps hide those settings. `noun` is what one item is called, for lines like `12 new videos`; it's `update` when unset. A source whose items only sometimes have one, like `feed` reading it from a title, keeps `versioned` and leaves those items' `version` as `None`:

```python
versioned: ClassVar[bool] = False
noun: ClassVar[str] = "video"
```

`skip_tags` lists tags of your items commonly skipped, and the apps' Filters show a toggle for each that writes the entry's `ignore:`. Only offer a tag every fetch path sets:

```python
skip_tags: ClassVar[tuple[str, ...]] = ("short", "upcoming")
```

An item that isn't released yet, like a scheduled stream or an announced release, is held back until it is, then reported once (see [Upcoming items](docs/configuration.md#upcoming-items)). Date it for when it goes out and the runner does the rest: anything dated in the future is upcoming. When the site says an item is upcoming but not when (YouTube's feed dates a stream when it was scheduled), add the `upcoming` tag, and the item is upcoming until a fetch lists it without the tag.

A value that's plainly yours but names nothing to watch (a GitHub account's page for the git source) can be refused: raise `ConfigEntryError` from `claim()` with what to do instead. Unless another source claims the value, that message is the error, so a fallback doesn't take it:

```python
if account is not None:
    raise ConfigEntryError(f"`{value}` is the page of {name} on {host}, not a repo. ...")
```

### Values only a fetch can place

Some values point at what to watch without naming it: a YouTube video's channel is only on the video's page. `resolves()` says if a value is one of these, without the network, and `resolve()` fetches through the client and returns `(entry, why)`. `youpdated add` and the apps' preview call it before any claim, and show `why` with what was found. Raise `FetchError` if it can't be found:

```python
def resolves(self, value: str) -> bool:
    return _video_url_id(value) is not None

def resolve(self, value: str, client: Client) -> tuple[str, str]:
    fetched = client.get(f"https://www.youtube.com/watch?v={_video_url_id(value)}")
    ...
    return handle, "the video's channel"
```

A fallback can also offer other sources' entries in its place, after it fetches: `instead(target, client)` returns `(source, entry, why)` tuples, like the feed a page links. Within one lookup the client reuses what it fetched, so the source's own `fetch()` doesn't send the request twice. When your entry fails and an offered one works, only the working ones are offered.

### Thread

Targets are fetched concurrently. Keep everything in local variables or on the `Target`; don't mutate shared state on the source instance.

## Testing it

The suite is offline. `respx` intercepts requests and fails on anything unmocked.

Save a real payload as a fixture:

```sh
curl -s https://pypi.org/pypi/httpx/json -o tests/fixtures/pypi_httpx.json
```

Then test against it. The `client` fixture from [tests/conftest.py](tests/conftest.py) gives you a zero-jitter client with in-memory state:

```python
import httpx
import respx

from youpdated import get_source
from .conftest import fixture


@respx.mock
def test_pypi_releases(client):
    respx.get("https://pypi.org/pypi/httpx/json").mock(
        return_value=httpx.Response(200, content=fixture("pypi_httpx.json"))
    )
    source = get_source("pypi")
    (target,) = source.targets(["httpx"])
    updates = list(source.fetch(target, client))

    assert updates
    assert all(u.uid == f"version:{u.version}" for u in updates)
    assert sum("latest" in u.tags for u in updates) == 1
    dated = [u.published for u in updates if u.published]
    assert dated == sorted(dated, reverse=True)      # newest first
```

Worth covering explicitly:

- Both config shapes normalize to the same `key`
- Bad entries raise `ConfigEntryError`
- Uids are stable: fetch the same payload twice, compare uids
- Any expected-error path (a soft 404 returning `[]` rather than raising)

Run with `PYTHONPATH=$PWD .venv/bin/python -m pytest` (on Windows,
`$env:PYTHONPATH=$PWD; .venv\Scripts\python -m pytest`).

## Shipping it as a package

Youpdated discovers sources through the `youpdated.sources` entry point group, so a plugin needs
no changes to this repo:

```toml
# pyproject.toml of your plugin package
[project]
name = "youpdated-pypi"
version = "0.1.0"
dependencies = ["youpdated>=1.0,<1.1"]

[project.entry-points."youpdated.sources"]
pypi = "youpdated_pypi:PyPISource"
```

Install it alongside Youpdated and it appears immediately:

```console
$ pip install youpdated-pypi
$ youpdated sources
  ...
  pypi       New releases of a PyPI package
```

Users then configure it like any built-in source. A plugin that fails to import is skipped.

## Checklist

- [ ] `name` and `summary` set as `ClassVar`s
- [ ] `targets()` does no network I/O
- [ ] Both config shapes accepted via `entry_fields()`
- [ ] Bad config raises `ConfigEntryError` naming the bad value
- [ ] `key` is stable across runs
- [ ] `uid` is stable and derived from the item, never from the clock or list position
- [ ] All requests go through `client.get()`
- [ ] `conditional=True` on anything polled repeatedly
- [ ] Expected non-200s handled with `soft_statuses`; real failures left to raise
- [ ] Returns `[]` rather than inventing an update
- [ ] `published` is timezone-aware UTC (or `None`)
- [ ] `tags` describe the update type, so `ignore:` rules can match them
- [ ] `version` is set on items that are versions, so `versions:` rules can compare them
- [ ] Tests cover parsing, both config shapes, and uid stability
- [ ] Imports only from `youpdated` (besides `claim()` helpers)
- [ ] Optional: `claim()` for values only this source can mean, `caches` for namespaces keyed by target
- [ ] Registered: `@register` plus an import, or an entry point
