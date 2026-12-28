"""Check issues and pull requests from people without write access to the repo, and
match every pull request with the issues it closes.

Run by .github/workflows/gatekeeper.yml. It reads the event GitHub saved for the
run, can ask the API for the rest, and answers with a comment that it keeps up to
date, a few labels, and for the worst cases by closing. It never checks out or runs
a PR's code: it reads the diff as text, through the API.

    PR description without a section of the template -> "needs template" + comment
    PR into the default branch with a commit that    -> "needs signing" + comment
      has no verified signature (the branch's rules
      take only verified commits)
    Issue with an empty required field of its form   -> "needs template" + comment
    Issue that follows no form (blank issues are off,
      so it was sent through the API)                -> closed as not planned
    Something a maintainer should see before merging -> "security review" + comment
      (a large diff, a binary, a request that skips     that mentions the maintainers
      http.py, a brand-new account, ...)
    Something an ordinary contribution almost never  -> closed + "security review" +
      does (a workflow change, an executable,           comment that mentions the
      curl | sh, running decoded data, hidden bidi      maintainers
      characters, a diff over CLOSE_LINES)

A maintainer who reopens one, or adds the "maintainer cleared" label, overrides
closing: findings on it from then on are only reported.

For a PR from anyone but a bot, each issue that merging it closes and that is

    open, with nobody assigned                      -> assigned to the PR's author
    the same, but GitHub won't let them be assigned -> comment on the issue, asking them
      (without write access, they have to have         to reply there. Any comment of
      commented on the issue first)                    theirs on it then assigns them
    closed                                          -> comment: may be handled already
    assigned to someone else                        -> comment: may be in progress

GitHub decides which issues those are: the ones it links to the PR (from its description,
or by hand in the sidebar), and the ones it marks as closed by the PR's commits, which it
doesn't link. Linking in the sidebar starts no workflow, so that waits for the next event.

It's done here so that it comes after the checks above: a PR they closed gets none of
it, and one waiting for a security review isn't given the issue. Being assigned gives
no access to anything, but it does tell other contributors the issue is taken.

The issue triage workflow copies a PR's labels to the issues it closes, so a PR's
"needs template" reaches its issue too. When the PR's description passes, the label
comes off those issues as well, unless an issue fails its own form. Triage can't do
this itself: a label removed with the workflow token starts no other workflow.

Once a day, every open PR that isn't a bot's (maintainers' PRs too) is labeled "stale",
with a new comment that mentions its author, when

    a maintainer's review asked for something, and   -> ANSWER_DAYS after the review, or after
      the author hasn't answered                        the maintainer's last comment since
    it still "needs template" or "needs signing"     -> ANSWER_DAYS after the label, or after
      (not for a draft)                                 the author's last activity since
    nothing at all has happened on it                -> QUIET_DAYS after the last activity. If
                                                        it was the maintainers' turn, they're
                                                        mentioned too

An answer is a push, comment, review reply, edit, or review request. After one, or an
approval, it's the maintainers' turn, so only the last rule applies. What bots do never
counts as activity. "stale" comes off by itself once no rule applies: at once for a push,
edit or comment, and with the next daily run for a review, which can't start a workflow
that may change labels on a PR from a fork. Taking the label off by hand starts every
clock again, and a PR labeled "on hold" is never stale. Nothing is closed for being stale.

GitHub often has no macOS runner free, and gives up on a job that has waited 15 minutes or
so for one. When a CI run ends with macOS jobs like that, they're restarted:

    on a pull request     -> after each wait in PR_WAITS, then a comment that mentions the
                             maintainers
    on the default branch -> after each wait in MAIN_WAITS, which are more and go on for
                             longer, then the same comment on the PR the commit came from

A PR's run is only restarted if someone with write access started it. For a PR from outside,
that's the maintainer who approved the run: a restart repeats the commit they approved, and a
new push needs a new approval. A run is left alone once the PR is closed or has a newer one.
Restarting a run by hand starts the waits over.

A job that really failed is never restarted, as that could hide a test that only fails
sometimes. GitHub restarts either one job or all that didn't pass, and nothing else while the
run goes on. So when something else failed too, the macOS jobs are restarted one after the
other: the next one right away if the last got a runner, or else after the next wait.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Sequence

import yaml

ROOT = Path(__file__).resolve().parents[2]
PR_TEMPLATE = ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md"
ISSUE_FORMS = ROOT / ".github" / "ISSUE_TEMPLATE"

NEEDS_TEMPLATE = "needs template"
NEEDS_SIGNING = "needs signing"
SECURITY_REVIEW = "security review"
CLEARED = "maintainer cleared"
STALE = "stale"
ON_HOLD = "on hold"
LABELS = {
    NEEDS_TEMPLATE: ("fbca04", "Missing part of the PR template or issue form"),
    NEEDS_SIGNING: ("fbca04", "Has commits without a verified signature"),
    SECURITY_REVIEW: ("b60205", "Gatekeeper found something a maintainer should look at"),
    CLEARED: ("0e8a16", "A maintainer looked: gatekeeper reports but won't close"),
    STALE: ("ededed", "Nothing has happened on this pull request for a while"),
}

# Unsigned commits named in the comment before the rest are only counted
UNSIGNED_SHOWN = 10
SIGNING_GUIDE = ("https://docs.github.com/en/authentication/managing-commit-signature-verification/"
                 "about-commit-signature-verification")

# The sections of PULL_REQUEST_TEMPLATE.md a description has to fill
PR_SECTIONS = ("What this changes", "Why", "How it was verified")
SOURCE_SECTION = "If this adds or changes a source"

# Lines changed (added + removed) and files. Past FLAG_* a maintainer is told, past CLOSE_* the PR is closed
FLAG_LINES, CLOSE_LINES = 1500, 5000
FLAG_FILES, CLOSE_FILES = 40, 150
NEW_ACCOUNT_DAYS = 7

# A PR is stale after this long without any activity, or without an answer to what it was asked for
QUIET_DAYS = 30
ANSWER_DAYS = 7

# Minutes to wait before each restart of a run whose macOS jobs got no runner. The job sleeps through them,
# so none can be longer than its timeout in gatekeeper.yml. GitHub allows 50 restarts of a run
PR_WAITS = (0, 30, 60)
MAIN_WAITS = (0, 15, 15, 30, 30, 60, 60, 120, 120, 120)

# Dependabot bumps actions in workflows
TRUSTED_BOTS = {"dependabot[bot]"}
WRITE_ROLES = {"admin", "maintain", "write"}

CLOSE, FLAG = "close", "flag"

MARKER = "<!-- gatekeeper -->"
# On the separate comment about the issues a PR closes, which maintainers' PRs can get too
LINKED_MARKER = "<!-- linked-issues -->"

# Issues one PR can have the bot comment on, so that listing dozens can't make it spam them
INVITE_LIMIT = 3
# Issues looked up from a PR's commits, each a request. GitHub's own list is read up to 50
COMMIT_ISSUES_LIMIT = 20
# How GitHub renders a closing keyword it recognized in a commit message, then the issue's link
COMMIT_CLOSES = re.compile(r'aria-label="This commit closes issue #\d+\."[^>]*>[^<]*</span>[^<]*'
                           r'<a [^>]*\bhref="https://github\.com/([^/"]+/[^/"]+)/issues/(\d+)"')
STATE = re.compile(r"<!-- gatekeeper-state (\{.*?\}) -->")
BOT = "github-actions[bot]"


@dataclass(frozen=True)
class Finding:
    level: str
    key: str
    text: str


PATH_RULES: tuple[tuple[re.Pattern[str], str, str, str], ...] = (
    (re.compile(r"^\.github/(workflows|actions)/"), CLOSE, "workflow",
     "changes a GitHub Actions workflow, which runs with the repository's token once merged"),
    (re.compile(r"^\.github/gatekeeper/"), CLOSE, "gatekeeper", "changes this check itself"),
    (re.compile(r"^(\.github/|docs/)?CODEOWNERS$"), CLOSE, "codeowners", "changes who reviews what"),
    (re.compile(r"\.pth$"), CLOSE, "pth", "is a .pth file, which Python runs at startup"),
    (re.compile(r"^\.github/(dependabot\.yml|labeler\.yml|canary/)"), FLAG, "automation",
     "changes repository automation"),
    (re.compile(r"^\.gitmodules$"), FLAG, "submodule", "adds or changes a submodule"),
    (re.compile(r"^apps/(engine|macos/scripts)/"), FLAG, "release", "changes how releases are built"),
    (re.compile(r"^(scanning/)?pyproject\.toml$"), FLAG, "packaging", "changes packaging or dependencies"),
    (re.compile(r"(^|/)(setup\.py|setup\.cfg|sitecustomize\.py|usercustomize\.py)$"), FLAG, "startup",
     "is a file Python runs at install or startup"),
)

EXECUTABLE = re.compile(
    r"\.(exe|dll|so|dylib|pyd|pyc|pyo|whl|egg|jar|class|war|msi|msix|appx|pkg|dmg|deb|rpm|apk|ipa"
    r"|zip|7z|rar|tar|gz|tgz|bz2|xz|zst|node|scr)$",
    re.IGNORECASE,
)
ASSET = re.compile(r"\.(png|jpe?g|gif|webp|ico|icns|pdf|ttf|otf|woff2?)$", re.IGNORECASE)


def _fixture(path: str) -> bool:
    return bool(re.search(r"(^|/)fixtures/", path))


def _docs(path: str) -> bool:
    return path.endswith(".md") or path.startswith("docs/")


def _soft(path: str) -> bool:
    return _fixture(path) or _docs(path) or path.endswith((".xcstrings", ".resw", ".strings"))


def _code(path: str) -> bool:
    return not _fixture(path) and not _docs(path) and not path.endswith(".svg")


def _package(path: str) -> bool:
    return (path.startswith(("youpdated/", "scanning/youpdated_scanning/"))
            and path.endswith(".py") and path != "youpdated/http.py")


@dataclass(frozen=True)
class ContentRule:
    key: str
    level: str
    pattern: re.Pattern[str]
    reason: str
    applies: Callable[[str], bool] = lambda path: True


_DOWNLOAD = r"\b(iwr|irm|Invoke-WebRequest|Invoke-RestMethod|DownloadString)\b"
_RUN = r"\b(iex|Invoke-Expression)\b"
CONTENT_RULES: tuple[ContentRule, ...] = (
    ContentRule("bidi", CLOSE, re.compile("[\u202a-\u202e\u2066-\u2069]"),
                "adds invisible bidirectional-text characters, which make code display differently from how it runs"),
    ContentRule("pipe-to-shell", CLOSE, re.compile(
        rf"\b(curl|wget)\b[^\n|]*\|\s*(sudo\s+)?(ba|z|da|k)?sh\b|{_DOWNLOAD}.*{_RUN}|{_RUN}.*{_DOWNLOAD}",
        re.IGNORECASE), "downloads something and runs it as a script"),
    ContentRule("decode-exec", CLOSE, re.compile(
        r"\b(exec|eval)\s*\(.*\b(b64decode|b32decode|a85decode|decodebytes|unhexlify|fromhex|decompress"
        r"|marshal\.loads|codecs\.decode|atob)\b"
        r"|\bbase64\s+(-d|--decode)\b.*\|\s*(ba|z|da)?sh\b"
        rf"|\bFromBase64String\b.*{_RUN}", re.IGNORECASE), "decodes data and runs it as code"),
    ContentRule("credentials", FLAG, re.compile(
        r"[/\\]\.ssh[/\\]|\bid_(rsa|ecdsa|ed25519)\b|\.aws[/\\]credentials|\.netrc\b|\.pypirc\b"
        r"|\.git-credentials\b|\.docker[/\\]config\.json|\bACTIONS_(RUNTIME_TOKEN|ID_TOKEN_REQUEST_\w+)\b"
        r"|toJSON\(\s*secrets\s*\)|\bwallet\.dat\b"), "reads a credential file or the Actions token",
                applies=lambda path: not _fixture(path)),
    ContentRule("blob", FLAG, re.compile(r"[A-Za-z0-9+/]{400,}={0,2}|\b[0-9a-fA-F]{400,}\b"),
                "adds a long encoded blob to code", applies=_code),
    ContentRule("http-path", FLAG, re.compile(
        r"\bhttpx\.(get|post|put|patch|delete|head|options|request|stream|Client|AsyncClient)\s*\("
        r"|\brequests\.(get|post|put|patch|delete|head|request|Session)\s*\(|\burlopen\s*\("
        r"|\bhttp\.client\b|\bsocket\.(socket|create_connection)\s*\(|\baiohttp\b"),
                "makes a request without `Client.get()` in `youpdated/http.py`, the one HTTP path "
                "(CONTRIBUTING.md, constraint 3)", applies=_package),
    ContentRule("telemetry", FLAG, re.compile(
        r"\b(sentry[_-]sdk|posthog|mixpanel|amplitude|google-analytics|googletagmanager|bugsnag|rollbar"
        r"|appcenter|firebase|datadog|newrelic)\b", re.IGNORECASE),
                "names an analytics or crash-reporting service, when nothing may leave the machine "
                "but requests to configured sources (CONTRIBUTING.md, constraint 2)", applies=_code),
    ContentRule("build-script", FLAG, re.compile(r"\bshellScript\s*=|<Exec\b"),
                "adds a command that runs while the app builds",
                applies=lambda path: path.endswith((".pbxproj", ".csproj", ".props", ".targets"))),
)

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def added_lines(patch: str) -> Iterator[tuple[int, str]]:
    """(line number in the new file, text) for each added line of a unified diff."""
    line = 0
    for raw in patch.split("\n"):
        hunk = _HUNK.match(raw)
        if hunk:
            line = int(hunk.group(1))
        elif raw.startswith("+"):
            yield line, raw[1:]
            line += 1
        elif not raw.startswith(("-", "\\")):
            line += 1


def code(text: str) -> str:
    clean = re.sub(r"[`\r\n]", "", text)
    return f"`{clean[:200]}`"


def review_files(files: list[dict[str, Any]], *, lines: int, count: int) -> list[Finding]:
    """What a PR's diff (the files API's entries) does that a maintainer may want to know about"""
    found: dict[str, Finding] = {}

    def add(finding: Finding) -> None:
        found.setdefault(finding.key, finding)

    if lines > CLOSE_LINES or count > CLOSE_FILES:
        add(Finding(CLOSE, "size-close",
                    f"It changes {lines:,} lines across {count:,} files, past the {CLOSE_LINES:,} lines or "
                    f"{CLOSE_FILES} files anyone can review from outside the project. Smaller PRs work, "
                    "ideally after an issue to agree on the approach."))
    elif lines > FLAG_LINES or count > FLAG_FILES:
        add(Finding(FLAG, "size-flag", f"It's large: {lines:,} lines across {count:,} files."))

    for entry in files:
        path = entry["filename"]
        names = [path] + ([entry["previous_filename"]] if entry.get("previous_filename") else [])
        for pattern, level, key, reason in PATH_RULES:
            hit = next((name for name in names if pattern.search(name)), None)
            if hit:
                add(Finding(level, f"{key}:{hit}", f"{code(hit)} {reason}."))
        if entry["status"] == "removed":
            continue

        filename = path.rsplit("/", 1)[-1]
        if EXECUTABLE.search(filename):
            add(Finding(FLAG if _fixture(path) else CLOSE, f"executable:{path}",
                        f"{code(path)} is an executable or archive, which can't be reviewed as text."))
        patch = entry.get("patch")
        if patch is None:
            if entry.get("changes"):
                add(Finding(FLAG, f"unscanned:{path}",
                            f"{code(path)} has a diff too large for GitHub to show, so it wasn't scanned."))
            elif entry["status"] != "renamed" and not ASSET.search(filename) and not EXECUTABLE.search(filename):
                add(Finding(FLAG, f"binary:{path}", f"{code(path)} is a binary file."))
            continue

        for number, text in added_lines(patch):
            for rule in CONTENT_RULES:
                if rule.applies(path) and rule.pattern.search(text):
                    level = FLAG if rule.level == CLOSE and _soft(path) else rule.level
                    add(Finding(level, f"{rule.key}:{path}", f"{code(path)} (line {number}) {rule.reason}."))

    return sorted(found.values(), key=lambda f: f.level != CLOSE)


def parse_time(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def review_account(created_at: str, now: datetime) -> list[Finding]:
    days = max(0, (now - parse_time(created_at)).days)
    if days >= NEW_ACCOUNT_DAYS:
        return []
    age = "today" if days == 0 else f"{days} day{'s' if days != 1 else ''} ago"
    return [Finding(FLAG, "new-account", f"It comes from an account created {age}.")]


def cleared(findings: list[Finding]) -> list[Finding]:
    return [replace(f, level=FLAG) for f in findings]


def _strip_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)


def _norm(heading: str) -> str:
    return re.sub(r"\s+", " ", heading.replace("*", "")).strip().rstrip(":").casefold()


def headings(text: str, pattern: str) -> dict[str, str]:
    """Normalized heading -> the text under it, for headings matching `pattern`"""
    sections: dict[str, str] = {}
    current: str | None = None
    lines: list[str] = []
    for line in _strip_comments(text).split("\n"):
        match = re.match(pattern, line)
        if match:
            if current is not None:
                sections.setdefault(current, "\n".join(lines))
            current, lines = _norm(match.group(1)), []
        elif current is not None:
            lines.append(line)
    if current is not None:
        sections.setdefault(current, "\n".join(lines))
    return sections


_UNCHECKED = re.compile(r"^\s*[-*]\s+\[ \]")
_CHECKED = re.compile(r"^\s*[-*]\s+\[[xX]\]")


def _filled(text: str) -> bool:
    return any(line.strip() and not _UNCHECKED.match(line) for line in text.split("\n"))


def pr_template_problems(body: str, paths: list[str]) -> list[str]:
    if not _strip_comments(body).strip():
        return ["The description is empty."]
    # Any heading level
    sections = headings(body, r"^#{1,4}\s+(.+?)\s*#*\s*$")
    problems = []
    for name in PR_SECTIONS:
        text = sections.get(_norm(name))
        if text is None:
            problems.append(f"**{name}** is missing.")
        elif not _filled(text):
            problems.append(f"**{name}** is empty.")
    if any(p.startswith("youpdated/sources/") for p in paths):
        text = sections.get(_norm(SOURCE_SECTION))
        if text is None or not any(_CHECKED.match(line) for line in text.split("\n")):
            problems.append(f"It changes a source, so **{SOURCE_SECTION}** applies: tick what you've checked.")
    return problems


def unsigned_commits(commits: list[dict[str, Any]]) -> list[str]:
    """Short SHAs of the commits GitHub doesn't show as verified: unsigned, or signed by a key it can't match"""
    return [c["sha"][:7] for c in commits
            if not ((c.get("commit") or {}).get("verification") or {}).get("verified")]


@dataclass(frozen=True)
class Field:
    label: str
    kind: str
    required: bool
    options: tuple[str, ...]


@dataclass(frozen=True)
class Form:
    name: str
    fields: tuple[Field, ...]


def load_forms(directory: Path = ISSUE_FORMS) -> list[Form]:
    forms = []
    for path in sorted(directory.glob("*.yml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if "body" not in data:
            continue
        fields = []
        for item in data["body"]:
            if item["type"] == "markdown":
                continue
            attributes = item.get("attributes", {})
            fields.append(Field(
                label=attributes["label"], kind=item["type"],
                required=bool(item.get("validations", {}).get("required")),
                options=tuple(o["label"] for o in attributes.get("options", [])
                              if isinstance(o, dict) and o.get("required")),
            ))
        forms.append(Form(data["name"], tuple(fields)))
    return forms


def _answered(text: str) -> bool:
    lines = [line for line in text.split("\n")
             if line.strip() and line.strip() != "_No response_" and not line.strip().startswith("```")]
    return bool(lines)


def match_form(body: str, forms: list[Form]) -> Form | None:
    """The form an issue was written from. By the labels it has the most of, as long as that's at least half"""
    present = set(headings(body, r"^###\s+(.+?)\s*$"))
    best, score = None, 0.0
    for form in forms:
        labels = {_norm(f.label) for f in form.fields}
        share = len(labels & present) / len(labels) if labels else 0.0
        if share > score:
            best, score = form, share
    return best if score >= 0.5 else None


def issue_problems(body: str, form: Form) -> list[str]:
    sections = headings(body, r"^###\s+(.+?)\s*$")
    problems = []
    for field in form.fields:
        text = sections.get(_norm(field.label))
        if text is None:
            if field.required or field.options:
                problems.append(f"**{field.label}** is missing.")
            continue
        if field.required and not _answered(text):
            problems.append(f"**{field.label}** is empty.")
        ticked = {_norm(m.group(1)) for m in re.finditer(r"^\s*[-*]\s+\[[xX]\]\s+(.+)$", text, re.MULTILINE)}
        for option in field.options:
            if _norm(option) not in ticked:
                problems.append(f"**{field.label}**: \"{option}\" isn't ticked.")
    return problems


def fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()[:12]


def read_state(comment: str | None) -> set[str]:
    match = STATE.search(comment or "")
    if not match:
        return set()
    try:
        return set(json.loads(match.group(1)).get("pinged", []))
    except (ValueError, AttributeError):
        return set()


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items)


def _footer(mention: list[str], pinged: set[str]) -> list[str]:
    parts = []
    if mention:
        parts.append("cc " + " ".join(f"@{login}" for login in mention))
    parts.append(f"<!-- gatekeeper-state {json.dumps({'pinged': sorted(pinged)})} -->")
    return parts


def pr_comment(repo: str, template: list[str], findings: list[Finding], *, was_cleared: bool,
               mention: list[str], pinged: set[str], unsigned: Sequence[str] = (), base: str = "main") -> str:
    parts = [MARKER]
    closes = [f.text for f in findings if f.level == CLOSE]
    flags = [f.text for f in findings if f.level == FLAG]
    if not template and not findings and not unsigned:
        parts.append("Everything checks out now. Thanks!")
    if template:
        link = f"https://github.com/{repo}/blob/main/.github/PULL_REQUEST_TEMPLATE.md"
        parts.append(f"Thanks for the pull request! The description is missing parts of the "
                     f"[template]({link}), which say what a reviewer needs to know:\n\n{_bullets(template)}\n\n"
                     "Editing the description runs this check again.")
    if unsigned:
        shown = ", ".join(f"`{sha}`" for sha in unsigned[:UNSIGNED_SHOWN])
        if len(unsigned) > UNSIGNED_SHOWN:
            shown += f", and {len(unsigned) - UNSIGNED_SHOWN} more"
        some = "This commit doesn't" if len(unsigned) == 1 else f"These {len(unsigned)} commits don't"
        parts.append(f"{some} have a verified signature, and `{base}` only takes commits that do: {shown}. "
                     "`Signed-off-by` lines are a different thing and don't count. Any SSH or GPG key added "
                     f"to your GitHub account as a signing key works ([GitHub's guide]({SIGNING_GUIDE})). "
                     "With signing set up (`git config commit.gpgsign true`), rebasing onto the latest "
                     f"`{base}` with `git rebase -S` signs each commit as it goes; then force-push. Squashing "
                     "to one signed commit is fine too. Pushing runs this check again.")
    if closes:
        parts.append("**This was closed automatically**, because ordinary contributions almost never do "
                     f"this:\n\n{_bullets(closes)}\n\nA maintainer has been told and will reopen it if it's "
                     "fine. There's nothing you need to do.")
    if flags:
        intro = ("A maintainer cleared this, so these are only noted:" if was_cleared
                 else "Also:" if closes
                 else "A maintainer will take a closer look at this before it's merged:")
        parts.append(f"{intro}\n\n{_bullets(flags)}")
    return "\n\n".join(parts + _footer(mention, pinged))


def issue_comment(repo: str, form: Form | None, problems: list[str], *, closed: bool,
                  mention: list[str], pinged: set[str]) -> str:
    forms = f"https://github.com/{repo}/issues/new/choose"
    if closed:
        text = (f"This issue doesn't follow any of the [issue forms]({forms}), so it was closed "
                "automatically. Please open a new one from a form: they ask for what's needed to act on it.")
    elif form is None:
        text = (f"This issue doesn't follow any of the [issue forms]({forms}). Editing it to match one "
                "runs this check again.")
    elif problems:
        text = (f"Thanks for opening this! Some fields of the **{form.name}** form are missing or empty, "
                f"and they're needed to act on it:\n\n{_bullets(problems)}\n\nEditing the issue runs this "
                "check again.")
    else:
        text = "Everything checks out now. Thanks!"
    return "\n\n".join([MARKER, text] + _footer(mention, pinged))


CLOSED_AS = {"COMPLETED": " as completed", "NOT_PLANNED": " as not planned", "DUPLICATE": " as a duplicate"}


def linked_comment(closed: list[tuple[int, str | None]], taken: list[tuple[int, list[str]]]) -> str:
    """`closed` is (issue, state reason) and `taken` is (issue, assignees). Logins go in code
    spans, so that opening a PR can't be used to ping people."""
    parts = [LINKED_MARKER]
    for number, reason in closed:
        parts.append(f"#{number} was already closed{CLOSED_AS.get(reason or '', '')}, so this pull request may "
                     "be introducing something that has already been handled. Please check the issue and the "
                     "latest code. If something is still missing, say what in the description.")
    for number, logins in taken:
        parts.append(f"#{number} is already assigned to {', '.join(f'`{login}`' for login in logins)}, who may "
                     "be working on it. Please check on the issue first, so the work isn't done twice.")
    if not closed and not taken:
        parts.append("There's nothing to point out about the linked issues any more.")
    return "\n\n".join(parts)


def invite_marker(login: str) -> str:
    return f"<!-- assignment-invite {login} -->"


def invite_comment(login: str, pr: int) -> str:
    return (f"{invite_marker(login)}\n\n@{login}, thanks for opening #{pr} for this! GitHub only lets someone be "
            "assigned to an issue once they've commented on it. If you'd like this one assigned to you, so "
            "others know it's being worked on, reply here with any comment and it will be.")


def stale_comment(author: str, reasons: list[str], *, mention: Sequence[str] = (), conflicts: str | None = None) -> str:
    """`mention` is the maintainers, when it's them the PR waits for, and `conflicts` the branch it conflicts with"""
    parts = [f"@{author}, this pull request was marked `{STALE}`:\n\n{_bullets(reasons)}"]
    if conflicts:
        parts.append(f"It also has conflicts with `{conflicts}`, which need resolving before it can be merged.")
    if mention:
        parts.append(f"It looks like it's waiting for a maintainer, not for you. cc {' '.join(f'@{m}' for m in mention)}")
    else:
        parts.append("Are you still working on it? Pushing a commit or replying here takes the label off. If you "
                     "won't get to it, that's fine too: say so, and someone else can pick it up.")
    parts.append("It won't be closed automatically.")
    return "\n\n".join(parts)


def gave_up_comment(run: dict[str, Any], jobs: list[str], times: int, mention: list[str]) -> str:
    where = "" if run["event"] == "pull_request" else f" on `{run['head_branch']}` ({run['head_sha'][:7]})"
    return (f"GitHub had no macOS runner free for [{run['name']}]({run['html_url']}){where} {times} times, so these "
            f"jobs timed out without starting:\n\n{_bullets([code(job) for job in jobs])}\n\nThey won't be restarted "
            "automatically again. Nothing in this pull request caused the timeouts, and a maintainer can restart "
            f"the jobs once runners are free.\n\ncc {' '.join(f'@{login}' for login in mention)}")


def maintainers(setting: str, owner: str) -> list[str]:
    """Logins (or org/team) from the GATEKEEPER_MAINTAINERS variable, or the owner."""
    logins = [m.strip().lstrip("@") for m in re.split(r"[,\s]+", setting) if m.strip()]
    logins = [m for m in logins if re.fullmatch(r"[A-Za-z0-9-]+(/[A-Za-z0-9_.-]+)?", m)]
    return logins or [owner]


class GitHub:
    def __init__(self, token: str, repo: str, api: str = "https://api.github.com",
                 graphql_url: str = "https://api.github.com/graphql") -> None:
        self.token, self.repo, self.api = token, repo, api.rstrip("/")
        self.graphql_url = graphql_url

    def request(self, method: str, path: str, body: Any = None) -> Any:
        url = f"{self.api}{path}" if path.startswith("/") else f"{self.api}/repos/{self.repo}/{path}"
        return self._send(method, url, body)

    def graphql(self, query: str, **variables: Any) -> Any:
        """A query's `data`, with None for what doesn't exist. GraphQL answers errors with a 200,
        so the others are raised here."""
        answer = self._send("POST", self.graphql_url, {"query": query, "variables": variables})
        errors = [e for e in answer.get("errors") or [] if e.get("type") != "NOT_FOUND"]
        if errors:
            raise RuntimeError(f"GraphQL: {errors}")
        return answer["data"]

    def _send(self, method: str, url: str, body: Any) -> Any:
        request = urllib.request.Request(
            url, method=method, data=None if body is None else json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "youpdated-gatekeeper",
            })
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
        return json.loads(raw) if raw else None

    def pages(self, path: str, limit: int = 30) -> list[Any]:
        """Every page of a list, up to `limit` pages (the files API stops at 3000 anyway)."""
        out: list[Any] = []
        for page in range(1, limit + 1):
            sep = "&" if "?" in path else "?"
            batch = self.request("GET", f"{path}{sep}per_page=100&page={page}")
            out.extend(batch)
            if len(batch) < 100:
                break
        return out


def can_write(gh: GitHub, user: dict[str, Any], association: str | None) -> bool:
    if user.get("type") == "Bot":
        return user["login"] in TRUSTED_BOTS
    if association == "OWNER":
        return True
    try:
        found = gh.request("GET", f"collaborators/{urllib.parse.quote(user['login'])}/permission")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        return association == "COLLABORATOR"
    return found.get("role_name") in WRITE_ROLES or found.get("permission") in ("admin", "write")


def our_comment(gh: GitHub, number: int, marker: str = MARKER) -> dict[str, Any] | None:
    for comment in gh.pages(f"issues/{number}/comments"):
        if comment["user"]["login"] == BOT and marker in (comment.get("body") or ""):
            return comment
    return None


def post(gh: GitHub, number: int, existing: dict[str, Any] | None, body: str) -> None:
    if existing:
        if existing.get("body") != body:
            gh.request("PATCH", f"issues/comments/{existing['id']}", {"body": body})
    else:
        gh.request("POST", f"issues/{number}/comments", {"body": body})


def label(gh: GitHub, number: int, have: set[str], name: str, on: bool) -> None:
    if on and name not in have:
        color, description = LABELS[name]
        try:
            gh.request("POST", "labels", {"name": name, "color": color, "description": description})
        except urllib.error.HTTPError as error:
            if error.code != 422:
                raise
        gh.request("POST", f"issues/{number}/labels", {"labels": [name]})
    elif not on and name in have:
        gh.request("DELETE", f"issues/{number}/labels/{urllib.parse.quote(name)}")


def form_problems(body: str, form: Form | None) -> list[str]:
    """What an issue is missing from `form`, the form it was written from"""
    return issue_problems(body, form) if form else ["It doesn't follow an issue form."]


ISSUE_FIELDS = """
fragment issueFields on Issue {
  number state stateReason body authorAssociation
  author { __typename login }
  repository { nameWithOwner }
  labels(first: 100) { nodes { name } }
  assignees(first: 20) { nodes { login } }
  unassigned: timelineItems(last: 50, itemTypes: [UNASSIGNED_EVENT]) {
    nodes { ... on UnassignedEvent { assignee { ... on User { login } } } }
  }
}"""

CLOSING_ISSUES = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    defaultBranchRef { name }
    pullRequest(number: $number) {
      state baseRefName
      closingIssuesReferences(first: 50) { nodes { ...issueFields } }
      commits(last: 100) { nodes { commit { messageHeadlineHTML messageBodyHTML } } }
    }
  }
}""" + ISSUE_FIELDS

ONE_ISSUE = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { issue(number: $number) { ...issueFields } }
}""" + ISSUE_FIELDS


def closing_issues(gh: GitHub, number: int) -> tuple[str, list[dict[str, Any]]]:
    """The state of PR `number`, and the issues of this repository that merging it closes"""
    owner, name = gh.repo.split("/")
    repo = gh.graphql(CLOSING_ISSUES, owner=owner, name=name, number=number)["repository"]
    pr = repo["pullRequest"]
    issues = {issue["number"]: issue for issue in pr["closingIssuesReferences"]["nodes"]
              if issue["repository"]["nameWithOwner"] == gh.repo}
    # A commit closes issues when it reaches the default branch, but GitHub doesn't link those to the PR
    if pr["baseRefName"] == repo["defaultBranchRef"]["name"]:
        html = "\n".join(part for node in pr["commits"]["nodes"]
                         for part in (node["commit"]["messageHeadlineHTML"], node["commit"]["messageBodyHTML"]))
        found = dict.fromkeys(int(m.group(2)) for m in COMMIT_CLOSES.finditer(html)
                              if m.group(1).casefold() == gh.repo.casefold())
        for extra in [n for n in found if n not in issues][:COMMIT_ISSUES_LIMIT]:
            issue = gh.graphql(ONE_ISSUE, owner=owner, name=name, number=extra)["repository"]["issue"]
            if issue:
                issues[extra] = issue
    return pr["state"], list(issues.values())


def clear_closed_issues(gh: GitHub, number: int) -> list[str]:
    """Takes "needs template" off the open issues PR `number` closes, once its description passes.

    Issue triage copied it there from the PR. An issue that fails its own form keeps it.
    """
    owner, name = gh.repo.split("/")
    pr = gh.graphql(CLOSING_ISSUES, owner=owner, name=name, number=number)["repository"]["pullRequest"]
    forms = load_forms()
    report = []
    for issue in pr["closingIssuesReferences"]["nodes"]:
        if (issue["state"] != "OPEN" or issue["repository"]["nameWithOwner"] != gh.repo
                or NEEDS_TEMPLATE not in {l["name"] for l in issue["labels"]["nodes"]}):
            continue
        author = issue["author"] or {"__typename": "User", "login": "ghost"}
        user = {"login": author["login"], "type": "Bot" if author["__typename"] == "Bot" else "User"}
        body = issue["body"] or ""
        if not can_write(gh, user, issue["authorAssociation"]) and form_problems(body, match_form(body, forms)):
            continue
        label(gh, issue["number"], {NEEDS_TEMPLATE}, NEEDS_TEMPLATE, False)
        report.append(f"#{issue['number']}: {NEEDS_TEMPLATE} cleared, as #{number} passes")
    return report


def can_be_assigned(gh: GitHub, number: int, login: str) -> bool:
    """GitHub drops an assignee it doesn't allow without an error, so ask first"""
    try:
        gh.request("GET", f"issues/{number}/assignees/{urllib.parse.quote(login)}")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise
    return True


def match_linked_issues(gh: GitHub, pr: dict[str, Any], *, assign: bool) -> list[str]:
    """Assigns the author of `pr` to the issues it closes that are free, or asks them to comment
    where GitHub needs that first, and comments on the PR about those that are closed or someone
    else's. With `assign` off, it only does the last."""
    if pr["user"].get("type") == "Bot":
        return []
    login = pr["user"]["login"]
    state, issues = closing_issues(gh, pr["number"])
    # The event can be older than a merge, which closed these issues itself
    if state != "OPEN":
        return []

    closed: list[tuple[int, str | None]] = []
    taken: list[tuple[int, list[str]]] = []
    invites = 0
    report = []
    for issue in issues:
        number = issue["number"]
        assignees = [user["login"] for user in issue["assignees"]["nodes"]]
        if issue["state"] != "OPEN":
            closed.append((number, issue["stateReason"]))
            report.append(f"#{number}: already closed")
        elif login in assignees:
            continue
        elif assignees:
            taken.append((number, assignees))
            report.append(f"#{number}: already assigned to {', '.join(assignees)}")
        elif not assign:
            report.append(f"#{number}: not assigned, as a maintainer should look at the PR first")
        # Someone took them off on purpose, and the next push shouldn't undo that
        elif login in {(event["assignee"] or {}).get("login") for event in issue["unassigned"]["nodes"]}:
            report.append(f"#{number}: not assigned, as {login} was unassigned from it before")
        elif not can_be_assigned(gh, number, login):
            report.append(f"#{number}: not assigned, as GitHub needs {login} to comment on it first")
            invites += 1
            if invites <= INVITE_LIMIT and not our_comment(gh, number, invite_marker(login)):
                post(gh, number, None, invite_comment(login, pr["number"]))
        else:
            gh.request("POST", f"issues/{number}/assignees", {"assignees": [login]})
            report.append(f"#{number}: assigned to {login}")

    existing = our_comment(gh, pr["number"], LINKED_MARKER)
    if existing or closed or taken:
        post(gh, pr["number"], existing, linked_comment(closed, taken))
    return report


def pr_findings(gh: GitHub, pr: dict[str, Any], files: list[dict[str, Any]]) -> list[Finding]:
    lines = pr.get("additions", 0) + pr.get("deletions", 0) or sum(f.get("changes", 0) for f in files)
    user = gh.request("GET", f"/users/{urllib.parse.quote(pr['user']['login'])}")
    return (review_files(files, lines=lines, count=pr.get("changed_files") or len(files))
            + review_account(user["created_at"], datetime.now(timezone.utc)))


def handle_pr(gh: GitHub, event: dict[str, Any], mention: list[str]) -> list[str]:
    pr = event["pull_request"]
    number = pr["number"]
    if pr["state"] != "open":
        return [f"#{number} is closed"]
    if can_write(gh, pr["user"], pr.get("author_association")):
        return ([f"#{number} is from {pr['user']['login']}, who can write to the repository"]
                + match_linked_issues(gh, pr, assign=True))

    have = {l["name"] for l in pr["labels"]}
    sender = event["sender"]
    if (event["action"] == "reopened" and sender["login"] != pr["user"]["login"]
            and can_write(gh, sender, None)):
        label(gh, number, have, CLEARED, True)
        have.add(CLEARED)
    was_cleared = CLEARED in have

    files = gh.pages(f"pulls/{number}/files")
    findings = pr_findings(gh, pr, files)
    if was_cleared:
        findings = cleared(findings)
    template = [] if pr.get("draft") else pr_template_problems(pr.get("body") or "", [f["filename"] for f in files])
    # The default branch's rules take only verified commits. The commits API lists at most 250
    base = pr["base"]["ref"]
    unsigned = ([] if pr.get("draft") or base != event["repository"]["default_branch"]
                else unsigned_commits(gh.pages(f"pulls/{number}/commits", limit=3)))

    existing = our_comment(gh, number)
    pinged = read_state(existing.get("body") if existing else None)
    new = {fingerprint(f.key) for f in findings} - pinged
    if existing or template or findings or unsigned:
        post(gh, number, existing, pr_comment(gh.repo, template, findings, was_cleared=was_cleared,
                                              mention=mention if new else [], pinged=pinged | new,
                                              unsigned=unsigned, base=base))
    label(gh, number, have, NEEDS_TEMPLATE, bool(template))
    label(gh, number, have, NEEDS_SIGNING, bool(unsigned))
    label(gh, number, have, SECURITY_REVIEW, bool(findings))
    cleared_issues = [] if template else clear_closed_issues(gh, number)
    closing = any(f.level == CLOSE for f in findings)
    if closing:
        gh.request("PATCH", f"pulls/{number}", {"state": "closed"})
    linked = [] if closing else match_linked_issues(gh, pr, assign=was_cleared or not findings)

    report = [f"#{number}: {'closed' if closing else 'open'}"]
    report += [f"template: {p}" for p in template] + [f"{f.level}: {f.text}" for f in findings]
    report += [f"unsigned: {sha}" for sha in unsigned]
    return report + cleared_issues + linked


def handle_issue(gh: GitHub, event: dict[str, Any], mention: list[str]) -> list[str]:
    issue = event["issue"]
    number = issue["number"]
    if issue.get("pull_request") or issue["state"] != "open":
        return [f"#{number} is a pull request or closed"]
    if can_write(gh, issue["user"], issue.get("author_association")):
        return [f"#{number} is from {issue['user']['login']}, who can write to the repository"]

    have = {l["name"] for l in issue["labels"]}
    sender = event["sender"]
    if (event["action"] == "reopened" and sender["login"] != issue["user"]["login"]
            and can_write(gh, sender, None)):
        label(gh, number, have, CLEARED, True)
        have.add(CLEARED)

    body = issue.get("body") or ""
    form = match_form(body, load_forms())
    problems = form_problems(body, form)
    closing = form is None and event["action"] == "opened" and CLEARED not in have

    existing = our_comment(gh, number)
    pinged = read_state(existing.get("body") if existing else None)
    new = {fingerprint("no-form")} - pinged if closing else set()
    if existing or problems:
        post(gh, number, existing, issue_comment(gh.repo, form, problems, closed=closing,
                                                 mention=mention if new else [], pinged=pinged | new))
    label(gh, number, have, NEEDS_TEMPLATE, bool(problems) and not closing)
    if closing:
        gh.request("PATCH", f"issues/{number}", {"state": "closed", "state_reason": "not_planned"})
    return [f"#{number}: {form.name if form else 'no form'}{', closed' if closing else ''}"] + problems


def handle_comment(gh: GitHub, event: dict[str, Any]) -> list[str]:
    """Assigns a free issue to someone who comments on it, if they have an open PR that closes it"""
    issue, user = event["issue"], event["comment"]["user"]
    number, login = issue["number"], user["login"]
    if issue.get("pull_request") or issue["state"] != "open" or issue["assignees"] or user.get("type") == "Bot":
        return [f"#{number} is a pull request, closed, or assigned already, or {login} is a bot"]
    report = [f"#{number}: {login} commented"]
    for pr in gh.pages("pulls?state=open"):
        if (pr["user"] or {}).get("login") != login:
            continue
        if number not in {closing["number"] for closing in closing_issues(gh, pr["number"])[1]}:
            continue
        # Checked again rather than read off the label, which the PR's own run may not have added yet
        safe = (can_write(gh, pr["user"], pr.get("author_association"))
                or CLEARED in {l["name"] for l in pr["labels"]}
                or not pr_findings(gh, pr, gh.pages(f"pulls/{pr['number']}/files")))
        report += match_linked_issues(gh, pr, assign=safe)
    return report


ACTIVITY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      state isDraft createdAt lastEditedAt body baseRefName mergeable authorAssociation
      author { ...who }
      editor { ...who }
      labels(first: 100) { nodes { name } }
      commits(last: 1) { nodes { commit { committedDate checkSuites(first: 1) { nodes { createdAt } } } } }
      timelineItems(last: 100, itemTypes: [
        ISSUE_COMMENT, PULL_REQUEST_REVIEW, HEAD_REF_FORCE_PUSHED_EVENT, REVIEW_REQUESTED_EVENT, REOPENED_EVENT,
        READY_FOR_REVIEW_EVENT, CONVERT_TO_DRAFT_EVENT, RENAMED_TITLE_EVENT, LABELED_EVENT, UNLABELED_EVENT
      ]) {
        nodes {
          __typename
          ... on IssueComment { createdAt authorAssociation by: author { ...who } }
          ... on PullRequestReview { submittedAt state authorAssociation by: author { ...who } }
          ... on HeadRefForcePushedEvent { createdAt by: actor { ...who } }
          ... on ReviewRequestedEvent { createdAt by: actor { ...who } }
          ... on ReopenedEvent { createdAt by: actor { ...who } }
          ... on ReadyForReviewEvent { createdAt by: actor { ...who } }
          ... on ConvertToDraftEvent { createdAt by: actor { ...who } }
          ... on RenamedTitleEvent { createdAt by: actor { ...who } }
          ... on LabeledEvent { createdAt by: actor { ...who } label { name } }
          ... on UnlabeledEvent { createdAt by: actor { ...who } label { name } }
        }
      }
    }
  }
}
fragment who on Actor { __typename login }"""


@dataclass(frozen=True)
class Activity:
    """What the staleness rules need to know about a PR"""
    # The last time anyone did something, and the last time the author did (or anyone pushed)
    anyone: datetime
    author: datetime
    # Comments and reviews by others since the author's last activity, oldest first
    since: list[dict[str, Any]]
    # When each label it has was added, as far back as the timeline was read
    labeled: dict[str, datetime]


def pushed_at(pr: dict[str, Any]) -> datetime:
    """When the PR's last commit was pushed. GitHub only says so for a force-push, and a commit's
    own date can be weeks older, but each push starts check suites."""
    commit = pr["commits"]["nodes"][0]["commit"]
    suites = commit["checkSuites"]["nodes"]
    return parse_time(suites[0]["createdAt"] if suites else commit["committedDate"])


def activity(pr: dict[str, Any]) -> Activity:
    login = pr["author"]["login"]
    anyone = author = parse_time(pr["createdAt"])
    if pr["commits"]["nodes"]:
        anyone = author = max(author, pushed_at(pr))
    if pr["lastEditedAt"] and pr["editor"] and pr["editor"]["__typename"] != "Bot":
        edited = parse_time(pr["lastEditedAt"])
        anyone = max(anyone, edited)
        if pr["editor"]["login"] == login:
            author = max(author, edited)

    said: list[dict[str, Any]] = []
    labeled: dict[str, datetime] = {}
    for item in pr["timelineItems"]["nodes"]:
        stamp = item["submittedAt"] if item["__typename"] == "PullRequestReview" else item["createdAt"]
        # A review nobody submitted yet
        if stamp is None:
            continue
        at, by = parse_time(stamp), item["by"] or {"__typename": "User", "login": "ghost"}
        kind, person = item["__typename"], by["__typename"] != "Bot"
        if kind == "LabeledEvent":
            labeled[item["label"]["name"]] = at
        elif kind == "UnlabeledEvent":
            labeled.pop(item["label"]["name"], None)
            # Someone decided it isn't stale, or that the wait is over
            if person and item["label"]["name"] in (STALE, ON_HOLD):
                anyone, author = max(anyone, at), max(author, at)
        elif person:
            anyone = max(anyone, at)
            if by["login"] == login or kind == "HeadRefForcePushedEvent":
                author = max(author, at)
            elif kind in ("IssueComment", "PullRequestReview"):
                said.append({**item, "at": at, "by": by})
    since = sorted((item for item in said if item["at"] > author), key=lambda item: item["at"])
    return Activity(anyone, author, since, labeled)


def staleness(gh: GitHub, number: int, pr: dict[str, Any], now: datetime) -> tuple[list[str], bool]:
    """Why the PR is stale, if it is, and whether it's a maintainer it waits for rather than its author"""
    seen = activity(pr)
    writers: dict[str, bool] = {}

    def writes(user: dict[str, Any], association: str) -> bool:
        login = user["login"]
        if login not in writers:
            writers[login] = can_write(gh, {"login": login, "type": user["__typename"]}, association)
        return writers[login]

    def overdue(start: datetime, days: int) -> bool:
        return now - start >= timedelta(days=days)

    # Always plural, as no rule applies sooner than ANSWER_DAYS
    def age(start: datetime) -> str:
        return f"{(now - start).days} days"

    # Anyone can review a PR here, but only a maintainer's review is one to act on
    asked = [item for item in seen.since if writes(item["by"], item["authorAssociation"])]
    reviews = [item for item in asked if item["__typename"] == "PullRequestReview"
               and item["state"] in ("APPROVED", "CHANGES_REQUESTED", "COMMENTED")]
    approved = bool(reviews) and reviews[-1]["state"] == "APPROVED"

    reasons = []
    if reviews and not approved and overdue(asked[-1]["at"], ANSWER_DAYS):
        reasons.append(f"It was reviewed {age(reviews[-1]['at'])} ago, and the review hasn't been answered.")

    from_writer = writes(pr["author"], pr["authorAssociation"])
    # The checks skip these PRs, so on one of them the label was copied from an issue
    if not from_writer and not pr["isDraft"]:
        def still(name: str) -> bool:
            return name in seen.labeled and overdue(max(seen.labeled[name], seen.author), ANSWER_DAYS)

        # Issue triage can copy this one from an issue too, so the description is checked again
        if still(NEEDS_TEMPLATE) and pr_template_problems(
                pr["body"] or "", [f["filename"] for f in gh.pages(f"pulls/{number}/files")]):
            reasons.append("Its description has been missing parts of the template for "
                           f"{age(seen.labeled[NEEDS_TEMPLATE])}.")
        if still(NEEDS_SIGNING):
            reasons.append("It has had commits without a verified signature for "
                           f"{age(seen.labeled[NEEDS_SIGNING])}.")
    if reasons:
        return reasons, False

    if overdue(seen.anyone, QUIET_DAYS):
        ours = not from_writer and not pr["isDraft"] and (approved or not asked)
        return [f"The last activity on it was {age(seen.anyone)} ago."], ours
    return [], False


def update_stale(gh: GitHub, number: int, mention: list[str], now: datetime, *, mark: bool) -> list[str]:
    """Adds or takes off "stale". With `mark` off, it only takes it off."""
    owner, name = gh.repo.split("/")
    pr = gh.graphql(ACTIVITY, owner=owner, name=name, number=number)["repository"]["pullRequest"]
    # Nobody to wait for: a bot, or an account that's gone
    if pr["state"] != "OPEN" or not pr["author"] or pr["author"]["__typename"] == "Bot":
        return []
    have = {l["name"] for l in pr["labels"]["nodes"]}
    reasons, ours = ([], False) if ON_HOLD in have else staleness(gh, number, pr, now)
    if not reasons:
        label(gh, number, have, STALE, False)
        return [f"#{number}: no longer {STALE}"] if STALE in have else []
    if STALE in have:
        return [f"#{number}: still {STALE}"]
    if not mark:
        return []
    # The comment goes first: if one of the two fails, being told twice beats never being told
    post(gh, number, None, stale_comment(pr["author"]["login"], reasons, mention=mention if ours else [],
                                         conflicts=pr["baseRefName"] if pr["mergeable"] == "CONFLICTING" else None))
    label(gh, number, have, STALE, True)
    return [f"#{number}: marked {STALE}"] + reasons


def sweep(gh: GitHub, mention: list[str], now: datetime) -> list[str]:
    numbers = [pr["number"] for pr in gh.pages("pulls?state=open")]
    report = [line for number in numbers for line in update_stale(gh, number, mention, now, mark=True)]
    return [f"{len(numbers)} open pull requests"] + report


def attempt_jobs(gh: GitHub, run: dict[str, Any]) -> list[dict[str, Any]]:
    path = f"actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100"
    return gh.request("GET", path)["jobs"]


def got_no_runner(job: dict[str, Any]) -> bool:
    """Whether GitHub gave up on a macOS job of a failed run before a runner took it.

    It's cancelled without a single step, while the run counts as failed. When a person or a
    newer push cancels a run, the run counts as cancelled, even if some of its jobs failed.
    """
    return (job["conclusion"] == "cancelled" and not job["steps"]
            and any(name.startswith("macos") for name in job["labels"]))


def timed_out_now(jobs: list[dict[str, Any]]) -> bool:
    """Whether a macOS job got no runner in this attempt, rather than in one before it. A restart copies
    the jobs it leaves alone into the new attempt, where one like that ended before it started."""
    return any(got_no_runner(job) and job["completed_at"] >= job["started_at"] for job in jobs)


def timeouts(gh: GitHub, run: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """How many of gatekeeper's restarts of `run` timed out again, and who started it before those.

    Approving a run from outside also starts a new attempt, in the name of who approved it.
    """
    count, attempt = 0, run
    while attempt["triggering_actor"]["login"] == BOT and attempt["run_attempt"] > 1:
        count += timed_out_now(attempt_jobs(gh, attempt))
        attempt = gh.request("GET", f"actions/runs/{run['id']}/attempts/{attempt['run_attempt'] - 1}")
    return count, attempt["triggering_actor"]


def pr_of_run(gh: GitHub, run: dict[str, Any]) -> int | None:
    """The open PR that `run` is the latest run of its workflow for. The run itself doesn't name a fork's PR"""
    # The fork can be gone
    if not run["head_repository"]:
        return None
    head = urllib.parse.quote(f"{run['head_repository']['owner']['login']}:{run['head_branch']}", safe="")
    number = next((pr["number"] for pr in gh.request("GET", f"pulls?state=open&head={head}")
                   if pr["head"]["sha"] == run["head_sha"]), None)
    # A label change starts another run on the same commit, which restarting this one would cancel
    same = gh.request("GET", f"actions/workflows/{run['workflow_id']}/runs?event=pull_request"
                             f"&head_sha={run['head_sha']}&per_page=100")["workflow_runs"]
    # One that waits for approval hasn't started
    newer = any(r["run_number"] > run["run_number"] and r["conclusion"] != "action_required" for r in same)
    return None if newer else number


def handle_run(gh: GitHub, event: dict[str, Any], mention: list[str],
               sleep: Callable[[float], None] = time.sleep) -> list[str]:
    """Restarts the macOS jobs of a CI run that got no runner, or says on the PR that it gave up"""
    run = event["workflow_run"]
    name = f"{run['name']} ({run['html_url']})"
    jobs = attempt_jobs(gh, run) if run["conclusion"] == "failure" else []
    waiting = [job for job in jobs if got_no_runner(job)]
    if not waiting:
        return [f"{name}: no macOS job timed out waiting for a runner"]
    on_pr = run["event"] == "pull_request"
    count, starter = timeouts(gh, run)
    if on_pr and not can_write(gh, starter, None):
        return [f"{name}: not restarted, as {starter['login']}, who started it, can't write to the repository"]

    waits = PR_WAITS if on_pr else MAIN_WAITS
    if count < len(waits):
        # The last job it restarted got a runner, so there may be one for the next
        wait = waits[count] if timed_out_now(jobs) else 0
        print(f"{name}: restarting in {wait} minutes", flush=True)
        sleep(wait * 60)
    latest = gh.request("GET", f"actions/runs/{run['id']}")
    if latest["status"] != "completed" or latest["run_attempt"] != run["run_attempt"]:
        return [f"{name}: someone else restarted it"]
    number = pr_of_run(gh, run) if on_pr else None
    if on_pr and number is None:
        return [f"{name}: not restarted, as its pull request is closed or has a newer run"]

    if count < len(waits):
        alone = all(job in waiting or job["conclusion"] in ("success", "skipped", "neutral") for job in jobs)
        restarted = waiting if alone else waiting[:1]
        gh.request("POST", f"actions/runs/{run['id']}/rerun-failed-jobs" if alone
                   else f"actions/jobs/{restarted[0]['id']}/rerun")
        return [f"{name}: restarted after {count + 1} of {len(waits) + 1} timeouts"] + [j["name"] for j in restarted]
    if not on_pr:
        number = next((pr["number"] for pr in gh.request("GET", f"commits/{run['head_sha']}/pulls")), None)
    if number is not None:
        post(gh, number, None, gave_up_comment(run, [job["name"] for job in waiting], count + 1, mention))
    return [f"{name}: gave up after {count + 1} timeouts"] + [job["name"] for job in waiting]


def main() -> int:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    gh = GitHub(os.environ["GITHUB_TOKEN"], os.environ["GITHUB_REPOSITORY"],
                os.environ.get("GITHUB_API_URL", "https://api.github.com"),
                os.environ.get("GITHUB_GRAPHQL_URL", "https://api.github.com/graphql"))
    # Not from the event, as GitHub documents no payload for a scheduled run
    mention = maintainers(os.environ.get("MAINTAINERS", ""), gh.repo.split("/")[0])
    name = os.environ["GITHUB_EVENT_NAME"]
    now = datetime.now(timezone.utc)
    if name in ("schedule", "workflow_dispatch"):
        report = sweep(gh, mention, now)
    elif name == "workflow_run":
        report = handle_run(gh, event, mention)
    elif name == "pull_request_target":
        report = handle_pr(gh, event, mention)
        if STALE in {l["name"] for l in event["pull_request"]["labels"]}:
            report += update_stale(gh, event["pull_request"]["number"], mention, now, mark=False)
    elif name == "issues":
        report = handle_issue(gh, event, mention)
    elif name == "issue_comment" and event["issue"].get("pull_request"):
        report = update_stale(gh, event["issue"]["number"], mention, now, mark=False)
    elif name == "issue_comment":
        report = handle_comment(gh, event)
    else:
        report = [f"nothing to do for {name}"]

    print("\n".join(report))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(_bullets(report) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
