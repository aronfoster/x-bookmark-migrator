"""Serve one bounded bookmark request on a systemd-accepted stream."""

import json
import os
import sys
from argparse import Namespace
from pathlib import Path

from . import correction, curation
from .core import PilotError
from .publication import PublicationStore
from .raindrop import RaindropAdapter, require_distinct_state_dirs

# Client fields are data. Paths, helper selection, credentials and worker options
# come only from the host installation.
FIELDS = {
    "inspect": ({"link"}, set()),
    "preview": ({"link", "description"}, {"asset_id", "sha256"}),
    "approve": ({"preview_id"}, set()),
    "decline": ({"preview_id"}, set()),
    "reconcile": ({"preview_id"}, set()),
    "collections": (set(), set()),
    "context": ({"link"}, set()),
    "queue": (set(), {"state", "topic"}),
    "curate": ({"link", "change"}, {"value", "asset_id", "sha256", "group"}),
    "accept": ({"preview_id"}, set()),
    "discard": ({"preview_id"}, set()),
}


def dispatch(adapter, catalog, request):
    if not isinstance(request, dict) or any(
        not isinstance(v, str) or not v or len(v) > 4096 for v in request.values()
    ):
        raise PilotError("Expected a bookmark request with string arguments.")
    action = request.get("action")
    if action not in FIELDS:
        raise PilotError("Unknown bookmark action.")
    required, optional = FIELDS[action]
    fields = set(request) - {"action"}
    if not required <= fields <= required | optional:
        raise PilotError("Unexpected or missing bookmark arguments.")
    if action in {"inspect", "preview", "approve", "decline", "reconcile"}:
        return correction.run(
            adapter, catalog, Namespace(**{"asset_id": None, "sha256": None, **request})
        )
    return curation.run(adapter, catalog, request)


def serve(adapter, catalog, incoming, outgoing):
    try:
        line = incoming.readline(32769)
        if len(line) > 32768 or not line.endswith(b"\n"):
            raise PilotError("Incomplete or oversized bookmark request.")
        value = dispatch(adapter, catalog, json.loads(line))
        reply = {"ok": True, "result": value}
    except PilotError as exc:
        reply = {"ok": False, "error": str(exc), "detail": exc.summary}
    except (UnicodeError, ValueError, KeyError, TypeError):
        reply = {"ok": False, "error": "Invalid bookmark request or stored record."}
    except OSError:
        reply = {"ok": False, "error": "Writer storage or provider is unavailable."}
    outgoing.write(json.dumps(reply).encode() + b"\n")
    outgoing.flush()


def main():
    profile = json.loads(Path(sys.argv[1]).read_text())
    catalog = Path(profile["catalog_dir"])
    ledger = Path(profile["raindrop_ledger_dir"])
    require_distinct_state_dirs(catalog=catalog, ledger=ledger)
    if not catalog.is_dir() or not ledger.is_dir():
        raise PilotError("Existing catalog and ledger required.")
    secret = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "raindrop"
    os.environ["RAINDROP_TOKEN"] = secret.read_text().strip()
    adapter = RaindropAdapter(
        ledger,
        Path(profile["raindrop_script"]),
        script_sha256=profile["raindrop_script_sha256"],
        helper_sha256=profile["raindrop_helper_sha256"],
    )
    serve(adapter, PublicationStore(catalog), sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
