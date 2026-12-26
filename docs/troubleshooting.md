# Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `Config error: no config file found` | Run `youpdated init`, or pass `--config PATH`. |
| First run printed nothing | Working as intended: it recorded a baseline. Run `youpdated check --all` to see current items. |
| A newly added target printed nothing | Same as above, for that one target. `youpdated check --all -s <source>` shows its current items. |
| `--all` shows fewer items than expected | Nothing is wrong; sources cap how much history they expose (10–20 items each). |
| A source appears in the yellow `problems` panel | That one source failed; the rest of the run still completed. Re-run with `-v` to see the request and status. |
| `unknown source 'X'` | Check spelling against `youpdated sources`. |
| `can't tell which forge X runs` | A self-hosted `git` host with no hint in its name. Add `forge: github`, `gitlab`, or `forgejo`. |
| `notify` in the `problems` panel | A webhook or command failed. The updates were still recorded, so they won't be sent again. Check the URL, or run the command by hand. |
| YouTube fails every path | Its feed has outages, answering 404 for every channel for hours, and few Invidious instances still serve an API to fall back on. A later check likely works; `YOUTUBE_API_KEY` adds a path without outages. |
| An itch game reports nothing | It has neither a devlog nor a file listing. Confirm with `youpdated check -s itch --all -v`. |
| A `webpage` fails with `more than one version`, `no version found`, or `found X in … but Y in …` | The page doesn't say clearly which version is current, so it isn't guessed. Add `regex:` that matches it; see [Web pages](configuration.md#web-pages). |
| A `webpage` fails with `earlier checks found the version in …` | The page changed, and the version is now somewhere else. Check the page, then add a `regex:`, or `youpdated rm --wipe webpage URL` and `add` it again. |
| A `json` fails with `found multiple versions` or `no ... key has a version` | The document doesn't have a clear version. Add `version:` with the path of the one to watch, or `items:` for a list; see [JSON documents](configuration.md#json-documents). |
| A `json` fails with `earlier checks read the version at ...` | The document changed, and the version is no longer where it was. Check the document, add a `version:`, or `youpdated rm --wipe json URL` and `add` it again. |
| Everything reports as new again | The history database was deleted or `--state` points somewhere new. |
| `youpdated: command not found` | The install location isn't on your `PATH`. With pipx, run `pipx ensurepath` and open a new terminal; from source, use `.venv/bin/youpdated`. |
| `ModuleNotFoundError: youpdated` | You used `pip install -e .` on macOS. Use `pip install .` instead. |
| `Encryption error: wrong passphrase, or the file has been modified` | The passphrase doesn't match, or the file was edited or truncated. Nothing is written on a failed unlock. |
| `Encryption error: ... no terminal to ask on` | A cron or piped run can't prompt. Set `YOUPDATED_PASSPHRASE`. |
| `encryption needs the cryptography package` | `youpdated extras install encryption`, which runs the command for how Youpdated was installed. |
| `... is not encrypted, but a passphrase was given` | A half-converted setup. Re-run `youpdated encrypt` to finish it. |
| `Proxy error: cannot reach the proxy at ...` | `settings.privacy.proxy` is set but nothing is listening. Start Tor (or your proxy), or remove the line. Nothing was fetched or recorded. |
| Every source fails with `ProtocolError: Malformed reply` | Something is listening on the proxy port but isn't a SOCKS5 proxy. Check the port and scheme. |

To start over, delete the history database (the path is [findable here](configuration.md#where-is-the-config)); your config isn't affected.

## Uninstalling

Youpdated will find and remove its files for you, what the desktop apps left on this computer, and the package itself. **Always check first:**

```sh
youpdated uninstall --test
```

That prints what it would delete. When you're ready:

```sh
youpdated uninstall
```

It lists everything again and waits for you to confirm. Add `--yes` to skip the prompt in a script.

```sh
youpdated uninstall --keep-config     # remove everything but your config
youpdated uninstall --keep-config --keep-package --keep-app  # only wipe history
youpdated uninstall --keep-package    # delete the files, leave Youpdated installed
youpdated uninstall --keep-app        # leave the desktop app's settings alone
youpdated uninstall --state ./test.db # also remove a database from --state
```

Two rules: a directory is removed only if it is named `youpdated` and is empty once the tool's own files are gone. Anything else is kept and reported.

From the desktop apps, it removes:

- **Mac:** the app's settings (`~/Library/Preferences/io.github.void1-1.Youpdated.plist`), its saved window positions and caches, the diagnostic log in `~/Library/Logs/Youpdated/`, and the keys saved in your keychain, one for each encrypted config it remembers.
- **Windows:** the app's settings and diagnostic log in `%LOCALAPPDATA%\youpdated\app\`, the Start menu shortcut, starting at sign-in, `youpdated://` links, the notification registration and its icon, and the passphrase saved in Credential Manager.

Quit the app first. The app itself stays where you installed it, and `uninstall` prints that path after: drag `Youpdated.app` to the Trash, or delete the Windows app's folder. In the apps, **Settings → Advanced → Remove Youpdated from this Mac** and **Settings → Remove Youpdated from this PC** do the same, and also turn off starting at login. The Mac app can optionally move itself to the Trash when it's done.

The package is removed last, using it's installer: `pipx uninstall youpdated` for pipx, `uv tool uninstall youpdated` for uv, and `python -m pip uninstall youpdated` with the Python it runs on otherwise. If that fails, it says why, prints the command to run yourself, and exits 1.

Windows won't delete a program while it runs, so the uninstaller starts in the background and finishes after `youpdated uninstall` exits. If `youpdated` still runs after that, run the command it printed.

Run from a checkout (`python -m youpdated` or `PYTHONPATH`), there is no package to remove, so only the files are removed. Remove a development install from your virtualenv with `.venv/bin/pip uninstall youpdated`, or delete the virtualenv.
