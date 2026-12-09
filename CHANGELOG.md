# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **`youpdated migrate`, run before v1.0.0.** v1.0.0 drops conversions and migrations from older beta versions, and reads only configs and history in the v1 format, so v0.7.0 is the release to convert them. `migrate` updates every config in the app folder and its history (or one with `-c`), and keeps comments and layout. It moves the default `config.yaml` and `state.sqlite3` from before named configs into `configs/` and `history/`, moves settings still at the top level under `settings:`, lists `github:` entries under `git:`, upgrades the history, and marks both as the v1 format. `--test` lists the changes without making them. Until it's run `check` will have warnings. The engine runs the same steps the first time it opens a config and history, so the Mac and Windows apps migrate automatically. See [Upgrading to v1](docs/configuration.md#upgrading-to-v1).
- **`about: version: 1`** at the top of a config gives its format. `init`, the apps, and `migrate` write it. A config from a newer format is refused with a message to update Youpdated.

- **Better handling of sources without versions** (#106): YouTube videos, Steam news, and feed posts.
  - `titles: {match: [...], ignore: [...]}` on an entry filters by title, with the same patterns as `versions: {match:}`, in any case.
  - `versions: {from: title}` reads a version from each title or `from: 'Flight (\d+)'` with a pattern you set, so `bump:`, `min:`, `match:`, and `installed:` work on a channel's or game's posts.
  - `check` warns when `versions:` or `installed:` is set on a `youtube` or `steam` entry without `from:`, as every item passes them.
  - Five or more new items without versions from one entry show as one line, `12 new videos, newest: ...`, in the terminal (`-v` lists each) and in Discord, Slack, and ntfy. `json` webhooks and commands still get every item.
  - When five or more items come back and all of them are new, `check` notes that older ones may be missing, since a source lists only its newest (15 for a channel's feed). `--json` lists those targets in `gaps`.
  - A YouTube channel's `include: [videos, shorts, live]` watches only those kinds of upload, through YouTube's own filtered playlists, so it's the same whether the official feed, Invidious, or the Data API answers. A playlist of a channel's uploads (`UU...`) is now read newest first, like the channel.
  - YouTube videos are also tagged `short` (from the official feed, or any path with `include: shorts`), and `live` or `upcoming` (from Invidious), so `ignore: [short]` works when the feed answers.
  - The apps' `targets.list` and `targets.preview` have `versioned`, and `targets.list` has `noun`. On Mac and Windows, a channel or Steam game no longer offers version rules in **Filters…** or **Installed Version…** unless its entry reads versions with `from:`, even in Add before its first fetch, and Following shows its latest video's or post's title under its name.
  - **Filters…** in the apps has toggles for the tags a source offers to skip: **Skip Shorts** and **Hide upcoming items** for a YouTube channel, and **Hide upcoming items** for a Steam game or feed. Each writes the entry's `ignore:`. `filters.get` has `skip_tags`, and `filters.set` takes them.
  - For source plugins: optional `versioned`, `noun`, and `skip_tags` class attributes, see [ADDING_SOURCES.md](ADDING_SOURCES.md).
- **Upcoming items.** An item that isn't released yet (a scheduled stream or premiere, posts dated in the future, announced releases, etc.) is no longer reported when it's found, or recorded as seen, and is reported once it's released. Everything dated more than 10 minutes ahead counts. A YouTube video the channel's feed lists with no views is considered a scheduled stream or premiere, and an Invidious premiere is dated when it starts. Each is tagged `upcoming`, and `ignore: [upcoming]` hides them. `settings.notify_upcoming: true` also reports each one when it's first found: in its own panel in the terminal, under `upcoming` in `--json`, as `Upcoming: ...` in `--rss`, Discord, Slack, and ntfy, and to `json` webhooks and commands. The Mac and Windows apps list them in an **Upcoming** section above the updates, with when each is due. New engine op `upcoming.list`. `newer()` leaves out an announced release. See [Upcoming items](docs/configuration.md#upcoming-items).
- **13 new sources!** Package registries: `crates` (crates.io), `go` (the Go module proxy), `rubygems`, `packagist`, `nuget`, and `maven` (Maven Central, or any repository with `repository:`). Apps: `sparkle` (a Mac app's Sparkle appcast), `appstore` (Apple's App Store, by app number or bundle id, with `country:`), `flathub`, `fdroid`, and `winget`. Games: `gog` (a game's builds, by product id; `add` looks up a store page's id) and `modrinth` (with `loaders:` and `game_versions:`). Each one's pages are recognized by `youpdated add`, so a bare word such as `express` now lists more sources to pick from. An `.xml` URL with `appcast` or `sparkle` in its path, or one with a final section containing `appcast`, is added as `sparkle`, not `feed`. See [Identifier details](docs/configuration.md#identifier-details).
- **`youpdated list` command** (#82). Lists watched targets with the latest known version from history, not fetches. An item without a version shows a title, and a `bump:` target shows its highest release. `TEXT` and `-s` to specify, `--sort name|newest` to order, and `--json` output gives the fields of the app's `targets.list` with `stale` and `highest`. A target is flagged `⚠ failing` when its last check failed and it hasn't fetched cleanly in 12 hours. See [the command reference](docs/usage.md#command-reference).
- **Webhook and command edit support in the apps** (#83). **Settings → Notifications** on Mac and Windows can add, edit, and remove `settings.notify` webhooks (URL, format, headers, priorities, and if it waits for the digest) and commands. **Send test** sends an example update before it is saved. The config is edited in place: only the changed option is rewritten, and a webhook with default options is written as its bare URL. A webhook on **Automatic** keeps following its URL, and a chosen format stays chosen even when it matches the guess. New engine ops `notify.get`, `notify.set`, and `notify.test`, and error code `notify_failed`.
- **`youpdated add` can now look up further information to find a source.** For a web page or YouTube video it asks before fetching, then shows what it found with the newest item. A page that links a feed offers it, so a blog, Mastodon profile, or Bluesky profile becomes a `feed`, and a page naming a version lists both to pick from. A YouTube video, `youtu.be`, Shorts, or live link adds the channel's `@handle`. Refusing the fetch adds the page as given. Everything else is added as normal, with nothing sent. `-y`/`--yes` fetches without asking and takes the best match, and `--no-check` adds a page as given without asking. Without a terminal, nothing is fetched unless `-y` is passed. The apps' preview (`targets.preview`) does the same lookups and returns the best match's `source` and `entry`. See [the command reference](docs/usage.md#command-reference).
- **Engine clients are told apart.** The engine now keeps the `client.name` a client sends in `hello`. `status` and `list --json` have a new `last_run_client` field: when `last_run_by` is `app`, it names the client whose check ran last, so a third client such as another app can tell its own checks apart. `last_run_by` keeps its values, so released apps aren't affected. The macOS app also now reads a `last_run_by` value it doesn't know instead of failing.
- **SteamDB pages** (`steamdb.info/app/413150`) are added as their Steam app id.
- **Library API.** Youpdated can now be used from Python without the CLI, a config file, or a data directory. The names in `youpdated.__all__` are the library API and follow semver from v1.0.0: `parse_config()`/`load_config()`, `State`, `Client`, `run()`, `Update`, the source registry, the helpers for writing a source (`entry_fields()`, `require()`, `parse_iso()`, `url_parts()`, `parse_feed()`, `Fetched`), and the error types, which share the base `YoupdatedError`. Everything else is internal, and a history file written by any 1.x opens in every later 1.x. `youpdated.newer("pypi", "myapp", current="1.2.0")` lists newer releases in one call with no history or baseline, honoring `versions:` rules, so a program can check for its own releases. `Client(product="MyApp/1.2")` puts the program's own token before Youpdated's in the User-Agent. Nothing is read, written, or printed unless asked, and requests are logged to the `youpdated` logger. With a proxy set, `run()` and `newer()` raise `ProxyUnavailable` before any request when it can't be reached. `newer()` raises `FetchError` for any failed fetch, including an answer the source can't read. See [Library](docs/library.md).
- **Multiple configs** (#84). `youpdated init NAME` creates a named config with its own sources, settings, history, and, optionally, its own passphrase, kept entirely separated from the others. Pick one with `-c NAME` on `check`, `list`, `add`, `rm`, `import`, `edit`, `encrypt`, and `decrypt`, or with `$YOUPDATED_CONFIG`. `youpdated configs` lists them, `configs rm NAME` deletes one and its history, and `check --all-configs` checks the default and then every named config in order. An encrypted named config reads `$YOUPDATED_PASSPHRASE_<NAME>` before `$YOUPDATED_PASSPHRASE`. The desktop apps only use the default config. See [Multiple configs](docs/configuration.md#multiple-configs).
- **Remove Youpdated from this Mac** (Settings → Advanced), same as the Windows app's Remove Youpdated from this PC. It turns off Start at login, clears notifications, the saved passphrase, and the app's settings, caches, and log, and can delete your config and history too. Then it quits, or moves the app to the Trash and quits.
- **`youpdated scan`** (#78). Finds installed sources and adds them to the config: Steam games in every library, Minecraft modpacks and mods from the Modrinth App, Homebrew formulae and casks, programs winget can identify, Flatpak apps from Flathub, Python apps from pipx and uv, global npm packages, `cargo install` and `go install` programs, .NET global tools, Chrome, Brave, Firefox, and Edge in each channel installed, macOS apps from the App Store or with a Sparkle feed, iPhone and iPad apps installed on a Mac, and Electron apps that update from GitHub releases. `--only` picks scanners, and `--test` shows the change without writing. It's local only: it reads files and runs `brew`, `flatpak`, `pipx`, `uv`, `npm`, `dotnet`, and `mdls` with their update checks and telemetry turned off, and nothing is fetched. Scanning is an optional package and isn't part of the default install: `pipx install 'youpdated[scanning]'`. `youpdated uninstall` also removes it. On macOS, a Steam library on another drive or in Desktop, Documents, Downloads, or iCloud Drive is skipped with a warning since macOS wants a permission prompt before the terminal can read it; `scan --only steam` reads it. A feed a Mac app saved to its own settings with a query string or a user name, which can be a license or install id, is skipped with a warning instead of copied into the config, and a plain `http://` feed is flagged. Apps Setapp installed are skipped with a warning, since Setapp updates them itself. A scanner can find an entry with fields, like `{browser: chrome, channel: beta}`, as well as a bare one. See [the command reference](docs/usage.md#command-reference).
- **Installed version tracking** (#78). An entry's `installed: "5.1.4"` says which version you have: only later releases are reported, and a new entry's first check will report a new release past that. Set it with `youpdated installed pypi django 5.1.4` (`--clear` to remove), or `youpdated add pypi django --installed 5.1.4`. `youpdated scan` writes the versions it reads, and keeps them current on entries that already have one. `list` shows `5.1.4 → 5.2.0` when a later release is out, and its `--json` and the apps' `targets.list` have `installed` and `update_available`. New engine op `installed.set`. On Mac and Windows, Following shows `5.1.4 → 5.2.0` when a later release is out, and **Installed Version…** in an item's menu sets or clears it. Notification commands get `{installed}` beside `{version}` (and `$YOUPDATED_INSTALLED`), and a command's stdin and `json` webhooks get an `installed` field. Discord, Slack, and ntfy add `(installed 5.1.4)` to the update's line. A webhook's `show_installed: false` leaves it out, set from the apps' webhook editor too. The engine's `targets.add` takes an `installed` version for its one entry and writes both together. See [Installed versions](docs/configuration.md#installed-versions).
- **Improved how apps handle no connection.** Without a network, checks queue and run once reconnected. A check that can't connect to anything isn't recorded, shows as **No connection** instead of a problem, and is tried again after 2 minutes, then 5, 15, 30, and 60. Updates and the menu bar or notification area icon show both. Nothing extra is sent to check connections. The engine's `check` and `targets.preview` have `unreachable`, there's a new error code `unreachable`, and a proxy that can't be reached is now `proxy_unreachable` instead of `io_error`.
  - A daily digest that can't reach any of its webhooks is no longer counted as sent. It stays held and goes out once there's a connection. The engine's `digest.send` takes `wait` and has `unreachable`. The Windows app also no longer skips a digest that was due while it wasn't running.
  - Without a connection, Add offers **Follow Later** faster instead of after several tries. `targets.preview` takes `retry`.
- **Pending additions in the apps.** What you follow without a connection waits under **Pending** in Following, with its priority and installed version, and is added once it can be looked up. Any or all of them can be canceled, and failures can be retried. The queue is in the history, so it can be encrypted. New engine ops `pending.list`, `pending.add`, `pending.remove`, and `pending.resolve`.

### Changed

- **Unknown top-level keys in a config are an error** instead of being ignored, so a misspelled or misplaced section (a `privacy:` that's skipped would send requests without its proxy) can't go unnoticed. The top level takes `about`, `settings`, `ignore`, `versions`, and `sources`.
- **Docs links go to the [docs site](https://void1-1.github.io/youpdated/).** Comment at the top of a new config, the apps' **Learn More** links, and the changelog link on PyPI now point there instead of the files on GitHub. All files are still hosted on GitHub, and will always be accessible without requiring the docs site.
- **Fast mode is much faster.** Each host gets a window of requests in flight, 4 to start and up to 8 while it answers cleanly, with starts up to 0.04s apart, and up to 64 requests are in flight across hosts, unless `concurrency` is set under its default of 4. Platforms whose subdomains share a rate limit get up to 2 at once. A host that rate limits, refuses, fails, or doesn't answer gets half the window and half the requests/second it was just sent, raised a little with each clean answer. Default pacing is unchanged. See [Fast mode](docs/privacy.md#fast-mode).
- **Feeds are read 2–4 times faster** in any mode. RSS 2.0 and Atom 1.0 feeds are read by a custom parser that gives exactly what feedparser does, and anything else still goes to feedparser, which must now be 6.0.10 or later. A post's body is no longer flattened to text past the 400 characters kept.
- **The history file is about half the size.** Its tables no longer keep a second copy of their keys, times are kept to the second, and the file is rebuilt tightly after a check that grows it by half (a first check does). An existing history is converted the first time it's opened, once, and older versions still read it. An encrypted history shrinks the same way. The desktop apps' engine is also about 10% smaller.
- **`youpdated uninstall` also removes desktop app files.** On Mac, app settings, caches, diagnostic log, and the passphrase in your keychain; on Windows, the app's settings and log, Start menu shortcut, starting at sign-in, `youpdated://` links, notification registration and icon, and the passphrase in Credential Manager. The app itself is left in place, and `uninstall` prints its location. `--keep-app` skips all of it. See [Uninstalling](docs/troubleshooting.md#uninstalling).
- **`Client()` and `PrivacyConfig()` name Youpdated in the User-Agent by default**, same as `user_agent: youpdated`, and configs parsed through the library default to it. The CLI, the engine, and the apps still default to `rotate`. `import youpdated` is now lazy and no longer loads the rest of the package.
- **For source plugins: import from `youpdated` itself.** `Target`, `Update`, `RunError`, and `PrivacyConfig` now take keyword arguments only, and `ProxyUnavailable` is now a `FetchError`. [ADDING_SOURCES.md](ADDING_SOURCES.md) shows the imports, and which hooks may still change.
- **Opening encrypted history without a passphrase says one is required**, as an encryption error, instead of calling the file not a history database.
- **New setups store the config in `configs/default.yaml` and history in `history/default-state.sqlite3`**, beside every named config. An existing `config.yaml` and `state.sqlite3` keep working in the old location, and nothing moves on its own. `youpdated migrate` moves them to the updated location.
- **`youpdated init` writes a shorter config** instead of the full example. Now only each section's header, the basic privacy settings at their defaults, and an example commented-out GitHub entry for Youpdated. It watches nothing until you `add` something. A `sources:` section holding only comments now counts as empty rather than missing, and `edit` saves a config that watches nothing without confirmation.
- **`-c` accepts a config's name as well as a path.** A value with no `/`, `\`, or `.` is a name. An extensionless file passed as `-c myconf` still works when no config has that name.
- **`youpdated add` now confirms the source of a single word or number.** `440` shows `source detected: steam` and asks `Add it? [Y/n]`, so a number another source also uses for ids can't land under the wrong one. A word several sources read (`express`) lists them to pick from instead of being refused. `-y`, `--no-check`, and runs without a terminal take the only source detected without asking, and refuse a word several sources read.
- **Addresses with nothing to watch are refused with alternatives**, by `add` and the apps' preview (`bad_entry`): an account or organization page on GitHub, GitLab, or Codeberg, and Reddit, which tends to refuse automated readers. `youpdated add feed` still adds a Reddit feed when named.
- **A `steam` entry must be a whole app id or an `app/<id>` link.**
- **Untitled feed items are titled by their text**, up to 80 characters, instead of "(untitled)". Items already seen aren't reported again.
- **`github.com/neovim` is no longer read as repo `neovim` with owner `github.com`**, and an address on a file or site host with a forge in its name (`raw.githubusercontent.com`, `*.github.io`, `*.gitlab.io`, `gist.github.com`) isn't considered a repo anymore. A `.json` file on `raw.githubusercontent.com` goes under `json`.
- **A clearer Mac installer.** The Mac app's `.dmg` now opens to a proper window (unlike the old Apple default one) with the steps for opening it the first time because it isn't notarized.
- **Checks remember more (for `list`).** Each check now records which targets failed, the item behind a `bump:` target's highest release, and the CLI now keeps the names sources resolve.

### Fixed

- **A named config's passphrase variable** (`YOUPDATED_PASSPHRASE_<NAME>`) is no longer passed to notification commands or to the editor `youpdated edit` opens, as `YOUPDATED_PASSPHRASE` already wasn't.
- **The apps' diagnostic log keeps no tokens or user name.** Addresses in it lose any login, query string, or `#` part, and the home folder is written as `~`.
- **An encrypted history is never written to disk in plaintext.** SQLite rebuilt one over about 2 MB through a temporary file, deleted immediately after, when old items expired, a target was removed with `rm --wipe`, or the app's icons were cleared. It's now rebuilt in memory.
- **VS Code keeps no copy of an encrypted config** opened with `youpdated edit`. Its local history kept each save in plaintext, after the decrypted copy was deleted. It's now turned off for that copy in VS Code, VSCodium, Cursor, Windsurf, and Positron. To remove copies already kept, see [Encryption](docs/encryption.md).
- **Settings in the apps show the gap and requests at once that fast mode uses**, instead of the config's.
- **Ctrl+C stops a check immediately** (#116). It used to wait for every target already started, which kept sending a request each jitter gap. A second Ctrl+C then printed a traceback. Now nothing more is sent, and `check` exits even while a request is still waiting on its answer.
- **A `modrinth` entry given as a project id with capitals** (`LNytGWDc`) now works. It was asked for in lowercase, and Modrinth's ids are case-sensitive.
- **MacOS notification settings** now correctly check actual notification access through System Settings.
- **The apps' Add window** no longer cuts off sources when a name could be from many of them. They now wrap onto more rows, and **Import a File…** was adjusted to be on the same line as **Follow** to compact the window.
- **A check that fails in the Mac app** is no longer tried again immediately while it's due. It waits longer after each failure.
- **A proxy that's down** is now listed in the Windows app's problems, as in the Mac app.

## [0.6.0] — 2026-11-14

### Added

- **`json` source** (#57). Watches a version in a JSON or YAML document: `youpdated add https://example.com/app/latest.yml`. With only a URL, a lone `version`, `tag_name`, or `latest` key is read, and a document with several versions is refused. `version:` gives the correct path (`latest.release`, `releases[0].tag_name`), and `items:` the path of a list to report each entry of, with `title:`, `link:`, `published:`, and `limit:`. An address ending `.json`, `.yml`, or `.yaml` is added under `json` automatically. See [JSON documents](docs/configuration.md#json-documents).
- **Filters in the app.** Right-click a followed item to choose which of its versions are reported: every version or only ones like a pattern, without prereleases, only new patch, minor, or major versions, and nothing before a version. Patterns are offered from currently listed options, by prefix (`app-macos-v…`, `v…`) or by line (`v3.13.x`). An entry listed twice, or one that follows several things, is shown but edited in the config. Engine ops `filters.get`, `filters.set`, and `filters.preview`.
- **`versions: {match: "v3.12.*"}`** reports only versions a pattern fits for any source. A list takes any of its patterns. Unlike `bump` and `min`, a version that doesn't fit is dropped like an ignored update, so it isn't recorded and `bump` compares only the versions that do. When a `git` entry's list of releases has none that fit, up to five more pages are read for the newest that does. See [Filtering by version](docs/configuration.md#filtering-by-version).
- **Youpdated for Windows (beta).** A notification area app for Windows 10 22H2 and 11, x64, with its own copy of the engine (no Python needed). It shares a config and history with the CLI. See [docs/windows-app.md](docs/windows-app.md). Released on `app-windows-v*` tags. And the Mac app's releases move from `app-v*` to `app-macos-v*`!
- **`settings.privacy.user_agent: youpdated`** sends `Youpdated/<version> (+https://github.com/Void1-1/youpdated)` instead of a browser string, so sites can know what is sending requests. On an encrypted setup with a proxy, the CLI and the desktop apps ask once before anything is sent, and the CLI warns on every check. See [docs/privacy.md](docs/privacy.md#user-agent).
- **Fast mode**: `settings.privacy.fast_mode: true`, or `check --fast` for a check. Requests to one host are 0.1 to 0.5s apart instead of `jitter`, and hosts are paced on their own instead of by site. Traffic will look automated, is more likely to be rate limited, and is easier to single out and link to you, even through a proxy, so checks in fast mode print a warning. Off by default.
- **Privacy in app Settings.** The Mac and Windows apps can now set the proxy (None, Tor, Tor Browser, or a custom address) and fast mode. They also display the other `settings.privacy` options. A new proxy is tested before it's saved. The config is edited in place, comments kept. New engine ops `privacy.get` and `privacy.set`.
- **Delete Update** in a feed card's right-click menu. It removes the card's updates, read or not, but they stay in seen history. Engine op `inbox.delete`. Stop Following is left out of the menu for a target that's no longer followed.
- **Settings → Advanced.** *Hide suggestions to watch Youpdated* (off by default) hides offers to follow Youpdated's own releases. The Mac app gained the Windows app's **Save a diagnostic log** (off by default), writing errors, engine output, and notification problems to `~/Library/Logs/Youpdated/app.log` for bug reports.
- **`youpdated import pyproject.toml`** (#37). Reads `[project]` dependencies, extras, and `[dependency-groups]` under `pypi`, leaving out the project itself. Dependencies uv gets from git, a URL, a path, the workspace, or another index (`[tool.uv.sources]`, `[[tool.uv.index]]`) are skipped or warned. `dynamic` dependencies and Poetry's `[tool.poetry]` tables aren't read, with a warning.

### Changed

- **Run-wide options move under `settings:`** (#37). `privacy`, `notify`, `expiry`, `track_latest`, and `editor` now go under a `settings:` section. `ignore:`, `versions:`, and `sources:` stay at the top level. The old top-level keys still work with warnings. `youpdated edit` reformats them, comments included. A duplicate key is an error, and error messages name the new intended location (`settings.privacy.proxy`). Older versions skip `settings:` automatically: update your app download!
- **The apps follow only their system's releases.** The self-watch entry an app can add now has `versions: {match: "app-[system]-v*"}` (`"app-windows-v*"` or `"app-macos-v*"`). An entry already in a config isn't changed.
- **Requests are paced per site, not per host.** `github.com` and `api.github.com`, or every `<user>.itch.io` game, share a space. A `429` or error without `Retry-After` now makes every request to that host wait, not only the one that received it, and a host that fails every attempt isn't asked again that check. With `user_agent: rotate`, each site is sent one user agent per check, instead of a different browser every request.
- **Checks finish sooner.** A host's `jitter` gap no longer holds the run: `concurrency` now caps requests in flight, not targets in progress. Targets asking for one document at once (Brave, Firefox, and Edge channels) share a request. With `track_latest`, a list answered `304` is followed by a request for its latest release only every 12 hours. An encrypted setup derives its two keys side by side and writes the history back under the same key it, a fresh nonce each time. Brave asks GitHub for its 30 newest releases instead of 100. `track_latest` doesn't ask for the latest release of a list that holds every release. Without a proxy, a connection that hasn't opened in 8s is given up and tried once more.

### Fixed

- **A long update title widened the Mac menu bar menu.** Its rows are now cut to a fixed width, and the whole title is in the tooltip.
- **The Mac app centered a target with no updates** when it was picked in Following. It's now placed like the rest of the feed.
- **YouTube reported old videos as new when its feed was down.** The official feed has outages and the Invidious fallback lists only regular videos, not Shorts or streams. A video not seen before and older than the last check is no longer reported when the channel switches path. The error for every path failing no longer blames blocking or suggests a proxy, which doesn't help.
- **A YouTube playlist's URL works on its own.** `youpdated add https://www.youtube.com/playlist?list=…` adds it under `youtube` instead of `webpage`, and the URL can be listed under `youtube:` without `playlist:`.
- **YouTube playlists are shown by their title**, instead of `playlist PL…`. A `name:` on the entry still comes first.
- **Videos added to the end of a long YouTube playlist are reported.** Only a playlist's first 15 videos were read, and most playlists add new videos at the end. Now its first and last 15 are read, so a new video at either end is found. The official feed shows only the first 15, so a longer playlist is read through Invidious or the Data API. The Data API remembers where the playlist ended, so later checks don't page through it again. The first check of a long playlist already watched may report up to 15 videos from its end as new, once.

## [0.5.0] — 2026-11-06

### Added

- **`youpdated import`** (#37). Adds everything in a `package.json`, `requirements.txt`, or `Brewfile`, with `youpdated add`, `--test` shows the change without writing it. `package.json` dependencies of every kind go under `npm`, requirements go under `pypi` with `-r` includes followed, and `brew`/`cask` lines go under `homebrew`. A dependency from a path, URL, git repo, editable install, third-party tap, and Brewfile lines like `mas` are skipped with reasons shown. Files are recognized by name, or read as named with `--format`. Requirements from another index (`--index-url`, `--no-index`) are skipped, as PyPI's package of that name may be a different one, and `--extra-index-url` is shown as a warning. Credentials in a dependency's URL are never printed.
- **Version filters** (#37). A `versions:` rule reports only some of a target's versions. `bump: major` reports a version only when its first number is higher than every release before it: 4.0.0, but not 4.0.1 or a 3.9.x backport. `minor` and `patch` do the same for the second and third numbers, and `min: "3.13"` drops versions below 3.13. Rules can be set for every source, for one, or on one entry, like `ignore:`, and an entry's rules override the others one rule at a time; `bump: any` turns a bump back off. Only the first prerelease toward a bump is reported, then the final, so a run of nightlies or canaries counts once. Versions are compared by their numbers, so any dotted or underscored scheme works (`v3.15.0rc1`, `131.0.6778.69`, `curl-8_11_1`, `REL_17_2`), and updates without a version, like commits, aren't filtered. A version left out still counts as seen, so loosening a rule doesn't report the past. A target with `bump` keeps its highest versions in its history, so a source listing only the current version (`homebrew`) has something to compare against; `rm --wipe` and `expiry:` clear. The summary says how many versions were left out, and `--json` counts them as `filtered`. A `versions:` key no source is listed under is warned about, like an `ignore:` one.
- **`youpdated edit`** (#59). Opens the config in an editor, then saves it once the editor closes. An editor that opens a window and returns at once, like the device defaults or `code`, is waited on: save there, then press Enter. `editor:` in the config picks one over `$VISUAL` and `$EDITOR`: a command, a program's path, or (on macOS) an app's name. Smart quotes around a value, an unquoted value starting with `@`, and no-break or invisible spaces are fixed on save, and listed. An encrypted config is decrypted to a copy only you can read, under `/dev/shm` where available, and written back encrypted with the same passphrase. A config that sets `privacy.proxy` and encrypts asks before writing the copy. The edit is checked before saving. Nothing is saved when the editor exits with an error.
- **`track_latest:`** (#37). With `track_latest: true`, `git` and `steam` entries also ask for the latest release, in case busier items pushed it off the list: where GitHub's `/releases/latest` points (the API's latest release with a token), GitLab's latest permalink, Forgejo's latest release, and the newest Steam post the developer marked as an update. It's added only when not already listed. Off by default, as it's one request more per entry.
- **`webpage` source** (#56). Watches the version a page shows, for apps with no feed, registry, or forge: `youpdated add https://www.videolan.org/vlc/`. The version is read from the page's structured data (`softwareVersion`), then download links with a version in the file name, then text naming the latest version, then text labeling one. The first that has a version decides and must name only one, and any other naming a different one fails the check. Where the version was found is remembered, and a later check finding it elsewhere fails. `regex:` names the version location, matched against the page's HTML. A page with no version that links a feed says that in its error, and an address that is a feed points to `feed`. Prereleases (`2.5.0-beta.1`) are tagged `prerelease`; `rm --wipe` forgets where the version was found.
- **Sorting and priority in the desktop example app** (#12). Right-click an update to mark its target high, normal, or low priority; high ones are tagged and low ones dimmed. The list sorts by priority, newest, source, or name. High targets get their own notification as soon as they update, and low ones never notify. `--digest 18:00` holds the rest for one notification a day, and `--bundle-high` holds high priority too. Settings live in the example only, beside the history as `state.desk.json` and encrypted when the history is; the youpdated config is unchanged. (example app available from the GitHub)
- **Youpdated for Mac (beta)** (#37). A menu bar app for macOS 15+ on Apple silicon, with its own copy of the engine (no Python needed). It shares a config and history with the CLI. See [docs/macos-app.md](docs/macos-app.md).
- **`youpdated api`** (#37). The JSON interface for desktop apps. `youpdated api serve` reads requests on stdin and answers on stdout; any other op runs once and prints a reply, for scripts: `youpdated api status --json`. Messages, a JSON Schema, and an example of every exchange are in `apps/contract/v1`. An encrypted setup is unlocked once over the pipe, and derived keys are kept in memory, so later requests don't each pay for scrypt.
- **Priorities and the digest in `notify:`** (#37). Each target is `high`, `normal`, or `low` priority, set in the desktop app. A webhook or command gets updates at its `priority:` and above, `normal` if not configured, and `digest: false` sends them as found while the app holds a digest. `command:` also takes a mapping, with the command under `run:`. The CLI applies `priority:` and ignores `digest:`.

### Changed

- **`youpdated add` with a URL no source recognizes adds it under `webpage`**, instead of asking for a source. A URL another source claims (a GitHub repo, an itch.io game, a feed) still goes to that source; plugins can claim the same way with `fallback = True`.
- **`youpdated add` lists entries already watched on one line per source** (`Already watching express, react under npm`), instead of one line each.
- **`youpdated uninstall` also removes the package.** Once the files are gone it runs the uninstaller used for the copy: `pipx uninstall` for pipx, `uv tool uninstall` for uv tools, `uv pip uninstall` for a uv-made environment, and `python -m pip uninstall` with the interpreter it runs on otherwise. The package is listed in `--test` and confirmation prompt. If the uninstaller fails, or exits but leaves the package, the command to run yourself is printed and exits 1. On Windows, which won't delete the running `youpdated.exe`, the uninstaller runs in the background once the command exits. `--keep-package` deletes files only. `--keep-config` now removes the package too; add `--keep-package` to only wipe history. A copy run from a checkout (`python -m youpdated`, `PYTHONPATH`) is not a package, and nothing other than files are removed.
- **One run at a time per history file.** A run holds a lock (`state.sqlite3.lock`, beside the database) and another waits up to a minute, then exits 1 saying the file is in use. An encrypted history is read whole and written back whole, so a `youpdated rm --wipe` during a scheduled check was undone, two overlapping checks could lose seen marks, and a file could be left undecryptable. `encrypt` and `decrypt` take the lock too. `uninstall` removes the lock file as well.
- **`--since` leaves what it hides unrecorded.** A new item older than the window was recorded as seen, so only `--all` could ever show it. It is now reported by the next check without `--since`.
- **`check --test` shows the config's problems** in the `problems` panel and exits 2 for them with `--fail-on-error`, and `--test --json` prints a report. It used to exit 0 and print nothing about them. A source that stops early for want of an answer is not counted as a problem.
- **`git` refuses `owner/repo/extra`** for GitHub and Forgejo instead of reading it as `owner/repo`: `add hashicorp/tap/terraform` landed under `git` as `hashicorp/tap`, and `rm python/cpython/typo` removed `python/cpython`. A pasted address (`https://github.com/o/r/releases/tag/v1`, `codeberg.org/o/r/releases`) is still trimmed to the repo.
- **A webhook is only sent again when it can't have arrived**: after a failed connection, `429`, `503`. Timeout or `500`, `502`, `504` could come after delivery, and aren't retried.
- **Notify commands no longer inherit** `YOUPDATED_PASSPHRASE`, `GITHUB_TOKEN`, `GITLAB_TOKEN`, `YOUTUBE_API_KEY`.
- **A warning for an `ignore:` key with no coverage**, such as `ignore: {github: …}` left behind after moving entries to `git:`. It shows after the report, and in a new `warnings` list in `--json`.
- **`expiry:` and `--since` max out at 100y.** `never` still works.
- **The release workflow's publish job now pins actions to exact commits**, since it holds `id-token: write` and a tag can be moved.
- **The desktop example shows one card per target.** Several updates from the same target share its card, newest first, one line each up to three and then a count; each line opens its own link.
- **`rm --wipe` also forgets what the desktop app stores about a target**: inbox items, priority, newest item, and icon.

### Fixed

- **More prereleases are recognized without a GitHub token.** The anonymous atom feeds have no prerelease flag, so the tag name is read, and now catches `-next.2` (Angular), milestones `-M2` and `.CR1` (Spring, Quarkus), `beta4` right after the version (Nextcloud), `-ea.3` (Traefik), `llvmorg-24-init`, mesa's `-branchpoint` tags, Swift's dated snapshots, and an rc with build metadata (`-rc.0+dedupelabels`). A tag without a number, like neovim's `nightly`, keeps it as its version, so it is a prerelease as the API path flags it, and a commit hash ending in `7b0` is no longer one. Checked against GitHub's own flags on 11,259 releases of 87 projects: missed prereleases went from 441 to 288, none of which have anything in the tag to go by.
- **npm and pypi could miss a release behind prereleases.** A check read the 10 newest versions, so a package publishing canaries or nightlies faster than it was checked could push a release out before it was seen: in three years of `next`'s history, weekly checks would never have seen 42 of its final releases, or 7 of `react`'s. The 10 newest final releases and the `latest` version are now listed too, from the same request.
- **Security: the YouTube Data API key could be printed.** It was part of the request URL, which errors, `--json`, `-v`, and `--test` show. It is now sent in the `X-Goog-Api-Key` header, which is dropped on a redirect to another host.
- **Security: escape codes in a title, body, or link reached the terminal.** A feed could clear the screen or plant links with `&#27;`. Control characters and lone surrogates are now removed from everything a site sends, which also keeps `--rss` valid XML when a title holds one, and stops a lone surrogate from crashing `--rss` and `--json`.
- **Security: the desktop example could run code from a title on Windows.** PowerShell ends a quoted string at curly quotes too. The text now reaches PowerShell through the environment.
- **Updates could be lost when the report failed.** Items were recorded as seen before the report, `--rss`, and pruning ran, so a failure in any of them, such as a label with `[/…]` in the problems panel, a numeric Invidious title, or an unwritable `--rss` path, used them up unseen. The report and feed are now first. An unwritable `--rss` path is an error.
- **An invalid entry no longer drops later entries of its source.** It is reported alone.
- **A web page at a feed's address was an empty feed**, with no error, and on a first fetch its empty baseline reported the whole feed as new once the feed returned. It is now an error, for feeds and sources that reads one.
- **Brave recorded an empty baseline when the GitHub API was rate-limited**, since the atom feed's 10 newest releases are nearly all nightlies, and then reported old stable releases as new. The target now fails until either path has a release for its channel, and the stable channel falls back to the release GitHub marks as latest.
- **YouTube's fallbacks**: a malformed Invidious reply (`{"videos": [null]}`, an out-of-range date) skipped the other instances and the Data API; it now moves on. Invidious addresses from the public list are used only if they are HTTPS on a public hostname; a test had fetched `http://127.0.0.1:9`. The list is refreshed on use (once a day) instead of never; each fetch tries a random four kept instances, not just the first four, and `rm --wipe` clears.
- **Cookies could pass between requests** run at the same time, and to the next hop of a redirect. Now none are kept.
- **A webhook redirected with `301`, `302`, `303`.** It was resent as a request without a body, and counted as delivered. It is now a failure; `307` and `308` are still followed.
- **A repo listed under both `github:` and `git:` with different ignore rules** was fetched fully on every run.
- **`youpdated encrypt` on a symlinked config** replaced the link and left the plaintext at its target. It now writes through the link, same as `add`/`rm`. A write also doesn't leave a fixed-name `.tmp`, which could make the result readable by others.
- **A GitLab group with a dot in its name** (`my.group/sub/project` with `host: gitlab.com`) was read as a hostname.
- **A plugin whose constructor raises** crashed every command, and kept later plugins from loading. It is now skipped.
- **Cleaner errors instead of tracebacks** for a config that isn't UTF-8, a `--state` file that isn't a database, and the desktop example given a `-c` config that doesn't exist.
- **`uninstall` exited 0 when it left files in place.** It now exits 1.
- **An ntfy webhook lost its query**, so `?auth=` didn't work; `headers:` was the only way.
- **`split_command` accepted** a YAML boolean (`yes`, `off`) or an empty string in a list command.
- **Timestamps with a fraction and a zone offset**, such as `.123+05:30`, lost the offset in the `browser` source. One parser now serves every source.
- **Trackpad scrolling in the desktop example on macOS.** Tk 9 sends trackpads as `<TouchpadScroll>`, which the window ignored, and reports a mouse wheel notch as 120 rather than 1, which scrolled 720 pixels a notch. Tk 8.6 behaves as before.
- **Link highlighting** has been fixed to correctly bold links without extra coloration or breakage at spaces in links.
- **Terminal resizing** no longer adds extra lines or breaks output formatting in cli.

## [0.4.0] — 2026-10-24

### Added

- **`youpdated add` and `youpdated rm` commands** (#37). `youpdated add git python/cpython` edits the config for you, and `rm` (`remove`) removes entries. The file is edited as text, so comments, blank lines, and quoting should be kept; the result is parsed again and nothing is written unless only the named entries changed. Entries are checked by their source first, an entry already watched in another form (a full URL for `owner/repo`) is skipped, and `rm` matches any form. Both work on an encrypted config without writing plaintext to disk, keep a symlinked config's link and a plain one's permissions, and `--test` to show the change without writing it.
- **The source type can be omitted for `add` and `rm`** if the entry can only mean one: `youpdated add https://github.com/neovim/neovim` goes under `git`. Package pages on npmjs.com, pypi.org, and formulae.brew.sh are written as the package name. A value no source or more than one source claims is an error that says to name one. Sources take part with an optional `claim()`; see [ADDING_SOURCES.md](ADDING_SOURCES.md#recognizing-your-entries).
- **`youpdated rm --wipe`** also deletes the history of what it removes: seen items, baseline, ignore-rules, names cache, cached HTTP validators of the addresses fetched, then rebuilds the database. An address another target still fetches keeps its validator
- **Each run records which target asked for which address** (a new `http_cache_targets` table), so `--wipe` can find a target's cached addresses. Ones cached before this are found by asking the source which addresses it fetches, without sending anything. Links go with the target's baseline when it expires.
- **`pypi` source** (#32). Watches a Python package's releases through PyPI's JSON Simple API, the index pip reads. Names are normalized, so `typing_extensions` and `Typing-Extensions` are considered the same. Releases whose every file is yanked are skipped; alphas, betas, release candidates, and dev releases are `prerelease`, and the highest final release is tagged `latest`. A project marked archived, deprecated, or quarantined is reported once, tagged `status` and the status.
- **New dependency: `packaging`** (`>=22`), the PyPA's library pip itself uses, to order and classify versions the way pip does.
- **`homebrew` source** (#20). Watches a formula or cask through the formulae.brew.sh JSON API. A bare name is a formula; use `cask:firefox` or `cask: firefox` for a cask. Formula versions include the revision (`1.25.0_2`), since a revision bump is a new build of the same version. The API only exposes the current version with no date, so each check reports at most one item.
- **A config for the tool is found from any directory** (#28). Run from a checkout, `youpdated.yaml` or `youpdated.yml` at its root is now used when the current directory has none, ahead of the per-user config. `uninstall` lists it with the other project configs.
- **`git` source for GitHub, GitLab, and Forgejo/Gitea** (#33, #34, #35). One entry for any forge: a repo URL, `host/owner/repo`, or `owner/repo` for GitHub. Watches releases, tags, and commits. The forge is known for github.com, gitlab.com, codeberg.org, and gitea.com, guessed from a self-hosted hostname, or set with `forge:`. GitLab subgroups and GitHub Enterprise function. Tokens are optional and read from the environment (`GITHUB_TOKEN`, `GITLAB_TOKEN`, or per-entry `token_env:`).
- **Notifications** (#36). A `notify:` block pushes each run's new updates to webhooks (ntfy, Discord, Slack, or plain JSON, with the format guessed from URL) and/or a command run once per update. A command is never run through a shell: update fields are passed as `{placeholder}` arguments, `YOUPDATED_*` environment variables, and JSON on stdin. `--notify-cmd` adds a command from the command line, and `--no-notify`/`--notify` force sending off or on. Baselines, `--all`, and `--no-save`, by default, send nothing. Failures show in the problems panel and count for `--fail-on-error`, with webhook URLs reduced to their host.
- **A weekly canary against live services.** The test suite runs on recorded fixtures, so it can't check if a source changes anything important. The `canary` workflow runs every source against a real target (`.github/canary/canary.yaml`), fails a source that errors or parses nothing, and keeps a `canary` issue open until a later run passes.

### Changed

- **Breaking: the `github` source is now part of `git`** (#35). GitHub updates are reported with source `git`, and their target includes the host: `github.com/python/cpython` instead of `python/cpython`. This shows in the terminal, `--json`, `--rss`, and notifications. Scripts that match `.source == "github"` or a bare `owner/repo` target will match nothing, with no error. Match `.target | startswith("github.com/")` instead.

  Configs should continue to work: `github:` is another name for `git`, `-s github` selects `git`, and `ignore: {github: [...]}` still covers the entries listed under `github:`. History is moved to the new names the first time it is opened, so nothing is reported again. A repo listed under both `github:` and `git:` reports each update once. (Reach out if any errors occur to the GitHub)

### Fixed

- **GitHub releases no longer re-report when `GITHUB_TOKEN` is set or unset** (#24). The atom feed keyed releases by entry id and the REST API by release id, so every switch reported each release again. Both now key them by tag. History recorded under the old ids still counts as seen.
- **Tokens and webhook headers no longer follow redirects to another host.** httpx strips `Authorization` when a redirect leaves the origin, but nothing else, so a GitLab server answering with a redirect elsewhere was able to carry `PRIVATE-TOKEN`, same for a webhook's custom auth header. Redirects are now followed by Youpdated, and every header a source or webhook supplies is dropped on the first hop to a different origin (keeping only `User-Agent`, `Accept`, and `Accept-Language`). Same-host redirects and http to https upgrades keep headers.
- **An encrypted file can't ask for an unbounded key derivation.** The scrypt cost is read from the header before the file can be authenticated, so a crafted file could request hundreds of GiB of memory. Costs above 16× the default (about 1 GiB) are refused before scrypt runs. Every file Youpdated has written uses the default and is unaffected. This was only potentially an issue if a malicious actor was able to create a youpdated config on a machine, at which point, security is mostly lost anyways, but is still now fixed.

## [0.3.1] — 2026-10-10

### Fixed

- **itch builds no longer re-report on unchanged pages.** itch.io shuffles HTML attribute order, and the upload list was only read in one order, so some fetches saw no files and fingerprinted a "new build". Successive runs each reported a different handful of games until every variant had been seen. Upload and timestamp parsing no longer depend on attribute order.
- **YouTube Shorts no longer re-report when the feed falls back.** The official feed links Shorts as `/shorts/<id>`, which was not recognized, so Shorts were recorded as `yt:video:yt:video:<id>` there and `yt:video:<id>` through Invidious or Data API. Each switch reported Shorts again. Existing history is migrated on first open, so nothing already seen comes back.
- **`--no-save` really leaves the state alone.** It still stored each feed's ETag/Last-Modified, so the next real run was answered 304 and silently skipped whatever the preview had shown. (Whoops)
- **A target that fails partway no longer hides its new items.** If one of a target's fetches failed (e.g. GitHub `watch: [releases, commits]` with commits down), the others' validators were still stored while their items were discarded, so the next run got a 304 and never reported them. Validators are now stored only alongside the items they cover.
- **Feeds listed oldest-first report new entries.** Entries were cut to the limit in document order before sorting, so on an oldest-first feed longer than the limit the newest posts never made it in. Affects `feed`, Steam, itch devlogs, and GitHub atom feeds.
- **Chrome no longer errors** when a version is first listed without a rollout start time and later with.
- **Removing an `ignore:` rule shows what it hid.** Ignored items are not recorded, but the feed's validators were, so hidden items stayed hidden until it next changed. Each target's rules are now recorded, and a target whose rules changed is fetched fully once. Every target is fetched in full once after upgrading.

## [0.3.0] — 2026-10-07

### Added

- **`ignore:` rules drop update types** (#11). Every update already carried tags describing what it is; those are now filterable. A bare list applies everywhere, a mapping narrows it to one source (`'*'` for all), and a per-entry `ignore:` adds to whichever applies:

  ```yaml
  ignore:
    '*': [prerelease]
    github: [commit]

  sources:
    github:
      - repo: astral-sh/uv
        ignore: [tag]        # global rules + `tag`
  ```

  An update is dropped if it carries any listed tag. Ignored items are not recorded as seen, so removing a rule later shows what it was hiding. The run summary and `--json` both count what was dropped. See [Ignoring update types](docs/configuration.md#ignoring-update-types) for the tag vocabulary per source.

- **GitHub prereleases are tagged without a token.** `prerelease` previously came only from the REST API, which needs `GITHUB_TOKEN`, so on the anonymous `.atom` path nothing was tagged. It is now inferred from the tag name (`v3.15.0rc2`, `1.2.0-beta.1`, `0.12.0-alpha`), and a token takes precedence. Platform and build suffixes (`v1.0.0-linux`, `v4.2.0+build.7`) are untouched.

- **npm prereleases are tagged.** Any semver version with a prerelease suffix now carries `prerelease`. Build metadata (`+build-7`) does not count, even with a hyphen in it.

- **Runs report progress instead of going quiet.** A check printed nothing until the last target landed, so a slow source was indistinguishable from a hang. Interactive runs now show a live line naming the targets still in flight, with a count and elapsed time. It is suppressed under `-v`, `--test`, and when output is not a terminal.

- **A desktop example app** (#13), in `examples/desktop/`. A simple window checks on a schedule, sends a notification, and lists what changed. Uses standard library and youpdated. It reads the same config and history as the CLI, and prompts for a passphrase when either is encrypted. Its own CI covers Linux, macOS, and Windows, and runs only when `examples/` changes

### Changed

- **Install docs now with `pipx install youpdated`.** The package has been on PyPI since 0.1.0, but the README still told people to clone the repo and install from the working tree. Installing from source is now a subsection. The scheduling examples point at a `pipx` path rather than a repo virtualenv.
- **itch builds are tagged `build`, and page-only changes `page`,** instead of both being `release`. The tags say what changed, so `ignore:` can tell them apart. Anything filtering `--json` or `--rss` output on `release` for itch should use `build`.

### Fixed

- **A host's pacing lock is no longer held across its own wait.** `_pace` slept while holding the per-host lock, so every other thread bound for that host blocked in `acquire` for the whole gap, with no way to be interrupted, and a thread waiting its turn could be scheduled ahead of one ready to do real work. Each caller now reserves a slot under the lock and waits outside it. The spacing between requests to one host is unchanged.
- **Progress bar moved around** (#14). The target names led the line, so the bar and counter shifted sideways every time they changed, and a long name squeezed the bar out. The spinner, bar, count, elapsed time and failure count now come first at a fixed width, and the names fill what is left of the line, truncated with an ellipsis. Names are shown literally, so one containing brackets (`[/x]`) no longer crashes the bar.
- **Rate-limit retries honor `Retry-After`** (#17). A 429 or 503 was retried on a fixed rate ignoring any potential 'Retry-After' sent. The wait now follows the header (seconds or an HTTP-date) and holds the whole host, so other targets on that site wait too. A server asking for more than 60s fails that request at once instead of stalling the run. Without the header, the fixed backoff applies as before.
- **The history database is pruned** (#18). Seen items were added, so the database grew, including for targets removed from the config, and with encryption, the whole thing is decrypted and re-encrypted each run. An item missing from every fetch for longer than the new top-level `expiry:` (default `1y`, `never` to keep everything) is now forgotten, and the file is compacted. Items still listed by their source are never pruned, and stored validators older than half the expiry are skipped once to force a full fetch. Targets that failed or were left out with `--source` keep their history. A removed target's baseline expires with its history, so re-adding it later records a new baseline instead of reporting everything it has. `--json` counts what was pruned, and `--since` now also accepts years (`1y`).
- **A target added later no longer dumps a backlog.** The first run baseline applied to the whole state, so after it, a newly added target reported every item it had as new. Same for a target that failed the first run, or `-s`. Baselines are now recorded per target on its first successful fetch, and the run names those targets. State from earlier versions is read as already baselined, so nothing is swallowed on upgrade. A target's first fetch sends no stored validators, so a new channel on a document another target already watches (Brave, Firefox, Edge) records a real baseline instead of a 304.
- **`--test` lines read `[test] GET`**, not `[test]] GET`.

## [0.2.1] — 2026-08-25

### Fixed

- **The release workflow's `attach` job failed on v0.2.0 and has been removed.** It copied the built artifacts onto the GitHub Release, but this repo has immutable releases enabled, which freezes assets when the release is published — and the job runs after that, so it could only ever fail (`HTTP 422: Cannot upload assets to an immutable release`). Publishing to PyPI was unaffected; 0.2.0 shipped correctly. Releases from now on will not carry attached `.whl`/`.tar.gz` files. Get them from PyPI, where they are covered by a signed PEP 740 attestation binding each digest to this repository and workflow — a stronger guarantee than the copy the job was making.

- **Targets sharing one upstream document lost their updates** Every Brave channel is served by one GitHub releases document, and every Firefox channel by one Mozilla JSON. Each channel fetched it separately, so the first stored an ETag and the rest were answered `304 Not Modified` against that ETag moments later and reported *nothing*. With the default `jitter`, per-host pacing serializes those requests, which is the case that loses: a config watching five Firefox channels and three Brave channels reported 2 of 8. Under concurrency it was non-deterministic: is a channel reported depended on thread timing, so a loaded machine changed the result.

  A run now reuses each document across the targets that share it (`Client.run_scope()`), so the document is fetched once and every target sees it. The same config went from 8 requests reporting 2 of 8 targets, to 2 requests reporting 8 of 8. (And 147 ms to 43 ms of wall time) Outside a run the client is unchanged: one GET per call, and a 304 still means "nothing new".

- **The YouTube official-feed path never set the channel label.** `_label_and_parse` did not do the labeling it was supposed to, so a channel that answered on the primary path was reported by its raw `@handle` while the Invidious and Data API fallbacks named it properly. The label now comes from the feed on all three paths.

- **`feed` sources parsed every feed twice** A `feed:` entry given as a bare URL had no label, so `FeedSource.fetch` parsed the document once to read the feed's own `<title>` and then handed the same bytes to `parse_feed`, which parsed them again. Feed parsing is the most expensive part of a run, so this ~doubled the CPU cost of every bare-URL feed. One parse now feeds both the label and the entries.

  `parse_feed()` is unchanged for callers that only need entries; it is now a wrapper over the new `parse_document()` / `parse_entries()` split in `youpdated.sources.feed`.

## [0.2.0] — 2026-08-19

### Added

- **Encryption at rest for the config and history** ([#5](https://github.com/Void1-1/youpdated/issues/5)). `youpdated encrypt` (alias `set-encrypted`) converts an existing setup in place; `youpdated decrypt` converts it back. Every command detects an encrypted setup on its own and asks for the passphrase once, or reads it from `YOUPDATED_PASSPHRASE` for unattended runs.

  Files are encrypted whole with AES-256-GCM under a scrypt-derived key (n=2¹⁶, r=8, p=1), with the KDF parameters authenticated as additional data so they cannot be downgraded. Decryption happens **in memory**: the config is parsed from a decrypted buffer and the SQLite database is deserialized into an in-memory database and written back encrypted when the run ends, so no plaintext copy is put on disk even mid-run. A read-only run leaves the file byte-for-byte alone.

  Needs the `cryptography` package: `pip install 'youpdated[encryption]'`. Installs without it behave exactly as before.

- **`youpdated init --encrypt`** writes the starter config already encrypted, so a setup that is meant to be private never has a plaintext config on disk at all — unlike `init` then `encrypt`, which leaves the original blocks in free space.

- **A proxy preflight.** When `privacy.proxy` is set, the proxy is checked before the run starts and the run is refused with exit `1` if it is unreachable. `--test` reports it instead of aborting.

- **`youpdated.crypto` is a documented standalone module.** `from youpdated import crypto` gives you the container directly; everything in its `__all__` is a supported surface. It stays an optional *dependency* rather than a separate distribution on purpose: nothing in it imports `cryptography` at module scope, so a plain install already pays nothing for it, and shipping the container format apart from the code that reads it would risk version skew on files that are the user's only copy.

### Changed

- **A dead proxy now stops the run instead of failing every target.** Requests already failed closed (httpx routes everything through the proxy and never falls back to a direct connection) but with Tor off, a run would fail each target separately, record an empty baseline, and still exit `0`. In a cron log that is indistinguishable from "nothing new". It now exits `1` before the state database is even opened, so nothing is recorded.

### Fixed

- **A broken SOCKS handshake escaped the retry path.** `socksio` raises `ProtocolError`, which is not an `httpx.HTTPError`, so a proxy port answering with something that is not SOCKS5 bypassed the retries and surfaced as a raw exception rather than a `FetchError`. The client now treats `SOCKSError` as a network error like any other.

- **`tests/test_cleanup.py` could delete a real `./youpdated.yaml`.** The fixture redirected the config and data directories but not the working directory, so `find_traces()` picked up the project config of whoever ran the suite from a directory that had one, and `remove_traces()` deleted it. The fixture now chdirs to the temp directory.

## [0.1.1] — 2026-08-18

### Fixed

- **`browser` / Brave: a server error killed the target instead of falling back.** The Brave source reads the GitHub REST API and keeps the `.atom` feed as a fallback, but only a 403 or 429 reached it. A 5xx: a timeout, or a DNS failure, was retried, then raised, and the whole target was reported as failed. Observed against `api.github.com` returning 504. Any failure the HTTP client gives up on now falls back to the atom feed; a genuine outage of *both* still reports an error.

### Changed

- Retry backoff is configurable on the HTTP client (`retry_backoff`), so the test suite no longer spends real seconds exercising retry paths. The suite went from ~4.9s to ~0.4s.

### Added

- A `release` workflow that publishes to PyPI via trusted publishing when a GitHub Release is published, gated on the full 13-job test matrix and on the tag matching the version in `pyproject.toml`.

## [0.1.0] — 2026-08-18

First release.

### Added

- **Seven sources**, all working without accounts or API keys:
  - `github` — releases, tags, and commits via `.atom` feeds
  - `npm` — newly published versions from public registry
  - `steam` — patch notes and news; resolves the store name from a bare appid
  - `itch` — devlog posts and new builds, fingerprinted from the game page
  - `youtube` — channels and playlists, with Invidious and Data API fallback
  - `browser` — Chrome, Brave, Firefox, and Edge releases across platforms and channels
  - `feed` — any RSS/Atom URL, for apps without a dedicated source
- **Plugin architecture**: sources register in-tree with `@register` or ship from a third-party package through a `youpdated.sources` entry point.
- **Config**: every source entry takes a bare value for the common case or a mapping for advanced options
- **Incremental reporting**: a SQLite history so each run reports what changed. First run records a baseline.
- **Three output formats**: terminal report, `--json`, and `--rss`
- **Privacy controls**: optional SOCKS/HTTP proxy covering every request, user-agent rotation, per-host request pacing with jitter, per-request cookie clearing, and conditional GETs. `--test` prints URLs without sending
- **`youpdated uninstall`** to remove every file from the tool. Refuses directories it didn't create or have other files.

### Known issues

- YouTube's RSS endpoint throttles occassionaly and 404s valid URLs; fallback covers, but a run can still fail all three. Retry or set `privacy.proxy`.
- Some itch games publish no "Updated" timestamp, so build updates are reported undated.
- Firefox publishes current versions, so it reports one item per channel.
- Edge exposes release notes only for the stable and beta channels. (But like, it's Edge, why do you want to know when it updates?)

[0.6.0]: https://github.com/Void1-1/youpdated/releases/tag/v0.6.0
[0.5.0]: https://github.com/Void1-1/youpdated/releases/tag/v0.5.0
[0.4.0]: https://github.com/Void1-1/youpdated/releases/tag/v0.4.0
[0.3.1]: https://github.com/Void1-1/youpdated/releases/tag/v0.3.1
[0.3.0]: https://github.com/Void1-1/youpdated/releases/tag/v0.3.0
[0.2.1]: https://github.com/Void1-1/youpdated/releases/tag/v0.2.1
[0.2.0]: https://github.com/Void1-1/youpdated/releases/tag/v0.2.0
[0.1.1]: https://github.com/Void1-1/youpdated/releases/tag/v0.1.1
[0.1.0]: https://github.com/Void1-1/youpdated/releases/tag/v0.1.0
