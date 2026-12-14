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

## Extraction rule `chanwiki.extract.v1`

- Parse TEI body with Python `xml.etree.ElementTree`.
- `milestone unit="juan"` / `cb:juan` track the current fascicle; `head`, `mulu`, and `cb:jhead` set the current structural heading (consecutive duplicate heading text is collapsed).
- Emit units for body blocks: `p` (paragraph), `lg` (verse lines with `caesura`/`l` breaks), `byline`, and leaf `item`/`sp`/`entry` blocks. Container elements are walked in document order; no hand segmentation or speaker assignment.
- Clean display body text excludes `<note>` apparatus and `<rdg>` variant readings; `<app>` supplies `<lem>` as body text. `g` glyph characters are preserved. Whitespace is cleaned; verse line/caesura structure is preserved with line breaks.
- Primary witness locators use the work's canon edition label (`ed="T"` for T, `ed="X"` for X); other embedded edition `lb` labels (e.g. `R119`, `R142`) do not overwrite the primary range. An `lb` immediately preceding a block sets `lb_start`; the last primary `lb` encountered inside/at the block sets `lb_end`. One witness anomaly with non-lexical `lb` order is preserved (`x82n1571/u003212`: `0631c23..0631b08`).
- Normalized CJK is the CJK-ideograph-only projection of display text (CJK Unified Ideographs + Extensions/compatibility ranges; punctuation and whitespace removed).
- Each unit stores `id`, `type`, `juan`, `heading`, `text`, `normalized`, `lb_start`, `lb_end`, and a SHA-256 `digest` over those fields. Each work stores witness/path/source SHA-256/revision/extraction-rule/date and a SHA-256 `digest` over the work document.

## Parallel passages `chanwiki.parallels.v1`

- **Framing.** The parallel-passage layer surfaces textual evidence only: identical normalized-CJK character runs between units of different works, with locators and excerpts. An overlap may come from quotation, a shared source, liturgical formula, editorial recension, or coincidence; it does not assert derivation, direction of borrowing, or dependence. The layer is automatic and marked unverified.
- **Candidate discovery.** Units with normalized CJK length >= 30 are compared across works only (same-work pairs are excluded). Candidate positions are occurrences of the corpus's most frequent CJK characters whose cumulative frequency covers at least 1/8 of normalized characters (selected deterministically by descending character count, then code point). An 8-character shingle starts at each anchor position and is keyed by deterministic CRC32; an anchor shingle seen in more than 12 distinct works or more than 40 places is skipped as a common formula. Candidate hits are checked by exact shingle equality (guarding CRC32 collisions), then extended left and right to the maximal exact matching run. Runs of at least 30 normalized CJK characters are kept.
- **Bounds and non-exhaustiveness.** Candidate discovery is deterministic and bounded: it is seeded by anchor positions and capped shingle buckets, so some short or formulaic overlaps may be absent. The index is a discovery aid, not an exhaustive collation; readers verify each passage and its locator in the linked work pages.
- **Outputs.** `dist/index/parallels.json` (schema `chanwiki.parallels.v1`, `verified: false`) records `work_ids` in manifest order, the `method` thresholds, counts, and deterministically sorted entries `[work_index_1, unit_id_1, lb_start_1, lb_end_1, work_index_2, unit_id_2, lb_start_2, lb_end_2, overlap_chars]`. `dist/parallels.html` explains the method and thresholds and lists up to the 10 longest overlap entries per work with work/unit/lb links, excerpt up to 32 normalized CJK characters, and overlap length; each work page links to its section there. Neither the JSON nor the page contains hand-authored parallel claims.
- **Validation.** Gate checks the parallels index schema, unverified/non-derivation framing, method thresholds, manifest work order, entry shape, lb locators, inter-work pairing, minimum overlap, deterministic sort, known shared-passage fixture with locators (`t48n2007/u000058` vs `t48n2008/u000128`, the 48-character 一切無有真… run in T48n2007 lb 0343c29–0344a15 and T48n2008 lb 0360c28–0361a14), the surface contract, and build-summary byte/count consistency.

## Validation

`./bin/gate` verifies manifest completeness/decisions, corpus file set, provenance fields, unit/work digests, normalized CJK projection, lb formats, stats, extraction fixture behaviour, deterministic build, and site contracts (eight surfaces, Scope manifest browser counts and excluded reasons, provenance shown, curated counts, unverified auto indexes, compact `chanwiki.search.v3` metadata index plus contiguous work-range passage shards with normalized unit text and curated entries, query/ordering/shard-loading JS contract, `chanwiki.parallels.v1` index thresholds/locators/non-derivation framing, work-page navigation/target markup, citation/export files matching committed corpus JSON, canonical/Open Graph/JSON-LD metadata, reading controls, and curated cross-links).
