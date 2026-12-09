# Notifications

Youpdated only reports when it runs. To hear about updates without reading a log, add a `notify:` block under `settings:`. Each [scheduled run](usage.md#running-it-on-schedule) then pushes whatever it found to a configured output:

```yaml
settings:
  notify:
    webhooks:
      - https://ntfy.sh/my-private-topic                   # format guessed from the URL
      - https://discord.com/api/webhooks/123/abc
      - https://hooks.slack.com/services/T000/B000/xyz
      - url: https://example.com/youpdated
        format: json                                       # json | discord | slack | ntfy
        headers:
          Authorization: Bearer abc123
        show_installed: false                              # leave out installed versions
    command: notify-send "{label}" "{title}"               # once per update
    timeout: 30                                            # seconds per command
```

The [Mac](macos-app.md) and [Windows](windows-app.md) apps edit this block in **Settings → Notifications**, keeping the rest of the file as written, and can send a test to a webhook or command before saving. Comments inside `webhooks:` or `command:` are lost when the app saves that option.

Notifications are sent only for new updates, after the run is recorded. A baseline run or `--all` and `--no-save` don't send anything. Add `--notify` to override or `--no-notify` to skip.

## Webhooks

Webhooks get one request per run listing updates. Discord and Slack get a few requests when there are many updates, because they cap message size.

| Format | Picked for | Sends |
| --- | --- | --- |
| `discord` | `discord.com/api/webhooks/…` | an embed per update, 10 per message |
| `slack` | `hooks.slack.com` | a linked line per update |
| `ntfy` | `ntfy.sh/<topic>`; set `format: ntfy` for a self-hosted server | one push; a single update opens its link when tapped |
| `json` | anything else | `{"generated", "count", "updates": [...]}`, each update as in `--json` plus its `label` and `installed` |

Many new items from one entry with no versions, like 12 new videos from one channel, are one line in Discord, Slack, and ntfy: `12 new videos, newest: ...`, linking the newest. The headline still counts each of them, and `json` webhooks and commands get every item. See [Sources without versions](configuration.md#sources-without-versions).

With [`notify_upcoming: true`](configuration.md#upcoming-items) under `settings:`, a scheduled stream or a post dated in the future is also sent when it's first found, `Upcoming: ...` in Discord, Slack, and ntfy and tagged `upcoming` for `json` webhooks and commands. It's sent again once it's released, as a normal update. While the app holds a digest, an endpoint waiting for it gets them like updates: high priority ones at once, the rest in the digest, unless one is released first, when the digest has the release instead.

An update for an entry with an [`installed:`](configuration.md#installed-versions) version says so: `express 5.2.0 (installed 5.1.4)` in Discord, Slack, and ntfy, and `"installed": "5.1.4"` in `json` (`null` for an entry without one). `show_installed: false` on a webhook leaves it out, and the `installed` field with it.

## Commands

Commands run once per new update. Placeholders `{source}`, `{target}`, `{label}`, `{title}`, `{url}`, `{version}`, `{installed}`, `{published}`, `{tags}`, and `{body}` are filled in. The same values are in the environment as `YOUPDATED_TITLE`, `YOUPDATED_URL`, etc., and the update arrives as JSON on stdin, as a `json` webhook gets it. `--notify-cmd` adds a command from the command line, and can be repeated.

`installed` is the version you have, from the entry's [`installed:`](configuration.md#installed-versions), so `notify-send "{label}" "{installed} → {version}"` says what you'd update from. It's empty (`null` in JSON) for an entry without one.

A command is never run through a shell. Titles come from the sites you watch, so a release named `$(rm -rf ~)` is plain text. If you need a shell, call one and read the environment, which is safe inside double quotes:

```yaml
settings:
  notify:
    command: [sh, -c, 'echo "$YOUPDATED_LABEL: $YOUPDATED_TITLE" >> ~/updates.txt']
```

A command gets youpdated's environment without secrets: `YOUPDATED_PASSPHRASE` and every named config's `YOUPDATED_PASSPHRASE_<NAME>`, `GITHUB_TOKEN`, `GITLAB_TOKEN`, and `YOUTUBE_API_KEY`. A `token_env:` variable of your own is allowed through.

## Priorities and the digest

Each target is `high`, `normal` (default), or `low` priority, set in the desktop app. An endpoint gets updates at its `priority:` and above:

```yaml
settings:
  notify:
    webhooks:
      - url: https://ntfy.sh/my-phone
        priority: high        # only high priority
      - url: https://example.com/archive
        priority: low         # everything, low included
        digest: false         # as found, even while the app holds a digest
    command:
      run: [notify-send, "{label}", "{title}"]
      priority: normal
```

`command:` also takes a mapping: `run:` is the command, as a string or a list, beside `priority:` and `digest:`.

While the app has a digest time set, it holds updates for the digest and sends only high priority ones at once. An endpoint with `digest: false` still gets them as they're found. Turning the digest off sends what it held with the next check. The CLI has no digest, so it sends at once and ignores `digest:`, but it applies `priority:`, since priorities are kept in the history.

## When a notification fails

A failed webhook or command shows in the `problems` panel and counts for `--fail-on-error`. The updates are still recorded, so they are not sent again. Webhook URLs usually contain their secret, so errors and `-v` show only the host. Webhooks go through `settings.privacy.proxy` like everything else.

A webhook is sent again only when it can't have arrived: connection failed, server answered `429` or `503`. A timeout or a `500`, `502`, or `504` may come after the server accepted, so that is reported as failure instead of trying a second notification. A redirect is followed only with `307` or `308`; `301`, `302`, `303` would resend it with no body, so it fails. An ntfy URL keeps its query, so `?auth=` works for a protected topic.
