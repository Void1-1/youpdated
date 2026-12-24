# Encryption at rest

By default the config and the history database are plain files. Anyone with your login, or unencrypted backups, can read them. To lock them behind a passphrase:

```sh
youpdated extras install encryption   # adds `cryptography`, not needed otherwise
youpdated encrypt
```

In the Mac and Windows apps it's **Settings → Privacy → Encryption**, which can also change the passphrase or turn encryption off. The apps' engine includes `cryptography`.

Starting fresh, you can skip the plaintext step. `init --encrypt` writes the starter config encrypted, so its never left unprotected:

```sh
youpdated init --encrypt
```

`youpdated add` and `youpdated rm` work on an encrypted config: they decrypt it in memory, edit, and write back encrypted.

For any other edit, run `youpdated edit`. It asks for the passphrase, opens a decrypted copy in your editor, and writes it back encrypted with the same passphrase. The history is left alone.
Note: an editor can only open a file, so the copy is plaintext on disk while the editor is open: in a folder only you can read, under `/dev/shm` (memory) where the system has one, or the temp folder otherwise. It is deleted once the editor closes, *but* it may survive in free space on disk, and editors might keep their own copies.

VS Code, for example, keeps a copy of every file it saves in its local history, even after the file is deleted. `youpdated edit` turns that off for any decrypted copy when `settings.editor`, `$VISUAL`, or `$EDITOR` is VS Code, VSCodium, Cursor, Windsurf, or Positron: it opens the copy's folder in a new window, with folder settings that temporarily turn local history off. Your normal settings aren't changed. Changes you haven't saved can still be in the editor's backups until you save or discard them, and extensions can read the file without your knowledge.

That doesn't cover VS Code opened any another way, like as the system's default text editor, or a file from `youpdated decrypt`. To cover those, add this to VS Code's user settings:

```json
"workbench.localHistory.exclude": { "**/youpdated*/**": true }
```

v0.7.0b2 and earlier left copies there. To remove them, run **Local History: Delete All** from VS Code's Command Palette, which deletes the local history of every file.

> A config that also sets `settings.privacy.proxy` asks before writing the copy. (Considered 'advanced security')

`youpdated decrypt`, edit, then `youpdated encrypt` still works, but it leaves both files in plaintext until you encrypt again.

Encryption asks for a passphrase twice and rewrites both files. Afterward, every command asks for it once, decrypts **into memory**, and writes back encrypted after the run.

```sh
youpdated check                       # Passphrase: ...
youpdated decrypt                     # back to plain files
```

**There is no recovery.** Don't forget your passphrase, or you'll have to recreate configs.

## Changing the passphrase

```sh
youpdated passphrase
```

The files are encrypted under a random key, and the passphrase only unlocks that key (see [below](#what-this-does-and-does-not-protect)). By default `passphrase` makes a new key, so an old backup and the old passphrase can no longer give the key the files are under now. Anything that remembers the key stops working: the apps ask for the passphrase once more, the OS keystore entry is removed, and keyfiles must be exported again.

- `--keep-key` keeps the key and only changes the passphrase, so the apps and keyfiles keep working. An old copy of the files still opens with the old passphrase, and can give the key the current files are stored under.
- `--rotate-only` keeps the passphrase and only makes a new key: what to do after a keyfile or a backup leaked.

The new passphrase is only ever typed, never read from `$YOUPDATED_PASSPHRASE`.

## Unattended runs

For cron and other unattended runs there is no terminal, so pass the passphrase in the environment:

```cron
0 9 * * * YOUPDATED_PASSPHRASE='...' /path/to/.venv/bin/youpdated check >> ~/youpdated.log 2>&1
```

Each [named config](configuration.md#multiple-configs) is encrypted separately (`youpdated encrypt -c work`, or `init work --encrypt`) and can have its own passphrase. Its own variable is read first, uppercased with `-` as `_`: `YOUPDATED_PASSPHRASE_WORK` for `work`, `YOUPDATED_PASSPHRASE_WORK_STUFF` for `work-stuff`, then `YOUPDATED_PASSPHRASE`. So a `check --all-configs` can unlock configs with different passphrases:

```cron
0 9 * * * YOUPDATED_PASSPHRASE='...' YOUPDATED_PASSPHRASE_WORK='...' /path/to/.venv/bin/youpdated check --all-configs
```

That exchanges the passphrase's secrecy for the crontab's. Ensure it is more protected than your config was. A keyfile is better: it holds the key, not a passphrase you may use elsewhere, and `youpdated passphrase` makes it useless.

### Keyfiles

```sh
youpdated keystore export > ~/.youpdated-key   # refuses to print the key on a terminal
chmod 600 ~/.youpdated-key
```

```cron
0 9 * * * YOUPDATED_KEYFILE=~/.youpdated-key /path/to/.venv/bin/youpdated check
```

A named config reads `YOUPDATED_KEYFILE_<NAME>` first. Youpdated warns when other users can read a keyfile, and never writes one itself: where it lives is up to you. After `youpdated passphrase` makes a new key, an unattended run with the old keyfile will stop with an error, rather than asking for a passphrase.

### The OS keystore

With the `keyring` extra, the key can live in the macOS Keychain, the Windows Credential Manager, or the Secret Service on Linux, and commands on a terminal stop asking:

```sh
youpdated extras install keyring
youpdated keystore add                # asks for the passphrase once
youpdated keystore                    # if the key is there
youpdated keystore remove
```

Off a terminal the keystore is only read with `YOUPDATED_KEYRING=1`. That suits a launchd agent on macOS, which can reach the login keychain. Cron can't, and on Linux cron has no D-Bus session to reach the Secret Service; use a keyfile there. A keystore that would keep the key in a plain file (`keyrings.alt`) is refused.

The entries are under `youpdated-cli`, separate from the apps'. `decrypt`, `configs remove`, `configs merge --delete`, `uninstall`, and a new key from `passphrase` remove them.

What unlocks a setup is tried in this order: `YOUPDATED_PASSPHRASE_<NAME>`, `YOUPDATED_KEYFILE_<NAME>`, `YOUPDATED_PASSPHRASE`, `YOUPDATED_KEYFILE`, the OS keystore, then the terminal prompt. None of these variables reach `notify.command`, the editor, or other commands Youpdated runs.

## What this does and does not protect

A setup's config and history are under one random 256-bit key. Each file's header holds that key wrapped with AES-256-GCM under a key derived from the passphrase with scrypt (n=2¹⁶, r=8), and each write encrypts the file whole with AES-256-GCM under a fresh key derived from the setup's key. The tag covers the header too and is checked on every read, so a modified file is refused rather than trusted, and a config can't be passed off as a history or the other way around.

So the passphrase is needed only to unlock: once it has given the key, nothing keeps the passphrase. The apps and the OS keystore remember the key, never the passphrase, so a leaked keychain entry or memory dump doesn't give away a passphrase you may use elsewhere, and `youpdated passphrase` makes such a key useless.

It does **not** cover anything while Youpdated is running: the key and the decrypted config are in the process's memory, and the apps keep the key until they quit or lock (with **Lock Youpdated**, or by themselves after going unused: 3 days by default on macOS, off unless chosen on Windows), so they only ask once. Locking drops the engine's references to the key; Python can't wipe freed memory, so it stops Youpdated from decrypting again but does not guarantee the bytes are gone. `YOUPDATED_PASSPHRASE`, `YOUPDATED_KEYFILE`, and their per-config variants are visible to other processes of the same user. Anyone who can write the files can make them unreadable, or put back an older copy: there is no protection against rolling back to a backup. It also doesn't erase the plaintext that was already on the disk. `encrypt` overwrites the file, but the old blocks may survive in free space until they are reused.

Files encrypted by a Youpdated beta before this layout aren't opened: `youpdated migrate` with v0.7.0 rewrites them in it (see [Upgrading to v1](configuration.md#upgrading-to-v1)).

| | Encrypted | Plain |
| --- | --- | --- |
| `youpdated check` | asks for the passphrase | runs |
| `cat ~/.config/youpdated/configs/default.yaml` | binary | readable |
| `sqlite3 default-state.sqlite3 'select * from seen'` | `file is not a database` | readable |
| File permissions | `0600` on macOS/Linux, see below on Windows | as created |

**On Windows the file mode does nothing.** There are no POSIX permission bits, so the `0600` the writer asks for is ignored apart from the read-only flag, and access is decided by the ACL the file inherits from its directory. In the default location under `%LOCALAPPDATA%` that already excludes other standard users. The encryption itself is unaffected and works identically on all three platforms.

## Using it as a module

[youpdated/crypto.py](../youpdated/crypto.py)

```python
from youpdated import crypto

blob = crypto.encrypt(b"anything", "passphrase")
crypto.write_private("secret.bin", blob)          # atomic, 0600
assert crypto.decrypt(blob, "passphrase") == b"anything"
```

The names in `crypto.__all__` are [library API](library.md#what-you-can-rely-on), with the same semver promise as `youpdated.__all__`: `encrypt(payload, passphrase)`, `decrypt(blob, passphrase)`, `is_encrypted`, `is_encrypted_file`, `write_private`, `prompt_passphrase`, `available`, `require_backend`, `EncryptionError`, `WrongPassphrase`, `MAGIC`, `VERSION`, and `PASSPHRASE_ENV`. Any other argument or name in the module is internal.

Files follow the same rule as [history files](library.md#history-files): one encrypted by any 1.x release opens in every later 1.x release. A later release may encrypt with a newer container version, which an older release refuses with an `EncryptionError` instead of misreading. `VERSION` is the container version this release writes.

The same passphrase goes through `load_config()` and `State`, so you can drive an encrypted setup without the CLI:

```python
from youpdated import State, load_config

config = load_config("youpdated.yaml", passphrase="...")
with State("state.sqlite3", passphrase="...") as state:
    print(state.seen_count())
```

`cryptography` is only imported when encryption is used, so commands that don't need it never load it:

```sh
$ python -c "from youpdated.cli import main; main(['sources'])" && python -c "
import sys, youpdated.cli
print('cryptography loaded:', any(m.startswith('cryptography') for m in sys.modules))"
cryptography loaded: False
```

Don't use encryption with untrusted sources or non-official code without verifying security yourself!
