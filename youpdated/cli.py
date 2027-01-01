from __future__ import annotations

import argparse
import difflib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from rich.console import Console, ConsoleOptions, RenderableType, RenderResult
from rich.control import Control
from rich.live_render import LiveRender
from rich.markup import escape
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.segment import ControlType, Segment
from rich.table import Column

from . import __version__, apptraces, configs, crypto, extras, keystore, merging, notify, preview
from .cleanup import Trace, find_package, find_traces, forget_keys, remove_package, remove_traces, setup_keys
from .configs import CONFIG_ENV, check_name, chosen, looks_like_name, named, select, without_name
from .config import (
    INIT_CONFIG,
    FAST_MODE_WARNING,
    SLOW_MODE_NOTE,
    NAMED_UA_CONFIRMED,
    NAMED_UA_UNCONFIRMED,
    NAMED_UA_WARNING,
    Command,
    Config,
    ConfigError,
    DEFAULT_NAME,
    default_config_path,
    default_name,
    find_config,
    named_config_path,
    named_state_path,
    load_config,
    names_itself_privately,
    parse_config_text,
    parse_installed,
    project_config,
    read_config_text,
    require_config,
    split_command,
    tool_dir,
)
from .edit import (
    Change,
    add_to_config,
    ambiguous,
    candidates,
    entry_text,
    guess_source,
    is_bare,
    keys_of,
    remove_from_config,
    requested_urls,
    set_installed,
    tidy_config,
    watching,
    write_config,
)
from .http import Client, ProxyUnavailable, probe_proxy, request_timeout
from .exporters import FORMATS as EXPORT_FORMATS
from .importers import READERS, Found, read_file
from .preview import Option
from .registry import all_aliases, all_sources, canonical_name, get_source
from .render import json_out, rss_out, terminal
from .render import targets as targets_out
from .runner import WORKER_PREFIX, build_targets, parse_since, record, rule_warnings, run
from .sources.base import ConfigEntryError
from .state import LAST_RUN_CLIENT, State, StateError, stamp, state_lock
from .versions import newer_than, release


CONFIG_HELP = (
    "a config's name (see `youpdated configs`) or a path to a config file. "
    f"Default: ${CONFIG_ENV}, else the default config"
)


def _export_format(value: str) -> str:
    """an `export` format's name, in any case: `opml`, `brewfile`"""
    for name in EXPORT_FORMATS:
        if value.lower() == name.lower():
            return name
    raise argparse.ArgumentTypeError(
        f"`{value}` is not a format; expected one of {', '.join(EXPORT_FORMATS)}"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="youpdated",
        description="Collect updates for the games, apps, and packages you follow.",
    )
    parser.add_argument("--version", action="version", version=f"youpdated {__version__}")
    sub = parser.add_subparsers(dest="command")

    check = sub.add_parser("check", help="fetch sources and report what's new (default)")
    check.add_argument("-c", "--config", metavar="CONFIG", help=CONFIG_HELP)
    check.add_argument(
        "-s", "--source", action="append", dest="sources",
        help="only check this source (repeatable)",
    )
    check.add_argument("--all", action="store_true", help="report everything, not just new items")
    check.add_argument("--since", help="only items newer than a window. (Eg: 7d, 12h)")
    check.add_argument("--json", action="store_true", help="emit JSON to stdout")
    check.add_argument("--rss", metavar="FILE", help="write an aggregated Atom feed")
    check.add_argument(
        "--no-save", action="store_true",
        help="do not record anything as seen (state untouched)",
    )
    check.add_argument(
        "--test", action="store_true",
        help="show what would have been requested",
    )
    pace = check.add_mutually_exclusive_group()
    pace.add_argument(
        "--fast", action="store_true",
        help="fast mode for this run: shorter gaps between requests, less private "
        "(see settings.privacy.fast_mode)",
    )
    pace.add_argument(
        "--slow", action="store_true",
        help="slow mode for this run: one request at a time, longer gaps, timeouts, and retries "
        "(see settings.privacy.slow_mode)",
    )
    check.add_argument("--state", help="path to the state database")
    check.add_argument(
        "--all-configs", action="store_true",
        help="check the default config, then every named config, each with its own history",
    )
    check.add_argument("-v", "--verbose", action="store_true", help="show request detail and bodies")
    check.add_argument(
        "--fail-on-error", action="store_true",
        help="exit non-zero if any source failed",
    )
    check.add_argument(
        "--notify-cmd", action="append", metavar="CMD",
        help="run CMD once per new update, ex: 'notify-send {title} {url}' (repeatable)",
    )
    notify_mode = check.add_mutually_exclusive_group()
    notify_mode.add_argument(
        "--notify", action="store_true",
        help="send notifications even with --all or --no-save",
    )
    notify_mode.add_argument(
        "--no-notify", action="store_true", help="send no notifications this run"
    )

    sub.add_parser("sources", help="list available sources")

    listing = sub.add_parser(
        "list",
        help="list watched targets and their latest known version, without fetching",
    )
    listing.add_argument(
        "text", nargs="?", metavar="TEXT",
        help="targets names containing TEXT",
    )
    listing.add_argument(
        "-s", "--source", action="append", dest="sources",
        help="only list this source",
    )
    listing.add_argument(
        "--sort", choices=targets_out.SORTS,
        help="name, newest",
    )
    listing.add_argument("--json", action="store_true", help="emit JSON to stdout")
    listing.add_argument("-c", "--config", metavar="CONFIG", help=CONFIG_HELP)
    listing.add_argument("--state", help="path to the state database")

    for name, aliases, help_text, verb, extra in (
        ("add", [], "start watching something", "watch", " [-y] [--no-check] [--installed VERSION]"),
        ("remove", ["rm"], "stop watching something", "stop watching",
         " [--wipe] [--state STATE]"),
    ):
        edit = sub.add_parser(
            name, aliases=aliases, help=help_text,
            usage=f"%(prog)s [-h] [-c CONFIG] [--test]{extra} [SOURCE] ENTRY [ENTRY ...]",
        )
        edit.add_argument(
            "words", nargs="+", metavar="ENTRY",
            help=f"what to {verb}, ex: python/cpython or URL. Put the source first "
            "(git, npm, steam, ...) when the entry doesn't include it",
        )
        edit.add_argument("-c", "--config", metavar="CONFIG", help=CONFIG_HELP)
        edit.add_argument("--test", action="store_true", help="show changes without writing")
        if name == "add":
            edit.add_argument(
                "-y", "--yes", action="store_true",
                help="look up a link's source without confirmation, and add the best match",
            )
            edit.add_argument(
                "--no-check", action="store_true",
                help="add a web page link as given, without fetching it's source or asking",
            )
            edit.add_argument(
                "--installed", metavar="VERSION",
                help="the version you have: only later releases are reported, starting with the first check",
            )
        if name == "remove":
            edit.add_argument(
                "--wipe", action="store_true",
                help="also delete full history",
            )
            edit.add_argument("--state", help="path to the state database")

    have = sub.add_parser(
        "installed", help="set the version you have of something watched",
        usage="%(prog)s [-h] [-c CONFIG] [--test] [SOURCE] ENTRY (VERSION | --clear)",
    )
    have.add_argument(
        "words", nargs="+", metavar="ENTRY",
        help="what's watched, as `add` takes it, then the version you have. "
        "Only releases after it are reported",
    )
    have.add_argument("--clear", action="store_true", help="forget the version you have")
    have.add_argument("-c", "--config", metavar="CONFIG", help=CONFIG_HELP)
    have.add_argument("--state", help="path to the state database")
    have.add_argument("--test", action="store_true", help="show changes without writing")

    imports = sub.add_parser(
        "import",
        help="watch dependencies from a package.json, composer.json, requirements.txt, pyproject.toml, go.mod, Cargo.toml, Gemfile, or Brewfile, "
        "a feed reader's OPML, or a winget export",
    )
    imports.add_argument(
        "files", nargs="+", metavar="FILE",
        help="package.json, composer.json, requirements.txt, pyproject.toml, go.mod, Cargo.toml, Gemfile, Brewfile, .opml, or winget export JSON",
    )
    imports.add_argument(
        "--format", choices=list(READERS),
        help="read each FILE as this when not named",
    )
    imports.add_argument("-c", "--config", metavar="CONFIG", help=CONFIG_HELP)
    imports.add_argument("--test", action="store_true", help="show changes without writing")

    exports = sub.add_parser(
        "export",
        help="print what you watch as OPML, a Brewfile, requirements.txt, or package.json",
    )
    exports.add_argument(
        "format", metavar="FORMAT", type=_export_format,
        help="OPML (feeds, for a feed reader), Brewfile (homebrew), requirements.txt (pypi), "
        "or package.json (npm)",
    )
    exports.add_argument(
        "-s", "--source", action="append", dest="sources",
        help="only export this source (repeatable)",
    )
    exports.add_argument("-c", "--config", metavar="CONFIG", help=CONFIG_HELP)
    exports.add_argument("--state", help="path to the state database")

    scans = sub.add_parser(
        "scan",
        help="watch sources installed on this machine (needs youpdated[scanning])",
    )
    scans.add_argument(
        "--only", action="append", metavar="SCANNER",
        help="run only this scanner (repeatable), such as steam, homebrew, or apps",
    )
    scans.add_argument("-c", "--config", metavar="CONFIG", help=CONFIG_HELP)
    scans.add_argument("--test", action="store_true", help="show changes without writing")

    editor = sub.add_parser("edit", help="open the config in your editor")
    editor.add_argument("-c", "--config", metavar="CONFIG", help=CONFIG_HELP)
    editor.add_argument("--state", help="path to the state database")

    init = sub.add_parser("init", help="write a starter config file, or a new named config")
    init.add_argument(
        "name", nargs="?", metavar="NAME",
        help="create a named config, separate from the others with its own history",
    )
    init.add_argument("-c", "--config", help="where to write it: a config's name, or a path")
    init.add_argument("-f", "--force", action="store_true", help="overwrite an existing file")
    init.add_argument(
        "-e", "--encrypt", action="store_true",
        help="write it encrypted",
    )

    for name, help_text in (
        ("encrypt", "encrypt the config and history with a passphrase"),
        ("decrypt", "convert an encrypted setup back to plain files"),
    ):
        crypt = sub.add_parser(name, help=help_text)
        crypt.add_argument("-c", "--config", metavar="CONFIG", help=CONFIG_HELP)
        crypt.add_argument("--state", help="path to the state database")

    rekey = sub.add_parser(
        "passphrase",
        help="change an encrypted setup's passphrase, and its key",
        description=(
            "Changes the passphrase and makes a new key. The apps ask for the passphrase again, and a key in "
            "the OS keystore or a keyfile will stop working."
        ),
    )
    rekey.add_argument("-c", "--config", metavar="CONFIG", help=CONFIG_HELP)
    rekey.add_argument("--state", help="path to the state database")
    keeping = rekey.add_mutually_exclusive_group()
    keeping.add_argument(
        "--keep-key", action="store_true",
        help="keep the key, so remembered keys keep working (an old backup will still open to it with the old passphrase)",
    )
    keeping.add_argument(
        "--rotate-only", action="store_true", help="keep the passphrase and only make a new key",
    )

    keys = sub.add_parser(
        "keystore",
        help="remember an encrypted setup's key, so it can open without the passphrase",
        description=(
            "The key for encrypted setup opens it without the passphrase. `add` keeps it in the OS "
            "keystore, read on a terminal or with $YOUPDATED_KEYRING=1. `export` prints a keyfile for "
            "$YOUPDATED_KEYFILE for cron. Both will stop working when `youpdated passphrase` makes a new key."
        ),
    )
    keys.add_argument(
        "action", choices=["status", "add", "remove", "export"], nargs="?", default="status",
        help="status (default), add, remove, or export (to stdout, which must not be a terminal)",
    )
    keys.add_argument("-c", "--config", metavar="CONFIG", help=CONFIG_HELP)
    keys.add_argument("--state", help="path to the state database")

    optional = sub.add_parser(
        "extras",
        help="list the optional packages, or add one",
        description=(
            "With no action, lists the optional packages, what each adds, and if they're installed. "
            "`install` adds one with the correct command (based on how Youpdated was installed): pipx, uv, or pip."
        ),
    )
    optional_actions = optional.add_subparsers(dest="action", metavar="ACTION")
    adding = optional_actions.add_parser(
        "install", help="add optional packages to this install",
        description="Runs the command to add them to this install.",
    )
    adding.add_argument(
        "names", nargs="+", metavar="EXTRA", choices=list(extras.BY_NAME),
        help=f"one or more of: {', '.join(extras.BY_NAME)}",
    )
    adding.add_argument("--test", action="store_true", help="show the command without running it")
    adding.add_argument("-y", "--yes", action="store_true", help="skip confirmation")

    configs = sub.add_parser(
        "configs",
        help="list, rename, merge, or remove configs, or choose the default",
        description="With no action, list every config. Pick one on any command with -c NAME.",
    )
    configs.add_argument("--json", action="store_true", help="emit JSON to stdout")
    actions = configs.add_subparsers(dest="action", metavar="ACTION")
    remove_config = actions.add_parser(
        "remove", aliases=["rm"], help="delete a named config and its history",
    )
    remove_config.add_argument("name", metavar="NAME", help="the config to delete")
    remove_config.add_argument("-y", "--yes", action="store_true", help="skip confirmation")
    remove_config.add_argument(
        "--test", action="store_true", help="list what would be deleted without deleting"
    )
    set_default = actions.add_parser(
        "set-default", help="choose the default config, here and in the desktop apps",
    )
    set_default.add_argument("name", metavar="NAME", help="the config to use")
    rename_config = actions.add_parser("rename", help="rename a config and its history")
    rename_config.add_argument("old", metavar="OLD", help="the config to rename")
    rename_config.add_argument("new", metavar="NEW", help="its new name")
    rename_config.add_argument("-y", "--yes", action="store_true", help="skip confirmation")
    rename_config.add_argument("--test", action="store_true", help="show what would be renamed without renaming")
    merge_configs = actions.add_parser(
        "merge",
        help="add what configs follow, and their histories, to another",
        description="Adds what each config follows, with its rules and history, to another config. That config's settings and rules are kept.",
    )
    merge_configs.add_argument("names", nargs="+", metavar="NAME", help="a config to merge")
    merge_configs.add_argument("--into", metavar="NAME", help="the config to add to (default: the default config)")
    merge_configs.add_argument("--delete", action="store_true", help="delete the merged configs afterward")
    merge_configs.add_argument(
        "--decrypt", action="store_true",
        help="allow merging an encrypted config into one that isn't encrypted",
    )
    merge_configs.add_argument("-y", "--yes", action="store_true", help="skip confirmation")
    merge_configs.add_argument("--test", action="store_true", help="show what would be merged without merging")

    uninstall = sub.add_parser(
        "uninstall",
        help="remove all Youpdated files and the package",
    )
    uninstall.add_argument("-c", "--config", help="also remove this config file")
    uninstall.add_argument("--state", help="also remove this state database")
    uninstall.add_argument(
        "--keep-config", action="store_true", help="delete files and package but keep config files"
    )
    uninstall.add_argument(
        "--keep-package", action="store_true", help="delete files but keep the package installed"
    )
    uninstall.add_argument(
        "--keep-app",
        action="store_true",
        help="keep desktop app settings, remembered key, and registrations",
    )
    uninstall.add_argument(
        "--test", action="store_true", help="list removals without deleting"
    )
    uninstall.add_argument(
        "-y", "--yes", action="store_true", help="skip confirmation"
    )

    api = sub.add_parser(
        "api",
        help="JSON interface for desktop apps",
        description="`serve` uses JSON lines on stdin and stdout",
    )
    api.add_argument("op", metavar="OP", help="serve, or an op, ex: status, inbox.list")
    api.add_argument("--json", action="store_true", help="print the reply as JSON (always on)")
    api.add_argument("--params", metavar="JSON", help="op's params, as JSON")
    api.add_argument("-c", "--config", help="path to a config file")
    api.add_argument("--state", help="path to the state database")

    return parser


def cmd_sources(console: Console) -> int:
    console.print("[bold]Available sources[/]\n")
    aliases = all_aliases()
    for name, source in sorted(all_sources().items()):
        console.print(f"  [cyan]{name:<10}[/] {getattr(source, 'summary', '')}")
        for alias in sorted(a for a, of in aliases.items() if of == name):
            console.print(f"  [dim]{alias:<10} same as `{name}`[/]")
    console.print(
        "\n[dim]Add with `youpdated add SOURCE ENTRY`, or under `sources:` in your config.[/]"
    )
    return 0


def _unknown_sources(names: list[str] | None) -> None:
    unknown = set(names or []) - set(all_sources()) - set(all_aliases())
    if unknown:
        raise ConfigError(
            f"unknown source(s): {', '.join(sorted(unknown))}. "
            "Run `youpdated sources` to see all."
        )


def cmd_list(args: argparse.Namespace, console: Console) -> int:
    from .api import target_rows

    _unknown_sources(args.sources)
    state_path = args.state
    passphrase = None
    if _setup_is_encrypted(find_config(args.config), state_path):
        passphrase = _unlock(args.config_name, find_config(args.config), state_path)
        passphrase.derive_ahead(state_path)
    config = load_config(args.config, passphrase=passphrase, allow_empty=True)
    targets, _ = build_targets(config)

    # Doesn't wait for the file lock! Reads the last saved history
    with State(state_path, passphrase=passphrase, read_only=True) as state:
        rows = target_rows(targets, state)
        failing = state.failing()
        # only while a `bump:` rule applies
        bumped = {(t.source, t.key) for t in targets if t.versions.bump}
        highest = {key: item for key, item in state.latest("top").items() if key in bumped}
        last_run = state.last_run()
        last_run_by = state.cache_get("app", "last_run_by")
        last_run_client = state.cache_get(*LAST_RUN_CLIENT)

    now = datetime.now(timezone.utc)
    for row in rows:
        key = (row["source"], row["key"])
        failure = failing.get(key)
        row["last_error"] = failure["message"] if failure else None
        row["stale"] = targets_out.is_stale(row["last_checked"], failure is not None, now)
        row["highest"] = highest.get(key)

    total = len(rows)
    if args.sources:
        wanted = {canonical_name(name) for name in args.sources}
        rows = [row for row in rows if row["source"] in wanted]
    if args.text:
        needle = args.text.casefold()
        rows = [
            row for row in rows
            if needle in row["display"].casefold() or needle in row["key"].casefold()
        ]
    rows = targets_out.sort_rows(rows, args.sort)
    by = last_run_by if last_run_by in ("app", "cli") else None

    if args.json:
        payload = {
            "targets": rows,
            "last_run": stamp(last_run) if last_run else None,
            "last_run_by": by,
            "last_run_client": last_run_client if by == "app" else None,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0
    if not total:
        console.print(
            "[dim]Not watching anything yet. Start with `youpdated add`, "
            "or `youpdated import` for a dependency file.[/]"
        )
        return 0
    targets_out.render(
        rows,
        console,
        flat=args.sort == "newest",
        total=total,
        last_run=last_run,
        last_run_by=by,
    )
    return 0


def _edit_plan(command: str, words: list[str]) -> list[tuple[str, list[str]]]:
    """``[SOURCE] ENTRY...`` as (source, entries): source first, or one per entry"""
    if get_source(words[0]) is not None:
        if len(words) == 1:
            raise ConfigError(f"name what to change: youpdated {command} {words[0]} ENTRY")
        return [(words[0], words[1:])]
    plan: dict[str, list[str]] = {}
    for word in words:
        source, entry = guess_source(word, command)
        plan.setdefault(source, []).append(entry)
    return list(plan.items())


# An entry is a string, or from a scan a mapping. Mappings are named by their `entry_text`
Plan = list[tuple[str, list[Any]]]
# Picks what to add once the config is read: (text, path, unlocked) -> plan, or None to cancel
Picker = Callable[[str, Path, "crypto.Unlocked | None"], "Plan | None"]


class _Canceled(Exception):
    """Ctrl-C or the end of input at a prompt"""


def cmd_add(args: argparse.Namespace, console: Console) -> int:
    """`add`. A value only findable with a fetch is completed once confirmed. The rest is added as is, nothing sent"""
    if args.installed is not None:
        args.installed = parse_installed(args.installed, "--installed: ", "--installed")
        if sum(len(entries) for _, entries in _edit_plan("add", args.words)) != 1:
            raise ConfigError("--installed is the version of one entry; add the others separately")
    if args.no_check:
        return cmd_edit(args, console, _edit_plan("add", args.words))
    items = _add_items(args.words)
    try:
        items = _confirm_detected(console, items, asking=sys.stdin.isatty() and not args.yes)
    except _Canceled:
        console.print("[dim]Canceled. Nothing was written.[/]")
        return 1
    if not items:
        return 0
    checked = [item for item in items if item.check]
    plain = [(i.source, i.entry) for i in items if not i.check and i.entry is not None]
    if not checked:
        return cmd_edit(args, console, _grouped(plain))
    interactive = sys.stdin.isatty()

    def pick(text: str, path: Path, passphrase: crypto.Unlocked | None) -> Plan | None:
        try:
            fetching = args.yes or (interactive and _fetch_allowed(console, checked))
        except _Canceled:
            console.print("[dim]Canceled. Nothing was sent.[/]")
            return None
        if fetching:
            choosing = interactive and not (args.yes or args.test)
            found = _looked_up(console, checked, text, path, args.state, passphrase, choosing)
        else:
            found = _as_given(console, checked)
            # Only videos, none of them added
            if not (plain or found):
                return None
        return None if found is None else _grouped([*plain, *found])

    return cmd_edit(args, console, pick=pick)


def _fetch_allowed(console: Console, items: list[_AddItem]) -> bool:
    """If the user lets ``items`` be fetched to look them up"""
    for item in items:
        why = "to find its channel" if item.entry is None else "to look for its feed or version"
        console.print(f"{escape(item.value)} [dim]would be fetched {why}[/]")
    noun = "it" if len(items) == 1 else "them"
    given = ", n adds as given" if any(item.entry is not None for item in items) else ""
    prompt = f"Fetch {noun}? [Y/n{given}] "
    while True:
        answer = _ask(prompt)
        if answer is None:
            raise _Canceled
        if answer in ("", "y", "yes"):
            return True
        if answer in ("n", "no"):
            return False


def _as_given(console: Console, items: list[_AddItem]) -> list[tuple[str, str]]:
    """``(source, entry)`` of ``items`` that can be added without a fetch"""
    found = []
    for item in items:
        if item.entry is not None:
            found.append((item.source, item.entry))
        else:
            console.print(
                f"[yellow]Not added[/] {escape(item.value)}: it's a video, and its channel is "
                "found on its page. Re-run with [bold]--yes[/] to fetch it, or name the channel."
            )
    return found


@dataclass
class _AddItem:
    value: str
    source: str
    # None until the source fetches it
    entry: str | None
    # Looked up and confirmed before it's added
    check: bool
    # A bare word's possible sources and entries
    choices: dict[str, str] = field(default_factory=dict)


def _add_items(words: list[str]) -> list[_AddItem]:
    """What each value is, checked before sending anything"""
    named = words[0] if get_source(words[0]) is not None else None
    if named is not None and len(words) == 1:
        raise ConfigError(f"name what to change: youpdated add {named} ENTRY")
    items = []
    for value in words[1:] if named is not None else words:
        resolving = preview.resolver(value.strip(), named)
        if resolving is not None:
            items.append(_AddItem(value.strip(), resolving, None, check=True))
            continue
        if named is None and is_bare(value):
            found = candidates(value)
            if not found:
                guess_source(value, "add")
            items.append(_AddItem(value.strip(), "", None, check=False, choices=found))
            continue
        source, entry = (named, value) if named is not None else guess_source(value, "add")
        try:
            preview.target(source, entry)
        except ConfigEntryError as exc:
            raise ConfigError(str(exc)) from exc
        fallback = named is None and getattr(get_source(source), "fallback", False)
        items.append(_AddItem(value, source, entry, check=fallback))
    return items


def _confirm_detected(console: Console, items: list[_AddItem], asking: bool) -> list[_AddItem]:
    """``items`` with each bare word's source settled"""
    if not asking:
        for item in items:
            if len(item.choices) > 1:
                raise ambiguous(item.value, list(item.choices))
    kept = []
    for item in items:
        if not item.choices:
            kept.append(item)
            continue
        picked = _detected(console, item.value, item.choices, asking)
        if picked is None:
            console.print(f"[dim]Left out {escape(item.value)}[/]")
            continue
        item.source, item.entry = picked
        kept.append(item)
    return kept


def _detected(
    console: Console, value: str, choices: dict[str, str], asking: bool
) -> tuple[str, str] | None:
    """``(source, entry)`` taken for the bare word ``value``"""
    names = list(choices)
    if len(names) == 1:
        console.print(f"{escape(value)} [dim]source detected:[/] {_source_line(names[0])}")
        if not asking:
            return names[0], choices[names[0]]
        while True:
            answer = _ask("Add it? [Y/n] ")
            if answer is None:
                raise _Canceled
            if answer in ("", "y", "yes"):
                return names[0], choices[names[0]]
            if answer in ("n", "no"):
                return None
    console.print(f"{escape(value)} [dim]could be:[/]")
    for number, name in enumerate(names, 1):
        console.print(f"  {number}. {_source_line(name)}")
    numbers = "/".join(str(n) for n in range(1, len(names) + 1))
    while True:
        answer = _ask(f"Add which? [{numbers}/n] ")
        if answer is None:
            raise _Canceled
        if answer in ("n", "no"):
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(names):
            name = names[int(answer) - 1]
            return name, choices[name]


def _source_line(name: str) -> str:
    summary = getattr(get_source(name), "summary", "")
    return f"[cyan]{escape(name)}[/]" + (f" [dim]({escape(summary)})[/]" if summary else "")


def _grouped(pairs: Iterable[tuple[str, str]]) -> Plan:
    plan: dict[str, list[str]] = {}
    for source, entry in pairs:
        plan.setdefault(source, []).append(entry)
    return list(plan.items())


def _looked_up(
    console: Console,
    items: list[_AddItem],
    text: str,
    path: Path,
    state_path: Path,
    passphrase: crypto.Unlocked | None,
    choosing: bool,
) -> list[tuple[str, str]] | None:
    """``(source, entry)`` to add"""
    config = parse_config_text(text, path)
    if names_itself_privately(config, passphrase is not None):
        if _named_ua_confirmed_at(state_path, passphrase):
            console.print(f"[yellow]warning:[/] {escape(NAMED_UA_WARNING)}")
        elif not sys.stdin.isatty():
            raise ConfigError(NAMED_UA_UNCONFIRMED)
        elif _confirm_named_ua(console):
            _record_named_ua(state_path, passphrase, console)
        else:
            console.print("[dim]Canceled. Nothing was sent.[/]")
            return None

    chosen: list[tuple[str, str]] = []
    failed = 0
    with Client(config.privacy) as client:
        for item in items:
            entry, why = item.entry, None
            if entry is None:
                try:
                    with console.status(f"Looking up {escape(item.value)}..."):
                        entry, why = preview.resolve(item.source, item.value, client)
                except Exception as exc:
                    console.print(
                        f"[red]Couldn't look up[/] {escape(item.value)}: {escape(str(exc))}"
                    )
                    failed += 1
                    continue
            change = add_to_config(text, item.source, [entry])
            if change.skipped:
                watched = change.watched_as.get(entry, entry)
                console.print(
                    f"[dim]Already watching {escape(watched)} under {escape(item.source)}[/]"
                )
                continue
            try:
                with console.status(f"Checking {escape(item.value)}..."):
                    found = preview.options(
                        item.source, entry, client, why=why, track_latest=config.track_latest
                    )
            except ConfigEntryError as exc:
                raise ConfigError(str(exc)) from exc
            try:
                option = _choose(console, item.value, found, choosing)
            except _Canceled:
                console.print("[dim]Canceled. Nothing was written.[/]")
                return None
            if option is None:
                console.print(f"[dim]Left out {escape(item.value)}[/]")
            else:
                chosen.append((option.source, option.entry))
    if failed == len(items):
        return None
    return chosen


def _choose(console: Console, value: str, found: list[Option], choosing: bool) -> Option | None:
    """The option to add for ``value``"""
    console.print(f"[bold]{escape(value)}[/]")
    several = len(found) > 1
    for number, option in enumerate(found, 1):
        lead = f"{number}. " if several else ""
        console.print(f"  {lead}{_option_line(option)}")
        console.print(f"  {' ' * len(lead)}  {_option_found(option)}")
    if not (choosing and several):
        return found[0]
    default = found[0] if found[0].error is None else None
    numbers = "/".join(str(n) for n in range(1, len(found) + 1))
    enter = ", Enter for 1" if default is not None else ""
    while True:
        answer = _ask(f"Add which? [{numbers}/n{enter}] ")
        if answer is None:
            raise _Canceled
        if not answer:
            return default
        if answer in ("n", "no"):
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(found):
            return found[int(answer) - 1]


def _option_line(option: Option) -> str:
    line = f"[cyan]{escape(option.source)}[/] {escape(option.entry)}"
    return line + (f" [dim]({escape(option.why)})[/]" if option.why else "")


def _option_found(option: Option) -> str:
    if option.error is not None:
        return f"[yellow]couldn't check it:[/] {escape(option.error)}"
    name = escape(option.target.display)
    newest = option.newest
    if newest is None:
        return f"{name} [dim]lists nothing yet[/]"
    title = newest.title
    if newest.version and newest.version not in title:
        title = f"{title} ({newest.version})"
    when = f" [dim]{newest.published:%Y-%m-%d}[/]" if newest.published else ""
    return f"{name}, newest: {escape(title)}{when}"


def cmd_edit(
    args: argparse.Namespace,
    console: Console,
    plan: Plan | None = None,
    *,
    pick: Picker | None = None,
    labels: Mapping[tuple[str, str], str] | None = None,
    installed: Mapping[tuple[str, str], str] | None = None,
) -> int:
    """`add`/`remove`, or `import`/`scan` with the ``plan`` it read. ``pick`` makes the plan once the config is read.
    ``labels`` names (source, entry) pairs whose entry doesn't say what they are.
    ``installed`` is the version of (source, entry) pairs: set on those added, and changed on those
    already watched with one. `add --installed` sets it either way"""
    adding = args.command in ("add", "import", "scan")
    wipe = getattr(args, "wipe", False)
    if plan is None and pick is None:
        plan = _edit_plan(args.command, args.words)
    path = require_config(args.config)
    state_path = args.state
    config_locked = crypto.is_encrypted_file(path)
    state_locked = wipe and state_path.is_file() and crypto.is_encrypted_file(state_path)
    passphrase = _unlock(args.config_name, path, state_path) if config_locked or state_locked else None

    text = edited = read_config_text(path, passphrase)
    if pick is not None:
        plan = pick(text, path, passphrase if config_locked else None)
        if plan is None:
            return 1
    assert plan is not None
    changes = []
    for source, entries in plan:
        change = (add_to_config if adding else remove_from_config)(edited, source, entries)
        edited = change.text
        changes.append(change)
    edited, have = _set_installed_found(edited, changes, installed, getattr(args, "installed", None))

    for change in changes:
        if adding and change.skipped:
            # one line per source, an import can skip a lot
            watched = dict.fromkeys(change.watched_as.get(s, s) for s in change.skipped)
            console.print(
                f"[dim]Already watching {escape(', '.join(watched))} "
                f"under {escape(change.section)}[/]"
            )
        elif not adding:
            for entry in change.skipped:
                console.print(
                    f"[yellow]Not watching {escape(entry)}[/] under {escape(change.section)}"
                )
    for change in changes if adding else ():
        for entry in change.applied:
            name = (labels or {}).get((change.section, entry))
            if name:
                console.print(f"[dim]{escape(change.section)} {escape(entry)} is[/] {escape(name)}")
    applied = [c for c in changes if c.applied]
    wiped = [c for c in changes if c.dropped] if wipe else []
    if not applied and not wiped and not have:
        return 0

    if args.test:
        diff = difflib.unified_diff(
            text.splitlines(), edited.splitlines(), str(path), str(path), n=1, lineterm=""
        )
        for line in diff:
            console.print(escape(line))
        for change in wiped:
            console.print(
                f"would forget the history of {escape(change.section)}: "
                f"{escape(', '.join(change.dropped_keys))}"
            )
        console.print("\n[dim]--test: nothing was written.[/]")
        return 0

    # history first
    if wiped and state_path.is_file():
        with State(state_path, passphrase=passphrase if state_locked else None) as state:
            for change in wiped:
                source = get_source(change.section)
                urls = requested_urls(source, change.dropped, state)
                seen, validators = state.forget(
                    change.section,
                    change.dropped_keys,
                    getattr(source, "caches", ()),
                    urls,
                    shared=getattr(source, "shared_caches", ()),
                )
                console.print(
                    f"Forgot the history of {escape(', '.join(change.dropped_keys))} "
                    f"[dim]({seen} seen item(s), {validators} cached address(es))[/]"
                )
    elif wiped:
        console.print("[dim]No history to forget.[/]")

    if applied or have:
        write_config(path, edited, passphrase if config_locked else None)
    verb, where = ("Added", "under") if adding else ("Removed", "from")
    for change in applied:
        console.print(
            f"{verb} {escape(', '.join(change.applied))} {where} "
            f"[cyan]{escape(change.section)}[/] in [bold]{escape(str(path))}[/]"
        )
    for source, entry, version in have:
        console.print(f"[dim]{escape(source)} {escape(entry)} is installed at[/] {escape(version)}")
    if adding and applied:
        added = {(canonical_name(c.section), e) for c in applied for e in c.applied}
        behind = any((source, entry) in added for source, entry, _ in have)
        console.print(
            "[dim]The next check records what exists, then what changes"
            + ("; releases after an installed version are reported right away" if behind else "")
            + ".[/]"
        )
    return 0


def _set_installed_found(
    text: str,
    changes: list[Change],
    installed: Mapping[tuple[str, str], str] | None,
    given: str | None,
) -> tuple[str, list[tuple[str, str, str]]]:
    """``text`` with the installed versions of what ``changes`` added or found watched, and (source, entry, version) of each set.
    ``given`` is `add --installed`'s, for the one entry"""
    have: list[tuple[str, str, str]] = []
    for change in changes:
        source = canonical_name(change.section)
        for entry, added in [(e, True) for e in change.applied] + [(e, False) for e in change.skipped]:
            version = given or (installed or {}).get((source, entry))
            if not version:
                continue
            keys = sorted(keys_of(source, change.entries.get(entry, entry)))
            if not keys:
                continue
            try:
                done = set_installed(text, source, keys[0], version, only_listed=not (added or given))
            except ConfigError:
                continue
            if done.applied:
                text = done.text
                have.append((source, entry, version))
    return text, have


def cmd_installed(args: argparse.Namespace, console: Console) -> int:
    """`installed [SOURCE] ENTRY VERSION`: the entry's `installed:` set, or taken out with --clear"""
    words = list(args.words)
    version = None
    if not args.clear:
        if len(words) < 2:
            raise ConfigError(
                "name what's watched and the version you have: youpdated installed [SOURCE] ENTRY VERSION"
            )
        version = parse_installed(words.pop(), "", "VERSION")
    plan = _edit_plan("installed", words)
    if len(plan) != 1 or len(plan[0][1]) != 1:
        raise ConfigError("name one entry: youpdated installed [SOURCE] ENTRY VERSION")
    source, (entry,) = plan[0]
    source = canonical_name(source)
    keys = sorted(keys_of(source, entry))

    path = require_config(args.config)
    locked = crypto.is_encrypted_file(path)
    passphrase = _unlock(args.config_name, path, args.state) if locked else None
    text = read_config_text(path, passphrase)
    found = [hit for key in keys for hit in watching(text, source, key)]
    if not found:
        console.print(
            f"[yellow]Not watching {escape(entry)}[/] under {escape(source)}. Add it with "
            f"`youpdated add {escape(source)} {escape(entry)} --installed {escape(version or 'VERSION')}`."
        )
        return 1
    change = set_installed(text, source, keys[0], version)
    if not change.applied:
        what = f"already installed at {version}" if version else "has no installed version"
        console.print(f"[dim]{escape(source)} {escape(entry)} {escape(what)}.[/]")
        return 0
    if args.test:
        diff = difflib.unified_diff(
            text.splitlines(), change.text.splitlines(), str(path), str(path), n=1, lineterm=""
        )
        for line in diff:
            console.print(escape(line))
        console.print("\n[dim]--test: nothing was written.[/]")
        return 0
    write_config(path, change.text, passphrase)
    if version is None:
        console.print(f"Cleared the installed version of {escape(entry)} under [cyan]{escape(source)}[/]")
        return 0
    console.print(f"{escape(entry)} under [cyan]{escape(source)}[/] is installed at [bold]{escape(version)}[/]")
    newest = _recorded_newest(args.state, source, keys, passphrase)
    if newest is not None and newer_than(newest, version):
        console.print(f"[yellow]{escape(newest)} is out[/], seen by an earlier check.")
    elif newest is not None:
        console.print(f"[dim]Up to date with {escape(newest)}, the latest an earlier check saw.[/]")
    return 0


def _recorded_newest(
    state_path: Path, source: str, keys: list[str], passphrase: crypto.Unlocked | None
) -> str | None:
    """The highest version earlier checks recorded for ``keys``, if the history can be read without asking"""
    if not state_path.is_file() or (crypto.is_encrypted_file(state_path) and passphrase is None):
        return None
    try:
        with State(state_path, passphrase=passphrase, read_only=True) as state:
            recorded = [state.latest(kind) for kind in ("latest", "top")]
    except Exception:
        return None
    versions = [
        item.get("version") for found in recorded for key in keys
        if (item := found.get((source, key))) and release(item.get("version")) is not None
    ]
    best = None
    for version in versions:
        if best is None or newer_than(version, best):
            best = version
    return best


def cmd_import(args: argparse.Namespace, console: Console) -> int:
    found = Found()
    # files first
    for name in args.files:
        read_file(Path(name).expanduser(), found, args.format)
    return _add_found(args, console, found, "Nothing to watch in these files.")


def cmd_export(args: argparse.Namespace, console: Console) -> int:
    """the watched targets as ``args.format``"""
    from . import exporters
    from .sources.youtube import CHANNEL_CACHE

    _unknown_sources(args.sources)
    kind = args.format
    fmt = exporters.FORMATS[kind]
    state_path = args.state
    passphrase = None
    if _setup_is_encrypted(find_config(args.config), state_path):
        passphrase = _unlock(args.config_name, find_config(args.config), state_path)
        passphrase.derive_ahead(state_path)
    config = load_config(args.config, passphrase=passphrase, allow_empty=True)
    targets, _ = build_targets(config)
    if args.sources:
        wanted = {canonical_name(name) for name in args.sources}
        targets = [t for t in targets if t.source in wanted]
    labels: dict[str, str] = {}
    channel_ids: dict[str, str] = {}
    if fmt.sources is None:
        with State(state_path, passphrase=passphrase, read_only=True) as state:
            labels = state.cache_items("app", "label:")
            channel_ids = state.cache_items(CHANNEL_CACHE)
    exported = exporters.collect(kind, targets, labels, channel_ids)

    sys.stdout.write(exporters.render(kind, exported))
    sys.stdout.flush()
    count = exported.count
    console.print(f"Exported {count} {fmt.noun[count != 1]}.")
    if passphrase is not None and count:
        done = "your feed reader has it" if fmt.sources is None else "you're done with it"
        console.print(
            "[yellow]Warning:[/] this setup is encrypted, but the export is not: it lists what you "
            f"follow in plaintext. Delete it once {done}."
        )
    if exported.left_out:
        left = ", ".join(f"{source} ({n})" for source, n in sorted(exported.left_out.items()))
        if fmt.sources is None:
            console.print(f"[dim]Left out, with no feed a reader can follow: {escape(left)}[/]")
        elif not args.sources:
            n = sum(exported.left_out.values())
            console.print(
                f"[dim]A {kind} holds only {' and '.join(fmt.sources)}: left out {n} "
                f"target{'s' * (n != 1)} of other sources.[/]"
            )
        else:
            console.print(f"[dim]Left out, which a {kind} can't hold: {escape(left)}[/]")
    if exported.unresolved:
        console.print(
            f"[yellow]Left out[/] {escape(', '.join(exported.unresolved))}[dim]: its feed is known "
            "after a `youpdated check`[/]"
        )
    return 0


def cmd_scan(args: argparse.Namespace, console: Console) -> int:
    # The scanners live in their own package. This hands their findings to the config editor, like `import`.
    try:
        import youpdated_scanning  # type: ignore[import-not-found]
    except ImportError:
        hint = extras.install_hint(
            "scanning", "Scanning this machine needs youpdated-scanning, which isn't part of the default install"
        )
        console.print(f"[red]Error:[/] {escape(hint)}")
        return 1
    known = list(youpdated_scanning.SCANNERS)
    unknown = [name for name in args.only or () if name not in known]
    if unknown:
        console.print(
            f"[red]Error:[/] no scanner named {escape(', '.join(unknown))}; "
            f"expected one of {escape(', '.join(known))}"
        )
        return 1
    found = Found()
    installed = youpdated_scanning.scan(found, args.only)
    # Each is named as `add` reports it, a mapping entry as its YAML line
    named = [(item, (item.source, entry_text(item.entry))) for item in installed]
    # A Steam app id doesn't say which game it is, and the config only gets the id
    labels = {pair: item.name for item, pair in named if item.name and not _names(pair[1], item.name)}
    # An App Store app is found by its bundle id, and the config may list it by number
    aliases = {pair: item.aliases for item, pair in named if item.aliases}
    # A scanner gives a version only when it compares with its source's releases
    versions = {pair: item.version for item, pair in named if getattr(item, "version", None)}
    return _add_found(
        args, console, found, "Found nothing to watch on this machine.", labels, aliases, versions
    )


def _names(entry: str, name: str) -> bool:
    """``entry`` spells ``name`` out, ignoring case and punctuation: ``com.apple.dt.Xcode`` names Xcode"""
    letters = "".join(char for char in name.casefold() if char.isalnum())
    return bool(letters) and letters in "".join(char for char in entry.casefold() if char.isalnum())


def _add_found(
    args: argparse.Namespace, console: Console, found: Found, nothing: str,
    labels: Mapping[tuple[str, str], str] | None = None,
    aliases: Mapping[tuple[str, str], tuple[str, ...]] | None = None,
    installed: Mapping[tuple[str, str], str] | None = None,
) -> int:
    """report what ``found`` skipped, then add the rest to the config.
    ``aliases`` are other entries for a (source, entry) pair, which keep it out if the config has one"""
    for what, why in found.skipped:
        console.print(f"[yellow]Skipped[/] {escape(what)} [dim]: {escape(why)}[/]")
    for warning in found.warnings:
        console.print(f"[yellow]Warning:[/] {escape(warning)}")
    if not found.entries:
        console.print(f"[dim]{nothing}[/]")
        return 0
    plan = list(found.entries.items())
    if not aliases:
        return cmd_edit(args, console, plan, labels=labels, installed=installed)
    return cmd_edit(
        args, console, pick=lambda text, *_: _unaliased(console, text, plan, aliases),
        labels=labels, installed=installed,
    )


def _unaliased(
    console: Console, text: str, plan: Plan, aliases: Mapping[tuple[str, str], tuple[str, ...]]
) -> Plan:
    """``plan`` less the entries the config in ``text`` already lists as one of their ``aliases``"""
    kept: Plan = []
    for source, entries in plan:
        handler = get_source(source)
        left = []
        for entry in entries:
            listed = None
            for alias in aliases.get((source, entry_text(entry)), ()):
                if handler is None:
                    break
                try:
                    keys = [target.key for target in handler.targets([alias])]
                except ConfigEntryError:
                    continue
                if any(watching(text, source, key) for key in keys):
                    listed = alias
                    break
            if listed is None:
                left.append(entry)
            else:
                console.print(
                    f"[dim]Already watching {escape(entry_text(entry))} under {escape(source)}, "
                    f"as {escape(entry_text(listed))}[/]"
                )
        if left:
            kept.append((source, left))
    return kept


# An editor returning before this with nothing changed didn't wait for the file
_QUICK_EDITOR = 2.0
_DISCARDED = "[dim]Discarded. Nothing was written.[/]"
_WHEN_SAVED = "Press Enter once you've saved, or Ctrl-C to discard: "
_SET_EDITOR = "Set `settings.editor` in the config, or $VISUAL or $EDITOR, to the one you use."


def _editor_command(configured: str | None = None) -> tuple[list[str], bool]:
    """`settings.editor`, $VISUAL, $EDITOR, then system default"""
    if configured:
        return _configured_editor(configured)
    for name in ("VISUAL", "EDITOR"):
        command = os.environ.get(name, "")
        if command.strip():
            return split_command(command, name=f"${name}"), False
    if sys.platform == "win32":
        return ["notepad"], False
    # a window over ssh would open on the remote screen
    if not (os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY")):
        if sys.platform == "darwin":
            return ["open", "-t"], True
        desktop = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        if desktop and shutil.which("xdg-open"):
            return ["xdg-open"], True
    return ["nano" if shutil.which("nano") else "vi"], False


def _configured_editor(value: str) -> tuple[list[str], bool]:
    """a command, a program's path (spaces and all), or on macOS an app's name or path"""
    path = Path(value).expanduser()
    if sys.platform == "darwin" and path.suffix == ".app":
        return ["open", "-a", os.path.expanduser(value)], True
    if path.is_file():
        return [str(path)], False
    command = split_command(value, name="`settings.editor`")
    if sys.platform == "darwin" and shutil.which(command[0]) is None:
        # like TextEdit or Visual Studio Code
        return ["open", "-a", os.path.expanduser(value)], True
    return command, False


# VS Code and similar editors, by command or macOS app
_VSCODE = frozenset({
    "code", "code-insiders", "code-oss", "codium", "codium-insiders", "cursor", "positron", "windsurf",
    "visual studio code", "visual studio code - insiders", "vscodium", "vscodium - insiders",
})
_NO_LOCAL_HISTORY = {"workbench.localHistory.enabled": False}


def _is_vscode(command: list[str]) -> bool:
    program = command[0]
    if program == "open" and "-a" in command[:-1]:
        program = command[command.index("-a") + 1]
    name = Path(program).name.lower()
    return name.removesuffix(".app").removesuffix(".exe").removesuffix(".cmd") in _VSCODE


def _without_local_history(command: list[str], folder: Path) -> list[str]:
    """``command`` opening ``folder``, with settings that turn local history off in it"""
    (folder / ".vscode").mkdir(mode=0o700)
    crypto.write_private(folder / ".vscode" / "settings.json", json.dumps(_NO_LOCAL_HISTORY).encode("utf-8"))
    if command[0] != "open":
        # A folder opened in a window the user has open would replace what's in it
        command = [arg for arg in command if arg not in ("-r", "--reuse-window", "-n", "--new-window")]
        command.append("--new-window")
    return [*command, str(folder)]


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def _scratch_dir() -> str | None:
    """memory-backed where the system has one"""
    shm = Path("/dev/shm")
    return str(shm) if shm.is_dir() and os.access(shm, os.W_OK) else None


def _run_editor(command: list[str], path: Path) -> int:
    env = {k: v for k, v in os.environ.items() if not keystore.is_unlocking_env(k)}
    process = subprocess.Popen([*command, str(path)], env=env)
    previous = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        return process.wait()
    finally:
        signal.signal(signal.SIGINT, previous)


def _ask(prompt: str) -> str | None:
    try:
        return input(prompt).strip().lower()
    except (EOFError, KeyboardInterrupt):
        return None


def _after_problems(can_save: bool) -> str:
    """`e` to edit again, `s` to save anyway, `d` to discard"""
    allowed = "esd" if can_save else "ed"
    prompt = (
        "edit again, save anyway, or discard? [E/s/d] " if can_save
        else "edit again or discard? [E/d] "
    )
    while True:
        answer = _ask(prompt)
        if answer is None:
            return "d"
        if not answer:
            return "e"
        if answer[0] in allowed:
            return answer[0]


def _draft_problems(text: str, path: Path) -> tuple[list[str], list[str]]:
    try:
        config = parse_config_text(text, path, allow_empty=True, require_format=True)
    except ConfigError as exc:
        return [str(exc)], []
    _, errors = build_targets(config)
    return [f"{e.source}: {e.message}" for e in errors], rule_warnings(config)


def _loads(text: str, path: Path) -> Config | None:
    try:
        return parse_config_text(text, path, allow_empty=True)
    except ConfigError:
        return None


def _named_ua_confirmed(state: State) -> bool:
    return state.cache_get(*NAMED_UA_CONFIRMED) is not None


def _confirm_named_ua(console: Console) -> bool:
    """Warn, then ask"""
    console.print(f"[yellow]Warning:[/] {escape(NAMED_UA_WARNING)}")
    return _ask("Send requests as Youpdated anyway? [y/N] ") in ("y", "yes")


def _named_ua_confirmed_at(state_path: Path, passphrase: crypto.Unlocked | None) -> bool:
    """If the history records the confirmation"""
    if not state_path.is_file():
        return False
    try:
        with State(state_path, passphrase=passphrase) as state:
            return _named_ua_confirmed(state)
    except (StateError, crypto.EncryptionError, OSError):
        return False


def _record_named_ua(state_path: Path, passphrase: crypto.Unlocked | None, console: Console) -> None:
    try:
        with State(state_path, passphrase=passphrase) as state:
            state.cache_set(*NAMED_UA_CONFIRMED, datetime.now(timezone.utc).isoformat())
    except (StateError, crypto.EncryptionError, OSError) as exc:
        console.print(
            f"[yellow]Couldn't record that in the history ({escape(str(exc))}).[/] "
            "The next check will ask again."
        )


def cmd_editor(args: argparse.Namespace, console: Console) -> int:
    """`edit`: the config through a copy, checked, then written back"""
    path = require_config(args.config)
    state_path = args.state
    locked = crypto.is_encrypted_file(path)
    passphrase = _unlock(args.config_name, path, state_path) if locked else None
    before = path.read_bytes()
    named_confirmed = False
    original = read_config_text(path, passphrase)
    loaded = _loads(original, path)

    command, opens = _editor_command(loaded.editor if loaded else None)
    program = shutil.which(command[0])
    if program is None:
        console.print(f"[red]Editor not found:[/] {escape(command[0])}. {_SET_EDITOR}")
        return 1
    name = escape(Path(command[0]).name)

    scratch = _scratch_dir()

    # if proxy is set & encrypted, consider as potentially worried about leakage of config.
    # one that doesn't load might be
    if locked and (loaded is None or loaded.privacy.proxy):
        console.print(
            "[yellow]Warning:[/] this config is encrypted and sends requests through a proxy, "
            "while you edit it, a plaintext copy is kept in "
            f"{escape(scratch or tempfile.gettempdir())}. It is deleted afterward; "
            "your editor or device may keep backups or history elsewhere."
        )
        if _ask("Continue? [y/N] ") not in ("y", "yes"):
            console.print("[dim]Canceled. Nothing was decrypted to disk.[/]")
            return 1

    with tempfile.TemporaryDirectory(
        prefix="youpdated-", dir=scratch, ignore_cleanup_errors=True
    ) as folder:
        draft = Path(folder).resolve() / path.name
        if locked and _is_vscode(command):
            command = _without_local_history(command, draft.parent)
            console.print(
                f"[dim]{name if not opens else 'The editor'} keeps a history of saved files, which is turned off in this "
                "instance. It may ask if you trust the folder: either answer will work.[/]"
            )
        crypto.write_private(draft, original.encode("utf-8"))
        while True:
            shown = _read(draft)
            if not opens:
                console.print(
                    f"[dim]Waiting for {name} to close {escape(path.name)}...[/]"
                )
            started = time.monotonic()
            try:
                status = _run_editor([program, *command[1:]], draft)
            except OSError as exc:
                console.print(f"[red]Cannot run {name}:[/] {escape(str(exc))}")
                return 1
            if status != 0:
                console.print(
                    f"[red]{name} exited with status {status}.[/] "
                    "Nothing was written."
                )
                if opens:
                    console.print(f"[dim]{_SET_EDITOR}[/]")
                return 1

            # a window editor that's still open, so wait for the user instead
            early = time.monotonic() - started < _QUICK_EDITOR and _read(draft) == shown
            if opens or early:
                console.print(
                    f"[dim]Opened {escape(path.name)} in your editor.[/]" if opens
                    else f"[dim]{name} returned right away; if it's still open, edit there.[/]"
                )
                if _ask(_WHEN_SAVED) is None:
                    console.print(_DISCARDED)
                    return 1

            try:
                edited = read_config_text(draft)
            except (ConfigError, OSError) as exc:
                console.print(f"[red]Config error:[/] {escape(str(exc))}")
                if _after_problems(can_save=False) == "e":
                    continue
                console.print(_DISCARDED)
                return 1
            if edited != original:
                edited, fixes = tidy_config(edited)
                for fix in fixes:
                    console.print(f"[dim]Fixed {escape(fix)}[/]")
                if fixes:
                    # so editing again starts from them
                    crypto.write_private(draft, edited.encode("utf-8"))
            if edited == original:
                console.print("[dim]No changes.[/]")
                return 0

            problems, warnings = _draft_problems(edited, path)
            if problems:
                for problem in problems:
                    console.print(f"[red]Config error:[/] {escape(problem)}")
                choice = _after_problems(can_save=True)
                if choice == "d":
                    console.print(_DISCARDED)
                    return 1
                if choice == "e":
                    continue

            drafted = _loads(edited, path)
            if (
                drafted is not None
                and names_itself_privately(drafted, locked)
                and not _named_ua_confirmed_at(state_path, passphrase)
            ):
                if not _confirm_named_ua(console):
                    if _after_problems(can_save=False) == "e":
                        continue
                    console.print(_DISCARDED)
                    return 1
                named_confirmed = True
            break

    for warning in warnings:
        console.print(f"[yellow]Warning:[/] {escape(warning)}")
    try:
        current: bytes | None = path.read_bytes()
    except OSError:
        current = None
    if current != before:
        console.print(f"[yellow]{escape(str(path))} changed while you were editing it.[/]")
        if _ask("Overwrite it with your edits? [y/N] ") not in ("y", "yes"):
            console.print(_DISCARDED)
            return 1
    write_config(path, edited, passphrase)
    console.print(
        f"Saved {'encrypted ' if locked else ''}changes to [bold]{escape(str(path))}[/]"
    )
    if named_confirmed:
        _record_named_ua(state_path, passphrase, console)
    return 0


def cmd_init(args: argparse.Namespace, console: Console) -> int:
    if args.name and args.config:
        raise ConfigError("name the config or give -c, not both")
    # NAME is only ever a name, where -c can be a path
    selected = select(check_name(args.name) if args.name else args.config, create=True)
    path = selected.config or default_config_path()
    try:
        plain = default_name()
    except ConfigError:
        plain = DEFAULT_NAME
    if path.exists() and not args.force:
        console.print(f"[yellow]{escape(str(path))} already exists.[/] Use --force to overwrite.")
        return 1
    # `-c NAME` on the next steps, unless it's the default
    flag = f" -c {selected.name}" if selected.name not in (None, plain) else ""
    if flag:
        console.print(
            f"[dim]`{escape(selected.name or '')}` has its own sources, settings, and history. "
            f"Use it with -c {escape(selected.name or '')} or ${CONFIG_ENV}.[/]"
        )

    if not args.encrypt:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(INIT_CONFIG, encoding="utf-8")
        console.print(f"Wrote starter config to [bold]{escape(str(path))}[/]")
        console.print(
            f"[dim]Change it with `youpdated edit{flag}` or `youpdated add{flag}`, "
            f"then run `youpdated check{flag}`.[/]"
        )
        return 0

    # Encrypted from the first byte:
    # there is no plaintext copy left in free space like `init` then `encrypt`
    crypto.require_backend()
    console.print(
        "[red]There is no recovery if you forget this passphrase.[/] "
        "The config and history will be the only copy.\n"
    )
    passphrase = crypto.prompt_passphrase("New passphrase: ", confirm=True, name=selected.name)
    crypto.write_sealed(path, INIT_CONFIG.encode("utf-8"), crypto.Unlocked(passphrase), crypto.ROLE_CONFIG)

    console.print(f"Wrote encrypted starter config to [bold]{escape(str(path))}[/]")
    console.print(
        f"[dim]Use `youpdated add{flag}` and `youpdated rm{flag}` to change what it watches, and "
        f"`youpdated edit{flag}` for anything else.[/]"
    )
    console.print(
        f"[dim]Every command now asks for the passphrase. Set ${_passphrase_variable(selected.name)} "
        "for unattended runs.[/]"
    )
    return 0


def _passphrase_variable(name: str | None) -> str:
    """The variable to suggest for unattended runs: a named config's own, else the shared one"""
    if name in (None, DEFAULT_NAME):
        return crypto.PASSPHRASE_ENV
    return crypto.passphrase_env(name)


def _unlock(name: str | None, *paths: Path | None) -> crypto.Unlocked:
    return keystore.unlock(name, *paths)


def _role(path: Path, state_path: Path) -> int:
    return crypto.ROLE_HISTORY if path == state_path else crypto.ROLE_CONFIG


def _crypt_paths(args: argparse.Namespace) -> tuple[Path | None, Path]:
    """The config and state files used"""
    return find_config(args.config), args.state


def _setup_is_encrypted(config_path: Path | None, state_path: Path) -> bool:
    """Whether this setup is locked. Either file being encrypted counts."""
    return any(
        path is not None and crypto.is_encrypted_file(path)
        for path in (config_path, state_path)
    )


def cmd_encrypt(args: argparse.Namespace, console: Console) -> int:
    crypto.require_backend()
    config_path, state_path = _crypt_paths(args)
    files = [p for p in (config_path, state_path) if p is not None and p.is_file()]
    if not files:
        console.print("[yellow]Nothing to encrypt.[/] Run `youpdated init` first.")
        return 1

    locked = [p for p in files if crypto.is_encrypted_file(p)]
    todo = [p for p in files if p not in locked]
    if not todo:
        console.print("[dim]Already encrypted:[/]")
        for path in locked:
            console.print(f"  {escape(str(path))}")
        return 0

    if config_path in todo:
        try:
            load_config(config_path)
        except ConfigError as exc:
            console.print(
                f"[yellow]Warning:[/] config does not currently parse: {escape(str(exc))}"
            )

    console.print("[bold]This will encrypt:[/]\n")
    for path in todo:
        console.print(f"  [yellow]{escape(str(path))}[/]")
    console.print(
        "\n[red]There is no recovery if you forget the passphrase.[/] "
        "The files are the only copy."
    )
    if locked:
        console.print("[dim]Enter the passphrase the rest of the setup already uses.[/]")
    console.print()

    passphrase = crypto.Unlocked(
        crypto.prompt_passphrase("New passphrase: ", confirm=not locked, name=args.config_name)
    )

    for path in locked:
        passphrase.open(path.read_bytes(), _role(path, state_path), what=str(path))

    # A running check would write its own copy over converted state
    with state_lock(state_path):
        # Both or neither, so a failure leaves the setup as it was
        crypto.write_together([
            (path, passphrase.seal(path.read_bytes(), _role(path, state_path), crypto.header_of(path)))
            for path in todo
        ])
        for path in todo:
            console.print(f"[green]encrypted[/] {escape(str(path))}")

    console.print(
        "\n[dim]Every command now asks for the passphrase. "
        f"Set ${_passphrase_variable(args.config_name)} for unattended runs.[/]"
    )
    console.print(
        "[dim]The previous plaintext contents may still be recoverable from free "
        "space on the disk[/]"
    )
    return 0


def _new_passphrase() -> str:
    """Never from $YOUPDATED_PASSPHRASE, which holds the current one"""
    import getpass

    if not crypto.stdin_is_terminal():
        raise crypto.EncryptionError("a new passphrase is typed on a terminal, and there is none to ask on")
    try:
        passphrase = getpass.getpass("New passphrase: ")
        if not passphrase:
            raise crypto.EncryptionError("passphrase must not be empty")
        if getpass.getpass("Confirm passphrase: ") != passphrase:
            raise crypto.EncryptionError("passphrases did not match")
    except (EOFError, KeyboardInterrupt) as exc:
        raise crypto.EncryptionError("canceled") from exc
    return passphrase


def cmd_passphrase(args: argparse.Namespace, console: Console) -> int:
    """`passphrase`: a new passphrase and a new key, or one of them"""
    crypto.require_backend()
    config_path, state_path = _crypt_paths(args)
    files = [p for p in (config_path, state_path) if p is not None and crypto.is_encrypted_file(p)]
    if not files:
        console.print("[dim]Nothing is encrypted.[/] `youpdated encrypt` encrypts the setup.")
        return 1

    current = _unlock(args.config_name, *files)
    if args.rotate_only:
        if current.passphrase is None:
            raise crypto.EncryptionError("making a new key under the same passphrase needs the passphrase")
        new = crypto.Unlocked(current.passphrase)
    else:
        console.print("[red]There is no recovery if you forget the passphrase.[/]\n")
        passphrase = _new_passphrase()
        new = crypto.Unlocked(passphrase)

    with state_lock(state_path):
        opened = [
            (path, current.open(path.read_bytes(), _role(path, state_path), what=str(path))[0]) for path in files
        ]
        old_key = current.key
        if args.keep_key and old_key is not None:
            new = crypto.Unlocked(new.passphrase, key=old_key)
            new.rewrap()
        # Both or neither: a config and history under different passphrases would need both to open
        crypto.write_together([
            (path, new.seal(payload, _role(path, state_path), crypto.header_of(path))) for path, payload in opened
        ])
        for path, _ in opened:
            console.print(f"[green]re-encrypted[/] {escape(str(path))}")

    new_key = new.key
    if old_key is not None and (new_key is None or new_key.key_id != old_key.key_id) and keystore.forget(
        old_key.key_id
    ):
        console.print("[dim]Removed the old key from the OS keystore: `youpdated keystore add` to store the new one.[/]")
    if args.keep_key:
        console.print(
            "\n[dim]The key was kept the same, so apps will keep unlocking with it. An older copy of these files still "
            "opens with the old passphrase and can give that key: run `youpdated passphrase` without --keep-key "
            "to make a new one.[/]"
        )
    else:
        console.print(
            "\n[dim]A new key: the apps will ask for the passphrase again, and keyfiles from `youpdated keystore "
            "export` will stop working. An older copy of these files still opens with the passphrase it was written "
            "with, but can no longer give the key for these files.[/]"
        )
    if not args.rotate_only:
        console.print(
            f"[dim]Update ${_passphrase_variable(args.config_name)} wherever it's set for unattended runs.[/]"
        )
    return 0


def cmd_decrypt(args: argparse.Namespace, console: Console) -> int:
    crypto.require_backend()
    config_path, state_path = _crypt_paths(args)
    todo = [
        p for p in (config_path, state_path)
        if p is not None and crypto.is_encrypted_file(p)
    ]
    if not todo:
        console.print("[dim]Nothing is encrypted.[/]")
        return 0

    console.print("[bold]This will write back in plain text:[/]\n")
    for path in todo:
        console.print(f"  [yellow]{escape(str(path))}[/]")
    console.print()

    passphrase = _unlock(args.config_name, *todo)
    with state_lock(state_path):
        # Decrypt everything before writing
        plain = [
            (path, passphrase.open(path.read_bytes(), _role(path, state_path), what=str(path))[0])
            for path in todo
        ]
        crypto.write_together(plain)
        for path, _ in plain:
            console.print(f"[green]decrypted[/] {escape(str(path))}")
    if passphrase.key is not None and keystore.forget(passphrase.key.key_id):
        console.print("[dim]Removed the key from the OS keystore.[/]")
    return 0


def _setup_key(args: argparse.Namespace, files: list[Path], state_path: Path) -> crypto.Key:
    """The key the setup's ``files`` are under, unlocking them"""
    unlocked = _unlock(args.config_name, *files)
    unlocked.open(files[0].read_bytes(), _role(files[0], state_path), what=str(files[0]))
    assert unlocked.key is not None
    return unlocked.key


def cmd_keystore(args: argparse.Namespace, console: Console) -> int:
    """`keystore`: the setup's key in the OS keystore, or a keyfile"""
    config_path, state_path = _crypt_paths(args)
    files = [p for p in (config_path, state_path) if p is not None and crypto.is_encrypted_file(p)]
    action = args.action
    if not files:
        console.print("[dim]Nothing is encrypted, so there's no key.[/] `youpdated encrypt` to encrypt this setup.")
        return 0 if action == "status" else 1

    if action == "status":
        key_id = keystore.key_id_of(*files)
        if key_id is None:
            # key_id_of skips headers that don't parse, and every file here is encrypted
            crypto.header_of(files[0])
            return 1
        console.print(f"Key [bold]{key_id.hex()}[/]")
        if not keystore.keyring_installed():
            console.print("[dim]The OS keystore needs the `keyring` package: `youpdated extras install keyring`.[/]")
            return 0
        try:
            secret = keystore.stored(key_id)
        except crypto.EncryptionError as exc:
            console.print(f"[dim]{escape(str(exc))}[/]")
            return 0
        if secret is not None and crypto.Key(secret).key_id == key_id:
            console.print("[green]In the OS keystore.[/] It unlocks on a terminal, or with $YOUPDATED_KEYRING=1.")
        else:
            console.print("[dim]Not in the OS keystore.[/] `youpdated keystore add` to store it there.")
        return 0

    if action == "remove":
        key_id = keystore.key_id_of(*files)
        if key_id is not None and keystore.remove(key_id):
            console.print("[green]removed[/] the key from the OS keystore")
        else:
            console.print("[dim]The key wasn't in the OS keystore.[/]")
        return 0

    crypto.require_backend()
    if action == "export":
        if sys.stdout.isatty():
            raise crypto.EncryptionError(
                "`keystore export` prints the key: redirect it to a file, like `youpdated keystore export > FILE`"
            )
        key = _setup_key(args, files, state_path)
        sys.stdout.buffer.write(keystore.keyfile_text(key).encode("ascii"))
        sys.stdout.buffer.flush()
        # The id from the file's header, which unlocking checked equals key.key_id
        key_id = keystore.key_id_of(*files)
        assert key_id is not None
        print(
            f"Youpdated: wrote the keyfile for key {key_id.hex()}. Anyone who can read it can open this setup: "
            "put `chmod 600` on it",
            file=sys.stderr,
        )
        return 0

    if not keystore.keyring_installed():
        raise crypto.EncryptionError(keystore.install_hint())
    key = _setup_key(args, files, state_path)
    keystore.store(key)
    console.print(f"[green]added[/] key {key.key_id.hex()} to the OS keystore")
    return 0


def _config_row(name: str, selected: str | None) -> dict[str, Any]:
    """One config for `youpdated configs`. An encrypted config is counted only once unlocked"""
    path = named_config_path(name)
    exists = path.is_file()
    encrypted = exists and crypto.is_encrypted_file(path)
    targets = error = None
    if exists and not encrypted:
        try:
            targets = len(build_targets(load_config(path, allow_empty=True))[0])
        except ConfigError as exc:
            error = str(exc)
    return {
        "name": name,
        "config": str(path),
        "history": str(named_state_path(name)),
        "exists": exists,
        "encrypted": encrypted,
        "targets": targets,
        "error": error,
        "selected": name == selected,
        "default": configs.is_default(name),
    }


def _selected_name() -> tuple[str | None, str | None]:
    """The named config a command without `-c` uses"""
    value = chosen()
    if value is None and project_config() is not None:
        return None, None
    try:
        return select(value).name, None
    except ConfigError as exc:
        # The default always exists or can be created, but `$YOUPDATED_CONFIG=default` needs it to
        return None, str(exc) if value is None else f"${CONFIG_ENV}: {exc}"


def cmd_configs(args: argparse.Namespace, console: Console) -> int:
    if args.action in ("remove", "rm"):
        return cmd_configs_remove(args, console)
    if args.action == "set-default":
        return cmd_configs_set_default(args, console)
    if args.action == "rename":
        return cmd_configs_rename(args, console)
    if args.action == "merge":
        return cmd_configs_merge(args, console)

    selected, unusable = _selected_name()
    rows = [_config_row(name, selected) for name in (DEFAULT_NAME, *named())]
    if args.json:
        print(json.dumps({"configs": rows}, indent=2, ensure_ascii=False))
        return 0

    width = max(len(row["name"]) for row in rows)
    for row in rows:
        mark = "[green]*[/]" if row["selected"] else " "
        if not row["exists"]:
            detail = "[dim]not created[/]"
        elif row["encrypted"]:
            detail = "[yellow]encrypted[/]"
        elif row["error"] is not None:
            detail = "[red]does not load[/]"
        else:
            detail = f"{row['targets']} target{'s' if row['targets'] != 1 else ''}"
        name = escape(row["name"].ljust(width))
        default = "  [dim]default config[/]" if row["default"] and len(rows) > 1 else ""
        console.print(f"{mark} [cyan]{name}[/]  {detail}{default}")
        console.print(f"    [dim]{escape(row['config'])}[/]")
        if row["error"] is not None:
            console.print(f"    [red]{escape(row['error'])}[/]")
    console.print()
    if unusable is not None:
        console.print(f"[yellow]warning:[/] {escape(unusable)}")
    project = project_config()
    if project is not None and chosen() is None:
        console.print(
            f"Commands run here use [bold]{escape(str(project))}[/] instead, with the history of `default`."
        )
    console.print(
        f"[dim]Use one with -c NAME, or set ${CONFIG_ENV}. "
        "Create one with `youpdated init NAME`, and choose the default with "
        "`youpdated configs set-default NAME`.[/]"
    )
    return 0


def _confirmed(console: Console, args: argparse.Namespace, prompt: str) -> bool:
    """``args.yes``, or the user's answer"""
    if args.yes:
        return True
    if not sys.stdin.isatty():
        raise ConfigError("there is no terminal to confirm on; pass --yes")
    if _ask(prompt) in ("y", "yes"):
        return True
    console.print("[dim]Canceled.[/]")
    return False


def cmd_extras(args: argparse.Namespace, console: Console) -> int:
    if args.action == "install":
        return cmd_extras_install(args, console)
    for extra in extras.EXTRAS:
        installed = extras.is_installed(extra.name)
        status = "[green]installed[/]" if installed else "[yellow]not installed[/]"
        console.print(f"[bold]{extra.name:<11}[/] {status}")
        console.print(f"  {escape(extra.summary)}", soft_wrap=False)
        if not installed:
            found = extras.plan([extra.name])
            if found.manual is None:
                console.print(
                    f"  [dim]Add with[/] youpdated extras install {extra.name}  "
                    f"[dim](runs {escape(found.display)})[/]"
                )
            elif found.command:
                console.print(f"  [dim]Add with[/] {escape(found.display)}")
    return 0


def cmd_extras_install(args: argparse.Namespace, console: Console) -> int:
    names = list(dict.fromkeys(args.names))
    if not extras.missing(*names):
        console.print(f"Already installed: {', '.join(names)}.")
        return 0
    found = extras.plan(names)
    if found.manual is not None:
        console.print(f"[red]Not run:[/] {escape(found.manual)}.")
        if found.command:
            console.print(f"  {escape(found.display)}")
        return 1

    console.print(f"This runs:\n  {escape(found.display)}")
    tool = {"pipx": "pipx", "uv": "uv"}.get(found.installer, "pip")
    console.print(
        f"[yellow]Warning:[/] this passes the command to {tool}, which downloads the packages itself. Youpdated's proxy "
        f"setting doesn't apply. {tool} may use its own, like $HTTPS_PROXY."
    )
    if args.test:
        return 0
    if not _confirmed(console, args, "Run it? [y/N] "):
        return 1
    failure = extras.run(found)
    if failure is not None:
        console.print(f"[red]Error:[/] {escape(failure)}")
        return 1
    still = extras.missing(*names)
    if still:
        console.print(
            f"[red]Error:[/] finished, but {escape(', '.join(still))} isn't where this copy of Youpdated "
            f"runs from ({escape(sys.prefix)})"
        )
        return 1
    console.print(f"[green]Added[/] {', '.join(names)}.")
    return 0


def cmd_configs_remove(args: argparse.Namespace, console: Console) -> int:
    name = configs.check_remove(args.name)
    console.print(f"[bold]This deletes config `{escape(name)}`:[/]\n")
    for trace in configs.traces(name):
        console.print(f"  [yellow]{escape(str(trace.path))}[/] [dim]{trace.note}[/]")
    console.print()
    was_default = configs.is_default(name)
    if was_default:
        console.print("[dim]It was the default config. The `default` config will be the default again.[/]")
    if args.test:
        console.print("[dim]--test: nothing was deleted.[/]")
        return 0
    if not _confirmed(console, args, f"Delete `{name}` and its history? [y/N] "):
        return 1

    failed = configs.remove(name)
    for trace, why in failed:
        console.print(f"[red]could not delete[/] {escape(str(trace.path))}: {escape(why)}")
    if failed:
        return 1
    console.print(f"[green]Deleted[/] config `{escape(name)}` and its history.")
    return 0


def _env_config_name() -> str | None:
    """The name in $YOUPDATED_CONFIG, or None for a path or nothing"""
    value = chosen()
    if value is None or not looks_like_name(value):
        return None
    return value.strip().lower()


def cmd_configs_set_default(args: argparse.Namespace, console: Console) -> int:
    name = configs.set_default(args.name)
    console.print(f"The [green]Default[/] config is now `{escape(name)}`.")
    if chosen() is not None and _env_config_name() != name:
        console.print(
            f"[yellow]warning:[/] ${CONFIG_ENV} is set to {escape(chosen() or '')}, which wins over the default"
        )
    project = project_config()
    if project is not None:
        console.print(f"[yellow]warning:[/] {escape(str(project))} wins over the default here")
    return 0


def cmd_configs_rename(args: argparse.Namespace, console: Console) -> int:
    old, new = configs.check_rename(args.old, args.new)
    console.print(f"[bold]This renames config `{escape(old)}` to `{escape(new)}`:[/]\n")
    paths = [(named_config_path(old), named_config_path(new)), (named_state_path(old), named_state_path(new))]
    encrypted = any(crypto.is_encrypted_file(path) for path, _ in paths)
    for before, after in paths:
        if before.exists():
            console.print(f"  [yellow]{escape(str(before))}[/]\n    [dim]to[/] {escape(str(after))}")
    console.print()
    if args.test:
        console.print("[dim]--test: nothing was renamed.[/]")
        return 0
    if not _confirmed(console, args, f"Rename `{old}` to `{new}`? [y/N] "):
        return 1
    configs.rename(old, new)
    console.print(f"[green]Renamed[/] `{escape(old)}` to `{escape(new)}`. Use it with -c {escape(new)}.")

    if _env_config_name() == old:
        console.print(f"[yellow]warning:[/] ${CONFIG_ENV} is still {escape(old)}, which no longer exists")
    for variable in (crypto.passphrase_env, keystore.keyfile_env):
        before, after = variable(old), variable(new)
        if before != after and (os.environ.get(before) or (encrypted and variable is crypto.passphrase_env)):
            console.print(
                f"[yellow]warning:[/] ${before} no longer unlocks it. If you set it anywhere, rename it to ${after}"
            )
    return 0


def cmd_configs_merge(args: argparse.Namespace, console: Console) -> int:
    dest_name = configs.require(args.into) if args.into else default_name()
    if not configs.exists(dest_name):
        create = "youpdated init" if dest_name == DEFAULT_NAME else f"youpdated init {dest_name}"
        raise ConfigError(f"no config named `{dest_name}` to merge into. Create it with `{create}`")
    names = list(dict.fromkeys(configs.require(name) for name in args.names))
    if dest_name in names:
        raise ConfigError(f"`{dest_name}` can't be merged into itself. Pick another with --into NAME")
    dest = merging.named_setup(dest_name)
    sources = [merging.named_setup(name) for name in names]
    for setup in (dest, *sources):
        if setup.encrypted:
            setup.unlocked = _unlock(setup.name, setup.config, setup.state)

    found = merging.merge(dest, sources, delete=args.delete, test=True)
    into = escape(dest_name)
    for merged in found:
        name = escape(merged.name)
        console.print(
            f"[bold]`{name}` into `{into}`:[/] {len(merged.added)} to add, "
            f"{len(merged.skipped)} already followed, and its history"
        )
        for source, entry in merged.added:
            console.print(f"  [green]+[/] [cyan]{escape(source)}[/] {escape(entry)}")
        if merged.skipped:
            console.print(f"  [dim]`{into}` keeps its own rules for the what it already follows.[/]")
        if merged.settings:
            console.print(f"  [dim]Not merged, as `{into}` has its own: {escape(', '.join(merged.settings))}[/]")
        if merged.proxy:
            console.print(
                f"  [yellow]warning:[/] `{name}` uses a proxy that `{into}` doesn't. What it follows will be "
                f"checked with `{into}`'s connection settings instead"
            )
    console.print()
    exposed = [merged.name for merged in found if merged.plaintext]
    # Its history can be encrypted beside a plain config file
    plain = f"the config file of `{into}`" if dest.encrypted else f"`{into}`"
    if exposed:
        console.print(
            f"[yellow]warning:[/] {escape(', '.join(f'`{name}`' for name in exposed))} "
            f"{'is' if len(exposed) == 1 else 'are'} encrypted and {plain} isn't. Merging writes what "
            f"{'it follows' if len(exposed) == 1 else 'they follow'}{'' if dest.encrypted else ' and the history'} "
            f"to disk [bold]unencrypted[/]. "
            f"To keep them encrypted, run `youpdated encrypt -c {into}` first.\n"
        )
    if args.delete:
        console.print(f"Then it deletes {escape(', '.join(f'`{name}`' for name in names))}, with the history.\n")
    if args.test:
        console.print("[dim]--test: nothing was merged.[/]")
        return 0
    if exposed and args.yes and not args.decrypt:
        raise ConfigError("--yes alone doesn't write an encrypted config unencrypted. Add --decrypt if that's intended")
    listed = ", ".join(f"`{name}`" for name in names)
    if not _confirmed(console, args, f"Merge {listed} into `{dest_name}`? [y/N] "):
        return 1
    if exposed and not args.decrypt:
        console.print(f"[yellow]{plain[0].upper()}{plain[1:]} is not encrypted.[/]")
        if _ask("Type `unencrypted` to write them there anyway: ") != "unencrypted":
            console.print("[dim]Canceled. Nothing was merged.[/]")
            return 1

    done = merging.merge(dest, sources, allow_plaintext=bool(exposed), delete=args.delete)
    added = sum(len(merged.added) for merged in done)
    console.print(f"[green]Merged[/] {escape(listed)} into `{into}`: {added} added.")
    code = 0
    for merged in done:
        for path, why in merged.failed:
            console.print(f"[red]could not delete[/] {escape(path)}: {escape(why)}")
            code = 1
        if merged.deleted:
            console.print(f"[green]Deleted[/] config `{escape(merged.name)}` and its history.")
    if not args.delete:
        console.print("[dim]The merged configs were kept. Delete one with `youpdated configs rm NAME`.[/]")
    return code


def _error_line(exc: Exception) -> str | None:
    """How a command's failure is shown, or None if it isn't expected"""
    kinds = (
        (ConfigError, "Config error"),
        (crypto.EncryptionError, "Encryption error"),
        (StateError, "History error"),
        (ProxyUnavailable, "Proxy error"),
    )
    for kind, label in kinds:
        if isinstance(exc, kind):
            return f"[red]{label}:[/] {escape(str(exc))}"
    return None


def cmd_check_all(args: argparse.Namespace, console: Console) -> int:
    """`check --all-configs`: each config in order"""
    for flag, given in (
        ("-c", args.config), ("--state", args.state), ("--json", args.json), ("--rss", args.rss)
    ):
        if given:
            raise ConfigError(
                f"--all-configs can't take {flag}: it runs every config in turn. "
                "Pick one with -c NAME for that"
            )
    first = without_name()
    runs = [first] if find_config(first.config) is not None else []
    names = [name for name in (DEFAULT_NAME, *named()) if name != first.name and configs.exists(name)]
    runs += [select(name) for name in names]
    if not runs:
        raise ConfigError(
            "no config file found. Run `youpdated init` to create one at "
            f"{default_config_path()}"
        )

    code = 0
    for selected in runs:
        console.rule(f"[bold]{escape(selected.name or '')}[/]", align="left", style="dim")
        each = argparse.Namespace(**{
            **vars(args),
            "config": selected.config,
            "state": selected.state,
            "config_name": selected.name,
        })
        try:
            code = max(code, cmd_check(each, console))
        except Exception as exc:
            line = _error_line(exc)
            if line is None:
                raise
            console.print(line)
            code = max(code, 1)
    return code


def cmd_uninstall(args: argparse.Namespace, console: Console) -> int:
    traces = find_traces(
        args.config, args.state, keep_config=args.keep_config, keep_app=args.keep_app
    )
    apps = [] if args.keep_app else apptraces.app_locations()
    package = None if args.keep_package else find_package()
    from_source = None
    if package is None and not args.keep_package:
        # no package to remove, explain
        from_source = f"[dim]This copy runs from source ({escape(str(tool_dir()))}), not a package.[/]"

    kept_apps = "\n".join(
        f"[dim]The app itself is kept, at {escape(str(app))}. "
        + ("Drag it to the Trash to remove it." if app.suffix == ".app" else "Delete that folder to remove it.")
        + "[/]"
        for app in apps
    )

    if not traces and package is None:
        console.print("[dim]No Youpdated files found.[/]")
        if from_source:
            console.print(from_source)
        if kept_apps:
            console.print(kept_apps)
        return 0

    console.print("[bold]This will permanently delete:[/]\n")
    for trace in traces:
        console.print(f"  [yellow]{escape(trace.shown)}[/]")
        console.print(f"    [dim]{trace.note}[/]")
    if package is not None:
        console.print(f"  [yellow]youpdated {escape(package.version)}[/]")
        console.print(f"    [dim]the package, with: {escape(package.display)}[/]")
    console.print()
    notes = [kept_apps] if kept_apps else []
    if any(trace.kind == "app" for trace in traces):
        notes.insert(0, "[dim]Quit the desktop app first.[/]")
    if notes:
        console.print("\n".join(notes) + "\n")

    if args.test:
        console.print("[dim]--test: nothing was deleted.[/]")
        return 0

    if not args.yes:
        if not sys.stdin.isatty():
            console.print(
                "[red]Refusing to delete without confirmation.[/] "
                "Re-run with [bold]--yes[/] (or [bold]--test[/] to preview)."
            )
            return 1
        try:
            answer = input("Delete these? Type 'yes' to confirm: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer not in ("yes", "y"):
            console.print("[dim]Canceled. Nothing deleted.[/]")
            return 1

    failed: list[tuple[Trace, str]] = []
    if traces:
        key_ids = {} if args.keep_config else setup_keys(traces)
        removed, failed = remove_traces(traces)
        forget_keys(removed, failed, key_ids)

        for trace in removed:
            console.print(f"[green]removed[/] {escape(trace.shown)}")
        for trace, reason in failed:
            console.print(f"[yellow]kept[/]    {escape(trace.shown)}: {escape(reason)}")

        console.print(
            f"\n[bold]{len(removed)}[/] item(s) removed"
            + (f", [bold]{len(failed)}[/] left in place." if failed else ".")
        )
    done = 1 if failed else 0

    if package is None:
        if from_source:
            console.print(from_source)
        return done

    console.print(f"\nRemoving the package with [bold]{escape(package.display)}[/]")
    error = remove_package(package)
    if error:
        console.print(
            f"[red]The package was not removed:[/] {escape(error)}\n"
            f"To remove it yourself:\n  [bold]{escape(package.display)}[/]"
        )
        return 1
    if package.after_exit:
        console.print(
            f"[green]removing[/] youpdated {escape(package.version)} once this command exits\n"
            f"[dim]If it's still installed after that: {escape(package.display)}[/]"
        )
        return done
    console.print(f"[green]removed[/] youpdated {escape(package.version)}")
    return done


class _Unpadded:
    """renderable without padding spaces"""

    def __init__(self, renderable: RenderableType) -> None:
        self.renderable = renderable

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        for index, line in enumerate(console.render_lines(self.renderable, options, pad=False)):
            if index:
                yield Segment.line()
            while line and not line[-1].text.rstrip(" "):
                line.pop()
            if line:
                text, style, control = line.pop()
                line.append(Segment(text.rstrip(" "), style, control))
            yield from line


def _from_line_start(sequence: str) -> Control:
    """carriage return, then an escape sequence Rich has no ControlType for"""
    control = Control()
    # a segment is only zero width when it lists a control code
    control.segment = Segment("\r" + sequence, None, [(ControlType.CARRIAGE_RETURN,)])
    return control


class _ResizeSafeLiveRender(LiveRender):
    """Live render that puts the cursor at the start of its frame"""

    _hidden_until = 0.0

    def hide(self, seconds: float) -> None:
        self._hidden_until = time.monotonic() + seconds

    def set_renderable(self, renderable: RenderableType) -> None:
        super().set_renderable(_Unpadded(renderable))

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        if time.monotonic() < self._hidden_until:
            return
        # room for about a font size step
        width = options.max_width - max(options.max_width // 8, 4)
        yield _from_line_start("\x1b[?7l")
        yield from super().__rich_console__(console, options.update_width(max(width, 1)))
        up = self.last_render_height - 1
        yield Control(ControlType.CARRIAGE_RETURN, *([(ControlType.CURSOR_UP, up)] if up else []))
        yield _from_line_start("\x1b[?7h")

    def position_cursor(self) -> Control:
        return Control() if self._shape is None else _from_line_start("\x1b[J")

    def restore_cursor(self) -> Control:
        # Live.stop moves down a line before this
        return Control() if self._shape is None else _from_line_start("\x1b[1A\x1b[J")


class _LiveProgress:
    """Progress view of a run"""

    # Targets named in the description before the rest become "+N more"
    _SHOWN = 2

    def __init__(self, console: Console) -> None:
        # Fixed width columns lead so the bar never moves; the target names
        # change length on every update, so they go last and are truncated.
        self._progress = Progress(
            SpinnerColumn(),
            BarColumn(bar_width=20),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            TextColumn("{task.fields[failed]}", style="red"),
            TextColumn(
                "{task.description}",
                style="dim",
                markup=False,
                table_column=Column(ratio=1, no_wrap=True, overflow="ellipsis"),
            ),
            console=console,
            transient=True,
            expand=True,
        )
        # legacy Windows consoles run Rich's control codes, not escape sequences
        self._render = None
        if not console.legacy_windows:
            live = self._progress.live
            self._render = live._live_render = _ResizeSafeLiveRender(live.get_renderable())
        self._resize_handler = None  # the SIGWINCH handler ours replaced
        self._task = None
        self._lock = threading.Lock()
        self._in_flight: dict[tuple[str, str], tuple[str, int]] = {}
        self._failed = 0

    def __enter__(self) -> "_LiveProgress":
        self._progress.start()
        # SIGWINCH is Unix only, and only the main thread may handle signals
        if (
            self._render is not None
            and hasattr(signal, "SIGWINCH")
            and threading.current_thread() is threading.main_thread()
        ):
            self._resize_handler = signal.signal(signal.SIGWINCH, self._resized)
        return self

    def __exit__(self, *exc: object) -> None:
        if self._resize_handler is not None:
            signal.signal(signal.SIGWINCH, self._resize_handler)
        self._progress.stop()

    def _resized(self, *_: object) -> None:
        """Takes the frame down until the window stops changing size"""
        if self._render is not None:
            self._render.hide(0.3)
            self._progress.refresh()

    def _describe(self) -> str:
        """Caller holds the lock"""
        names = [label for label, _ in self._in_flight.values()]
        if not names:
            label = "finishing"
        else:
            label = ", ".join(names[: self._SHOWN])
            if len(names) > self._SHOWN:
                label += f" +{len(names) - self._SHOWN} more"
        return label

    def _failures(self) -> str:
        """Caller holds the lock"""
        return f"{self._failed} failed" if self._failed else ""

    # ProgressReporter

    def run_started(self, total: int) -> None:
        self._task = self._progress.add_task("starting", total=total, failed="")

    def target_started(self, target) -> None:
        entry = (target.source, target.key)
        with self._lock:
            label, count = self._in_flight.get(
                entry, (f"{target.source}:{target.display}", 0)
            )
            self._in_flight[entry] = (label, count + 1)
            description = self._describe()
            failed = self._failures()
        self._advance(description, failed, 0)

    def target_finished(self, target, error) -> None:
        entry = (target.source, target.key)
        with self._lock:
            label, count = self._in_flight.get(entry, ("", 1))
            if count > 1:
                self._in_flight[entry] = (label, count - 1)
            else:
                self._in_flight.pop(entry, None)
            if error is not None:
                self._failed += 1
            description = self._describe()
            failed = self._failures()
        self._advance(description, failed, 1)

    def _advance(self, description: str, failed: str, advance: int) -> None:
        if self._task is None:
            return
        self._progress.update(
            self._task, description=description, failed=failed, advance=advance
        )


def cmd_check(args: argparse.Namespace, console: Console) -> int:
    # JSON goes to stdout, status chatter to stderr.
    status = Console(stderr=True, highlight=False) if args.json else console

    state_path = args.state
    passphrase = None
    if _setup_is_encrypted(find_config(args.config), state_path):
        passphrase = _unlock(args.config_name, find_config(args.config), state_path)
        passphrase.derive_ahead(state_path)

    config: Config = load_config(args.config, passphrase=passphrase)
    if args.fast:
        config.privacy = replace(config.privacy, fast_mode=True, slow_mode=False)
    elif args.slow:
        config.privacy = replace(config.privacy, fast_mode=False, slow_mode=True)
    if config.privacy.fast_mode:
        status.print(f"[yellow]warning:[/] {escape(FAST_MODE_WARNING)}")
    elif config.privacy.slow_mode:
        status.print(f"[dim]{escape(SLOW_MODE_NOTE)}[/]")
    named = names_itself_privately(config, passphrase is not None)

    since = None
    if args.since:
        try:
            since = parse_since(args.since)
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc

    notify_config = config.notify
    if args.notify_cmd:
        notify_config = replace(
            notify_config,
            commands=notify_config.commands
            + [Command(split_command(cmd, name="--notify-cmd")) for cmd in args.notify_cmd],
        )
    # --all and --no-save report things already seen, they will not send notification by default
    send_notifications = (
        notify_config.enabled
        and not args.no_notify
        and (args.notify or not (args.all or args.no_save))
    )

    _unknown_sources(args.sources)

    if config.privacy.proxy:
        try:
            probe_proxy(config.privacy.proxy, timeout=request_timeout(config.privacy))
        except ProxyUnavailable as exc:
            if not args.test:
                raise
            status.print(f"[yellow]proxy: unreachable[/]: {escape(str(exc).splitlines()[0])}")
        else:
            if args.verbose or args.test:
                status.print(f"[dim]proxy:  {escape(config.privacy.proxy)} reachable[/]")

    with State(state_path, passphrase=passphrase, expiry=config.expiry) as state:
        if named and not args.test and not _named_ua_confirmed(state):
            if args.json or not sys.stdin.isatty():
                raise ConfigError(NAMED_UA_UNCONFIRMED)
            if not _confirm_named_ua(status):
                status.print("[dim]Canceled. Nothing was sent.[/]")
                return 1
            state.cache_set(*NAMED_UA_CONFIRMED, datetime.now(timezone.utc).isoformat())
        elif named:
            status.print(f"[yellow]warning:[/] {escape(NAMED_UA_WARNING)}")
        with Client(
            config.privacy,
            state,
            test=args.test,
            verbose=args.verbose or args.test,
            use_conditional=not args.all,
            logger=lambda msg: status.print(escape(msg), style="dim"),
            # Probed above, before the history was opened
            proxy_probed=True,
        ) as client:
            if args.verbose or args.test:
                status.print(f"[dim]config: {escape(str(config.path))}[/]")
                status.print(f"[dim]state:  {escape(str(state_path))}[/]")
                status.print(f"[dim]client: {escape(client.describe())}[/]")

            # only for terminal
            show_bar = status.is_terminal and not (args.verbose or args.test)
            with ExitStack() as stack:
                reporter = None
                if show_bar:
                    reporter = stack.enter_context(_LiveProgress(status))
                result = run(
                    config,
                    state,
                    client,
                    only_sources=args.sources,
                    show_all=args.all,
                    since=since,
                    # Recorded below, once the report is out
                    save=False,
                    progress=reporter,
                )

            if args.test:
                if send_notifications:
                    for line in notify.describe(notify_config):
                        status.print(f"[dim]notify: {escape(line)}[/]")
                status.print(
                    f"\n[dim]{len(client.requested_urls)} request(s) planned; "
                    "none sent.[/]"
                )
                # nothing fetched: these are config problems
                if args.json:
                    print(json_out.render(result))
                else:
                    terminal.render_warnings(result.warnings, console)
                    terminal.render_errors(result.errors, console)
                return 2 if args.fail_on_error and result.errors else 0

            # report then record
            if not args.json:
                terminal.render(result, console=console, verbose=args.verbose)
            if args.rss:
                rss_path = Path(args.rss).expanduser()
                try:
                    rss_path.parent.mkdir(parents=True, exist_ok=True)
                    rss_path.write_text(rss_out.render(result), encoding="utf-8")
                except OSError as exc:
                    raise ConfigError(f"--rss: cannot write {rss_path}: {exc}") from exc
                status.print(
                    f"[dim]Wrote {len(result.updates) + len(result.announced)} entries to "
                    f"{escape(str(rss_path))}[/]"
                )
            if not args.no_save:
                record(state, result, by="cli")

            if send_notifications:
                # save first: a run killed while a slow webhook answers must not notify twice
                state.flush()
                labels = {(t.source, t.key): t.display for t in result.targets}
                # app priorities apply here too, digest doesn't
                failures = notify.send(
                    result.updates + result.announced, labels, notify_config, client, state.priorities(),
                    installed=notify.installed_versions(result.targets),
                )
                result.errors.extend(failures)
                if not args.json:
                    terminal.render_errors(failures, console)

    if args.json:
        print(json_out.render(result))

    if args.fail_on_error and result.errors:
        return 2
    return 0


# Commands that take -c NAME / $YOUPDATED_CONFIG, with that config's own history
_SELECTING = frozenset({
    "check", "list", "add", "remove", "rm", "installed", "import", "export", "scan", "edit",
    "encrypt", "decrypt", "passphrase", "keystore",
})


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()

    # `youpdated` and `youpdated --json` = `check`.
    if not argv or argv[0].startswith("-") and argv[0] not in ("-h", "--help", "--version"):
        argv.insert(0, "check")

    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args(["check"])

    if args.command == "api":
        from . import api

        return api.main(args)

    exporting = args.command == "export" or (args.command == "keystore" and args.action == "export")
    console = Console(highlight=False, stderr=exporting)
    try:
        if args.command in _SELECTING and not getattr(args, "all_configs", False):
            selected = select(args.config, getattr(args, "state", None))
            args.config, args.state = selected.config, selected.state
            args.config_name = selected.name
        if args.command == "sources":
            return cmd_sources(console)
        if args.command == "list":
            return cmd_list(args, console)
        if args.command == "add":
            return cmd_add(args, console)
        if args.command in ("remove", "rm"):
            return cmd_edit(args, console)
        if args.command == "import":
            return cmd_import(args, console)
        if args.command == "export":
            return cmd_export(args, console)
        if args.command == "installed":
            return cmd_installed(args, console)
        if args.command == "scan":
            return cmd_scan(args, console)
        if args.command == "edit":
            return cmd_editor(args, console)
        if args.command == "init":
            return cmd_init(args, console)
        if args.command == "uninstall":
            return cmd_uninstall(args, console)
        if args.command == "encrypt":
            return cmd_encrypt(args, console)
        if args.command == "decrypt":
            return cmd_decrypt(args, console)
        if args.command == "passphrase":
            return cmd_passphrase(args, console)
        if args.command == "keystore":
            return cmd_keystore(args, console)
        if args.command == "configs":
            return cmd_configs(args, console)
        if args.command == "extras":
            return cmd_extras(args, console)
        if getattr(args, "all_configs", False):
            return cmd_check_all(args, console)
        return cmd_check(args, console)
    except (ConfigError, crypto.EncryptionError, StateError, ProxyUnavailable) as exc:
        console.print(_error_line(exc))
        return 1
    except KeyboardInterrupt:
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, signal.SIG_IGN)
        console.print("\n[dim]interrupted[/]")
        _exit_past_workers(130)
        return 130


def _exit_past_workers(code: int) -> None:
    """Exit now if a check's worker is still waiting on an answer"""
    if any(t.is_alive() and t.name.startswith(WORKER_PREFIX) for t in threading.enumerate()):
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)
