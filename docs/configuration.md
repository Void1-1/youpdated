# Configuration

Everything Youpdated watches, and how, is in a YAML file. `youpdated init` writes a short starter: each section's header, the basic privacy settings at their defaults, and a commented-out example to uncomment. [Full example](#full-example) shows the rest. For what to put under each source, see [Where to find identifiers](../README.md#where-to-find-identifiers).

- [Where the config is](#where-is-the-config)
- [Multiple configs](#multiple-configs)
- [Identifier details](#identifier-details)
- [Full example](#full-example)
- [Git forges](#git-forges)
- [Web pages](#web-pages)
- [JSON documents](#json-documents)
- [Ignoring update types](#ignoring-update-types)
- [Filtering by version](#filtering-by-version)
- [Tracking the latest release](#tracking-the-latest-release)
- [How long history is kept](#how-long-history-is-kept)
- [Checking your config](#checking-your-config)
- [Upgrading to v1](#upgrading-to-v1)

## Where is the config

`youpdated init` **prints the path it used**, which is:

| OS | Config file | History database |
| --- | --- | --- |
| macOS | `~/Library/Application Support/youpdated/configs/default.yaml` | `~/Library/Application Support/youpdated/history/default-state.sqlite3` |
| Linux | `~/.config/youpdated/configs/default.yaml` | `~/.local/share/youpdated/history/default-state.sqlite3` |
| Windows | `%LOCALAPPDATA%\youpdated\configs\default.yaml` | `%LOCALAPPDATA%\youpdated\history\default-state.sqlite3` |

A setup from before named configs kept its `config.yaml` and `state.sqlite3` directly in the `youpdated` folder. v1 doesn't read them there: see [Upgrading to v1](#upgrading-to-v1).

Four locations are checked when running, in the following order, and the first one found is used:

1. `--config PATH` (or a config's name, see [below](#multiple-configs)), if you pass it
2. `./youpdated.yaml` or `./youpdated.yml` in the current directory
3. `youpdated.yaml` or `youpdated.yml` beside the tool: the root of a checkout you run from source, so its config works from any directory
4. the default config: the per-user path in the table above, unless you've [chosen another](#the-default-config)

Use `youpdated init -c ./youpdated.yaml` if you'd rather keep the config in a project folder. Add `--force` to overwrite an existing file.

## Multiple configs

A named config is a separate setup: its own sources, `settings:` (proxy, notifications, privacy), history, and, if set, its own passphrase. Use them to keep groups of sources apart, like work dependencies checked through a different proxy or notifying a different webhook.

```sh
youpdated init work                 # configs/work.yaml, with its history in history/work-state.sqlite3
youpdated add -c work npm react     # -c NAME works on check, list, add, rm, import, edit, encrypt, and decrypt
youpdated check -c work
YOUPDATED_CONFIG=work youpdated check # or pick it for a shell or a scheduled job
youpdated configs                   # list them
youpdated check --all-configs       # the default, then every named config, in turn
youpdated configs set-default work  # use it without -c, here and in the desktop apps
youpdated configs rename work office
youpdated configs merge office      # add what it follows, and its history, to the default config, use --into NAME for another config
youpdated configs rm work           # delete it and its history
```

Names are up to 32 lowercase letters, digits, `-`, and `_`. `-c` takes a name when the value has no `/`, `\`, or `.`, and a path otherwise. A name with no config of that name falls back to a file of that name. `-c` wins over `$YOUPDATED_CONFIG`, and `-c default` always means the config named `default`, even in a folder with its own `youpdated.yaml`.

A config without a name (`-c ./other.yaml`, or a project's `./youpdated.yaml`) uses the history of the config named `default`, whichever config is the default. Pass `--state` to give it its own.

`check --all-configs` runs the default config, if there is one, and then each named config, each with its own settings and history. A config that fails to load or unlock is reported, and the rest still run. It can't be combined with `-c`, `--state`, `--json`, or `--rss`. To unlock several encrypted configs without a terminal, see [Encryption](encryption.md).

### The default config

The default config is the one used without `-c`, and the one the desktop apps show by default (they can also show the others, on [Mac](macos-app.md#multiple-configs) and [Windows](windows-app.md#multiple-configs)). It's the config named `default` unless you choose another with `youpdated configs set-default NAME`. Go back with `youpdated configs set-default default`. `youpdated configs` displays which it is.

`-c`, `$YOUPDATED_CONFIG`, and a `youpdated.yaml` in the current directory all win over it. An app that's already open switches the next time it's launched. The choice is kept in a file named `default-config`, beside the `configs` folder. If the config it names is gone, commands without `-c` will stop with an error until you choose another.

### Renaming a config

`youpdated configs rename OLD NEW` renames the config's file and its history. The config named `default` can't be renamed, but another one can be made the default instead.

A renamed config's variables will change with it: `YOUPDATED_PASSPHRASE_WORK` and `YOUPDATED_KEYFILE_WORK` become `YOUPDATED_PASSPHRASE_OFFICE` and `YOUPDATED_KEYFILE_OFFICE`, so update any scheduled job that sets them, or that uses `-c work`. A key saved in the OS keystore will keep working.

### Merging configs

`youpdated configs merge NAME...` adds what each config follows, and its history, to the default config, or to another with `--into NAME`. `--test` shows what it would do without making changes. The merged configs are kept unless you add `--delete`.

- **Rules:** entries keep their `ignore:`, `versions:`, `titles:`, and `installed:`. Top-level `ignore:` and `versions:` rules that covered them are written onto each entry. The config merged into applies its own top-level rules to them too. If it already follows something, its rules and priority for that are kept.
- **Settings** aren't merged, and the ones that differ are listed. If a merged config used a proxy, what it followed is checked with the other config's connection settings from then on.
- **History:** anything unread in either config stays unread. Merging sends no notifications, and the next check doesn't report the same updates again.
- **Encryption:** each config is unlocked with its own passphrase. Merging an encrypted config into an unencrypted one writes what it follows and its history **unencrypted**. That needs a second confirmation, or `--decrypt` with `--yes`. To keep them encrypted, run `youpdated encrypt` on the config you're merging into first.

`youpdated edit` opens whichever one is used in your editor, so you don't need its path. See [`edit`](usage.md). To choose the editor, set `settings.editor` to a command (`code`, `vim -n`), a program's path, or (on macOS) an app's name or path (`TextEdit`, `/Applications/Zed.app`). It's used over `$VISUAL` and `$EDITOR`.

## Identifier details

More details and options beyond the [basics](../README.md#where-to-find-identifiers):

- **git:** `host/owner/repo` as well as a URL, and GitLab subgroups (`group/sub/project`) work. A dotted first segment reads as a host, so give a dotted group a `host:` (`repo: my.group/sub/project` with `host: gitlab.com`). A pasted page within a repo (`/releases/tag/v1`) is trimmed to the repo, but `owner/repo/extra` is refused instead of read as `owner/repo`. Self-hosted servers are covered in [Git forges](#git-forges).
- **homebrew:** only `homebrew/core` and `homebrew/cask` are covered, not third-party taps.
- **pypi:** case, `-`, `_`, and `.` don't matter. Ex: `typing_extensions` and `Typing-Extensions` are the same package.
- **crates, rubygems:** the name as published; crates.io doesn't tell `-` from `_`.
- **go:** a module path with a `/` after its domain. A major version past 1 is its own module (`github.com/jackc/pgx/v5`). The proxy has no dates, so only the versions listed are looked up, once each.
- **packagist:** `vendor/package`, tagged versions only. Dev branches aren't read.
- **nuget:** ids aren't case-sensitive. Unlisted versions are skipped.
- **maven:** `group:artifact`, or `group:` and `artifact:`. `repository:` points at a repository other than Maven Central, such as `https://dl.google.com/android/maven2`. Maven metadata has no dates, so versions are listed in the order they were published, and `-SNAPSHOT` builds are skipped.
- **sparkle:** the URL of the appcast a Mac app checks for updates. Builds on a Sparkle channel (usually `beta`) are tagged `prerelease` and the channel's name.
- **appstore:** an Apple app's number or bundle id (`com.apple.dt.Xcode`), from the US store unless `country:` (two letters) says otherwise, or written `gb/284882215`. Only the current version is listed.
- **flathub:** the app's releases come from its own metadata, so they're as complete as its developer keeps them.
- **fdroid:** F-Droid gives no dates. Versions newer than the one F-Droid suggests are tagged `prerelease`.
- **winget:** versions are read from the `microsoft/winget-pkgs` repo through GitHub's API, with no dates. Anonymous requests are limited to 60 an hour, shared with the `git` source; `GITHUB_TOKEN` raises it.
- **steam:** the game's name is looked up for you; set `name:` to override it. `watch: [news, builds]` also reports new builds, including ones without a post, see [Steam builds](#steam-builds).
- **gog:** the product id, from `windows` builds unless `os: mac`. Builds on a branch other than the default are tagged `prerelease` and the branch's name.
- **modrinth:** a project's slug or id. `loaders:` and `game_versions:` narrow it to builds for them. A version's uid is its Modrinth id, since one version number is often published once per loader. The Minecraft versions a version is for are left out of its number, so `mc26.3-0.9.3-neoforge` is reported as `0.9.3-neoforge`.
- **youtube:** a `UC…` channel id or a full channel URL also works. `include:` watches only some of a channel's uploads: `videos`, `shorts`, `live`, or a list of them. It keeps the channel's history. Through Invidious, Shorts have no dates.
- **browser:** narrow it with `platform:` and `channel:`, as in the [full example](#full-example).
- **json:** a URL of a JSON or YAML document. Set `name:` to title it. Which version is read, and how to watch a list of them, is under [JSON documents](#json-documents).
- **webpage:** a URL. Set `name:` if the page's title is long. How the version is found, and what to do when it isn't, is in [Web pages](#web-pages).

## Full example

Every source entry takes **a bare value** or **a mapping**. The bare value is the simplest form; mappings can add more options.

```yaml
about:
  version: 1                         # the config's format

settings:                            # run-wide options
  privacy:
    # proxy: socks5://127.0.0.1:9050 # Tor's default SOCKS port
    user_agent: rotate               # 'rotate', 'youpdated', or a fixed UA string
    jitter: [0.5, 3.0]               # random gap between hits on one site
    concurrency: 4                   # requests in flight at once; fast mode raises 4 or more to at least 64
    timeout: 20                      # seconds; connecting gets 8 of them, unless through a proxy
    # fast_mode: true                # faster, less private: see docs/privacy.md
    # slow_mode: true                # for a bad connection or strict rate limits: see docs/privacy.md
  expiry: 1y                         # forget items missing from every fetch this long
  track_latest: true                 # also ask forges and Steam for the latest release
  notify_upcoming: true              # also report scheduled streams and future posts when found
  editor: code                       # what `youpdated edit` opens
  notify:                            # optional: push new updates somewhere
    webhooks:
      - https://ntfy.sh/my-private-topic
    command: notify-send "{label}" "{title}"

ignore:                              # update types you never want reported
  '*': [prerelease]                  # '*' is every source
  git: [commit]

versions:                            # which versions are reported
  npm: {bump: major}                 # only new major versions, like 19.0.0

sources:
  git:                               # GitHub, GitLab, Codeberg, Forgejo/Gitea
    - python/cpython                 # easy: owner/repo means GitHub
    - repo: astral-sh/uv             # advanced:
      watch: [releases, commits]     # releases | tags | commits
      branch: main                   # for `commits`
      ignore: [tag]                  # adds to the rules above, this entry only
    - https://gitlab.com/gitlab-org/cli
    - codeberg.org/forgejo/forgejo
    - repo: https://gitlab.gnome.org/GNOME/gtk
      watch: [releases, tags]        # releases | tags | commits
    - repo: tools/deploy             # a self-hosted instance
      host: git.example.org
      forge: forgejo                 # github | gitlab | forgejo (gitea is forgejo)
      token_env: EXAMPLE_GIT_TOKEN   # name of an env var holding a token

  npm:
    - express
    - "@types/node"
    - package: react
      tag: next                      # follow a dist-tag other than latest

  homebrew:
    - wget                           # a formula
    - cask:firefox                   # a cask
    - cask: docker                   # mapping form because a formula and a cask can share a name
      name: Docker Desktop

  pypi:
    - httpx
    - youpdated
    - package: django
      name: Django
      ignore: [prerelease]           # skip alphas, betas, rcs, and dev releases
      versions: {bump: minor}        # 5.2.0 and 6.0.0, but not 5.2.1

  crates: [serde]                    # crates.io
  go: [github.com/spf13/cobra]       # the module proxy
  rubygems: [rails]
  packagist: [monolog/monolog]
  nuget: [Newtonsoft.Json]
  maven:
    - com.google.guava:guava         # Maven Central
    - package: androidx.core:core
      repository: https://dl.google.com/android/maven2

  sparkle:                           # a Mac app's update feed
    - https://www.iterm2.com/appcasts/final_modern.xml
  appstore:
    - 284882215                      # the number after `id` in the App Store URL
    - app: com.apple.dt.Xcode        # or a bundle id
      country: gb
  flathub: [org.mozilla.firefox]
  fdroid: [org.fdroid.fdroid]
  winget: [Mozilla.Firefox]

  steam:
    - 440                            # appid; the store name is resolved for you
    - appid: 730
      name: Counter-Strike 2
    - appid: 620
      watch: [news, builds]          # news only by default
      branches: [public, beta]       # public by default

  itch:
    - https://hempuli.itch.io/baba-is-you # devlogs and builds (default)
    - url: https://aak581.itch.io/engineering-marvels-from-hell
      watch: [devlog, releases]      # choose one if you prefer

  gog:
    - 1207658924                     # product id
    - product: 1207658924
      os: mac                        # windows (default) or mac

  modrinth:
    - sodium
    - project: iris
      loaders: [fabric]
      game_versions: ["1.21.1"]      # quote versions

  youtube:
    - "@NASA"                        # handle, channel id, or channel URL
    - https://www.youtube.com/playlist?list=PLxxxxxxxxxxxxxxxx
    - playlist: PLxxxxxxxxxxxxxxxx   # or just the playlist's id

  browser:
    - chrome
    - brave
    - firefox
    - browser: edge
      platform: windows              # mac | windows | linux | android | ios
      channel: beta                  # stable | beta | dev | canary (+ esr/nightly for firefox)

  feed:                              # anything with an RSS/Atom feed
    - https://blog.rust-lang.org/feed.xml
    - url: https://github.com/obsidianmd/obsidian-releases/releases.atom
      name: Obsidian
      limit: 5

  json:                              # the version in a JSON or YAML document
    - https://example.com/app/latest.yml
    - url: https://nodejs.org/dist/index.json
      name: Node.js
      items: .                       # every entry of a list, here it's the whole document
      published: date                # paths start at the entry

  webpage:                           # anything else: the version a page shows
    - https://www.videolan.org/vlc/
    - url: https://www.7-zip.org/
      name: 7-Zip
      regex: 'Download 7-Zip ([\d.]+)' # define the version information location
```

The top level has three parts: `settings:` for options that apply to the whole run/tool, `ignore:` and `versions:` rules for which updates are reported, and `sources:` (required). `settings.privacy` is explained in [Privacy](privacy.md), and `settings.notify` in [Notifications](notifications.md).

## Git forges

The `git` source watches a repository on GitHub, GitLab, or Forgejo/Gitea (Codeberg runs Forgejo) using a repo URL, `host/owner/repo`, or `owner/repo` for GitHub.
Every forge accepts `watch:` (`releases`, `tags`, `commits`) and `branch:` for commits.

The forge is known for `github.com`, `gitlab.com`, `codeberg.org` and `gitea.com`, and a guess is attempted for a self-hosted host with `gitlab`, `gitea`, `forgejo` or `github` in its name (`gitlab.gnome.org`). Anything else needs `forge:`. GitHub Enterprise hosts should use `forge: github`.

No forge needs credentials for *public* repos. A token only raises rate limits, and is read from an environment variable, not the config. `GITHUB_TOKEN` can be used for `github.com` and `GITLAB_TOKEN` for `gitlab.com`. A host's token is only ever sent to that host, named per entry with `token_env:`

Updates are reported under the `git` source with the host in the name:
`github.com/python/cpython`, not `python/cpython`.

## Web pages

The `webpage` source watches a page that has no feed or registry and reports its version when it changes. Each check looks for the version in these places, most reliable first:

1. **Structured data:** JSON-LD or microdata `softwareVersion`, which many product pages publish for search engines.
2. **Download links** with a version in the file name, like `App-2.4.1.dmg` or `app_2.4.1_amd64.deb`. All of them must agree.
3. **Text naming the latest version:** "Latest version: 2.4.1", "Current version is 2.4.1", "Stable 2.4.1".
4. **Text labeling a version:** "Version 2.4.1", "Release 2.4.1".

The first place with a version decides, and it has to name only one. **A check will try to fail over reporting the wrong version**, so it fails when:

- That place names several versions, like a changelog's "Version 2.4.1 … Version 2.4.0", or links to both the current release and the previous one.
- Two places name different versions, like structured data that's out of date, or "Version 2.4.1" beside a single `App-1.9.8.dmg` for older systems. A series agrees with its release: "GIMP 3.2" beside `gimp-3.2.6-setup.exe` is fine.
- There's no version anywhere. A page whose content is built by JavaScript has nothing to read, as Youpdated doesn't run it. If the page links a feed, the error states, as a feed is the better thing to watch.

The page is *not* searched for its highest version-like number. Versions something needs, replaced, or is built on are left out ("Requires macOS 14.0 or later", "Python 3.11+", "upgrading from version 1.9", "Tested on macOS version 14.6", "Apache License, Version 2.0"), and so are series like "2.4.x", dates, and copyright years.

**Where the version was found is remembered.** If a later check finds it somewhere else, it fails rather than reporting, so that a redesigned page can't report incorrect versions. Set `regex:` to pin a version location, or start over with `youpdated rm --wipe webpage URL` and re-`add`.

**When it can't tell, give it `regex:`.** It's matched against the page's HTML, as your browser's View Source shows it, and the first match is the version: its `version` named group, otherwise its first group, otherwise the whole match. Regex replaces the search entirely, so other versions on the page don't matter.

```yaml
sources:
  webpage:
    - url: https://www.wireshark.org/download.html
      regex: 'Stable Release: ([\d.]+)'
    - url: https://example.com/download
      regex: '(?i)example-(?P<version>[\d.]+)-mac\.dmg'   # (?i) ignores case
```

Each check gives one update: the version, linking to the page. A version with a prerelease marker (`2.5.0-beta.1`, `3.13.0rc1`) is tagged `prerelease`. To see what a page reads as without waiting for it to change: `youpdated check --all -v -s webpage`, which also shows where each version was found.

## JSON documents

The `json` source watches a JSON or YAML document for a version: the file an app's own updater reads (`latest.json`, electron-builder's `latest.yml` and `latest-mac.yml`), or a public API's answer. Use it when nothing more specific fits: a GitHub repo, a package, or a feed has its own source, and those read more detailed information.

**With only a URL**, the document is read for a key named `version`, `tag_name`, or `latest`, at any depth and in any case, that holds a version. There has to be only one, or several that agree. **A check will try to fail over reporting the wrong version**:

- Several keys hold different versions. The error lists each one's path.
- No key holds a version. A word (`latest: stable`), a flag (`latest: true`), or a commit hash doesn't count. The error lists the document's keys.

**Where the version was found is remembered**, and later checks read it from there, so a version key added elsewhere changes nothing. If it's missing, the check fails. Set `version:`, or start over with `youpdated rm --wipe json URL` and re-`add`.

**When it can't determine a version, use `version:`**, the path of the version in the document:

```yaml
sources:
  json:
    - url: https://launchermeta.mojang.com/mc/game/version_manifest.json
      name: Minecraft
      version: latest.release
    - url: https://formulae.brew.sh/api/formula/wget.json
      version: versions.stable
      link: https://formulae.brew.sh/formula/wget   # what an update links to
```

A path is keys joined by dots, with `[0]` for a list's first entry and `[-1]` for its last: `releases[0].tag_name`. A key with a dot in it goes in brackets and quotes: `packages["com.example.app"].version`. A leading dot is allowed, and keeps YAML from reading a path that starts with a bracket as a list: `.[0].tag_name`. `.` on its own is the whole document.

**To watch a list, use `items:`**, the path of the list. Each entry is an update, and the other paths start at the entry:

```yaml
sources:
  json:
    - url: https://example.com/api/releases
      name: Example
      items: releases                # or releases[*]
      version: tag_name              # skipped, each entry's version, tag_name, or latest key
      title: name
      link: html_url                 # a relative address is joined to the document's
      published: published_at
      limit: 10                      # newest entries read per check, 20 default
```

- `[*]` reads every entry of a list on the way: `channels[*].builds`.
- An entry that is a value instead of a mapping is the version itself: `[8, 11, 17, 21]`.
- A mapping is read as version to details, as in `{"2.4.1": {...}, "2.4.0": {...}}`: each key is a version, unless its entry names one or `version:` is set.
- An entry with no version is left out, and a version listed twice (once per platform) is one update.
- The newest are the latest by `published:` when every entry has a date, and otherwise the highest version numbers, since a list can run either way.

| Option | Function |
| --- | --- |
| `version` | Path of the version. |
| `items` | Path of a list of versions. |
| `title` | Path of the update's title. |
| `link` | Path of the update's address, or an address for every update. |
| `published` | Path of the date. |
| `limit` | With `items:`, how many of the newest entries are read. |

A version with a prerelease marker (`2.5.0-beta.1`, `3.13.0rc1`) is tagged `prerelease`. To see what a document reads as without waiting for it to change: `youpdated check --all -v -s json`.

## Ignoring update types

Every update has one or more **tags** describing what it is. An `ignore:` rule drops updates carrying a tag you list.

```yaml
ignore: [prerelease]          # shorthand: applies to every source
```

```yaml
ignore:
  '*': [prerelease]           # every source
  git: [commit, tag]          # just this source
```

Either form can be combined with a per-entry rule, which **adds** to it:

```yaml
sources:
  git:
    - python/cpython                    # global rules only
    - repo: astral-sh/uv
      ignore: [tag]                     # global rules + `tag`
```

These are the tags each default source sets:

| Source | Tags |
| --- | --- |
| `git` | `release`, `prerelease`, `tag`, `commit` |
| `npm` | `release`, `prerelease`, `latest` |
| `homebrew` | `release` |
| `pypi` | `release`, `prerelease`, `latest`; `status` plus `archived`, `deprecated`, or `quarantined` |
| `crates`, `go`, `rubygems`, `packagist`, `nuget`, `maven` | `release`, `prerelease`, `latest` |
| `sparkle` | `release`, `latest`, `critical`; `prerelease` and the channel's name |
| `appstore` | `release`, `latest` |
| `flathub`, `fdroid`, `winget` | `release`, `prerelease`, `latest` |
| `gog` | `release`, `latest`; `prerelease` and the branch's name |
| `modrinth` | `release`, `latest`; `prerelease` and `beta` or `alpha` |
| `itch` | `devlog`, `build`, `page` |
| `browser` | `release`, and channel (`stable`, `beta`, `dev`, `canary`, `esr`, `nightly`) |
| `youtube` | `video`; `short` (from the official feed, or `include: shorts`), `upcoming` (see [Upcoming items](#upcoming-items)), `live` (from Invidious) |
| `steam` | `news`; `build`, plus the branch's name when it isn't `public` (with `watch: [news, builds]`) |
| `feed` | `item` |
| `json` | `release`, `prerelease` |
| `webpage` | `release`, `prerelease` |

An update is dropped if it carries **any** tag listed. A GitHub release candidate is tagged both `release` and `prerelease`, so ignoring `prerelease` drops it while ordinary releases stay.

An itch build is tagged `build`, not `release`. It is a fingerprint of the game page, not a published release. A page with a date move and no new files is tagged `page`. So `ignore: [build]` drops new builds while keeping devlog posts, and ignoring `release` everywhere leaves itch alone. (`watch: [devlog]` on an itch entry still turns builds off outright)

Without a `GITHUB_TOKEN`, `prerelease` is inferred from the tag name (`v3.15.0rc2`, `1.2.0-beta.1`, `v22.3.0-next.2`, `v4.2.0-M2`, `3.40.0.CR1`, `llvmorg-24-init`), because the anonymous `.atom` feeds don't have prerelease flags. With a token, GitHub's flag is used. GitLab has no prerelease flag, so it is always inferred; Forgejo's flag is always used. A project whose prereleases have plain version numbers, such as PCSX2's nightlies, only marks them with GitHub's flag, so they need a token to be told apart.

## Steam builds

A `steam` entry reports a game's posts. Many updates have none, so `watch:` can add the game's builds:

```yaml
sources:
  steam:
    - appid: 620
      watch: [news, builds]             # [builds] leaves the posts out
      branches: [public, beta]          # public by default
```

- **A build is a new upload to one of the game's branches.** `public` is the default, and the others are under **Betas** in the game's properties in Steam. Each build is its number, the time its branch got it, and a link to its SteamDB page.
- **Sourced from Steam**. Steam gives a game's builds only to a logged-on Steam client, so Youpdated logs on anonymously, like `steamcmd +login anonymous` does. Requiring no account and sending nothing about you, only the games it asks about. It's one connection to Steam's servers for every game in a check, through your proxy, and it logs off when the check ends. See [Privacy](privacy.md#what-each-source-contacts).
- **A build number isn't a version.** `bump`, `min`, and `installed:` don't compare it.
- **A branch put back on a build you've already seen** isn't reported again.

**What changed in the files** is on GitHub for some of Valve's games, in the repos [SteamDB's trackers](https://github.com/SteamTracking) commit to after each update. The `git` source reads them:

```yaml
sources:
  git:
    - repo: SteamTracking/GameTracking-CS2
      watch: [commits]
```

## Filtering by version

A `versions:` rule reports only some of a target's versions:

```yaml
sources:
  npm:
    - package: react
      versions:
        bump: major                     # 19.0.0, not 18.3.1
  pypi:
    - package: django
      versions:
        min: "5.0"                      # 5.0 and later, nothing from 4.2
  git:
    - repo: python/cpython
      versions:
        match: "v3.12.*"                # only the 3.12 line
```

- **`bump: major`** reports a version only when its first number is higher than every release before it: 4.0.0 after 3.9.2, but not 4.0.1. `minor` also reports 3.10.0, and `patch` also reports 3.9.3. A backport, such as 3.12.8 released after 3.13.0, is never a bump, and neither is a build number like Chrome's 131.0.6778.85 after 131.0.6778.69. `bump: any` reports every version, which is the default.
- **`min`** reports only versions at or above it. `min: 4` keeps 4.0.0 and its release candidates, and drops 3.9.2. Put it in quotes when it has a dot, as YAML reads `3.10` as the number 3.1.
- **`match`** reports only versions a pattern fits. `*` is any text, `?` one character, and `[0-9]` one of a set. The pattern has to fit the whole version as its source writes it. A list takes a version any of its patterns fit: `["llvmorg-*", "swift-*"]`. Always put a pattern in quotes.

Versions are compared by their numbers: `v3.15.0rc1` counts as 3.15, `1.25.0_2` as 1.25, and `curl-8_11_1` as 8.11.1, so any dotted or underscored numbering works, not only semver. Numbers stuck to a word, like `mc1.21.1` or `alpine3.20`, are taken for what a release is built for when other numbers follow, so `mc1.21.1-0.6.0` counts as 0.6. A version with the same numbers as one before it, such as `2026.1.post1` or a Homebrew revision, isn't a second bump. Updates without a version, such as commits, devlog posts, and videos, are never filtered; a version without a number to read, like `stable` or a dated snapshot tag, always is.

A prerelease is an update its source tags `prerelease` (see [the tags each source sets](#ignoring-update-types)). Only the first one toward a bump is reported, as a heads-up, and then the final: `bump: major` shows 4.0.0rc1 and 4.0.0, but not 4.0.0rc2 or the nightlies in between. Add `ignore: [prerelease]` to see only the final. A browser's beta or nightly channel isn't tagged, so its betas are that channel's releases.

Like `ignore:`, rules can be set for every source or for one, and an entry's own rules override them one rule at a time:

```yaml
versions: {bump: major}               # shorthand: every source
```

```yaml
versions:
  '*': {bump: minor}                  # every source
  npm: {bump: major}                  # just this source

sources:
  npm:
    - express                         # bump: major
    - package: react
      versions: {min: "18"}           # bump: major, and 18 or later
    - package: vue
      versions: {bump: any}           # every version
```

Unlike an ignored update, a version `bump` or `min` leaves out still counts as seen, so loosening the rule later doesn't report the versions it skipped. The summary line says how many were left out, and `--json` counts them as `filtered`.

`match` works like `ignore:` instead. A version it doesn't fit is dropped: unrecorded, counted with the ignored updates, and a widened pattern will report the ones the source still lists. So `bump` compares only the versions that fit, and `app-v1.1.0` is a minor bump after `app-v1.0.0` even when the same repo has released `v1.5.0`. Updates without a version are kept.

Other releases can push the one you follow off the list, and `track_latest` doesn't help here, as a repo's latest release may not fit the pattern. When a `git` entry's list of releases has none that fit, up to five more pages are read for the newest that does.

A target with `bump` keeps its highest versions in its history. A new version is compared against releases the source no longer lists, and a source that lists only the current version, like `homebrew`, has something to compare the next one against. `check --all` compares only against what the source lists, since the history is past every version listed. So it can show the oldest listed version of a line as a bump, like 3.15.1 once 3.15.0 has dropped off the list. A target's first check with `bump` is compared the same way.

## Sources without versions

YouTube videos, Steam news, and feed posts come out once each, without a version, so `bump`, `min`, `match`, and `installed:` have nothing to compare: every item passes them. Set on a `youtube` or `steam` entry (or `versions.youtube`), they do nothing, and `check` warns about it. Filter these by title, or read a version from each title.

```yaml
sources:
  youtube:
    - channel: "@SomeStudio"
      include: videos                   # no Shorts or streams; see Identifier details
      titles:
        match: ["*devlog*", "*update*"]   # only titles one of these fits
        ignore: ["*#shorts*"]             # and none of these
    - channel: "@SomeGame"
      versions: {from: title, bump: minor}  # "Update 1.4 trailer" is 1.4
  steam:
    - appid: 570
      versions: {from: 'Patch (\d+\.\d+)', min: "7.36"}
```

- **`titles:`** takes `match` and `ignore`, each a pattern or a list of them, as `versions: {match:}` does, and fits titles in any case. A title has to fit a `match` pattern, when there are any, and no `ignore` pattern. Like `ignore:`, a dropped item isn't recorded, and changing the patterns reads the whole list again. It's per entry. YouTube tests different titles for one video, so a video's title can change after the filter has seen it, and a video dropped under one title can be reported under another.
- **`versions: {from: title}`** reads a version from each title that names one: a dotted number anywhere (`Update 1.4 trailer`, `v2.0.1-beta`), else a number after `v`, `version`, `update`, `patch`, `build`, `release`, or `hotfix` (`Patch 12`, `Hotfix #3`). A number with a year in it, like `Recap 2025.12` or `Patch 2026`, is taken for a date and skipped, so a version numbered by year (`2024.1`) needs a pattern. Check what a channel's titles look like before adding `bump` or `min`: a `bump` target keeps the highest version it has seen, so one title read wrongly as a high version leaves out every real one after it until a higher one comes. Then `bump`, `min`, `match`, and `installed:` work on it, and a title without a version passes them as before. A pattern in quotes in place of `title` finds the version instead: its first group that matched, or the whole match without groups. A version the source gives itself is never replaced, and `from:` can be set for a source or every source, like the other rules.
- **Many new items from one entry** (5 or more, none with a version) show as one line in the terminal, `12 new videos, newest: ...`, and in Discord, Slack, and ntfy. `-v` lists each, and `json` webhooks and commands still get every item.
- **Items may be missing.** A source lists only its newest items: a channel's official feed shows its last 15 videos. When 5 or more come back and every one of them is new, more may have come out since the last check than the source still lists, so `check` adds `15+ new: older videos may be missing` under them, and `--json` lists the target in `gaps`. This works for every source, not only those without versions.

## Upcoming items

An item that isn't out yet is **upcoming**: a scheduled stream or premiere, posts dated in the future, an announced release, etc. It isn't reported or recorded as seen, so once it's out a check reports it as new. Every upcoming item is tagged `upcoming`.

- **What counts.** Any item dated more than 10 minutes ahead of your device is upcoming until then. YouTube's official feed lists a scheduled stream or premiere with no views, so a video with no views yet is upcoming until it has some (unless no video in the feed has any). A recently released video can have none for a check or so too, which only reports it a check later. Invidious marks a premiere and gives the time it starts. The Data API doesn't say yet.
- **What happens to one.** A target with an upcoming item is fetched in full each check (no `304 Not Modified`), so it sees the item go out even when nothing else changed. An item taken down before it's released disappears without being reported. One still upcoming 30 days after its date, such as a stream that was scheduled and never started, is removed from the upcoming list, but is still reported if it does release. A source that lists only its newest items can push one off its list before it's out, and then it's never reported.
- **`ignore: [upcoming]`** leaves them out until they're released and they're also left out of the apps' Upcoming section. In the apps, the option is **Hide upcoming items** under **Filters…** for a YouTube channel, Steam game, or feed.
- **The apps** list them in an **Upcoming** section above the updates, soonest first. The CLI doesn't show them, unless:

```yaml
settings:
  notify_upcoming: true
```

With the setting enabled, each upcoming item is also reported the first time a check finds it, separate from new updates: in its own panel in the terminal, under `upcoming` in `--json`, as `Upcoming: ...` in `--rss`, Discord, Slack, and ntfy, and with its `upcoming` tag to `json` webhooks and commands. Once it's released it's reported again as a new update.

## Installed versions

Specify which version of an item is installed, and only releases after are reported:

```yaml
sources:
  pypi:
    - package: django
      installed: "5.1.4"                # 5.1.5, 5.2.0, and 6.0.0; nothing from 5.1.4 or earlier
  homebrew:
    - name: wget
      installed: "1.24.5"
```

Set it with `youpdated installed pypi django 5.1.4`, or when adding with `youpdated add pypi django --installed 5.1.4`, and remove with `youpdated installed pypi django --clear`. `youpdated scan` writes it for what it finds and adds, and updates it on entries that already have a installed version set. See [the command reference](usage.md#command-reference). Like `min:`, put it in quotes.

- **A first check reports what you're behind on.** Normally a target's first check records what exists without reporting it. With `installed:`, the releases after it are reported, and notified, immediately. If you're up to date, the first check is silent as usual. Updates without a version, like commits and posts, aren't reported on a first check, and later checks report them as usual.
- **A release at or before the installed version is left out**, and counted as seen, like one `min:` leaves out. Setting an older version later doesn't report releases you've already seen, but `youpdated list` shows that one is out: `5.1.4 → 5.2.0`.
- **Versions are compared as PEP 440 when both fit**, so `5.2.0rc1` is after `5.1.4` and before `5.2.0`. Otherwise their numbers are compared with the same system as `bump:` (`v3.15.0`, `1.25.0_2`, `curl-8_11_1`), and at the same numbers a final release is after a beta. A version without numbers, like `stable`, is never later.
- **It works alongside `versions:` and `ignore:`.** A release has to pass all of them: with `versions: {bump: minor}` and `installed: "5.1.4"`, 5.1.5 is left out and 5.2.0 is reported. A prerelease after the installed version is reported unless `ignore: [prerelease]` drops it.

Notification commands and `json` webhooks get it as [`{installed}`](notifications.md#commands), beside `{version}`.

It's per entry, not per source. `installed:` is the version a source lists, so it has to be numbered the same way. A Mac app's App Store version and its Sparkle feed's are its "short version" (`6.5.2`), and a Steam game has no version to set.

## Tracking the latest release

Each check reads only the newest items a source lists, ex: 10 releases for a GitHub repo (20 with a token, and on GitLab and Forgejo), and what a Steam game's news feed lists. A project that publishes nightlies, canaries, or announcements faster than you check can push a release off that list before it's seen.

`npm` and `pypi` also list the 10 newest final releases and the `latest` version, from the same request, so they always do this. So does Brave's stable channel when the GitHub API is rate-limited and the feed it falls back to is all nightlies. For `git` and `steam` it takes a request of its own per entry, so it's opt-in:

```yaml
settings:
  track_latest: true
```

With it, a `git` entry watching releases also asks the forge for its latest release: where `/releases/latest` points on GitHub (the API, with a token), GitLab's latest permalink, or Forgejo's latest release. A `steam` entry asks for the newest post the developer marked as an update. It's added only when the list doesn't have it already, so nothing is reported twice. When the list comes back unchanged (`304 Not Modified`), the latest release is likely unchanged, so it's asked for again only every 12 hours. A list holding every release (fewer than a page, with no next one) already has the latest, so it isn't asked for at all. Without a GitHub token, that release has no date. `check --test -v` lists the extra requests.

## How long history is kept

The history database remembers every item it has reported so nothing repeats. To bound its growth, an item that hasn't appeared in any fetch for a year is forgotten, along with everything from targets you've removed from the config. Change the window with `settings.expiry`, or turn pruning off:

```yaml
settings:
  expiry: 180d      # 30d, 52w, 2y, ... (at least 1d, max 100y)
  # expiry: never   # keep everything
```

Pruning is safe: an item still listed by its source is never forgotten, however old, so nothing is reported a second time. Targets that failed this run, or were left out with `--source`, keep their history until they next fetch cleanly.

To forget a target's history immediately, remove it with `youpdated rm --wipe`. See [Usage](usage.md#command-reference).

## Checking your config

Check your config without sending a request:

```sh
youpdated check --test -v
```

That validates the file and prints every URL it would fetch. Config mistakes exit `1` with a message for the issue. An entry a source can't read is listed in the `problems` panel while the rest are checked, and with `--fail-on-error` it exits `2`.

A config's top level holds only `about`, `settings`, `ignore`, `versions`, and `sources`. Any other key is an error. A config file must start with `about: version: 1`, which `init` and the apps write. Without it, the config is refused as one from before v1, unless the file holds nothing at all.

## Upgrading to v1

v1 reads only configs and history in the v1 format. It doesn't convert ones from a beta (0.x) release, and refuses them with a message saying so. v0.7.0 is the last release that converts them, so if you used a beta, install v0.7.0, then run it once before upgrading:

```sh
pipx install --force youpdated==0.7.0   # or however you installed Youpdated
youpdated migrate --test                # list what would change
youpdated migrate                       # change it
```

With no `-c` specified, every config in the app folder is migrated with its own history: the default and each named config. A config kept elsewhere, like a project's `youpdated.yaml`, is migrated with `-c PATH`. An encrypted one asks for its passphrase, or reads it from `$YOUPDATED_PASSPHRASE_<NAME>` or `$YOUPDATED_PASSPHRASE`. Comments and layout are kept. What it changes:

- the default `config.yaml` and `state.sqlite3` from before named configs move into `configs/` and `history/`
- `privacy`, `notify`, `expiry`, `track_latest`, and `editor` at the top level move under `settings:`
- `github:` entries are listed under `git:`, where they read the same, and so is `github` in `ignore:` and `versions:`
- `about: version: 1` marks the config as the v1 format
- the history is upgraded, and marked as the v1 format
- files encrypted by a release before v0.7.0 are encrypted again under a key of their own

The Mac and Windows apps 0.11 migrate their config and history on their own the first time they open them, so opening app 0.11 once before updating the app to 1.0 does the same. If history from v0.3.1 or earlier is migrated, run one `check` with v0.7.0 as well, so its GitHub releases are recorded by tag; `migrate` says when. A remembered passphrase from app 0.10 or earlier is replaced by the key when app 0.11 unlocks with it; app 1.0 asks for the passphrase instead.
