"""Exercise the timer arguments, actual worker CLI and both service hooks with private fixtures."""

import itertools
import json
import multiprocessing
import os
import sys
import time

import httpx
import pytest
from test_archive import includes, media_http, post
from test_unbookmark import migration as migration
from test_unbookmark import storage as storage
from test_worker import make_worker, scheduled_cli

from x_bookmark_migrator import cli, worker_alerts
from x_bookmark_migrator.core import Store
from x_bookmark_migrator.drive import digest, encode
from x_bookmark_migrator.inventory import Inventory
from x_bookmark_migrator.worker import DEFER, JOURNAL


def test_scheduled_notifications(migration, tmp_path, monkeypatch):
    store, _, drive, source, *_ = migration
    now = [time.time()]
    monkeypatch.setattr(time, "time", lambda: now[0])
    token = store.read("tokens.private.json")
    store.write("tokens.private.json", {**token, "expires_at": now[0] + 7 * 86400})
    worker = make_worker(migration, tmp_path)
    worker.bootstrap(Inventory.load(store))
    # Previously known holds are the enrollment baseline.
    for item in worker.state["items"].values():
        item["state"] = "blocked"
    worker.save()
    scheduled_cli(tmp_path, monkeypatch, store, source, time.time)
    webhook = tmp_path / "webhook"
    monkeypatch.setattr(worker_alerts, "protected_config", lambda p: p.read_bytes())
    webhook.write_text("https://discord.com/api/webhooks/123/SECRET")
    monkeypatch.setattr(worker_alerts, "WEBHOOK", webhook)
    monkeypatch.setattr(worker_alerts, "ALERT_DIR", tmp_path / "alert-state")
    delivered = tmp_path / "discord.jsonl"
    unavailable = tmp_path / "unavailable"
    bad_read = tmp_path / "bad-read"
    bad_read.touch()
    current = ["85123456"]

    def provider(req):
        if req.url.path == "/2/users/me" and bad_read.exists():
            return httpx.Response(503, json={"detail": "PRIVATE"})
        if req.url.path == "/2/users/100/bookmarks":
            return httpx.Response(200, json={"data": [post(current[0])], "includes": includes()})
        if req.url.path.endswith("/folders/10"):
            return httpx.Response(200, json={"data": [{"id": "101"}]})
        return source.handle(req)

    def discord(req):
        assert req.url == "https://discord.com/api/webhooks/123/SECRET?wait=true"
        assert not req.headers.get("authorization") and not req.headers.get("cookie")
        payload = json.loads(req.content)
        assert payload["allowed_mentions"] == {"parse": []}
        assert set(payload) == {"allowed_mentions", "content"}
        if unavailable.exists():
            return httpx.Response(503)
        with delivered.open("a") as stream:
            stream.write(json.dumps(payload["content"]) + "\n")
        return httpx.Response(200, json={"id": "1"})

    client = httpx.Client

    handlers = itertools.cycle((provider, drive.handle, media_http))
    monkeypatch.setattr(
        httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(next(handlers)), **kw)
    )

    def child(phase, invocation, result):
        if phase == "worker":
            sys.exit(cli.main())
        sys.argv = ["worker-alerts", phase, str(store.root), str(tmp_path / "config.json")]
        os.environ.update(INVOCATION_ID=invocation, SERVICE_RESULT=result)
        monkeypatch.setattr(
            httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(discord), **kw)
        )
        worker_alerts.main()

    ticks = itertools.count()

    def process(phase, invocation, result=""):
        child_process = multiprocessing.get_context("fork").Process(
            target=child, args=(phase, invocation, result)
        )
        child_process.start()
        child_process.join(20)
        assert not child_process.is_alive()
        return child_process.exitcode

    def tick(expected, *, transport_down=False, restart=False):
        invocation = str(next(ticks))
        assert process("before", invocation) == 0
        status = process("worker", invocation) if restart else cli.main()
        assert status == expected
        assert process("after", invocation, "exit-code" if expected else "success") == int(
            transport_down
        )

    def messages():
        return [json.loads(line) for line in delivered.read_text().splitlines()]

    tick(1)
    (first,) = messages()
    assert "Failed step:" in first and "try again" in first
    assert "held at" not in first
    tick(0)
    assert len(messages()) == 1  # Durable provider backoff.
    now[0] = store.read(DEFER)["until"] + 1
    tick(1, restart=True)
    assert len(messages()) == 1  # New process, same failed read after its retry.
    bad_read.unlink()
    now[0] = store.read(DEFER)["until"] + 1
    unavailable.touch()
    tick(0, transport_down=True)
    assert store.read(JOURNAL)["items"][current[0]]["state"] == "blocked"
    assert len(messages()) == 1
    unavailable.unlink()
    tick(0, restart=True)  # The worker is idle, but the unacknowledged notification is pending.
    second = messages()[1]
    assert "1 bookmark held at original category verification. No automatic item retry." in second
    tick(0)
    assert len(messages()) == 2
    current[0] = "86123456"
    now[0] += 86401
    tick(0)
    assert messages() == [first, second, second]  # A different bookmark with the same problem.
    now[0] += 86401
    bad_read.touch()
    tick(1)
    assert messages() == [first, second, second, first]  # Failure recurs after real recovery.
    for private in (
        "85123456",
        "86123456",
        "SECRET",
        "PRIVATE",
        "invented caption",
        source.folder_name,
        str(tmp_path),
        "http",
    ):
        assert private not in delivered.read_text()
    assert all("protected worker report" in body for body in messages())


def test_prestart_failure_with_unavailable_worker_state(tmp_path, monkeypatch):
    alerts = Store(tmp_path / "alerts")
    messages = []
    monkeypatch.setattr(worker_alerts, "deliver", messages.append)
    for invocation in ("first", "second"):
        worker_alerts.tick("after", tmp_path / "missing", None, alerts, invocation, True)
    (first,) = messages
    assert "exact step unconfirmed" in first and "Inspection retries" in first
    assert not (tmp_path / "missing").exists()


def test_first_stop_baselines_existing_holds_and_reconciles_pending(tmp_path, monkeypatch):
    worker = Store(tmp_path / "state")
    alerts = Store(tmp_path / "alerts")
    monkeypatch.setattr(worker_alerts, "load_config", lambda _: {"owner_id": "900"})
    messages = []
    monkeypatch.setattr(worker_alerts, "deliver", messages.append)
    held = {"state": "blocked"}
    items = {str(pid): held for pid in range(40)}
    worker.write(JOURNAL, {"items": items})
    worker.write(worker_alerts.REPORT, {"stop_reason": "http_503"})

    def stop(invocation, failed=False):
        worker_alerts.tick("after", worker.root, None, alerts, invocation, failed)

    # An earlier systemd guard failed before the first pre-start hook ran.
    stop("guard", failed=True)
    (first,) = messages
    assert "held at" not in first and "service unavailable" not in first
    assert "try again" in first
    stop("same-guard", failed=True)
    assert messages == [first]

    items.update({"51": held, "52": held})
    worker.write(JOURNAL, {"items": items})
    with monkeypatch.context() as down:

        def unavailable(_):
            raise OSError

        down.setattr(worker_alerts, "deliver", unavailable)
        with pytest.raises(OSError):
            stop("outage")
    with worker.locked():
        stop("inspection-unavailable")
    assert len(messages) == 2 and "Inspection retries" in messages[-1]
    assert "held at" not in messages[-1]
    del items["51"]
    worker.write(JOURNAL, {"items": items})
    stop("recovered")
    assert len(messages) == 3
    assert "1 bookmark held at inventory or archive verification" in messages[-1]
    stop("idle")
    assert len(messages) == 3


def test_removal_outcomes_and_retry_waits(migration, tmp_path):
    from test_repair import native

    store, _, _, _, *_ = migration
    w = make_worker(migration, tmp_path)
    w.state["items"] = {"1": {"state": "retryable"}, "2": {"state": "queued", "retry_at": 99}}
    w.save()
    native(store, "10", 200, {"data": {"bookmarked": False}})
    native(store, "11", None, None)
    native(store, "12", 403, {})
    base = native(store, "13", 429, {})
    intent = {**store.read(base + ".intent.private.json"), "plan_file": "daily-plan"}
    store.write(base + ".intent.private.json", intent)
    response = store.read(base + ".response.private.json")
    store.write(
        base + ".response.private.json", {**response, "intent_sha256": digest(encode(intent))}
    )
    assert worker_alerts.held_items(store, {"owner_id": "900"}) == {
        "11": "removal",
        "12": "removal",
    }


@pytest.mark.parametrize(
    "url",
    [
        "http://discord.com/api/webhooks/123/secret",
        "https://discord.com.example/api/webhooks/123/secret",
    ],
)
def test_reject_non_discord_webhook_before_send(tmp_path, monkeypatch, url):
    webhook = tmp_path / "webhook"
    monkeypatch.setattr(worker_alerts, "protected_config", lambda p: p.read_bytes())
    webhook.write_text(url)
    monkeypatch.setattr(worker_alerts, "WEBHOOK", webhook)
    with pytest.raises(ValueError, match="destination"):
        worker_alerts.deliver("fixture")
