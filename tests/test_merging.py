"""`youpdated configs merge` and merging.merge"""

from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
import yaml

from youpdated import configs, crypto, merging
from youpdated.cli import main
from youpdated.config import ConfigError, default_name
from youpdated.models import Update
from youpdated.state import State, inbox_id

from .fake_source import write_items
from .test_configs import app as app  # noqa: PLC0414
from .test_configs import encryption, run

HOOK = "https://hooks.example/x"


def write(app: Path, name: str, body: str) -> Path:
    path = app / "configs" / f"{name}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"about:\n  version: 1\n{body}", encoding="utf-8")
    return path


def fast(*lines: str) -> str:
    return "settings:\n  privacy:\n    jitter: [0, 0]\n" + "".join(f"  {line}\n" for line in lines)


def entries(path: Path) -> list[Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["sources"]["fake"]


def history(name: str, passphrase: str | None = None) -> State:
    return State(configs.named_state_path(name), passphrase)


def update(target: str, uid: str, **fields: Any) -> Update:
    return Update(source="fake", target=target, uid=uid, title=f"{target} {uid}", url="https://example.com", **fields)


def inbox(state: State) -> dict[str, dict[str, Any]]:
    return {f"{row['target']} {row['uid']}": row for row in state.inbox_query()[0]}


def merge(dest: str, *names: str, **options: Any) -> list[merging.Merged]:
    return merging.merge(merging.named_setup(dest), [merging.named_setup(name) for name in names], **options)


# what's followed


def test_entries_are_added_with_their_rules_and_the_rest_of_the_file_stays(app, fake):
    dest = write(app, "default", fast() + "# mine\nsources:\n  fake:\n    - alpha  # first\n")
    write(app, "work", fast() + (
        "sources:\n  fake:\n    - name: beta\n      ignore: [prerelease]\n      versions: {bump: minor}\n"
        "      installed: '1.0'\n    - gamma\n"
    ))
    [merged] = merge("default", "work")

    assert [entry for _, entry in merged.added] == [
        "{name: beta, ignore: [prerelease], versions: {bump: minor}, installed: '1.0'}", "gamma",
    ]
    assert entries(dest) == [
        "alpha", {"name": "beta", "ignore": ["prerelease"], "versions": {"bump": "minor"}, "installed": "1.0"}, "gamma",
    ]
    text = dest.read_text(encoding="utf-8")
    assert "# mine" in text and "- alpha  # first" in text
    assert configs.exists("work")


def test_an_entry_already_followed_keeps_its_rules(app, fake):
    dest = write(app, "default", fast() + "sources:\n  fake:\n    - {name: alpha, ignore: [beta]}\n")
    write(app, "work", fast() + "sources:\n  fake:\n    - {name: alpha, ignore: [prerelease]}\n")
    [merged] = merge("default", "work")
    assert merged.added == [] and len(merged.skipped) == 1
    assert entries(dest) == [{"name": "alpha", "ignore": ["beta"]}]


def test_general_rules_go_with_the_entries_they_covered(app, fake):
    dest = write(app, "default", fast() + "ignore: [commit]\nversions: {'*': {bump: minor}}\nsources: {}\n")
    write(app, "work", fast() + (
        "ignore: {'*': [prerelease, commit], fake: [nightly]}\n"
        "versions: {'*': {bump: minor}, fake: {min: '1.10', match: 'v*'}}\n"
        "sources:\n  fake:\n    - alpha\n    - {name: beta, ignore: nightly, versions: {min: '3'}}\n"
    ))
    merge("default", "work")
    assert entries(dest) == [
        {"name": "alpha", "ignore": ["nightly", "prerelease"], "versions": {"min": "1.10", "match": "v*"}},
        {"name": "beta", "ignore": ["nightly", "prerelease"], "versions": {"min": "3", "match": "v*"}},
    ]


def test_what_a_general_rule_left_out_is_not_reported_after_merging(app, fake):
    write_items(fake, {"alpha": [{"uid": "1.0"}, {"uid": "2.0b", "tags": ["prerelease"]}]})
    write(app, "default", fast() + "sources: {}\n")
    write(app, "work", fast() + "ignore: [prerelease]\nsources:\n  fake:\n    - alpha\n")
    assert main(["check", "-c", "work", "--no-notify"]) == 0
    merge("default", "work")
    assert json.loads(run("check", "--json", "--no-notify")[1])["updates"] == []


def test_settings_are_not_merged_and_the_ones_that_differ_are_named(app, fake):
    dest = write(app, "default", fast() + "sources: {}\n")
    write(app, "work", (
        "settings:\n  privacy: {jitter: [0, 0], proxy: 'socks5://user:secret@127.0.0.1:9050'}\n"
        f"  expiry: 30d\n  notify:\n    webhooks: [{HOOK}]\nsources:\n  fake: [alpha]\n"
    ))
    [merged] = merge("default", "work")
    assert merged.settings == ["privacy.proxy", "notify.webhooks", "expiry"]
    assert merged.proxy
    assert "proxy" not in dest.read_text(encoding="utf-8")


# history


def test_unread_in_either_is_unread_and_nothing_merged_waits_to_be_sent(app, fake):
    write(app, "default", fast() + "sources:\n  fake: [alpha]\n")
    write(app, "work", fast() + "sources:\n  fake: [alpha, beta]\n")
    both = [update("alpha", uid) for uid in ("read", "here", "there")]
    ids = {u.uid: inbox_id(*u.dedupe_key) for u in both}
    held = update("alpha", "held")
    with history("default") as state:
        state.inbox_add([*both, held], {})
        state.inbox_mark(True, ids=[ids["read"], ids["there"]])
        state.inbox_set_notified([inbox_id(*held.dedupe_key)], False)
    with history("work") as state:
        state.inbox_add([*both, update("beta", "digest")], {})
        state.inbox_mark(True, ids=[ids["read"], ids["here"]])
        state.inbox_set_notified([inbox_id("fake", "beta", "digest"), ids["here"]], False)
    merge("default", "work")

    with history("default") as state:
        rows = inbox(state)
        assert {name for name, row in rows.items() if row["read_at"] is None} == {
            "alpha here", "alpha there", "alpha held", "beta digest",
        }
        assert [row["uid"] for row in state.inbox_held()] == ["held"]


def test_what_the_app_keeps_comes_along(app, fake):
    write(app, "default", fast() + "sources: {}\n")
    write(app, "work", fast() + "sources:\n  fake: [alpha, beta]\n")
    shown, hidden = update("alpha", "1"), update("beta", "1")
    snoozes = [f"snooze:{inbox_id(*u.dedupe_key)}" for u in (shown, hidden)]
    with history("default") as state:
        state.inbox_add([shown], {})
        state.set_priority("fake", "alpha", "low")
        state.cache_set("app", "check_interval_hours", "24")
        state.cache_set("app", "pending", json.dumps([{"id": "a"}]))
        state.mark_baselined([("fake", "alpha")])
    with history("work") as state:
        state.inbox_add([shown, hidden], {})
        state.set_priority("fake", "alpha", "high")
        state.set_priority("fake", "beta", "high")
        for key in snoozes:
            state.cache_set("app", key, "2999-01-01T00:00:00Z")
        state.cache_set("app", "check_interval_hours", "1")
        state.cache_set("app", "pending", json.dumps([{"id": "a"}, {"id": "b"}]))
        state.cache_set("meta", "named_user_agent_confirmed", "yes")
        state.mark_failing([("fake", "alpha", "down"), ("fake", "beta", "down")], [])
        state.set_upcoming([("fake", "beta")], [update("beta", "soon")], {})
        state.upcoming_hold([row["id"] for row in state.upcoming()])
        state.set_icon("fake", "beta", ("image/png", b"x"))
        state.mark_latest([hidden])
        state.set_last_run(by="app")
    merge("default", "work")

    with history("default") as state:
        assert state.priorities() == {("fake", "alpha"): "low", ("fake", "beta"): "high"}
        # A snooze doesn't hide an item that was showing
        assert list(state.cache_items("app", "snooze:")) == [snoozes[1].removeprefix("snooze:")]
        assert state.cache_get("app", "check_interval_hours") == "24"
        assert json.loads(state.cache_get("app", "pending") or "") == [{"id": "a"}, {"id": "b"}]
        assert state.cache_get("meta", "named_user_agent_confirmed") is None
        assert state.last_run() is None
        assert set(state.failing()) == {("fake", "beta")}
        assert len(state.upcoming()) == 1 and state.upcoming_held() == []
        assert state.icon("fake", "beta") == ("image/png", b"x")
        assert ("fake", "beta") in state.latest()


def test_what_the_other_configs_rules_left_out_is_still_reported(app, fake):
    items = [{"uid": "1.0.0", "version": "1.0.0"}]
    write_items(fake, {"alpha": items})
    write(app, "default", fast() + "sources:\n  fake: [alpha]\n")
    write(app, "work", fast() + "sources:\n  fake:\n    - {name: alpha, versions: {bump: major}}\n")
    assert main(["check", "--all-configs", "--no-notify"]) == 0
    write_items(fake, {"alpha": [*items, {"uid": "1.0.1", "version": "1.0.1"}]})
    assert json.loads(run("check", "-c", "work", "--json", "--no-notify")[1])["updates"] == []

    merge("default", "work")
    found = json.loads(run("check", "--json", "--no-notify")[1])["updates"]
    assert [item["version"] for item in found] == ["1.0.1"]


def test_a_normal_priority_is_kept(app, fake):
    write(app, "default", fast() + "sources:\n  fake: [alpha]\n")
    write(app, "work", fast() + "sources:\n  fake: [alpha, beta]\n")
    write(app, "games", fast() + "sources:\n  fake: [beta, gamma]\n")
    with history("work") as state:
        state.set_priority("fake", "alpha", "low")
    with history("games") as state:
        state.set_priority("fake", "beta", "low")
        state.set_priority("fake", "gamma", "high")
    merge("default", "work", "games")
    with history("default") as state:
        assert state.priorities() == {("fake", "gamma"): "high"}


def test_seen_keeps_the_first_and_last_sighting(app, fake):
    write(app, "default", fast() + "sources: {}\n")
    write(app, "work", fast() + "sources: {}\n")
    for name, first, last in (("default", "2026-02-01", "2026-03-01"), ("work", "2026-01-01", None)):
        with history(name) as state:
            state._conn.execute("INSERT INTO seen VALUES ('fake', 'alpha', '1', ?, ?)", (first, last))
            state._conn.commit()
    merge("default", "work")
    with history("default") as state:
        assert tuple(state._conn.execute("SELECT first_seen, last_seen FROM seen").fetchone()) == (
            "2026-01-01", "2026-03-01",
        )


@respx.mock
def test_a_check_after_merging_sends_only_what_is_new(app, fake, tmp_path):
    hook = respx.post(HOOK).mock(return_value=httpx.Response(200))
    ran = tmp_path / "ran"
    command = json.dumps(f"{sys.executable} -c \"open(r'{ran}', 'a').write('x')\"")
    write(app, "default", fast("notify:", f"  webhooks: [{HOOK}]", f"  command: {command}") + "sources:\n  fake: [alpha]\n")
    write(app, "work", fast() + "sources:\n  fake: [alpha, beta]\n")
    items = {"alpha": [{"uid": "1.0"}], "beta": [{"uid": "1.0"}]}
    write_items(fake, items)
    assert main(["check"]) == 0 and main(["check", "-c", "work"]) == 0
    items["alpha"].append({"uid": "2.0"})
    items["beta"].append({"uid": "2.0"})
    write_items(fake, items)
    assert main(["check", "-c", "work"]) == 0

    merge("default", "work")
    assert main(["check"]) == 0
    assert hook.call_count == 0 and not ran.exists()

    items["beta"].append({"uid": "3.0"})
    write_items(fake, items)
    assert main(["check"]) == 0
    assert hook.call_count == 1 and ran.read_text() == "x"


# encryption


def lock(app: Path, name: str, passphrase: str) -> merging.Setup:
    setup = merging.named_setup(name)
    unlocked = crypto.Unlocked(passphrase)
    for path, role in ((setup.config, crypto.ROLE_CONFIG), (setup.state, crypto.ROLE_HISTORY)):
        if path.is_file():
            crypto.write_sealed(path, path.read_bytes(), unlocked, role)
    setup.unlocked = crypto.Unlocked(passphrase)
    return setup


@encryption
@pytest.mark.parametrize("checked", [True, False])
def test_two_encrypted_configs(app, fake, checked):
    write_items(fake, {"beta": [{"uid": "1.0"}]})
    write(app, "default", fast() + "sources: {}\n")
    write(app, "work", fast() + "sources:\n  fake: [beta]\n")
    if checked:
        assert main(["check", "-c", "work", "--no-notify"]) == 0
    dest, source = lock(app, "default", "one"), lock(app, "work", "two")
    [merged] = merging.merge(dest, [source])

    assert not merged.plaintext
    assert crypto.is_encrypted_file(dest.config) and crypto.is_encrypted_file(dest.state)
    text, _ = crypto.Unlocked("one").open(dest.config.read_bytes(), crypto.ROLE_CONFIG)
    assert b"beta" in text
    with history("default", "one") as state:
        assert state.seen_count() == int(checked)


@encryption
def test_an_encrypted_config_into_a_plain_one_needs_confirming(app, fake):
    dest = merging.Setup(write(app, "default", fast() + "sources: {}\n"), configs.named_state_path("default"), "default")
    write(app, "work", fast() + "sources:\n  fake: [secret]\n")
    source = lock(app, "work", "pw")
    [preview] = merging.merge(dest, [source], test=True)
    assert preview.plaintext
    with pytest.raises(merging.PlaintextUnconfirmed):
        merging.merge(dest, [source])
    assert b"secret" not in dest.config.read_bytes()
    merging.merge(dest, [source], allow_plaintext=True)
    assert entries(dest.config) == ["secret"]


@encryption
def test_a_plain_config_beside_an_encrypted_history_needs_confirming(app, fake, monkeypatch):
    path = write(app, "default", fast() + "sources: {}\n")
    history("default").close()
    dest = lock(app, "default", "one")
    write(app, "default", fast() + "sources: {}\n")
    assert dest.encrypted and not crypto.is_encrypted_file(path)
    write(app, "work", fast() + "sources:\n  fake: [secret]\n")
    source = lock(app, "work", "pw")
    [preview] = merging.merge(dest, [source], test=True)
    assert preview.plaintext
    with pytest.raises(merging.PlaintextUnconfirmed, match="the config file of `default` isn't"):
        merging.merge(dest, [source])
    assert b"secret" not in path.read_bytes()

    monkeypatch.setenv("YOUPDATED_PASSPHRASE", "one")
    monkeypatch.setenv("YOUPDATED_PASSPHRASE_WORK", "pw")
    code, out = run("configs", "merge", "work", "--yes")
    assert code == 1 and "--decrypt" in out and b"secret" not in path.read_bytes()

    merging.merge(dest, [source], allow_plaintext=True)
    assert entries(path) == ["secret"] and crypto.is_encrypted_file(dest.state)


@encryption
def test_the_cli_asks_twice_before_writing_an_encrypted_config_in_plain_text(app, fake, monkeypatch):
    dest = write(app, "default", fast() + "sources: {}\n")
    write(app, "work", fast() + "sources:\n  fake: [secret]\n")
    lock(app, "work", "pw")
    monkeypatch.setenv("YOUPDATED_PASSPHRASE_WORK", "pw")

    code, out = run("configs", "merge", "work", "--yes")
    assert code == 1 and "--decrypt" in out and b"secret" not in dest.read_bytes()

    answers: list[str] = []
    monkeypatch.setattr("sys.stdin", type("Tty", (io.StringIO,), {"isatty": lambda self: True})())
    monkeypatch.setattr("builtins.input", lambda prompt="": answers.pop(0))
    for given, merged in ((["n"], False), (["y", "y"], False), (["y", "unencrypted"], True)):
        answers[:] = given
        code, out = run("configs", "merge", "work")
        assert "warning" in out and not answers
        assert (code == 0) is merged
        assert (b"secret" in dest.read_bytes()) is merged


@encryption
def test_yes_with_decrypt_merges(app, fake, monkeypatch):
    dest = write(app, "default", fast() + "sources: {}\n")
    write(app, "work", fast() + "sources:\n  fake: [secret]\n")
    lock(app, "work", "pw")
    monkeypatch.setenv("YOUPDATED_PASSPHRASE_WORK", "pw")
    assert main(["configs", "merge", "work", "--yes", "--decrypt", "--delete"]) == 0
    assert entries(dest) == ["secret"] and not configs.exists("work")


def snapshot(app: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(app)): path.read_bytes()
        for path in sorted(app.rglob("*")) if path.is_file() and path.suffix != ".lock"
    }


def checked_pair(app: Path, fake: Path) -> None:
    write_items(fake, {"alpha": [{"uid": "1.0"}], "beta": [{"uid": "1.0"}]})
    write(app, "default", fast() + "sources:\n  fake: [alpha]\n")
    write(app, "work", fast() + "sources:\n  fake: [beta]\n")
    assert main(["check", "--all-configs", "--no-notify"]) == 0


def test_a_merge_that_cannot_write_its_second_file_puts_the_first_back(app, fake, monkeypatch):
    checked_pair(app, fake)
    before = snapshot(app)
    replace, calls = os.replace, []

    def fail_second(source, target):
        calls.append(target)
        if len(calls) == 2:
            raise OSError("disk full")
        return replace(source, target)

    monkeypatch.setattr(os, "replace", fail_second)
    with pytest.raises(crypto.EncryptionError, match="Nothing was changed"):
        merge("default", "work", delete=True)
    assert snapshot(app) == before


def test_a_broken_config_stops_the_merge_before_anything_is_written(app, fake):
    checked_pair(app, fake)
    write(app, "games", fast() + "sources:\n  nosuchsource: [x]\n")
    before = snapshot(app)
    with pytest.raises(ConfigError, match="can't merge `games`"):
        merge("default", "work", "games", delete=True)
    assert snapshot(app) == before


def test_test_changes_nothing(app, fake):
    checked_pair(app, fake)
    before = snapshot(app)
    code, out = run("configs", "merge", "work", "--delete", "--test")
    assert code == 0 and "nothing was merged" in out and "beta" in out
    assert snapshot(app) == before



def test_delete_removes_the_merged_config_and_hands_over_the_default(app, fake):
    checked_pair(app, fake)
    write(app, "home", fast() + "sources: {}\n")
    configs.set_default("work")
    assert main(["configs", "merge", "work", "--into", "home", "--delete", "--yes"]) == 0
    assert configs.named() == ["home"] and default_name() == "home"
    assert not list((app / "history").glob("work*"))


def test_several_at_once_into_the_default(app, fake):
    checked_pair(app, fake)
    write(app, "games", fast() + "sources:\n  fake: [beta, gamma]\n")
    configs.set_default("work")
    assert main(["configs", "merge", "default", "games", "--yes"]) == 0
    assert entries(app / "configs" / "work.yaml") == ["beta", "alpha", "gamma"]


@pytest.mark.parametrize("argv, why", [
    (["default"], "into itself"),
    (["nope"], "no config named"),
    (["work", "--into", "nope"], "no config named"),
    (["default", "--into", "work", "--delete", "--yes"], "can't be deleted"),
])
def test_merge_refuses(app, fake, argv, why):
    checked_pair(app, fake)
    code, out = run("configs", "merge", *argv)
    assert code == 1 and why in " ".join(out.split())


@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_a_plain_configs_permissions_stay(app, fake):
    checked_pair(app, fake)
    path = app / "configs" / "default.yaml"
    path.chmod(0o644)
    merge("default", "work")
    assert path.stat().st_mode & 0o777 == 0o644
