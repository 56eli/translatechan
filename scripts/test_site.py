#!/usr/bin/env python3
"""Contract tests for the generated Chan Wiki static site."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
CURATED = ROOT / "data" / "curated"
CORPUS = ROOT / "data" / "corpus"
LB_RE = re.compile(r"^\d{4}[a-z]\d{2}$")
CJK_ONLY_RE = re.compile(r"[^\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3007\U00020000-\U0002fa1f]")
UNIT_FIELDS = ["work_id", "unit_id", "juan", "heading", "lb_start", "lb_end", "text"]
SURFACES = ["index.html", "works.html", "masters.html", "glossary.html", "gongan.html", "scope.html", "about.html"]
NAV_LABELS = ["Search", "Works", "Masters &amp; Lineage", "Glossary", "Gong&#x27;an", "Scope", "About &amp; Provenance"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dist", type=Path, default=ROOT / "dist")
    args = ap.parse_args()
    dist: Path = args.dist
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    included = [e for e in manifest["entries"] if e.get("included")]
    expected_ids = {e["work_id"] for e in included}
    errors = []

    for f in SURFACES:
        if not (dist / f).exists():
            errors.append(f"missing page {f}")
    for f in SURFACES:
        p = dist / f
        if not p.exists():
            continue
        s = p.read_text(encoding="utf-8")
        for label in NAV_LABELS:
            if label not in s:
                errors.append(f"{f}: missing nav label {label}")
        for needle in ['rel="canonical"', 'property="og:title"', 'property="og:url"', 'id="theme-toggle"', 'id="copy-toast"', 'type="application/ld+json"']:
            if needle not in s:
                errors.append(f"{f}: missing shared metadata/control {needle}")
        for banned in ["Gallery", "Account", "Fake Chan Factory", "translation matrix", "BookStack"]:
            if banned.lower() in s.lower():
                errors.append(f"{f}: banned retired surface/text {banned!r}")
    # Work pages.
    pages = {p.stem for p in (dist / "works").glob("*.html")}
    if pages != expected_ids:
        errors.append(f"work page set differs: missing={sorted(expected_ids-pages)[:5]} extra={sorted(pages-expected_ids)[:5]}")
    sample = "t48n2005"
    sp = dist / "works" / f"{sample}.html"
    if sp.exists():
        s = sp.read_text(encoding="utf-8")
        w = json.loads((CORPUS / f"{sample}.json").read_text(encoding="utf-8"))
        for needle in [
            "無門關",
            w["digest"],
            w["provenance"]["source_revision"],
            w["provenance"]["source_sha256"],
            w["provenance"]["extraction_rule"],
            w["inclusion_reason"],
            'id="u000001"',
            f'id="lb-{w["units"][0]["lb_start"]}"',
            'lang="zh-Hant"',
            'class="body-text" lang="zh-Hant"',
            'class="subtitle" lang="zh-Hant"',
            'class="work-actions"',
            'href="/?work=t48n2005"',
            'class="toc"',
            'id="work-jump"',
            'id="sec-1"',
            'class="work-pager"',
            'id="provenance"',
            'class="reading-tools"',
            'id="font-smaller"',
            'id="font-larger"',
            'id="vertical-toggle"',
            'id="cite"',
            'id="work-citation"',
            '/export/works/t48n2005.txt',
            '/export/works/t48n2005.json',
            'data-canonical="https://chanwiki.duckdns.org/works/t48n2005.html"',
            'rel="canonical" href="https://chanwiki.duckdns.org/works/t48n2005.html"',
            'property="og:type" content="article"',
            'type="application/ld+json"',
        ]:
            if needle not in s:
                errors.append(f"sample work page missing {needle!r}")
        if s.find('<div class="body-text"') > s.find('id="provenance"'):
            errors.append("sample work page provenance appears before body text")
        if "Gallery" in s:
            errors.append("sample work page contains Gallery")
    # A multi-juan work exposes juan headings, jump-menu targets, and pager links.
    multi = dist / "works" / "t47n1987b.html"
    if not multi.exists():
        errors.append("missing multi-juan sample work page t47n1987b.html")
    else:
        ms = multi.read_text(encoding="utf-8")
        for needle in [
            'class="juan-heading"',
            'id="juan-1"',
            'id="juan-2"',
            'value="#juan-1"',
            'value="#juan-2"',
            'class="work-pager"',
            'class="pager-prev"',
            'class="pager-next"',
        ]:
            if needle not in ms:
                errors.append(f"multi-juan work page missing {needle!r}")
    # Works listing.
    works_html = (dist / "works.html").read_text(encoding="utf-8")
    for title in ["無門關", "景德傳燈錄", "祖堂集" if "祖堂集" in works_html else "五燈會元"]:
        if title not in works_html:
            errors.append(f"works page missing {title}")
    # Curated surfaces.
    masters = json.loads((CURATED / "masters.json").read_text(encoding="utf-8"))
    glossary = json.loads((CURATED / "glossary.json").read_text(encoding="utf-8"))
    gongan = json.loads((CURATED / "gongan.json").read_text(encoding="utf-8"))
    mh = (dist / "masters.html").read_text(encoding="utf-8")
    if f"{len(masters)} curated" not in mh:
        errors.append("masters page does not state curated count")
    if "unverified" not in mh.lower() or "Automatic corpus-derived person index" not in mh:
        errors.append("masters page missing unverified automatic index disclosure")
    if masters[0]["name_zh"] not in mh:
        errors.append("masters page missing curated master")
    if 'href="/masters.html#master-prajnatara"' not in mh or 'href="/masters.html#master-huike"' not in mh:
        errors.append("masters page missing teacher/disciple profile links")
    if 'href="/masters.html#master-daoyu"' in mh:
        errors.append("masters page links daoyu although no profile exists")
    gh = (dist / "glossary.html").read_text(encoding="utf-8")
    if f"{len(glossary)} curated" not in gh or glossary[0]["term"] not in gh:
        errors.append("glossary page missing curated content/count")
    if "Search this term in the corpus" not in gh or 'href="/?q=' not in gh:
        errors.append("glossary page missing corpus search links")
    gnh = (dist / "gongan.html").read_text(encoding="utf-8")
    if f"{len(gongan)} curated" not in gnh or gongan[0]["title_zh"] not in gnh:
        errors.append("gongan page missing curated content/count")
    if "Search this work" not in gnh or 'href="/?work=' not in gnh:
        errors.append("gongan page missing search-this-work links")
    ah = (dist / "about.html").read_text(encoding="utf-8")
    for needle in ["CBETA", manifest["source"]["revision"], manifest["source"]["owner_directive"], "chanwiki.extract.v1"]:
        if needle not in ah:
            errors.append(f"about page missing {needle!r}")
    # Per-work exports.
    for ext in ("txt", "json"):
        if not (dist / "export" / "works" / f"{sample}.{ext}").exists():
            errors.append(f"missing work export {sample}.{ext}")
    if (dist / "export" / "works" / f"{sample}.txt").exists():
        txt = (dist / "export" / "works" / f"{sample}.txt").read_text(encoding="utf-8")
        for needle in ["無門關", "CBETA T48n2005", "u000001", "lb 0292a27", "https://chanwiki.duckdns.org/works/t48n2005.html"]:
            if needle not in txt:
                errors.append(f"work text export missing {needle!r}")
    if (dist / "export" / "works" / f"{sample}.json").exists():
        exported = json.loads((dist / "export" / "works" / f"{sample}.json").read_text(encoding="utf-8"))
        corpus_doc = json.loads((CORPUS / f"{sample}.json").read_text(encoding="utf-8"))
        if exported != corpus_doc:
            errors.append("work JSON export differs from committed corpus JSON")
    # Scope / manifest surface.
    if not (dist / "scope.html").exists():
        sh = ""
    else:
        sh = (dist / "scope.html").read_text(encoding="utf-8")
        for needle in [
            'id="scope-table"', 'id="scope-q"', 'id="scope-decision"', 'id="scope-canon"', 'id="scope-status"',
            f'{manifest["counts"]["total"]:,}', f'{manifest["counts"]["included"]:,}', f'{manifest["counts"]["excluded"]:,}',
            manifest["source"]["owner_directive"], 'href="/data/manifest.json"', 'href="/works/t48n2005.html"',
            'T47n1957', 'non-Chan work in T47 by CBETA category',
        ]:
            if needle not in sh:
                errors.append(f"scope page missing {needle!r}")
        if sh:
            if sh.count('<tr data-decision="include"') != manifest["counts"]["included"]:
                errors.append("scope page included row count differs from manifest")
            if sh.count('<tr data-decision="exclude"') != manifest["counts"]["excluded"]:
                errors.append("scope page excluded row count differs from manifest")
            if sh.count('href="/works/') != manifest["counts"]["included"]:
                errors.append("scope page included-work link count differs from manifest")
    # Translations stance is documented.
    about_html = (dist / "about.html").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    if "No translations are included in this release" not in about_html:
        errors.append("about page missing translations stance")
    if "future translation layer" not in readme:
        errors.append("README missing future translation stance")
    # Search metadata index, passage shards, and JS contract.
    meta_path = dist / "assets" / "search-index.json"
    idx = json.loads(meta_path.read_text(encoding="utf-8"))
    if idx.get("schema") != "chanwiki.search.v3":
        errors.append("bad search meta schema")
    if "units" in idx:
        errors.append("search metadata index still embeds passage units")
    work_ids = idx.get("work_ids", [])
    works = idx.get("works", [])
    headings = idx.get("headings", [])
    juans = idx.get("juans", [])
    curated = idx.get("curated", [])
    shards = idx.get("shards", [])
    work_shards = idx.get("work_shards", [])
    if set(work_ids) != expected_ids or len(work_ids) != len(expected_ids) or len(works) != len(work_ids):
        errors.append("search index works set differs from manifest")
    for w in works:
        for key in ("t", "a", "c", "d", "cat", "u", "al", "b", "m", "tz", "te"):
            if key not in w:
                errors.append(f"search work metadata missing {key}")
                break
    if not headings or not juans or not isinstance(curated, list):
        errors.append("search metadata missing compact tables or curated entries")
    for kind, expected_n in [("Master", len(masters)), ("Glossary", len(glossary)), ("Gong'an", len(gongan))]:
        if sum(1 for c in curated if c.get("k") == kind) != expected_n:
            errors.append(f"search metadata has wrong curated count for {kind}")
    meta_size = meta_path.stat().st_size
    if meta_size > 1_500_000:
        errors.append(f"search metadata too large for metadata-first loading ({meta_size} bytes)")
    if not shards or len(work_shards) != len(work_ids):
        errors.append("search metadata missing shards or work_shards mapping")
    summary = json.loads((dist / "build-summary.json").read_text(encoding="utf-8"))
    unit_ids = set()
    phrase_found = False
    shard_total_units = 0
    shard_total_bytes = 0
    shard_max_bytes = 0
    prev_end = 0
    units_complete = True
    for si, sh in enumerate(shards):
        if not isinstance(sh, dict) or sh.get("id") != f"s{si:02d}":
            errors.append("search shard id/order mismatch")
            units_complete = False
            break
        url = sh.get("url", "")
        if not re.match(r"^/assets/search-shards/s\d{2}\.json$", url):
            errors.append(f"search shard bad url {url!r}")
            units_complete = False
            continue
        sp = dist / url.lstrip("/")
        if not sp.exists():
            errors.append(f"search shard missing {url}")
            units_complete = False
            continue
        shard_size = sp.stat().st_size
        shard_total_bytes += shard_size
        shard_max_bytes = max(shard_max_bytes, shard_size)
        if shard_size != sh.get("bytes"):
            errors.append(f"search shard {url} byte size mismatch")
        if shard_size > 4_500_000:
            errors.append(f"search shard {url} too large ({shard_size} bytes)")
        sd = json.loads(sp.read_text(encoding="utf-8"))
        if sd.get("schema") != "chanwiki.search_shard.v1" or sd.get("shard") != sh.get("id"):
            errors.append(f"search shard {url} bad schema or id")
        ws, we = sh.get("work_start"), sh.get("work_end")
        if not (isinstance(ws, int) and isinstance(we, int) and ws == prev_end and we > ws and we <= len(work_ids)):
            errors.append(f"search shard {url} work range invalid or non-contiguous")
            units_complete = False
            continue
        prev_end = we
        if sh.get("works") != we - ws:
            errors.append(f"search shard {url} work count mismatch")
        if len(work_shards) == len(work_ids):
            for wi in range(ws, we):
                if work_shards[wi] != si:
                    errors.append(f"search work_shards mapping wrong at {work_ids[wi]}")
                    break
        units = sd.get("units", [])
        if sh.get("units") != len(units):
            errors.append(f"search shard {url} unit count mismatch")
        for u in units:
            if not isinstance(u, list) or len(u) != 7:
                errors.append(f"search shard {url} unit has wrong shape")
                units_complete = False
                break
            wi, uid, ji, hi, lb0, lb1, text = u
            if not isinstance(wi, int) or not (ws <= wi < we):
                errors.append(f"search shard {url} unit work index {wi} outside its work range")
                units_complete = False
                break
            wid = work_ids[wi]
            if not isinstance(ji, int) or not (0 <= ji < len(juans)) or not isinstance(hi, int) or not (0 <= hi < len(headings)):
                errors.append(f"search unit invalid metadata index {wid}/{uid}")
                units_complete = False
                break
            if not re.match(r"^u\d{6}$", uid) or not text:
                errors.append(f"search unit invalid {wid}/{uid}")
                units_complete = False
                break
            if CJK_ONLY_RE.search(text):
                errors.append(f"search unit text not normalized {wid}/{uid}")
                units_complete = False
                break
            if not (LB_RE.match(lb0) and LB_RE.match(lb1)):
                errors.append(f"search unit invalid lb {wid}/{uid}")
                units_complete = False
                break
            if not isinstance(headings[hi], str) or not isinstance(juans[ji], str):
                errors.append("search unit bad strings")
                units_complete = False
                break
            unit_ids.add((wid, uid))
            if "本來面目" in text:
                phrase_found = True
        shard_total_units += len(units)
    if prev_end != len(work_ids):
        errors.append("search shards do not cover all works")
    if shard_total_units != summary["units"] or shard_total_units != idx.get("totals", {}).get("units"):
        errors.append("search shard unit count differs from summary/metadata totals")
    if units_complete and len(unit_ids) != shard_total_units:
        errors.append("search shards have duplicate unit ids")
    if not phrase_found:
        errors.append("expected phrase 本來面目 not found in search shards")
    if summary.get("search_meta_bytes") != meta_size:
        errors.append("build summary search_meta_bytes differs from metadata file size")
    if summary.get("search_shard_bytes") != shard_total_bytes:
        errors.append("build summary search_shard_bytes differs from shard sizes")
    if summary.get("search_shards") != len(shards):
        errors.append("build summary search_shards differs from metadata shard count")
    if summary.get("search_shard_max_bytes") != shard_max_bytes:
        errors.append("build summary search_shard_max_bytes differs from largest shard")
    if summary.get("search_index_bytes") != meta_size + shard_total_bytes:
        errors.append("build summary search_index_bytes differs from metadata plus shards")
    if meta_size * 10 >= shard_total_bytes:
        errors.append("search metadata is not substantially lighter than passage shards")
    js = (dist / "assets" / "app.js").read_text(encoding="utf-8")
    for needle in [
        "search-index.json", "filter-canon", "filter-dynasty", "filter-category", "filter-work",
        "sort-order", "normCJK", "works-table", "work-jump", "URLSearchParams", "history.replaceState",
        "data-more-group", "data-more-works", "Passages by work", "Curated matches", "curated",
        "applyLocationState();", "syncLocation();",
        'resultsEl.addEventListener("click"', 't.getAttribute("data-more-group")',
        't.getAttribute("data-more-works")', "state.groups[parseInt(mg, 10)]",
        "state.worksShown += WORKS_PAGE", "g.shown = Math.min(Math.min(g.hits.length, MAX_PER_WORK)",
        "function parseQuery", "phrase", "excluded", "includeNorms", "excludeNorms",
        "function unitMatches", "function queryMatchesHays", "withMark(u[6], parsed.includeNorms",
        "p.get(\"sort\")", "p.set(\"sort\"", "currentOrder", "compareWorkMatches",
        "index.work_shards", "index.shards", "function loadShard", "function neededShardIndices",
        "Promise.all(", "shardStates", "passagesLoading", "searchSeq",
        "scope-table", "scope-status", "filterScope", "copyText", "navigator.clipboard",
        "data-copy-target", "work-citation", "vertical-toggle", "font-larger",
        "theme-toggle", "chanwiki.theme", "pager-prev", "keydown", "showToast",
    ]:
        if needle not in js:
            errors.append(f"app.js missing {needle}")
    if "normCJK(u[6])" in js or "u[6].indexOf(qNorm)" in js:
        errors.append("app.js still normalizes unit text at search time")
    if "index.units" in js:
        errors.append("app.js still expects whole units in the metadata index")
    css = (dist / "assets" / "style.css").read_text(encoding="utf-8")
    for needle in [".unit:target", ".passage-group", ".work-pager", ".toc", ".citation-box", ".copy-toast", ".reading-tools", ".vertical-writing", 'html[data-theme="dark"]', 'html[data-font-size="4"]']:
        if needle not in css:
            errors.append(f"style.css missing {needle}")
    html_index = (dist / "index.html").read_text(encoding="utf-8")
    for needle in ['id="search-form"', 'id="search-q"', 'id="filter-canon"', 'id="filter-dynasty"', 'id="filter-category"', 'id="filter-work"', 'id="sort-order"', "quoted phrases", "/assets/app.js"]:
        if needle not in html_index:
            errors.append(f"index.html missing {needle}")
    # Automatic indexes are explicitly marked unverified.
    for name in ["people.json", "works.json"]:
        d = json.loads((dist / "index" / name).read_text(encoding="utf-8"))
        if d.get("verified") is not False or "unverified" not in d.get("note", "").lower():
            errors.append(f"index/{name} not marked unverified")
    if not (dist / "data" / "manifest.json").exists():
        errors.append("manifest copy missing from site")
    if "https://chanwiki.duckdns.org" not in (dist / "sitemap.xml").read_text(encoding="utf-8"):
        errors.append("sitemap missing chanwiki domain")
    if errors:
        print("SITE CONTRACT FAILED", file=sys.stderr)
        for x in errors[:50]:
            print(" -", x, file=sys.stderr)
        return 1
    print(
        f"OK site: {len(SURFACES)} surfaces + {len(pages)} work pages + search metadata "
        f"+ {len(shards)} passage shards ({shard_total_units} units) + curated layers + provenance"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
