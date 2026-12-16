# AGENTS.md — Chan Wiki working rules

## Core invariants

1. **Provenance first.** The canonical corpus is the committed `data/corpus/<work_id>.json` extracted mechanically from the pinned CBETA XML P5 witness set recorded in `data/manifest/cbeta_chan_manifest.json`. Never hand-edit extracted corpus JSON; change the manifest/extraction rule and re-extract deterministically.
2. **Upstream XML stays out of Git.** Fetch pinned witnesses with `scripts/fetch_upstream.py` (SHA-256 verified against the manifest) into a local cache. Do not fetch live upstream content during `bin/gate` or `scripts/build_site.py`.
3. **Dated manifest decisions.** Every work in scope has a dated inclusion or exclusion reason. Ambiguous/boundary cases need the owner's explicit ruling recorded in the manifest with a UTC timestamp and verbatim quote. Keep the owner directive on Korean/Japanese Chan-primary works through the 14th century.
4. **Unit model.** Use CBETA structural headings/paragraphs/verse blocks automatically (`chanwiki.extract.v2`). No hand-invented speaker/dialogue splitting. Clean body display by default; apparatus notes and variant readings are captured separately with locators and shown collapsed by default, never mixed into clean body text or search.
5. **Deterministic gates.** `./bin/gate` is the offline verification entry point. It must stay green on the final head. Builds must be deterministic; no timestamps or network in generated site output.
6. **Zero-dependency runtime.** Site generator is Python stdlib + vanilla JS. No Node/npm, framework, external CDN, or new container.
7. **Host changes need the owner.** The Caddy mount/Caddyfile, DuckDNS label, `/srv/chanwiki`, and container changes are live-host changes: propose through the botrunner work order process and act only on the owner's express approval. Never restart `opencode-oc1.service`.
8. **Secrets.** Never print/copy tokens or `.env` values. DuckDNS labels cannot be created by the updater; the owner creates the `chanwiki` label in the DuckDNS panel.
9. **Curated layer vs automatic index.** `data/curated/` is curated metadata (masters/lineage 78, glossary 31, gong'an 24, aliases, structured CBETA attributions for 266 works, and lineage source locators). The corpus-derived person/work indexes are automatic and explicitly marked unverified.
10. **Docs current truth only.** `docs/HOSTING.md` records the hosting design/work-order state; update docs rather than stacking stale banners. Git history holds retired material.

## Workflow

- Branch + PR only; never push to `main`, never force-push. Commit as `oc1 <oc1@br1.local>`. Merge only with the owner's express permission for that PR.
- Use direct suites while iterating (`python3 scripts/validate_manifest.py`, etc.); gate once on the final head.
- Deploy command: `./bin/deploy-chanwiki` (explicit; builds, gates, syncs `dist/` to the dedicated br1 static directory). Deploy only after host setup is approved/applied.
