<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/Void1-1/youpdated/main/.github/assets/logo-dark.png">
    <img src="https://raw.githubusercontent.com/Void1-1/youpdated/main/.github/assets/logo-light.png" alt="Youpdated" width="340">
  </picture>
</p>

<p align="center">
  Youpdated keeps track of the games, apps, and packages you follow, and lets you know about updates or changes.
</p>

<p align="center">
  <a href="https://pypi.org/project/youpdated/"><img src="https://img.shields.io/pypi/v/youpdated?color=006C7D&label=PyPI" alt="PyPI version"></a>
  <a href="https://pypi.org/project/youpdated/"><img src="https://img.shields.io/pypi/pyversions/youpdated?color=006C7D&label=Python" alt="Supported Python versions"></a>
  <a href="https://github.com/Void1-1/youpdated/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/Void1-1/youpdated/tests.yml?branch=main&label=Tests" alt="Test status"></a>
  <a href="https://github.com/Void1-1/youpdated/blob/main/LICENSE"><img src="https://img.shields.io/github/license/Void1-1/youpdated?color=006C7D&label=License" alt="MIT license"></a>
</p>

<p align="center">
  <a href="https://void1-1.github.io/youpdated/add/#url=https%3A%2F%2Fgithub.com%2FVoid1-1%2Fyoupdated"><img src="https://raw.githubusercontent.com/Void1-1/youpdated/main/docs/assets/badges/add-to-youpdated.svg" alt="Add to Youpdated" height="28"></a>
  <a href="https://pypi.org/project/youpdated/"><img src="https://raw.githubusercontent.com/Void1-1/youpdated/main/.github/assets/pypi.svg" alt="View on PyPI" height="28"></a>
</p>

<p align="center">
  <a href="#get-started">Get started</a> ·
  <a href="#sources">Sources</a> ·
  <a href="https://void1-1.github.io/youpdated/macos-app/">Youpdated MacOS App</a> ·
  <a href="https://void1-1.github.io/youpdated/windows-app/">Youpdated Windows App</a> ·
  <a href="https://void1-1.github.io/youpdated/changelog/">Changelog</a> ·
  <a href="https://void1-1.github.io/youpdated/">Docs</a>
</p>

<!-- The docs site's home page shows from here to the end marker. -->
<!-- --8<-- [start:site] -->
```text
╭─ steam ──────────────────────────────────────────────────────────╮
│ Team Fortress 2  (440)                                           │
│   • CLTF2 Halloween Cup   7d ago                                 │
│     https://store.steampowered.com/news/app/440/view/6728766547… │
╰──────────────────────────────────────────────────────────────────╯
╭─ git ────────────────────────────────────────────────────────────╮
│ github.com/python/cpython                                        │
│   • v3.14.7   5d ago                                             │
│     https://github.com/python/cpython/releases/tag/v3.14.7       │
╰──────────────────────────────────────────────────────────────────╯
```

## Sources

| Source | What it watches |
| --- | --- |
| `git` | Releases, tags, and commits on GitHub, GitLab, Codeberg, or any Forgejo/Gitea server |
| `npm` | New versions of a JavaScript package |
| `homebrew` | New versions of a Homebrew formula or cask |
| `pypi` | New releases of a Python package, and if it's archived or deprecated |
| `crates` | New releases of a Rust crate on crates.io |
| `go` | New versions of a Go module |
| `rubygems` | New releases of a Ruby gem |
| `packagist` | New releases of a PHP package on Packagist |
| `nuget` | New releases of a NuGet (.NET) package |
| `maven` | New versions of a Maven artifact, on Maven Central or another repository |
| `sparkle` | New releases of a Mac app, from its Sparkle appcast used to check updates |
| `appstore` | New versions of an Apple App Store app |
| `flathub` | New releases of a Linux app on Flathub |
| `fdroid` | New versions of an Android app on F-Droid |
| `winget` | New versions of a Windows Package Manager package |
| `steam` | Patch notes, news, and new builds for a game |
| `itch` | Devlog posts and new builds of an itch.io game |
| `gog` | New builds of a GOG game |
| `modrinth` | New versions of a Minecraft mod, plugin, or pack on Modrinth |
| `youtube` | New videos on a channel or playlist |
| `browser` | New Chrome, Brave, Firefox, and Edge releases |
| `feed` | Anything else with an RSS or Atom feed |
| `json` | A version in a JSON or YAML file |
| `webpage` | The version a download page shows, for anything with no feed |

## Get started

Want an app version? Get [Youpdated for Mac](https://void1-1.github.io/youpdated/macos-app/) or [Youpdated for Windows](https://void1-1.github.io/youpdated/windows-app/).

> Used a beta (0.x)? Run `youpdated migrate` with v0.7.0 before upgrading. See [Upgrading to v1](https://void1-1.github.io/youpdated/configuration/#upgrading-to-v1).

### 1. Install

Works on macOS, Linux, and Windows. Needs **Python 3.11 or newer** (`python3 --version` to check). Then:

```sh
pipx install youpdated
```

[pipx](https://pipx.pypa.io) installs command-line tools so they don't interfere with anything else.
`pip install youpdated` works too.

Check it worked with:

```sh
youpdated --version
```

### 2. Create your config

```sh
youpdated init
```

This creates a short starter config, with the default settings and nothing watched yet, and **prints where it was placed**.

### 3. Add sources to watch

Name the source, then what to watch, in any form from [Where to find identifiers](#where-to-find-identifiers):

```sh
youpdated add git neovim/neovim
youpdated add npm react
youpdated add youtube @NASA
```

A link or handle that can only work with one source doesn't need to be named: `youpdated add https://github.com/neovim/neovim`. An address ending `.json`, `.yml`, or `.yaml` goes under `json`. Any other web address can be fetched first, once confirmed: a page that links a feed offers it, and a YouTube video adds its channel. See [usage](docs/usage.md#command-reference).

To watch all dependencies of a project, import its `package.json`, `composer.json`, `requirements.txt`, `pyproject.toml`, `go.mod`, `Cargo.toml`, `Gemfile`, or `Brewfile`: `youpdated import package.json`. A feed reader's OPML export works too, and so does a `winget export` JSON file.

The starter config comes with examples; `youpdated rm` to remove any you don't want.

Or run `youpdated edit` to open the file and list them under each source yourself:

```yaml
sources:
  git:
    - python/cpython
  steam:
    - 440
  youtube:
    - "@NASA"
```

### 4. Run it

```sh
youpdated check
```

**The first run will not display updates.** That's intended: it records everything that already exists, so later runs show only what's new. To see everything now, run `youpdated check --all`.

## Where to find identifiers

| Source you want watched | Example of what to put in config | How to find it |
| --- | --- | --- |
| A GitHub repo | `python/cpython` | The `owner/repo` part of the repo URL. A full `https://github.com/owner/repo` URL also works. |
| A GitLab, Codeberg, or Forgejo/Gitea repo | `https://gitlab.com/gitlab-org/cli` | The repo's URL as it appears in the address bar. |
| An npm package | `express`, `"@types/node"` | The package name on npmjs.com. **Quote names starting with `@`.** |
| A Homebrew formula or cask | `wget`, `cask:firefox` | The name after `brew install`. Put `cask:` in front of casks. |
| A PyPI package | `httpx` | The name after `pip install`. |
| A Rust crate | `serde` | The name on crates.io, or after `cargo add`. |
| A Go module | `github.com/spf13/cobra` | The path after `go get`. A `pkg.go.dev` URL also works. |
| A Ruby gem | `rails` | The name after `gem install`. |
| A PHP package | `monolog/monolog` | The `vendor/package` after `composer require`. |
| A NuGet package | `Newtonsoft.Json` | The id after `dotnet add package`. |
| A Maven artifact | `com.google.guava:guava` | `group:artifact`, as in a Gradle dependency. |
| A Mac app with Sparkle | `https://www.iterm2.com/appcasts/final_modern.xml` | The app's appcast URL: `defaults read /Applications/<App>.app/Contents/Info SUFeedURL`. |
| An App Store app | `284882215` | The number after `id` in its `apps.apple.com` URL. The URL also works. |
| A Flathub app | `org.mozilla.firefox` | The app id at the end of its `flathub.org/apps/` URL, or after `flatpak install`. |
| An F-Droid app | `org.fdroid.fdroid` | The package name at the end of its `f-droid.org/packages/` URL. |
| A winget package | `Mozilla.Firefox` | The id `winget search` shows. |
| A Steam game | `440` | The number in the store URL: `store.steampowered.com/app/`**`440`**`/Team_Fortress_2/`. The full store URL also works. |
| An itch.io game | `https://user.itch.io/game-name` | The game's page URL, exactly as it appears in the address bar. |
| A GOG game | `1207658924` | The game's product id. `youpdated add` with its store page URL looks the id up. |
| A Modrinth project | `sodium` | The name at the end of its `modrinth.com/mod/` URL. The URL also works. |
| A YouTube channel | `"@NASA"` | The `@handle` from the channel URL. **Keep the quotes with `@` characters** |
| A YouTube playlist | `https://www.youtube.com/playlist?list=PLxxxx` | The playlist's URL, as it appears in the address bar. `playlist: PLxxxx`, with just the `list=` section, also works. |
| A browser | `chrome`, `brave`, `firefox`, `edge` | Just the name. |
| Anything else | `https://example.com/feed.xml` | Any RSS or Atom feed URL. Many sites publish one at `/feed.xml`, `/releases.atom`, or `/blog/rss`. |
| A JSON or YAML file | `https://example.com/app/latest.json` | The URL of a file or API answer with the version. See [JSON documents](docs/configuration.md#json-documents). |
| Anything without a feed | `https://www.videolan.org/vlc/` | The download page's URL. The version is read off the page. See [Web pages](docs/configuration.md#web-pages). |

## Basic commands

```sh
youpdated check              # what's new since the last run
youpdated check --all        # everything, not just what's new
youpdated check --since 7d   # only things from the last week
youpdated check -s steam     # only one source
youpdated check --test -v    # check your config without fetching anything
youpdated list               # everything you watch and its latest version
youpdated add npm react      # start watching something
youpdated remove npm react   # stop watching it
youpdated import Brewfile    # watch everything a dependency file lists
youpdated export opml        # what you watch as OPML, brewfile, requirements.txt, package.json
youpdated scan --test        # what's installed here that could be watched (needs youpdated[scanning])
youpdated edit               # open the config in your default editor
youpdated uninstall          # remove Youpdated and its files
```

## Privacy

- **No accounts or keys.** Every source works without sign in.
- **Everything stays local.** Nothing is sent anywhere except the sites you choose to watch.
- **Optional extras:** route everything through Tor or another proxy, and encrypt your config with a passphrase.

<!-- --8<-- [end:site] -->

## Learn more

Everything is also on the [docs site](https://void1-1.github.io/youpdated/).

- [Youpdated for Mac](https://void1-1.github.io/youpdated/macos-app/): the menu bar app
- [Youpdated for Windows](https://void1-1.github.io/youpdated/windows-app/): the notification area app
- [Configuration](https://void1-1.github.io/youpdated/configuration/): all options, ignoring update types, and how long history is kept
- [Usage](https://void1-1.github.io/youpdated/usage/): all commands, JSON and RSS output, and running on a schedule
- [Notifications](https://void1-1.github.io/youpdated/notifications/): get updates on your phone, Discord, Slack, or to a script
- [Privacy](https://void1-1.github.io/youpdated/privacy/): proxies, Tor, and details on what information is sent where
- [Encryption at rest](https://void1-1.github.io/youpdated/encryption/): lock your config and history behind a passphrase
- [Troubleshooting](https://void1-1.github.io/youpdated/troubleshooting/): common issues, and more about uninstalling
- [Compared to other tools](https://void1-1.github.io/youpdated/comparison/): nvchecker, newreleases.io, changedetection.io, and others
- [Library](https://void1-1.github.io/youpdated/library/): use Youpdated from Python as a dependency tracker or to check for your own program's releases
- ["Add to Youpdated" buttons](https://void1-1.github.io/youpdated/add-buttons/): let people follow your project in one click, from your site or README
- [Contributing](https://void1-1.github.io/youpdated/contributing/): installing from source, running the tests, and [adding a source](https://void1-1.github.io/youpdated/adding-sources/)
- [Bellpull](https://github.com/Void1-1/bellpull): The tool used to manage GitHub Issues and Pull Requests for this project
