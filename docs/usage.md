# Usage

- [The first run](#the-first-run)
- [Command reference](#command-reference)
- [Machine-readable output](#machine-readable-output)
- [Running it on schedule](#running-it-on-schedule)

## The first run

**The first run reports nothing.** It records a baseline of what exists, so that later runs show changes, not every item published:

```text
╭──────────── first run ─────────────╮
│ Baseline recorded for 15 target(s),│
│ 142 existing item(s).              │
│ Future runs report only what's new.│
╰────────────────────────────────────╯
```

To see the current state immediately, add `--all`:

```sh
youpdated check --all
```

Afterward, `youpdated check` prints only what changed since the last run.

Same for a target added later. Its first check records a baseline for that target, and the rest of the run reports as usual:

```text
Baseline recorded for 1 new target(s): npm:react. Their existing items were not reported.
```

## Command reference

```sh
youpdated check                        # what's new since last run (the default command)
youpdated check --all                  # everything currently published, ignoring history
youpdated check --since 7d             # only items from the last week (30m, 12h, 7d, 2w, 1y)
youpdated check -s git -s npm          # limit to some sources
youpdated check --json                 # machine-readable output
youpdated check --rss ~/feeds/you.xml  # aggregated Atom feed for a reader
youpdated check --test -v              # show what it would request, and any config problems
youpdated check --no-save              # report without recording anything as seen
youpdated check --fast                 # shorter gaps between requests, less private (docs/privacy.md)
youpdated check --slow                 # one request at a time, longer waits, for bad connections or strict rate limits
youpdated check --fail-on-error        # exit 2 if any source or notification failed
youpdated check --notify-cmd 'notify-send {title} {url}'  # run a command per new update
youpdated check --no-notify            # skip notifications this run
youpdated check --all --notify         # notify even with --all or --no-save
youpdated check -v                     # show each request, its status, and item summaries
youpdated check --state ./test.db      # use a throwaway history file
youpdated check -c work                # use the named config `work`, with its own history
youpdated check --all-configs          # the default config, then every named config
youpdated sources                      # list available sources
youpdated list                         # what you watch and its latest known version, without fetching
youpdated list neovim                  # only targets with names containing this string
youpdated list -s git --sort name      # one source, by name
youpdated list --sort newest           # most recent release first, across sources
youpdated list --json                  # machine-readable output
youpdated add git neovim/neovim        # start watching something (several at once is fine)
youpdated add https://pypi.org/project/rich/ # the source can be left out when the link includes the information
youpdated add --test steam 440         # show the change to the config without writing it
youpdated add https://neovim.io        # a web page can be fetched first, if you say so: its version, or the feed it links
youpdated add -y https://youtu.be/dQw4w9WgXcQ # a video adds its channel; -y fetches without asking
youpdated remove git neovim/neovim     # stop watching it; any form works, like the full URL
youpdated rm --wipe 440                # and delete its history
youpdated installed pypi django 5.1.4  # the version you have: only later releases are reported
youpdated installed pypi django --clear # forget it
youpdated add pypi django --installed 5.1.4 # watch something, starting from the version you have
youpdated import package.json Brewfile Gemfile # watch everything listed in dependency files
youpdated import packages.json              # a `winget export` file
youpdated import --test requirements.txt # show what it would add without writing
youpdated import --format requirements.txt <(pip freeze) # a pipe works too
youpdated import subscriptions.opml    # the feeds a feed reader exported
youpdated export opml > youpdated.opml # what you watch that has a feed, for a feed reader
youpdated export brewfile > Brewfile   # the Homebrew formulae and casks you watch
youpdated scan --test                  # what's installed here that could be watched (needs youpdated[scanning])
youpdated scan --only steam            # watch every installed Steam game
youpdated scan                         # again later: keeps installed versions current
youpdated edit                         # open the config in the default editor
youpdated init --force                 # rewrite the starter config
youpdated init --encrypt               # starter config written encrypted from the start
youpdated init work                    # a new named config
youpdated configs                      # list configs, with what each watches
youpdated configs set-default work     # use this config without -c, and in the desktop apps
youpdated configs rename work office   # rename a config and its history
youpdated configs merge office         # add what it follows, and its history, to the default config
youpdated configs merge office --into other # merge into another named config
youpdated configs rm work              # delete a named config and its history
youpdated encrypt                      # lock the config and history behind a passphrase
youpdated decrypt                      # convert them back to plain files
youpdated extras                       # the optional packages, what each adds, and which you have
youpdated extras install encryption    # add one, with the command for how Youpdated was installed
youpdated uninstall --test             # list all tool files and the package
```

Running `youpdated` without arguments assumes `youpdated check`.

Every command that reads the config takes `-c NAME` for a [named config](configuration.md#multiple-configs), or `-c PATH` for a file. `$YOUPDATED_CONFIG` does the same when `-c` isn't given.

A check records what it found only once its report is out, so if the report or the `--rss` file can't be written, the same updates are reported again next time. `--since` narrows the report: a new item older than the window is left unrecorded, and a check without `--since` still reports. `--test` sends nothing, and lists the config's problems, such as an entry no source can read, in the `problems` panel, which counts for `--fail-on-error`. One run at a time uses a history file; another waits up to a minute for it, then exits `1`.

`list` shows all watched targets by source and with some check info (latest version, stale-ness). Nothing is fetched externally, and it doesn't wait for a running check to finish. An item without a version shows it's title. A target with a `versions: {bump: ...}` rule shows the highest release. A target with an [installed version](configuration.md#installed-versions) shows `5.1.4 → 5.2.0` when a later release is out. `--json` gives `installed` and `update_available`, and `versioned` and `noun` (`false` and `video` for a YouTube channel, unless it reads versions with `versions: {from:}`). A target is flagged `⚠ failing` when its last check failed and it hasn't fetched cleanly for 12 hours. A skipped target is never flagged.

`installed` sets an entry's [installed version](configuration.md#installed-versions): the version you have, so only later releases are reported. The entry is named the way `add` takes it, with the version last: `youpdated installed git neovim/neovim v0.11.2`. `--clear` takes it out, and `--test` shows the change. It says when an earlier check already saw a later release. `add --installed VERSION` sets it for the one entry it adds, or for one already watched. With an installed version, a new entry's first check reports the releases after it instead of recording them silently.

`add` and `rm` (or `remove`) edit the config in place and keep comments and layout. `rm` removes entries watching what you name, including options and comments.

The source can be left out when an entry can only mean one: a GitHub, GitLab, or Codeberg repo, `owner/repo`, a feed URL, a Steam app id or store page, an itch.io page, a YouTube `@handle`, channel, or playlist URL, a browser name, `cask:name`, a scoped `@scope/name` npm package, an address ending `.json`, `.yml`, or `.yaml`, or a package page on npmjs.com, pypi.org, or formulae.brew.sh. Package pages are written as the package name, and a SteamDB page (`steamdb.info/app/413150`) as its Steam app id. Any other `http(s)://` address is a `webpage`. Entries without a source can mix sources: `youpdated add https://github.com/neovim/neovim @types/react`.

A single word or number (`440`, `firefox`, `express`) has `add` confirm the source it was detected as before adding it: `440 source detected: steam`, then `Add it? [Y/n]`. When more than one source could apply (`express` as an npm, PyPI, or Homebrew package), they're listed to pick from. `-y` and `--no-check` take the only source detected without asking, as does running without a terminal; a word several sources could read is refused, naming them.

Some addresses are better added after a fetch (ones needing to find the source through the page), so `add` asks before fetching them (through the proxy, if one is set), then shows what it found with the newest item:

- **A web page** (any address no other source claims). A page that links a feed (a blog, a Mastodon profile, or a Bluesky profile) offers that feed. If the page also names a version, both are listed to pick from. Saying no to the fetch adds the page as given!
- **A YouTube video**, `youtu.be`, Shorts, or live link adds the channel that posted it, by its `@handle`. Its page has to be fetched.

`-y` (`--yes`) fetches without asking and takes the best match, and `--no-check` adds a page as given without asking. Without a terminal, nothing is fetched unless `-y` is given. Bluesky feeds are added by the account's DID, so they keep working after a handle change.

A few addresses are refused with alternatives: an account or organization page on GitHub, GitLab, or Codeberg (name one of its repos), and Reddit, which refuses automated readers. `youpdated add feed https://www.reddit.com/r/NAME/.rss` still tries it.

A removed target's history is forgotten after [`expiry`](configuration.md#how-long-history-is-kept). `rm --wipe` forgets it immediately: seen items, baseline, highest version, names cached for it, cached addresses it fetched, and its items and priority in the desktop app. An address another target still fetches keeps its cache.

If the config is written in a way these can't edit safely, they refuse and say to add or remove by hand.

`edit` opens the config in the [`settings.editor`](configuration.md#where-is-the-config) if set, then `$VISUAL`, then `$EDITOR`, then your device default text editor, and saves it once closed. Over SSH or without a desktop, the fallback is `nano` or `vi`. An editor that opens a window and returns immediately, like the defaults or `code`, is waited for: save, then press Enter in the cli. It edits a copy, so nothing is saved if the editor exits with an error. Before saving, common issues an editor or a paste can make are fixed and listed: smart quotes around a value (`“@NASA”`), a value starting with `@` or a backtick that needs quotes, and no-break or invisible spaces. The copy is checked with `check --test`: if it doesn't load or has an entry no source can read, it asks to edit again (keeping changes), save anyway, or discard. For an encrypted config, see [Encryption](encryption.md).

`import` reads a `package.json`, `composer.json`, `requirements.txt`, `pyproject.toml`, `go.mod`, `Cargo.toml`, `Gemfile`, or `Brewfile` and adds what it lists, feeds in a feed reader's OPML export, or packages from a `winget export` JSON file. A file is recognized by its name (`requirements-dev.txt`, `requirements/base.txt`, `~/.Brewfile`, `gems.rb`, and any `.opml` count) or by its winget export `$schema`; `--format` reads one named otherwise.

- **package.json**: `dependencies`, `devDependencies`, `optionalDependencies`, and `peerDependencies`, under `npm`. An alias (`npm:lodash@^4`) watches the package it installs.
- **composer.json**: `require` and `require-dev`, under `packagist`. Platform packages (`php` and its variants, `ext-*`, `lib-*`, `composer`, `composer-plugin-api`, `composer-runtime-api`, `hhvm`) are skipped, since PHP or Composer provides them.
- **requirements.txt**: each requirement, under `pypi`, following `-r` includes. Versions, extras, and markers are dropped. A file that installs from another index (`--index-url`, `--no-index`) is skipped, since PyPI's package of the same name may be a different one; `--extra-index-url` is shown as a warning.
- **pyproject.toml**: `[project]` `dependencies` and `optional-dependencies` extras, and every `[dependency-groups]` group, under `pypi`. A dependency uv gets elsewhere through `[tool.uv.sources]` (git, URL, path, workspace, or a non-PyPI index) is skipped. Any other uv index is shown as a warning. Dependencies the build backend fills in (`dynamic`) and Poetry's `[tool.poetry]` tables aren't read, with a warning.
- **go.mod**: `require` lines and `require ( ... )` blocks, under `go`. A module a `replace` directive points at a local path is skipped; one replaced by another module is watched as the original, with a warning. `// indirect` requirements are left out with a warning.
- **Brewfile**: `brew` lines as formulae and `cask` lines as casks, under `homebrew`.
- **Gemfile**: `gem` lines, including those inside `group` blocks, under `rubygems`. A gem installed from git, GitHub, a gist, Bitbucket, a path, a custom `git_source`, or a source other than rubygems.org is skipped. `gemspec` and `eval_gemfile` lines aren't read, with a warning.
- **OPML**: every feed, in any folder, under `feed`. A YouTube channel's or playlist's feed goes under `youtube`, which keeps working through the YouTube feed's outages, and a feed another source is built for, like a Steam game's news, goes under that source. A GitHub repo's releases, tags, and commits feeds go under `git`, as one entry watching each kind, and an itch.io devlog under `itch`.
- **winget export**: `PackageIdentifier` values from each source whose `SourceDetails.Name` is `winget`, under `winget`. Packages from other sources (like `msstore`) are skipped. Pick a file with `--format winget`, or let Youpdated detect the `https://aka.ms/winget-packages.schema.2.0.json` schema.

If a dependency is found that no source can watch, it is listed as skipped: a dependency installed from a path, URL, git repo, or editable install; a formula from a third-party tap; `mas` or `vscode` Brewfile lines; a Go module replaced by a local path; a crate from a path, git repo, or another registry; a gem from git, GitHub, a gist, Bitbucket, a path, a custom `git_source`, or another source; Composer platform packages (`php`, `ext-*`, `lib-*`, `composer-*`); packages skipped when `packagist.org` is turned off in `composer.json`; or packages from winget sources other than `winget` (like `msstore`).

`export FORMAT` prints what you watch as one of the files `import` reads, for another tool to use. Redirect it to a file with `youpdated export opml > youpdated.opml`. The format's name can be in any case. Nothing is fetched, and use `-s` to pick sources.

- **OPML**: the feeds each target's source reads, for a feed reader: a `feed` or `sparkle` entry's URL, a Steam game's news, an itch.io game's devlog, a YouTube channel's or playlist's feed (one per kind with `include:`), and a GitHub repo's releases, tags, or commits feeds. Registries, browsers, web pages, and other forges have no feed a reader can follow, and are listed as left out. A YouTube `@handle` is exported only after a `check` has found its channel.
- **Brewfile**: `homebrew` formulae as `brew` lines, then casks as `cask` lines, for `brew bundle`.
- **requirements.txt**: `pypi` packages, one name per line, by their normalized names.
- **package.json**: `npm` packages under `dependencies`, each as `*`, or its `tag:` if it has one.

Only names and feeds are written, not versions or an entry's rules. `import` reads an export back as the same targets, except that a YouTube channel in OPML comes back by its id and an `include:` channel as its playlists.

**The export isn't encrypted**, even when your config is, and lists what you follow.

`scan` finds existing installed sources and adds them, the way `import` adds a file's dependencies. It needs the optional youpdated-scanning package: `youpdated extras install scanning` adds it, or `pipx install 'youpdated[scanning]'` for a new install. Each scanner runs only where it applies, and `--only` (repeatable) picks some:

- **steam**: games in every Steam library, from their app manifests. On macOS, a library on another drive (`/Volumes/...`) or in Desktop, Documents, Downloads, or iCloud Drive is passed over with a warning, because macOS asks before the terminal can read those. `scan --only steam` reads it, after macOS asks you.
- **modrinth**: Minecraft modpacks and mods from the Modrinth App, under `modrinth`. An instance installed from a modpack adds the pack, not the mods within. Each mod, resource pack, or shader you added from Modrinth to an instance is added with that instance's Minecraft version as `game_versions:`, and a mod with its loader as `loaders:`, so only versions that fit the instance are reported: `{project: create, loaders: neoforge, game_versions: 1.21.1}`.
- **homebrew**: formulae and casks you installed. A cask's app isn't also added as its Sparkle feed.
- **winget** (Windows): programs and Store apps winget can identify, under their winget id. Runtimes apps install on their own (VC++ Redistributable, the Windows App SDK) are left out. A program whose installer writes a version unlike winget's (Python 3.14.10 writes `3.14.10150.0`) is added without one.
- **flatpak** (Linux): apps installed from Flathub, under `flathub`.
- **pipx** and **uv**: Python apps installed with `pipx install` or `uv tool install`, under `pypi`. Ones installed from git, a URL, a path, or another index are left out, and so is Youpdated itself.
- **npm**: packages installed with `npm install -g`, under `npm`, except npm and corepack, which come with Node.js, and packages `npm link`ed.
- **cargo**: programs installed from crates.io with `cargo install`, under `crates`.
- **go**: programs installed with `go install module@version`, under `go`, read from each program's build info. Ones built from a checkout (`(devel)`) are left out.
- **dotnet**: .NET tools installed with `dotnet tool install -g`, under `nuget`. Needs the .NET 8 SDK or later.
- **browsers** (macOS, Linux): Chrome, Brave, Firefox, and Edge, under `browser`, in each channel installed: stable as the browser's name (`chrome`), and Beta, Dev, Canary, Nightly, ESR, and Firefox Developer Edition with their `channel:` (`{browser: chrome, channel: beta}`). A Firefox Beta or Developer Edition is added without its version, since the app doesn't say which beta it is. On Windows, winget finds them.
- **apps** (macOS): apps in `/Applications` and `~/Applications` from the App Store, under `appstore`, or with a Sparkle feed, under `sparkle`. An App Store app is added by its bundle id, unless the config already lists it by number. A feed an app saved to its own settings is passed over with a warning when it has a query string or a user name, which can be a license or install id, and a plain `http://` feed is added with a warning. Apps in `/Applications/Setapp` are passed over with a warning: Setapp updates them itself, and their feeds are likely for the developers' own builds. iPhone and iPad apps installed from the App Store on an Apple silicon Mac are added under `appstore` too, from the store's details that come with them, and looked up in your account's country's store (`gb/com.example.app`).
- **electron**: Electron apps that update from GitHub releases (their `app-update.yml` says `provider: github`), under `git`. An app winget or Homebrew installed is left to them, and Setapp's are passed over.

Each find's installed version is written as its entry's [`installed:`](configuration.md#installed-versions), so the first check reports what's out since. Scanning again updates it on entries that already have one, and leaves alone those that don't. A version that's numbered differently from the source's releases isn't written.

Scanning is local: it reads files, the registry, and the Modrinth App's database, and runs `brew`, `flatpak`, `pipx`, `uv`, `npm`, `dotnet`, and `mdls` (Spotlight's index), which only read what's installed. Each is run from the drive's root folder, so a project's settings don't apply, and with its own update checks, telemetry, and downloads turned off. cargo's and Go's programs are read from their files, without running `cargo` or `go`. Nothing is fetched.

### Optional packages

Encryption, the OS keystore, and scanning each need an additional package for the default install. `youpdated extras` lists the options, what each adds, and which are installed. `youpdated extras install NAME` (one or more of `encryption`, `keyring`, `scanning`) shows the command that adds what's missing, asks, and runs it:

- **pipx**: `pipx inject youpdated ...`, which `pipx upgrade` and `pipx reinstall` keep.
- **pip** or **uv pip**: installs into the Python Youpdated runs on.
- **uv tool**: shown, but not run. uv adds to a tool by reinstalling it, and that drops extras and `--with` packages it was installed with that aren't specified again. The command shown names every extra you have; add any `--with` yourself.

Only the missing packages are installed, never Youpdated itself, so its version doesn't change. The installer downloads them itself, so Youpdated's [proxy](privacy.md#the-settingsprivacy-block) settings don't apply; it uses its own, like `$HTTPS_PROXY`. `--test` shows the command without running it, and `-y` runs it without asking.

## Machine-readable output

`--json` writes **only** JSON to stdout; progress and errors go to stderr, so this is safe:

```sh
youpdated check --json | jq '.updates[] | select(.target | startswith("github.com/")) | .title'
```

Items that aren't released yet (see [Upcoming items](configuration.md#upcoming-items)) are never in `updates`. With `settings.notify_upcoming`, the ones found for the first time are in `upcoming`, and counted in `counts.upcoming`; without it, both are empty.

Exit codes: `0` success, `1` config, encryption, history file, or proxy error, `2` with `--fail-on-error` when a source or notification failed, `130` on interrupt. `uninstall` exits `1` when it leaves a file in place. The JSON has a `warnings` list for config that does nothing, such as an `ignore:` or `versions:` key on a nonexisting source.

`list --json` writes `{"targets": [...], "last_run": ..., "last_run_by": "cli" | "app" | null, "last_run_client": ...}`. `last_run_client` is the name the app or other engine client gave when `last_run_by` is `app`, such as `Youpdated`, and otherwise `null`. Each target has the fields of the app's [`targets.list`](../apps/contract/v1/README.md), with `last_error` from the last check that tried it, if the app or the CLI ran it. It also has `stale` and `highest`: the item behind a `bump:` target's highest release, `{version, title, published}`, or `null`.

```sh
youpdated list --json | jq -r '.targets[] | select(.stale) | .display'
```

### `youpdated api`

The desktop apps use Youpdated through `youpdated api serve`, which reads JSON requests on stdin and answers on stdout. The messages are in [`apps/contract/v1`](../apps/contract/v1/README.md). Any other op runs once and prints its reply, for scripts:

```sh
youpdated api status --json
youpdated api inbox.list --json --params '{"unread": true}'
```

Exits `0` when `ok`, `1` otherwise. An encrypted setup asks for the passphrase, or reads `$YOUPDATED_PASSPHRASE`. `--config` and `--state` pick other files by path. Without them, it uses the [default config](configuration.md#the-default-config). `-c NAME` and `$YOUPDATED_CONFIG` don't apply to `api`.

A scheduled CLI check and the app shouldn't both check: whichever runs first records items as seen, so anything a cron job finds never reaches the app's inbox.

## Running it on schedule

Once a day is plenty, most of these sources change slowly, and conditional requests make repeat runs cheap. Use absolute paths, since cron and launchd don't inherit your shell's `PATH`; `which youpdated` prints yours.

To hear about what a scheduled run found without reading its log, set up [notifications](notifications.md).

**cron** (`crontab -e`) run at 9am and append to a log:

```cron
0 9 * * * /home/you/.local/bin/youpdated check >> ~/youpdated.log 2>&1
```

**Keep an RSS feed fresh** for a reader to poll. Note that `--rss` writes that run's items, so a plain `check --rss` will leave an almost empty file. For a feed that always holds a rolling window, ask for it. `--no-save` keeps this from interfering with your daily incremental run:

```cron
0 * * * * /home/you/.local/bin/youpdated check --all --since 30d --no-save --rss ~/feeds/youpdated.xml
```

**macOS launchd**: save as `~/Library/LaunchAgents/com.youpdated.check.plist`, then `launchctl load ~/Library/LaunchAgents/com.youpdated.check.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
  <key>Label</key><string>com.youpdated.check</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/you/.local/bin/youpdated</string>
    <string>check</string>
    <string>--rss</string>
    <string>/Users/you/feeds/youpdated.xml</string>
  </array>
  <key>StartCalendarInterval</key><dict><key>Hour</key><integer>9</integer></dict>
  <key>StandardOutPath</key><string>/tmp/youpdated.log</string>
  <key>StandardErrorPath</key><string>/tmp/youpdated.err</string>
</dict></plist>
```

If your config is encrypted, an unattended run needs the passphrase in the environment: see [Encryption at rest](encryption.md#unattended-runs).

### On GitHub Actions

A scheduled workflow can do the checking with no machine of your own, using [notifications](notifications.md) to tell you what it found. **Use a private repository.** The run's log lists what you watch and what's new, and in a public repository anyone can read it.

1. Create a private repository, and add the config as an Actions secret named `YOUPDATED_YAML` (**Settings → Secrets and variables → Actions**). Paste the whole file, `notify:` webhooks included.
2. Save this as `.github/workflows/youpdated.yml`:

```yaml
name: youpdated

on:
  schedule:
    - cron: "17 9 * * *"    # 9:17 UTC daily, GitHub often delays runs on exact hours
  workflow_dispatch:        # a Run workflow button, for testing

concurrency: youpdated      # one run at a time

permissions:
  contents: read

jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - name: Install
        run: pipx install youpdated

      - name: Restore history
        uses: actions/cache/restore@v6
        with:
          path: state.sqlite3
          key: youpdated-state-${{ github.run_id }}
          restore-keys: youpdated-state-

      - name: Check
        run: |
          printf '%s\n' "$YOUPDATED_YAML" > youpdated.yaml
          youpdated check -c youpdated.yaml --state state.sqlite3
        env:
          YOUPDATED_YAML: ${{ secrets.YOUPDATED_YAML }}
          GITHUB_TOKEN: ${{ github.token }}   # raises GitHub's rate limit for git and winget

      - name: Save history
        if: always()
        uses: actions/cache/save@v6
        with:
          path: state.sqlite3
          key: youpdated-state-${{ github.run_id }}
```

The first run records a baseline, like anywhere else: run it once from the **Actions** tab, and the scheduled runs after it will report what's new. `GITHUB_TOKEN` is the workflow's own short-lived token, and only goes to `api.github.com`. Add `--fail-on-error` to `check` to have GitHub email you when a source fails.

Some things to know:

- **The history is kept in the Actions cache.** Each run saves a new copy and restores the latest one. GitHub will drop a cache that goes unused for 7 days, so an action scheduled for runs weekly, or longer, starts from a fresh baseline each time, and misses what came out in between checks. The cache is not encrypted unless your setup is.
- **An encrypted config** can be committed to the repository instead, since it's unreadable without the key. Export a [keyfile](encryption.md#keyfiles), add it as a secret named `YOUPDATED_KEY`, add `- uses: actions/checkout@v7` as the first step, and replace the `Check` step's `run:` and `env:` with the following. The history is then encrypted too, in the cache.

  ```yaml
          run: |
            install -m 600 /dev/null "$RUNNER_TEMP/key"
            printf '%s\n' "$YOUPDATED_KEY" > "$RUNNER_TEMP/key"
            YOUPDATED_KEYFILE="$RUNNER_TEMP/key" youpdated check -c config.yaml --state state.sqlite3
          env:
            YOUPDATED_KEY: ${{ secrets.YOUPDATED_KEY }}
            GITHUB_TOKEN: ${{ github.token }}
  ```

- **Schedules can stop.** In a public repository, GitHub turns scheduled workflows off after 60 days without a commit, and they have to be turned back on in the Actions tab. Scheduled runs can also start late, or be skipped when GitHub is busy.
