#!/usr/bin/env python3
"""Contract tests for the generated Chan Wiki static site."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site as bs  # noqa: E402
import validate_corpus as vc  # noqa: E402

MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
CURATED = ROOT / "data" / "curated"
CORPUS = ROOT / "data" / "corpus"
LB_RE = re.compile(r"^\d{4}[a-z]\d{2}$")
CJK_ONLY_RE = re.compile(r"[^\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3007\U00020000-\U0002fa1f]")
UNIT_FIELDS = ["work_id", "unit_id", "juan", "heading", "lb_start", "lb_end", "text"]
SURFACES = ["index.html", "works.html", "masters.html", "glossary.html", "gongan.html", "scope.html", "about.html"]
NAV_LABELS = ["Search", "Works", "Masters &amp; Lineage", "Glossary", "Gong&#x27;an", "Scope", "About &amp; Provenance"]


def check_v2_site_integration(errors: list[str]) -> None:
    """Build a one-work synthetic v2 site and check apparatus placement/rendering."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    entry = next(e for e in manifest["entries"] if e.get("included") and e["work_id"] == "t48n2005")
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        corpus_dir = td / "corpus"
        curated_dir = td / "curated"
        corpus_dir.mkdir()
        curated_dir.mkdir()
        work = json.loads((CORPUS / "t48n2005.json").read_text(encoding="utf-8"))
        work["schema"] = "chanwiki.work.v2"
        work["provenance"]["extraction_rule"] = "chanwiki.extract.v2"
        lb = work["units"][0]["lb_start"]
        work["notes"] = [
            {
                "unit_id": "u000001",
                "text": "合成注釋",
                "place": "inline",
                "n": "1",
                "lb_start": lb,
                "lb_end": lb,
            },
            {
                "unit_id": None,
                "text": "合成孤注",
                "place": "margin",
                "n": "2",
                "lb_start": lb,
                "lb_end": lb,
            },
        ]
        work["variants"] = [
            {
                "unit_id": "u000001",
                "lemma": "州",
                "reading": "合成異文",
                "witness": "R142",
                "lb_start": lb,
                "lb_end": lb,
            }
        ]
        work["stats"]["notes"] = len(work["notes"])
        work["stats"]["variants"] = len(work["variants"])
        work.pop("digest", None)
        work["digest"] = vc.work_digest(work)
        (corpus_dir / "t48n2005.json").write_text(
            json.dumps(work, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8"
        )
        fixture_manifest = {
            "schema": manifest["schema"],
            "release_date": manifest["release_date"],
            "source": manifest["source"],
            "counts": {
                "total": 1,
                "included": 1,
                "excluded": 0,
                "pending_owner_ruling": 0,
                "included_source_bytes": entry.get("source_size", 0),
            },
            "entries": [entry],
        }
        manifest_path = td / "manifest.json"
        manifest_path.write_text(json.dumps(fixture_manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        for name, value in [
            ("masters.json", []),
            ("glossary.json", []),
            ("gongan.json", []),
            ("aliases.json", {"works": []}),
        ]:
            (curated_dir / name).write_text(json.dumps(value), encoding="utf-8")
        out = td / "dist"
        old = (bs.MANIFEST, bs.CORPUS, bs.CURATED, sys.argv)
        try:
            bs.MANIFEST = manifest_path
            bs.CORPUS = corpus_dir
            bs.CURATED = curated_dir
            sys.argv = ["build_site.py", "--clean", "--out", str(out)]
            with contextlib.redirect_stdout(io.StringIO()):
                rc = bs.main()
        finally:
            bs.MANIFEST, bs.CORPUS, bs.CURATED, sys.argv = old
        if rc != 0:
            errors.append(f"synthetic v2 build returned {rc}")
            return
        page = (out / "works" / "t48n2005.html").read_text(encoding="utf-8")
        for needle in [
            '<details class="apparatus">',
            "<summary>Apparatus (2)</summary>",
            "合成注釋",
            "合成異文",
            "R142",
            f"lb {lb}",
            '<section class="work-apparatus">',
            "<summary>Apparatus (1)</summary>",
            "合成孤注",
        ]:
            if needle not in page:
                errors.append(f"synthetic v2 work page missing {needle!r}")
        unit_pos = page.find('id="u000001"')
        unit_app_pos = page.find('<details class="apparatus">')
        orphan_pos = page.find('<section class="work-apparatus">')
        if not (0 <= unit_pos < unit_app_pos < orphan_pos):
            errors.append("synthetic v2 page does not place per-unit apparatus after its unit and orphan apparatus in its section")
        search = (out / "assets" / "search-index.json").read_text(encoding="utf-8")
        for leaked in ("合成注釋", "合成異文", "合成孤注"):
            if leaked in search:
                errors.append(f"apparatus text leaked into search index: {leaked!r}")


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
    for needle in ["CBETA", manifest["source"]["revision"], manifest["source"]["owner_directive"], "chanwiki.extract.v2", "Committed corpus rule(s)", "collapsed by default"]:
        if needle not in ah:
            errors.append(f"about page missing {needle!r}")
    # Apparatus renderer: collapsed by default, escaped, with locators and witness.
    synth = bs.render_apparatus(
        [{"unit_id": "u000001", "text": "注<b>", "place": "inline", "n": "1", "lb_start": "0001a02", "lb_end": "0001a02"}],
        [{"unit_id": "u000001", "lemma": "州", "reading": "洲", "witness": "R142", "lb_start": "0001a03", "lb_end": "0001a03"}],
    )
    for needle in [
        '<details class="apparatus">',
        "<summary>Apparatus (2)</summary>",
        "注&lt;b&gt;",
        "lb 0001a02",
        "lb 0001a03",
        "R142",
    ]:
        if needle not in synth:
            errors.append(f"apparatus renderer missing {needle!r}")
    if " open" in synth or "注<b>" in synth:
        errors.append("apparatus renderer is open by default or leaves HTML unescaped")
    if bs.render_apparatus([], []) != "":
        errors.append("apparatus renderer emits markup for empty apparatus")
    check_v2_site_integration(errors)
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
    # Search index and JS contract.
    idx = json.loads((dist / "assets" / "search-index.json").read_text(encoding="utf-8"))
    if idx.get("schema") != "chanwiki.search.v2":
        errors.append("bad search index schema")
    work_ids = idx.get("work_ids", [])
    works = idx.get("works", [])
    headings = idx.get("headings", [])
    juans = idx.get("juans", [])
    curated = idx.get("curated", [])
    if set(work_ids) != expected_ids or len(work_ids) != len(expected_ids) or len(works) != len(work_ids):
        errors.append("search index works set differs from manifest")
    for w in works:
        for key in ("t", "a", "c", "d", "cat", "u", "al", "b", "m", "tz", "te"):
            if key not in w:
                errors.append(f"search work metadata missing {key}")
                break
    if not headings or not juans or not isinstance(curated, list):
        errors.append("search index missing compact tables or curated entries")
    for kind, expected_n in [("Master", len(masters)), ("Glossary", len(glossary)), ("Gong'an", len(gongan))]:
        if sum(1 for c in curated if c.get("k") == kind) != expected_n:
            errors.append(f"search index has wrong curated count for {kind}")
    summary = json.loads((dist / "build-summary.json").read_text(encoding="utf-8"))
    if len(idx.get("units", [])) != summary["units"]:
        errors.append("search index unit count differs from summary")
    unit_ids = set()
    phrase_found = False
    for u in idx.get("units", []):
        if not isinstance(u, list) or len(u) != 7:
            errors.append("search unit has wrong shape")
            break
        wi, uid, ji, hi, lb0, lb1, text = u
        if not isinstance(wi, int) or not (0 <= wi < len(work_ids)):
            errors.append(f"search unit unknown work index {wi}")
            break
        wid = work_ids[wi]
        if not isinstance(ji, int) or not (0 <= ji < len(juans)) or not isinstance(hi, int) or not (0 <= hi < len(headings)):
            errors.append(f"search unit invalid metadata index {wid}/{uid}")
            break
        if not re.match(r"^u\d{6}$", uid) or not text:
            errors.append(f"search unit invalid {wid}/{uid}")
            break
        if CJK_ONLY_RE.search(text):
            errors.append(f"search unit text not normalized {wid}/{uid}")
            break
        if not (LB_RE.match(lb0) and LB_RE.match(lb1)):
            errors.append(f"search unit invalid lb {wid}/{uid}")
            break
        if not isinstance(headings[hi], str) or not isinstance(juans[ji], str):
            errors.append("search unit bad strings")
            break
        unit_ids.add((wid, uid))
        if "本來面目" in text:
            phrase_found = True
    if not phrase_found:
        errors.append("expected phrase 本來面目 not found in search index")
    if len(unit_ids) != len(idx.get("units", [])):
        errors.append("search index has duplicate unit ids")
    js = (dist / "assets" / "app.js").read_text(encoding="utf-8")
    for needle in [
        "search-index.json", "filter-canon", "filter-dynasty", "filter-category", "filter-work",
        "normCJK", "works-table", "work-jump", "URLSearchParams", "history.replaceState",
        "data-more-group", "data-more-works", "Passages by work", "Curated matches", "curated",
        "applyLocationState();", "syncLocation();",
        'resultsEl.addEventListener("click"', 't.getAttribute("data-more-group")',
        't.getAttribute("data-more-works")', "state.groups[parseInt(mg, 10)]",
        "state.worksShown += WORKS_PAGE", "g.shown = Math.min(Math.min(g.hits.length, MAX_PER_WORK)",
        "scope-table", "scope-status", "filterScope", "copyText", "navigator.clipboard",
        "data-copy-target", "work-citation", "vertical-toggle", "font-larger",
        "theme-toggle", "chanwiki.theme", "pager-prev", "keydown", "showToast",
    ]:
        if needle not in js:
            errors.append(f"app.js missing {needle}")
    if "normCJK(u[6])" in js:
        errors.append("app.js still normalizes unit text at search time")
    if "u[6].indexOf(qNorm)" not in js:
        errors.append("app.js does not search pre-normalized unit text")
    css = (dist / "assets" / "style.css").read_text(encoding="utf-8")
    for needle in [".unit:target", ".passage-group", ".work-pager", ".toc", "details.apparatus {", ".citation-box", ".copy-toast", ".reading-tools", ".vertical-writing", 'html[data-theme="dark"]', 'html[data-font-size="4"]']:
        if needle not in css:
            errors.append(f"style.css missing {needle}")
    html_index = (dist / "index.html").read_text(encoding="utf-8")
    for needle in ['id="search-form"', 'id="search-q"', 'id="filter-canon"', 'id="filter-dynasty"', 'id="filter-category"', 'id="filter-work"', "/assets/app.js"]:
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
        f"OK site: {len(SURFACES)} surfaces + {len(pages)} work pages + search index "
        f"({len(idx['units'])} units) + curated layers + provenance"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
