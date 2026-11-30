"""Owner-reviewed curation over the existing catalog, annotations and Raindrop ledger."""

import re
from collections import Counter
from uuid import uuid4

from . import correction
from .catalog import (
    VISIBILITIES,
    apply_annotations,
    publish,
    raindrop_link,
    read_annotations,
    read_catalog,
    save_annotations,
    validate_description,
    verify_description_bytes,
)
from .core import PilotError
from .inventory import now

PROGRESS = "curation-progress.private.json"
TAG_EDITS = {"add-tag", "remove-tag"}
PROVIDER_EDITS = TAG_EDITS | {"collection"}
CHANGES = PROVIDER_EDITS | {
    "category",
    "reset-category",
    "visibility",
    "keep",
    "defer",
    "revisit",
    "local-description",
}


def target(adapter, records, link, *, provider=False):
    pid = correction.source_primary(link)
    record = next((r for r in records if r["post_id"] == pid), None)
    if record and not provider:
        return record, None
    item = correction.resolve(adapter, records, link)
    return correction.local_record(records, item), item


def identity(record, item):
    return "x:" + record["post_id"] if record else f"raindrop:{item['_id']}"


def queue(adapter, records, progress, state, topic):
    if state not in ("next", "unreviewed", "deferred", "reviewed", "revisit", "suggested"):
        raise PilotError("Unknown review state.")
    items = adapter.enumerate_now()["active"]["items"]
    by_pid = {r["post_id"]: r for r in records}
    rows = {}
    for record in records:
        rows[identity(record, None)] = {
            "link": record["canonical_url"],
            "categories": [v["category"] for v in record["versions"]],
            "source": "archive",
            "captured": None,
        }
    linked_ids = {r["raindrop_id"]: r["post_id"] for r in records if r.get("raindrop_id")}
    seen = set()
    for item in items:
        record = by_pid.get(correction.source_primary(item["link"]))
        key = identity(record, item)
        if (
            key in seen
            or record
            and record.get("raindrop_id") not in (None, item["_id"])
            or item["_id"] in linked_ids
            and linked_ids[item["_id"]] != correction.source_primary(item["link"])
        ):
            raise PilotError("Conflicting bookmark identities in review inventory.")
        seen.add(key)
        rows[key] = {
            **rows.get(key, {}),
            "link": raindrop_link(item["_id"]),
            "source": "both" if record else "raindrop",
            "title": item.get("title"),
            "tags": item.get("tags", []),
            "captured": item.get("created"),
        }
    pending = {}
    for path in adapter.store.root.glob("curate-*.private.json"):
        edit = adapter.store.read(path.name)
        if (
            edit["status"] in ("preview", "attempted")
            and progress.get(edit["key"]) == edit["prior_review"]
        ):
            pending.setdefault(edit["key"], []).append(public(edit))
    counts = Counter()
    selected = []
    for key, row in rows.items():
        last = progress.get(key, {})
        status = last.get("state", "unreviewed")
        if key in pending and status == "unreviewed":
            status = "suggested"
        counts[status] += 1
        if (
            status == state or state == "next" and status in ("unreviewed", "suggested", "revisit")
        ) and (
            not topic
            or topic.casefold()
            in " ".join(
                [
                    row.get("title") or "",
                    *row.get("categories", []),
                    *row.get("tags", []),
                    row["source"],
                ]
            ).casefold()
        ):
            selected.append(
                {**row, "condition": last.get("condition"), "pending": pending.get(key, [])}
            )
    selected.sort(key=lambda r: (not r.get("captured"), r.get("captured") or "", r["link"]))
    return {"counts": dict(counts), "matching": len(selected), "items": selected[:5]}


def plan(request, record, item, notes):
    kind = request["change"]
    value = request.get("value")
    asset = request.get("asset_id")
    if kind not in CHANGES:
        raise PilotError("Unknown curation decision.")
    if kind in {"category", "visibility", "reset-category", "local-description"} and not record:
        raise PilotError("Local curation requires a saved primary. Use a tag for a provider item.")
    if kind in {"reset-category", "keep", "revisit"}:
        if value is not None:
            raise PilotError("This decision takes no value.")
    else:
        validate_description(value)
    if kind == "visibility" or kind == "local-description" and asset:
        matches = [a for a in correction.attachments(record) if a["asset_id"] == asset]
        if not matches:
            raise PilotError("Select an attachment of this saved primary.")
        if kind == "visibility":
            if value not in VISIBILITIES:
                raise PilotError("Unknown visibility.")
            return matches[0]["browse_visibility"], value
        return notes.get(asset, {}).get("descriptions", {}).get(request["sha256"]), value
    if asset is not None or "sha256" in request:
        raise PilotError("Unexpected attachment selection.")
    if kind == "collection":
        if not re.fullmatch(r"-1|[1-9][0-9]{0,17}", value):
            raise PilotError("Choose one existing collection ID or Unsorted (-1).")
        return item["collection"]["$id"], int(value)
    if kind in TAG_EDITS:
        tags = item.get("tags")
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise PilotError("Provider tag list is unavailable.")
        updated = list(tags)
        if kind == "add-tag" and value not in updated:
            updated.append(value)
        if kind == "remove-tag" and value in updated:
            updated.remove(value)
        return tags, updated
    if kind in ("category", "reset-category"):
        return notes.get("category_overrides", {}).get(record["post_id"]), value
    if kind == "local-description":
        return notes.get("bookmark_descriptions", {}).get(record["post_id"]), value
    return None, value


def record_projection(notes, pid, edit):
    kind, value = edit["change"], edit["after"]
    if kind == "category":
        notes.setdefault("category_overrides", {})[pid] = value
    elif kind == "reset-category":
        notes.get("category_overrides", {}).pop(pid, None)
    elif kind == "visibility":
        notes.setdefault(edit["asset_id"], {}).update(
            browse_visibility=value, interpretation_status="explicit_annotation"
        )
    elif kind == "local-description":
        if edit.get("asset_id"):
            note = notes.setdefault(edit["asset_id"], {})
            note.setdefault("descriptions", {})[edit["sha256"]] = value
        else:
            notes.setdefault("bookmark_descriptions", {})[pid] = value
    elif kind in TAG_EDITS:
        # Only the explicitly approved tag change is owner annotation.
        tags = notes.setdefault("approved_tags", {}).setdefault(pid, [])
        tag = edit["value"]
        if kind == "add-tag" and tag not in tags:
            tags.append(tag)
        elif kind == "remove-tag" and tag in tags:
            tags.remove(tag)


def public(edit):
    return {
        k: edit[k]
        for k in (
            "preview_id",
            "link",
            "change",
            "before",
            "after",
            "asset_id",
            "sha256",
            "status",
            "raindrop_id",
            "prior_review",
            "destination",
            "group",
        )
        if k in edit
    }


def run(adapter, output, request):
    with output.locked():
        records = read_catalog(output)
        action = request["action"]
        progress = adapter.store.read(PROGRESS) or {}
        if action == "collections":
            return {"collections": adapter.collections()}
        if action == "queue":
            return queue(
                adapter, records, progress, request.get("state", "next"), request.get("topic")
            )
        if action in ("curate", "context"):
            record, item = target(
                adapter, records, request["link"], provider=request.get("change") in PROVIDER_EDITS
            )
            key = identity(record, item)
            if action == "context":
                return {
                    "item": {
                        k: item.get(k) for k in ("_id", "title", "excerpt", "tags", "collection")
                    }
                    if item
                    else None,
                    "review": progress.get(key),
                    "source": key,
                    "categories": [v["category"] for v in record["versions"]] if record else [],
                    "category_override": record.get("category_override") if record else None,
                    "attachments": correction.attachment_choices(correction.attachments(record)),
                }
            notes = read_annotations(output)
            destination = None
            if request["change"] == "collection":
                destination = next(
                    (c for c in adapter.collections() if str(c["id"]) == request.get("value")), None
                )
                if not destination:
                    raise PilotError("Destination is not an existing active collection.")
            before, after = plan(request, record, item, notes)
            if request["change"] == "local-description":
                correction.local_target(
                    output, record, request.get("asset_id"), request.get("sha256")
                )
                if record.get("raindrop_id") or item:
                    raise PilotError(
                        "Use the verified provider description workflow for this item."
                    )
                # A missing projected receipt alone does not prove this is media-only.
                match = correction.inspect_inventory(adapter.enumerate_now(), record["post_id"])
                if match["state"] != "absent":
                    raise PilotError(
                        "A local-only description requires confirmed provider absence."
                    )
            edit = {
                **request,
                "preview_id": uuid4().hex,
                "status": "preview",
                "key": key,
                "catalog": str(output.root),
                "before": before,
                "after": after,
                "provider_before": item,
                "destination": destination,
                "raindrop_id": item["_id"] if item else None,
                "prior_review": progress.get(key),
                "created": now(),
            }
            adapter.store.create(f"curate-{edit['preview_id']}.private.json", edit)
            return public(edit)
        preview = request["preview_id"]
        if not re.fullmatch("[0-9a-f]{32}", preview):
            raise PilotError("Invalid preview ID.")
        name = f"curate-{preview}.private.json"
        with adapter.store.locked():
            edit = adapter.store.read(name)
            if not edit or edit["catalog"] != str(output.root):
                raise PilotError("Unknown curation preview.")
            if edit["status"] == "verified" and action == "accept":
                return public(edit)
            if action == "discard" and edit["status"] in ("preview", "declined"):
                edit["status"] = "declined"
                adapter.store.write(name, edit)
                return public(edit)
            if action != "accept" or edit["status"] not in ("preview", "attempted"):
                raise PilotError("This preview is closed or already approved.")
            return accept(adapter, output, records, progress, name, edit)


def accept(adapter, output, records, progress, name, edit):
    key, preview = edit["key"], edit["preview_id"]
    last = progress.get(key)
    kind = edit["change"]
    pid = key.removeprefix("x:") if key.startswith("x:") else None
    record = next((r for r in records if r["post_id"] == pid), None)
    notes = read_annotations(output)
    applied = notes.get("curation_receipts", {}).get(key) == preview
    if last != edit["prior_review"] and (last or {}).get("preview_id") != preview:
        raise PilotError("Review changed. Inspect and preview again.")
    item = adapter.read_active_item(edit["raindrop_id"]) if edit["raindrop_id"] else None
    if item and correction.local_record(records, item) != record or pid and not record:
        raise PilotError("Bookmark membership changed.")
    if item and item["link"] != edit["provider_before"]["link"]:
        raise PilotError("Provider primary changed.")
    if kind == "local-description" and (
        record.get("raindrop_id")
        or correction.inspect_inventory(adapter._enumerate(), pid)["state"] != "absent"
    ):
        raise PilotError("The record now has a provider pointer. Preview a provider correction.")
    if kind == "local-description" and edit.get("asset_id"):
        verify_description_bytes(
            output,
            [a for a in correction.attachments(record) if a["asset_id"] == edit["asset_id"]],
            edit["sha256"],
        )
    previous, _ = plan(edit, record, item, notes)
    if not applied and kind not in PROVIDER_EDITS and previous != edit["before"]:
        raise PilotError("Local value changed. Preview again.")
    if edit["status"] == "preview":
        if kind == "collection" and edit["destination"] not in adapter.collections():
            raise PilotError("The destination collection changed. Preview again.")
        if item and correction.snapshot(item) != correction.snapshot(edit["provider_before"]):
            raise PilotError("Provider preview is stale.")
        edit.update(status="attempted", approved_at=now())
        adapter.store.write(name, edit)
        if kind in PROVIDER_EDITS and edit["before"] != edit["after"]:
            try:
                if kind == "collection":
                    adapter.move_to_collection(edit["raindrop_id"], edit["after"])
                else:
                    adapter.put_tags(edit["raindrop_id"], edit["after"])
            except PilotError:
                pass  # A fresh GET is authoritative after a lost reply.
            item = adapter.read_active_item(edit["raindrop_id"])
    if kind == "collection":
        expected = dict(edit["provider_before"])
        expected["collection"] = {**expected["collection"], "$id": edit["after"]}
        if "collectionId" in expected:
            expected["collectionId"] = edit["after"]
        if correction.snapshot(item) != correction.snapshot(expected):
            raise PilotError("Collection readback differs. Inspect before a fresh preview.")
    if kind in TAG_EDITS and correction.snapshot(item) != correction.snapshot(
        {**edit["provider_before"], "tags": edit["after"]}
    ):
        raise PilotError("Tag readback differs. No repeat write. Inspect before a fresh preview.")
    if record:
        if applied:
            publish(output, apply_annotations(records, notes))
        else:
            record_projection(notes, pid, edit)
            notes.setdefault("curation_receipts", {})[key] = preview
            save_annotations(output, records, notes)
    state = {"defer": "deferred", "revisit": "revisit"}.get(kind, "reviewed")
    progress[key] = {
        "state": state,
        "preview_id": preview,
        "condition": edit["after"] if kind == "defer" else None,
    }
    adapter.store.write(PROGRESS, progress)
    edit.update(status="verified", verified_at=now())
    adapter.store.write(name, edit)
    return public(edit)
