# Book, translation, article and Chan Masters enrichment layer

This document records the separate provenance-labeled book layer for issue #141. Public registration is **empty**; the owner's OneDrive intake is recorded in a geo-only fail-closed source register (`data/books/intake.json`) with rights unclassified and metadata only. Deterministic synthetic fixtures in `scripts/test_books.py` exercise validation and rendering offline; no fixture is committed under `data/books/`.

## Owner decisions (verbatim, 2026-12-17 UTC)

```text
1 take the docit rclone remote

2 ingest them all first

3 3A

4A

5 geo only

6A

7A

continue with issue-loop
```

Interpretation against the seven numbered options (implementation notes, not owner text):

- **1** Use the existing docIT rclone remote read-only for OneDrive intake; do not copy, print or commit rclone config/tokens or host secret paths.
- **2** Ingest all books from the owner's OneDrive collection first, before public online books, content extraction, translations or articles.
- **3A** Public online books later prioritize clearly public-domain/open-licensed editions with recorded rights evidence per item.
- **4A** Hold drafts unpublished until owner/reviewer approval (the current fail-closed default).
- **5 geo only** Public display of scans/media stays deferred / geo-only.
- **6A** Deploy the updated static site when ready; the orchestrator/owner handles deploy, not this repository work.
- **7A** A separate scoped botrunner host work order is approved in principle for backend ingestion service/storage/geo/Caddy/secrets when that stage is reached; it is not part of this repository layer and no host/container/Caddy/secret changes are made here.

Later on 2026-12-17 UTC the owner scope-filtered the project and directed deletion from the raw source register (verbatim):

```text
Remove the Not Used and Owner Check items from the chanwiki project

Keep The Dharma Bums
```

```text
delete it from the raw geo source register
```

The committed geo register/listing therefore contain the 62-file project-scoped subset (28 non-project items removed; The Dharma Bums retained).

## Current state

- `data/books/intake.json` — schema `chanwiki.books_intake.v1`, fail-closed geo-only source register of the owner OneDrive books intake project subset: 62 files in 2 directories, 348,657,475 bytes, captured 2026-12-17 UTC from read-only `onedrive:books-folder-2026-12` metadata. No file contents, extracted text, scans, or copyrighted material are committed.
- `data/books/intake-listing.json` — schema `chanwiki.books_intake_listing.v1`, owner-scoped read-only rclone `lsjson --recursive --hash --no-mimetype` metadata snapshot (relative paths, sizes, modification times, OneDrive item IDs, quickxor hashes). No credentials or host paths.
- `data/books/library.json` — schema `chanwiki.books_library.v1`, empty `books` and `related_reading` lists.
- `data/books/translations.json` — schema `chanwiki.books_translations.v1`, empty `translations` list.
- `data/books/articles.json` — schema `chanwiki.books_articles.v1`, empty `articles` list.
- `data/books/enrichments.json` — schema `chanwiki.books_enrichments.v1`, empty `enrichments` list.
- `scripts/build_book_intake.py` — deterministic offline builder and `--check` verifier from the saved listing snapshot to the committed intake register; `bin/gate` runs `--check`.
- `scripts/validate_books.py` — offline validator run by `bin/gate`; validates both the four book-layer files and the intake register/listing, including consistency between them.
- `scripts/test_books.py` — fixture, negative-mutation, intake determinism/validation and site-leakage tests run by `bin/gate`.
- `scripts/build_site.py` — renders `/books.html` (Book Library), `/articles.html` (Articles), reviewed+cleared article pages at `/articles/<id>.html`, and separate linkage sections on work and master pages. It also publishes public-safe filtered copies under `/data/books/*.json`. It never reads or publishes the geo-only intake register.

The layer is separate from the CBETA witness corpus. Book, translation, article and enrichment material is never witness evidence, is never mixed into `data/corpus/`, never alters witness source text, and does not appear in witness exports. Existing corpus, manifest and curated data are unchanged.

## OneDrive intake source register

The owner OneDrive collection in `onedrive:books-folder-2026-12` was enumerated recursively read-only (2026-12-17 UTC) via the existing docIT rclone remote: the original capture had 90 files in 5 directories (488,737,492 bytes). The committed register/listing hold the owner-scoped project subset after 28 non-project items were deleted from the raw source register: 62 files in 2 directories (348,657,475 bytes; 56 PDF, 3 EPUB, 3 extensionless). The saved snapshot records only metadata; no original file, extracted text, scan or copyrighted content is in Git.

Every intake item records:

| Field | Recorded value |
| --- | --- |
| `id` | Deterministic `onedrive_<16-hex>` derived from SHA-256 of the relative OneDrive path |
| `file_name`, `relative_path` | Relative path under `onedrive:books-folder-2026-12/` (no host path or credentials) |
| `extension` | Lower-case extension without dot, or `null` when the filename has none |
| `size_bytes`, `modified_utc` | OneDrive size and modification timestamp from the read-only listing |
| `title`, `metadata_status` | `null` and `not_extracted` — bibliographic facts are not guessed without opening/parsing files |
| `visibility` | `geo` (fail-closed; restricted to backend/owner use, never public output) |
| `provenance.source`, `source_type`, `capture_date` | `onedrive:books-folder-2026-12/<relative_path>`, `onedrive`, `2026-12-17` |
| `provenance.sha256` | `null` — SHA-256 was not computed for this inventory-only milestone; no files were downloaded or opened |
| `provenance.revision` | `onedrive-id=<OneDrive item ID>;quickxor=<40-hex quickxor>` — the provider hash/revision facts available from `rclone lsjson --hash`; quickxor is a OneDrive provider hash, not SHA-256 |
| `provenance.rights` | `license: "Unknown (rights not assessed; owner classification pending)"`, `status: not_cleared`, `public_display_permission: false`, evidence "Inventory metadata only; no rights classification or license evidence recorded yet.", `attribution: null` |
| `provenance.transformation_notes` | Metadata only; no file content opened, extracted or committed |
| `provenance.review` | `status: draft`, `reviewed_date: null`, `reviewer: null` |

The validator rejects any intake item that is public, rights-cleared, permission-true, reviewed, carries a guessed title or extra content keys, or that records a bad/future capture date or host-path/secret-like text (`rclone.conf`, config paths, `/home/`, `/root/`, `/srv/`, token-like markers). It also enforces deterministic IDs, extension/derivation consistency, counts matching items, and `intake-listing.json` ↔ `intake.json` consistency (captured date, counts, paths, sizes, modification times and revision/quickxor strings).

### Rebuilding and checking offline

```bash
# Gate check: committed register must exactly match deterministic rebuild from saved listing
python3 scripts/build_book_intake.py --check

# Manual rebuild (offline; no network or secrets) from the wrapped saved snapshot
python3 scripts/build_book_intake.py --listing data/books/intake-listing.json --out data/books/intake.json
```

`data/books/intake-listing.json` must be the wrapped `chanwiki.books_intake_listing.v1` object (`schema`, `captured_date`, `note`, `remote`, `folder`, `reference`, `capture_method`, sorted `entries`), not a bare raw `rclone lsjson` JSON array.

A live re-capture, when needed, is optional and manual outside `bin/gate` and `scripts/build_site.py`. Run read-only `rclone lsjson onedrive:books-folder-2026-12 --recursive --hash --no-mimetype` against the existing docIT rclone remote and save its raw JSON array output to a scratch file (for example `/tmp/onedrive-books-lsjson.json`); then wrap and rebuild:

```bash
# Write the wrapped snapshot (schema/captured_date/note/remote/folder/reference/capture_method)
# to data/books/intake-listing.json from the raw rclone lsjson array (--captured-date is required)
python3 scripts/build_book_intake.py --wrap-raw /tmp/onedrive-books-lsjson.json --captured-date 2026-12-17

# Rebuild the source register and verify it offline
python3 scripts/build_book_intake.py --listing data/books/intake-listing.json --out data/books/intake.json
python3 scripts/build_book_intake.py --check
```

`--wrap-raw` tolerates leading non-JSON warning lines in raw rclone output and writes the wrapper to `--listing` (default `data/books/intake-listing.json`); pass `--listing PATH` to write the wrapper elsewhere. Never copy the rclone config/token or host secret path into the repository, issue, logs or PR; never modify the remote.

### Public / geo boundary

- The intake register is **geo-only** and never enters public output: `scripts/build_site.py` does not read it, does not copy it to `dist/data/books/`, and it does not appear in public pages, search assets, exports or assistant retrieval. `scripts/test_books.py` and `scripts/test_site.py` assert absence of fixture and committed intake identifiers/paths from `dist/`.
- Public `data/books/{library,translations,articles,enrichments}.json` and the Book Library/Articles surfaces remain empty pending owner rights classification and review. No individual book has been classified or cleared by the owner.
- Public display of scans/media stays deferred / `geo`-only (owner decision 5).

## Source register and provenance for book-layer records

Every record in the four book-layer files requires an `id` (globally unique across the layer and intake), `title`, `visibility` and a `provenance` object with the required source-register fields:

| Field | Requirement |
| --- | --- |
| `provenance.source` | Non-empty source reference: OneDrive path/reference or public URL (no credentials or secrets in Git) |
| `provenance.source_type` | `onedrive`, `public_url` or `fixture` |
| `provenance.capture_date` | `YYYY-MM-DD` |
| `provenance.sha256` / `provenance.revision` | Valid 64-hex SHA-256 and/or non-empty revision string; at least one required |
| `provenance.rights.license` | Non-empty license string |
| `provenance.rights.status` | `cleared_public_display`, `metadata_link_only` or `not_cleared` |
| `provenance.rights.public_display_permission` | Boolean; `true` only when status is `cleared_public_display` |
| `provenance.rights.evidence` | Non-empty note recording license/permission evidence |
| `provenance.rights.attribution` | Optional required attribution string or `null` |
| `provenance.transformation_notes` | Non-empty notes (extraction/OCR/translation transformation; `"none"` when unchanged) |
| `provenance.review.status` | `draft`, `in_review`, `reviewed` or `rejected` |
| `provenance.review.reviewed_date` | Required `YYYY-MM-DD` when reviewed; must be `null` otherwise |
| `provenance.review.reviewer` | Required non-empty string when reviewed; string or `null` otherwise |

`visibility` is `public`, `geo` or `owner`. `geo`/owner records are backend research items; they are never emitted into public pages, public data copies, search assets, exports or assistant retrieval. Every item records rights/provenance/status even when restricted.

Fixtures must be unmistakably test-only: `source_type: "fixture"` requires a `fixture_` id prefix and `FIXTURE` in the title. They are kept in temporary test directories, not public data.

## Record types

### Book / reference records (`library.json` `books`)

Required fields: `kind` (`book` or `reference`), `title`, `edition`, `language`, `authors`/`translators`/`editors` lists (at least one non-empty creator), `isbn` (string or `null`), `publication` (`publisher`, `year`, `copyright`, optional `notes`), `links` (label + http(s) URL; at least one link when `rights.status == "metadata_link_only"`), `linked_works`, `linked_masters`, `linked_articles`, optional `excerpt`, `visibility`, `provenance`.

`excerpt` is short rights-cleared text or `null`; it displays publicly only when the public-content gate passes. Metadata/link-only records show bibliographic metadata, provenance, rights/review labels and links without text.

### Related reading (`library.json` `related_reading`)

External pointers with `title`, `description`, http(s) `url`, `linked_works`, `linked_masters`, `visibility`, `provenance`. The site renders them under **External related reading**, explicitly labeled outside the library and never witness evidence. They are always link/metadata-only and never hosted library content.

### Translations (`translations.json` `translations`)

Required fields: `work_id` (included manifest work), `title`, `language`, `translator`, `method` (`human`, `machine` or `mixed`), `source_edition`, `alignment` (`passage` or `whole_work`), `whole_work_fallback` boolean, `segments` list, `whole_work_text` (string or `null`), `visibility`, `provenance`; optional `book_ids`, `links`.

- `alignment: "passage"` requires `whole_work_fallback: false`, non-empty segments, and `whole_work_text: null`. Each segment has `unit_id`, `lb_start`, `lb_end` and `text`; its `lb` range must match the committed corpus unit exactly.
- `alignment: "whole_work"` requires `whole_work_fallback: true`, empty segments and non-empty `whole_work_text`.
- Machine or draft translations are labeled by method/review badge and never publish text without review and recorded rights. English-first is allowed by the language-agnostic schema; the site keeps the witness text untouched and shows translations only in the separate layer with original unit/`lb` links.

### Articles (`articles.json` `articles`)

Required fields: `kind` (`topic`, `work`, `master`, `practice`, `history` or `context`), `title`, `summary`, `body`, non-empty `sources` list, `linked_works`, `linked_masters`, `linked_articles`, `links`, `visibility`, `provenance`.

Source entries resolve against the layer or corpus: `{"kind":"book","id":...,"locator":...}`, `{"kind":"translation","id":...,"locator":...}`, or `{"kind":"work","work_id":...,"unit_id":...,"lb_start":...,"lb_end":...,"locator":...}`. Public records may not source or link to non-public book/translation/article records.

Articles are ordinary reviewed Chan Wiki pages, distinct from mechanically extracted witness pages. A public article body is published at `/articles/<id>.html` only when public, reviewed and rights-cleared; unreviewed/uncleared articles appear metadata-only on `/articles.html` and are not published.

### Chan Masters enrichments (`enrichments.json` `enrichments`)

Required fields: `master_id` (existing curated master id), `kind` (`biography`, `teaching`, `lineage` or `reading`), `title`, `text`, non-empty `sources`, `links`, `visibility`, `provenance`. Enrichments render on the master profile inside a separate “From the book layer” section, distinct from both the curated seed profile and the automatic corpus-derived index.

## Fail-closed rights, review and visibility rules

Implemented in `scripts/validate_books.py` and used by `scripts/build_site.py` and `scripts/build_book_intake.py`:

- `is_public_visible(record)`: `visibility == "public"`.
- `is_public_content_allowed(record)`: public visibility **and** `rights.status == "cleared_public_display"` **and** `rights.public_display_permission is True` **and** `review.status == "reviewed"`.
- Non-cleared rights must have `public_display_permission: false`; cleared rights must have it `true`. Non-reviewed records must not carry `reviewed_date`.
- Public content only displays when `is_public_content_allowed` is true; otherwise metadata/link-only. Draft/unreviewed records are labeled not reviewed and not published, and their content fields are omitted.
- Public output (`dist/`) and public data copies (`/data/books/*.json`) filter to `public` visibility only and strip content fields (`excerpt`, segment `text`, `whole_work_text`, article `body`, enrichment `text`) when the content gate fails. Restricted records are omitted entirely.
- Intake items additionally fail closed: visibility restricted to `geo`/`owner`, rights always `not_cleared` with `public_display_permission: false`, review always `draft` with no reviewed date/reviewer, title `null`, `metadata_status: not_extracted`, and no content keys.
- Validators reject public records that link/source a non-public book, translation or article, invalid work/unit/`lb` locators, unknown masters, missing source-register fields, fixture records without fixture markers, duplicate ids, or book-layer files/ids inside `data/corpus/`.

## Remaining milestones

- **Owner rights classification:** classify the 62 project intake items (or a slice) with recorded license/permission evidence and choose what may become public metadata/link-only or rights-cleared content; drafts stay unpublished until owner/reviewer approval (decision 4A).
- **Public online books (decision 3A):** later prioritize clearly public-domain/open-licensed editions with recorded rights evidence per item.
- **Content and review:** reference/book records, translations aligned to witness locators where possible (whole-work fallback), reviewed Chan Wiki articles, and Chan Masters enrichments; extraction/OCR/transformation notes and citations recorded, no auto-publish; scans/media public display stays deferred / geo-only (decision 5).
- **Discovery and assistant:** public vs `geo`/owner search/citation/retrieval separation and assistant approved retrieval scope.
- **Host work order (decision 7A):** separate scoped botrunner work order for backend ingestion service/storage/`geo` gate/Caddy/secrets/assistant when that stage is reached; not part of translatechan repository PRs.
- **Deploy (decision 6A):** when ready, updated static site deploy is handled by the orchestrator/owner, not by this worker.
- Issue #141 stays open until the remaining layers are delivered and reviewed.
