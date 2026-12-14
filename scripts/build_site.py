#!/usr/bin/env python3
"""Static site generator for Chan Wiki (Python stdlib + vanilla JS only).

Reads:
  data/manifest/cbeta_chan_manifest.json
  data/corpus/<work_id>.json
  data/curated/{masters,glossary,gongan,aliases}.json

Writes a deterministic, read-only static site to dist/ (or --out PATH).
No Node/npm, no framework, no external CDN, no network access at build time.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
from collections import Counter
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
CORPUS = ROOT / "data" / "corpus"
CURATED = ROOT / "data" / "curated"
DEFAULT_OUT = ROOT / "dist"

NAV = [
    ("search", "/index.html", "Search"),
    ("works", "/works.html", "Works"),
    ("masters", "/masters.html", "Masters & Lineage"),
    ("glossary", "/glossary.html", "Glossary"),
    ("gongan", "/gongan.html", "Gong'an"),
    ("about", "/about.html", "About & Provenance"),
]

PERSON_RE = re.compile(
    r"([\u3400-\u4dbf\u4e00-\u9fff]{2,5})"
    r"(禪師|和尚|大師|國師|法師|律師|尊者|居士|學士|侍郎|相公|太守|尚書|僕射|節度使|太尉|太傅)"
)
CJK_ONLY = re.compile(
    "[^\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3007\U00020000-\U0002fa1f]"
)
WORK_ID_RE = re.compile(r"^[a-z0-9]+$")


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def compact_json(data) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def pretty_json(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


def page(title: str, active: str, body: str, extra_head: str = "") -> str:
    nav = "\n".join(
        f'<a href="{href}"{" aria-current=\"page\"" if key == active else ""}>{esc(label)}</a>'
        for key, href, label in NAV
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} — Chan Wiki</title>
<link rel="stylesheet" href="/assets/style.css">
{extra_head}
</head>
<body>
<header class="site-header">
  <div class="wrap header-inner">
    <a class="brand" href="/index.html">Chan Wiki</a>
    <nav aria-label="Primary">{nav}</nav>
  </div>
</header>
<main class="wrap">
{body}
</main>
<footer class="site-footer">
  <div class="wrap">
    <p>Chan Wiki · Classical Chinese Chan corpus 600–1400 CE · source texts from <a href="https://www.cbeta.org/">CBETA</a> XML P5 (pinned revision), with provenance and locators.</p>
  </div>
</footer>
<script src="/assets/app.js" defer></script>
</body>
</html>
"""


def norm_cjk(text: str) -> str:
    return CJK_ONLY.sub("", text)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--clean", action="store_true", help="remove existing output directory first")
    args = ap.parse_args()
    out: Path = args.out
    if args.clean and out.exists():
        shutil.rmtree(out)
    (out / "works").mkdir(parents=True, exist_ok=True)
    (out / "assets").mkdir(parents=True, exist_ok=True)
    (out / "index").mkdir(parents=True, exist_ok=True)
    (out / "data").mkdir(parents=True, exist_ok=True)

    manifest = load_json(MANIFEST)
    revision = manifest["source"]["revision"]
    release_date = manifest["release_date"]
    entries = {e["work_id"]: e for e in manifest["entries"] if e.get("included")}
    ordered_ids = [e["work_id"] for e in manifest["entries"] if e.get("included")]
    for wid in ordered_ids:
        if not WORK_ID_RE.match(wid):
            raise ValueError(f"unsafe work id: {wid}")

    masters = load_json(CURATED / "masters.json")
    glossary = load_json(CURATED / "glossary.json")
    gongan = load_json(CURATED / "gongan.json")
    aliases_data = load_json(CURATED / "aliases.json")

    # Maps from compact/full CBETA identifiers to lowercase work ids.
    id_map: dict[str, str] = {}
    for wid, e in entries.items():
        id_map[wid] = wid
        id_map[e["cbeta_id"]] = wid
        id_map[e["cbeta_meta_id"]] = wid
    alias_by_work: dict[str, dict] = {}
    for aw in aliases_data.get("works", []):
        cid = (aw.get("cbeta_id") or "").strip()
        wid = id_map.get(cid) or id_map.get(cid.lower())
        if wid:
            alias_by_work[wid] = aw

    # Curated master lookup for linking the automatic person index.
    curated_names: dict[str, str] = {}
    for m in masters:
        for name in [m.get("name_zh", "")] + list(m.get("aliases", [])):
            if name:
                curated_names.setdefault(norm_cjk(name), m["id"])
                curated_names.setdefault(name, m["id"])

    works_meta = []
    search_works = []
    search_units = []
    work_index = {wid: i for i, wid in enumerate(ordered_ids)}
    heading_ids: dict[str, int] = {}
    juan_ids: dict[str, int] = {}
    people_counts: Counter = Counter()
    people_titles: dict[str, Counter] = {}
    people_works: dict[str, list[str]] = {}
    total_units = 0
    total_chars = 0

    for seq, wid in enumerate(ordered_ids):
        work = load_json(CORPUS / f"{wid}.json")
        entry = entries[wid]
        if work["work_id"] != wid:
            raise ValueError(f"{wid}: corpus work_id mismatch")
        meta = {
            "work_id": wid,
            "cbeta_id": work["cbeta_id"],
            "cbeta_meta_id": entry["cbeta_meta_id"],
            "title": work["title"],
            "author": work["author"],
            "extent": work["extent"],
            "canon": work["canon"],
            "volume": work["volume"],
            "category": work["category"],
            "orig_category": work["orig_category"],
            "dynasty": work["dynasty"] or "",
            "time_from": work["time_from"],
            "time_to": work["time_to"],
            "units": work["stats"]["units"],
            "characters": work["stats"]["characters"],
            "juans": work["stats"]["juans"],
            "headings": work["stats"]["headings"],
            "first_lb": work["stats"]["first_lb"],
            "last_lb": work["stats"]["last_lb"],
            "url": f"/works/{wid}.html",
            "aliases": (alias_by_work.get(wid) or {}).get("aliases", []),
            "title_zh_alias": (alias_by_work.get(wid) or {}).get("title_zh", ""),
            "title_en_alias": (alias_by_work.get(wid) or {}).get("title_en_popular", ""),
        }
        works_meta.append(meta)
        total_units += meta["units"]
        total_chars += meta["characters"]
        search_works.append(
            {
                "t": work["title"],
                "a": work["author"] or "",
                "c": work["canon"],
                "d": work["dynasty"] or "",
                "cat": work["orig_category"] or work["category"] or "",
                "u": f"/works/{wid}.html",
                "al": meta["aliases"],
                "b": meta["cbeta_id"],
                "m": meta["cbeta_meta_id"],
                "tz": meta["title_zh_alias"],
                "te": meta["title_en_alias"],
            }
        )

        # Work page.
        prov = work["provenance"]
        parts = [
            '<article class="work-page">',
            f'<p class="crumbs"><a href="/works.html">Works</a> / {esc(work["cbeta_id"])}</p>',
            f'<h1 lang="zh-Hant">{esc(work["title"])}</h1>',
            f'<p class="subtitle" lang="zh-Hant">{esc(work["author"] or "Author not recorded")} · {esc(work["extent"] or "")} · {esc(work["dynasty"] or "dynasty not recorded")}</p>',
            f'<p class="work-actions"><a href="/?work={esc(wid)}">Search within this work</a> · <a href="#provenance">Provenance</a></p>',
            f'<p class="work-stats">{meta["units"]:,} units · {meta["juans"]} juan/fascicles · {meta["characters"]:,} CJK characters · lb {esc(meta["first_lb"])}–{esc(meta["last_lb"])}</p>',
        ]
        body_parts = ['<div class="body-text" lang="zh-Hant">']
        toc_items: list[tuple[str, str]] = []
        multi_juan = int(work["stats"].get("juans") or 1) > 1
        prev_heading = None
        prev_juan = None
        sec_no = 0
        juan_no = 0
        used_lb_ids: set[str] = set()
        for unit in work["units"]:
            u = unit
            if multi_juan and u["juan"] != prev_juan:
                prev_juan = u["juan"]
                juan_no += 1
                jslug = re.sub(r"[^A-Za-z0-9_-]+", "-", str(u["juan"])).strip("-") or "unknown"
                jid = f"juan-{jslug}"
                body_parts.append(f'<h2 class="juan-heading" id="{esc(jid)}">Juan {esc(u["juan"])}</h2>')
                toc_items.append((jid, f"Juan {u['juan']}"))
            if u["heading"] and u["heading"] != prev_heading:
                sec_no += 1
                hid = f"sec-{sec_no}"
                body_parts.append(f'<h2 class="section-heading" id="{hid}">{esc(u["heading"])}</h2>')
                label = f"Juan {u['juan']} · {u['heading']}" if multi_juan else u["heading"]
                toc_items.append((hid, label))
                prev_heading = u["heading"]
            lb0 = u["lb_start"] or ""
            lb1 = u["lb_end"] or ""
            lb_id = ""
            if lb0 and lb0 not in used_lb_ids:
                lb_id = f' id="lb-{esc(lb0)}"'
                used_lb_ids.add(lb0)
            lb_span = f'<span class="lb"{lb_id} data-lb="{esc(lb0)}–{esc(lb1)}" title="lb {esc(lb0)}–{esc(lb1)}">{esc(lb0)}</span>'
            cls = "unit verse" if u["type"] == "verse" else "unit"
            body_html = esc(u["text"])
            if u["type"] == "verse":
                body_html = body_html.replace("\n", "<br>\n")
            body_parts.append(
                f'<div class="{cls}" id="{esc(u["id"])}" data-type="{esc(u["type"])}" data-juan="{esc(u["juan"])}" data-lb-start="{esc(lb0)}" data-lb-end="{esc(lb1)}">{lb_span}{body_html}</div>'
            )
            # Automatic corpus-derived person index (unverified).
            for m in PERSON_RE.finditer(u["text"]):
                name, title = m.group(1), m.group(2)
                people_counts[name] += 1
                if name not in people_titles:
                    people_titles[name] = Counter()
                    people_works[name] = []
                people_titles[name][title] += 1
                if len(people_works[name]) < 8 and wid not in people_works[name]:
                    people_works[name].append(wid)
        body_parts.append("</div>")
        if toc_items:
            options = '<option value="">Choose a section…</option>' + "".join(
                f'<option value="#{esc(anchor)}">{esc(label)}</option>'
                for anchor, label in toc_items
            )
            summary_parts = ([f"{juan_no} juan"] if multi_juan else []) + [f"{sec_no} section(s)"]
            parts.append(
                f'<details class="toc"><summary>Contents <span class="small">({" · ".join(summary_parts)})</span></summary>'
                f'<label class="toc-jump">Jump to <select id="work-jump">{options}</select></label></details>'
            )
        parts.extend(body_parts)
        prev_wid = ordered_ids[seq - 1] if seq > 0 else None
        next_wid = ordered_ids[seq + 1] if seq + 1 < len(ordered_ids) else None
        pager = ['<nav class="work-pager" aria-label="Previous and next work">']
        if prev_wid:
            prev_title = entries[prev_wid].get("title") or prev_wid
            pager.append(f'<a class="pager-prev" href="/works/{esc(prev_wid)}.html">← {esc(prev_title)}</a>')
        else:
            pager.append("<span></span>")
        if next_wid:
            next_title = entries[next_wid].get("title") or next_wid
            pager.append(f'<a class="pager-next" href="/works/{esc(next_wid)}.html">{esc(next_title)} →</a>')
        else:
            pager.append("<span></span>")
        pager.append("</nav>")
        parts.extend(pager)
        if meta["aliases"] or meta["title_zh_alias"] or meta["title_en_alias"]:
            parts.append('<section class="aliases"><h2>Aliases &amp; popular titles</h2><p lang="zh-Hant">' + esc(" · ".join(filter(None, [meta["title_zh_alias"], meta["title_en_alias"]] + meta["aliases"]))) + "</p></section>")
        parts.extend([
            '<section class="provenance-box" id="provenance">',
            '<h2>Provenance</h2>',
            '<dl class="meta-grid">',
            f'<dt>Canonical key</dt><dd><code>{esc(wid)}</code> ({esc(work["cbeta_id"])})</dd>',
            f'<dt>CBETA category</dt><dd>{esc(work["category"] or "")} / {esc(work["orig_category"] or "")}</dd>',
            f'<dt>Witness</dt><dd>{esc(work["cbeta_id"])}</dd>',
            f'<dt>Source revision</dt><dd><code>{esc(prov["source_revision"])}</code></dd>',
            f'<dt>Source path</dt><dd><code>{esc(prov["source_path"])}</code></dd>',
            f'<dt>Source SHA-256</dt><dd><code class="hash">{esc(prov["source_sha256"])}</code></dd>',
            f'<dt>Extraction rule</dt><dd><code>{esc(prov["extraction_rule"])}</code></dd>',
            f'<dt>Extraction date</dt><dd>{esc(prov["extraction_date"])}</dd>',
            f'<dt>Work digest</dt><dd><code class="hash">{esc(work["digest"])}</code></dd>',
            f'<dt>Inclusion reason</dt><dd>{esc(work["inclusion_reason"])} (dated {esc(work["reason_date"])})</dd>',
            '</dl>',
            '</section>',
            '</article>',
        ])
        (out / "works" / f"{wid}.html").write_text(
            page(f'{work["title"]} ({work["cbeta_id"]})', "works", "\n".join(parts)),
            encoding="utf-8",
        )

        for u in work["units"]:
            h = u["heading"] or ""
            j = u["juan"] or ""
            if h not in heading_ids:
                heading_ids[h] = len(heading_ids)
            if j not in juan_ids:
                juan_ids[j] = len(juan_ids)
            search_units.append(
                [work_index[wid], u["id"], juan_ids[j], heading_ids[h], u["lb_start"], u["lb_end"], u["normalized"]]
            )

    # Automatic corpus-derived person index (explicitly unverified).
    people_entries = []
    for name, count in sorted(people_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        top_title = people_titles[name].most_common(1)[0][0]
        curated_id = curated_names.get(name) or curated_names.get(norm_cjk(name))
        people_entries.append(
            {
                "name": name,
                "title": top_title,
                "count": count,
                "work_ids": people_works[name],
                "curated_master_id": curated_id,
                "verified": False,
            }
        )
    people_entries = people_entries[:800]
    people_index = {
        "schema": "chanwiki.people_index.v1",
        "verified": False,
        "note": "Automatic mechanical extraction from corpus text using title heuristics; unverified, may contain false positives or merge distinct people. Curated lineage profiles are separate.",
        "count": len(people_entries),
        "entries": people_entries,
    }
    (out / "index" / "people.json").write_text(pretty_json(people_index), encoding="utf-8")

    works_index = {
        "schema": "chanwiki.works_index.v1",
        "verified": False,
        "note": "Automatic manifest-derived work index, unverified by manual review; inclusion metadata is recorded in the dated manifest and should be checked there.",
        "manifest_release_date": release_date,
        "source_revision": revision,
        "count": len(works_meta),
        "entries": works_meta,
    }
    (out / "index" / "works.json").write_text(pretty_json(works_index), encoding="utf-8")
    (out / "data" / "manifest.json").write_text(pretty_json(manifest), encoding="utf-8")

    # ---------- Search home ----------
    canon_opts = sorted({m["canon"] for m in works_meta})
    dynasty_opts = sorted({m["dynasty"] for m in works_meta if m["dynasty"]})
    cat_opts = sorted({m["orig_category"] or m["category"] for m in works_meta})
    work_opts = "\n".join(
        f'<option value="{esc(m["work_id"])}">{esc(m["title"])} ({esc(m["cbeta_id"])})</option>'
        for m in works_meta
    )
    filters = f"""
<div class="filters">
  <label>Canon
    <select id="filter-canon"><option value="">All</option>{''.join(f'<option value="{esc(x)}">{esc(x)}</option>' for x in canon_opts)}</select>
  </label>
  <label>Dynasty
    <select id="filter-dynasty"><option value="">All</option>{''.join(f'<option value="{esc(x)}">{esc(x)}</option>' for x in dynasty_opts)}</select>
  </label>
  <label>Category
    <select id="filter-category"><option value="">All</option>{''.join(f'<option value="{esc(x)}">{esc(x)}</option>' for x in cat_opts)}</select>
  </label>
  <label>Work
    <select id="filter-work"><option value="">All</option>{work_opts}</select>
  </label>
</div>"""
    search_body = f"""
<section class="hero">
  <h1>Read the Chan records, with their locators intact.</h1>
  <p>Full-text client-side search across {len(works_meta)} works and {total_units:,} structurally extracted units ({total_chars:,} CJK characters) from the pinned CBETA XML P5 witness set. Search is performed in your browser; no login, no server query.</p>
</section>
<form id="search-form" class="search-form" role="search">
  <label for="search-q">Search text, title, or author</label>
  <div class="search-row">
    <input id="search-q" type="search" placeholder="e.g. 本來面目, 趙州, 無門關" autocomplete="off" autofocus>
    <button type="submit">Search</button>
  </div>
  {filters}
</form>
<p id="search-status" class="status" aria-live="polite">Loading search index…</p>
<div id="search-results" class="results"></div>
<noscript><p>Client-side search requires JavaScript. You can still browse <a href="/works.html">Works</a>, <a href="/masters.html">Masters</a>, <a href="/glossary.html">Glossary</a>, and <a href="/gongan.html">Gong'an</a>.</p></noscript>
"""
    (out / "index.html").write_text(page("Search", "search", search_body), encoding="utf-8")

    # ---------- Works listing ----------
    rows = []
    for m in works_meta:
        search_text = " ".join(
            filter(
                None,
                [
                    m["work_id"],
                    m["cbeta_id"],
                    m["title"],
                    m["author"],
                    m["title_zh_alias"],
                    m["title_en_alias"],
                ]
                + list(m["aliases"]),
            )
        )
        rows.append(
            f'<tr data-canon="{esc(m["canon"])}" data-dynasty="{esc(m["dynasty"])}" data-category="{esc(m["orig_category"] or m["category"])}" data-search="{esc(search_text)}">'
            f'<td><a href="/works/{esc(m["work_id"])}.html">{esc(m["title"])}</a><div class="small">{esc(m["cbeta_id"])} · {esc(m["extent"] or "")}</div></td>'
            f'<td>{esc(m["author"] or "—")}</td>'
            f'<td>{esc(m["canon"])}</td><td>{esc(m["dynasty"] or "—")}</td>'
            f'<td>{esc(m["orig_category"] or m["category"])}</td>'
            f'<td class="num">{m["units"]:,}</td><td class="num">{m["juans"]}</td></tr>'
        )
    works_body = f"""
<h1>Works</h1>
<p class="lead">{len(works_meta)} works from the dated CBETA manifest, each extracted mechanically from its pinned witness. Metadata below is automatic/manifest-derived (unverified index); the <a href="/about.html">manifest and provenance</a> explain inclusion decisions.</p>
<div class="filters works-filters">
  <label>Filter <input id="works-q" type="search" placeholder="title, author, CBETA id" autocomplete="off"></label>
  <label>Canon <select id="works-canon"><option value="">All</option>{''.join(f'<option value="{esc(x)}">{esc(x)}</option>' for x in canon_opts)}</select></label>
  <label>Dynasty <select id="works-dynasty"><option value="">All</option>{''.join(f'<option value="{esc(x)}">{esc(x)}</option>' for x in dynasty_opts)}</select></label>
  <label>Category <select id="works-category"><option value="">All</option>{''.join(f'<option value="{esc(x)}">{esc(x)}</option>' for x in cat_opts)}</select></label>
</div>
<p id="works-status" class="status">Showing {len(works_meta)} works</p>
<div class="table-wrap"><table id="works-table">
<thead><tr><th>Title</th><th>Author / editor</th><th>Canon</th><th>Dynasty</th><th>Category</th><th class="num">Units</th><th class="num">Juan</th></tr></thead>
<tbody>
{''.join(rows)}
</tbody></table></div>
"""
    (out / "works.html").write_text(page("Works", "works", works_body), encoding="utf-8")

    # ---------- Masters & lineage ----------
    master_cards = []
    master_id_set = {m["id"] for m in masters}

    def master_ref(mid: str) -> str:
        if mid in master_id_set:
            return f'<a href="/masters.html#master-{esc(mid)}">{esc(mid)}</a>'
        return esc(mid)

    for m in masters:
        links = []
        if m.get("cbeta_id"):
            for token in re.split(r"[/,;\s]+", m["cbeta_id"]):
                wid = id_map.get(token) or id_map.get(token.upper())
                if wid:
                    links.append(f'<a href="/works/{esc(wid)}.html">{esc(token)}</a>')
                elif token:
                    links.append(esc(token))
        teacher = m.get("teacher")
        teacher_html = master_ref(teacher) if teacher else "—"
        disciples = m.get("disciples") or []
        disciples_html = ", ".join(master_ref(d) for d in disciples) if disciples else "—"
        master_cards.append(
            f'<article class="card master-card" id="master-{esc(m["id"])}">'
            f'<h2>{esc(m["name_zh"])} <span class="small">{esc(m.get("name_pinyin", ""))} · {esc(m.get("name_en", ""))}</span></h2>'
            f'<p class="small">{esc(m.get("title", ""))} · {esc(m.get("dates", ""))} · {esc(m.get("era", ""))}</p>'
            f'<p>{esc(m.get("summary", ""))}</p>'
            f'<dl class="meta-grid compact">'
            f'<dt>School</dt><dd>{esc(m.get("school", ""))}</dd>'
            f'<dt>Teacher</dt><dd>{teacher_html}</dd>'
            f'<dt>Disciples</dt><dd>{disciples_html}</dd>'
            f'<dt>Texts</dt><dd>{esc("; ".join(m.get("texts") or []) or "—")}</dd>'
            f'<dt>CBETA links</dt><dd>{" ".join(links) if links else "—"}</dd>'
            + (f'<dt>Key quote</dt><dd class="zh" lang="zh-Hant">{esc(m["key_quote_zh"])}</dd>' if m.get("key_quote_zh") else "")
            + '</dl></article>'
        )
    people_rows = []
    for p in people_entries[:300]:
        ws = ", ".join(
            f'<a href="/works/{esc(wid)}.html">{esc(entries[wid]["title"])}</a>'
            for wid in p["work_ids"][:3]
            if wid in entries
        )
        people_rows.append(
            f'<tr><td>{esc(p["name"])}</td><td>{esc(p["title"])}</td><td class="num">{p["count"]:,}</td><td>{ws}</td><td>{esc(p["curated_master_id"] or "")}</td></tr>'
        )
    masters_body = f"""
<h1>Masters &amp; Lineage</h1>
<p class="lead">Two layers are kept deliberately separate: {len(masters)} curated lineage profiles (hand-maintained metadata), and an automatic corpus-derived person index marked unverified.</p>
<section>
<h2>Curated lineage profiles <span class="badge">curated</span></h2>
<div class="cards">{''.join(master_cards)}</div>
</section>
<section id="auto-people">
<h2>Automatic corpus-derived person index <span class="badge warn">unverified</span></h2>
<p class="small">Mechanically extracted name-plus-title occurrences from corpus headings/text using a title heuristic (禪師, 和尚, 大師, etc.). This layer is intentionally unverified: names are not disambiguated and false positives are possible. <a href="/index/people.json">people.json</a> · <a href="/index/works.json">works.json</a></p>
<div class="table-wrap"><table><thead><tr><th>Name</th><th>Title</th><th class="num">Mentions</th><th>Sample works</th><th>Curated id (if matched)</th></tr></thead><tbody>
{''.join(people_rows)}
</tbody></table></div>
<p class="small">Showing top 300 of {len(people_entries)} entries; full automatic index in <a href="/index/people.json">/index/people.json</a>.</p>
</section>
"""
    (out / "masters.html").write_text(page("Masters & Lineage", "masters", masters_body), encoding="utf-8")

    # ---------- Glossary ----------
    gloss_cards = []
    for term in glossary:
        occ = term.get("occurrences") or []
        gloss_cards.append(
            f'<article class="card" id="term-{esc(term["id"])}">'
            f'<h2>{esc(term["term"])} <span class="small">{esc(term.get("pinyin", ""))}</span></h2>'
            f'<p class="small">{esc(term.get("literal", ""))} · {esc(term.get("category", ""))}' + (f' · {esc(term["sanskrit"])}' if term.get("sanskrit") else "") + '</p>'
            f'<p>{esc(term.get("definition", ""))}</p>'
            + (f'<p class="small">Occurrences / references: {esc("; ".join(occ))}</p>' if occ else "")
            + f'<p class="small"><a href="/?q={quote(term["term"], safe="")}">Search this term in the corpus</a></p>'
            + '</article>'
        )
    glossary_body = f"""
<h1>Glossary</h1>
<p class="lead">{len(glossary)} curated Chan terms. Definitions and references are the curated layer; corpus text itself is Chinese with locators on each work page.</p>
<div class="cards">{''.join(gloss_cards)}</div>
"""
    (out / "glossary.html").write_text(page("Glossary", "glossary", glossary_body), encoding="utf-8")

    # ---------- Gong'an ----------
    gongan_cards = []
    for g in gongan:
        cid = g.get("cbeta_id", "")
        wid = id_map.get(cid) or id_map.get(cid.upper()) or id_map.get(cid.lower())
        cbeta_link = (
            f'<a href="/works/{esc(wid)}.html">{esc(cid)}</a>' if wid else esc(cid)
        )
        corpus_note = ""
        if cid:
            corpus_note = f" · CBETA {cbeta_link}"
            if wid:
                corpus_note += f' · <a href="/?work={esc(wid)}">Search this work</a>'
        gongan_cards.append(
            f'<article class="card" id="gongan-{esc(g["id"])}">'
            f'<h2 lang="zh-Hant">{esc(g.get("title_zh", ""))} <span class="small">Case {esc(g.get("case_no", ""))}</span></h2>'
            f'<p class="small">{esc(g.get("title_en", ""))} · {esc(g.get("collection", ""))} · {esc(g.get("theme", ""))}' + corpus_note + '</p>'
            f'<p>{esc(g.get("summary", ""))}</p>'
            + (f'<p class="small">Cross-refs: {esc("; ".join(g.get("cross_refs") or []))}</p>' if g.get("cross_refs") else "")
            + '</article>'
        )
    gongan_body = f"""
<h1>Gong'an</h1>
<p class="lead">{len(gongan)} curated gong'an entries from the existing curated layer. Full body texts and locators live on the <a href="/works.html">Works</a> pages.</p>
<div class="cards">{''.join(gongan_cards)}</div>
"""
    (out / "gongan.html").write_text(page("Gong'an", "gongan", gongan_body), encoding="utf-8")

    # ---------- About / provenance ----------
    cat_counts = Counter(e["orig_category"] or e["category"] or "uncategorised" for e in manifest["entries"] if e.get("included"))
    cat_rows = "".join(
        f"<tr><td>{esc(k)}</td><td class='num'>{v}</td></tr>" for k, v in cat_counts.most_common()
    )
    about_body = f"""
<h1>About &amp; Provenance</h1>
<section>
<h2>What this is</h2>
<p>Chan Wiki is a read-only, statically generated corpus of Chinese Chan works (with Korean and Japanese Chan-primary works included where CBETA preserves them, especially through the 14th century). It is built from <a href="https://www.cbeta.org/">CBETA</a> XML P5 witnesses pinned at revision <code>{esc(revision)}</code>, with a dated inclusion/exclusion <a href="/data/manifest.json">manifest</a> across CBETA canons T47, T48, T51 and X.</p>
<p>Displayed body text is mechanically extracted from the witness: CBETA structural headings and paragraphs/verse blocks become units; <code>lb</code> locators are preserved as start/end ranges; each unit is also stored in a normalized CJK-only form for search. No hand-invented speaker/dialogue segmentation is applied in this first ingest. Apparatus notes and variant readings are omitted from display body text in this release.</p>
</section>
<section>
<h2>Selection snapshot ({esc(release_date)})</h2>
<ul>
<li>Manifest entries reviewed: <strong>{manifest["counts"]["total"]:,}</strong> works across T47/T48/T51/X</li>
<li>Included: <strong>{manifest["counts"]["included"]:,}</strong> works ({manifest["counts"]["included_source_bytes"] / 1_000_000:.1f} MB of upstream XML)</li>
<li>Explicitly excluded: <strong>{manifest["counts"]["excluded"]:,}</strong> (non-Chan categories, duplicates/alternate records, front-matter fragments, and post-1400 original compositions outside the 600–1400 scope)</li>
<li>Boundary-period later histories/anthologies compiling earlier Chan material, and Korean/Japanese Chan-primary works through the 14th century, are included with a dated reason per work; every inclusion and exclusion reason is recorded in the manifest.</li>
<li>Owner directive recorded {esc(manifest["source"].get("owner_directive_utc", ""))}: “{esc(manifest["source"].get("owner_directive", ""))}”</li>
</ul>
<table><thead><tr><th>Included by CBETA category</th><th class="num">Works</th></tr></thead><tbody>{cat_rows}</tbody></table>
</section>
<section>
<h2>Extraction and provenance rules</h2>
<dl class="meta-grid">
<dt>Upstream repository</dt><dd><a href="https://github.com/cbeta-org/xml-p5">cbeta-org/xml-p5</a></dd>
<dt>Pinned revision</dt><dd><code>{esc(revision)}</code></dd>
<dt>Metadata repository</dt><dd><a href="https://github.com/DILA-edu/cbeta-metadata">DILA-edu/cbeta-metadata</a> at <code>{esc(manifest["source"].get("metadata_commit", ""))}</code></dd>
<dt>Extraction rule</dt><dd><code>chanwiki.extract.v1</code> (mechanical, deterministic)</dd>
<dt>Corpus scale</dt><dd>{len(works_meta)} works · {total_units:,} units · {total_chars:,} CJK characters</dd>
<dt>Reproducibility</dt><dd>Upstream XML is not stored in the repository; <code>scripts/fetch_upstream.py</code> fetches the pinned revision and verifies each committed source SHA-256 before <code>scripts/extract_corpus.py</code> re-extracts the committed corpus JSON.</dd>
</dl>
<p>Every work page shows its witness, source revision, source path, source SHA-256, extraction rule, extraction date, work digest, and inclusion reason. Every unit has a unit id, normalized CJK text, an <code>lb</code> start/end locator range, and a digest in the committed corpus JSON.</p>
</section>
<section>
<h2>Curated layers vs. automatic index</h2>
<p>Lineage profiles ({len(masters)}), glossary entries ({len(glossary)}), gong'an entries ({len(gongan)}), and aliases are curated metadata carried alongside the witness corpus. The corpus-derived person and work indexes at <a href="/index/people.json">/index/people.json</a> and <a href="/index/works.json">/index/works.json</a> are marked unverified; they are generated automatically and are not a substitute for the curated lineage layer or the dated manifest.</p>
</section>
<section>
<h2>Attribution</h2>
<p>Source texts: CBETA Chinese Buddhist Electronic Text Association, <a href="https://www.cbeta.org/">https://www.cbeta.org/</a> (XML P5). CBETA availability/attribution terms travel with the witness XML header; this site preserves CBETA identifiers, witnesses and locators so each passage can be checked against the source. The Chinese texts are hosted for study and provenance inspection; see the source CBETA headers and repository license information for reuse terms.</p>
</section>
"""
    (out / "about.html").write_text(page("About & Provenance", "about", about_body), encoding="utf-8")

    # ---------- Search index and static assets ----------
    curated_search = []
    for m in masters:
        hay = " ".join(
            filter(
                None,
                [
                    m.get("name_zh"),
                    m.get("name_pinyin"),
                    m.get("name_romaji"),
                    m.get("name_en"),
                    m.get("title"),
                    m.get("school"),
                    m.get("summary"),
                    " ".join(m.get("alternative_names") or []),
                ],
            )
        )
        curated_search.append(
            {
                "k": "Master",
                "t": m.get("name_zh", ""),
                "s": " · ".join(filter(None, [m.get("name_pinyin"), m.get("name_en")])),
                "u": f'/masters.html#master-{m["id"]}',
                "h": hay,
            }
        )
    for term in glossary:
        hay = " ".join(
            filter(
                None,
                [
                    term.get("term"),
                    term.get("pinyin"),
                    term.get("literal"),
                    term.get("sanskrit"),
                    term.get("category"),
                    term.get("definition"),
                    " ".join(term.get("occurrences") or []),
                ],
            )
        )
        curated_search.append(
            {
                "k": "Glossary",
                "t": term.get("term", ""),
                "s": " · ".join(filter(None, [term.get("pinyin"), term.get("literal")])),
                "u": f'/glossary.html#term-{term["id"]}',
                "h": hay,
            }
        )
    for g in gongan:
        hay = " ".join(
            filter(
                None,
                [
                    g.get("title_zh"),
                    g.get("title_en"),
                    g.get("collection"),
                    g.get("theme"),
                    g.get("summary"),
                    g.get("protagonist"),
                    " ".join(g.get("cross_refs") or []),
                ],
            )
        )
        case_label = f'Case {g.get("case_no")}' if g.get("case_no") not in (None, "") else ""
        curated_search.append(
            {
                "k": "Gong'an",
                "t": g.get("title_zh", ""),
                "s": " · ".join(filter(None, [case_label, g.get("title_en")])),
                "u": f'/gongan.html#gongan-{g["id"]}',
                "h": hay,
            }
        )
    search_index = {
        "schema": "chanwiki.search.v2",
        "release_date": release_date,
        "source_revision": revision,
        "work_ids": ordered_ids,
        "works": search_works,
        "headings": list(heading_ids),
        "juans": list(juan_ids),
        "units": search_units,
        "curated": curated_search,
    }
    (out / "assets" / "search-index.json").write_text(
        compact_json(search_index) + "\n", encoding="utf-8"
    )

    (out / "assets" / "style.css").write_text(CSS, encoding="utf-8")
    (out / "assets" / "app.js").write_text(JS, encoding="utf-8")
    (out / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")
    sitemap = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for href in ["/", "/works.html", "/masters.html", "/glossary.html", "/gongan.html", "/about.html"] + [f'/works/{w}.html' for w in ordered_ids]:
        sitemap.append(f"<url><loc>https://chanwiki.duckdns.org{href}</loc></url>")
    sitemap.append("</urlset>")
    (out / "sitemap.xml").write_text("\n".join(sitemap) + "\n", encoding="utf-8")

    # Small summary for build logs/tests.
    build_summary = {
        "works": len(works_meta),
        "units": total_units,
        "characters": total_chars,
        "search_index_bytes": (out / "assets" / "search-index.json").stat().st_size,
        "release_date": release_date,
        "source_revision": revision,
    }
    (out / "build-summary.json").write_text(pretty_json(build_summary), encoding="utf-8")
    print(json.dumps(build_summary, ensure_ascii=False, indent=1))
    return 0


CSS = r""":root { --ink:#1e2328; --muted:#5e6770; --line:#d8dde2; --paper:#fbfaf7; --card:#fff; --accent:#7a3e24; --accent2:#2f5d50; --warn:#8a5a00; }
* { box-sizing: border-box; }
html { background: var(--paper); color: var(--ink); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans", "PingFang TC", "Noto Sans CJK TC", "Microsoft JhengHei", sans-serif; line-height: 1.62; }
body { margin: 0; }
a { color: var(--accent); text-decoration-thickness: 1px; text-underline-offset: 2px; }
a:hover { color: var(--accent2); }
.wrap { max-width: 1060px; margin: 0 auto; padding: 0 20px; }
.site-header { background: #fff; border-bottom: 1px solid var(--line); position: sticky; top: 0; z-index: 10; }
.header-inner { display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px 24px; padding-top: 12px; padding-bottom: 12px; }
.brand { font-weight: 700; font-size: 1.15rem; color: var(--ink); text-decoration: none; letter-spacing: .02em; }
nav { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: .93rem; }
nav a { text-decoration: none; padding: 2px 0; border-bottom: 2px solid transparent; color: var(--muted); }
nav a:hover, nav a[aria-current="page"] { color: var(--ink); border-bottom-color: var(--accent); }
main { padding: 26px 20px 60px; }
h1 { font-size: 1.75rem; line-height: 1.25; margin: 0 0 12px; }
h2 { font-size: 1.2rem; margin: 28px 0 10px; }
h3 { font-size: 1.05rem; }
p { margin: 0 0 12px; }
.lead { color: var(--muted); max-width: 860px; }
.small { font-size: .84rem; color: var(--muted); }
.subtitle { color: var(--muted); }
.hero { padding: 6px 0 18px; }
.search-form { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 16px; margin: 12px 0; }
.search-form > label { display: block; font-weight: 600; margin-bottom: 6px; }
.search-row { display: flex; gap: 8px; }
.search-row input { flex: 1; padding: 10px 12px; font-size: 1rem; border: 1px solid var(--line); border-radius: 6px; }
button { padding: 10px 16px; border: 1px solid var(--accent); background: var(--accent); color: #fff; border-radius: 6px; cursor: pointer; }
button:hover { background: var(--accent2); }
.filters { display: flex; flex-wrap: wrap; gap: 10px 16px; margin-top: 12px; }
.filters label { display: flex; flex-direction: column; gap: 4px; font-size: .8rem; color: var(--muted); }
.filters select, .filters input { padding: 6px 8px; border: 1px solid var(--line); border-radius: 5px; background: #fff; color: var(--ink); max-width: 280px; }
.works-filters label { flex-direction: row; align-items: center; gap: 8px; font-size: .88rem; }
.status { color: var(--muted); font-size: .9rem; margin: 12px 0; }
.results { display: flex; flex-direction: column; gap: 10px; }
.result { background: var(--card); border: 1px solid var(--line); border-radius: 7px; padding: 10px 14px; }
.result-title { font-weight: 600; margin-bottom: 3px; }
.result-meta { font-size: .8rem; color: var(--muted); margin-bottom: 4px; }
.snippet { font-size: .95rem; }
mark { background: #ffe9a8; }
.provenance-box, .aliases { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 12px 16px; margin: 14px 0; }
.meta-grid { display: grid; grid-template-columns: minmax(130px, 180px) 1fr; gap: 4px 14px; margin: 8px 0; font-size: .88rem; }
.meta-grid dt { color: var(--muted); }
.meta-grid dd { margin: 0; overflow-wrap: anywhere; }
.meta-grid.compact { grid-template-columns: 100px 1fr; }
code { background: #f0eee9; padding: 1px 5px; border-radius: 4px; font-size: .86em; overflow-wrap: anywhere; }
code.hash { font-size: .75rem; }
.work-actions { font-size: .9rem; margin: 0 0 10px; }
.work-stats { color: var(--muted); font-size: .86rem; border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); padding: 8px 0; }
details.toc { background: var(--card); border: 1px solid var(--line); border-radius: 7px; padding: 8px 12px; margin: 12px 0; }
details.toc summary { cursor: pointer; font-weight: 600; }
.toc-jump { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 10px; font-size: .86rem; color: var(--muted); }
.toc-jump select { padding: 6px 8px; border: 1px solid var(--line); border-radius: 5px; background: #fff; color: var(--ink); max-width: 100%; min-width: 240px; }
.body-text { margin-top: 18px; }
.section-heading { margin-top: 28px; padding-bottom: 4px; border-bottom: 1px solid var(--line); color: var(--accent2); }
.juan-heading { margin-top: 32px; padding-bottom: 4px; border-bottom: 1px solid var(--line); color: var(--accent2); }
.section-heading, .juan-heading, .unit { scroll-margin-top: 84px; }
.unit { margin: 0 0 10px; position: relative; padding-left: 0; }
.unit.verse { white-space: normal; font-family: inherit; }
.unit .lb { display: inline-block; font-size: .68rem; color: #8a8f94; margin-right: 6px; vertical-align: baseline; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.unit:target, .section-heading:target, .juan-heading:target { background: #fff3c4; box-shadow: 0 0 0 1px #e5c56a; border-radius: 4px; }
.work-pager { display: flex; justify-content: space-between; gap: 16px; margin: 28px 0; padding-top: 14px; border-top: 1px solid var(--line); font-size: .9rem; }
.work-pager .pager-next { margin-left: auto; text-align: right; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 14px 16px; margin: 12px 0; }
.cards { display: grid; gap: 12px; }
.master-card h2, .card h2 { margin-top: 0; }
.zh { font-size: 1.05rem; }
.badge { display: inline-block; font-size: .7rem; text-transform: uppercase; letter-spacing: .04em; padding: 2px 6px; border-radius: 4px; background: #e7f0ec; color: var(--accent2); vertical-align: middle; }
.badge.warn { background: #fff0d2; color: var(--warn); }
.table-wrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: .88rem; background: var(--card); }
th, td { text-align: left; vertical-align: top; padding: 8px 10px; border-bottom: 1px solid var(--line); }
th { font-size: .78rem; text-transform: uppercase; letter-spacing: .03em; color: var(--muted); }
td.num, th.num { text-align: right; white-space: nowrap; }
.site-footer { border-top: 1px solid var(--line); color: var(--muted); font-size: .8rem; padding: 16px 0 24px; }
.crumbs { font-size: .85rem; color: var(--muted); }
.passage-group { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 10px 14px; margin: 12px 0; }
.passage-group .group-head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 10px; margin-bottom: 6px; }
.group-title { font-weight: 700; }
.passage-group .result { border: 0; border-top: 1px solid var(--line); border-radius: 0; padding: 8px 0; background: transparent; }
.passage-group .result:first-of-type { border-top: 0; }
.more-btn { background: #fff; color: var(--accent); border: 1px solid var(--accent); padding: 6px 10px; font-size: .85rem; margin-top: 6px; }
.more-btn:hover { background: var(--accent); color: #fff; }
.results .result-section + .result-section { margin-top: 8px; }
@media (max-width: 640px) { .meta-grid { grid-template-columns: 1fr; } .search-row { flex-direction: column; } main { padding-top: 18px; } }
"""


JS = r"""(function () {
  "use strict";
  var CJK_RE = /[^\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF\u3007\u{20000}-\u{2FA1F}]/gu;
  function normCJK(s) { return (s || "").replace(CJK_RE, ""); }
  function escHtml(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];
    });
  }
  function fmt(n) { return Number(n).toLocaleString(); }

  // Work page section jump menu.
  var workJump = document.getElementById("work-jump");
  if (workJump) {
    workJump.addEventListener("change", function () {
      if (workJump.value) {
        window.location.hash = workJump.value;
        workJump.selectedIndex = 0;
      }
    });
  }

  // Works page filter.
  var worksTable = document.getElementById("works-table");
  if (worksTable) {
    var rows = Array.prototype.slice.call(worksTable.querySelectorAll("tbody tr"));
    var qEl = document.getElementById("works-q");
    var canonEl = document.getElementById("works-canon");
    var dynEl = document.getElementById("works-dynasty");
    var catEl = document.getElementById("works-category");
    var worksStatus = document.getElementById("works-status");
    function filterWorks() {
      var q = (qEl && qEl.value || "").trim().toLowerCase();
      var canon = canonEl ? canonEl.value : "";
      var dyn = dynEl ? dynEl.value : "";
      var cat = catEl ? catEl.value : "";
      var shown = 0;
      rows.forEach(function (r) {
        var ok = (!canon || r.dataset.canon === canon) &&
                 (!dyn || r.dataset.dynasty === dyn) &&
                 (!cat || r.dataset.category === cat) &&
                 (!q || (r.dataset.search || "").toLowerCase().indexOf(q) !== -1);
        r.style.display = ok ? "" : "none";
        if (ok) shown++;
      });
      if (worksStatus) worksStatus.textContent = "Showing " + shown + " of " + rows.length + " works";
    }
    [qEl, canonEl, dynEl, catEl].forEach(function (el) {
      if (el) el.addEventListener(el.tagName === "SELECT" ? "change" : "input", filterWorks);
    });
    filterWorks();
  }

  // Search page.
  var searchForm = document.getElementById("search-form");
  if (!searchForm) return;
  var qInput = document.getElementById("search-q");
  var searchStatus = document.getElementById("search-status");
  var resultsEl = document.getElementById("search-results");
  var canonSel = document.getElementById("filter-canon");
  var dynSel = document.getElementById("filter-dynasty");
  var catSel = document.getElementById("filter-category");
  var workSel = document.getElementById("filter-work");
  var index = null;
  var loaded = false;
  var state = null;
  var WORKS_PAGE = 20;
  var INITIAL_PER_WORK = 3;
  var STEP_PER_WORK = 20;
  var MAX_PER_WORK = 100;

  function setStatus(msg) { if (searchStatus) searchStatus.textContent = msg; }

  function applyLocationState() {
    var p;
    try { p = new URLSearchParams(window.location.search); } catch (e) { return; }
    if (qInput && p.get("q") !== null) qInput.value = p.get("q");
    if (canonSel && p.get("canon") !== null) canonSel.value = p.get("canon");
    if (dynSel && p.get("dynasty") !== null) dynSel.value = p.get("dynasty");
    if (catSel && p.get("category") !== null) catSel.value = p.get("category");
    if (workSel && p.get("work") !== null) workSel.value = p.get("work");
  }

  function syncLocation() {
    if (!window.history || !window.history.replaceState) return;
    try {
      var p = new URLSearchParams();
      if (qInput && qInput.value.trim()) p.set("q", qInput.value.trim());
      if (canonSel && canonSel.value) p.set("canon", canonSel.value);
      if (dynSel && dynSel.value) p.set("dynasty", dynSel.value);
      if (catSel && catSel.value) p.set("category", catSel.value);
      if (workSel && workSel.value) p.set("work", workSel.value);
      var qs = p.toString();
      window.history.replaceState(null, "", window.location.pathname + (qs ? "?" + qs : "") + window.location.hash);
    } catch (e) {}
  }

  function workAllowed(wi) {
    var w = index.works[wi];
    if (!w) return false;
    if (canonSel && canonSel.value && w.c !== canonSel.value) return false;
    if (dynSel && dynSel.value && w.d !== dynSel.value) return false;
    if (catSel && catSel.value && w.cat !== catSel.value) return false;
    if (workSel && workSel.value && index.work_ids[wi] !== workSel.value) return false;
    return true;
  }

  function hasUnitFilters() {
    return (canonSel && canonSel.value) || (dynSel && dynSel.value) ||
           (catSel && catSel.value) || (workSel && workSel.value);
  }

  function workHay(wi) {
    var w = index.works[wi];
    if (w._h === undefined) {
      w._h = [
        index.work_ids[wi], w.t || "", w.a || "", w.b || "", w.m || "",
        w.tz || "", w.te || "", (w.al || []).join(" "), w.cat || "", w.c || "", w.d || ""
      ].join(" ").toLowerCase();
    }
    return w._h;
  }

  function withMark(text, q, maxLen) {
    var source = q ? text : text;
    var pos = q ? source.indexOf(q) : -1;
    var start = pos > 60 ? pos - 60 : 0;
    var snippet = source.slice(start, start + (maxLen || 180));
    if (pos === -1 || q === "") return escHtml(snippet);
    var local = pos - start;
    return escHtml(snippet.slice(0, local)) + "<mark>" + escHtml(snippet.slice(local, local + q.length)) + "</mark>" + escHtml(snippet.slice(local + q.length));
  }

  function workCard(wi) {
    var w = index.works[wi];
    var wid = index.work_ids[wi];
    var meta = [w.a || "—", w.b || wid, w.c || "", w.d || "—", w.cat || ""].filter(Boolean).join(" · ");
    return '<div class="result"><div class="result-title"><a href="' + escHtml(w.u) + '">' +
      escHtml(w.t) + '</a></div><div class="result-meta">' + escHtml(meta) + '</div></div>';
  }

  function curatedCard(c) {
    return '<div class="result"><div class="result-title"><a href="' + escHtml(c.u) + '">' +
      escHtml(c.t) + '</a> <span class="badge">' + escHtml(c.k) + '</span></div>' +
      (c.s ? '<div class="result-meta">' + escHtml(c.s) + '</div>' : '') + '</div>';
  }

  function unitCard(u, qNorm) {
    var wi = u[0];
    var w = index.works[wi];
    var heading = index.headings[u[3]] || "";
    var juan = index.juans[u[2]] || "";
    var href = w.u + "#" + u[1];
    var title = w.t + (heading ? " · " + heading : "") + " · juan " + juan;
    return '<div class="result"><div class="result-title"><a href="' + escHtml(href) + '">' +
      escHtml(title) + '</a></div><div class="result-meta">' + escHtml(w.a || "—") +
      ' · lb ' + escHtml((u[4] || "") + "–" + (u[5] || "")) + '</div><div class="snippet">' +
      withMark(u[6], qNorm, 190) + '</div></div>';
  }

  function renderResults() {
    if (!state) return;
    var st = state;
    var html = [];
    if (st.workMatches.length) {
      html.push('<section class="result-section"><h2>Works <span class="small">' +
        fmt(st.workMatches.length) + '</span></h2>' +
        st.workMatches.map(workCard).join("") + '</section>');
    }
    if (st.curatedMatches.length) {
      html.push('<section class="result-section"><h2>Curated matches <span class="small">' +
        fmt(st.curatedMatches.length) + '</span></h2>' +
        st.curatedMatches.map(curatedCard).join("") + '</section>');
    }
    if (st.qNorm) {
      if (st.groups.length) {
        html.push('<section class="result-section"><h2>Passages by work <span class="small">' +
          fmt(st.totalPassages) + ' across ' + fmt(st.groups.length) + ' work(s)</span></h2>');
        var groups = st.groups.slice(0, st.worksShown);
        groups.forEach(function (g, gi) {
          var w = index.works[g.wi];
          var headMeta = [w.a || "—", w.c || "", w.d || "—"].filter(Boolean).join(" · ");
          html.push('<div class="passage-group"><div class="group-head"><a class="group-title" href="' +
            escHtml(w.u) + '">' + escHtml(w.t) + '</a><span class="result-meta">' +
            escHtml(headMeta) + '</span><span class="badge">' + fmt(g.hits.length) +
            ' passage(s)</span></div>');
          for (var i = 0; i < g.shown; i++) html.push(unitCard(g.hits[i], st.qNorm));
          if (g.hits.length > g.shown) {
            if (g.shown < Math.min(g.hits.length, MAX_PER_WORK)) {
              html.push('<button type="button" class="more-btn" data-more-group="' + gi +
                '">Show more in this work (' +
                fmt(Math.min(STEP_PER_WORK, Math.min(g.hits.length, MAX_PER_WORK) - g.shown)) +
                ' more)</button>');
            } else {
              html.push('<p class="small">Showing ' + fmt(g.shown) + ' of ' + fmt(g.hits.length) +
                ' passages in this work; refine the query or open the work page.</p>');
            }
          }
          html.push('</div>');
        });
        if (st.groups.length > st.worksShown) {
          html.push('<button type="button" class="more-btn" data-more-works="1">Show next ' +
            Math.min(WORKS_PAGE, st.groups.length - st.worksShown) + ' work(s)</button>');
        }
        html.push('</section>');
      } else {
        html.push('<p class="small">No passages matched this query and filter set.</p>');
      }
    } else if (!st.workMatches.length && !st.curatedMatches.length) {
      html.push('<p class="small">No matching works or curated entries.</p>');
    }
    resultsEl.innerHTML = html.join("");
  }

  function runSearch() {
    if (!loaded) return;
    var raw = (qInput && qInput.value || "").trim();
    var rawL = raw.toLowerCase();
    var qNorm = normCJK(raw);
    if (!raw && !hasUnitFilters()) {
      state = null;
      resultsEl.innerHTML = "";
      syncLocation();
      setStatus("Enter a query or choose a filter. Full text is searched in the normalized CJK form; punctuation/spacing are ignored.");
      return;
    }
    syncLocation();
    var workMatches = [];
    for (var wi = 0; wi < index.works.length; wi++) {
      if (!workAllowed(wi)) continue;
      if (!rawL || workHay(wi).indexOf(rawL) !== -1) workMatches.push(wi);
    }
    workMatches.sort(function (a, b) {
      return index.works[a].t.localeCompare(index.works[b].t, "zh-Hans-CN");
    });
    if (workMatches.length > 200) workMatches = workMatches.slice(0, 200);
    var curatedMatches = [];
    if (!hasUnitFilters() && raw) {
      var cs = index.curated || [];
      var qNormLower = qNorm.toLowerCase();
      for (var ci = 0; ci < cs.length; ci++) {
        var c = cs[ci];
        if (c._h.indexOf(rawL) !== -1 || (qNorm && c._n.indexOf(qNormLower) !== -1)) {
          curatedMatches.push(c);
        }
      }
      curatedMatches.sort(function (a, b) {
        var am = (a._t.indexOf(rawL) !== -1 || (qNorm && a._tn.indexOf(qNormLower) !== -1)) ? 0 : 1;
        var bm = (b._t.indexOf(rawL) !== -1 || (qNorm && b._tn.indexOf(qNormLower) !== -1)) ? 0 : 1;
        return am - bm || a.t.localeCompare(b.t, "zh-Hans-CN");
      });
    }
    var groups = [];
    var totalPassages = 0;
    if (qNorm) {
      var units = index.units;
      var byWork = Object.create(null);
      for (var i = 0; i < units.length; i++) {
        var u = units[i];
        if (!workAllowed(u[0])) continue;
        if (u[6].indexOf(qNorm) !== -1) {
          totalPassages++;
          var arr = byWork[u[0]];
          if (!arr) {
            arr = [];
            byWork[u[0]] = arr;
            groups.push({wi: u[0], hits: arr, shown: INITIAL_PER_WORK});
          }
          arr.push(u);
        }
      }
      groups.sort(function (a, b) {
        return b.hits.length - a.hits.length ||
          index.works[a.wi].t.localeCompare(index.works[b.wi].t, "zh-Hans-CN");
      });
      groups.forEach(function (g) { g.shown = Math.min(INITIAL_PER_WORK, g.hits.length); });
    }
    state = {
      raw: raw, rawL: rawL, qNorm: qNorm,
      workMatches: workMatches, curatedMatches: curatedMatches,
      groups: groups, totalPassages: totalPassages, worksShown: WORKS_PAGE
    };
    renderResults();
    var bits = [];
    if (workMatches.length) bits.push(fmt(workMatches.length) + " matching work(s)");
    if (curatedMatches.length) bits.push(fmt(curatedMatches.length) + " curated match(es)");
    if (qNorm) bits.push(fmt(totalPassages) + " passage(s) across " + fmt(groups.length) + " work(s)");
    setStatus((bits.length ? bits.join(" · ") : "No matches") +
      (raw ? " for “" + raw + "”" : "") + (hasUnitFilters() ? " (filters applied)" : ""));
  }

  resultsEl.addEventListener("click", function (e) {
    var t = e.target;
    if (!t || !t.getAttribute || !state) return;
    var mg = t.getAttribute("data-more-group");
    if (mg !== null) {
      var g = state.groups[parseInt(mg, 10)];
      if (g) {
        g.shown = Math.min(Math.min(g.hits.length, MAX_PER_WORK), g.shown + STEP_PER_WORK);
        renderResults();
      }
      return;
    }
    if (t.getAttribute("data-more-works") !== null) {
      state.worksShown += WORKS_PAGE;
      renderResults();
    }
  });

  var timer = null;
  function schedule() { if (timer) clearTimeout(timer); timer = setTimeout(runSearch, 140); }
  applyLocationState();
  fetch("/assets/search-index.json").then(function (r) {
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  }).then(function (data) {
    index = data;
    loaded = true;
    (index.curated || []).forEach(function (c) {
      c._h = (c.h || "").toLowerCase();
      c._n = normCJK(c.h || "").toLowerCase();
      var title = (c.t || "") + " " + (c.s || "");
      c._t = title.toLowerCase();
      c._tn = normCJK(title).toLowerCase();
    });
    setStatus(fmt(index.units.length) + " units loaded across " + fmt(index.works.length) +
      " works. Search is done locally in your browser.");
    runSearch();
  }).catch(function (err) {
    setStatus("Could not load search index: " + err.message);
  });
  searchForm.addEventListener("submit", function (e) { e.preventDefault(); runSearch(); });
  if (qInput) qInput.addEventListener("input", schedule);
  [canonSel, dynSel, catSel, workSel].forEach(function (el) {
    if (el) el.addEventListener("change", schedule);
  });
})();
"""


if __name__ == "__main__":
    raise SystemExit(main())
