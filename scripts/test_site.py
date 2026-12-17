#!/usr/bin/env python3
"""Contract tests for the generated Chan Wiki static site."""
from __future__ import annotations

import argparse
import contextlib
import html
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
SURFACES = ["index.html", "search.html", "reading.html", "works.html", "books.html", "articles.html", "parallels.html", "masters.html", "glossary.html", "gongan.html", "scope.html", "assistant.html", "about.html"]
NAV_LABELS = ["Home", "Search", "Daily Reading", "Works", "Book Library", "Parallels", "Masters &amp; Lineage", "Glossary", "Gong&#x27;an", "Scope", "Ask", "About &amp; Provenance"]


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
        for name in ("masters.json", "glossary.json", "gongan.json", "aliases.json", "attributions.json", "lineage_sources.json"):
            (curated_dir / name).write_text((CURATED / name).read_text(encoding="utf-8"), encoding="utf-8")
        curated_links = []
        for kind, name, field in (
            ("master", "masters.json", "id"),
            ("glossary", "glossary.json", "id"),
            ("gongan", "gongan.json", "id"),
        ):
            for item in json.loads((curated_dir / name).read_text(encoding="utf-8")):
                curated_links.append({
                    "target": f"{kind}:{item[field]}",
                    "work_id": "t48n2005",
                    "unit_id": "u000001",
                    "lb_start": lb,
                    "lb_end": lb,
                    "quote": "合成引文",
                })
        (curated_dir / "corpus_links.json").write_text(
            json.dumps({
                "schema": "chanwiki.curated_corpus_links.v1",
                "verified_date": manifest["release_date"],
                "links": curated_links,
            }),
            encoding="utf-8",
        )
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
        search_dump = "\n".join(
            p.read_text(encoding="utf-8", errors="ignore")
            for p in (out / "assets").rglob("*.json")
        )
        for leaked in ("合成注釋", "合成異文", "合成孤注"):
            if leaked in search_dump:
                errors.append(f"apparatus text leaked into search assets: {leaked!r}")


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
        for needle in ['rel="canonical"', 'property="og:title"', 'property="og:url"', 'id="theme-toggle"', 'id="copy-toast"', 'type="application/ld+json"', 'name="chanwiki-assistant-api"', 'content="/assistant-api"']:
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
            'href="/search.html?work=t48n2005"',
            'href="/parallels.html#work-t48n2005"',
            'class="toc"',
            'id="work-jump"',
            'id="sec-1"',
            'class="work-pager"',
            'id="provenance"',
            'class="reading-tools"',
            'id="font-smaller"',
            'id="font-larger"',
            'id="line-height-toggle"',
            'id="vertical-toggle"',
            'id="quiet-toggle"',
            'id="quiet-exit"',
            'class="assistant-panel"',
            'data-assistant-panel',
            'data-assistant-work="t48n2005"',
            'id="assistant-form"',
            'id="assistant-question"',
            'id="assistant-status"',
            'id="assistant-log"',
            'id="assistant-clear"',
            'Ask about this work or passage (optional)',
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
            'class="juan-nav"',
            'href="#juan-1"',
            'href="#juan-2"',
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
    js_text = (dist / "assets" / "app.js").read_text(encoding="utf-8")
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
    # Interactive lineage tree: deterministic nodes/edges, filters, fallback table, keyboard hooks.
    master_by_id = {m["id"]: m for m in masters}
    teacher_edges = {(m["teacher"], m["id"]) for m in masters if m.get("teacher") in master_by_id}
    disciple_edges = {
        (m["id"], d)
        for m in masters
        for d in (m.get("disciples") or [])
        if d in master_by_id
    }
    if teacher_edges != disciple_edges:
        errors.append("masters.json teacher/disciples links are asymmetric")
    expected_edges = teacher_edges | disciple_edges
    parent_of = {b: a for a, b in expected_edges}
    def _depth(mid, stack=()):
        if mid in stack:
            raise ValueError("lineage cycle: " + " -> ".join(stack + (mid,)))
        parent = parent_of.get(mid)
        return 0 if parent is None else 1 + _depth(parent, stack + (mid,))
    try:
        depths = {m["id"]: _depth(m["id"]) for m in masters}
    except ValueError as exc:
        errors.append(f"masters.json lineage is not acyclic: {exc}")
        depths = {}
    if 'id="lineage-tree"' not in mh:
        errors.append("masters page missing lineage SVG tree")
    node_ids = re.findall(r'class="lineage-node"[^>]*data-id="([^"]+)"', mh)
    if len(node_ids) != len(masters) or set(node_ids) != set(master_by_id):
        errors.append(f"lineage tree nodes differ from curated masters ({len(node_ids)} vs {len(masters)})")
    transforms = re.findall(r'class="lineage-node"[^>]*transform="translate\(([^)]+)\)"', mh)
    if len(transforms) != len(masters) or len(set(transforms)) != len(masters):
        errors.append("lineage tree node layout is missing or overlapping")
    edge_pairs = set(re.findall(r'class="lineage-edge" data-from="([^"]+)" data-to="([^"]+)"', mh))
    if edge_pairs != expected_edges or mh.count('class="lineage-edge"') != len(expected_edges):
        errors.append(f"lineage tree edges differ from masters.json ({len(edge_pairs)} vs {len(expected_edges)})")
    if depths and max(depths.values()) != 23:
        errors.append(f"unexpected lineage tree max depth {max(depths.values())}")
    if ('punyamitra', 'prajnatara') not in expected_edges or ('tianhuang_daowu', 'longtan_chongxin') not in expected_edges:
        errors.append("masters.json missing resolved traditional-lineage teacher edges")
    if ('xueyan_huiman', 'wansong_xingxiu') not in expected_edges or ('changlu_chongxin', 'cishou_huaishen') not in expected_edges:
        errors.append("masters.json missing high-confidence teacher corrections/profiles")
    if ('shitou_xiqian', 'daowu_yuanzhi') in expected_edges:
        errors.append("masters.json still contains duplicate shitou_xiqian->daowu_yuanzhi edge")
    if ('zhaozhou_congshen', 'yanyang_shanzhao') in expected_edges or ('zhaozhou_congshen', 'guanzhu') in expected_edges:
        errors.append("masters.json still links unsupported Zhaozhou disciples")
    if ('zhaozhou_congshen', 'yanyang_zunzhe') not in expected_edges or ('caoshan_benji', 'jinfeng_congzhi') not in expected_edges:
        errors.append("masters.json missing corrected disciple profiles/edges")
    if any(d == 'shinchi_kakushin (transmitting to Japan)' for m in masters for d in (m.get('disciples') or [])):
        errors.append("masters.json still contains malformed shinchi_kakushin disciple id")
    for needle in ['id="lineage-school"', 'id="lineage-era"', 'id="lineage-reset"', 'id="lineage-status"', 'id="lineage-detail"', 'id="lineage-table"', 'id="lineage-data"']:
        if needle not in mh:
            errors.append(f"masters page missing lineage control/fallback {needle!r}")
    for opt in sorted({m["school"] for m in masters if m.get("school")}):
        eopt = html.escape(opt, quote=True)
        if f'<option value="{eopt}">{eopt}</option>' not in mh:
            errors.append(f"lineage school filter missing {opt!r}")
    for opt in sorted({m["era"] for m in masters if m.get("era")}):
        eopt = html.escape(opt, quote=True)
        if f'<option value="{eopt}">{eopt}</option>' not in mh:
            errors.append(f"lineage era filter missing {opt!r}")
    table_match = re.search(r'<table id="lineage-table">(.*?)</table>', mh, re.S)
    if not table_match:
        errors.append("masters page missing accessible lineage table")
    else:
        table_html = table_match.group(1)
        row_ids = re.findall(r'<tr data-id="([^"]+)"', table_html)
        if len(row_ids) != len(masters) or set(row_ids) != set(master_by_id):
            errors.append("lineage fallback table rows differ from curated masters")
        for mid in master_by_id:
            row_match = re.search(
                rf'<tr data-id="{re.escape(mid)}"[^>]*>(.*?)</tr>', table_html, re.S
            )
            if not row_match or f'href="/masters.html#master-{mid}"' not in row_match.group(1):
                errors.append(f"lineage fallback table row missing own profile link for {mid}")
                break
    js_start = js_text.find("// Masters page interactive lineage tree.")
    js_end = js_text.find("// Search page.", js_start)
    lineage_js = js_text[js_start:js_end] if js_start != -1 and js_end != -1 else ""
    if not lineage_js:
        errors.append("app.js missing lineage interaction block")
    for needle in [
        'document.getElementById("lineage-tree")', "lineage-school", "lineage-era",
        "lineage-detail", "lineage-data", 'classList.add("lineage-edge-active")',
        'classList.toggle("lineage-hidden"', 'setAttribute("aria-pressed", "true")',
        'n.addEventListener("focus"', 'n.addEventListener("keydown"', "mouseenter",
        'ev.key === "Escape"', "#master-", "lineage-selected",
    ]:
        if needle not in lineage_js:
            errors.append(f"app.js lineage block missing interaction {needle!r}")
    gh = (dist / "glossary.html").read_text(encoding="utf-8")
    if f"{len(glossary)} curated" not in gh or glossary[0]["term"] not in gh:
        errors.append("glossary page missing curated content/count")
    if "Search this term in the corpus" in gh or 'href="/?q=' in gh:
        errors.append("glossary page still has generic corpus search links")
    gnh = (dist / "gongan.html").read_text(encoding="utf-8")
    if f"{len(gongan)} curated" not in gnh or gongan[0]["title_zh"] not in gnh:
        errors.append("gongan page missing curated content/count")
    if "Search this work" in gnh or 'href="/?work=' in gnh:
        errors.append("gongan page still has generic work search links")
    # Curated-to-corpus deep links: every mapping appears inline on its surface,
    # points at a real unit anchor in a generated work page, and carries lb/quotes.
    links_doc = json.loads((CURATED / "corpus_links.json").read_text(encoding="utf-8"))
    if links_doc.get("schema") != "chanwiki.curated_corpus_links.v1" or not re.match(
        r"^\d{4}-\d{2}-\d{2}$", links_doc.get("verified_date", "")
    ):
        errors.append("curated links map missing schema or verified_date")
    curated_links = links_doc.get("links") or []
    surface_html = {"gongan": gnh, "glossary": gh, "master": mh}
    work_html: dict[str, str | None] = {}
    expected_link_counts = {"gongan": 0, "glossary": 0, "master": 0}
    expected_targets: dict[str, set[str]] = {"gongan": set(), "glossary": set(), "master": set()}
    for link in curated_links:
        target = link.get("target", "")
        if ":" not in target:
            errors.append(f"curated link has malformed target {target!r}")
            continue
        kind, tid = target.split(":", 1)
        if kind not in surface_html:
            errors.append(f"curated link has unknown target kind {target!r}")
            continue
        expected_link_counts[kind] += 1
        expected_targets[kind].add(tid)
        page_html = surface_html[kind]
        wid, uid = link["work_id"], link["unit_id"]
        href = f'/works/{wid}.html#{uid}'
        anchor = (
            f'<a class="corpus-locator" href="{href}" data-work-id="{wid}" '
            f'data-unit-id="{uid}" data-lb-start="{link["lb_start"]}" '
            f'data-lb-end="{link["lb_end"]}">'
        )
        quote = html.escape(link["quote"], quote=True)
        block = f'<blockquote class="curated-passage" lang="zh-Hant" cite="{href}">{quote}</blockquote>'
        # Confirm the target card (not just some card) carries this evidence.
        card_id = (
            f"gongan-{tid}" if kind == "gongan" else
            f"term-{tid}" if kind == "glossary" else
            f"master-{tid}"
        )
        card_match = re.search(
            rf'<article class="card[^"]*" id="{re.escape(card_id)}">(.*?)</article>',
            page_html,
            re.S,
        )
        if not card_match:
            errors.append(f"{kind} page missing card #{card_id}")
            continue
        card_html = card_match.group(1)
        if anchor not in card_html:
            errors.append(f"{kind} card {card_id} missing locator link for {wid}/{uid}")
        if block not in card_html:
            errors.append(f"{kind} card {card_id} missing inline matched passage for {wid}/{uid}")
        if wid not in work_html:
            wp = dist / "works" / f"{wid}.html"
            work_html[wid] = wp.read_text(encoding="utf-8") if wp.exists() else None
            if work_html[wid] is None:
                errors.append(f"curated link {target} points to missing work page {wid}.html")
        if work_html[wid] is not None:
            unit_re = re.compile(
                rf'id="{re.escape(uid)}" data-type="[^"]*" data-juan="[^"]*" '
                rf'data-lb-start="{re.escape(link["lb_start"])}" '
                rf'data-lb-end="{re.escape(link["lb_end"])}"'
            )
            if not unit_re.search(work_html[wid]):
                errors.append(
                    f"curated link {target}: unit anchor/lb for {wid}/{uid} missing from work page"
                )
    if len(curated_links) != sum(expected_link_counts.values()):
        errors.append("curated links map contains malformed entries")
    for kind, n in expected_link_counts.items():
        if not n:
            errors.append(f"curated links map has no {kind} links")
    for page_html, kind in ((gnh, "gongan"), (gh, "glossary"), (mh, "master")):
        if page_html.count('class="corpus-locator"') != expected_link_counts[kind]:
            errors.append(f"{kind} page corpus-locator count differs from map")
        if page_html.count('class="curated-links"') != len(expected_targets[kind]):
            errors.append(f"{kind} page curated-links count differs from mapped targets")
        if 'class="badge">curated map</span>' not in page_html:
            errors.append(f"{kind} page missing curated map label")
    ah = (dist / "about.html").read_text(encoding="utf-8")
    for needle in ["CBETA", manifest["source"]["revision"], manifest["source"]["owner_directive"], "chanwiki.extract.v2", "Committed corpus rule(s)", "collapsed by default"]:
        if needle not in ah:
            errors.append(f"about page missing {needle!r}")
    # Structured attribution layer and curated lineage provenance.
    attrs_doc = json.loads((CURATED / "attributions.json").read_text(encoding="utf-8"))
    lineage_doc = json.loads((CURATED / "lineage_sources.json").read_text(encoding="utf-8"))
    for name, doc in (("attributions.json", attrs_doc), ("lineage_sources.json", lineage_doc)):
        pub = dist / "data" / name
        if not pub.exists() or json.loads(pub.read_text(encoding="utf-8")) != doc:
            errors.append(f"public data copy {name} missing or differs from curated source")
    if attrs_doc.get("schema") != "chanwiki.curated_attributions.v1" or lineage_doc.get("schema") != "chanwiki.curated_lineage_sources.v1":
        errors.append("curated provenance schemas missing")
    for needle in ["Structured attribution layer", "Curated lineage provenance", str(attrs_doc["counts"]["contributions"]), "lineage_sources.json"]:
        if needle not in ah:
            errors.append(f"about page missing curated provenance text {needle!r}")
    # New curated master profiles and corrected/removed links.
    for mid in ("yangshan_huiji", "yongjia_xuanjue", "dazhu_huihai", "huqiu_shaolong",
                "tiantai_deshao", "xianglin_chengyuan", "yun_an_puyan", "wuzhun_shifan",
                "xueyan_huiman", "changlu_chongxin", "zhenjing_kewen", "dawei_guo",
                "punyamitra", "tianhuang_daowu", "heyu_guanghui", "dongshan_daoyan",
                "jinfeng_congzhi", "yanyang_zunzhe"):
        if f'id="master-{mid}"' not in mh:
            errors.append(f"masters page missing new curated profile {mid}")
        if f'href="/masters.html#master-{mid}"' not in mh:
            errors.append(f"masters page has no link to new curated profile {mid}")
    if 'id="master-jingfeng_congzhi"' in mh or 'master-jingfeng_congzhi' in mh:
        errors.append("masters page still renders legacy jingfeng_congzhi profile")
    for mid in ("cishou_huaishen", "wansong_xingxiu"):
        if f'id="master-{mid}"' in mh and re.search(rf'id="master-{mid}".*?source locators', mh, re.S) is None:
            errors.append(f"masters page missing source-locator provenance for {mid}")
    # Work-page attribution rendering: roles, authority ids, translation team, blank byline, traditional label.
    wa_checks = {
        "t47n1985": ['class="work-attribution"', "慧然", "<code>compiler</code>", "A001728", "[raw 集]"],
        "x63n1222": ["慧智", "<code>translator</code>", "[raw 傳譯]", "A001727", "明恂", "A000661"],
        "t48n2010": ["witness byline attribution", "僧璨", "A001601", "historical authorship is not asserted"],
        "t47n1994b": ["Blank byline in CBETA metadata"],
        "t48n2001": ["集成", "Additional CBETA authority entry", "宗法", "A000579"],
        "t48n2019a": ["知訥", "普照", "A001227", "normalized_variant"],
        "t48n2007": ["法海", "A011235"],
        "t48n2008": ["宗寶", "A000609"],
    }
    for wid, needles in wa_checks.items():
        wp = dist / "works" / f"{wid}.html"
        if not wp.exists():
            errors.append(f"work page missing for attribution check {wid}")
            continue
        wh = wp.read_text(encoding="utf-8")
        if 'class="work-attribution"' not in wh:
            errors.append(f"work page {wid} missing structured attribution block")
        for needle in needles:
            if needle not in wh:
                errors.append(f"work page {wid} attribution missing {needle!r}")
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
    # Translations stance and separate book library surface are documented.
    about_html = (dist / "about.html").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    if "No translations are included in this release" not in about_html:
        errors.append("about page missing translations stance")
    if "future translation layer" not in readme:
        errors.append("README missing future translation stance")
    # Book Library / Articles public registration is empty and renders its provenance/rights labels.
    books_html = (dist / "books.html").read_text(encoding="utf-8") if (dist / "books.html").exists() else ""
    for needle in [
        "Book Library", "separate, provenance-labeled", "never witness evidence",
        "metadata/link-only", "not reviewed; not published", "geo",
        "No book or reference records are registered yet",
        "No public translations are registered yet",
        "External related reading", "outside the library",
        'href="/articles.html"', 'href="/data/books/library.json"',
    ]:
        if needle not in books_html:
            errors.append(f"books.html missing {needle!r}")
    articles_html = (dist / "articles.html").read_text(encoding="utf-8") if (dist / "articles.html").exists() else ""
    for needle in [
        "Chan Wiki Articles", "ordinary reviewed pages", "distinct from mechanically extracted witness pages",
        "sources and review dates", "No Chan Wiki articles are registered yet",
        "agent drafts never auto-publish", "not published",
    ]:
        if needle not in articles_html:
            errors.append(f"articles.html missing {needle!r}")
    for name in ("library.json", "translations.json", "articles.json", "enrichments.json"):
        pub = dist / "data" / "books" / name
        src = ROOT / "data" / "books" / name
        if not pub.exists() or json.loads(pub.read_text(encoding="utf-8")) != json.loads(src.read_text(encoding="utf-8")):
            errors.append(f"public book data copy {name} missing or differs from empty source register")
    # The geo-only OneDrive intake register/listing are never published or leaked into dist.
    for name in ("intake.json", "intake-listing.json"):
        if (dist / "data" / "books" / name).exists():
            errors.append(f"geo-only book intake file {name} was published in dist")
    intake_path = ROOT / "data" / "books" / "intake.json"
    if intake_path.exists():
        intake_doc = json.loads(intake_path.read_text(encoding="utf-8"))
        intake_items = intake_doc.get("items", [])
        intake_ids = {item["id"] for item in intake_items if item.get("id")}
        intake_sources = {
            (item.get("provenance") or {}).get("source")
            for item in intake_items
            if (item.get("provenance") or {}).get("source")
        }
        leaked = None
        for p in dist.rglob("*"):
            if not p.is_file():
                continue
            raw_bytes = p.read_bytes()
            if b"onedrive_" not in raw_bytes and b"onedrive:books-folder-2026-12" not in raw_bytes:
                continue
            text = raw_bytes.decode("utf-8", errors="ignore")
            hit = set(re.findall(r"onedrive_[0-9a-f]{16}", text)) & intake_ids
            if hit:
                leaked = sorted(hit)[0]
                break
            for source in intake_sources:
                if source in text:
                    leaked = source
                    break
            if leaked:
                break
        if leaked:
            errors.append(f"geo-only intake value leaked into public dist: {leaked!r}")
    else:
        errors.append("committed data/books/intake.json missing")
    for needle in ["Book Library and translations layer", "data/books", "rights and visibility are fail-closed", "metadata/link-only"]:
        if needle.lower() not in about_html.lower():
            errors.append(f"about page missing book layer text {needle!r}")
    if ".book-layer" not in (dist / "assets" / "style.css").read_text(encoding="utf-8"):
        errors.append("style.css missing book layer styles")
    if "/books.html" not in (dist / "sitemap.xml").read_text(encoding="utf-8"):
        errors.append("sitemap missing books surface")
    if "/articles.html" not in (dist / "sitemap.xml").read_text(encoding="utf-8"):
        errors.append("sitemap missing articles surface")
    # Parallel passages index and surface.
    parallel_path = dist / "index" / "parallels.json"
    parallel_html = (dist / "parallels.html").read_text(encoding="utf-8") if (dist / "parallels.html").exists() else ""
    for needle in [
        "Parallel Passages", "textual evidence", "does not assert derivation",
        "chanwiki.parallels.v1", "unverified", "/index/parallels.json",
        f'id="work-{sample}"', "一切無有真不以見於真",
    ]:
        if needle not in parallel_html:
            errors.append(f"parallels page missing {needle!r}")
    if not parallel_path.exists():
        errors.append("missing parallels index index/parallels.json")
    else:
        pd = json.loads(parallel_path.read_text(encoding="utf-8"))
        if pd.get("schema") != "chanwiki.parallels.v1":
            errors.append("bad parallels index schema")
        if pd.get("verified") is not False or "unverified" not in pd.get("note", "").lower():
            errors.append("parallels index not marked unverified")
        if "derivation" not in pd.get("note", "").lower() or "does not assert" not in pd.get("note", "").lower():
            errors.append("parallels index missing non-derivation framing")
        pm = pd.get("method", {})
        expected_method = {
            "rule": "chanwiki.parallels.v1",
            "shingle_chars": 8,
            "min_overlap_chars": 30,
            "anchor_division": 8,
            "max_works_per_shingle": 12,
            "max_occurrences_per_shingle": 40,
            "excerpt_chars": 32,
        }
        for key, expected in expected_method.items():
            if pm.get(key) != expected:
                errors.append(f"parallels method {key} differs: {pm.get(key)!r} != {expected!r}")
        if not pm.get("anchor_chars"):
            errors.append("parallels method missing anchor_chars")
        min_overlap = pm.get("min_overlap_chars")
        ordered_expected = [e["work_id"] for e in included]
        if pd.get("work_ids") != ordered_expected:
            errors.append("parallels index work_ids differ from manifest order")
        p_entries = pd.get("entries", [])
        if not isinstance(p_entries, list) or not p_entries:
            errors.append("parallels index has no entries")
        if pd.get("counts", {}).get("entries") != len(p_entries):
            errors.append("parallels index counts.entries mismatch")
        sample_entry_found = False
        prev_key = None
        for entry in p_entries:
            if not isinstance(entry, list) or len(entry) != 9:
                errors.append("parallels entry has wrong shape")
                break
            w1, uid1, lb1a, lb1b, w2, uid2, lb2a, lb2b, overlap = entry
            if not (isinstance(w1, int) and isinstance(w2, int) and 0 <= w1 < len(ordered_expected) and 0 <= w2 < len(ordered_expected)):
                errors.append("parallels entry work index out of range")
                break
            if w1 == w2:
                errors.append("parallels entry pairs units from the same work")
                break
            if not (re.match(r"^u\d{6}$", uid1) and re.match(r"^u\d{6}$", uid2)):
                errors.append(f"parallels entry invalid unit id {uid1!r}/{uid2!r}")
                break
            if not (LB_RE.match(lb1a) and LB_RE.match(lb1b) and LB_RE.match(lb2a) and LB_RE.match(lb2b)):
                errors.append(f"parallels entry invalid lb locator for {ordered_expected[w1]}/{uid1}")
                break
            if not isinstance(overlap, int) or overlap < min_overlap:
                errors.append(f"parallels entry below min_overlap threshold: {overlap!r}")
                break
            key = (w1, w2, uid1, uid2, lb1a, lb1b, lb2a, lb2b, -overlap)
            if prev_key is not None and key < prev_key:
                errors.append("parallels index entries not deterministically sorted")
                break
            prev_key = key
            if ordered_expected[w1] == "t48n2007" and uid1 == "u000058" and ordered_expected[w2] == "t48n2008" and uid2 == "u000128":
                sample_entry_found = True
                if (lb1a, lb1b, lb2a, lb2b) != ("0343c29", "0344a15", "0360c28", "0361a14") or overlap != 48:
                    errors.append(f"known shared passage entry has wrong locator/length: {entry}")
        if not sample_entry_found:
            errors.append("known shared passage 一切無有真... (t48n2007/u000058 vs t48n2008/u000128) missing from parallels index")
        summary = json.loads((dist / "build-summary.json").read_text(encoding="utf-8"))
        if summary.get("parallel_entries") != len(p_entries) or summary.get("parallels_index_bytes") != parallel_path.stat().st_size:
            errors.append("build summary parallels counts/bytes mismatch")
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
        "line-height-toggle", "cycleLineHeight", "quiet-toggle", "quiet-exit",
        "quiet-reading", "applyQuiet", "data-daily-home", "data-daily-page",
        "/index/daily.json", "dailyDayOfYear", "data-daily-copy",
    ]:
        if needle not in js:
            errors.append(f"app.js missing {needle}")
    if "normCJK(u[6])" in js or "u[6].indexOf(qNorm)" in js:
        errors.append("app.js still normalizes unit text at search time")
    if "index.units" in js:
        errors.append("app.js still expects whole units in the metadata index")
    css = (dist / "assets" / "style.css").read_text(encoding="utf-8")
    for needle in [".unit:target", ".passage-group", ".work-pager", ".toc", "details.apparatus {", ".citation-box", ".copy-toast", ".reading-tools", ".vertical-writing", ".curated-links", ".curated-passage", 'html[data-theme="dark"]', 'html[data-font-size="4"]', ".lineage-node:focus", ".lineage-edge-active", ".lineage-tree-wrap", ".lineage-hidden", "--reading-font", "--reading-line-height", "--reading-measure", ".juan-nav", ".sanctuary", ".daily-reading", ".entrances", ".quiet-exit", "body.quiet-reading .site-header", 'html[data-line-height="1"]']:
        if needle not in css:
            errors.append(f"style.css missing {needle}")
    html_index = (dist / "index.html").read_text(encoding="utf-8")
    for needle in ['class="sanctuary"', 'id="home-search-form"', 'action="/search.html"', 'method="get"', 'name="q"', 'id="today-reading"', 'data-daily-home="1"', 'href="/reading.html"', 'href="/works.html"', 'href="/masters.html"', 'href="/about.html"']:
        if needle not in html_index:
            errors.append(f"index.html missing {needle}")
    if 'id="search-form"' in html_index or 'id="search-results"' in html_index:
        errors.append("index.html still hosts the search application instead of a quiet entrance")
    html_search = (dist / "search.html").read_text(encoding="utf-8")
    for needle in ['id="search-form"', 'id="search-q"', 'id="filter-canon"', 'id="filter-dynasty"', 'id="filter-category"', 'id="filter-work"', 'id="sort-order"', "quoted phrases", "/assets/app.js", 'action="/search.html"', 'name="q"']:
        if needle not in html_search:
            errors.append(f"search.html missing {needle}")
    html_reading = (dist / "reading.html").read_text(encoding="utf-8")
    for needle in ['id="daily-reading"', 'data-daily-page="1"', "Daily Reading", "chanwiki.daily.v1", "no reading state stored", "local storage", 'href="/works.html"']:
        if needle not in html_reading:
            errors.append(f"reading.html missing {needle}")
    # Deterministic daily reading index: fixed 366-day cycle of real corpus units.
    daily_path = dist / "index" / "daily.json"
    if not daily_path.exists():
        errors.append("missing daily reading index index/daily.json")
    else:
        dd = json.loads(daily_path.read_text(encoding="utf-8"))
        if dd.get("schema") != "chanwiki.daily.v1":
            errors.append("bad daily index schema")
        dm = dd.get("method", {})
        if dm.get("rule") != "chanwiki.daily.v1" or dm.get("cycle_days") != 366:
            errors.append("daily index method/rule mismatch")
        if "tracking" not in dd.get("note", "").lower() or "no reading state" not in dd.get("note", "").lower():
            errors.append("daily index note missing zero-tracking/no-state wording")
        d_entries = dd.get("entries", [])
        if dd.get("count") != len(d_entries) or len(d_entries) != 366:
            errors.append(f"daily index count differs from 366-day cycle ({len(d_entries)})")
        entries_by_work: dict[str, list[dict]] = {}
        seen_daily = set()
        for i, e in enumerate(d_entries, start=1):
            if e.get("day") != i:
                errors.append(f"daily entry day mismatch at index {i}")
                break
            for key in ("work_id", "title", "author", "cbeta_id", "unit_id", "juan", "heading", "lb_start", "lb_end", "text", "url"):
                if key not in e:
                    errors.append(f"daily entry day {i} missing {key}")
                    break
            else:
                pair = (e["work_id"], e["unit_id"])
                if pair in seen_daily:
                    errors.append(f"daily index repeats passage {pair}")
                    break
                seen_daily.add(pair)
                if e["url"] != f'/works/{e["work_id"]}.html#{e["unit_id"]}':
                    errors.append(f"daily entry day {i} has wrong url")
                    break
                if not (LB_RE.match(e["lb_start"]) and LB_RE.match(e["lb_end"])):
                    errors.append(f"daily entry day {i} has invalid lb")
                    break
                if not e["text"] or len(e["text"]) > 140:
                    errors.append(f"daily entry day {i} text length out of bounds")
                    break
                if not (dist / "works" / f'{e["work_id"]}.html').exists():
                    errors.append(f"daily entry day {i} points to missing work {e['work_id']}")
                    break
                entries_by_work.setdefault(e["work_id"], []).append(e)
        works_index_meta = {
            m["work_id"]: m
            for m in json.loads((dist / "index" / "works.json").read_text(encoding="utf-8"))["entries"]
        }
        for wid, items in entries_by_work.items():
            wp = CORPUS / f"{wid}.json"
            if not wp.exists():
                errors.append(f"daily index references non-corpus work {wid}")
                continue
            work_doc = json.loads(wp.read_text(encoding="utf-8"))
            units_by_id = {u["id"]: u for u in work_doc["units"]}
            meta = works_index_meta.get(wid, {})
            for e in items:
                u = units_by_id.get(e["unit_id"])
                if u is None:
                    errors.append(f"daily entry {wid}/{e['unit_id']} missing from corpus")
                    continue
                if (u["text"], u["lb_start"], u["lb_end"], u["juan"] or "", u["heading"] or "") != (e["text"], e["lb_start"], e["lb_end"], e["juan"] or "", e["heading"] or ""):
                    errors.append(f"daily entry {wid}/{e['unit_id']} differs from corpus")
                if e["title"] != work_doc["title"] or e["cbeta_id"] != work_doc["cbeta_id"] or e["author"] != (work_doc["author"] or ""):
                    errors.append(f"daily entry {wid}/{e['unit_id']} metadata differs from corpus")
                if meta and (e["title"] != meta.get("title") or e["cbeta_id"] != meta.get("cbeta_id")):
                    errors.append(f"daily entry {wid}/{e['unit_id']} metadata differs from works index")
        if len(entries_by_work) < 50:
            errors.append(f"daily cycle covers too few works ({len(entries_by_work)})")
        summary = json.loads((dist / "build-summary.json").read_text(encoding="utf-8"))
        if summary.get("daily_entries") != len(d_entries):
            errors.append("build summary daily_entries mismatch")
        daily_start = js.find("// Deterministic daily reading")
        daily_end = js.find("// Search page.", daily_start)
        daily_js = js[daily_start:daily_end] if daily_start != -1 and daily_end != -1 else ""
        if not daily_js:
            errors.append("app.js missing deterministic daily reading block")
        else:
            for forbidden in ("localStorage", "sessionStorage", "storageGet(", "storageSet(", "document.cookie"):
                if forbidden in daily_js:
                    errors.append(f"daily reading block must not persist or track state ({forbidden})")
    # Automatic indexes are explicitly marked unverified.
    for name in ["people.json", "works.json"]:
        d = json.loads((dist / "index" / name).read_text(encoding="utf-8"))
        if d.get("verified") is not False or "unverified" not in d.get("note", "").lower():
            errors.append(f"index/{name} not marked unverified")
    if not (dist / "data" / "manifest.json").exists():
        errors.append("manifest copy missing from site")
    sitemap_text = (dist / "sitemap.xml").read_text(encoding="utf-8")
    if "https://chanwiki.duckdns.org" not in sitemap_text:
        errors.append("sitemap missing chanwiki domain")
    if "/parallels.html" not in sitemap_text:
        errors.append("sitemap missing parallels surface")
    if "/assistant.html" not in sitemap_text:
        errors.append("sitemap missing assistant surface")
    # Optional assistant surface: corpus ask box, honest unavailable/ceiling wording,
    # public-library-only and ephemeral rules, browser-tab-local conversation.
    html_assistant = (dist / "assistant.html").read_text(encoding="utf-8")
    for needle in [
        'id="assistant-panel"', 'data-assistant-auto-status="1"', 'data-assistant-panel',
        'id="assistant-form"', 'id="assistant-question"',
        'id="assistant-status"', 'id="assistant-log"', 'id="assistant-clear"',
        'Ask the Library', 'public library', 'public-library', 'hard daily global ceiling',
        '100 requests/day', '750,000 input tokens/day', '120,000 output tokens/day',
        '8,000 input tokens', '1,000 output tokens', '10 requests/day', '2 requests/minute',
        'UTC daily reset', 'next UTC day', 'owner reset', 'per-client',
        'kill switch', 'ephemeral', 'session storage', 'numbered reference',
        'works unchanged', 'no translations', 'live web lookups',
        'deferred host work order', 'The optional assistant needs JavaScript',
    ]:
        if needle not in html_assistant:
            errors.append(f"assistant.html missing {needle!r}")
    if 'action="/search.html"' in html_assistant:
        errors.append("assistant.html should not reuse the search form")
    js = (dist / "assets" / "app.js").read_text(encoding="utf-8")
    assistant_start = js.find("// Optional bounded assistant")
    assistant_end = js.find("// Deterministic daily reading", assistant_start)
    assistant_js = js[assistant_start:assistant_end] if assistant_start != -1 and assistant_end != -1 else ""
    if not assistant_js:
        errors.append("app.js missing assistant block")
    else:
        for needle in [
            "assistantBase", "assistantRequest", '"/status"', '"/ask"',
            "assistantReferences", "assistantSafeHref", "data-assistant-panel",
            "data-assistant-work", "assistant-form", "assistant-question",
            "assistant-status", "assistant-log", "assistant-clear",
            "assistant-context-label", "data-assistant-context-clear",
            "sessionStorage", "messages", "context", "references",
            "assistant-unavailable", "works without it", "ephemeral",
            "assistant-panel", "refreshAssistantStatus", "setAssistantContext",
        ]:
            if needle not in assistant_js:
                errors.append(f"app.js assistant block missing {needle!r}")
        for forbidden in ("localStorage", "storageGet(", "storageSet(", "document.cookie", "eval("):
            if forbidden in assistant_js:
                errors.append(f"app.js assistant block must not use {forbidden!r}")
    css = (dist / "assets" / "style.css").read_text(encoding="utf-8")
    for needle in [".assistant-room", ".assistant-panel", ".assistant-form", ".assistant-log", ".assistant-turn", ".assistant-references", ".assistant-unavailable", "body.quiet-reading .assistant-panel"]:
        if needle not in css:
            errors.append(f"style.css missing assistant style {needle!r}")
    if errors:
        print("SITE CONTRACT FAILED", file=sys.stderr)
        for x in errors[:50]:
            print(" -", x, file=sys.stderr)
        return 1
    print(
        f"OK site: {len(SURFACES)} surfaces + {len(pages)} work pages + search metadata "
        f"+ {len(shards)} passage shards ({shard_total_units} units) + parallels index + curated layers + provenance"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
