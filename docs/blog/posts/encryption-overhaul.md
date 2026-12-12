---
date: 2026-12-10
title: Planned Encryption Overhaul
links:
  - blog/posts/encryption-overhaul-in-v0-7-0.md
description: Youpdated's encryption is being overhauled, with a random key for each setup, apps that remember the key instead of your passphrase, and new commands to manage both.
---

Youpdated's encryption was designed when it was only a command-line tool. That design no longer fits how Youpdated is used or current security standards, so we're overhauling how it handles encryption.

<!-- more -->

## Goals

- Better protection for where keys and history are stored
- Tighter control over what can read a full history file, and who
- Letting the apps run checks while locked (a potential addition, see below)

## Coming in the next release

- **A random key for each setup.** Your config and history are encrypted under a random key, and your passphrase only unlocks that key. Unlocking is faster, and saving no longer has to work from your passphrase.
- **The apps remember the key, never your passphrase.** **Remember on this computer** keeps the key in the Keychain or Credential Manager, so a leaked keychain entry or memory dump no longer reveals a passphrase you might use elsewhere.
- **Encryption from the apps.** **Settings → Privacy** can turn encryption on, change your passphrase, or turn it off.
- **`youpdated passphrase`** changes your passphrase and makes a new key, so a key that leaked, or an old backup, no longer opens your current files.
- **`youpdated keystore`** (add it with `youpdated extras install keyring`) lets the command line unlock from your OS keystore, and a keyfile can replace the passphrase in a crontab.

## What you need to do

Nothing yet. Files encrypted by earlier versions still open, and are converted the next time they're saved, or all at once with `youpdated migrate`. v1.0.0 won't open the old format, so run this release or a later 0.x before upgrading to 1.0.

## Potential additions

Running checks while the apps are locked, using a history the checker can add to but not read back. What you've read, older items, and item details would stay encrypted until you unlock.

See [Encryption at rest](../../encryption.md) for the details.
