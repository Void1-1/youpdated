"""`youpdated api`"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from youpdated import api, configs, crypto
from youpdated.config import NAMED_UA_CONFIRMED
from youpdated.cli import main
from youpdated.config import load_config
from youpdated.runner import build_targets
from youpdated.state import State, inbox_id

from .fake_source import ITEMS_ENV, write_items
from .test_configs import app as app  # noqa: PLC0414
from .test_configs import named_config

ROOT = Path(__file__).parent.parent
CONTRACT = ROOT / "apps" / "contract" / "v1"
SCHEMAS = {p.name: json.loads(p.read_text(encoding="utf-8")) for p in CONTRACT.glob("*.schema.json")}
REGISTRY = Registry().with_resources(
    (schema["$id"], Resource.from_contents(schema)) for schema in SCHEMAS.values()
)
BASE = SCHEMAS["contract.schema.json"]["$id"]
# Release tags of the app for this platform
APP_TAGS = {"darwin": "app-macos-v*", "win32": "app-windows-v*"}.get(sys.platform, "app-*")
encryption = pytest.mark.skipif(not crypto.available(), reason="cryptography is not installed")


def schema(name: str) -> Draft202012Validator:
    return Draft202012Validator({"$ref": f"{BASE}#/$defs/{name}"}, registry=REGISTRY)


def check_reply(op: str, reply: dict[str, Any]) -> None:
    """``reply``, with or without its id, follows the contract"""
    if reply["ok"]:
        schema(f"{op}.reply").validate({k: v for k, v in reply.items() if k not in ("id", "ok")})
    else:
        schema("ErrorReply").validate({"id": 1, **reply})


def check_event(event: dict[str, Any]) -> None:
    schema("Event").validate(event)


# contract files


def _fixtures() -> list[Path]:
    return sorted((CONTRACT / "fixtures").rglob("*.json"))


def test_the_schemas_are_valid_json_schema():
    for document in SCHEMAS.values():
        Draft202012Validator.check_schema(document)


@pytest.mark.parametrize("path", _fixtures(), ids=lambda p: str(p.relative_to(CONTRACT / "fixtures")))
def test_every_fixture_follows_the_schema(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    kind = path.parent.name
    if kind == "_snapshot":
        Draft202012Validator(SCHEMAS["snapshot.schema.json"], registry=REGISTRY).validate(data)
        return
    request, reply = data["request"], data["reply"]
    schema("Request").validate(request)
    assert request["id"] == reply["id"]
    if kind != "_errors":
        assert request["op"] == kind
        schema(f"{kind}.request").validate(
            {k: v for k, v in request.items() if k not in ("id", "op")}
        )
    # `after` = events that follow the reply
    for event in data["events"] + data.get("after", []):
        check_event(event)
    check_reply(request["op"], reply)


def test_the_fixtures_cover_every_op():
    covered = {p.parent.name for p in _fixtures()}
    assert set(api.OPS) <= covered
    hello = json.loads((CONTRACT / "fixtures" / "hello" / "ok.json").read_text(encoding="utf-8"))
    assert hello["reply"]["ops"] == list(api.OPS)


# in-process engine


def make_config(tmp_path: Path, body: str = "", entries: tuple[str, ...] = ("alpha",)) -> Path:
    """``body`` goes under `settings:`, beside `privacy:`"""
    config = tmp_path / "config.yaml"
    listed = "".join(f"    - {e}\n" for e in entries)
    nested = "".join(f"  {line}" if line.strip() else line for line in body.splitlines(True))
    config.write_text(
        f"about:\n  version: 1\nsettings:\n  privacy:\n    jitter: [0, 0]\n{nested}sources:\n  fake:\n{listed}",
        encoding="utf-8",
    )
    return config


class Engine(api.Engine):
    """Check every reply and event against the contract"""

    def __init__(self, *args, **kwargs):
        self.events: list[dict[str, Any]] = []
        super().__init__(*args, emit=self._event, **kwargs)

    def _event(self, event: dict[str, Any]) -> None:
        check_event(event)
        self.events.append(event)

    def __call__(self, op: str, **params: Any) -> dict[str, Any]:
        reply = self.call({"op": op, **params})
        check_reply(op, reply)
        self.follow_up()
        return reply


@pytest.fixture
def engine(tmp_path, fake):
    return Engine(make_config(tmp_path), tmp_path / "state.db")


def item(uid: str, **fields: Any) -> dict[str, Any]:
    return {"uid": uid, "published": f"2026-10-{int(uid.split('.')[-1]) + 1:02d}T12:00:00Z", **fields}


def test_a_new_targets_newest_item_lands_read(engine, fake):
    write_items(fake, {"alpha": [item("1.1"), item("1.2")], "_labels": {"alpha": "Alpha"}})

    reply = engine("check")

    assert reply["new"] == 0 and reply["alerts"] == []
    (baseline,) = reply["items"]
    assert baseline["title"] == "alpha 1.2" and baseline["read"] and baseline["baseline"]
    assert baseline["display"] == "Alpha"
    assert reply["baselined"] == [{"source": "fake", "key": "alpha", "display": "Alpha"}]
    assert [e["done"] for e in engine.events] == [0, 1]


def test_new_items_come_in_unread_and_alert(engine, fake):
    write_items(fake, {"alpha": [item("1.1")]})
    engine("check")
    write_items(fake, {"alpha": [item("1.1"), item("1.2"), item("1.3")]})

    reply = engine("check")

    assert reply["new"] == 2 and reply["unread"] == 2
    assert [i["title"] for i in reply["items"]] == ["alpha 1.3", "alpha 1.2"]
    (alert,) = reply["alerts"]
    assert alert["priority"] == "normal" and alert["target"] is None
    assert alert["item_ids"] == [i["id"] for i in reply["items"]]

    assert engine("check")["items"] == []


def test_priorities_decide_alerts(engine, fake, tmp_path):
    engine.config_override = make_config(tmp_path, entries=("alpha", "beta", "gamma"))
    write_items(fake, {})
    engine("check")
    for key, priority in (("alpha", "high"), ("gamma", "low")):
        assert engine("priority.set", source="fake", key=key, priority=priority)["ok"]
    write_items(fake, {name: [item("1.1")] for name in ("alpha", "beta", "gamma")})

    alerts = engine("check")["alerts"]

    assert [(a["priority"], a["target"] and a["target"]["key"]) for a in alerts] == [
        ("high", "alpha"),
        ("normal", None),
    ]
    assert alerts[1]["item_ids"] == [inbox_id("fake", "beta", "1.1")]


def test_no_alerts_with_os_notifications_off(engine, fake):
    engine("check")
    engine("settings.set", settings={"os_notifications": False})
    write_items(fake, {"alpha": [item("1.1")]})
    reply = engine("check")
    assert reply["new"] == 1 and reply["alerts"] == []


def test_inbox_lists_marks_and_pages(engine, fake):
    engine("check")
    write_items(fake, {"alpha": [item(f"1.{n}") for n in range(1, 6)]})
    engine("check")

    first = engine("inbox.list", limit=2)
    assert first["total"] == 5 and first["unread"] == 5 and first["cursor"]
    rest = engine("inbox.list", limit=10, cursor=first["cursor"])
    titles = [i["title"] for i in first["items"] + rest["items"]]
    assert titles == [f"alpha 1.{n}" for n in range(5, 0, -1)]
    assert rest["cursor"] is None

    opened = first["items"][0]["id"]
    assert engine("inbox.mark", read=True, ids=[opened]) == {"ok": True, "changed": 1, "unread": 4}
    assert engine("inbox.list", unread=True)["total"] == 4
    assert engine("inbox.mark", read=False, ids=[opened])["unread"] == 5
    assert engine("inbox.mark", read=True, all=True)["changed"] == 5
    assert engine("inbox.list", unread=True)["items"] == []


def test_inbox_sorts(engine, fake, tmp_path):
    engine.config_override = make_config(tmp_path, entries=("alpha", "beta"))
    engine("check")
    write_items(fake, {
        "alpha": [item("1.1")],
        "beta": [item("1.2")],
        "_labels": {"alpha": "Zed", "beta": "Ant"},
    })
    engine("check")
    engine("priority.set", source="fake", key="alpha", priority="high")

    def order(sort):
        return [i["target"] for i in engine("inbox.list", sort=sort)["items"]]

    assert order("newest") == ["beta", "alpha"]
    assert order("priority") == ["alpha", "beta"]
    assert order("name") == ["beta", "alpha"]
    assert engine("inbox.list", target={"source": "fake", "key": "alpha"})["total"] == 1


def test_snooze_is_kept_until_read(engine, fake):
    engine("check")
    write_items(fake, {"alpha": [item("1.1")]})
    (found,) = engine("check")["items"]

    until = engine("inbox.snooze", ids=[found["id"]], minutes=30)["until"]

    (listed,) = engine("inbox.list")["items"]
    assert listed["snoozed_until"] == until
    engine("inbox.mark", read=True, ids=[found["id"]])
    assert engine("inbox.list")["items"][0]["snoozed_until"] is None
    assert engine("inbox.snooze", ids=["i_nope"])["error"]["code"] == "not_found"


def test_bad_requests(engine):
    assert engine("inbox.list", limit=0)["error"] == {
        "code": "bad_request", "message": "limit must be between 1 and 500",
    }
    assert engine("inbox.list", nope=1)["error"]["code"] == "bad_request"
    assert engine("inbox.mark", read=True)["error"]["code"] == "bad_request"
    assert engine("settings.set", settings={"check_interval_hours": 5})["error"]["message"] == (
        "check_interval_hours must be one of 1, 3, 6, 12, 24"
    )
    assert engine("settings.set", settings={"color": "red"})["error"]["code"] == "bad_request"
    assert engine("check", sources=["nope"])["error"]["code"] == "bad_request"
    assert engine("inbox.purge")["error"] == {
        "code": "unknown_op", "message": "unknown op `inbox.purge`",
    }


def test_settings_have_defaults_and_keep_what_is_set(engine):
    assert engine("settings.get")["settings"] == api.DEFAULT_SETTINGS
    reply = engine("settings.set", settings={"digest_time": "18:00", "check_interval_hours": 12})
    assert reply["settings"]["digest_time"] == "18:00"
    assert engine("settings.get")["settings"]["check_interval_hours"] == 12


def test_unknown_kv_keys_are_left_alone(engine, tmp_path):
    with State(tmp_path / "state.db") as state:
        state.cache_set("app", "from_a_newer_app", "x")
    engine("settings.set", settings={"os_notifications": False})
    with State(tmp_path / "state.db") as state:
        assert state.cache_get("app", "from_a_newer_app") == "x"


def test_targets_list(engine, fake, tmp_path):
    engine.config_override = make_config(tmp_path, entries=("alpha", "broken"))
    write_items(fake, {"alpha": [item("1.1")], "broken": "fail", "_labels": {"alpha": "Alpha"}})
    engine("check")
    engine("priority.set", source="fake", key="alpha", priority="low")

    alpha, broken = engine("targets.list")["targets"]

    assert alpha["display"] == "Alpha" and alpha["priority"] == "low"
    assert alpha["last_checked"] is not None and alpha["last_error"] is None
    assert broken["last_checked"] is None and "broken is down" in broken["last_error"]
    (problem,) = engine("problems.list")["problems"]
    assert problem["kind"] == "source" and problem["target"] == "broken"


def test_targets_remember_their_latest_item(engine, fake, tmp_path):
    engine("check")
    assert engine("targets.list")["targets"][0]["latest"] is None
    write_items(fake, {"alpha": [item("1.1"), item("1.3", title="Alpha 1.3"), item("1.2")]})
    engine("check")

    (alpha,) = engine("targets.list")["targets"]
    assert alpha["latest"] == {"version": "1.3", "title": "Alpha 1.3", "published": "2026-10-04T12:00:00Z"}

    # kept apart from the inbox, which is pruned
    engine("inbox.mark", read=True, all=True)
    with State(tmp_path / "state.db") as state:
        state._conn.execute("DELETE FROM inbox")
        state._conn.commit()
    write_items(fake, {"alpha": []})
    engine("check")
    assert engine("targets.list")["targets"][0]["latest"]["version"] == "1.3"

    # the CLI's checks count too
    write_items(fake, {"alpha": [item("1.4")]})
    assert main(["check", "-c", str(engine.config_override), "--state", str(tmp_path / "state.db")]) == 0
    assert engine("targets.list")["targets"][0]["latest"]["version"] == "1.4"

    engine("targets.remove", source="fake", key="alpha", wipe=True)
    with State(tmp_path / "state.db") as state:
        assert state.latest() == {}


@respx.mock
def test_problems_name_the_target_to_retry(tmp_path, fake):
    config = make_config(
        tmp_path, _hooks("  webhooks: [https://example.com/hook]\n"), entries=("alpha", "broken")
    )
    respx.post("https://example.com/hook").mock(return_value=httpx.Response(502))
    engine = Engine(config, tmp_path / "state.db")
    engine("check")
    write_items(fake, {"alpha": [item("1.1")], "broken": "fail"})

    checked = engine("check")

    assert [(e["kind"], e["key"]) for e in checked["errors"]] == [("source", "broken")]
    assert [(e["kind"], e["key"]) for e in checked["notify_failures"]] == [("notify", None)]
    assert {p["key"] for p in engine("problems.list")["problems"]} == {"broken", None}
    # retry just it
    write_items(fake, {"alpha": [item("1.1")], "broken": [item("2.1")]})
    retried = engine("check", targets=[{"source": "fake", "key": checked["errors"][0]["key"]}])
    assert retried["errors"] == [] and [i["target"] for i in retried["items"]] == ["broken"]
    assert engine.events[-1]["of"] == 1 and engine.events[-1]["target"]["key"] == "broken"


def test_problems_kept_before_keys_still_read(engine, tmp_path):
    engine("status")
    with State(tmp_path / "state.db") as state:
        old = {"kind": "source", "source": "fake", "target": "alpha", "message": "boom"}
        state.cache_set("app", "problems", json.dumps({"checked_at": "2026-10-29T08:00:06Z", "problems": [old]}))
    assert engine("problems.list")["problems"] == [{**old, "key": None}]
    assert engine("targets.list")["targets"][0]["last_error"] == "boom"


def test_status(engine, fake, tmp_path):
    status = engine("status")
    assert status["counts"] == {"targets": 1, "unread": 0, "problems": 0}
    assert status["self_watch"] == "absent" and status["last_run"] is None
    engine("check")
    status = engine("status")
    assert status["last_run_by"] == "app" and status["last_run"] is not None
    engine("settings.set", settings={"self_watch_declined": True})
    assert engine("status")["self_watch"] == "declined"

    missing = Engine(tmp_path / "none.yaml", tmp_path / "none.db")("status")
    assert not missing["config_exists"] and missing["counts"] is None
    assert not (tmp_path / "none.db").exists()


def test_last_run_by_follows_whoever_checked(engine, fake, tmp_path):
    engine("check")
    assert main(["check", "-c", str(engine.config_override), "--state", str(tmp_path / "state.db")]) == 0
    assert engine("status")["last_run_by"] == "cli"
    engine("check")
    assert engine("status")["last_run_by"] == "app"


def test_last_run_client_names_the_client_that_checked(engine, fake, tmp_path):
    engine("hello", client={"name": "Update Checker", "version": "0.1.0", "platform": "other"})
    engine("check")
    status = engine("status")
    assert status["last_run_by"] == "app" and status["last_run_client"] == "Update Checker"

    # Another engine, as a second client would have, that doesn't name itself
    other = Engine(engine.config_override, tmp_path / "state.db")
    other("hello")
    other("check")
    assert engine("status")["last_run_client"] is None

    engine("check")
    assert main(["check", "-c", str(engine.config_override), "--state", str(tmp_path / "state.db")]) == 0
    status = engine("status")
    assert status["last_run_by"] == "cli" and status["last_run_client"] is None


def test_check_only_some_targets(engine, fake, tmp_path):
    engine.config_override = make_config(tmp_path, entries=("alpha", "beta"))
    write_items(fake, {"alpha": [item("1.1")], "beta": [item("2.1")]})

    reply = engine("check", targets=[{"source": "fake", "key": "beta"}])

    assert [t["key"] for t in reply["baselined"]] == ["beta"]
    assert [t["key"] for t in engine("check")["baselined"]] == ["alpha"]


def test_a_second_check_is_busy(engine, fake):
    write_items(fake, {"alpha": {"sleep": 1, "items": [item("1.1")]}})
    replies = []
    first = threading.Thread(target=lambda: replies.append(engine("check")))
    first.start()
    while not engine.checking:
        time.sleep(0.01)
    # other ops share the check's history meanwhile
    assert engine("inbox.list")["ok"]
    assert engine("check")["error"]["code"] == "busy"
    first.join()
    assert replies[0]["ok"]


def test_a_check_starting_as_an_op_opens_the_history_does_not_overtake_it(engine, fake, monkeypatch):
    write_items(fake, {"alpha": {"sleep": 1, "items": [item("1.1")]}})
    replies = []
    check = threading.Thread(target=lambda: replies.append(engine("check")))
    open_state = engine._open_state

    def open_late(config, *unlocked):
        # the op found nothing to share, and doesn't have the lock yet
        if threading.current_thread() is not check:
            check.start()
            time.sleep(0.3)
        return open_state(config, *unlocked)

    monkeypatch.setattr(engine, "_open_state", open_late)

    assert engine("inbox.list")["ok"]
    assert not replies
    check.join()
    assert replies[0]["ok"]


def test_the_cli_holding_the_history_is_history_busy(engine, tmp_path):
    engine.lock_timeout = 0.2
    with State(tmp_path / "state.db"):
        assert engine("inbox.list")["error"]["code"] == "history_busy"


def test_add_preview_and_remove(engine, fake, tmp_path):
    write_items(fake, {"beta": [item("2.1"), item("2.2")], "_labels": {"beta": "Beta"}})

    preview = engine("targets.preview", value="fake:beta")
    assert preview["source"] == "fake" and preview["entry"] == "beta"
    assert preview["display"] == "Beta" and not preview["already_watching"]
    assert preview["newest"]["title"] == "beta 2.2"
    assert not (tmp_path / "state.db").exists()  # nothing recorded

    added = engine("targets.add", source="fake", entries=["beta"])
    assert added["added"] == ["beta"] and added["targets"][0]["key"] == "beta"
    assert engine("targets.add", source="fake", entries=["beta"])["skipped"] == ["beta"]
    assert engine("targets.preview", value="fake:beta")["already_watching"]

    engine("check", targets=[{"source": "fake", "key": "beta"}])
    write_items(fake, {"beta": [item("2.1"), item("2.2"), item("2.3")]})
    engine("check")
    engine("priority.set", source="fake", key="beta", priority="high")

    removed = engine("targets.remove", source="fake", key="beta", wipe=True)
    assert removed["removed"] == ["beta"]
    assert removed["wiped"]["inbox"] == 2 and removed["wiped"]["seen"] == 3
    assert "beta" not in engine.config_override.read_text()
    with State(tmp_path / "state.db") as state:
        assert state.priorities() == {}
    assert engine("targets.remove", source="fake", key="beta")["error"]["code"] == "not_found"


def test_removing_without_wipe_drops_unread_items(engine, fake, tmp_path):
    engine.config_override = make_config(tmp_path, entries=("alpha", "beta"))
    engine("check")
    write_items(fake, {"alpha": [item("1.1")], "beta": [item("2.1")]})
    engine("check")

    assert engine("targets.remove", source="fake", key="beta")["wiped"] is None

    assert [i["target"] for i in engine("inbox.list")["items"]] == ["alpha"]


def test_deleting_the_read_items_of_a_target_no_longer_followed(engine, fake, tmp_path):
    engine.config_override = make_config(tmp_path, entries=("alpha", "beta"))
    engine("check")
    write_items(fake, {"alpha": [item("1.1")], "beta": [item("2.1")]})
    engine("check")
    beta = [i["id"] for i in engine("inbox.list")["items"] if i["target"] == "beta"]
    engine("inbox.mark", read=True, ids=beta)
    engine("targets.remove", source="fake", key="beta")
    # read items stay after a remove without wipe
    left = [i["id"] for i in engine("inbox.list")["items"] if i["target"] == "beta"]
    assert left

    reply = engine("inbox.delete", ids=[*left, "i_not_there"])

    assert reply == {"ok": True, "deleted": len(left), "unread": 1}
    assert {i["target"] for i in engine("inbox.list")["items"]} == {"alpha"}


def test_a_deleted_item_isnt_reported_again(engine, fake):
    write_items(fake, {"alpha": [item("1.1")]})
    engine("check")
    write_items(fake, {"alpha": [item("1.1"), item("1.2")]})
    engine("check")
    ids = [i["id"] for i in engine("inbox.list")["items"]]
    engine("inbox.snooze", ids=ids)
    engine("inbox.delete", ids=ids)
    engine("check")
    assert engine("inbox.list")["items"] == []


def test_inbox_delete_needs_ids(engine):
    assert engine("inbox.delete", ids=[])["error"]["code"] == "bad_request"


def test_a_cli_rm_takes_unread_items_on_the_next_check(engine, fake, tmp_path):
    engine.config_override = make_config(tmp_path, entries=("alpha", "beta"))
    engine("check")
    write_items(fake, {"alpha": [item("1.1")], "beta": [item("2.1")]})
    engine("check")
    assert main(["rm", "-c", str(engine.config_override), "fake", "beta"]) == 0

    engine("check")

    assert [i["target"] for i in engine("inbox.list")["items"]] == ["alpha"]


def test_preview_says_which_source_is_meant(tmp_path):
    engine = Engine(tmp_path / "config.yaml", tmp_path / "state.db")
    ambiguous = engine("targets.preview", value="express")
    assert ambiguous["error"]["code"] == "ambiguous"
    assert ambiguous["error"]["choices"] == [
        "crates", "homebrew", "modrinth", "npm", "nuget", "pypi", "rubygems",
    ]
    assert engine("targets.preview", value="hello there")["error"]["code"] == "unrecognized"


def test_preview_reports_a_failed_fetch(engine, fake):
    write_items(fake, {"down": "fail"})
    reply = engine("targets.preview", value="down", source="fake")
    assert reply["newest"] is None and "down is down" in reply["fetch_error"]


def test_import_preview_and_apply(engine, tmp_path):
    engine.config_override.write_text(
        "about:\n  version: 1\nsettings:\n  privacy:\n    jitter: [0, 0]\nsources:\n  pypi:\n    - httpx\n", encoding="utf-8"
    )
    content = "httpx>=0.27\nrich\n-e ./local\n"

    preview = engine("import.preview", content=content, format="requirements.txt")
    assert preview["add"] == [{"source": "pypi", "entries": ["rich"]}]
    assert preview["already"] == [{"source": "pypi", "entries": ["httpx"]}]
    assert preview["skipped"]
    assert "rich" not in engine.config_override.read_text()

    applied = engine("import.apply", content=content, format="requirements.txt")
    assert applied["added"] == [{"source": "pypi", "entries": ["rich"]}]
    assert applied["targets"] == [{"source": "pypi", "key": "rich", "display": "rich"}]
    assert "- rich" in engine.config_override.read_text()

    bad = engine("import.preview", path=str(tmp_path / "nothing.txt"))
    assert bad["error"]["code"] == "bad_request"


def test_config_init_writes_only_the_self_watch(tmp_path):
    engine = Engine(tmp_path / "new" / "config.yaml", tmp_path / "state.db")
    assert engine("status")["config_exists"] is False

    assert engine("config.init") == {
        "ok": True,
        "config_path": str(tmp_path / "new" / "config.yaml"),
        "created": True,
        "self_watch_added": True,
    }

    (target,) = engine("targets.list")["targets"]
    assert target["starred"] and target["key"] == "github.com/Void1-1/youpdated"
    (built,), _ = build_targets(load_config(tmp_path / "new" / "config.yaml"))
    assert built.versions.match == (APP_TAGS,) and built.ignore == {"prerelease"}
    assert engine("status")["self_watch"] == "watching"
    assert engine("config.init")["self_watch_added"] is False


def test_config_init_adds_the_self_watch_to_a_cli_config(engine, tmp_path):
    before = engine.config_override.read_text()

    assert engine("config.init", self_watch=True)["self_watch_added"]

    after = engine.config_override.read_text()
    assert after.startswith(before.rstrip("\n"))
    # only this app's releases
    assert (
        f"- {{repo: Void1-1/youpdated, ignore: [prerelease], versions: {{match: {APP_TAGS}}}}}"
        in after
    )
    (git,) = [t for t in engine("targets.list")["targets"] if t["source"] == "git"]
    assert git["starred"]


# digest and notifications


def _hooks(body: str) -> str:
    return "notify:\n" + body


@respx.mock
def test_endpoints_take_the_priorities_they_ask_for(tmp_path, fake):
    config = make_config(
        tmp_path,
        _hooks(
            "  webhooks:\n"
            "    - https://example.com/default\n"
            "    - {url: https://example.com/high, priority: high}\n"
            "    - {url: https://example.com/everything, priority: low}\n"
        ),
        entries=("alpha", "beta", "gamma"),
    )
    routes = {
        name: respx.post(f"https://example.com/{name}").mock(return_value=httpx.Response(204))
        for name in ("default", "high", "everything")
    }
    engine = Engine(config, tmp_path / "state.db")
    engine("check")
    engine("priority.set", source="fake", key="alpha", priority="high")
    engine("priority.set", source="fake", key="gamma", priority="low")
    write_items(fake, {name: [item("1.1")] for name in ("alpha", "beta", "gamma")})

    assert engine("check")["notify_failures"] == []

    def got(name):
        return sorted(u["target"] for u in json.loads(routes[name].calls.last.request.content)["updates"])

    assert got("default") == ["alpha", "beta"]
    assert got("high") == ["alpha"]
    assert got("everything") == ["alpha", "beta", "gamma"]


@respx.mock
def test_a_digest_holds_what_it_would_send(tmp_path, fake):
    config = make_config(
        tmp_path,
        _hooks(
            "  webhooks:\n"
            "    - https://example.com/digest\n"
            "    - {url: https://example.com/now, digest: false}\n"
        ),
        entries=("alpha", "beta"),
    )
    digest = respx.post("https://example.com/digest").mock(return_value=httpx.Response(204))
    now = respx.post("https://example.com/now").mock(return_value=httpx.Response(204))
    engine = Engine(config, tmp_path / "state.db")
    engine("check")
    engine("priority.set", source="fake", key="alpha", priority="high")
    engine("settings.set", settings={"digest_time": "18:00"})
    write_items(fake, {"alpha": [item("1.1")], "beta": [item("2.1")]})

    checked = engine("check")

    assert checked["held"] == 1
    assert [a["priority"] for a in checked["alerts"]] == ["high"]
    assert [u["target"] for u in json.loads(digest.calls.last.request.content)["updates"]] == ["alpha"]
    assert len(json.loads(now.calls.last.request.content)["updates"]) == 2

    sent = engine("digest.send")

    assert [i["target"] for i in sent["items"]] == ["beta"]
    assert sent["alerts"] == [
        {"priority": "normal", "target": None, "item_ids": [inbox_id("fake", "beta", "2.1")]}
    ]
    assert [u["target"] for u in json.loads(digest.calls.last.request.content)["updates"]] == ["beta"]
    assert now.call_count == 1  # it had them already
    assert engine("digest.send")["items"] == []


@respx.mock
def test_webhooks_get_the_installed_version_now_and_in_the_digest(tmp_path, fake):
    config = make_config(
        tmp_path,
        _hooks(
            "  webhooks:\n"
            "    - https://example.com/digest\n"
            "    - {url: https://example.com/now, digest: false}\n"
        ),
        entries=("{name: alpha, installed: '1.0'}", "beta"),
    )
    digest = respx.post("https://example.com/digest").mock(return_value=httpx.Response(204))
    now = respx.post("https://example.com/now").mock(return_value=httpx.Response(204))
    engine = Engine(config, tmp_path / "state.db")
    write_items(fake, {"alpha": [item("1.0")], "beta": [item("2.0")]})
    engine("check")
    engine("settings.set", settings={"digest_time": "18:00"})
    write_items(fake, {"alpha": [item("1.0"), item("1.1")], "beta": [item("2.0"), item("2.1")]})

    engine("check")
    engine("digest.send")

    for hook in (now, digest):
        sent = json.loads(hook.calls.last.request.content)["updates"]
        assert {u["target"]: u["installed"] for u in sent} == {"alpha": "1.0", "beta": None}


@respx.mock
def test_turning_the_digest_off_sends_what_it_held_next_check(tmp_path, fake):
    config = make_config(
        tmp_path,
        _hooks(
            "  webhooks:\n"
            "    - https://example.com/digest\n"
            "    - {url: https://example.com/now, digest: false}\n"
        ),
    )
    digest = respx.post("https://example.com/digest").mock(return_value=httpx.Response(204))
    now = respx.post("https://example.com/now").mock(return_value=httpx.Response(204))
    engine = Engine(config, tmp_path / "state.db")
    engine("check")
    engine("settings.set", settings={"digest_time": "08:30"})
    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("check")["held"] == 1
    assert digest.call_count == 0 and now.call_count == 1

    engine("settings.set", settings={"digest_time": None})
    # nothing goes out until the next check
    assert digest.call_count == 0

    checked = engine("check")

    held = inbox_id("fake", "alpha", "1.1")
    assert checked["new"] == 0 and [i["id"] for i in checked["items"]] == [held]
    assert checked["alerts"] == [{"priority": "normal", "target": None, "item_ids": [held]}]
    assert [u["uid"] for u in json.loads(digest.calls.last.request.content)["updates"]] == ["1.1"]
    assert now.call_count == 1  # it had it already
    assert engine("check")["alerts"] == [] and digest.call_count == 1
    assert engine("inbox.list", unread=True)["total"] == 1


def test_held_items_wait_out_a_check_that_sends_nothing(engine, fake):
    engine("check")
    engine("settings.set", settings={"digest_time": "08:30"})
    write_items(fake, {"alpha": [item("1.1")]})
    engine("check")
    engine("settings.set", settings={"digest_time": None})

    assert engine("check", notify=False)["alerts"] == []

    assert len(engine("check")["alerts"]) == 1


def test_an_empty_config_watches_nothing(tmp_path, fake):
    config = tmp_path / "config.yaml"
    engine = Engine(config, tmp_path / "state.db")
    assert engine("config.init", self_watch=False)["created"]

    status = engine("status")
    assert status["config_error"] is None and status["counts"]["targets"] == 0
    assert status["self_watch"] == "absent"
    assert engine("targets.list")["targets"] == []
    checked = engine("check")
    assert checked["items"] == [] and checked["errors"] == [] and checked["new"] == 0

    assert engine("targets.add", source="fake", entries=["alpha"])["added"] == ["alpha"]
    assert [t["key"] for t in engine("targets.list")["targets"]] == ["alpha"]


@pytest.mark.parametrize("text", ["", "sources:\n", "sources: {}\n", "sources:\n  npm:\n"])
def test_every_form_of_empty_is_fine(tmp_path, text):
    config = tmp_path / "config.yaml"
    config.write_text(f"about:\n  version: 1\n{text}" if text else "", encoding="utf-8")
    engine = Engine(config, tmp_path / "state.db")
    assert engine("status")["counts"] == {"targets": 0, "unread": 0, "problems": 0}
    assert engine("check")["ok"]


def test_removing_the_last_entry_leaves_an_empty_config(tmp_path, fake):
    engine = Engine(tmp_path / "config.yaml", tmp_path / "state.db")
    engine("config.init")
    engine("targets.add", source="fake", entries=["alpha"])

    engine("targets.remove", source="fake", key="alpha")
    starred = engine("targets.remove", source="git", key="github.com/Void1-1/youpdated")

    assert starred["removed"] == ["github.com/Void1-1/youpdated"]
    assert engine("targets.list")["targets"] == []
    assert engine("status")["config_error"] is None
    assert engine("check")["ok"]
    # the app can watch itself once more
    assert engine("config.init")["self_watch_added"]
    (target,) = engine("targets.list")["targets"]
    assert target["starred"]


def test_the_cli_still_says_an_empty_config_checks_nothing(tmp_path, capsys):
    config = tmp_path / "config.yaml"
    config.write_text("about:\n  version: 1\nsources: {}\n", encoding="utf-8")
    assert main(["check", "-c", str(config), "--state", str(tmp_path / "state.db")]) == 1
    # Rich wraps the long tmp path at the console width, splitting the words
    assert "Nothing to check" in " ".join(capsys.readouterr().out.split())


def _recorder(tmp_path: Path) -> tuple[list[str], Path]:
    script = tmp_path / "record.py"
    script.write_text(
        "import json, sys\n"
        "with open(sys.argv[1], 'a') as f:\n"
        "    f.write(json.dumps(json.load(sys.stdin)['target']) + '\\n')\n"
    )
    out = tmp_path / "calls.jsonl"
    return [sys.executable, str(script), str(out)], out


def test_a_command_takes_its_own_priority_and_digest(tmp_path, fake):
    argv, out = _recorder(tmp_path)
    config = make_config(
        tmp_path,
        _hooks(f"  command:\n    run: {json.dumps(argv)}\n    priority: low\n    digest: false\n"),
        entries=("alpha", "gamma"),
    )
    engine = Engine(config, tmp_path / "state.db")
    engine("check")
    engine("priority.set", source="fake", key="gamma", priority="low")
    engine("settings.set", settings={"digest_time": "18:00"})
    write_items(fake, {"alpha": [item("1.1")], "gamma": [item("3.1")]})

    engine("check")

    assert sorted(json.loads(line) for line in out.read_text().splitlines()) == ["alpha", "gamma"]


@respx.mock
def test_the_cli_applies_priorities_and_ignores_the_digest(tmp_path, fake):
    config = make_config(
        tmp_path, _hooks("  webhooks: [https://example.com/hook]\n"), entries=("alpha", "gamma")
    )
    hook = respx.post("https://example.com/hook").mock(return_value=httpx.Response(204))
    args = ["check", "-c", str(config), "--state", str(tmp_path / "state.db"), "--json"]
    assert main(args) == 0
    with State(tmp_path / "state.db") as state:
        state.set_priority("fake", "gamma", "low")
        state.cache_set("app", "digest_time", json.dumps("18:00"))
    write_items(fake, {"alpha": [item("1.1")], "gamma": [item("3.1")]})

    assert main(args) == 0

    assert [u["target"] for u in json.loads(hook.calls.last.request.content)["updates"]] == ["alpha"]


# pruning, wiping


def test_read_items_expire_and_unread_ones_stay(engine, fake, tmp_path):
    engine("check")
    write_items(fake, {"alpha": [item("1.1"), item("1.2")]})
    first, second = engine("check")["items"]
    engine("inbox.mark", read=True, ids=[first["id"]])
    db = sqlite3.connect(tmp_path / "state.db")
    db.execute("UPDATE inbox SET found_at = '2020-01-01T00:00:00Z'")
    db.commit()
    db.close()

    engine("check")

    assert [i["id"] for i in engine("inbox.list")["items"]] == [second["id"]]


def test_rm_wipe_clears_the_inbox(engine, fake, tmp_path):
    engine("check")
    write_items(fake, {"alpha": [item("1.1")]})
    engine("check")
    engine("priority.set", source="fake", key="alpha", priority="high")

    assert main(["rm", "-c", str(engine.config_override), "--wipe", "--state", str(tmp_path / "state.db"), "fake", "alpha"]) == 0

    with State(tmp_path / "state.db") as state:
        assert state.inbox_unread() == 0 and state.priorities() == {}


# encryption


@encryption
def test_locked_until_unlocked(tmp_path, fake, monkeypatch):
    config = make_config(tmp_path)
    crypto.write_private(config, crypto.encrypt(config.read_bytes(), "pw"))
    engine = Engine(config, tmp_path / "state.db")

    status = engine("status")
    assert status["locked"] and status["counts"] is None
    assert engine("inbox.list")["error"]["code"] == "locked"
    assert engine("unlock", passphrase="nope")["error"]["code"] == "wrong_passphrase"
    assert engine("unlock", passphrase="pw")["encrypted"] == {"config": True, "history": False}

    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("check")["ok"]
    assert crypto.is_encrypted_file(tmp_path / "state.db")
    assert engine("inbox.list")["total"] == 1

    snapshot = tmp_path / "group" / "snapshot.json"
    assert engine("snapshot.write", path=str(snapshot))["redacted"]
    written = json.loads(snapshot.read_text())
    assert written["redacted"] and written["items"] == [] and written["unread"] == 0
    Draft202012Validator(SCHEMAS["snapshot.schema.json"], registry=REGISTRY).validate(written)


def holds_keys(engine: Engine) -> bool:
    return any(u is not None and u.holds_secrets() for u in (engine._unlocked, engine._forgetting))


def unlocked_of(engine: Engine) -> crypto.Unlocked:
    assert engine._unlocked is not None
    return engine._unlocked


def header(path: Path) -> crypto.Header:
    found = crypto.header_of(path)
    assert found is not None
    return found


@encryption
def test_lock_forgets_the_passphrase_and_key(tmp_path, fake):
    config = make_config(tmp_path)
    crypto.write_private(config, crypto.encrypt(config.read_bytes(), "pw"))
    engine = Engine(config, tmp_path / "state.db")
    engine("unlock", passphrase="pw")
    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("check")["ok"]
    assert holds_keys(engine)
    held = unlocked_of(engine)

    assert engine("lock")["locked"]
    assert not holds_keys(engine) and not held.holds_secrets()
    assert engine("status")["locked"]
    assert engine("inbox.list")["error"]["code"] == "locked"
    assert engine("lock")["locked"]

    assert engine("unlock", passphrase="pw")["ok"]
    assert engine("inbox.list")["total"] == 1


def test_lock_with_nothing_encrypted_changes_nothing(engine):
    assert engine("lock") == {"ok": True, "locked": False}
    assert engine("inbox.list")["ok"]


@encryption
def test_a_check_running_when_locked_finishes_then_the_key_is_forgotten(tmp_path, fake):
    config = make_config(tmp_path)
    crypto.write_private(config, crypto.encrypt(config.read_bytes(), "pw"))
    engine = Engine(config, tmp_path / "state.db")
    engine("unlock", passphrase="pw")
    write_items(fake, {"alpha": {"sleep": 1, "items": [item("1.1")]}})
    replies = []
    first = threading.Thread(target=lambda: replies.append(engine("check")))
    first.start()
    # once it's fetching, with its history open
    while engine._shared is None:
        time.sleep(0.01)

    assert engine("lock")["locked"]
    assert engine("inbox.list")["error"]["code"] == "locked"
    first.join()
    engine.follow_up()

    assert replies[0]["ok"] and replies[0]["baselined"]
    assert not holds_keys(engine)
    assert crypto.is_encrypted_file(tmp_path / "state.db")
    with State(tmp_path / "state.db", passphrase="pw") as state:
        assert state.last_run() is not None


@encryption
def test_a_lock_before_a_first_check_opens_the_history_still_encrypts_it(tmp_path, fake, monkeypatch):
    """The check reads the key once as it starts, not again after `lock` has cleared it"""
    config = make_config(tmp_path)
    crypto.write_private(config, crypto.encrypt(config.read_bytes(), "pw"))
    engine = Engine(config, tmp_path / "state.db")
    engine("unlock", passphrase="pw")
    write_items(fake, {"alpha": {"items": [item("1.1")]}})
    open_state = engine._open_state

    def lock_first(config, *unlocked):
        assert engine("lock")["locked"]
        return open_state(config, *unlocked)

    monkeypatch.setattr(engine, "_open_state", lock_first)
    assert engine("check")["ok"]
    assert crypto.is_encrypted_file(tmp_path / "state.db")
    assert not holds_keys(engine)


@encryption
def test_unlocking_again_before_that_check_finishes_still_forgets_its_key(tmp_path, fake):
    config = make_config(tmp_path)
    crypto.write_private(config, crypto.encrypt(config.read_bytes(), "pw"))
    engine = Engine(config, tmp_path / "state.db")
    engine("unlock", passphrase="pw")
    write_items(fake, {"alpha": {"sleep": 1, "items": [item("1.1")]}})
    first = threading.Thread(target=lambda: engine("check"))
    first.start()
    while not engine.checking:
        time.sleep(0.01)
    engine("lock")
    assert engine("unlock", passphrase="pw")["ok"]
    first.join()
    engine.follow_up()

    assert engine("lock")["locked"]
    assert not holds_keys(engine)


def test_a_plain_history_snapshot_has_titles(engine, fake, tmp_path):
    engine("check")
    write_items(fake, {"alpha": [item("1.1"), item("1.2")]})
    engine("check")

    reply = engine("snapshot.write", path=str(tmp_path / "snapshot.json"))

    written = json.loads((tmp_path / "snapshot.json").read_text())
    Draft202012Validator(SCHEMAS["snapshot.schema.json"], registry=REGISTRY).validate(written)
    assert not reply["redacted"] and reply["items"] == 2
    assert [i["title"] for i in written["items"]] == ["alpha 1.2", "alpha 1.1"]


@encryption
def test_unlocking_derives_once_then_holds_only_the_key(tmp_path, fake, monkeypatch):
    config = make_config(tmp_path)
    crypto.write_private(config, crypto.encrypt(config.read_bytes(), "pw"))
    engine = Engine(config, tmp_path / "state.db")
    engine("unlock", passphrase="pw")
    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("check")["ok"]
    calls = []
    derive = crypto._derive
    monkeypatch.setattr(crypto, "_derive", lambda *a: (calls.append(a), derive(*a))[1])

    engine("lock")
    assert engine("unlock", passphrase="pw")["ok"]
    assert engine("inbox.list")["total"] == 1
    assert len(calls) == 1
    assert unlocked_of(engine).passphrase is None and unlocked_of(engine).key is not None


@encryption
def test_a_remembered_key_unlocks_until_the_passphrase_makes_a_new_one(tmp_path, fake):
    config = make_config(tmp_path)
    crypto.write_private(config, crypto.encrypt(config.read_bytes(), "pw"))
    engine = Engine(config, tmp_path / "state.db")
    assert engine("key.get")["error"]["code"] == "locked"
    engine("unlock", passphrase="pw")
    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("check")["ok"]
    got = engine("key.get")
    assert set(got) == {"ok", "key", "key_id"}

    other = Engine(config, tmp_path / "state.db")
    assert other("unlock", key=got["key"])["encrypted"] == {"config": True, "history": True}
    assert other("inbox.list")["total"] == 1
    assert other("unlock", key="nope")["error"]["code"] == "bad_request"
    assert "nope" not in other("unlock", key="nope")["error"]["message"]
    assert other("unlock")["error"]["code"] == "bad_request"

    # `youpdated passphrase` from a terminal while the app is unlocked with the key
    fresh = crypto.Unlocked("new")
    for path, role in ((config, crypto.ROLE_CONFIG), (tmp_path / "state.db", crypto.ROLE_HISTORY)):
        payload, _ = crypto.Unlocked("pw").open(path.read_bytes())
        crypto.write_sealed(path, payload, fresh, role)

    assert other("inbox.list")["error"]["code"] == "stale_key"
    assert other("status")["locked"]
    assert other("unlock", key=got["key"])["error"]["code"] == "stale_key"
    assert other("unlock", passphrase="pw")["error"]["code"] == "wrong_passphrase"
    assert other("unlock", passphrase="new")["ok"]


@encryption
def test_the_app_encrypts_a_plain_setup_and_stays_unlocked(tmp_path, fake):
    config, state = make_config(tmp_path), tmp_path / "state.db"
    engine = Engine(config, state)
    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("check")["ok"]

    reply = engine("encryption.enable", passphrase="pw")
    check_reply("encryption.enable", reply)
    assert reply["encrypted"] == {"config": True, "history": True}
    headers = [header(config), header(state)]
    assert headers[0].key_id == headers[1].key_id
    assert not engine("status")["locked"] and engine("inbox.list")["total"] == 1
    assert headers[0].key_id is not None and engine("key.get")["key_id"] == headers[0].key_id.hex()
    assert unlocked_of(engine).passphrase is None
    assert engine("encryption.enable", passphrase="pw")["error"]["code"] == "bad_request"

    other = Engine(config, state)
    assert other("status")["locked"]
    assert other("unlock", passphrase="pw")["ok"] and other("inbox.list")["total"] == 1


@encryption
def test_the_app_changes_the_passphrase_and_the_key(tmp_path, fake):
    config, state = make_config(tmp_path), tmp_path / "state.db"
    engine = Engine(config, state)
    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("check")["ok"]
    engine("encryption.enable", passphrase="pw")
    old_key = engine("key.get")["key"]
    blobs = config.read_bytes(), state.read_bytes()

    wrong = engine("encryption.change", passphrase="nope", new_passphrase="new")
    assert wrong["error"]["code"] == "wrong_passphrase"
    assert "nope" not in wrong["error"]["message"] and "new" not in wrong["error"]["message"].split()
    assert (config.read_bytes(), state.read_bytes()) == blobs
    assert not engine("status")["locked"]
    assert engine("encryption.change", passphrase="pw", new_passphrase="")["error"]["code"] == "bad_request"

    reply = engine("encryption.change", passphrase="pw", new_passphrase="new")
    check_reply("encryption.change", reply)
    new_key = engine("key.get")["key"]
    assert new_key != old_key and engine("inbox.list")["total"] == 1

    other = Engine(config, state)
    assert other("unlock", key=old_key)["error"]["code"] == "stale_key"
    assert other("unlock", passphrase="pw")["error"]["code"] == "wrong_passphrase"
    assert other("unlock", key=new_key)["ok"]


@encryption
def test_a_passphrase_change_that_cant_write_the_history_changes_nothing(tmp_path, fake, monkeypatch):
    config, state = make_config(tmp_path), tmp_path / "state.db"
    engine = Engine(config, state)
    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("check")["ok"]
    engine("encryption.enable", passphrase="pw")
    key = engine("key.get")["key"]
    blobs = config.read_bytes(), state.read_bytes()

    real = os.replace

    def replace(src, dst):
        if Path(dst) == state.resolve():
            raise OSError(13, "Permission denied")
        return real(src, dst)

    with monkeypatch.context() as patched:
        patched.setattr(os, "replace", replace)
        reply = engine("encryption.change", passphrase="pw", new_passphrase="new")
    assert not reply["ok"] and "Nothing was changed" in reply["error"]["message"]

    assert (config.read_bytes(), state.read_bytes()) == blobs
    assert engine("key.get")["key"] == key and engine("inbox.list")["total"] == 1
    other = Engine(config, state)
    assert other("unlock", passphrase="pw")["ok"] and other("inbox.list")["total"] == 1


@encryption
@pytest.mark.parametrize("op", ["encryption.enable", "encryption.disable"])
def test_turning_encryption_on_or_off_that_cant_write_the_history_changes_nothing(tmp_path, fake, monkeypatch, op):
    config, state = make_config(tmp_path), tmp_path / "state.db"
    engine = Engine(config, state)
    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("check")["ok"]
    if op == "encryption.disable":
        engine("encryption.enable", passphrase="pw")
    encrypted = engine("status")["encrypted"]
    blobs = config.read_bytes(), state.read_bytes()

    real = os.replace

    def replace(src, dst):
        if Path(dst) == state.resolve():
            raise OSError(13, "Permission denied")
        return real(src, dst)

    with monkeypatch.context() as patched:
        patched.setattr(os, "replace", replace)
        reply = engine(op, passphrase="pw")
    assert not reply["ok"] and "Nothing was changed" in reply["error"]["message"]
    assert (config.read_bytes(), state.read_bytes()) == blobs
    assert engine("status")["encrypted"] == encrypted and engine("inbox.list")["total"] == 1


@encryption
def test_the_app_turns_encryption_off(tmp_path, fake):
    config, state = make_config(tmp_path), tmp_path / "state.db"
    text = config.read_text(encoding="utf-8")
    engine = Engine(config, state)
    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("check")["ok"]
    engine("encryption.enable", passphrase="pw")
    held = unlocked_of(engine)

    assert engine("encryption.disable", passphrase="nope")["error"]["code"] == "wrong_passphrase"
    assert crypto.is_encrypted_file(config)
    reply = engine("encryption.disable", passphrase="pw")
    check_reply("encryption.disable", reply)
    assert reply["encrypted"] == {"config": False, "history": False}
    assert config.read_text(encoding="utf-8") == text
    assert not holds_keys(engine) and not held.holds_secrets()
    assert engine("key.get")["key"] is None
    assert engine("inbox.list")["total"] == 1
    assert engine("encryption.disable", passphrase="pw")["error"]["code"] == "bad_request"


@encryption
def test_encryption_waits_for_a_running_check_and_needs_an_unlocked_engine(tmp_path, fake):
    config, state = make_config(tmp_path), tmp_path / "state.db"
    engine = Engine(config, state)
    engine._checking.acquire()
    try:
        assert engine("encryption.enable", passphrase="pw")["error"]["code"] == "busy"
    finally:
        engine._checking.release()
    assert not crypto.is_encrypted_file(config)
    engine("encryption.enable", passphrase="pw")
    engine("lock")
    assert engine("encryption.change", passphrase="pw", new_passphrase="new")["error"]["code"] == "locked"
    assert engine("encryption.disable", passphrase="pw")["error"]["code"] == "locked"


@encryption
def test_a_setup_0x_encrypted_is_refused_with_the_way_forward(tmp_path, fake):
    config = make_config(tmp_path)
    write_items(fake, {"alpha": [item("1.1")]})
    plain = Engine(config, tmp_path / "state.db")
    assert plain("check")["ok"]
    for path in (config, tmp_path / "state.db"):
        crypto.write_private(path, legacy_blob(path.read_bytes(), "pw"))
    before = [path.read_bytes() for path in (config, tmp_path / "state.db")]

    reply = Engine(config, tmp_path / "state.db")("unlock", passphrase="pw")
    assert not reply["ok"] and "`youpdated migrate` with v0.7.0" in reply["error"]["message"]
    assert [path.read_bytes() for path in (config, tmp_path / "state.db")] == before


def test_the_apps_setup_from_betas_is_refused_with_the_upgrade_path(tmp_path, monkeypatch):
    from youpdated import config as config_module

    monkeypatch.setattr(config_module, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(config_module, "data_dir", lambda: tmp_path)
    old = make_config(tmp_path)
    engine = Engine(state=tmp_path / "history" / "default-state.sqlite3")
    reply = engine("status")
    assert reply["error"]["code"] == "config_error"
    assert "`youpdated migrate` with v0.7.0" in reply["error"]["message"]
    assert old.is_file() and not (tmp_path / "configs").exists()
    assert engine("hello")["ok"]


def legacy_blob(payload: bytes, passphrase: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    salt, nonce = os.urandom(16), os.urandom(12)
    header = crypto.MAGIC + bytes([1, 1, 16, 8, 1]) + salt + nonce
    return header + AESGCM(crypto._derive(passphrase, salt, 16, 8, 1)).encrypt(nonce, payload, header)


_BOOT = (
    "import sys; from tests import fake_source; fake_source.register(); "
    "from youpdated.cli import main; sys.exit(main(['api', 'serve'] + sys.argv[1:]))"
)


class Served:
    """`youpdated api serve` in a child process"""

    def __init__(self, config: Path, state: Path, env: dict[str, str]):
        self.proc = subprocess.Popen(
            [sys.executable, "-c", _BOOT, "--config", str(config), "--state", str(state)],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**os.environ, **env},
        )
        self.next_id = 0
        self.events: list[dict[str, Any]] = []
        self.replies: dict[int, dict[str, Any]] = {}
        self.ops: dict[int, str] = {}
        self.order: list[int] = []

    def send(self, op: str, **params: Any) -> int:
        self.next_id += 1
        self.ops[self.next_id] = op
        self.write({"id": self.next_id, "op": op, **params})
        return self.next_id

    def write(self, message: Any) -> None:
        assert self.proc.stdin is not None
        line = message if isinstance(message, bytes) else json.dumps(message).encode() + b"\n"
        self.proc.stdin.write(line)
        self.proc.stdin.flush()

    def reply(self, rid: int) -> dict[str, Any]:
        while rid not in self.replies:
            self._read()
        return self.replies[rid]

    def __call__(self, op: str, **params: Any) -> dict[str, Any]:
        return self.reply(self.send(op, **params))

    def _read(self) -> dict[str, Any]:
        assert self.proc.stdout is not None
        line = self.proc.stdout.readline()
        assert line, self.proc.stderr.read().decode() if self.proc.stderr else "engine exited"
        message = json.loads(line)
        if "event" in message:
            check_event(message)
            self.events.append(message)
        elif message["id"] is None:
            schema("ErrorReply").validate(message)
            self.replies[0] = message
        else:
            check_reply(self.ops[message["id"]], message)
            self.replies[message["id"]] = message
            self.order.append(message["id"])
        return message

    def close(self) -> int:
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait(10)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None:
                stream.close()
        return self.proc.returncode


@pytest.fixture
def served(tmp_path):
    items = tmp_path / "items.json"
    write_items(items, {})
    started: list[Served] = []

    def start(config: Path | None = None) -> Served:
        server = Served(config or make_config(tmp_path), tmp_path / "state.db", {ITEMS_ENV: str(items)})
        started.append(server)
        return server

    setattr(start, "items", items)
    yield start
    for server in started:
        server.close()


def test_serve_speaks_the_contract(served, tmp_path):
    engine = served()

    hello = engine("hello", client={"name": "Youpdated", "version": "1.0.0", "platform": "macos"})
    assert hello["contract"] == 1 and hello["ops"] == list(api.OPS)
    assert engine("status")["counts"] == {"targets": 1, "unread": 0, "problems": 0}
    engine("check")
    write_items(served.items, {"alpha": [item("1.1"), item("1.2")]})
    checked = engine("check")
    assert checked["new"] == 2
    assert [e["done"] for e in engine.events] == [0, 1, 0, 1]
    assert engine.events[-1]["target"] == {"source": "fake", "key": "alpha", "display": "alpha"}
    assert engine("inbox.mark", read=True, all=True)["changed"] == 2
    assert engine("targets.list")["targets"][0]["key"] == "alpha"
    assert engine("snapshot.write", path=str(tmp_path / "snapshot.json"))["items"] == 0
    assert engine("shutdown") == {"id": engine.next_id, "ok": True}
    assert engine.proc.wait(10) == 0


def test_serve_answers_while_a_check_runs(served):
    write_items(served.items, {"alpha": {"sleep": 1.5, "items": [item("1.1")]}})
    engine = served()

    check = engine.send("check")
    busy = engine.send("check")
    listed = engine.send("inbox.list")

    assert engine.reply(busy)["error"]["code"] == "busy"
    assert engine.reply(listed)["ok"]
    assert engine.reply(check)["ok"]
    assert engine.order.index(listed) < engine.order.index(check)


def test_serve_answers_while_a_notify_test_runs(served):
    engine = served()

    slow = engine.send("notify.test", command={"run": f'"{sys.executable}" -c "import time; time.sleep(1.5)"'})
    status = engine.send("status")

    assert engine.reply(status)["ok"]
    assert engine.reply(slow)["ok"]
    assert engine.order.index(status) < engine.order.index(slow)


def test_serve_survives_bad_lines_and_stops_when_stdin_closes(served):
    engine = served()
    engine.write(b"not json\n")
    engine._read()
    assert engine.replies[0]["error"]["code"] == "bad_request"
    engine.write({"op": "hello"})  # no id
    engine.replies.pop(0)
    engine._read()
    assert engine.replies[0]["error"]["code"] == "bad_request"
    assert engine("inbox.purge")["error"]["code"] == "unknown_op"

    assert engine.proc.stdin is not None
    engine.proc.stdin.close()
    assert engine.proc.wait(10) == 0


@encryption
def test_serve_unlocks_once(served, tmp_path):
    config = make_config(tmp_path)
    crypto.write_private(config, crypto.encrypt(config.read_bytes(), "pw"))
    engine = served(config)

    assert engine("status")["locked"]
    assert engine("check")["error"]["code"] == "locked"
    assert engine("unlock", passphrase="pw")["ok"]
    assert engine("check")["ok"]
    assert engine("status")["counts"] is not None


def test_one_op_from_the_command_line(tmp_path, fake, capsys):
    files = ["--config", str(make_config(tmp_path)), "--state", str(tmp_path / "state.db")]

    params = '{"settings": {"check_interval_hours": 3}}'
    assert main(["api", "settings.set", *files, "--json", "--params", params]) == 0
    reply = json.loads(capsys.readouterr().out)
    check_reply("settings.set", reply)
    assert reply["settings"]["check_interval_hours"] == 3

    assert main(["api", "inbox.list", *files, "--params", '{"limit": 0}']) == 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "bad_request"


# privacy


@pytest.fixture
def listening():
    """A proxy URL something accepts connections at"""
    import socket

    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(4)
        yield f"socks5://127.0.0.1:{server.getsockname()[1]}"


@pytest.fixture
def unreachable():
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    return f"socks5://127.0.0.1:{port}"


def test_privacy_get_fills_in_defaults(engine):
    privacy = engine("privacy.get")["privacy"]
    assert privacy == {
        "proxy": None, "fast_mode": False, "user_agent": "rotate",
        "jitter": [0.0, 0.0], "concurrency": 4, "timeout": 20.0,
    }


def test_privacy_set_saves_a_reachable_proxy_and_keeps_the_rest(engine, tmp_path, listening):
    config = tmp_path / "config.yaml"
    before = config.read_text(encoding="utf-8")
    reply = engine("privacy.set", proxy=listening, fast_mode=True)
    assert reply["privacy"]["proxy"] == listening and reply["privacy"]["fast_mode"] is True
    assert engine("privacy.get")["privacy"] == reply["privacy"]
    after = config.read_text(encoding="utf-8")
    assert after == before.replace(
        "    jitter: [0, 0]\n", f"    jitter: [0, 0]\n    proxy: {listening}\n    fast_mode: true\n"
    )


def test_privacy_shows_what_fast_mode_uses(engine, tmp_path):
    privacy = engine("privacy.set", fast_mode=True)["privacy"]
    assert privacy["jitter"] == [0.0, 0.04] and privacy["concurrency"] == 64
    privacy = engine("privacy.set", fast_mode=False)["privacy"]
    assert privacy["jitter"] == [0.0, 0.0] and privacy["concurrency"] == 4


def test_privacy_shows_what_slow_mode_uses(engine, tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("    jitter: [0, 0]\n", "    jitter: [0, 0]\n    slow_mode: true\n"),
        encoding="utf-8",
    )
    privacy = engine("privacy.get")["privacy"]
    assert (privacy["jitter"], privacy["concurrency"], privacy["timeout"]) == ([3.0, 10.0], 1, 60.0)


def test_turning_on_fast_mode_turns_off_slow_mode(engine, tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(
        config.read_text(encoding="utf-8").replace("    jitter: [0, 0]\n", "    jitter: [0, 0]\n    slow_mode: true\n"),
        encoding="utf-8",
    )
    privacy = engine("privacy.set", fast_mode=True)["privacy"]
    assert privacy["fast_mode"] is True and privacy["concurrency"] == 64
    text = config.read_text(encoding="utf-8")
    assert "    fast_mode: true\n" in text and "# slow_mode: true" in text


def test_privacy_set_refuses_a_proxy_nothing_answers_at(engine, tmp_path, unreachable):
    config = tmp_path / "config.yaml"
    before = config.read_text(encoding="utf-8")
    reply = engine("privacy.set", proxy=unreachable)
    assert not reply["ok"] and reply["error"]["code"] == "proxy_unreachable"
    assert config.read_text(encoding="utf-8") == before


def test_privacy_set_off_comments_out(engine, tmp_path, listening):
    engine("privacy.set", proxy=listening, fast_mode=True)
    reply = engine("privacy.set", proxy=None, fast_mode=False)
    assert reply["privacy"]["proxy"] is None and reply["privacy"]["fast_mode"] is False
    text = (tmp_path / "config.yaml").read_text(encoding="utf-8")
    assert f"# proxy: {listening}" in text and "# fast_mode: true" in text


@pytest.mark.parametrize(
    "params, message",
    [
        ({}, "give `proxy`, `fast_mode`, or `confirm_user_agent`"),
        ({"proxy": "127.0.0.1:9050"}, "must be a URL"),
        ({"fast_mode": "yes"}, "`fast_mode` must be true or false"),
        ({"jitter": [0, 1]}, "unknown param(s): jitter"),
    ],
)
def test_privacy_set_rejects_bad_params(engine, params, message):
    reply = engine("privacy.set", **params)
    assert reply["error"]["code"] == "bad_request" and message in reply["error"]["message"]


@encryption
def test_privacy_set_keeps_an_encrypted_config_encrypted(tmp_path, fake, listening):
    config = make_config(tmp_path)
    crypto.write_private(config, crypto.encrypt(config.read_bytes(), "pass"))
    engine = Engine(config, tmp_path / "state.db")
    engine("unlock", passphrase="pass")
    engine("privacy.set", proxy=listening)
    assert crypto.is_encrypted_file(config)
    assert listening in crypto.decrypt(config.read_bytes(), "pass").decode("utf-8")


# `user_agent: youpdated` on an encrypted, proxied setup


def locked_config(tmp_path: Path, body: str) -> Path:
    config = make_config(tmp_path, body)
    crypto.write_private(config, crypto.encrypt(config.read_bytes(), "pass"))
    return config


def unlocked(config: Path, tmp_path: Path) -> Engine:
    engine = Engine(config, tmp_path / "state.db")
    engine("unlock", passphrase="pass")
    return engine


def confirmed_in(history: Path) -> bool:
    with State(history, passphrase="pass") as state:
        return state.cache_get(*NAMED_UA_CONFIRMED) is not None


@encryption
def test_nothing_is_sent_as_youpdated_until_confirmed(tmp_path, fake, listening):
    history = tmp_path / "state.db"
    engine = unlocked(
        locked_config(tmp_path, f"  user_agent: youpdated\n  proxy: {listening}\n"), tmp_path
    )
    write_items(fake, {"alpha": [item("1.1")]})

    assert engine("status")["named_user_agent"] == "unconfirmed"
    for op, params in (
        ("check", {}),
        ("targets.preview", {"value": "alpha", "source": "fake"}),
        ("filters.preview", {"source": "fake", "key": "alpha"}),
        ("digest.send", {}),
    ):
        reply = engine(op, **params)
        assert reply["error"]["code"] == "user_agent_unconfirmed", op
        assert "Nothing was sent" in reply["error"]["message"]
    # refusing doesn't make a history
    assert not history.exists()

    assert engine("privacy.set", confirm_user_agent=True)["ok"]
    assert engine("status")["named_user_agent"] == "confirmed"
    assert crypto.is_encrypted_file(history) and confirmed_in(history)
    assert engine("check")["ok"]


@encryption
def test_a_confirmation_from_the_cli_counts(tmp_path, fake, listening):
    history = tmp_path / "state.db"
    with State(history, passphrase="pass") as state:
        state.cache_set(*NAMED_UA_CONFIRMED, "2026-11-12T00:00:00+00:00")
    engine = unlocked(
        locked_config(tmp_path, f"  user_agent: youpdated\n  proxy: {listening}\n"), tmp_path
    )
    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("status")["named_user_agent"] == "confirmed"
    assert engine("check")["ok"]


@encryption
def test_adding_a_proxy_to_a_named_setup_asks_first(tmp_path, fake, listening):
    config = locked_config(tmp_path, "  user_agent: youpdated\n")
    history = tmp_path / "state.db"
    engine = unlocked(config, tmp_path)
    before = config.read_bytes()
    assert engine("status")["named_user_agent"] is None

    reply = engine("privacy.set", proxy=listening)
    assert reply["error"]["code"] == "user_agent_unconfirmed"
    assert "Nothing was saved" in reply["error"]["message"]
    assert config.read_bytes() == before

    assert engine("privacy.set", proxy=listening, confirm_user_agent=True)["privacy"]["proxy"] == listening
    assert confirmed_in(history)
    # confirmed once
    assert engine("privacy.set", proxy=None)["ok"]
    assert engine("privacy.set", proxy=listening)["ok"]


@encryption
def test_an_unreachable_proxy_records_no_confirmation(tmp_path, fake, unreachable):
    engine = unlocked(locked_config(tmp_path, "  user_agent: youpdated\n"), tmp_path)
    reply = engine("privacy.set", proxy=unreachable, confirm_user_agent=True)
    assert reply["error"]["code"] == "proxy_unreachable"
    assert not (tmp_path / "state.db").exists()


def test_the_named_agent_without_encryption_needs_no_confirmation(tmp_path, fake, listening):
    engine = Engine(
        make_config(tmp_path, f"  user_agent: youpdated\n  proxy: {listening}\n"),
        tmp_path / "state.db",
    )
    write_items(fake, {"alpha": [item("1.1")]})
    assert engine("status")["named_user_agent"] is None
    assert engine("check")["ok"]


# notify endpoints


def test_notify_get_reads_the_config(tmp_path, fake):
    config = make_config(
        tmp_path,
        _hooks(
            "  webhooks:\n"
            "    - https://ntfy.sh/topic\n"
            "    - {url: https://example.com/h, priority: high, digest: false, show_installed: false,"
            " headers: {X-Token: t}}\n"
            "    - {url: https://example.com/j, format: json}\n"
            "  command: notify-send \"{label}\"  # mine\n"
            "  timeout: 5\n"
        ),
    )
    notify = Engine(config, tmp_path / "state.db")("notify.get")["notify"]
    assert notify == {
        "webhooks": [
            {
                "url": "https://ntfy.sh/topic", "format": None, "sends_as": "ntfy",
                "headers": [], "priority": "normal", "digest": True, "show_installed": True,
            },
            {
                "url": "https://example.com/h", "format": None, "sends_as": "json",
                "headers": [{"name": "X-Token", "value": "t"}],
                "priority": "high", "digest": False, "show_installed": False,
            },
            # named, so not Automatic
            {
                "url": "https://example.com/j", "format": "json", "sends_as": "json",
                "headers": [], "priority": "normal", "digest": True, "show_installed": True,
            },
        ],
        "command": {"run": 'notify-send "{label}"', "priority": "normal", "digest": True},
        "timeout": 5.0,
    }


def test_notify_set_writes_show_installed_only_when_off(tmp_path, fake):
    config = make_config(tmp_path)
    engine = Engine(config, tmp_path / "state.db")
    reply = engine(
        "notify.set",
        webhooks=[
            {"url": "https://ntfy.sh/topic", "show_installed": True},
            {"url": "https://example.com/h", "show_installed": False},
        ],
    )
    assert [h["show_installed"] for h in reply["notify"]["webhooks"]] == [True, False]
    text = config.read_text(encoding="utf-8")
    assert "      - https://ntfy.sh/topic\n" in text
    assert "      - url: https://example.com/h\n        show_installed: false\n" in text


def test_notify_get_joins_a_list_command(tmp_path, fake):
    config = make_config(tmp_path, _hooks('  command:\n    run: [say, "two words"]\n    priority: low\n'))
    command = Engine(config, tmp_path / "state.db")("notify.get")["notify"]["command"]
    expected = 'say "two words"' if os.name == "nt" else "say 'two words'"
    assert command == {"run": expected, "priority": "low", "digest": True}


def test_notify_set_writes_only_what_it_is_given(tmp_path, fake):
    config = make_config(tmp_path, _hooks("  command: echo hi  # keep\n"))
    engine = Engine(config, tmp_path / "state.db")
    reply = engine(
        "notify.set",
        webhooks=[
            {"url": "https://ntfy.sh/topic", "format": None},
            {"url": "https://example.com/h", "format": "slack", "priority": "high", "headers": []},
        ],
    )
    assert [h["format"] for h in reply["notify"]["webhooks"]] == [None, "slack"]
    assert [h["sends_as"] for h in reply["notify"]["webhooks"]] == ["ntfy", "slack"]
    assert reply["notify"]["command"]["run"] == "echo hi"
    text = config.read_text(encoding="utf-8")
    assert "  command: echo hi  # keep\n" in text
    assert (
        "    webhooks:\n"
        "      - https://ntfy.sh/topic\n"
        "      - url: https://example.com/h\n"
        "        format: slack\n"
        "        priority: high\n"
    ) in text
    assert engine("notify.get")["notify"] == reply["notify"]


def test_notify_set_keeps_a_chosen_format_that_matches_the_guess(tmp_path, fake):
    config = make_config(tmp_path, _hooks("  command: echo hi\n"))
    engine = Engine(config, tmp_path / "state.db")
    hook = engine("notify.set", webhooks=[{"url": "https://example.com/h", "format": "json"}])["notify"]["webhooks"][0]
    assert (hook["format"], hook["sends_as"]) == ("json", "json")
    assert "      - url: https://example.com/h\n        format: json\n" in config.read_text(encoding="utf-8")

    moved = engine("notify.set", webhooks=[{"url": "https://ntfy.sh/topic", "format": "json"}])
    assert moved["notify"]["webhooks"][0]["sends_as"] == "json"


def test_notify_set_removes(tmp_path, fake):
    config = make_config(tmp_path, _hooks("  webhooks: [https://ntfy.sh/topic]\n  command: echo hi\n"))
    engine = Engine(config, tmp_path / "state.db")
    reply = engine("notify.set", webhooks=[], command=None)
    assert reply["notify"] == {"webhooks": [], "command": None, "timeout": 30.0}
    assert "notify" not in config.read_text(encoding="utf-8")


def test_notify_set_saves_a_command_as_typed(engine, tmp_path):
    reply = engine("notify.set", command={"run": ' say "{title}" ', "digest": False})
    assert reply["notify"]["command"] == {"run": 'say "{title}"', "priority": "normal", "digest": False}
    assert load_config(tmp_path / "config.yaml").notify.commands[0].argv == ["say", "{title}"]


@pytest.mark.parametrize(
    "params, message",
    [
        ({}, "give `webhooks` or `command`"),
        ({"webhooks": [{"url": "ntfy.sh/topic"}]}, "needs an http(s) `url`"),
        ({"webhooks": [{"url": "https://ntfy.sh/"}]}, "ntfy URL needs a topic"),
        ({"webhooks": [{"url": "https://a.example", "format": "teams"}]}, "format must be one of"),
        ({"webhooks": [{"url": "https://a.example", "headers": [{"name": "X", "value": "a\nb"}]}]}, "line break"),
        ({"webhooks": [{"url": "https://a.example", "headers": {"X": "a"}}]}, "list of objects with `name`"),
        (
            {"webhooks": [{"url": "https://a.example", "headers": [{"name": "X", "value": "1"}, {"name": "x", "value": "2"}]}]},
            "given twice",
        ),
        ({"webhooks": [{"url": "https://a.example", "secret": "x"}]}, "unknown"),
        ({"webhooks": "https://a.example"}, "a list of objects"),
        ({"command": {"run": ""}}, "must be a command string"),
        ({"command": {"run": ["echo"]}}, "`run` must be a string"),
        ({"command": {"run": "echo", "priority": "urgent"}}, "`priority` must be one of"),
        ({"timeout": 5}, "unknown param(s): timeout"),
    ],
)
def test_notify_set_rejects_bad_params(engine, tmp_path, params, message):
    before = (tmp_path / "config.yaml").read_text(encoding="utf-8")
    reply = engine("notify.set", **params)
    assert reply["error"]["code"] == "bad_request" and message in reply["error"]["message"]
    assert (tmp_path / "config.yaml").read_text(encoding="utf-8") == before


@respx.mock
def test_notify_test_posts_a_sample_whatever_the_rules(engine):
    hook = respx.post("https://example.com/hook").mock(return_value=httpx.Response(204))
    reply = engine("notify.test", webhook={"url": "https://example.com/hook", "priority": "high"})
    assert reply["ok"]
    sent = json.loads(hook.calls.last.request.content)
    assert [u["title"] for u in sent["updates"]] == ["Test notification from Youpdated"]


@respx.mock
def test_notify_test_reports_a_failed_webhook(engine):
    respx.post("https://example.com/hook").mock(return_value=httpx.Response(404))
    reply = engine("notify.test", webhook={"url": "https://example.com/hook"})
    assert reply["error"]["code"] == "notify_failed"
    # redacted, as a URL may hold a token
    assert reply["error"]["message"] == "https://example.com/…: HTTP 404"


def test_notify_test_runs_a_command(engine, tmp_path):
    argv, out = _recorder(tmp_path)
    run = " ".join(f'"{part}"' for part in argv)
    assert engine("notify.test", command={"run": run})["ok"]
    assert out.read_text().splitlines() == ['"test"']


def test_notify_test_reports_a_failed_command(engine, tmp_path):
    reply = engine("notify.test", command={"run": f'"{sys.executable}" -c "raise SystemExit(3)"'})
    assert reply["error"]["code"] == "notify_failed" and "exit 3" in reply["error"]["message"]


@pytest.mark.parametrize(
    "params",
    [{}, {"webhook": {"url": "https://a.example"}, "command": {"run": "echo"}}],
    ids=["neither", "both"],
)
def test_notify_test_takes_one_endpoint(engine, params):
    reply = engine("notify.test", **params)
    assert reply["error"]["code"] == "bad_request" and "one of" in reply["error"]["message"]


# no connection

NO_DNS = httpx.ConnectError("[Errno 8] nodename nor servname provided, or not known")


def real_config(tmp_path: Path, sources: str, settings: str = "") -> Path:
    config = tmp_path / "config.yaml"
    config.write_text(
        f"about:\n  version: 1\nsettings:\n  privacy:\n    jitter: [0, 0]\n{settings}sources:\n{sources}",
        encoding="utf-8",
    )
    return config


@pytest.fixture
def online(monkeypatch):
    """No waiting between retries"""
    made = api.Client

    def client(*args, **kwargs):
        built = made(*args, **kwargs)
        built.retry_backoff = 0
        return built

    monkeypatch.setattr(api, "Client", client)
    with respx.mock(assert_all_called=False) as router:
        yield router


def npm(name: str, version: str = "1.0.0") -> httpx.Response:
    return httpx.Response(200, json={
        "name": name,
        "dist-tags": {"latest": version},
        "time": {version: "2026-10-01T12:00:00.000Z"},
        "versions": {version: {"version": version}},
    })


def _digest(tmp_path, fake, hooks: str) -> Engine:
    """An engine holding beta 2.1 for the digest"""
    engine = Engine(make_config(tmp_path, _hooks(hooks), entries=("beta",)), tmp_path / "state.db")
    engine("check")
    engine("settings.set", settings={"digest_time": "18:00"})
    write_items(fake, {"beta": [item("2.1")]})
    assert engine("check")["held"] == 1
    return engine


def test_a_digest_that_reaches_no_webhook_is_still_held(tmp_path, fake, online, monkeypatch):
    ran = []
    monkeypatch.setattr(api.notify, "run_command", lambda argv, *_: ran.append(argv))
    engine = _digest(tmp_path, fake, "  webhooks: [https://example.com/a]\n  command: [tell, '{title}']\n")
    hook = online.post("https://example.com/a").mock(side_effect=NO_DNS)
    before = engine("problems.list")

    for _ in range(2):
        offline = engine("digest.send", wait=True)
        assert offline["unreachable"] is True
        assert offline["items"] == offline["alerts"] == []
        assert len(offline["notify_failures"]) == 1
    assert ran == []
    assert engine("problems.list") == before

    hook.mock(return_value=httpx.Response(204))
    sent = engine("digest.send", wait=True)
    assert sent["unreachable"] is False
    assert [i["target"] for i in sent["items"]] == ["beta"]
    assert len(sent["alerts"]) == len(ran) == 1
    assert engine("digest.send", wait=True)["items"] == []


@pytest.mark.parametrize("other", [httpx.Response(204), httpx.Response(500), httpx.ReadTimeout("slow")])
def test_a_digest_one_webhook_may_have_got_counts_as_sent(tmp_path, fake, online, other):
    engine = _digest(tmp_path, fake, "  webhooks: [https://example.com/a, https://example.org/b]\n")
    online.post("https://example.com/a").mock(side_effect=NO_DNS)
    online.post("https://example.org/b").mock(side_effect=[other] * 3)
    sent = engine("digest.send", wait=True)
    assert sent["unreachable"] is False
    assert len(sent["items"]) == len(sent["alerts"]) == 1
    assert engine("digest.send", wait=True)["items"] == []


def test_a_digest_goes_out_without_wait_or_webhooks(tmp_path, fake, online):
    engine = _digest(tmp_path, fake, "  webhooks: [https://example.com/a]\n")
    online.post("https://example.com/a").mock(side_effect=NO_DNS)
    sent = engine("digest.send")
    assert sent["unreachable"] is False
    assert len(sent["items"]) == len(sent["notify_failures"]) == 1

    write_items(fake, {"beta": [item("2.1"), item("2.2")]})
    engine("notify.set", webhooks=[])
    assert engine("check")["held"] == 1
    sent = engine("digest.send", wait=True)
    assert sent["unreachable"] is False
    assert len(sent["items"]) == len(sent["alerts"]) == 1


def test_a_preview_without_retry_asks_once(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  npm: [react]\n"), tmp_path / "state.db")
    route = online.get(url__regex=r".*/vue").mock(side_effect=NO_DNS)
    assert engine("targets.preview", value="vue", source="npm", retry=False)["unreachable"] is True
    assert route.call_count == 1
    assert engine("targets.preview", value="vue", source="npm")["unreachable"] is True
    assert route.call_count == 4
    route.mock(side_effect=[httpx.Response(503), npm("vue")])
    assert engine("targets.preview", value="vue", source="npm", retry=False)["newest"]["version"] == "1.0.0"


def test_a_check_that_reaches_nothing_isnt_recorded(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  npm: [react, vue]\n"), tmp_path / "state.db")
    react = online.get(url__regex=r".*/react").mock(return_value=npm("react"))
    online.get(url__regex=r".*/vue").mock(return_value=httpx.Response(404))
    first = engine("check")
    assert first["unreachable"] is False
    assert len(first["errors"]) == 1
    before = engine("status")["last_run"], engine("problems.list")
    assert before[0] is not None

    online.get(url__regex=r".*/vue").mock(side_effect=NO_DNS)
    react.mock(side_effect=NO_DNS)
    with State(tmp_path / "state.db") as state:
        state.set_last_run(by="cli")
        ran = state.last_run()
    offline = engine("check")
    assert offline["unreachable"] is True
    assert {e["key"] for e in offline["errors"]} == {"react", "vue"}
    with State(tmp_path / "state.db") as state:
        assert state.last_run() == ran
    assert engine("status")["last_run_by"] == "cli"
    assert engine("problems.list") == before[1]


def test_one_answer_makes_it_an_ordinary_check(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  npm: [react]\n  pypi: [httpx]\n"), tmp_path / "state.db")
    online.get(url__regex=r".*pypi.*").mock(side_effect=NO_DNS)
    # including error statuses
    online.get(url__regex=r".*/react").mock(return_value=httpx.Response(404))
    reply = engine("check")
    assert reply["unreachable"] is False
    assert len(reply["errors"]) == 2
    assert engine("status")["last_run"] is not None


def test_a_server_that_hangs_isnt_a_missing_connection(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  npm: [react]\n"), tmp_path / "state.db")
    online.get(url__regex=r".*/react").mock(side_effect=httpx.ReadTimeout("timed out"))
    assert engine("check")["unreachable"] is False


@pytest.mark.parametrize("error", [httpx.ReadTimeout("timed out"), httpx.RemoteProtocolError("closed")])
def test_a_server_that_hangs_is_still_a_connection_when_others_fail(tmp_path, online, error):
    engine = Engine(real_config(tmp_path, "  npm: [react]\n  pypi: [httpx]\n"), tmp_path / "state.db")
    online.get(url__regex=r".*pypi.*").mock(side_effect=NO_DNS)
    online.get(url__regex=r".*/react").mock(side_effect=error)
    reply = engine("check")
    assert reply["unreachable"] is False
    assert len(reply["errors"]) == 2
    assert engine("status")["last_run"] is not None


def test_a_check_with_the_proxy_down_says_so(tmp_path, fake, unreachable):
    config = make_config(tmp_path)
    text = config.read_text(encoding="utf-8")
    config.write_text(text.replace("    jitter", f"    proxy: {unreachable}\n    jitter"), encoding="utf-8")
    reply = Engine(config, tmp_path / "state.db")("check")
    assert reply["error"]["code"] == "proxy_unreachable"


def test_preview_tells_no_connection_from_nothing_there(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  {}\n"), tmp_path / "state.db")
    online.get(url__regex=r".*/wget.*").mock(side_effect=NO_DNS)
    offline = engine("targets.preview", value="wget", source="npm")
    assert offline["unreachable"] is True
    assert offline["fetch_error"]
    online.get(url__regex=r".*/wget.*").mock(return_value=httpx.Response(404))
    assert engine("targets.preview", value="wget", source="npm")["unreachable"] is False

    video = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    online.get(url__regex=r".*youtube.*").mock(side_effect=NO_DNS)
    assert engine("targets.preview", value=video)["error"]["code"] == "unreachable"
    held = engine("pending.add", value=video)["items"]
    assert [(i["source"], i["value"]) for i in held] == [(None, video)]


def test_pending_additions_are_added_once_connected(tmp_path, online):
    config = real_config(tmp_path, "  npm: [vue]\n")
    engine = Engine(config, tmp_path / "state.db")
    written = config.read_text(encoding="utf-8")
    engine("pending.add", value="react", source="npm", priority="high", installed="0.9.0")
    items = engine("pending.add", value="left-pad", source="npm")["items"]
    assert [i["display"] for i in items] == ["react", "left-pad"]
    # nothing was sent, or written to the config
    assert not online.calls
    assert config.read_text(encoding="utf-8") == written

    online.get(url__regex=r".*/react").mock(side_effect=NO_DNS)
    waiting = engine("pending.resolve", item=items[0]["id"])
    assert waiting["unreachable"] is True
    assert waiting["items"] == items

    online.get(url__regex=r".*/react").mock(return_value=npm("react"))
    online.get(url__regex=r".*/left-pad").mock(return_value=httpx.Response(404))
    added = engine("pending.resolve", item=items[0]["id"])
    assert [t["key"] for t in added["targets"]] == ["react"]
    assert [i["display"] for i in added["items"]] == ["left-pad"]
    listed = {t["key"]: t for t in engine("targets.list")["targets"]}
    assert listed["react"]["priority"] == "high"
    assert listed["react"]["installed"] == "0.9.0"

    missing = engine("pending.resolve", item=items[1]["id"])
    assert missing["targets"] == [] and missing["unreachable"] is False
    assert missing["items"][0]["error"]
    assert "left-pad" not in config.read_text(encoding="utf-8")
    assert engine("pending.add", value="left-pad", source="npm")["items"][0]["error"] is None


def test_a_pending_addition_watched_since_is_dropped(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  npm: [react]\n"), tmp_path / "state.db")
    online.get(url__regex=r".*/react").mock(return_value=npm("react"))
    item = engine("pending.add", value="react", source="npm")["items"][0]
    reply = engine("pending.resolve", item=item["id"])
    assert reply["targets"] == [] and reply["items"] == []


def test_pending_additions_can_be_canceled(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  {}\n"), tmp_path / "state.db")
    for name in ("a1", "b1", "c1"):
        items = engine("pending.add", value=name, source="npm")["items"]
    left = engine("pending.remove", ids=[items[1]["id"]])["items"]
    assert [i["display"] for i in left] == ["a1", "c1"]
    assert engine("pending.resolve", item=items[1]["id"])["error"]["code"] == "not_found"
    assert engine("pending.remove")["items"] == []
    assert engine("pending.list")["items"] == []


def test_pending_add_refuses_what_preview_would(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  {}\n"), tmp_path / "state.db")
    assert engine("pending.add", value="express")["error"]["code"] == "ambiguous"
    assert engine("pending.add", value=" ")["error"]["code"] == "bad_request"
    assert engine("pending.add", value="x", source="nope")["error"]["code"] == "bad_request"
    assert engine("pending.add", value="x", source="npm", priority="max")["error"]["code"] == "bad_request"


@encryption
def test_pending_additions_are_encrypted_with_the_history(tmp_path, online):
    config = real_config(tmp_path, "  npm: [vue]\n")
    crypto.write_private(config, crypto.encrypt(config.read_bytes(), "hunter2"))
    engine = Engine(config, tmp_path / "state.db")
    assert engine("pending.list")["error"]["code"] == "locked"
    engine("unlock", passphrase="hunter2")
    assert engine("pending.add", value="secret-package", source="npm")["items"]
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"secret-package" not in path.read_bytes()


APP_RELEASE = "https://api.github.com/repos/Void1-1/youpdated/releases/tags/app-macos-v0.12.0"
DMG_SHA = "5f0c8e2b9a4d7c1e3f6a8b0d2c4e6f8a1b3d5c7e9f0a2b4c6d8e0f1a3b5c7d9e"


def _release(**fields: Any) -> dict[str, Any]:
    return {
        "tag_name": "app-macos-v0.12.0",
        "name": "Youpdated for Mac 0.12.0",
        "body": "### New\r\n\r\n- Things.\r\n\r\n**SHA-256** of `Youpdated-0.12.0-macOS.dmg`: `" + DMG_SHA.upper() + "`",
        "html_url": "https://github.com/Void1-1/youpdated/releases/tag/app-macos-v0.12.0",
        "published_at": "2026-12-20T17:00:00Z",
        "prerelease": False,
        "assets": [{
            "name": "Youpdated-0.12.0-macOS.dmg",
            "size": 48213504,
            "browser_download_url": "https://github.com/Void1-1/youpdated/releases/download/app-macos-v0.12.0/Youpdated-0.12.0-macOS.dmg",
        }],
        **fields,
    }


def test_app_release_gives_the_notes_in_full_with_checksums(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  git:\n    - repo: Void1-1/youpdated\n"), tmp_path / "state.db")
    route = online.get(APP_RELEASE).mock(return_value=httpx.Response(200, json=_release()))

    release = engine("app.release", tag="app-macos-v0.12.0")["release"]

    assert route.called
    assert release["notes"].startswith("### New\n\n- Things.") and "\r" not in release["notes"]
    assert release["published"] == "2026-12-20T17:00:00Z"
    [asset] = release["assets"]
    assert asset["sha256"] == DMG_SHA and asset["size"] == 48213504


def test_app_release_prefers_githubs_digest(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  git:\n    - repo: Void1-1/youpdated\n"), tmp_path / "state.db")
    digest = "a" * 64
    data = _release()
    data["assets"][0]["digest"] = f"sha256:{digest}"
    online.get(APP_RELEASE).mock(return_value=httpx.Response(200, json=data))

    assert engine("app.release", tag="app-macos-v0.12.0")["release"]["assets"][0]["sha256"] == digest


def test_app_release_asks_only_a_followed_repo_for_app_tags(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  npm: [vue]\n"), tmp_path / "state.db")
    route = online.get(APP_RELEASE)

    assert engine("app.release", tag="app-macos-v0.12.0")["error"]["code"] == "not_found"
    assert engine("app.release", tag="v0.7.0")["error"]["code"] == "bad_request"
    assert engine("app.release", tag="app-macos-v0.12.0/../../x")["error"]["code"] == "bad_request"
    assert not route.called


def test_app_release_without_one(tmp_path, online):
    engine = Engine(real_config(tmp_path, "  git:\n    - repo: Void1-1/youpdated\n"), tmp_path / "state.db")
    online.get(APP_RELEASE).mock(return_value=httpx.Response(404, json={"message": "Not Found"}))

    assert engine("app.release", tag="app-macos-v0.12.0")["error"]["code"] == "not_found"


# several configs


def code_of(reply: dict[str, Any]) -> str:
    assert not reply["ok"], reply
    return reply["error"]["code"]


def test_configs_list_gives_the_files_to_start_each_with(app, fake):
    path = named_config(app, "work", "alpha")
    (app / "configs" / "games.yaml").write_text("about:\n  version: 1\nsources: [x]\n", encoding="utf-8")
    configs.set_default("work")
    reply = Engine()("configs.list")
    rows = {row["name"]: row for row in reply["configs"]}
    assert list(rows) == ["default", "games", "work"]
    assert reply["default"] == "work" and reply["default_error"] is None and rows["work"]["default"]
    assert not rows["default"]["exists"] and rows["games"]["error"]
    engine = Engine(rows["work"]["config_path"], rows["work"]["history_path"])
    assert engine("status")["config_path"] == str(path) and engine.config_name() == "work"


def test_an_engine_keeps_its_config_when_the_default_changes(app, fake):
    named_config(app, "default", "alpha")
    named_config(app, "work", "beta")
    engine = Engine()
    assert engine("configs.set_default", name="work")["default"] == "work"
    status = engine("status")
    assert status["config_path"].endswith("default.yaml") and status["history_path"].endswith("default-state.sqlite3")
    status = Engine()("status")
    assert status["config_path"].endswith("work.yaml") and status["history_path"].endswith("work-state.sqlite3")
    assert code_of(engine("configs.set_default", name="nope")) == "not_found"
    assert code_of(engine("configs.set_default", name="a/b")) == "bad_request"


def test_a_missing_default_is_listed_and_can_be_replaced(app, fake):
    named_config(app, "work", "alpha").unlink()
    named_config(app, "home", "beta")
    (app / "default-config").write_text("work\n", encoding="utf-8")
    engine = Engine()
    assert engine("hello")["ok"]
    assert code_of(engine("status")) == "config_error"
    reply = engine("configs.list")
    assert reply["default"] == "work" and "`work`" in reply["default_error"]
    assert engine("configs.set_default", name="home")["ok"]
    assert engine("status")["config_path"].endswith("home.yaml")


def test_one_op_with_a_missing_default_replies_with_the_error(app, capsys):
    app.mkdir()
    (app / "default-config").write_text("work\n", encoding="utf-8")
    assert main(["api", "targets.list"]) == 1
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "config_error"


@pytest.mark.parametrize("given", [True, False])
def test_an_engine_renames_its_own_config_and_carries_on(app, fake, given):
    named_config(app, "work", "alpha")
    configs.set_default("work")
    engine = Engine(*(configs.named_config_path("work"), configs.named_state_path("work")) if given else ())
    assert engine("check")["ok"]
    assert engine("configs.rename", **{"from": "work", "to": "Office"})["name"] == "office"
    status = engine("status")
    assert status["config_path"].endswith("office.yaml") and status["history_path"].endswith("office-state.sqlite3")
    assert status["last_run"] is not None and engine("check")["ok"]
    assert configs.named() == ["office"] and configs.default_name() == "office"


def test_renaming_refuses_and_waits(app, fake):
    for name in ("default", "work", "home"):
        named_config(app, name, "alpha")
    engine = Engine(lock_timeout=0)
    assert code_of(engine("configs.rename", **{"from": "work", "to": "home"})) == "bad_request"
    assert code_of(engine("configs.rename", **{"from": "default", "to": "main"})) == "bad_request"
    assert code_of(engine("configs.rename", **{"from": "nope", "to": "main"})) == "not_found"
    with State(configs.named_state_path("work")):
        assert code_of(engine("configs.rename", **{"from": "work", "to": "office"})) == "history_busy"
        assert code_of(engine("configs.remove", name="work")) == "history_busy"
    own = Engine(configs.named_config_path("work"), configs.named_state_path("work"))
    with own._checking:
        assert code_of(own("configs.rename", **{"from": "work", "to": "office"})) == "busy"
    assert own("configs.rename", **{"from": "work", "to": "office"})["ok"]


def test_removing_another_config(app, fake):
    for name in ("default", "work"):
        named_config(app, name, "alpha")
    assert code_of(Engine()("configs.remove", name="default")) == "bad_request"
    own = Engine(configs.named_config_path("work"), configs.named_state_path("work"))
    assert code_of(own("configs.remove", name="work")) == "bad_request"
    assert code_of(own("configs.remove", name="default")) == "bad_request"
    assert Engine()("configs.remove", name="work")["removed"] == "work"
    assert configs.named() == []


@encryption
def test_managing_configs_while_locked(app, fake):
    path = named_config(app, "default", "alpha")
    named_config(app, "work", "beta")
    crypto.write_sealed(path, path.read_bytes(), "pw", crypto.ROLE_CONFIG)
    engine = Engine()
    assert engine("status")["locked"]
    assert engine("configs.list")["configs"][0]["encrypted"]
    assert code_of(engine("configs.merge", **{"from": [{"name": "work"}]})) == "locked"
    assert engine("configs.rename", **{"from": "work", "to": "home"})["ok"]
    assert engine("configs.remove", name="home")["ok"]


@encryption
def test_merging_an_encrypted_config(app, fake):
    write_items(fake, {"beta": [{"uid": "1.0"}]})
    named_config(app, "default", "alpha")
    path = named_config(app, "games", "beta")
    source = Engine(path, configs.named_state_path("games"))
    assert source("check")["ok"] and source("encryption.enable", passphrase="pw")["ok"]
    key = source("key.get")["key"]
    engine = Engine()

    def merge(entry: dict[str, Any], **params: Any) -> dict[str, Any]:
        return engine("configs.merge", **{"from": [{"name": "games", **entry}]}, **params)

    assert code_of(merge({})) == "config_locked"
    assert code_of(merge({"passphrase": "no"})) == "wrong_passphrase"
    assert code_of(merge({"passphrase": "pw", "key": key})) == "bad_request"
    assert code_of(merge({"passphrase": "pw"})) == "plaintext_unconfirmed"
    [found] = merge({"key": key}, test=True)["merged"]
    assert found["plaintext"] and found["added"] == [{"source": "fake", "entry": "beta"}] and not found["deleted"]
    assert [t["key"] for t in engine("targets.list")["targets"]] == ["alpha"]
    assert source("encryption.change", passphrase="pw", new_passphrase="new")["ok"]
    assert code_of(merge({"key": key})) == "config_locked"

    [done] = merge({"passphrase": "new"}, allow_plaintext=True, delete=True)["merged"]
    assert done["deleted"] and done["delete_error"] is None
    assert [t["key"] for t in engine("targets.list")["targets"]] == ["alpha", "beta"]
    assert not path.exists()
    reply = engine("check")
    assert reply["ok"] and reply["alerts"] == []


def test_merge_refuses(app, fake):
    named_config(app, "default", "alpha")
    named_config(app, "work", "beta")
    engine = Engine()
    for given in ([], [{"name": "default"}], [{"name": "work"}, {"name": "Work"}], [{"name": "work", "x": 1}], [{}]):
        assert code_of(engine("configs.merge", **{"from": given})) == "bad_request"
    assert code_of(engine("configs.merge", **{"from": [{"name": "nope"}]})) == "not_found"
    own = Engine(configs.named_config_path("work"), configs.named_state_path("work"))
    assert code_of(own("configs.merge", **{"from": [{"name": "default"}], "delete": True})) == "bad_request"
    with own._checking:
        assert code_of(own("configs.merge", **{"from": [{"name": "default"}]})) == "busy"
