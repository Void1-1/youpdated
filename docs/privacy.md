# Privacy

- **No credentials.** Every source works without authentication. `GITHUB_TOKEN`, `GITLAB_TOKEN`, `YOUTUBE_API_KEY` and any `token_env:` are read from the environment if set (only for raising rate limits), are never written to config, and are only sent to the host they belong to. They go in request headers, never the URL, so `-v`, `--test`, and error messages don't show them, and [notification](notifications.md) commands don't inherit `GITHUB_TOKEN`, `GITLAB_TOKEN`, `YOUTUBE_API_KEY`, or any passphrase variable. A `token_env:` variable of your own is passed through.
- **Local only.** Config and history live in your platform's config/data directories. Nothing is sent anywhere except the sources you list, and the [notification](notifications.md) endpoints if configured. They can be [encrypted at rest](encryption.md).
- **HTTP path.** Every request goes through [youpdated/http.py](../youpdated/http.py). `settings.privacy.proxy` covers all traffic. To check:

  ```sh
  youpdated check --all --no-save    # with settings.privacy.proxy: socks5://127.0.0.1:9
  ```

- **If the proxy fails, nothing is sent.** There is no direct fallback: if `settings.privacy.proxy` is set and the proxy is unreachable, requests error. Youpdated also checks the proxy is up *before* the run starts and refuses with exit `1` if it isn't. `--test` reports the proxy as unreachable instead of aborting, since it doesn't send anything anyway.
- **Hostnames are resolved by the proxy.** SOCKS5 CONNECT sends the domain name to the proxy (`ATYP 3`), so your local resolver never sees which sites you watch. A proxied request with a locally-resolved hostname could leak the list to your DNS.
- **No cookies are kept.** None are stored from a response, none are sent with a later request, the next hop of a redirect, or another source's request running alongside it.
- **Requests are paced** per site with random jitter instead of arriving in a burst, and at most `concurrency` are in flight at once ([fast mode](#fast-mode) allows more, [slow mode](#slow-mode) allows one). A site is a domain with its subdomains, so `github.com` and `api.github.com`, or every `<user>.itch.io` game, share one gap. While one site's gap runs out, others are checked. A host that answers `429` or an error is waited on by every request to it, and one that keeps failing isn't asked again for the rest of the check. Each site is sent one browser user agent per check, as a browser would.
- **Conditional GETs** (ETag / Last-Modified) mean unchanged feeds are re-fetched cheaply, which is both faster and less fingerprintable. `--all` turns them off, since a 304 has no items.

## What each source contacts

| Source | Endpoint |
| --- | --- |
| `git` | GitHub's `.atom` feeds (no auth needed), each other forge's public API |
| `npm` | the public registry |
| `homebrew` | the formulae.brew.sh JSON API |
| `pypi` | PyPI's JSON index, as pip reads it |
| `crates` | the crates.io API |
| `go` | proxy.golang.org, same module proxy `go get` uses |
| `rubygems` | the rubygems.org API |
| `packagist` | repo.packagist.org, as Composer reads it |
| `nuget` | the nuget.org registration API |
| `maven` | the repository's `maven-metadata.xml` (Maven Central by default) |
| `sparkle` | the appcast itself |
| `appstore` | Apple's iTunes lookup API |
| `flathub` | the flathub.org API |
| `fdroid` | the f-droid.org API |
| `winget` | GitHub's API, for the `microsoft/winget-pkgs` repo |
| `gog` | GOG's content-system and product APIs; `add` with a store page fetches that page |
| `modrinth` | the Modrinth API |
| `steam` | the store's news feed; with `watch: [news, builds]`, Steam's server list and one of its servers, logged on anonymously for the check (a WebSocket, through the proxy too): no account, and only the app ids are sent |
| `itch` | `<game>/devlog.rss` + the game page |
| `youtube` | the channel feed; while it's down, an Invidious instance (a third party, which sees the channels asked for), then the Data API with `YOUTUBE_API_KEY` |
| `browser` | each vendor's public version history |
| `feed` | the feed itself |
| `json` | the document itself |
| `webpage` | the page itself |

**The desktop app's Show icons** (off by default) adds requests for a picture for each target: Steam's store details and header image, a git repo owner's avatar (from the forge's API outside GitHub), a YouTube channel's page and picture, an itch game's page and cover, or a feed's image or its site's icon. They go through the same client and `settings.privacy` options as everything else, a few per check, and about once a month per target afterwards. npm, PyPI, Homebrew, browsers, and the other registry, app store, GOG, and Modrinth sources have no icons and get no extra requests. The icons are kept in the history, so they can be encrypted, and turning the setting off deletes them. It can also fetch the GitHub profile picture of each person in the app's About, from github.com, once and then refreshing monthly, even if you follow nothing on GitHub. Turn off **Fetch contributors' profile pictures**, under Show icons, to keep the icons without new fetches for new contributers or refreshes. With multiple configs in the Mac app, it's a switch of its own for the whole app, and goes through the default config's privacy options.

**The desktop app's Show Add to Youpdated buttons** (off by default) send no extra requests. While it's on, a check reads the Add to Youpdated links in new updates' notes as they are fetched, and stores what each would add in the history with the update. The name each Follow button shows comes from the link itself. Turning it off deletes saved entries. Clicking Follow opens the Add preview with its value and the normal add flow applies.

**The desktop apps' own updates** need you to follow Youpdated's GitHub repo, and only happen when asked for. Opening an update's notes or What's New asks GitHub's API for that one release, through the same client and `settings.privacy` options as a check, for its full notes and checksums. **Install and Relaunch** or **Install and Restart** downloads the release's file from GitHub through your proxy too, and checks it against that checksum before installing it. Nothing is downloaded or installed without this confirmation.

**App diagnostic logs** (Settings → Advanced, off by default) writes errors to `%LOCALAPPDATA%\youpdated\app\app.log` on Windows and `~/Library/Logs/Youpdated/app.log` on Mac, and is never sent anywhere. It holds app, engine, and OS versions, if notifications could be shown, and errors, including engine outputs when something fails. That can reveal sources you follow, so read it before sharing. Addresses in it lose any login, query string, or `#` part, where tokens tend to be, and your home folder is written as `~`. It isn't encrypted, even when your config and history are! Turning the setting off stops new writes but keeps the file; **Remove Youpdated from this PC** or **from this Mac** deletes it, and so does `youpdated uninstall` if the CLI is installed.

## The `settings.privacy` block

```yaml
settings:
  privacy:
    # proxy: socks5://127.0.0.1:9050 # Tor's default SOCKS port
    user_agent: rotate               # 'rotate', 'youpdated', or a fixed UA string
    jitter: [0.5, 3.0]               # random gap between hits on one site
    concurrency: 4                   # requests in flight at once; fast mode raises 4 or more to at least 64
    timeout: 20
    # fast_mode: true                # see "Fast mode" below
    # slow_mode: true                # see "Slow mode" below
```

In desktop apps, **Settings → Privacy** can set `proxy` and `fast_mode`. The app edits the config in place.

## User agent

- `rotate` (default) sends each site one of a few current desktop browser strings per check, so requests blend in with ordinary browsing. Forge APIs (GitHub, GitLab, Codeberg) are sent `python-httpx/<version>` instead.
- `youpdated` sends `Youpdated/<version> (+https://github.com/Void1-1/youpdated)`. Sites can see what is asking and rate limit rather than block it. Every request says it comes from Youpdated, so `rotate` is still suggested for privacy.
- Any other string is sent as is, to every site.

**On encrypted setups with a proxy**, `youpdated` identifies your traffic explicitly. Youpdated warns about it on every check and confirms once, when `youpdated edit` saves the change or on the first `youpdated check`. A check that can't ask (no terminal, `--json`, a scheduled run) sends nothing until it's been confirmed. The answer is kept in the history.

The desktop apps ask too. Choosing a proxy in **Settings → Privacy** that leads to this setup asks before it's saved. If the setup still needs confirming, the app pauses checks and digests, opens its window, and shows a bar with a **Confirm** button. Confirming in the CLI or an app counts for both, since they share the history.

## Fast mode

```yaml
settings:
  privacy:
    fast_mode: true
```

or `youpdated check --fast` for one check. Each host is paced on its own instead of each site, though platforms that rate limit their subdomains together still share one. A host can have several requests in flight at once: 4 to start, up to 8 while it answers cleanly, with starts up to 0.04s apart instead of `jitter`, though a few can go out together after a wait. A platform whose subdomains share one gets up to 2 at once. Up to 64 requests are in flight across hosts, or `concurrency` if that's set higher. A `concurrency` under 4, the default, is followed in fast mode. When a host rate limits (429), refuses (403), fails (5xx), or doesn't answer, its window halves and it gets up to half as many requests/second as before, down to one every 2s. Each clean answer then raises that a little, until it's gone.

> **Fast mode trades privacy for speed.** Requests with it look automated. Sites are more likely to rate limit or block the IP, and they're easier to single out from other traffic and link together, even through `settings.privacy.proxy` or Tor. Every check run in fast mode warns about this.

## Slow mode

```yaml
settings:
  privacy:
    slow_mode: true
```

or `youpdated check --slow` for one check. For a slow or unreliable connection, or sites that keep rate limiting you. One request is in flight at a time, and requests to one site are at least 3 to 10s apart. A request waits at least 60s for an answer, and connecting isn't cut off at 8s. A GET that would be retried is tried twice more, with longer waits between tries, and a `Retry-After` of up to 5 minutes is waited out (60s otherwise). A `jitter`, `timeout`, or `concurrency` already slower than those is kept.

Checks take much longer, so each one warns it's in slow mode. It can't be combined with `fast_mode`. `--fast` and `--slow` each override the other in the config for one check. The desktop apps don't show slow mode, but they follow it, and turning on fast mode in an app turns it off.

<!-- site-only
## This website

The site has no analytics, ads, or cookies, and loads nothing from other hosts. Your browser stores your theme choice, which tab you picked in code examples, and whether you closed the banner. None of it is sent anywhere. What's in an "Add to Youpdated" link stays in your browser too, unless you open it in Youpdated.

The site is hosted on GitHub Pages, and [GitHub logs visitors' IP addresses](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages#data-collection) for security. See [GitHub's privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement).
-->
