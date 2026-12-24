# Youpdated for Mac (beta)

Youpdated for Mac lives in your menu bar, and tells you when the things you follow have updates automatically. It's an early test version, so expect rough edges and please [report any issues](#reporting-a-problem).

It needs macOS 15 or newer on Apple silicon (M1 or later). Python isn't required.

<!-- site-only
[:fontawesome-brands-apple: Download Latest (v{macos-version})](https://github.com/Void1-1/youpdated/releases/download/app-macos-v{macos-version}/Youpdated-{macos-version}-macOS.dmg){ .md-button .md-button--primary }
-->

## Install

1. Download `Youpdated-<version>-macOS.dmg` from the newest Mac release on the [releases page](https://github.com/Void1-1/youpdated/releases). The newest release listed may be for the command-line tool, so look for a tag starting with `app-macos-v`.
   <!-- site-only
   Or use the download button above.
   -->
2. Open the `.dmg` and drag Youpdated onto the Applications folder next to it.
3. Open Youpdated. macOS will say it can't verify the app. Click **Done**, not Move to Trash.
4. Open **System Settings → Privacy & Security**, scroll down to Security, and click **Open Anyway** beside the message about Youpdated. Confirm with your password or Touch ID. (signing with Apple is currently not possible)

You will see a warning because this app isn't notarized by Apple. To check that your download is the published (and open source) one, compare its checksum with the one in the release notes:

```sh
shasum -a 256 ~/Downloads/Youpdated-<version>-macOS.dmg
```

Youpdated has no Dock icon by default. Look for the bell in your menu bar. To use it like other apps, with a Dock icon, choose **Settings → General → Show Youpdated in → Dock** (or **Menu Bar and Dock**).

## Things to try

- Follow something: paste a link or a name into +.
- Get a notification, and try its buttons.
- Give targets different priorities, and set a daily digest in Settings.
- Right-click something you follow and choose **Filters...** to see only some of its versions.
- Add a webhook or a command in **Settings → Notifications**, and use **Send test** before saving.
- Turn on **Start at login**, then restart your Mac.
- Select a link in another app, then use **Watch with Youpdated** from the Services menu.
- Use the Youpdated actions in Shortcuts.
- Turn on holiday and season icons in **Settings → View → App Icons**, and right-click one to set it as your icon for the rest of the year.
- Turn on **Settings → View → Show Add to Youpdated buttons**, and an update whose notes link to something to follow will have a Follow button for it.
- Encrypt your setup in **Settings → Privacy → Turn On Encryption...**, and try **Remember on this computer**. **Change Passphrase...** and **Turn Off Encryption...** are there too, and prompt for the current passphrase.
- With an encrypted setup, choose **Lock Youpdated** (Cmd+Shift+L, from the menu bar icon, or the **Lock Youpdated** action in Shortcuts) to secure the app at rest (background). The window hides your updates and what you follow, checks stop, and the engine forgets the setup's key until the passphrase is entered again. A stored key isn't used by itself after a lock: **Use Touch ID** (or your Mac's password) unlocks with it. **Remember on this computer** keeps the key in your keychain, not the passphrase, and changing the passphrase with `youpdated passphrase` makes the app request it again.
- It also locks by itself, in **Settings → Privacy → Lock Automatically**: after the Mac has gone unused for a while (no keyboard or mouse input, with time asleep included; 3 days by default), and optionally also when the screen locks.

## Multiple configs

If you use (or want to use) more than one [config](configuration.md#the-default-config), turn on **Settings → Advanced → Use multiple configs**. It's off by default, and the app shows only your default config until then.

- Each config opens in its own tab, with its own updates, follows, history, and passphrase. Close a tab to put a config away, and reopen it from the **View** menu or the **⌄** list next to the tabs. Right-click a tab to lock it, close it, or move it into its own window.
- **Combined** shows Updates and Following from all your configs at once. Locked configs are skipped until unlocked. Click a config's icon to open its tab in Following, and choose **⋯** → **Group By** → **Config** to order updates by config. While it's open, configs that aren't encrypted are checked even with their tabs closed. **Settings → View → Show Combined** hides it.
- The **⌄** list marks the open configs and can close them. Drag its rows, or the tabs, to reorder your configs: Control-1 to Control-9 open them in that order, and Control-0 opens **Combined**. **Settings → View → Config tabs show** picks what's next to a tab's name.
- **Follow in**, when you add something or import a file, picks the config it goes to. It can unlock a locked one. **New Config** makes one after you've chosen what to follow, then follows it there.
- In Settings, what's under **Only for** is for the config you pick there, and **For All Configs** is for the whole app. Control-1 to Control-9 pick the config while Settings is in front.
- **Settings → Configs** creates, renames, merges, and deletes configs, and chooses the default (marked with a star). These are the same configs the command line uses, so a rename there changes `-c NAME` too. The config named `default` can't be renamed.
- **Open at launch** and **Check while its tab is closed** can be set for each config. An encrypted config checks only while its tab is open and unlocked unless you turn the second option on. Closing its tab locks it and prevents checks.
- **Settings → Configs → Merge…**, or right-clicking a config there, can add a config's follows and history to any other config. Merging an encrypted config into one that isn't will prompt first, because what's merged can then be read without a passphrase.
- Turning the Multiple Configs setting off with other tabs open asks whether to save and close them, merge them into the default, or choose a new default.

**Lock Automatically**, **Pause**, and how the app looks apply to the whole app.

## Without a connection

When macOS has no network, checks wait, and run once you're back online if one is due. If there's a network but nothing you follow can be reached, the check doesn't count, and the app tries again after 2 minutes, then less often each time after. Both show beside the last check in Updates and on the menu bar icon, not as problems. The app only uses what macOS reports and its own checks to determine its connection.

Anything you follow while offline (**Follow Later** in +) goes under **Pending** at the top of Following, and is added when it can be looked up. Cancel one, or all of them, there. Any that can't be found stay with their errors, to retry or cancel. Files are imported immediately, and checked later.

A daily digest that can't reach any of its webhooks also waits, with its notification and command, and goes out once there's a connection. If other things can be reached but its webhooks still can't, it goes out anyway, and the webhooks are listed as problems. A digest with no webhooks goes out on time.

## Not in this version

- **Intel Macs** aren't supported.
- **The widget and Share extension** aren't included (signing restrictions).
- **Updates install when you choose.** When there's a new version (you need to follow Youpdated's GitHub repo), **Update...** shows its release notes. **Install and Relaunch** downloads it, checks it against the SHA-256 in the release, replaces the app, and opens the new version, with your updates and settings kept. The release notes are shown again after it opens, and are under **Settings → About** at any time. If Youpdated can't replace itself, such as when it isn't in a folder you can change, the download opens for you to drag over instead, and goes to the Trash once the new version runs.

Youpdated's own entry follows only the Mac app's releases. To also see the command-line tool, tick `v…` in its **Filters...**. If you followed Youpdated with 0.9.0, the entry has no filter yet, and every release will show up.

## If you also use the command line

The app and the `youpdated` command share a config and history, so what you follow in one should appear in the other.

Use version 1.0.0 or newer of the command-line tool (`youpdated --version` to check). Both read only the v1 format, and a config or history from a beta has to be migrated first (see [Upgrading to v1](configuration.md#upgrading-to-v1)). The command-line tool sends a webhook or command only the updates at its `priority:` and above, using the priorities you set in the app. It has no digest, so it ignores `digest:` and sends updates as it finds them.

## Privacy

The app has no accounts or analytics, and sends requests only to the sites your sources need. On a first launch it also follows Youpdated's GitHub repo, which is how it hears about new versions (disableable). **Settings → Advanced** can hide follow suggestions, and save errors to a local log (both off by default). See [Privacy](privacy.md) for more information.

## Reporting a problem

[Open a bug report](https://github.com/Void1-1/youpdated/issues/new?template=bug_macos.yml). It helps to include:

- The **App version** and **Engine version**, from the bottom of Settings.
- What you did, and what happened instead.
- For a source that fails, the text from **Copy Details** in the Problems list. Check it for tokens and private information first.
- For anything else, turn on **Settings → Advanced → Save diagnostic logs**, do the problematic action, and attach the file from **Show Log in Finder**. Check it first: [Privacy](privacy.md#what-each-source-contacts) for content logged.

## Remove it

1. Turn off **Start at login** in Settings.
2. Choose **Quit Youpdated** from the menu bar, and move the app from Applications to the Trash.

That leaves your data, which the command-line tool also uses. To remove that:

- **Your follows and history:** delete `~/Library/Application Support/youpdated/`. This also removes the command-line tool's config and history, named configs included.
- **The app's display settings:** run `defaults delete io.github.void1-1.Youpdated`.
- **A diagnostic log:** delete `~/Library/Logs/Youpdated/`.
- **A stored key:** delete the `Youpdated key` item in the Passwords section of Keychain Access. App 0.10 and earlier remembered the passphrase instead, in an item named `Youpdated`: delete that one too if it's there.
