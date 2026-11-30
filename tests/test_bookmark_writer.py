"""Exercise the exact writer wire contract, restart, provider readback and republication."""

import io
import json

import pytest
from test_catalog import corpus, storage  # noqa: F401

from x_bookmark_migrator.bookmark_writer import serve
from x_bookmark_migrator.catalog import build, publish, read_catalog
from x_bookmark_migrator.core import PilotError, Store
from x_bookmark_migrator.search_projection import drive_text

LINK = "https://app.raindrop.io/my/0/item/42"


class Provider:
    def __init__(self, path):
        self.store = Store(path / "ledger")
        self.data = path / "provider.json"
        if not self.data.exists():
            self.data.write_text(
                json.dumps(
                    {
                        "42": {
                            "_id": 42,
                            "collection": {"$id": -1},
                            "link": "https://x.com/i/status/101",
                            "excerpt": "previous",
                            "note": "keep",
                            "tags": ["original"],
                        },
                        "43": {
                            "_id": 43,
                            "collection": {"$id": 20},
                            "link": "https://example.org/other",
                            "excerpt": "another",
                            "tags": ["second"],
                        },
                    }
                )
            )
        self.calls = path / "writes"

    def read_active_item(self, rid):
        return json.loads(self.data.read_text())[str(rid)]

    def enumerate_now(self):
        items = list(json.loads(self.data.read_text()).values())
        return {
            "active": {"items": items, "count": len(items), "pages": 1},
            "trash": {"items": [], "count": 0, "pages": 1},
            "schema_version": 1,
            "coverage": {"complete": True, "stable_passes": 2, "perpage": 50},
            "observed_at": "synthetic",
            "result": True,
        }

    def write(self, rid, field, value):
        items = json.loads(self.data.read_text())
        items[str(rid)][field] = value
        self.data.write_text(json.dumps(items))
        with self.calls.open("a") as stream:
            print(field, file=stream)
        raise PilotError("Simulated lost write reply.")

    def put_excerpt(self, rid, value):
        self.write(rid, "excerpt", value)

    def collections(self):
        return [{"id": 20, "title": "Existing"}, {"id": -1, "title": "Unsorted"}]

    def move_to_collection(self, rid, value):
        self.write(rid, "collection", {"$id": value})

    def put_tags(self, rid, value):
        self.write(rid, "tags", value)


def test_management_session(corpus, tmp_path):  # noqa: F811
    batch, catalog, restored, _ = corpus
    publish(catalog, build([batch], catalog))
    originals = {p.name: p.read_bytes() for p in restored.root.iterdir()}

    def call(action, ok=True, **arguments):
        incoming = io.BytesIO(json.dumps(dict(action=action, **arguments)).encode() + b"\n")
        outgoing = io.BytesIO()
        serve(Provider(tmp_path), catalog, incoming, outgoing)
        reply = json.loads(outgoing.getvalue())
        assert reply["ok"] is ok, reply
        return reply.get("result")

    def decide(change, link=LINK, **fields):
        preview = call("curate", change=change, link=link, **fields)
        receipt = call("accept", preview_id=preview["preview_id"])
        assert receipt == call("accept", preview_id=preview["preview_id"])
        return receipt

    assert len(call("queue")["items"]) == 4
    call("worker", ok=False)
    call("inspect", link=LINK, raindrop_script="/tmp/untrusted", ok=False)
    assets = call("inspect", link=LINK)["attachments"]
    chosen = assets[0]
    sel = {"asset_id": chosen["asset_id"], "sha256": chosen["sha256"]}
    desc = call("preview", link=LINK, description="new wording", **sel)
    assert call("decline", preview_id=desc["preview_id"])["status"] == "declined"
    assert not (tmp_path / "writes").exists()
    desc = call("preview", link=LINK, description="new wording", **sel)
    assert call("approve", preview_id=desc["preview_id"])["status"] == "verified"
    stale = call("curate", change="category", link=LINK, value="stale")
    pending = call("queue", state="suggested")["items"]
    assert pending[0]["pending"][0]["preview_id"] == stale["preview_id"]
    assert any(r["link"] == LINK for r in call("queue")["items"])
    decide("category", value="new category")
    call("accept", preview_id=stale["preview_id"], ok=False)
    decide("visibility", value="hidden", asset_id=chosen["asset_id"])
    decide("defer", link="102", value="next requested image review")
    decide("add-tag", link="https://app.raindrop.io/my/0/item/43", value="approved", group="batch1")
    decide("add-tag", value="approved", group="batch1")
    assert call("queue", state="deferred")["items"][0]["condition"] == "next requested image review"
    assert call("queue")["counts"] == {"reviewed": 2, "deferred": 1, "unreviewed": 1}
    rebuilt = build([batch], catalog)
    publish(catalog, rebuilt)
    first = read_catalog(catalog)[0]
    assert first["category_override"] == "new category"
    assert "Approved tag: approved" in drive_text(first)["body"]
    asset = first["versions"][0]["media"][0]
    assert (asset["browse_visibility"], asset["description"]) == ("hidden", "new wording")
    assert all(a["browse_visibility"] == "ordinary" for a in first["versions"][0]["media"][1:])
    decide("visibility", value="ordinary", asset_id=chosen["asset_id"])
    decide("reset-category")
    decide("remove-tag", value="approved")
    decide("revisit", link="102")
    assert len(call("queue", state="revisit")["items"]) == 1
    assert call("collections")["collections"][0]["title"] == "Existing"
    call("curate", change="collection", link=LINK, value="-99", ok=False)
    decide("collection", value="20")
    decide("collection", value="-1")
    assert Provider(tmp_path).read_active_item(42)["collection"] == {"$id": -1}
    assert "category_override" not in build([batch], catalog)[0]
    assert Provider(tmp_path).read_active_item(42)["tags"] == ["original"]
    assert (tmp_path / "writes").read_text().splitlines() == [
        "excerpt",
        "tags",
        "tags",
        "tags",
        "collection",
        "collection",
    ]
    assert {p.name: p.read_bytes() for p in restored.root.iterdir()} == originals


@pytest.mark.parametrize("line", [b"{}" * 17000 + b"\n", b"{}", b"null\n", b"[]\n"])
def test_invalid_message(line):
    out = io.BytesIO()
    serve(None, None, io.BytesIO(line), out)
    assert not json.loads(out.getvalue())["ok"]
