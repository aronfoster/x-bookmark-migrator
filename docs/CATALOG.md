The November 16 source-link repair and mandatory Raindrop policy are documented in
[REPAIR.md](REPAIR.md). The historical optional-Raindrop notes below are superseded
for future deletion and retrospective repair; the catalog commands stay offline.

# Offline archive discovery (FOS-166 Phase 1)

The migrator owns a portable JSONL catalog, exact-ID CLI lookup, reversible
per-attachment annotations and a plain static HTML index. `openclaw-config` owns
runtime installation, private mounts and the existing Raindrop skill. No new
service, database, credential, subscription or OpenClaw tool protocol is needed.
This code does not import Raindrop entries, call X, or change deletion gates.
FOS-170 owns later conversational curation; FOS-171 owns the separately backed-up
Wiki. Only minimal reversible FOS-172 visibility is implemented here.

## Build from restored archives

Use the existing `archive-restore` result and its separately saved original batch
receipt. The restore operation is documented in [ARCHIVE.md](ARCHIVE.md); this
catalog builder itself is offline and needs no token, environment file, inventory,
state mount or running OpenClaw. It rechecks the manifest against the receipt,
payload hashes and associations, and locally present media hashes/containers.

```sh
uv run x-migrator catalog-build --catalog-dir /private/discovery \
  --batch /private/restored-batch-a /private/receipts/batch-a.private.json \
  --batch /private/restored-batch-b /private/receipts/batch-b.private.json

uv run x-migrator catalog-lookup --catalog-dir /private/discovery \
  --post 'https://twitter.com/example/status/101?s=20'

uv run x-migrator catalog-lookup --catalog-dir /private/discovery \
  --post 101 --asset-id '101:2:synthetic-media-key'
```

All paths above and IDs in examples are synthetic placeholders. Input files must
be owner-only regular files; the output directory is mode 0700, outside Git,
and outputs are mode 0600. Lookup intentionally prints **private full content**:
consume stdout within the private runtime, never paste it into public CI/PR logs.
A missing exact match exits nonzero. Build prints only counts, not private content.

Each build is a complete projection of the explicitly supplied `--batch` inputs;
include all desired batches on every rebuild. It does not silently accumulate
stale batches. Duplicate inputs collapse; different manifest/payload versions
remain separately inspectable under one exact primary post ID. Category changes,
multiple folder appearances and all original folder names stay attached to their
own snapshot. Conflicting category evidence stays blocked, never relabeled unfiled.

Open `/private/discovery/index.html` in a normal browser. Category navigation links
to posts, full saved text expands in place, photos preview and videos use normal
controls. The page contains no JavaScript or external embeds. It references existing
restored media using relative URLs and provides explicit Drive links; no reupload,
relocation or extra media copy occurs. Preserve relative directory layout when
moving the HTML plus restored media, or rebuild after moving them. JSONL full text
and Drive IDs remain portable independently of that layout. Do not host these files
publicly. Raw Drive folders are not the curated view.

## Stable version 1 contract

`catalog.jsonl` has one object per primary `post_id` (decimal string), with
`schema_version: 1`, `canonical_url`, `deletion_eligible: false`, and `versions`.
Each version contains original `folders`/`category`, historical `archive_status`
and `blockers`, the original manifest and payload receipts (Drive ID, SHA-256,
size, filename), `payload_url`, full `posts` including author/raw/reference
context, and `media`. Long text is never shortened to fit a Raindrop field.
Referenced posts can also be found by their exact ID; lookup returns all containing
primary records, preserving the distinction between a saved post and its quote.

Each attachment has an exact `asset_id` = `post_id:index:media_key`, source
relationship, original storage receipt/name/hash, source URL, logical media type
and actual container. Identical bytes on different attachments remain independent;
variants are not silently merged. Visibility and semantic role follow the attachment
ID. An explicit description follows that ID only for the reviewed byte digest. `local_url` is relative to the catalog directory. `archive_url` is an
explicit Drive link, not a claim that the current grant or file still works.

`availability` is `local_hash_verified`, `missing_local`, or `not_archived`.
Missing local media stays describable and keeps its historical Drive receipt;
corrupt present bytes stop a build. A successful build of a blocked archive is
only discovery, never proof of complete preservation. `preservation_state`
reports historical `archived_raw` or `not_archived`, not current remote presence.
No catalog operation revalidates Drive, proves unbookmark, grants deletion
eligibility, or changes existing FOS-165/167 safety checks.

Mnemosyne can read this JSONL directly or invoke the same `catalog-lookup` command
used in tests. Read by exact string ID; URL spellings on x.com/twitter.com and
renamed handles normalize to that ID. Do not use substring matching or coerce
IDs through JavaScript numbers. No authenticated runtime invocation was tested.

## Remembered clues and selected-result opening

The Mnemosyne reader can run `catalog-search --catalog-dir DIR --query CLUE`
with repeated `--query` arguments for its own reformulations. Each alternative
matches whole words within one published field, independent of word order.
The original clue has priority, then adjacent words. For equal wording, body,
article and visual evidence rank ahead of author or category metadata. Prefer
blocker-free snapshots and locally verified media on ties, then higher numeric
saved-primary IDs (post order; save time is unknown). Search covers author
handles and display names. For a known category, supply `--category NAME` alone or
alongside the clue arguments. It matches the whole original folder name, archived category, or
bookmark-level owner override before ranking. Comparison ignores case and extra
whitespace. Use ordinary clue search to identify an uncertain category name first.
The response gives the total number of matching occurrences and up to three candidates. Match evidence
is a typed field and quoted snippet. Equivalent hits across snapshots use one slot and open the selected
snapshot. Shared quotes retain each saved context; different archived bytes
under one attachment ID remain separately selectable.
Search includes source alt text, byte-bound descriptions and hidden attachments.

Pass a candidate's saved primary and ordered manifest/payload SHA-256 pair to
`catalog-lookup --catalog-dir DIR --post PRIMARY --snapshot MANIFEST PAYLOAD
--restore-root ROOT`. Add its exact `--asset-id ID` for media. ROOT is the
reader's mounted restore tree or the selected restored batch. Lookup reads the
receipt-matched manifest and payload and returns full post context. The response also
includes the current published owner category, bookmark description and Raindrop link
when present. For media it rechecks the selected file before returning a local display path. Worker
hash-named batches resolve directly. Legacy batch names resolve by their
manifest contents. A missing restore, changed bytes, or stale selection fails
the open. Ordinary exact-ID lookup retains its existing behavior.

## Hide, describe and restore visibility

```sh
uv run x-migrator catalog-annotate --catalog-dir /private/discovery \
  --asset-id '101:2:synthetic-media-key' --role incidental \
  --sha256 "$reviewed_sha256" --description 'Synthetic researching reaction GIF'

uv run x-migrator catalog-annotate --catalog-dir /private/discovery \
  --asset-id '101:2:synthetic-media-key' --visibility ordinary
```

`incidental` defaults that attachment to hidden; an explicit visibility overrides
it. Supported visibility: `featured`, `ordinary`, `hidden`; semantic roles:
`important`, `illustrative`, `incidental`, `unknown`. Unannotated media is ordinary,
unknown and unreviewed. Explicit edits are marked `explicit_annotation`, without
pretending to know whether the caller was human or an LLM. Descriptions are editable
and capped at 1,000 characters. The index shows a small link for hidden media. Following it opens the local
original when available, or its archived Drive file. Returning to the index keeps
the preview hidden. Exact lookup still returns the saved description and original link.

`annotations.private.json` is separate canonical editable metadata; back it up
alongside private batch receipts. Rebuilds retain it, including annotations for
batches temporarily absent from the projection. No physical cold storage,
permanent deletion or tombstones are implemented. Catalog commands use one
output-directory lock. Each generated file is atomically replaced; interruption
between the JSONL/HTML writes can leave the views out of sync. Rebuild to repair;
annotations and immutable source files remain intact. Close/reopen HTML after edits.

### Reviewing legacy descriptions and rendering Drive search text offline

Before the first upgraded publication, back up the private canonical annotations
and run `catalog-description-audit --catalog-dir DIR` in the protected runtime.
It reports counts across the entire annotations file, including absent batches.
The old writer recorded no byte identity. Keep its original text privately until
historical decision evidence identifies the reviewed digest, or inspect the actual
asset and confirm the text again. A single occurrence today, a filename and an
old gallery caption cannot establish which bytes were reviewed.

Pass that digest to `catalog-annotate --catalog-dir DIR --asset-id ID --sha256 SHA
--confirm-legacy-description --edit-id DECISION`. The writer verifies a local
copy against its receipt, keeps the original legacy text, and binds it only to
that attachment ID and digest. Use a fresh `--description` for a different
version. Visibility-only edits still take just the attachment ID. Keep the
decision reference and any private supporting evidence in the protected handoff.
Legacy confirmation preserves a newer caption on those bytes. To replace it,
submit an explicit description edit. The private history records the target,
digest, previous text and submitted edit.
Retry with the same decision ID after interruption; a different request using
that ID fails. A later loss of local bytes leaves a previously verified binding
searchable alongside the missing-local status.

Rebuild with all batch/receipt pairs before exposing an upgraded publication.
Already-written HTML and JSONL on disk are replaced by that rebuild. Run
`catalog-verify` and actual-reader `catalog-check` against independent expected
counts. The upgraded lookup suppresses unbound descriptions even when reading
older JSONL. Record the remaining audit count privately and retain unresolved
text and its visibility preferences.

`catalog-drive-text --catalog-dir DIR --post PRIMARY` returns a private JSON
preview containing the stable filename, renderer version, UTF-8 body and its
SHA-256 for one saved primary. The body includes all its snapshots, hidden
attachments, source alt text when available and the same digest-bound descriptions
as lookup. Paths for opening archived content come from the occurrence's receipt.
The command reads locally. Drive publication, native indexing and client opens are
separate S3 steps.

## Existing Raindrop contract audited 2026-10-22

Read first-party [object schema](https://developer.raindrop.io/v1/raindrops),
[single-item methods](https://developer.raindrop.io/v1/raindrops/single), and
[list/search methods](https://developer.raindrop.io/v1/raindrops/multiple), plus the
actual [skill](https://github.com/aronfoster/openclaw-config/blob/master/skills/raindrop/SKILL.md)
(blob `dd91216e570977ad235b5c6cf181c6090af670f0`) and
[script](https://github.com/aronfoster/openclaw-config/blob/master/skills/raindrop/scripts/raindrop.sh)
(blob `6baba5f7b1f4f6fea0f87edc2669deae5a242081`). Repository contents were inspected;
the installed production revision was not accessed or verified.

- Documented fields include numeric `_id`, `link`, `collection.$id`, `tags`,
  `title` (1,000 characters), `excerpt` and `note` (10,000 each). Notes are metadata,
  not a demonstrated durable archive. Full content stays in the archive.
- GET `/raindrop/{id}` reads one Raindrop ID; POST `/raindrop` creates; PUT
  `/raindrop/{id}` updates. Creation/update responses expose `result` and `item`.
  Phase 1 makes none of these calls. Future enrichment must preserve existing
  notes/tags/collections and read back the exact returned ID before claiming success.
- GET `/raindrops/0` lists all except Trash; page starts at 0, maximum 50 per page.
  Search is text filtering, not canonical X-ID equality. Bulk creation is limited
  to 100 objects. Listing coverage must be established separately before creating.
- Existing invocation: `{baseDir}/scripts/raindrop.sh list 0 --json --limit 50 --page N`,
  then `get ID --json` for readback. Authentication uses `RAINDROP_TOKEN` or
  `~/.config/raindrop.env` (also supports `--token`, avoid secrets in process args).
  Reuse this path; this repository adds no authenticated Raindrop client.
- Script limitations: `search` does not forward `--page`; `add`/single updates use
  `collectionId` whereas current docs specify `collection.$id`; no note option is
  implemented. Shell exit zero alone is not success: curl lacks `--fail`, so inspect
  JSON `result`/errors and returned items. The skill documents 120 requests/minute
  and stopping on 429; its code warns but does not itself stop on HTTP 429.
  Verify/fix these in the owning integration before enabling later writes. No live
  401/403/429, duplicate create, note durability or billing behavior was exercised.

For offline exact matching of **already saved**, owner-only `list --json` responses:

```sh
uv run x-migrator catalog-raindrop-match --post 'https://x.com/i/status/101' \
  --page-file /private/raindrop-page-0.private.json \
  --page-file /private/raindrop-page-1.private.json
```

This checks response success and matches stored links by numeric X status ID,
returns existing objects unchanged, deduplicates repeated Raindrop IDs, and rejects
conflicting snapshots. Empty matches explicitly report `coverage: not_established`
and `create_authorized: false`; they are never permission to create. Synthetic
regressions cover an existing twitter.com bookmark, renamed handle, exact-ID versus
substring mismatch, unchanged notes/tags/collection and repeated pages/reruns.
No text/media classifier or reading-queue writer is enabled: emoji captions,
ambiguous prose and long posts all remain externally discoverable without forced
Raindrop import. Later import/curation remains separate from safe migration.

## Deferred owner-assisted acceptance

After review/merge, when the owner chooses to participate:

1. In the intended OpenClaw runtime, restore representative existing batches using
   independent receipt anchors; build and invoke the documented exact-ID lookup.
2. Independently inspect full long text, decode original photos/play real video,
   and open Drive links with the intended grant, without X access. Verify source
   category provenance. Do not perform a new unbookmark as part of this catalog test.
3. Open the private HTML in the owner's normal browser; hide/unhide one explicitly
   chosen attachment, confirm its description remains retrievable and raw files
   remain unchanged. Rebuild/restart and confirm annotation persistence.
4. If later Raindrop enrichment is authorized, enumerate through the existing skill,
   verify pagination/error handling and exact-ID get/readback, then demonstrate
   zero duplicate reruns on a known existing twitter.com bookmark. This is not a
   Phase 1 migration dependency.

No desktop access, production OpenClaw invocation, live personal account reads or
writes, X unbookmark, Drive mutation, or Raindrop creation occurred in development.
Synthetic tests cannot establish those authenticated acceptance results or cost.


### Exact source identity and dedupe policy (FOS-216 review)

The shared parser treats IDs as positive decimal strings of at most 19 digits,
without leading zeros. It accepts x.com/twitter.com, www/m/mobile aliases,
`/<handle>/status/<id>`, `/i/status/<id>`, `/i/web/status/<id>`, optional
`/photo/N` or `/video/N`, trailing slash, query and fragment, and a single trailing
DNS root dot. These are local normalization rules, not X API response guarantees.
New archive source fields call the same formatter.

`catalog-raindrop-match` now fails closed rather than skipping unsupported X links.
The same rule applies to FOS-166 full-list dedupe: even a saved X profile, list,
search or home URL blocks absence inference. Missing/malformed/non-HTTP(S) links
also block; this is a deliberately conservative input contract, not a claim about
which schemes Raindrop stores. Unresolved t.co short links block because the local
parser cannot establish their target without a network lookup. No redirects are
followed. Ordinary foreign HTTP(S) links are ignored.
Bare HTTP(S) X/Twitter site roots are also non-post links for Raindrop matching:
only an empty path or `/`, without query, fragment, port or credentials, qualifies.
Supported host aliases and trailing-dot normalization apply. These entries remain
in the full inventory unchanged. Exact `post_id` parsing still rejects homepages;
other unsupported X paths and unresolved short links still block deduplication.

Run the separately authorized read-only Raindrop inventory before any create pilot.
If it reports unsupported links, preserve existing bookmarks and metadata, record
the numeric blocking IDs privately, and resolve the shared-parser contract in
FOS-216 before proceeding. Do not delete, rewrite or omit bookmarks to bypass it.
Category overrides must name existing exact primary IDs; invalid or unknown keys
stop rebuild so importing a mistyped private category sidecar cannot silently fail.

## Verify a published catalog as the actual reader

`catalog-lookup` now reads an existing publication without requiring writer
ownership or a writable lock. It creates no files/directories. OS read/traverse
permissions still apply; legacy derived source fields may be added only in memory
for lookup compatibility.

For strict persisted-file acceptance, quiesce publication/curation and run:

```sh
x-migrator catalog-check --catalog-dir /private/discovery \
  --expected-records 103 --expected-media 117
```

This reads every projection and stored local attachment, checks source identity,
HTML/sidecar consistency, Drive link identity, and local media hashes/counts. It
never upgrades stored fields to make them pass. A stored attachment marked
`missing_local` fails this acceptance check by design, even though catalog builds
can represent missing media; the 117-media handoff requires verified local bytes. As the writer, add
`--annotations-file /private/discovery/annotations.private.json` to verify exact
curation projection, including category overrides. Repeat without that option as
the actual runtime reader; do not expose private annotations or credentials.
Permissions may be private 0700/0600 or explicit setgid reader 2750/0640. Writer
commands and archive validators retain their ownership checks. This is not live
Drive proof, a removal gate, or a multi-file transaction; publication must be
quiescent, and changed projection bytes during the check fail. See
[READINESS.md](READINESS.md) for preservation and rollback/stop behavior.

For archive-bound writer verification before reader checks, use `catalog-verify
--catalog-dir DIR --batch RESTORED RECEIPT ... --expected-records 103`. Supply all
eight batch pairs. It builds expected projections in memory from receipt-verified
archives plus canonical annotations and compares persisted bytes exactly. It
acquires the writer lock but never republishes. This detects an internally
consistent edited/stale catalog; `catalog-check` separately tests actual reader
access and all expected local media. Neither is current remote Drive proof.

`catalog-verify` and a completed worker Drive search publication report
`search_coverage` for that receipt-rebuilt generation. Each attachment occurrence
counts in its saved primary and snapshot, including shared, hidden and unavailable
assets. The visual-text counts cover source alt text and byte-bound descriptions.
The count without visual text includes hidden and unavailable assets. Use observed
misses from the private query set to prioritize captions. The Raindrop counts
measure locally linked primaries. For unlinked primaries, check the existing
payload-bound media-only decision before recording an exemption. Native search
and playback require the ordinary client observations in the acceptance matrix.
