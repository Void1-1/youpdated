# youpdated-scanning

Finds what's installed on this machine and adds it to your [Youpdated](https://github.com/Void1-1/youpdated) config:

- `steam`: Steam games, from each library's `appmanifest_*.acf`, under `steam`. On macOS a library on another drive or in Desktop, Documents, Downloads, or iCloud Drive makes macOS confirm before allowing the terminal to read it, so it's read only with `--only steam`
- `modrinth`: Minecraft modpacks and mods from the Modrinth App, under `modrinth`. An instance installed from a modpack adds the pack, and each mod, resource pack, or shader you added from Modrinth to an instance is added for that instance's Minecraft version (and a mod for its loader). The app's database also holds your sign-ins: it's opened read-only, and only its instance tables and its cache of Modrinth's projects are read
- `homebrew`: Homebrew formulae you installed and casks, under `homebrew`
- `winget`: Windows programs winget can identify, matched against winget's local index the way winget matches them, under `winget`. A program whose installer writes a version differently than winget gets no installed version
- `flatpak`: Flatpak apps from Flathub, under `flathub`
- `pipx` and `uv`: Python apps from PyPI installed with `pipx install` or `uv tool install`, under `pypi`
- `npm`: packages installed with `npm install -g`, under `npm`
- `cargo`: programs installed from crates.io with `cargo install`, under `crates`
- `go`: programs installed with `go install module@version`, from their build info, under `go`
- `dotnet`: .NET tools installed with `dotnet tool install -g`, under `nuget`
- `browsers`: Chrome, Brave, Firefox, and Edge on macOS and Linux, in each channel installed (Beta, Dev, Canary, Nightly, ESR, and Firefox Developer Edition as `{browser: chrome, channel: beta}`), under `browser`
- `apps`: macOS apps in `/Applications` and `~/Applications` with a Sparkle feed, under `sparkle`, or from the App Store, under `appstore`, and iPhone and iPad apps installed from the App Store on an Apple silicon Mac, looked up in your account's country's store. A feed an app saved to its own settings with a query string or a user name, which can be a license or install id, is skipped with a warning, and a plain `http://` feed is added with one. (Youpdated expects you to manually edit or add any feeds with secrets to your config). Apps in `/Applications/Setapp` are skipped with a warning, since Setapp updates them itself
- `electron`: Electron apps whose `app-update.yml` names a GitHub repo, under `git`

Package managers run first. An app one of them installed isn't also added by a later scanner that finds it in the same place, such as a Homebrew cask's Sparkle feed.

It isn't part of the default install. Add it with the `scanning` extra:

```sh
pipx install 'youpdated[scanning]'        # or: pipx inject youpdated youpdated-scanning
youpdated scan --test                     # show what would be added
youpdated scan
youpdated scan --only steam --only apps   # certain scanners
```

While the Youpdated release with `scan` is a beta, add `--pip-args=--pre` to `pipx install`.

Scanning is local only. It reads files and the Modrinth App's database, runs package managers already installed and Spotlight's `mdls`, and makes no network requests on its own.

- winget isn't run, because `winget export` refreshes its index over the network when that's over 15 minutes old.
- cargo and go aren't run because `cargo` is usually rustup's proxy, which can install a toolchain, and `go` can download one.
- The programs that are run are given environment variables turning off their own network use: Homebrew's auto-update and analytics, npm's update notifier, uv's network access, and the .NET CLI's telemetry and workload update checks.
