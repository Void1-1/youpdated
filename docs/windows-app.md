# Youpdated for Windows (beta)

Youpdated for Windows lives in your notification area (system tray), and tells you when the things you follow have updates automatically. It's an early test version, so expect rough edges and please [report any issues](#reporting-a-problem).

It needs Windows 10 22H2 or Windows 11. It's built for x64 PCs, and Arm PCs run it through Windows' x64 emulation. Python isn't required.

<!-- site-only
[:fontawesome-brands-windows: Download Latest (v{windows-version})](https://github.com/Void1-1/youpdated/releases/download/app-windows-v{windows-version}/Youpdated-{windows-version}-Windows-x64.zip){ .md-button .md-button--primary }
-->

## Install

1. Download `Youpdated-<version>-Windows-x64.zip` from the newest Windows release on the [releases page](https://github.com/Void1-1/youpdated/releases). The newest release listed may be for the command-line tool, so look for a tag starting with `app-windows-v`.
   <!-- site-only
   Or use the download button above.
   -->
2. Right-click the zip, choose **Extract All**, and move the `Youpdated` folder somewhere it can stay, such as `%LOCALAPPDATA%\Programs`. Starting when you sign in and `youpdated://` links point at this copy, so don't run it from inside the zip or from Downloads.
3. Open `Youpdated.exe` in that folder. Windows might say it protected your PC, because the app isn't signed. Click **More info**, then **Run anyway**.

To check that your download is the published (and open source) one, compare its checksum with the one in the release notes, in PowerShell:

```powershell
Get-FileHash ~\Downloads\Youpdated-<version>-Windows-x64.zip
```

Closing the window keeps Youpdated running. Look for the bell in the notification area; it may be under the **^** arrow at first. The app offers to add itself to the Start menu.

## Things to try

- Follow something: paste a link or a name into +, or paste with a link copied.
- Get a notification, and try its buttons.
- Give targets different priorities, and set a daily digest in Settings.
- Right-click something you follow and choose **Filters...** to see only some of its versions.
- Add a webhook or command in **Settings → Notifications**, and use **Send test** before saving.
- Turn on **Start Youpdated when you sign in**, then sign out and back in.
- Right-click Youpdated on the taskbar for **Check now** and **Add**.
- Open a `youpdated://add?url=<link>` link from your browser.
- Turn on **Settings → View → Show Add to Youpdated buttons**, and an update whose notes link to something to follow will have a Follow button for it.
- Encrypt your setup in **Settings → Privacy → Encryption → Turn on encryption...**, and try **Remember on this computer**. It keeps the setup's key in Credential Manager, not the passphrase. **Change passphrase...** and **Turn off encryption...** are there too, and prompt for the current passphrase.
- With an encrypted setup, choose **Lock Youpdated** (Ctrl+Shift+L, or from **...** or the notification area icon). The window hides your updates and what you follow, checks stop, and the engine forgets the setup's key until you type the passphrase again, even when the key is stored with **Remember on this computer**.
- It can also lock automatically, in **Settings → Privacy**: after the PC has gone unused for a while (**Lock when unused for**: no keyboard, mouse, or touch input, with time asleep included; off by default), and optionally can lock when Windows does (**Lock when Windows locks**: Windows+L, the screen saver, or switching users).

## Multiple configs

If you use (or want to use) more than one [config](configuration.md#the-default-config), turn on **Settings → Advanced → Use multiple configs**. It's off by default, and the app shows only your default config until then.

- Each config opens in its own tab, with its own updates, follows, history, and passphrase. Close a tab (Ctrl+W) to put a config away, and reopen it from the **⌄** list next to the tabs. Right-click a tab to lock or close it.
- **Combined** shows Updates and Following from all your configs at once. Locked configs are skipped until unlocked. Click a config's icon to open its tab, and choose **...** → **Group by** → **Config** to order updates by config. **Settings → View → Show Combined** hides it.
- The **⌄** list marks the open configs and can close them. Drag its rows, or the tabs, to reorder your configs: Alt+1 to Alt+9 open them in that order, and Alt+0 opens **Combined**. Ctrl+Tab goes to the next tab. **Settings → View → Config tabs show** picks what's next to a tab's name.
- **Follow in**, when you add something or import a file, picks the config it goes to. It can unlock a locked one. **New config** makes one after you've chosen what to follow, then follows it there.
- In Settings, what's under **Only for** is for the config you pick there, and **For all configs** is for the whole app.
- **Settings → Configs** creates, renames, merges, and deletes configs, and chooses the default (marked with a star). These are the same configs the command line uses, so a rename there changes `-c NAME` too. The config named `default` can't be renamed.
- **Open at launch** and **Check while its tab is closed** can be set for each config. An encrypted config checks only while its tab is open and unlocked unless you turn the second option on. Closing its tab locks it and prevents checks.
- **Merge...**, on a config in **Settings → Configs**, adds its follows and history to any other config. Merging an encrypted config into one that isn't will prompt first, because what's merged can then be read without a passphrase.
- Turning the setting off with other tabs open asks whether to save and close them, merge them into the default, or choose a new default.

Automatic locking, **Pause**, and how the app looks apply to the whole app.

## Without a connection

When Windows has no network, checks wait, and run once you're back online if one is due. If there's a network but nothing you follow can be reached, the check doesn't count, and the app tries again after 2 minutes, then less often each time after. Both show beside the last check in Updates and on the notification area icon, not as problems. The app only uses what Windows reports and its own checks to determine its connection.

Anything you follow while offline (**Follow later** in +) goes under **Pending** at the top of Following, and is added when it can be looked up. Cancel one, or all of them, there. Any that can't be found stay with their errors, to retry or cancel. Files are imported immediately, and checked later.

A daily digest that can't reach any of its webhooks also waits, with its notification and command, and goes out once there's a connection. If other things can be reached but its webhooks still can't, it goes out anyway, and the webhooks are listed as problems. A digest with no webhooks goes out on time.

## Not in this version

- **Updates install when you choose.** When there's a new version (you need to follow Youpdated's GitHub repo), **Update...** shows its release notes. **Install and Restart** downloads the zip, checks it against the SHA-256 in the release, swaps it in for your `Youpdated` folder, and starts the new version, with your updates and settings kept. The release notes are shown again after it starts, and are under **Settings → About** at any time. If Youpdated can't change the folder it's in (such as under Program Files), the zip goes to your Downloads folder for you to replace the files with, and is deleted once the new version runs.
- **No notifications while running as administrator.** Windows might not show notifications from an app running as administrator, which is every app if User Account Control is turned off.
- **No installer.** The app is a folder you keep and run from.

Youpdated's own entry follows only the Windows app's releases. To see the command-line tool also, tick `v…` in its **Filters...**. If you followed Youpdated with 0.9.0, the entry has no filter yet, and every release shows up.

## If you also use the command line

The app and the `youpdated` command share a config and history, so what you follow in one should appear in the other.

Use version 1.0.0 or newer of the command-line tool (`youpdated --version` to check). Both read only the v1 format, and a config or history from a beta has to be migrated first (see [Upgrading to v1](configuration.md#upgrading-to-v1)). The command-line tool sends a webhook or command only the updates at its `priority:` and above, using the priorities you set in the app. It has no digest, so it ignores `digest:` and sends updates as it finds them.

## Privacy

The app has no accounts or analytics, and sends requests only to the sites your sources need. On a first launch it also offers to follow Youpdated's GitHub repo, which is how it hears about new versions. Under advanced settings there are also options to hide suggestions to follow it, and to log errors locally for bug reporting, both off by default. See [Privacy](privacy.md) for more information.

## Reporting a problem

[Open a bug report](https://github.com/Void1-1/youpdated/issues/new?template=bug_windows.yml). It helps to include:

- The **Version** and **Engine** lines from About, at the bottom of Settings.
- What you did, and what happened instead.
- For a source that fails, the text from **Copy Details** in the Problems list. Check it for tokens and private information first.
- For anything else, turn on **Settings → Advanced → Save diagnostic logs**, make it happen again, and attach the file from **Show the log file**. Check it first: [Privacy](privacy.md#what-each-source-contacts) lists what it holds.

## Remove it

1. In Settings, choose **Remove Youpdated from this PC**. That stops it starting when you sign in, and removes `youpdated://` links, notifications, the Start menu shortcut, and any stored key. You can have it delete your follows and history too.
2. Delete the `Youpdated` folder.

Your follows and history, if you kept them, are in `%LOCALAPPDATA%\youpdated`, shared with the command-line tool. Named configs are stored there too.
