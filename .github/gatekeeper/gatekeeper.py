"""Check issues and pull requests from people without write access to the repo.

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

The issue triage workflow copies a PR's labels to the issues it closes, so a PR's
"needs template" reaches its issue too. When the PR's description passes, the label
comes off those issues as well, unless an issue fails its own form. Triage can't do
this itself: a label removed with the workflow token starts no other workflow.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from datetime import datetime, timezone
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
LABELS = {
    NEEDS_TEMPLATE: ("fbca04", "Missing part of the PR template or issue form"),
    NEEDS_SIGNING: ("fbca04", "Has commits without a verified signature"),
    SECURITY_REVIEW: ("b60205", "Gatekeeper found something a maintainer should look at"),
    CLEARED: ("0e8a16", "A maintainer looked: gatekeeper reports but won't close"),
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

# Dependabot bumps actions in workflows
TRUSTED_BOTS = {"dependabot[bot]"}
WRITE_ROLES = {"admin", "maintain", "write"}

CLOSE, FLAG = "close", "flag"

MARKER = "<!-- gatekeeper -->"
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


def review_account(created_at: str, now: datetime) -> list[Finding]:
    created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    days = max(0, (now - created).days)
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
        """A query's `data`. GraphQL answers errors with a 200, so they're raised here."""
        answer = self._send("POST", self.graphql_url, {"query": query, "variables": variables})
        if answer.get("errors"):
            raise RuntimeError(f"GraphQL: {answer['errors']}")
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


def our_comment(gh: GitHub, number: int) -> dict[str, Any] | None:
    for comment in gh.pages(f"issues/{number}/comments"):
        if comment["user"]["login"] == BOT and MARKER in (comment.get("body") or ""):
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


CLOSING_ISSUES = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      closingIssuesReferences(first: 50) {
        nodes {
          number state body authorAssociation
          author { __typename login }
          repository { nameWithOwner }
          labels(first: 100) { nodes { name } }
        }
      }
    }
  }
}"""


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


def handle_pr(gh: GitHub, event: dict[str, Any], mention: list[str]) -> list[str]:
    pr = event["pull_request"]
    number = pr["number"]
    if pr["state"] != "open":
        return [f"#{number} is closed"]
    if can_write(gh, pr["user"], pr.get("author_association")):
        return [f"#{number} is from {pr['user']['login']}, who can write to the repository"]

    have = {l["name"] for l in pr["labels"]}
    sender = event["sender"]
    if (event["action"] == "reopened" and sender["login"] != pr["user"]["login"]
            and can_write(gh, sender, None)):
        label(gh, number, have, CLEARED, True)
        have.add(CLEARED)
    was_cleared = CLEARED in have

    files = gh.pages(f"pulls/{number}/files")
    lines = pr.get("additions", 0) + pr.get("deletions", 0) or sum(f.get("changes", 0) for f in files)
    findings = review_files(files, lines=lines, count=pr.get("changed_files") or len(files))
    user = gh.request("GET", f"/users/{urllib.parse.quote(pr['user']['login'])}")
    findings += review_account(user["created_at"], datetime.now(timezone.utc))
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

    report = [f"#{number}: {'closed' if closing else 'open'}"]
    report += [f"template: {p}" for p in template] + [f"{f.level}: {f.text}" for f in findings]
    report += [f"unsigned: {sha}" for sha in unsigned]
    return report + cleared_issues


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


def main() -> int:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    gh = GitHub(os.environ["GITHUB_TOKEN"], os.environ["GITHUB_REPOSITORY"],
                os.environ.get("GITHUB_API_URL", "https://api.github.com"),
                os.environ.get("GITHUB_GRAPHQL_URL", "https://api.github.com/graphql"))
    mention = maintainers(os.environ.get("MAINTAINERS", ""), event["repository"]["owner"]["login"])
    name = os.environ["GITHUB_EVENT_NAME"]
    if name == "pull_request_target":
        report = handle_pr(gh, event, mention)
    elif name == "issues":
        report = handle_issue(gh, event, mention)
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
