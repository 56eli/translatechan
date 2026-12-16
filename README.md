# Chan Wiki

A minimal, provenance-first Classical Chinese Chan corpus (600–1400 CE) built mechanically from pinned [CBETA](https://www.cbeta.org/) XML P5 witnesses. It is generated as a read-only static site with client-side full-text search and is live on br1 at `https://chanwiki.duckdns.org` (see `docs/HOSTING.md`).

## What is here

- `data/manifest/cbeta_chan_manifest.json` — dated inclusion/exclusion manifest for all 1,349 works in CBETA T47/T48/T51/X. Every work has a dated reason; 266 works are included (54 T, 212 X). The manifest records the pinned upstream revision, metadata revision, source SHA-256 per work, and the owner directive on Korean/Japanese Chan-primary works.
- `data/corpus/<work_id>.json` — committed extracted corpus for every included work, keyed by lowercase CBETA id (e.g. `t48n2005`). Each work records clean display text, normalized CJK, `lb` locator range per unit, structural headings, witness/revision/rule/source-hash/work-digest provenance, and per-unit digests. Work-level `notes`/`variants` (extraction rule `chanwiki.extract.v2`) capture inline notes and structured CBETA back-matter apparatus separately, keyed to unit ids and primary `lb` locators.
- `data/curated/` — curated metadata: 78 master/lineage profiles (including 18 source-linked phase-1 additions), 31 glossary terms, 24 gong'an entries, aliases, `corpus_links.json` (the dated curated-to-corpus locator map: work id, unit id, `lb` range, matching quote and quote digest; 150 verified links across all 24 gong'an, 31 glossary entries and 78 masters), `attributions.json` (structured attribution layer for all 266 included works derived transparently from committed manifest bylines and pinned CBETA `work-info` contributors, preserving bylines and raw role tokens, mapping roles to a controlled vocabulary, keeping modern translations separate), and `lineage_sources.json` (structured CBETA witness locators, confidence, review status, resolved teacher edges, corrections, quarantined unsupported edges and open items for the curated lineage layer).
- `scripts/extract_corpus.py` — mechanical extraction rule `chanwiki.extract.v2` (Python stdlib).
- `scripts/build_attributions.py` — deterministic structured-attribution generator from committed manifest bylines plus pinned CBETA metadata `work-info/T.json` and `X.json` (not committed; metadata files are MIT, witness terms remain with the XML header).
- `scripts/build_site.py` — deterministic static-site generator (Python stdlib) producing eleven surfaces: the quiet Sanctuary home (`/`, with search one step away), Search (`/search.html`), Daily Reading (`/reading.html`), Works, Parallels, Masters & Lineage (including a deterministic interactive SVG lineage tree over the 78 curated profiles with teacher/disciple edges, school/era filters, keyboard focus, profile deep links, profile source-locator provenance, and an accessible table fallback), Glossary, Gong'an, Scope & Manifest, Ask the Library (`/assistant.html`), and About & Provenance. Work pages show their structured CBETA attribution layer (byline, controlled-role contributors, authority ids, explicit translation team where present, witness-attribution labels for traditional ascriptions); `/data/attributions.json` and `/data/lineage_sources.json` are also published as deterministic data copies. The Sanctuary home has no ads, popups, notifications, gamification, or engagement metrics. Client-side search is vanilla JS over pre-normalized metadata (`chanwiki.search.v3`) plus lazy passage shards by contiguous work range: query syntax supports quoted phrases, whitespace-separated AND terms, and `-term` exclusions; results group passages by work with ordering controls (relevance, work title, manifest order) and shareable URL query state including `sort`; no Node/npm, no framework, no external CDN. Work pages use a constrained serif reading column with juan/heading navigation, provenance after the text, target highlights, per-passage copy-citation on `lb` locators, collapsed apparatus notes/variant readings, work-level citation and per-work `.txt`/`.json` exports, optional reading controls (font size, line spacing, vertical text, dark mode, quiet reading, and keyboard shortcuts), and canonical/Open Graph/JSON-LD metadata. Daily Reading is a static deterministic 366-day cycle (`chanwiki.daily.v1`, `/index/daily.json`) selected locally from the calendar date with no cookies, stored reading state, or tracking (shared display preferences may use browser local storage). Parallel passages are computed offline into `/index/parallels.json` (`chanwiki.parallels.v1`) and shown with locators and excerpts on the Parallels page, framed as textual evidence rather than claims of derivation. The Scope page makes every dated manifest inclusion/exclusion decision filterable, including excluded works. Curated gong'an, glossary and master entries show inline verified corpus passages with direct unit/`lb` links instead of generic search links. The optional assistant is a separate bounded backend module (`scripts/assistant_backend.py`, Python stdlib WSGI, not deployed) plus a static corpus ask box (`/assistant.html`) and collapsed work-page panel; it retrieves only public-library passages locally and deterministically, returns numbered references with work/unit/`lb` links, keeps conversation in browser-tab session storage, enforces the owner-approved 2026-12-16 daily request/token ceilings and per-client limits (UTC daily reset, configurable), stays off unless the owner enables it with a kill switch, and remains disabled until the deferred host work order is approved and deployed; see `docs/ASSISTANT.md`. The static reading site degrades gracefully when the backend is unavailable.
- `scripts/assistant_backend.py`, `docs/ASSISTANT.md`, `docs/assistant-config.example.json` — offline design and first bounded assistant backend slice (status/ask, public-library-only retrieval, numbered references, ephemeral prompts, owner-approved daily request/token ceilings and per-client limits with UTC reset, owner kill switch, owner reset), with no host change or deployment.
- `scripts/validate_manifest.py`, `scripts/validate_corpus.py`, `scripts/validate_curated_links.py`, `scripts/validate_curated_meta.py`, `scripts/test_extraction.py`, `scripts/test_assistant.py`, `scripts/test_site.py`, `bin/gate` — offline deterministic gates.
- `bin/deploy-chanwiki` — explicit deploy command (builds, gates, then syncs `dist/` to `/srv/chanwiki`).

Upstream XML is deliberately **not** committed. `scripts/fetch_upstream.py` fetches the pinned revision and verifies each file's SHA-256 against the manifest before extraction.

## Commands

```bash
# Offline verification: manifest, corpus digests/provenance, extraction fixture, build, site contract.
./bin/gate

# Build the static site into dist/ (git-ignored).
python3 scripts/build_site.py --clean --out dist

# Optional: fetch upstream witnesses into a local cache and re-extract deterministically.
python3 scripts/fetch_upstream.py --cache ~/.cache/chanwiki/cbeta-xml
python3 scripts/extract_corpus.py --xml-cache ~/.cache/chanwiki/cbeta-xml --out data/corpus
python3 scripts/extract_corpus.py --xml-cache ~/.cache/chanwiki/cbeta-xml --check

# Optional: rebuild the structured attribution layer from pinned CBETA metadata work-info files.
python3 scripts/build_attributions.py --metadata-dir ~/.cache/chanwiki/cbeta-meta

# Explicit deploy to the dedicated br1 static directory (requires the approved host setup).
./bin/deploy-chanwiki /srv/chanwiki
```

## Provenance model

- **Work key**: lowercase CBETA id (`t48n2005`); full CBETA id (`T48n2005`) is kept alongside.
- **Witness**: pinned `cbeta-org/xml-p5` revision `7a838f655fbcc8232caccf9c155857e658452779`; each work's XML path and SHA-256 are recorded.
- **Extraction rule**: `chanwiki.extract.v2`. CBETA structural headings (`head`/`mulu`/`cb:jhead`) set the heading; body blocks (`p`, `lg`, leaf list/dialogue/byline blocks) become units in document order. No hand segmentation or speaker invention. Apparatus `note`/`app`/`rdg` — inline in the body and in the structured `<back>` apparatus div (`<app from>`/`<to>` anchors resolved to the containing unit and primary `lb` locators) — are captured in work-level `notes`/`variants` and shown on work pages collapsed by default, while clean display body text and search exclude them. The committed corpus records `chanwiki.extract.v2` for all 266 works, matching a fresh extraction from the pinned witness cache.
- **Per unit**: clean display text, normalized CJK, `juan`, heading, `lb_start`/`lb_end` range, digest. Apparatus entries carry `unit_id`/`lb_start`/`lb_end` and are covered by the work digest. One preserved witness anomaly has non-lexical `lb` order (`x82n1571/u003212`).
- **Parallel passages**: `chanwiki.parallels.v1` finds deterministic exact normalized-CJK overlaps of 30+ characters between different works, seeded by anchored 8-character shingles and bounded by documented caps; it is marked unverified and is textual evidence only, not a claim of derivation. See `docs/PROVENANCE.md`.
- **Curated attribution and lineage provenance**: `data/curated/attributions.json` (`chanwiki.curated_attributions.v1`) mirrors CBETA bylines and contributor authority entries for all 266 included works (249 bylines, 17 blank bylines preserved as null), maps raw Chinese role tokens to `translator`, `compiler`, `recorder`, `editor`, `author`, `commentator`, `verifier`, and keeps modern translations out of the layer. `data/curated/lineage_sources.json` (`chanwiki.curated_lineage_sources.v1`) records verified corpus unit/`lb` locators and confidence for the curated lineage changes, including traditional-lineage labels and the open `touzi_yiqing` indirect-transmission question.
- **Retired vocabulary**: old W1 collation-status / R-A / R-B taxonomy, hand retellings, AI English, translation matrix, and placeholder surfaces are not part of the new corpus or site; git history keeps them.

## Translations

No translations are included in this release. The site keeps witness text, structural extraction, and curated metadata in separate layers so a future translation layer can be added later without changing the source text; that option is intentionally left open and unscheduled.

## Hosting

The site is served by the existing Caddy edge on br1 with a read-only static directory and a `chanwiki` DuckDNS label. No new container is added. The host change is tracked as a botrunner work order; see `docs/HOSTING.md`. GitHub Pages is retired.
