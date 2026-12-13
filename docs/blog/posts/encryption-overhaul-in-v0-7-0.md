---
date: 2026-12-11
title: Encryption Overhaul Coming in v0.7.0
follows: Planned Encryption Overhaul
links:
  - blog/posts/encryption-overhaul.md
description: The encryption overhaul will be included in Youpdated v0.7.0. Here is its full changelog, from random keys and app lock to the new passphrase, keystore, and extras commands.
---

The [planned encryption overhaul](encryption-overhaul.md) is done, and it **will be included in v0.7.0**, the last beta before v1.0.0. Here's everything it changes, from the changelog.

<!-- more -->

## Added

- **Lock Youpdated** (#124). With an encrypted setup, the Mac and Windows apps can lock again without quitting: **Lock Youpdated** (Cmd+Shift+L on Mac, Ctrl+Shift+L on Windows, or from the menu bar or notification area icon), which hides updates, what you follow, problems, and the proxy and webhooks in Settings, stops checks, and has the engine forget the setup's key. A remembered key isn't used by itself afterward: on Mac, **Use Touch ID** (or the Mac's password) unlocks with it, and on Windows you type it. A check that's running when you lock finishes, and what it found shows after unlocking. On Mac there's also a **Lock Youpdated** action in Shortcuts. New engine op `lock`.
- **`youpdated passphrase`** changes an encrypted setup's passphrase and makes a new key, so an old backup and the old passphrase no longer give the key the files are under. `--keep-key` changes only the passphrase, so remembered keys keep working, and `--rotate-only` makes only a new key. See [Changing the passphrase](../../encryption.md#changing-the-passphrase).
- **`youpdated keystore`**, and the `youpdated[keyring]` extra. `keystore add` keeps an encrypted setup's key in the macOS Keychain, Windows Credential Manager, or the Secret Service, and commands on a terminal stop asking for the passphrase (`YOUPDATED_KEYRING=1` reads it without one, for a launchd agent). `keystore export > FILE` writes a keyfile, and `YOUPDATED_KEYFILE=FILE` (or `YOUPDATED_KEYFILE_<NAME>`) unlocks with it for cron, without a passphrase in the crontab. `keystore remove` and `keystore` (status) too. `decrypt`, `configs rm`, `uninstall`, and a new key remove the entry. See [Unattended runs](../../encryption.md#unattended-runs).
- **The apps remember the key, not the passphrase.** **Remember on this computer** keeps the setup's key in the Keychain or Credential Manager, and the engine drops the passphrase once it has the key. A passphrase an older version remembered unlocks once and is replaced by the key. When the key no longer opens the setup, after `youpdated passphrase`, the apps ask for the passphrase again with Remember still on. New engine op `key.get`, `unlock` takes `key` instead of `passphrase`, and error code `stale_key`.
- **Encryption in the apps.** **Settings → Privacy** on Mac and Windows can turn encryption on, change the passphrase (with a new key, like `youpdated passphrase`), and turn it off, and **Remember on this computer** moved to there. Changing or turning it off asks for the current passphrase, even while unlocked. New engine ops `encryption.enable`, `encryption.change`, and `encryption.disable`.
- **`youpdated extras`** lists the optional packages (currently: `encryption`, `keyring`, `scanning`), what each adds, and which are installed. `youpdated extras install NAME` to install one using whatever tool installed Youpdated: `pipx inject` for pipx, or pip or `uv pip` into the Python it runs on. A `uv tool` install gets the command to run itself, since uv installs the tool again and drops what isn't named. Youpdated itself is never reinstalled. It warns first that the installer downloads the packages itself, without Youpdated's proxy setting. `--test` shows the command, and `-y` skips asking. See [Optional packages](../../usage.md#optional-packages).

## Changed

- **Encrypted files are under a random key which passphrase wraps.** A setup's config and history share one random key, held in each file's header under the passphrase, and each write encrypts the file with a fresh key derived from it, so writing needs no scrypt and unlocking runs it once for both files. The header is authenticated with the contents, and a config can't be passed off as a history. Files encrypted by earlier versions still open, and are written back in the new layout the next time they're saved; `youpdated migrate` rewrites them immediately. v1.0.0 won't open the old layout. `encrypt()` and `decrypt()` are called the same way, except that `encrypt()` no longer takes `salt=`, and `VERSION` is still 1. See [What this does and does not protect](../../encryption.md#what-this-does-and-does-not-protect).
- **`youpdated.crypto`'s promise now clearly matches the library's.** Its `__all__` is library API with the same semver promise as `youpdated.__all__`, and encrypted files follow the history files' rule: a file written by any 1.x will open in every later 1.x, and a later release may write a newer container version that older releases refuse. `KeyCache`, `cache_keys`, and `salt_of` are removed, and `derive_ahead` is now internal to the engine. See [Using it as a module](../../encryption.md#using-it-as-a-module).

## Fixed

- **Hints for optional packages now include the command for an existing install.** All now give the `youpdated extras install ...` and the command it runs for the particular installation.
- **An unattended run on Windows no longer waits forever for a passphrase.** With stdin from `NUL` (Task Scheduler, or a script's `subprocess.DEVNULL`), Windows reports a terminal, so Youpdated asked for the passphrase on an empty console. It now says the passphrase variable is needed, as it does on macOS and Linux.

## What you need to do

Nothing yet. When v0.7.0 is out, run `youpdated migrate` (the apps do it for you) to move encrypted files to the new layout before upgrading to v1.0.0, which won't open the old one.
