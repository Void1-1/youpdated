# Compared to other tools

Other tools cover parts of what Youpdated does, and some do those parts better. This page says how they differ, so you can pick the right one. Corrections are welcome: [open an issue](https://github.com/Void1-1/youpdated/issues).

What Youpdated can do that most others can't:

- **No account and no server.** It's a command or a desktop app on your own machine. Your watch list isn't sent anywhere, except each item's own request to its site.
- **Privacy options**: Youpdated supports [Tor or another proxy](privacy.md) for every request, without falling back to a direct connection, and can keep the config and history [encrypted at rest](encryption.md).
- **More than code**: Steam, itch.io, and GOG games, YouTube channels, browsers, app stores, and package registries, next to releases on GitHub and other forges. And these sources do more than read a default RSS feed too!
- **It understands what versions are.** It reports every release since the last check, and [`bump:`](configuration.md#filtering-by-version) and `min:` filter them: only new major versions, nothing below 5.0, or only the first prerelease toward one. Youpdated can manage smaller filters that other tools tend to not handle.

## nvchecker

[nvchecker](https://github.com/lilydjwg/nvchecker) is a command-line tool that finds the newest version of each thing in its config and compares it with the last one it recorded. It prints what changed, and can log it as JSON for a script to act on.

- **Pick nvchecker** for its larger support of sources, including the AUR, Arch, Debian, and Ubuntu packages, and Repology, or if you only need the newest version of each package.
- **Pick Youpdated** to see each release with its notes, follow games, videos, and sources that have no versions, or get notified without scripting it yourself.

## newreleases.io

[newreleases.io](https://newreleases.io) is a free hosted service that watches releases and tags on GitHub, GitLab, Codeberg, package registries, and Docker Hub, and sends them by email, chat, or webhook.

- **Pick newreleases.io** if you don't want to run anything yourself, or want email digests.
- **Pick Youpdated** to keep your watch list off someone else's servers, without signing up, or to follow games and videos too. And Youpdated doesn't collect any information about you!

## changedetection.io and urlwatch

[changedetection.io](https://changedetection.io) (a self-hosted web app, or a paid hosted one) and [urlwatch](https://github.com/thp/urlwatch) (a command-line tool) watch any web page and tell you when its text changes, with a diff.

- **Pick them** to watch a page that has no feed or version on it, like a job listing or a policy page. changedetection.io can also click through a page in a real browser first, like logging in, and track a product's price and stock.
- **Pick Youpdated** for releases and versions. Its [`webpage`](configuration.md#web-pages) source reads a version off a download page, so a page's other changes aren't reported.

## FreshRSS and other feed readers

A feed reader such as [FreshRSS](https://freshrss.org) (self-hosted) shows every post from your RSS and Atom feeds, and GitHub publishes a feed of each repo's releases.

- **Pick a feed reader** to read feed posts themselves.
- **Pick Youpdated** to track updates in a feed, and for things with no feed, like npm packages, Homebrew, and app stores, and to filter by version. It can also [write a feed](usage.md#running-it-on-schedule) for your reader, so they can be used together too.

## GitHub Release Monitor

[GitHub Release Monitor](https://github.com/iamspido/github-release-monitor) is a self-hosted web app, with its own login by default, that watches releases on GitHub, GitLab, Codeberg, and Forgejo, and notifies by email or through Apprise.

- **Pick GitHub Release Monitor** for a web interface on a server you already run.
- **Pick Youpdated** to watch more than code forges, without a server. And for more options in terms of which updates are shown with version filtering.
