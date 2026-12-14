# Provenance and extraction

## Upstream witnesses

- XML P5 repository: `https://github.com/cbeta-org/xml-p5`
- Pinned revision: `7a838f655fbcc8232caccf9c155857e658452779`
- CBETA metadata used to select works: `DILA-edu/cbeta-metadata` at `f111a72885a27656ebf033684279b13a2295338a`
- Scope: CBETA canons T47, T48, T51, and X; 1,349 catalogued works reviewed in `data/manifest/cbeta_chan_manifest.json`.
- Date of manifest decisions: 2026-12-14 (see per-work `reason_date`). Owner directive recorded 2026-12-14T21:04:24Z: “Feel free to include korean (like Collected Works of Korean Buddhism) and japanese as long as chan stays primary aspecially up until the 14th century”.

## Inclusion rules recorded in the manifest

- Included: Chan works within the 600–1400 period (CBETA Chan categories and the Chan histories in T51), later editions of pre-1400 masters, boundary-period/ later Chan histories and anthologies compiling earlier material, and Korean/Japanese Chan-primary works through the 14th century where present in CBETA.
- Excluded: non-Chan works by CBETA category/content; CBETA alternate/duplicate records (`alt`) whose content is not repeated; table-of-contents/preface-only fragments; post-1400 original Chan compositions, commentaries, regulations, and polemics outside the 600–1400 scope; later non-Chan-primary compilations (e.g. `X87n1622 朝鮮禪教考`).
- Every exclusion has an explicit dated reason; the manifest also records each included work's upstream path, byte size, source URL, and SHA-256.

## Extraction rule `chanwiki.extract.v2`

- Parse TEI body with Python `xml.etree.ElementTree`.
- `milestone unit="juan"` / `cb:juan` track the current fascicle; `head`, `mulu`, and `cb:jhead` set the current structural heading (consecutive duplicate heading text is collapsed).
- Emit units for body blocks: `p` (paragraph), `lg` (verse lines with `caesura`/`l` breaks), `byline`, and leaf `item`/`sp`/`entry` blocks. Container elements are walked in document order; no hand segmentation or speaker assignment.
- Clean display body text excludes `<note>` apparatus and `<rdg>` variant readings; `<app>` supplies `<lem>` as body text. `g` glyph characters are preserved. Whitespace is cleaned; verse line/caesura structure is preserved with line breaks.
- Apparatus is captured separately in work-level `notes` and `variants` arrays, never in clean display body text, normalized search text, or unit digests. Each apparatus entry carries `unit_id` (the emitted unit containing it, or `null` when outside a body block) and the primary `lb` locator range (`lb_start`, `lb_end`) at its occurrence.
  - `notes` entries record `text`, `place`, `n`, and locators for `<note>` elements.
  - `variants` entries record `lemma`, `reading`, `witness` (`wit` attribute), and locators for each `<app>/<rdg>` (one entry per reading) or standalone `<rdg>`; `lemma` is the `<lem>` text shared by the app's readings.
- Primary witness locators use the work's canon edition label (`ed="T"` for T, `ed="X"` for X); other embedded edition `lb` labels (e.g. `R119`, `R142`) do not overwrite the primary range. An `lb` immediately preceding a block sets `lb_start`; the last primary `lb` encountered inside/at the block sets `lb_end`. One witness anomaly with non-lexical `lb` order is preserved (`x82n1571/u003212`: `0631c23..0631b08`).
- Normalized CJK is the CJK-ideograph-only projection of display text (CJK Unified Ideographs + Extensions/compatibility ranges; punctuation and whitespace removed).
- Schema `chanwiki.work.v2` stores each unit with `id`, `type`, `juan`, `heading`, `text`, `normalized`, `lb_start`, `lb_end`, and a SHA-256 `digest` over those fields (unchanged from v1). Each work stores witness/path/source SHA-256/revision/extraction-rule/date, work-level `notes`/`variants`, and a SHA-256 `digest` over the work document (covering apparatus as well as units). `stats` records `notes` and `variants` counts.
- **Committed corpus status:** `data/corpus/` is still produced by `chanwiki.extract.v1` (`chanwiki.work.v1`, no `notes`/`variants` fields) because the pinned XML witness cache is not present on this host. The validator accepts both rule/schema pairs; deterministic re-extraction with `scripts/fetch_upstream.py` + `scripts/extract_corpus.py` is required to populate apparatus in committed corpus files (never hand-edit corpus JSON). Work pages render `notes`/`variants` collapsed by default whether the work is v1 (no apparatus) or v2.

## Curated-to-corpus locator map

`data/curated/corpus_links.json` (schema `chanwiki.curated_corpus_links.v1`, with `verified_date` recorded in the file) is the dated mapping layer between curated entries and the committed corpus. Every link records `target` (`gongan:<id>`, `glossary:<id>` or `master:<id>`), `work_id`, `unit_id`, the unit's `lb_start`/`lb_end` range, a matching `quote` drawn from the unit text, and a SHA-256 `quote_digest` over the normalized CJK projection of that quote. The map covers all 24 gong'an, 31 glossary terms and 60 master profiles (132 links across 114 corpus units); the glossary check also requires at least one linked unit to contain the entry's term. The map is hand-curated metadata layered beside the corpus; it does not modify `data/corpus/`.

## Validation

`./bin/gate` verifies manifest completeness/decisions, corpus file set, provenance fields, unit/work digests, normalized CJK projection, lb formats, stats, curated link locators/lb ranges/quotes/digests/coverage, v2 notes/variants shapes and locators (exercised by the extraction fixture and malformed-shape cases), extraction fixture behaviour (including apparatus separation with locators, orphan/standalone apparatus, digest coverage, and unchanged clean body), deterministic build, and site contracts (seven surfaces, Scope manifest browser counts and excluded reasons, provenance shown, curated counts, unverified auto indexes, compact `chanwiki.search.v3` metadata index plus contiguous work-range passage shards with normalized unit text and curated entries, query/ordering/shard-loading JS contract, work-page navigation/target markup, collapsed apparatus renderer and synthetic v2 apparatus page wiring, citation/export files matching committed corpus JSON, canonical/Open Graph/JSON-LD metadata, reading controls, curated inline deep links, and curated cross-links).
