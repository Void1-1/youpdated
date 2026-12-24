# Engine contract, version 1

Used for the desktop apps and `youpdated api serve` to communicate. [contract.schema.json](contract.schema.json) has message shapes, and [fixtures/](fixtures/) has an exchange examples.

## Framing

- UTF-8 JSON, one object per line, ending with `\n`. stdout has the protocol; logs to stderr.
- The app writes requests to the engine's stdin. Closing stdin is considered `shutdown`.
- A request is `{"id": 2, "op": "check", ...}`: the op's params sit beside `id` and `op`. `id` is a positive integer the app picks, unique among active requests.
- A reply is `{"id": 2, "ok": true, ...}` with the op's fields, or `{"id": 2, "ok": false, "error": {"code": "...", "message": "..."}}`.
- An event has no `id`: `{"event": "progress", "done": 4, "of": 15}`. Only `check` sends events in v1: `progress` while it runs, and `icon` after it has replied.

`<op>.request` in the schema is a request without `id` and `op`, and `<op>.reply` is an ok reply without `id` and `ok`. Both are strict: an unknown param is `bad_request`.

## Order and concurrency

- Replies can arrive out of order. `check` runs in the background, and other ops are answered while it runs, so the inbox stays usable during a long check. `notify.test` runs in the background too, since a slow server or command can take its whole timeout.
- One check at a time. A second `check` while one runs is `busy`. After a check replies it may still be fetching icons. A new `check` then waits for the current icon to be stored, stops the rest, and starts. If that takes over 30 seconds, it's `busy`.
- While a check runs, other ops share the history it has open. Otherwise the engine takes the history lock per op, so a `youpdated add` from a terminal doesn't wait for the app. When the CLI holds it for longer than the engine waits, the op fails with `history_busy`; the app can retry later.
- The engine re-reads the config on every op.

## Locking

`status.locked` is true while the config or the history is encrypted and `unlock` hasn't succeeded. Until then every op except `hello`, `status`, `unlock`, `lock`, `shutdown`, and the `configs.*` ops other than `configs.merge` fails with `locked`.

An encrypted setup has a random key, which the passphrase wraps in each file. `unlock` takes the `passphrase`, or that `key`. After a passphrase unlock, the engine moves any file not yet under the setup's key onto it (a history from elsewhere), then drops the passphrase and keeps only the key, so later ops don't each pay for scrypt. `key.get` gives the app the key to remember in place of the passphrase: in memory, to unlock an engine it restarts, and in the Keychain or Credential Manager when the user asks. A key from `key.get` stays valid until `youpdated passphrase` makes a new one (`--keep-key` keeps it). Then `unlock` with it, or any op while unlocked with it, fails with `stale_key`: the engine is locked again, and the app forgets the key and asks for the passphrase. An engine that doesn't list `key.get` in `hello.ops` only takes the passphrase.

`lock` undoes `unlock` without restarting the engine: it drops the key and the passphrase, forgets the versions `filters.preview` keeps, and stops fetching icons. It replies `locked: false` when nothing is encrypted, since there's nothing to lock. A check that's running when `lock` arrives finishes and replies as usual, so what it found is recorded; the app doesn't show that reply until it's unlocked again. The engine forgets the key once that check has written the history with it. An engine that doesn't list `lock` in `hello.ops` can only be locked by restarting it.

`encryption.enable`, `encryption.change`, and `encryption.disable` do what `youpdated encrypt`, `youpdated passphrase`, and `youpdated decrypt` do. `enable` encrypts a plain setup under a new key and leaves the engine unlocked with it. `change` and `disable` need the current passphrase even while unlocked, so an unlocked window isn't enough to take the setup over: a wrong one fails with `wrong_passphrase` and changes nothing, and the engine stays unlocked. `change` makes a new key as well as a new passphrase, so the app calls `key.get` again and replaces a key it remembered; `disable` leaves nothing to remember. All three fail with `busy` while a check runs. An engine that doesn't list them in `hello.ops` can only be encrypted from the command line.

## Errors

| Code | Means |
| --- | --- |
| `bad_request` | Params the op doesn't take, or a line that isn't JSON (`id` is null then) |
| `unknown_op` | An op this engine doesn't have; check `hello.ops` first |
| `locked` | Needs `unlock` |
| `wrong_passphrase` | `unlock` with the wrong passphrase |
| `stale_key` | `unlock` with a key the files are no longer under, or any op after they were re-keyed while unlocked. The engine is locked; ask for the passphrase |
| `encryption_unavailable` | The files are encrypted and this engine can't decrypt |
| `no_config` | No config yet; `config.init` makes one |
| `config_error` | The config doesn't parse. `message` for why |
| `history_busy` | Another Youpdated run holds the history lock |
| `busy` | A check is already running |
| `ambiguous` | A `targets.preview` value more than one source claims, or none claim; `choices` lists the sources that read it, then preview again with `source` |
| `unrecognized` | No source claims the value |
| `bad_entry` | The source rejects the entry, or the value names nothing to watch (a GitHub account's page, a Reddit address), or `targets.preview` couldn't look up a video's channel |
| `not_found` | Nothing matches the request |
| `io_error` | A file couldn't be read or written |
| `unreachable` | `targets.preview` couldn't connect to look up a video's channel; `pending.add` takes the value |
| `proxy_unreachable` | The proxy couldn't be connected to: `privacy.set` saved nothing, and `check` sent nothing |
| `user_agent_unconfirmed` | `user_agent: youpdated` on an encrypted, proxied setup isn't confirmed yet. `check`, `targets.preview`, and `digest.send` sent nothing; `privacy.set` saved nothing |
| `config_locked` | A config in `configs.merge`'s `from` is encrypted and its `passphrase` is missing, or its `key` is stale. This engine isn't locked |
| `plaintext_unconfirmed` | `configs.merge` would write an encrypted config into this engine's unencrypted one. Nothing was merged; warn the user, then send `allow_plaintext` |
| `notify_failed` | `notify.test` couldn't deliver to the webhook, or the command failed. `message` for why |
| `internal` | Bugs. `message` keeps the exception |

`message` is plain English for the user. A client treats a code it doesn't know as a generic failure.

## Versions

`hello` returns `contract: 1`. An app refuses an engine with a different contract major. Clients ignore reply fields and events they don't know.

## Other notes

- **`targets.preview` can answer with another source and entry than the value suggests:** a web page that names no version but links a feed comes back as that `feed`, and a YouTube video as its channel's `@handle` under `youtube`. Add the reply's `source` and `entry`, not the value.
- **Timestamps:** UTC and whole seconds (`2026-10-29T08:00:06Z`)
- **Item ids** are opaque and stable for as long as the item is in the inbox.
- **Baselines.** A target's first check records what exists without notification (as normal in cli). Its newest item goes into the inbox with `read: true` and `baseline: true`. After `targets.add`, the app checks the new `targets` with `check {"targets": [...]}`.
- **Filters** are an entry's `ignore: [prerelease]` and `versions:` rules, and the tags its source offers to skip in `skip_tags`, like a channel's `short` and `upcoming`, each a toggle that writes `ignore:`. A target that isn't `versioned` shows only those toggles. An engine before `skip_tags` sends none: read it as empty, and leave it out of `filters.set`. `filters.get` and `filters.set` give the rules the entry runs under. `filters.set` takes every rule and writes the entry only what differs. After, the app checks the target. `filters.preview` fetches what the source lists currently, so the app doesn't have to match patterns itself, and keeps it for ten minutes.
- **Installed versions.** A target's `installed` is its entry's `installed:` version, and `update_available` says a later release has been seen. `installed.set` writes it, or takes it out for a null or empty `version`. `targets.add` takes an `installed` for its one entry and writes both at once, also setting it on an entry already watched. Only releases after it are reported, and a target's first check reports them instead of recording them silently. An engine before it sends neither field: read them as null and false.
- **Sources without versions.** A target's `versioned` is false when its items never have a version (its source gives none, and its entry doesn't read them from titles with `versions: {from:}`), so the app hides version filters and installed version options, and words its items by `noun` (`video`, `post`) rather than as versions. An earlier engine sends neither: read them as true and `update`. `targets.preview` has `versioned` too, so Add offers no installed version for a channel even when its fetch failed.
- **Alerts** are OS notifications the engine wants posted
  - High priority: one alert per target.
  - Normal: one combined alert per check. While a digest time is set there's none, and the items are `held` until `digest.send`. Turning the digest off sends what it held with the next check, in its `items` and `alerts`.
  - Low: no notification
  - `os_notifications: false` and `check {"notify": false}` leave `alerts` empty.
  - The same rules filter the config's `notify:` webhooks and commands.
- **`last_run_by`** is `app` for a check through `api`, and `cli` for `youpdated check`. When it says `cli`, a scheduled job is probably also checking, and the app shows a one-time notice (`cli_notice_shown`). It stays one of those two (or null), so older apps keep decoding it.
- **`last_run_client`** tells engine clients apart: when `last_run_by` is `app`, it's the `client.name` the checking client sent in `hello` (`Youpdated` for the apps), or null if it sent none. A client can compare it with its own name to tell its checks apart.
- **Snapshot privacy.** When the history is encrypted, `snapshot.write` writes only the unread count and the last check time (`redacted: true`). [snapshot.schema.json](snapshot.schema.json)
- **Privacy.** `privacy.get` reads the config's `settings.privacy` with defaults filled in. In fast mode, `jitter` and `concurrency` are the ones it uses instead of the config's. `privacy.set` changes `proxy` and `fast_mode` only. It edits the config text in place, an option set to off is commented out.
- **Webhooks and commands.** `notify.get` reads the config's `settings.notify`. `notify.set` replaces `webhooks` and/or `command` and leaves the rest of the file as written. A webhook whose options are all defaults is written as its bare URL. `run` is the command as a string. `timeout` is read-only. `notify.test` sends a sample update to one webhook or command, ignoring its priority and digest. A webhook test always goes through the proxy and privacy settings.
- **Youpdated user agent.** `user_agent: youpdated` identifies its traffic, so like the CLI, the engine sends nothing until it's confirmed when both encryption and a proxy are enabled. `status.named_user_agent` is `unconfirmed` until then. The answer is kept and shared with the CLI.
- **Icons** are off unless `show_icons` is set.
  - After replying, a check fetches icons for a few targets without one. After enabling, icons arrive over a check or two. Each is refreshed monthly.
  - `icon` events tell each target whose icon arrived
  - `icon.get` gives `null` if the setting is off, for sources without icons (npm, PyPI, Homebrew, browsers), and before an icon is fetched. The app will show a monogram for missing icons.
  - An icon is a PNG, JPEG, GIF, WebP, or ICO image, max 256 KiB, kept in history and encrypted (if enabled).
  - `avatar.get` gives a contributor's GitHub picture for the apps' About and welcome, when `contributor_icons` is set, and `null` otherwise, with nothing fetched. The first ask fetches it from github.com through the proxy and privacy settings and keeps it in the history like an icon. Later asks answer from there, fetching again after a month (or a week, if there was none). Offline, it answers with what it has. `contributor_icons` is off by default, and setting `show_icons` sets it to the same unless the patch also sets it, so turning icons on turns the pictures on, and they can be changed on their own. With multiple configs, an app shows it as one setting for all of them. Turning `contributor_icons` off forgets them. An earlier engine doesn't list it in `hello.ops`.
- **Add to Youpdated buttons** are off unless `add_buttons` is set.
  - When enabled, a check looks for Add to Youpdated links (`youpdated://add?url=...`, or the docs site's `/add/#url=...` page) in new items' bodies: feeds, Steam news, YouTube, itch devlogs, and git release notes. Each item's `adds` has its links, at most 3, and its `body` leaves them out. Items found while it was off, and checks run by `youpdated check`, have none.
  - Each link's `source`, `key`, and `display` say what it would follow, worked out from its value the way `targets.preview` places it, without fetching anything. `display` is the name it was fetched with once it's followed. An app compares `source` and `key` with `targets.list` to show one that's already followed.
  - Turning it off forgets every item's `adds`.
  - Bodies are written by strangers. Show the value a button adds, and add it only through the app's Add, with `targets.preview` and the user's confirmation.
- **`Target.latest`** is the newest item for the target, CLI included. Pruning doesn't remove it, and an empty fetch with leaves it unchanged. `rm --wipe` to clear.
- **No connection.** A `check` where every request failed to connect replies `unreachable: true`. It isn't recorded: `last_run`, `problems.list`, and held notifications are unchanged, so the check is still due. One server that can be connected to, even if it answers with an error or hangs, makes it an ordinary check with problems. The engine doesn't query the OS about the network or send anything to determine the status. An app does the first, and decides when to try again. It can send `targets.preview` with `retry: false` while it knows there's no connection, for an answer in one try.
- **A digest without a connection.** `digest.send {"wait": true}` replies `unreachable: true` when none of the webhooks the digest goes to could be connected to. It isn't sent: no alerts, no commands run, and everything is still held, so send it again later. A digest with no webhooks goes out as usual, and one that any webhook may have received counts as sent. Leave `wait` out once something else has been reached, or a webhook that's gone for good would hold the digest forever. An engine that doesn't list `pending.add` in `hello.ops` takes neither `wait` nor `retry`.
- **Pending additions** are entries followed without a connection. `pending.add` takes what `targets.preview` called `unreachable`, with the priority and installed version to add it with. They're in the history, encrypted when it is. The engine never looks them up by itself: once there's a connection, the app sends `pending.resolve` for each without an `error`, one at a time, and stops after two `unreachable` replies if nothing else has answered, since one could be that server being down. One that was looked up and couldn't be added stays with its `error`. An earlier engine doesn't list `pending.add` in `hello.ops`.
- **Retry.** A `source` problem's `key` includes the failed target; `check {"targets": [{"source": …, "key": …}]}` checks just it. `notify` and `config` problems have no target to retry, so their `key` is null.
- **Upcoming items.** An item that isn't released yet isn't reported or put in the inbox. `upcoming.list` gives every one for an Upcoming section. Once it's out, a check reports it as new like any other item, and it leaves the upcoming list. Its `due` is null when the source doesn't give any. The config's `settings.notify_upcoming` also sends each new one to its webhooks and commands with the check's updates, never as an alert. An endpoint waiting for the digest gets them in `digest.send` like updates, except one released by then, which is in the digest as an update. They aren't in `digest.send`'s `items`, which are inbox items. An earlier engine doesn't list `upcoming.list` in `hello.ops`.
- **Deleting items.** `inbox.delete` removes items from the inbox, read or not. They stay in seen history, so a later check doesn't report them again.
- **App releases.** `app.release` looks up one of the apps' own releases (`app-macos-v...`, `app-windows-v...`) on GitHub, through the proxy and privacy settings, for the release notes in full and each asset's download URL and SHA-256: an item's `body` is trimmed. It answers `not_found` unless the config watches `Void1-1/youpdated`, so it never asks a source the user doesn't follow, and for a tag with no release. An app asks only when the user opens an update or what's new. An earlier engine doesn't list it in `hello.ops`.
- **Multiple configs.** An engine works on one config, given with `--config` and `--state`. An app with several open runs an engine for each. Without `--config`, an engine uses the default config and keeps it until it exits, even if another becomes the default: restart it to switch. The `configs.*` ops are about every named config. An earlier engine doesn't list them in `hello.ops`.
  - `configs.list` gives each config's files, to start an engine with. It answers while this engine is locked, and when the default is missing, so the app can offer another. The *default* config is the one used when none is given. It's a setting shared with the CLI (`youpdated configs set-default`), apart from the config *named* `default`, which always comes first, and can't be renamed or removed.
  - `configs.rename` renames the config's file and history, so `-c` takes the new name. An engine can rename its own config and carries on with it. A name is saved lowercase.
  - `configs.rename`, `configs.remove`, and `configs.merge` with `delete` wait for a check on the configs they change, then fail with `history_busy` (`busy` for this engine's own). They can't tell if another engine is idle on one, and it would write the files again under the old name. Stop that engine first.
  - `configs.merge` adds what the configs in `from` follow, and their histories, to this engine's config. Their settings aren't merged, and an entry already followed keeps the rules it has here. An item unread in either is unread. Nothing added is sent as an alert, webhook, or command, now or in the next digest. All of it is written, or nothing is.
  - Send it with `test` first. If any reply has `plaintext`, the merge writes an encrypted config's follows and history unencrypted: warn the user, and send `allow_plaintext` only once they've confirmed. If any has `proxy`, warn that what it follows won't go through its proxy anymore.
- **Removing a target** with `wipe` forgets seen items, cached validators, inbox items, priority, latest item, and icon, like `youpdated rm --wipe`.

## Fixtures

`fixtures/<op>/<case>.json` has an exchange:

```json
{"description": "…", "request": {"id": 1, "op": "…"}, "events": [], "reply": {"id": 1, "ok": true}}
```

Optional `"after"` list with events sent after the reply. `fixtures/_errors/` has failures that aren't connected to one op's params, and `fixtures/_snapshot/` has example snapshot files.
