# Security policy

## Supported versions

The latest release on [PyPI](https://pypi.org/project/youpdated/) and the `main` branch. This is a pre-1.0 project; fixes land in a new release rather than being backported.

## Reporting a vulnerability

Use [GitHub's private vulnerability reporting](https://github.com/Void1-1/youpdated/security/advisories/new) rather than a public issue. Please don't include tokens or credentials in the report.

Expect an acknowledgement within a week or so. This is a small project maintained in spare time and there is no guaranteed response window.

## Verifying a release

Since 0.1.1, every file on PyPI was uploaded by this repository's `release.yml`, through
[Trusted Publishing](https://docs.pypi.org/trusted-publishers/), with no API token stored anywhere. Each
of those files has a [PEP 740](https://peps.python.org/pep-0740/) attestation: a Sigstore-signed statement
that ties its SHA-256 to the workflow run and commit that built it. PyPI serves it alongside the
file, and [`pypi-attestations`](https://pypi.org/project/pypi-attestations/) checks it:

```sh
pip download youpdated==0.7.0b2 --no-deps -d dist
pipx run pypi-attestations verify pypi --repository https://github.com/Void1-1/youpdated \
    dist/youpdated-0.7.0b2-py3-none-any.whl
```

`pip hash dist/youpdated-0.7.0b2-py3-none-any.whl` prints a downloaded file's SHA-256, to compare with
the one PyPI lists for it (under **Download files**, or at `https://pypi.org/pypi/youpdated/<version>/json`).

Releases on GitHub are immutable, so a release's files can't be changed or swapped after it's published,
and GitHub attests each of them.

You can also verify a desktop app's download with the [GitHub CLI](https://cli.github.com):

```sh
gh release verify-asset app-macos-v0.11.0-beta.2 Youpdated-0.11.0-beta.2-macOS.dmg -R Void1-1/youpdated
gh release verify-asset app-windows-v0.11.0-beta.2 Youpdated-0.11.0-beta.2-Windows-x64.zip -R Void1-1/youpdated
```

Release tags are signed, and GitHub marks them **Verified**.

## What's in scope

Youpdated is a local CLI that reads public endpoints. The interesting attack surface is narrow but real:

- **Untrusted response content.** Every source parses data from a remote server. Feed titles,
  release notes, and HTML are attacker-influenced if a watched service is compromised. Anything
  that turns that content into code execution, a path outside the config/data directories, or a
  request to an unintended host is in scope. That includes `notify.command`: update fields reach
  it only as separate arguments, environment variables, and stdin, never through a shell.
- **Privacy leaks.** Youpdated promises that when `settings.privacy.proxy` is set, *every* request goes
  through it, and that nothing is sent anywhere except the configured sources and notification
  webhooks. A path that bypasses
  the proxy, leaks the config or history off the machine, or attaches identifying data to requests
  is a vulnerability, not just a bug. This includes failing *open*: if the proxy is unreachable, no
  request may fall back to a direct connection. It also includes resolving a watched hostname
  locally instead of handing it to the proxy, which would leak the whole watch list to your DNS
  resolver even though the requests themselves are proxied.
- **Credential handling.** `GITHUB_TOKEN`, `GITLAB_TOKEN`, `YOUTUBE_API_KEY`, and any `git`
  entry's `token_env:` are read from the environment and must never be written to disk, logged, or
  sent to any host other than the one they belong to, including by following a redirect. The same
  goes for headers set on a webhook. Webhook URLs carry their secret in the path and must never be
  logged or shown beyond their host.
- **`youpdated uninstall`.** It deletes files and uninstalls the package. Any way to make it remove
  something outside its own config and data directories, or uninstall anything but the running copy of
  Youpdated, is in scope.
- **Encryption at rest.** When the config or history is encrypted, the passphrase, the setup's key, and
  the decrypted contents must exist only in memory, except where the user asked for the key to be kept:
  the apps' and `youpdated keystore add`'s OS keystore entries, and a keyfile from `keystore export`. The
  passphrase itself is never kept anywhere. Anything that writes plaintext to disk, logs the passphrase
  or the key, accepts a file whose authentication tag does not verify, lets a passphrase slot's KDF
  parameters be weakened, or lets a crafted file run the KDF more than once or at a cost large enough to
  exhaust memory or CPU is in scope. So is a way to read an encrypted file's contents without the
  passphrase or the key, a key that still opens files after `youpdated passphrase` made a new one, or
  the key reaching a command Youpdated runs.

## What's out of scope

- A watched service returning wrong or malicious data that is merely displayed as text. Report
  it as a bug if the output is mangled.
- Rate limiting or blocking by an upstream service (YouTube's feed does this intermittently by
  design: see [docs/troubleshooting.md](docs/troubleshooting.md)).
- Requiring a proxy or Tor to be running. Youpdated does not start or manage one.
- Anything reachable while Youpdated is running with an unlocked setup: the key is in the process's
  memory by necessity, and `YOUPDATED_PASSPHRASE` and `YOUPDATED_KEYFILE` are readable by other
  processes of the same user. So is the OS keystore entry, to whatever extent the OS allows it.
  Encryption at rest protects the files, not a live session.
- Someone who can write the encrypted files making them unreadable (the apps then ask for the
  passphrase again), or putting back an older copy. There is no rollback protection.
- Plaintext left in free space by `youpdated encrypt`. It overwrites the file; recovering the old
  blocks from the underlying device is out of scope, and not something a userspace tool can
  reliably prevent on modern storage.
- File permissions on Windows. The `0600` mode requested when writing is a POSIX concept; Windows
  ignores it and applies the ACL inherited from the containing directory. The default
  `%LOCALAPPDATA%` location is already user-scoped, but a `--config` or `--state` path in a shared
  directory is not. Restricting an ACL needs `pywin32` or shelling out to `icacls`, which this
  project does not depend on. The file contents stay encrypted either way.
- Vulnerabilities in dependencies with no exploitable path through this code. Report those upstream;
  Dependabot tracks version bumps here.
