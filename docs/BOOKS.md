# Book, translation, article and Chan Masters enrichment layer

This document records the separate provenance-labeled book layer added for issue #141 (suggested delivery order step 2: schemas, validators and read-only static surfaces). Public registration is **empty** until owner intake (step 1) supplies the OneDrive inventory/access method, public online sources, rights classifications and review policy. Deterministic synthetic fixtures in `scripts/test_books.py` exercise validation and rendering offline; no fixture is committed under `data/books/`.

## Current state

- `data/books/library.json` — schema `chanwiki.books_library.v1`, empty `books` and `related_reading` lists.
- `data/books/translations.json` — schema `chanwiki.books_translations.v1`, empty `translations` list.
- `data/books/articles.json` — schema `chanwiki.books_articles.v1`, empty `articles` list.
- `data/books/enrichments.json` — schema `chanwiki.books_enrichments.v1`, empty `enrichments` list.
- `scripts/validate_books.py` — offline validator run by `bin/gate`.
- `scripts/test_books.py` — fixture, negative-mutation and site-leakage tests run by `bin/gate`.
- `scripts/build_site.py` — renders `/books.html` (Book Library), `/articles.html` (Articles), reviewed+cleared article pages at `/articles/<id>.html`, and separate linkage sections on work and master pages. It also publishes public-safe filtered copies under `/data/books/*.json`.

The layer is separate from the CBETA witness corpus. Book, translation, article and enrichment material is never witness evidence, is never mixed into `data/corpus/`, never alters witness source text, and does not appear in witness exports. Existing corpus, manifest and curated data are unchanged.

## Source register and provenance

Every record in every layer requires an `id` (globally unique across the layer), `title`, `visibility` and a `provenance` object with the required source-register fields:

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

Implemented in `scripts/validate_books.py` and used by `scripts/build_site.py`:

- `is_public_visible(record)`: `visibility == "public"`.
- `is_public_content_allowed(record)`: public visibility **and** `rights.status == "cleared_public_display"` **and** `rights.public_display_permission is True` **and** `review.status == "reviewed"`.
- Non-cleared rights must have `public_display_permission: false`; cleared rights must have it `true`. Non-reviewed records must not carry `reviewed_date`.
- Public content only displays when `is_public_content_allowed` is true; otherwise metadata/link-only. Draft/unreviewed records are labeled not reviewed and not published, and their content fields are omitted.
- Public output (`dist/`) and public data copies (`/data/books/*.json`) filter to `public` visibility only and strip content fields (`excerpt`, segment `text`, `whole_work_text`, article `body`, enrichment `text`) when the content gate fails. Restricted records are omitted entirely.
- Validators reject public records that link/source a non-public book, translation or article, invalid work/unit/`lb` locators, unknown masters, missing source-register fields, fixture records without fixture markers, duplicate ids, or book-layer files/ids inside `data/corpus/`.

## Open owner items and next steps

These remain for the owner (from #141) and are not decided by this milestone:

- OneDrive location/access method and initial book inventory (no secrets in Git/issues/logs).
- Which books are public-display cleared, metadata/link-only, or `geo`/owner-only; recorded license/permission evidence.
- Preferred public online books and rights evidence.
- Who reviews translations/articles/enrichments, and whether machine drafts are shown labeled or held until review (this milestone fails closed: drafts are labeled and their content is not published).
- Public display of scans/media remains deferred/`geo`-only unless the owner rules otherwise.
- Backend ingestion service/storage/`geo` gate/assistant retrieval/search integration requires an approved botrunner host work order; this milestone is offline schemas, validators and read-only static surfaces only. Book/translation/article content is not yet included in search or assistant retrieval.
