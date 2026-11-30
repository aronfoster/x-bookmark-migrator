"""systemd hooks for the scheduled worker. The service supplies its own result."""

import argparse
import os
import re
import sys
from collections import Counter
from pathlib import Path

import httpx

from .core import Store
from .worker import JOURNAL, removal_retry_state
from .worker_cli import load_config, protected_config

CHECKPOINT = "alerts.private.json"
REPORT = "worker-report.private.json"
WEBHOOK = Path("/etc/openclaw-x-migrator/alert-webhook")
ALERT_DIR = Path("/var/lib/x-bookmark-migrator-alerts")

# Only these labels, counts and fixed instructions can enter a message.
RUN_STEPS = {
    "owner_reconsent_needed": "account authorization (owner sign-in required)",
    "storage_failed": "archive storage",
    "archive_mismatch": "archive verification",
    "verification_failed": "verification",
    "read_failed": "worker read",
    "http_503": "provider read (service unavailable)",
    "http_429": "provider rate limit",
    "spend_cap": "worker budget check",
    "blocked_raindrop_retryable": "Raindrop access",
    "delete_transport_unknown": "removal confirmation",
}
MESSAGE_STEPS = {
    "archive": "inventory or archive verification",
    "category": "original category verification",
    "raindrop": "Raindrop verification",
    "removal": "removal reconciliation",
}


def held_items(store, config):
    journal = store.read(JOURNAL) or {"items": {}}
    held = {}
    for pid, item in journal["items"].items():
        if item["state"] == "blocked":
            step = "archive"
            if "blocked_category_unknown" in item.get("blockers", []):
                step = "category"
            elif item.get("discovery_state") == "raindrop_unverified":
                step = "raindrop"
            held[pid] = step
    history, retry429 = removal_retry_state(store, config)
    for pid, outcomes in history.items():
        if "outcome_unknown" in outcomes or (outcomes == {"rejected"} and pid not in retry429):
            held[pid] = "removal"
    return held


def report_stamp(store):
    try:
        stat = store.path(REPORT).stat()
    except FileNotFoundError:
        return None
    return [stat.st_ino, stat.st_mtime_ns]


def run_problem(report):
    if code := report.get("stop_reason"):
        return code if code in RUN_STEPS else "migration"
    if report.get("drive_search", {}).get("status") == "pending":
        return "search"
    return "service"


def message(pending):
    lines = ["Scheduled bookmark worker"]
    for code in pending.get("runs", []):
        step = {
            "service": "scheduled service (exact step unconfirmed)",
            "search": "Drive search publication",
            "migration": "migration",
        }.get(code, RUN_STEPS.get(code, "migration"))
        lines.append(f"Failed step: {step}. The timer will try again when eligible.")
    if pending.get("inspection"):
        lines.append("Could not inspect protected worker state. Inspection retries next tick.")
    for step, count in sorted(Counter(pending.get("items", {}).values()).items()):
        noun = "bookmark" if count == 1 else "bookmarks"
        lines.append(f"{count} {noun} held at {MESSAGE_STEPS[step]}. No automatic item retry.")
    lines.append(
        "On the desktop, inspect the protected worker report, queue and removal receipts. "
        "For service diagnostics, inspect openclaw-x-migrator.service."
    )
    return "\n".join(lines)


def deliver(body):
    url = protected_config(WEBHOOK).decode("ascii").strip()
    if not re.fullmatch(r"https://discord\.com/api/webhooks/[0-9]+/[a-zA-Z0-9_-]+", url):
        raise ValueError("Invalid notification destination")
    with httpx.Client(timeout=10, follow_redirects=False, trust_env=False) as client:
        response = client.post(
            url, params={"wait": "true"}, json={"content": body, "allowed_mentions": {"parse": []}}
        )
        if response.status_code != 200 or not response.json().get("id"):
            raise ValueError("Notification was not acknowledged")


def observe(state, config, data, phase, invocation):
    if not state.is_dir():
        raise ValueError("Worker state unavailable")
    store = Store(state)
    with store.locked():
        stamp = report_stamp(store)
        if phase == "before":
            data["start"] = [invocation, stamp]
            if "items" not in data:
                # Existing backlog is the baseline. Report subsequent transitions.
                data["items"] = held_items(store, load_config(config))
            return {}
        held = held_items(store, load_config(config))
        start = data.get("start")
        fresh = start and start[0] == invocation and stamp and stamp != start[1]
        report = store.read(REPORT) if fresh else {}
    # A failed guard can make the stop hook our first observation of existing holds.
    previous = data.get("items", held)
    undelivered = data["pending"].get("items", {})
    data["pending"]["items"] = {
        pid: step for pid, step in held.items() if pid in undelivered or previous.get(pid) != step
    }
    data["items"] = held
    data.pop("inspection", None)
    return report


def tick(phase, state, config, alerts, invocation, failed):
    with alerts.locked():
        data = alerts.read(CHECKPOINT) or {}
        pending = data.setdefault("pending", {})
        try:
            report = observe(state, config, data, phase, invocation)
        except Exception:
            if phase == "before":
                raise
            if not data.get("inspection"):
                pending["inspection"] = True
            data["inspection"] = True
            report = {}
        if phase == "before":
            alerts.write(CHECKPOINT, data)
            return
        active = set(data.get("failures", []))
        if failed:
            problem = run_problem(report)
            if problem not in active:
                pending["runs"] = sorted(set(pending.get("runs", [])) | {problem})
            active.add(problem)
        elif report:
            # An idle tick doesn't prove recovery. A fresh successful run does.
            search_pending = report.get("drive_search", {}).get("status") == "pending"
            active.intersection_update({"search"} if search_pending else set())
        data["failures"] = sorted(active)
        data.pop("start", None)
        alerts.write(CHECKPOINT, data)
        # Only request item intervention after confirming the item is still held.
        ready = dict(pending)
        if data.get("inspection"):
            ready.pop("items", None)
        if any(ready.values()):
            deliver(message(ready))
            data["pending"] = {key: value for key, value in pending.items() if key not in ready}
            alerts.write(CHECKPOINT, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("before", "after"))
    parser.add_argument("state", type=Path)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    try:
        tick(
            args.phase,
            args.state,
            args.config,
            Store(ALERT_DIR),
            os.environ["INVOCATION_ID"],
            os.environ.get("SERVICE_RESULT") != "success",
        )
    except Exception:
        # Transport exceptions can include the credential URL. Never log them.
        print(
            "Bookmark notification hook failed. Check the private destination and state. "
            "Pending delivery retries on the next tick.",
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
