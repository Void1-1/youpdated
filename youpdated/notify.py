"""Push a run's new updates to webhooks and local commands (``notify:``)"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping, Protocol
from urllib.parse import urlsplit, urlunsplit

from .config import PRIORITIES, NotifyConfig, Webhook
from .crypto import PASSPHRASE_ENV
from .keystore import is_unlocking_env
from .http import Client, FetchError, redact_url
from .models import UPCOMING, RunError, Target, Update, is_burst
from .registry import get_source
from .sources.base import item_noun

# Discord allows 10 embeds/message and 6000 characters
DISCORD_EMBEDS = 10
SLACK_LINES = 20
# ntfy rejects messages over 4096 bytes
NTFY_MESSAGE_BYTES = 3800
# Kept short for a notification, and env
BODY_LIMIT = 300
ENV_BODY_LIMIT = 4000

_PLACEHOLDER_RE = re.compile(
    r"\{(source|target|label|title|url|version|installed|published|tags|body)\}"
)
# Secrets youpdated reads from environment. Named configs' passphrases and keyfiles too, see is_unlocking_env
SECRET_ENV = (PASSPHRASE_ENV, "GITHUB_TOKEN", "GITLAB_TOKEN", "YOUTUBE_API_KEY")


def command_env() -> dict[str, str]:
    """Youpdated's environment without its secrets, for a command"""
    return {k: v for k, v in os.environ.items() if k.upper() not in SECRET_ENV and not is_unlocking_env(k)}


class Endpoint(Protocol):
    @property
    def priority(self) -> str: ...

    @property
    def digest(self) -> bool: ...


@dataclass(frozen=True)
class Rules:
    """Endpoint rules for the app's OS notifications"""

    priority: str = "normal"
    digest: bool = True


# ``(source, key)``
Priorities = dict[tuple[str, str], str]
# ``(source, key)`` to the entry's `installed:` version
Installed = Mapping[tuple[str, str], str]


def installed_versions(targets: Iterable[Target]) -> dict[tuple[str, str], str]:
    """The `installed:` version of each of ``targets`` that has one"""
    found: dict[tuple[str, str], str] = {}
    for target in targets:
        if target.versions.installed is not None:
            found.setdefault((target.source, target.key), target.versions.installed)
    return found


def priority_of(update: Update, priorities: Priorities | None) -> str:
    return (priorities or {}).get((update.source, update.target), "normal")


def receives(endpoint: Endpoint, priority: str) -> bool:
    """if ``endpoint`` takes an item of ``priority``"""
    return PRIORITIES.index(priority) >= PRIORITIES.index(endpoint.priority)


def takes(
    endpoint: Endpoint,
    updates: list[Update],
    priorities: Priorities | None = None,
    digest: str | None = None,
) -> list[Update]:
    """``updates`` ``endpoint`` gets now"""
    following = digest is not None and endpoint.digest
    if digest == "send" and not following:
        # it had them as they were found
        return []
    kept = []
    for update in updates:
        priority = priority_of(update, priorities)
        if not receives(endpoint, priority):
            continue
        if digest == "hold" and following and priority != "high":
            continue
        kept.append(update)
    return kept


def send(
    updates: list[Update],
    labels: dict[tuple[str, str], str],
    notify: NotifyConfig,
    client: Client,
    priorities: Priorities | None = None,
    *,
    digest: str | None = None,
    installed: Installed | None = None,
    wait: bool = False,
) -> list[RunError]:
    """Notify every configured endpoint about ``updates``. Failures returned. ``installed`` gives the version you have when set per target

    With ``wait``, commands aren't run when ``client`` is ``unreachable`` after the webhooks
    """
    if not updates or not notify.enabled:
        return []
    errors = []
    for hook in notify.webhooks:
        wanted = takes(hook, updates, priorities, digest)
        if not wanted:
            continue
        error = post_webhook(hook, wanted, labels, client, installed)
        if error is not None:
            errors.append(error)
    if wait and client.unreachable:
        return errors
    for command in notify.commands:
        wanted = takes(command, updates, priorities, digest)
        if not wanted:
            continue
        error = run_command(command.argv, wanted, labels, notify.timeout, installed)
        if error is not None:
            errors.append(error)
    return errors


def post_webhook(
    hook: Webhook,
    updates: list[Update],
    labels: dict[tuple[str, str], str],
    client: Client,
    installed: Installed | None = None,
) -> RunError | None:
    """POST ``updates`` to ``hook``, with its rules"""
    url = _post_url(hook)
    try:
        for payload in webhook_payloads(hook, updates, labels, installed):
            client.post(url, json=payload, headers=hook.headers)
    except (FetchError, ValueError) as exc:
        # The target names the endpoint
        message = str(exc).removeprefix(f"{redact_url(url)}: ")
        return RunError(source="notify", target=redact_url(hook.url), message=message)
    except Exception as exc:  # the run is already saved
        return RunError(source="notify", target=redact_url(hook.url), message=type(exc).__name__)
    return None


def _rules(endpoint: Endpoint) -> str:
    return "" if endpoint.priority == "normal" else f" (priority {endpoint.priority} and up)"


def describe(notify: NotifyConfig) -> list[str]:
    """One line per endpoint, for ``check --test``"""
    lines = [
        f"{hook.format} webhook {redact_url(hook.url)}{_rules(hook)}" for hook in notify.webhooks
    ]
    lines += [f"command {' '.join(c.argv)}{_rules(c)}" for c in notify.commands]
    return lines

# webhooks

def _label(update: Update, labels: dict[tuple[str, str], str]) -> str:
    return labels.get((update.source, update.target), update.target)


def _installed(update: Update, installed: Installed | None) -> str | None:
    return (installed or {}).get((update.source, update.target))


def _item(
    update: Update, labels: dict[tuple[str, str], str], installed: Installed | None
) -> dict[str, Any]:
    """``update`` as in `--json`, with its label and the version you have. ``installed`` None leaves that out"""
    item = {**update.to_dict(), "label": _label(update, labels)}
    if installed is not None:
        item["installed"] = _installed(update, installed)
    return item


def _have(update: Update, installed: Installed | None) -> str:
    """`` (installed 5.0.0)``, for a line of text"""
    version = _installed(update, installed)
    return f" (installed {version})" if version else ""


def _trim(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _headline(count: int) -> str:
    return f"{count} new update{'s' if count != 1 else ''}"


def _post_url(hook: Webhook) -> str:
    """ntfy takes JSON at the server root, with the topic in the body"""
    if hook.format != "ntfy":
        return hook.url
    parts = urlsplit(hook.url)
    server = parts.path.rstrip("/").rpartition("/")[0]
    # query can carry access token: ntfy takes `?auth=`
    return urlunsplit((parts.scheme, parts.netloc, server + "/", parts.query, ""))


def _group(update: Update) -> tuple[str, str, bool]:
    """Bursts are counted separate from upcoming items"""
    return (update.source, update.target, UPCOMING in update.tags)


def collapsed(updates: list[Update]) -> list[Update]:
    """``updates`` with each target's burst (see :func:`is_burst`) as one item, "12 new videos", linking the newest"""
    by_target: dict[tuple[str, str, bool], list[Update]] = {}
    for update in updates:
        by_target.setdefault(_group(update), []).append(update)
    shown: list[Update] = []
    for update in updates:
        items = by_target[_group(update)]
        if not is_burst(items):
            shown.append(update)
        elif update is items[0]:
            nouns = item_noun(get_source(update.source), len(items))
            shown.append(
                Update(
                    source=update.source,
                    target=update.target,
                    uid=f"burst:{update.uid}",
                    title=f"{len(items)} new {nouns}, newest: {update.title}",
                    url=update.url,
                    published=update.published,
                    tags=update.tags,
                )
            )
    return shown


def marked(updates: list[Update]) -> list[Update]:
    """``updates`` with each upcoming one (`settings.notify_upcoming`) titled "Upcoming: ..."."""
    return [
        replace(u, title=f"Upcoming: {u.title}") if UPCOMING in u.tags else u for u in updates
    ]


def webhook_payloads(
    hook: Webhook,
    updates: list[Update],
    labels: dict[tuple[str, str], str],
    installed: Installed | None = None,
) -> list[dict[str, Any]]:
    """The JSON body of each request ``hook`` needs"""
    # None leaves the installed version out, `show_installed: false`
    shown = (installed or {}) if hook.show_installed else None
    if hook.format == "json":
        return [json_payload(updates, labels, shown)]
    # The headline still counts every item
    total = len(updates)
    updates = marked(updates)
    if hook.format == "discord":
        return discord_payloads(collapsed(updates), labels, shown, total=total)
    if hook.format == "slack":
        return slack_payloads(collapsed(updates), labels, shown, total=total)
    if hook.format == "ntfy":
        return [ntfy_payload(hook.url, collapsed(updates), labels, shown, total=total)]
    return [json_payload(updates, labels, shown)]


def json_payload(
    updates: list[Update],
    labels: dict[tuple[str, str], str],
    installed: Installed | None = None,
) -> dict[str, Any]:
    return {
        "generated": datetime.now(timezone.utc).isoformat(),
        "count": len(updates),
        "updates": [_item(u, labels, installed) for u in updates],
    }


def discord_payloads(
    updates: list[Update],
    labels: dict[tuple[str, str], str],
    installed: Installed | None = None,
    *,
    total: int | None = None,
) -> list[dict[str, Any]]:
    payloads = []
    for start in range(0, len(updates), DISCORD_EMBEDS):
        embeds = []
        for update in updates[start : start + DISCORD_EMBEDS]:
            embed: dict[str, Any] = {
                "title": _trim(f"{_label(update, labels)}: {update.title}{_have(update, installed)}", 256),
                "footer": {"text": update.source},
            }
            if update.url.startswith(("http://", "https://")):
                embed["url"] = update.url
            if update.body:
                embed["description"] = _trim(update.body, BODY_LIMIT)
            if update.published:
                embed["timestamp"] = update.published.isoformat()
            embeds.append(embed)
        payload: dict[str, Any] = {"username": "Youpdated", "embeds": embeds}
        if start == 0:
            payload["content"] = _headline(total if total is not None else len(updates))
        payloads.append(payload)
    return payloads


def _slack_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def slack_payloads(
    updates: list[Update],
    labels: dict[tuple[str, str], str],
    installed: Installed | None = None,
    *,
    total: int | None = None,
) -> list[dict[str, Any]]:
    payloads = []
    for start in range(0, len(updates), SLACK_LINES):
        lines = [f"*{_headline(total if total is not None else len(updates))}*"] if start == 0 else []
        for update in updates[start : start + SLACK_LINES]:
            # `|` ends the link text early
            text = _slack_escape(
                f"{_label(update, labels)}: {update.title}{_have(update, installed)}"
            ).replace("|", "¦")
            if update.url.startswith(("http://", "https://")):
                lines.append(f"• <{update.url}|{text}>")
            else:
                lines.append(f"• {text}")
        payloads.append({"text": "\n".join(lines)})
    return payloads


def ntfy_payload(
    url: str,
    updates: list[Update],
    labels: dict[tuple[str, str], str],
    installed: Installed | None = None,
    *,
    total: int | None = None,
) -> dict[str, Any]:
    topic = urlsplit(url).path.rstrip("/").rpartition("/")[2]
    if not topic:
        raise ValueError("ntfy webhook URL has no topic, ex: https://ntfy.sh/my-topic")
    if len(updates) == 1:
        (update,) = updates
        payload: dict[str, Any] = {
            "topic": topic,
            "title": _label(update, labels),
            "message": update.title + _have(update, installed),
        }
        if update.url.startswith(("http://", "https://")):
            payload["click"] = update.url
        return payload

    lines: list[str] = []
    size = 0
    for index, update in enumerate(updates):
        line = f"• {_label(update, labels)}: {update.title}{_have(update, installed)}"
        size += len(line.encode("utf-8")) + 1
        if size > NTFY_MESSAGE_BYTES:
            lines.append(f"+{len(updates) - index} more")
            break
        lines.append(line)
    return {
        "topic": topic,
        "title": f"Youpdated: {_headline(total if total is not None else len(updates))}",
        "message": "\n".join(lines),
    }

# commands

def _fields(update: Update, label: str, installed: str | None = None) -> dict[str, str]:
    return {
        "source": update.source,
        "target": update.target,
        "label": label,
        "title": update.title,
        "url": update.url,
        "version": update.version or "",
        "installed": installed or "",
        "published": update.published.isoformat() if update.published else "",
        "tags": ",".join(update.tags),
        "body": _trim(update.body, ENV_BODY_LIMIT),
    }


def expand(argv: list[str], fields: dict[str, str]) -> list[str]:
    """Fill ``{title}``-style placeholders. Other braces are left alone"""
    return [_PLACEHOLDER_RE.sub(lambda m: fields[m.group(1)], part) for part in argv]


def _run(args: list[str], stdin: bytes, env: dict[str, str], timeout: float) -> tuple[int, bytes]:
    """``subprocess.run`` but timeout or interrupt ends everything the command started

    ``[sh, -c, ...]`` would otherwise leave children running after ``sh`` is killed
    """
    with subprocess.Popen(
        args,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=env,
        # Own process group, so it can be killed as one
        start_new_session=os.name != "nt",
    ) as proc:
        try:
            _, stderr = proc.communicate(stdin, timeout=timeout)
        except BaseException:
            _kill(proc)
            raise
        return proc.returncode, stderr


def _kill(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        proc.kill()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
    try:
        proc.communicate(timeout=1)
    except subprocess.TimeoutExpired:
        pass


def run_command(
    argv: list[str],
    updates: list[Update],
    labels: dict[tuple[str, str], str],
    timeout: float,
    installed: Installed | None = None,
) -> RunError | None:
    """run ``argv`` once per update"""
    failures: list[str] = []
    for update in updates:
        item = _item(update, labels, installed or {})
        fields = _fields(update, item["label"], item["installed"])
        env = command_env()
        # NUL can't be passed through the environment or argv
        env.update({f"YOUPDATED_{k.upper()}": v.replace("\0", "") for k, v in fields.items()})
        stdin = json.dumps(item, ensure_ascii=False)
        args = [part.replace("\0", "") for part in expand(argv, fields)]
        try:
            returncode, stderr = _run(args, stdin.encode("utf-8"), env, timeout)
        except FileNotFoundError:
            return RunError(source="notify", target=argv[0], message="command not found")
        except subprocess.TimeoutExpired:
            failures.append(f"timed out after {timeout:g}s")
            continue
        except OSError as exc:
            return RunError(source="notify", target=argv[0], message=str(exc))
        if returncode != 0:
            detail = stderr.decode("utf-8", errors="replace").strip().splitlines()
            failures.append(f"exit {returncode}" + (f": {detail[-1]}" if detail else ""))

    if not failures:
        return None
    return RunError(
        source="notify",
        target=argv[0],
        message=f"failed for {len(failures)} of {len(updates)} update(s); first: {failures[0]}",
    )
