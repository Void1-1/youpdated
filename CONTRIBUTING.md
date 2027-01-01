# Contributing

Thanks for looking. This is a small project with a few constraints.

## The constraints

These are the reasons the tool exists, so a change that breaks one needs a strong argument:

1. **No accounts, no required API keys.** Every source works unauthenticated. Keys are read from the environment when present, only to raise rate limits, and are never written to disk.
2. **Nothing leaves the machine** except requests to the sources the user configured. No telemetry, no crash reporting, no update checks for Youpdated itself. Youpdated never checks for *its own* updates on its own initiative. A program using it [as a library](docs/library.md) that asks it to check that program's own releases has configured that source itself, so that's allowed.
3. **One HTTP path.** Every request goes through `client.get()` in [youpdated/http.py](youpdated/http.py). A service with no HTTP API for what's needed may use `client.websocket()` from the same client, which applies the proxy and paces each message like a request. Currently only Steam's builds use the websocket, as Steam gives them only to a logged-on client.
4. **Files stay in the platform's config and data directories.** Nowhere else. As a library, Youpdated reads and writes only the paths the calling program gives it, and nothing when it gives none.

## Setting up

```sh
git clone https://github.com/Void1-1/youpdated
cd youpdated
python3 -m venv .venv
.venv/bin/pip install ".[dev]"
PYTHONPATH=$PWD .venv/bin/python -m pytest
```

`PYTHONPATH=$PWD` makes your working tree take effect without reinstalling. On Windows: `$env:PYTHONPATH=$PWD; .venv\Scripts\python -m pytest`.

Run the CLI from your working tree:

```sh
PYTHONPATH=$PWD .venv/bin/python -m youpdated check --test -v
```

The install also puts a `youpdated` command at `.venv/bin/youpdated` on macOS/Linux and `.venv\Scripts\youpdated.exe` on Windows. It runs the code as of the last install, so reinstall with `.venv/bin/pip install .` after changing source code. Call it by that full path, or put the directory on your `PATH`:

```sh
export PATH="$PWD/.venv/bin:$PATH"           # macOS / Linux
```

```powershell
$env:PATH = "$PWD\.venv\Scripts;$env:PATH"   # Windows
```

A `youpdated.yaml` at the root of the checkout is picked up from any directory, so a development config can live there.

## Sending a change

Issues labeled `good first issue` are for a first contribution here: take one at a time, and comment on the issue before you start.

`main` requires a pull request with passing CI:

```sh
git switch -c my-change
# work, commit
git push -u origin my-change
gh pr create --fill
```

CI runs the suite on Linux, macOS, and Windows across Python 3.11–3.14. All 13 jobs must be green, along with the `skip-actions label` check, and the branch must be up to date with `main`. A maintainer's approval is required.

Every commit on `main` must be [verified](https://docs.github.com/en/authentication/managing-commit-signature-verification/about-commit-signature-verification) (signed with GPG, SSH, or S/MIME), so a PR with an unsigned commit can't be merged. With signing set up (`git config commit.gpgsign true`), `git rebase -S` onto the latest `main` signs a branch's commits; then force-push. To have `git push` refuse unsigned commits and tags before GitHub does, turn on the repository's hook with `git config core.hooksPath .githooks`. The hook also runs the CI checks for the files your new commits change, using the same rules as the workflows, so a change only to the docs site skips the Python ones. Those checks are the Python, youpdated-scanning, and examples suites, the [lint and type check](#tests), the package build with `twine check`, a smoke test of the installed command (in a throwaway home, and not on Windows), the docs site build and link check, the macOS app's tests and Xcode build, and the Windows app's Core tests (its app build only on Windows). It runs them against the pushed commit in a worktree under `.git/`, so uncommitted edits don't count. The package build and smoke test install from PyPI, as CI does, so they need a network connection and `.venv/bin/pip install ".[dev,publish]"`. Suites whose toolchain you don't have are skipped with a note. `YOUPDATED_SKIP_TESTS=1 git push` skips the tests but still checks signatures, and `git push --no-verify` skips both.

To open a PR before it's ready without running CI on every push, add the `skip-actions` label. CI is skipped while it's on, and the PR can't be merged. Remove the label to run CI.

A bot checks issues and PRs from people without write access. It comments, and can label the issue or PR `needs template`, when the description skips a section of the [PR template](.github/PULL_REQUEST_TEMPLATE.md) or an issue leaves a required field of its form empty. Editing the issue or PR reruns it. It can also label PRs `security review` and mention a maintainer when the change is very large or touches something sensitive, and it closes the PR when the change does something an ordinary contribution never needs, such as changing a workflow. A maintainer can reopen it. The bot is [Bellpull](https://github.com/Void1-1/bellpull), and this repository's rules are in [`.github/bellpull.yml`](.github/bellpull.yml). To run its checks on your PR again, comment `/bellpull check`.

The same bot assigns you the issues your PR closes if nobody has them yet. GitHub only allows that once you've commented on the issue, so if you haven't, the bot will ask you to comment on the issue, and assigns you when you reply. If an issue is already closed or assigned to someone else, the bot says so on the PR.

A PR is labeled `stale`, with a comment that mentions you, after a week without an answer to a maintainer's review, a week with `needs template` or `needs signing` still on it, or a month without any activity. Pushing, replying, or editing the PR takes the label off, and nothing is closed for being stale. If it was a maintainer's turn, the comment mentions them too. A maintainer can add the `on hold` label to a PR that's waiting on purpose, so it's never marked.

The bot comments when your PR has conflicts with `main`. A maintainer can also have it keep your PR up to date, which adds the `auto update` label: whenever `main` changes, the bot merges it into your branch, so pull before you push again. To stop that, comment `/bellpull stop-updates`. If your PR comes from a fork, it only works with **Allow edits by maintainers** ticked. Nothing is updated while the PR is `on hold` or has conflicts.

GitHub often runs short of macOS runners, and cancels a job that has waited too long for one. That isn't your PR's fault, and there's nothing you need to do: once a maintainer has started or approved the run, the bot restarts it right away, then after 30 minutes, then after an hour. If there's still no runner, it comments and leaves the rest to a maintainer.

## Tests

The suite is **fully offline**. `respx` intercepts HTTP and fails on any unmocked request, so a green run proves the parsers work rather than that the network happened to be up. Keep it that way: capture a real payload into [tests/fixtures/](tests/fixtures/) and test against that.

```sh
curl -s https://example.com/api/thing -o tests/fixtures/thing.json
```

Trim large fixtures to the part that matters.

CI also runs `ruff check` and `pyright`, set up in [pyproject.toml](pyproject.toml). Ruff looks only for mistakes, such as unused names, and not style. To run them yourself:

```sh
.venv/bin/pip install ".[dev,keyring,publish,lint]"
.venv/bin/ruff check && .venv/bin/pyright --pythonpath .venv/bin/python
```

The scanners in [scanning/](scanning/) have their own suite, run against captured listings, manifests, and plists in [scanning/tests/fixtures/](scanning/tests/fixtures/): `pip install --no-deps ./scanning`, then `python -m pytest scanning/tests`. CI runs that suite, and the `youpdated scan` smoke test, only on PRs and pushes that change `scanning/` or the youpdated code it relies on, listed in [tests.yml](.github/workflows/tests.yml) (scheduled and release runs always include it). Trim captures to a few generic entries before committing.

## Docs

The pages in [docs/](docs/) must be readable on GitHub and are also built into the docs site with [Zensical](https://zensical.org), set up in [zensical.toml](zensical.toml). Its home page and a few other pages show root files (README.md, CHANGELOG.md, this file, ...), so edit those, not their stand-ins in docs/. Pages have no front matter, which GitHub would show as a table: a page's tags go at the end of zensical.toml. To preview it as you edit:

```sh
python3 -m venv .venv-docs
.venv-docs/bin/pip install -r website/requirements.txt
.venv-docs/bin/python -m zensical serve      # http://localhost:8000/youpdated/
```

Before sending a change, build it and check every link: `.venv-docs/bin/python -m zensical build --strict && python3 website/check_links.py`. CI runs this, and the check also fails if a page loads anything from another host. The site is published once a CLI release is on PyPI, and again when an app release is, for the download buttons. Pre-releases don't publish it.

News posts (docs/blog/posts/, one file each) and the banner at the top of every page (overrides/announcement.html) are published from main as soon as they are pushed, on top of the released docs. Posts have front matter, unlike other pages (except docs/add.md, which is only for the site): a `date:` and a `title:`. [docs/blog/index.md](docs/blog/index.md) has an example.

## Adding a source

Read [ADDING_SOURCES.md](ADDING_SOURCES.md), it builds a complete working source.

TLDR: implement `targets()` and `fetch()` from the protocol in [youpdated/sources/base.py](youpdated/sources/base.py), decorate the class with `@register`, and import it in [youpdated/sources/\_\_init\_\_.py](youpdated/sources/__init__.py). Reuse `entry_fields()` so your source accepts both the bare-value and mapping config shapes, and `parse_feed()` from [youpdated/sources/feed.py](youpdated/sources/feed.py) if the upstream is RSS/Atom. Third-party packages can register a source through a `youpdated.sources` entry point instead, without modifying this repo.

## Building a release

Publishing is done by [.github/workflows/release.yml](.github/workflows/release.yml) when a GitHub Release tagged `v*` is published. It runs the full test matrix, builds, checks the tag matches the version in `pyproject.toml`, installs the built wheel to make sure it runs, and uploads to PyPI through trusted publishing. No PyPI token is stored.

1. Bump `version` in `pyproject.toml` and add the matching `CHANGELOG.md` entry in the same commit.
   **A version is permanent:** PyPI refuses to replace an existing version even after a delete.
2. Optionally check the build locally first:

   ```sh
   .venv/bin/pip install ".[publish]"
   rm -rf dist build *.egg-info
   .venv/bin/python -m build          # -> dist/*.whl and dist/*.tar.gz
   .venv/bin/twine check dist/*       # metadata and README render check
   ```

   Running the workflow by hand (`workflow_dispatch`) with `dry_run` on does the same in CI without uploading.
3. Once that commit is on `main`, create a **signed** tag, verify it, and push it:

   ```sh
   git tag -s v0.4.0 -m "v0.4.0"
   git verify-tag v0.4.0
   git push origin v0.4.0
   ```

4. Publish the release from that tag. `--verify-tag` aborts rather than letting `gh` create an unsigned tag of its own:

   ```sh
   gh release create v0.4.0 --verify-tag --notes-from-tag
   ```

### youpdated-scanning

[scanning/](scanning/) is its own PyPI package, `youpdated-scanning`, with its own version in `scanning/pyproject.toml` and `__version__` in `scanning/youpdated_scanning/__init__.py`. [.github/workflows/scanning-release.yml](.github/workflows/scanning-release.yml) publishes it from a GitHub Release tagged `scanning-v<version>`. Its wheel is installed with `youpdated` from PyPI before uploading, so release the `youpdated` version required first.

```sh
git tag -s scanning-v0.2.0 -m "youpdated-scanning 0.2.0"
git verify-tag scanning-v0.2.0
git push origin scanning-v0.2.0
gh release create scanning-v0.2.0 --verify-tag --notes-from-tag --latest=false
```

`--latest=false` keeps the CLI's release as the repo's latest. The `pypi` environment has to allow `scanning-v*` tags, and PyPI needs a trusted publisher for `youpdated-scanning` naming `scanning-release.yml` and the `pypi` environment.

For both packages, a beta uses PEP 440's spelling in `pyproject.toml`, `__version__`, and the tag (`0.7.0b1`, tagged `v0.7.0b1`), because `release.yml` compares the tag to `pyproject.toml` as text. Add `--prerelease` to `gh release create`: it will still go to PyPI, where pip and pipx skip it unless asked with `--pre`.

## Style

Match the surrounding code rather than a style guide, but generally:

- Type annotations throughout, with `from __future__ import annotations`
- Comments should explain why, especially where the code looks odd because an upstream service is odd.
  The Brave source reads the REST API instead of the atom feed for a reason and that reason is a comment.
- Errors that reach the user name the offending value and say what was expected
- A source raises on genuine failure: the runner catches it and reports without killing the run and returns `[]` when it's working but has nothing to report

## Reporting things

Issue templates cover bugs, feature requests, and new-source requests. Questions and loose ideas go in [Discussions](https://github.com/Void1-1/youpdated/discussions). For security, see [SECURITY.md](SECURITY.md) and use private vulnerability reporting rather than a public issue.

## Use of AI

If you want to use AI to aid in your coding when contributing here (but not to fully replace you as a developer), that's fine, just actually read it's output before submitting anything. No bloat or bad code is a goal you need to try to keep to.

Also, if you could acknowledge what AI did, that would be great!

Maintainers reserve the right to decline code at any time if they determine the code to be unreviewed AI slop.
