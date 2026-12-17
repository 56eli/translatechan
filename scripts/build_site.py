#!/usr/bin/env python3
"""Static site generator for Chan Wiki (Python stdlib + vanilla JS only).

Reads:
  data/manifest/cbeta_chan_manifest.json
  data/corpus/<work_id>.json
  data/curated/{masters,glossary,gongan,aliases,corpus_links,attributions,lineage_sources}.json
  data/books/{library,translations,articles,enrichments}.json (separate public library layer)

The geo-only OneDrive intake register (data/books/{intake,intake-listing}.json) is
never read or published by this public static build. Writes a deterministic,
read-only static site to dist/ (or --out PATH). No Node/npm, no framework, no
external CDN, no network access at build time.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
import zlib
from collections import Counter
from pathlib import Path

from validate_books import is_public_content_allowed, is_public_visible, is_reviewed

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
CORPUS = ROOT / "data" / "corpus"
CURATED = ROOT / "data" / "curated"
BOOKS = ROOT / "data" / "books"
DEFAULT_OUT = ROOT / "dist"

SITE_URL = "https://chanwiki.duckdns.org"

NAV = [
    ("home", "/index.html", "Home"),
    ("search", "/search.html", "Search"),
    ("reading", "/reading.html", "Daily Reading"),
    ("works", "/works.html", "Works"),
    ("books", "/books.html", "Book Library"),
    ("parallels", "/parallels.html", "Parallels"),
    ("masters", "/masters.html", "Masters & Lineage"),
    ("glossary", "/glossary.html", "Glossary"),
    ("gongan", "/gongan.html", "Gong'an"),
    ("scope", "/scope.html", "Scope"),
    ("assistant", "/assistant.html", "Ask"),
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
SEARCH_SHARD_TARGET_BYTES = 4 * 1024 * 1024

PARALLEL_RULE = "chanwiki.parallels.v1"
PARALLEL_SHINGLE = 8
PARALLEL_ANCHOR_DIV = 8
PARALLEL_MAX_WORKS = 12
PARALLEL_MAX_OCCURRENCES = 40
PARALLEL_MIN_OVERLAP = 30
PARALLEL_EXCERPT_CHARS = 32
PARALLEL_TOP_PER_WORK = 10

DAILY_RULE = "chanwiki.daily.v1"
DAILY_DAYS = 366
DAILY_MIN_CJK = 20
DAILY_MAX_CJK = 90
DAILY_MAX_DISPLAY = 140

ASSISTANT_API_PATH = "/assistant-api"


def esc(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def compact_json(data) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def pretty_json(data) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


def json_for_script(data) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")


def page(
    title: str,
    active: str,
    body: str,
    path: str = "/",
    description: str = "",
    og_type: str = "website",
    structured: dict | None = None,
    extra_head: str = "",
) -> str:
    nav = "\n".join(
        f'<a href="{href}"{" aria-current=\"page\"" if key == active else ""}>{esc(label)}</a>'
        for key, href, label in NAV
    )
    canonical = SITE_URL + path
    desc = description or "A provenance-first Classical Chinese Chan corpus (600–1400 CE) built mechanically from pinned CBETA XML P5 witnesses, with locators and citation exports."
    meta = [
        f'<link rel="canonical" href="{esc(canonical)}">',
        f'<meta name="description" content="{esc(desc)}">',
        f'<meta property="og:site_name" content="Chan Wiki">',
        f'<meta property="og:title" content="{esc(title)} — Chan Wiki">',
        f'<meta property="og:description" content="{esc(desc)}">',
        f'<meta property="og:type" content="{esc(og_type)}">',
        f'<meta property="og:url" content="{esc(canonical)}">',
        f'<meta name="chanwiki-assistant-api" content="{esc(ASSISTANT_API_PATH)}">',
    ]
    if structured is None:
        structured = {
            "@context": "https://schema.org",
            "@type": "WebSite" if path == "/" else "WebPage",
            "name": f"{title} — Chan Wiki" if path != "/" else "Chan Wiki",
            "url": canonical,
            "description": desc,
            "inLanguage": "en",
        }
    meta.append(f'<script type="application/ld+json">{json_for_script(structured)}</script>')
    if extra_head:
        meta.append(extra_head)
    head_extra = "\n".join(meta)
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} — Chan Wiki</title>
<link rel="stylesheet" href="/assets/style.css">
{head_extra}
</head>
<body>
<header class="site-header">
  <div class="wrap header-inner">
    <a class="brand" href="/index.html">Chan Wiki</a>
    <nav aria-label="Primary">{nav}</nav>
    <button type="button" id="theme-toggle" class="tool-btn" aria-pressed="false" title="Toggle dark mode (d)">Dark mode</button>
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
<div id="copy-toast" class="copy-toast" role="status" aria-live="polite"></div>
<script src="/assets/app.js" defer></script>
</body>
</html>
"""


def norm_cjk(text: str) -> str:
    return CJK_ONLY.sub("", text)


def apparatus_location(lb_start, lb_end) -> str:
    if lb_start and lb_end and lb_start != lb_end:
        return f"{lb_start}–{lb_end}"
    return lb_start or lb_end or ""


def render_apparatus(notes, variants) -> str:
    """Render captured notes/variant readings as a collapsed details block."""
    notes = list(notes or [])
    variants = list(variants or [])
    if not notes and not variants:
        return ""
    items = []
    for note in notes:
        loc = apparatus_location(note.get("lb_start"), note.get("lb_end"))
        meta = []
        if note.get("place"):
            meta.append(f"place: {note['place']}")
        if note.get("n"):
            meta.append(f"n: {note['n']}")
        meta_html = (
            f' <span class="apparatus-meta">{esc(" · ".join(meta))}</span>' if meta else ""
        )
        loc_html = (
            f' <span class="apparatus-loc">lb {esc(loc)}</span>'
            if loc
            else ""
        )
        items.append(
            f'<li class="apparatus-note" data-lb-start="{esc(note.get("lb_start") or "")}" '
            f'data-lb-end="{esc(note.get("lb_end") or "")}">'
            f'<span class="apparatus-kind">Note</span> '
            f'<span class="apparatus-text" lang="zh-Hant">{esc(note.get("text", ""))}</span>'
            f'{meta_html}{loc_html}</li>'
        )
    for variant in variants:
        loc = apparatus_location(variant.get("lb_start"), variant.get("lb_end"))
        witness_html = (
            f' <span class="witness">{esc(variant["witness"])}</span>'
            if variant.get("witness")
            else ""
        )
        loc_html = (
            f' <span class="apparatus-loc">lb {esc(loc)}</span>'
            if loc
            else ""
        )
        items.append(
            f'<li class="apparatus-variant" data-lb-start="{esc(variant.get("lb_start") or "")}" '
            f'data-lb-end="{esc(variant.get("lb_end") or "")}">'
            f'<span class="apparatus-kind">Variant</span> '
            f'<span class="lemma" lang="zh-Hant">{esc(variant.get("lemma", ""))}</span> → '
            f'<span class="reading" lang="zh-Hant">{esc(variant.get("reading", ""))}</span>'
            f'{witness_html}{loc_html}</li>'
        )
    total = len(notes) + len(variants)
    return (
        f'<details class="apparatus"><summary>Apparatus ({total})</summary>'
        f'<ul>{"".join(items)}</ul></details>'
    )


def build_parallels(units: list[tuple]) -> tuple[list, dict, dict, dict, dict]:
    """Find deterministic exact normalized-CJK overlaps between different works.

    Each unit is (work_index, unit_id, normalized, juan, heading, lb_start, lb_end).
    Returns (entries, page_top, page_counts, stats, method). Matches are exact
    textual overlaps, not claims of derivation or dependence.
    """
    if not units:
        method = {
            "rule": PARALLEL_RULE,
            "shingle_chars": PARALLEL_SHINGLE,
            "min_overlap_chars": PARALLEL_MIN_OVERLAP,
            "anchor_division": PARALLEL_ANCHOR_DIV,
            "max_works_per_shingle": PARALLEL_MAX_WORKS,
            "max_occurrences_per_shingle": PARALLEL_MAX_OCCURRENCES,
            "excerpt_chars": PARALLEL_EXCERPT_CHARS,
        }
        return [], {}, {}, {"units_indexed": 0, "shingle_buckets": 0, "entries": 0, "works_with_matches": 0}, method

    counts = Counter()
    for u in units:
        counts.update(u[2])
    total = sum(counts.values())
    target = max(1, total // PARALLEL_ANCHOR_DIV)
    anchor_chars: list[str] = []
    covered = 0
    for ch, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        anchor_chars.append(ch)
        covered += count
        if covered >= target:
            break
    anchor_re = re.compile("[" + re.escape("".join(anchor_chars)) + "]")
    pos_bits = max(1, max(len(u[2]) for u in units).bit_length())
    pos_mask = (1 << pos_bits) - 1

    index: dict[int, object] = {}
    for ui, u in enumerate(units):
        s = u[2]
        n = len(s)
        base = ui << pos_bits
        for m in anchor_re.finditer(s):
            i = m.start()
            if i + PARALLEL_SHINGLE > n:
                continue
            key = zlib.crc32(s[i:i + PARALLEL_SHINGLE].encode("utf-8"))
            packed = base | i
            old = index.get(key)
            if old is None:
                index[key] = packed
            elif isinstance(old, int):
                index[key] = [old, packed]
            else:
                old.append(packed)

    intervals: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
    matches: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
    for occs in index.values():
        if isinstance(occs, int) or len(occs) > PARALLEL_MAX_OCCURRENCES:
            continue
        unit_indexes = {o >> pos_bits for o in occs}
        works = {units[ui][0] for ui in unit_indexes}
        if len(works) < 2 or len(works) > PARALLEL_MAX_WORKS:
            continue
        n_occ = len(occs)
        for a in range(n_occ):
            oa = occs[a]
            uia = oa >> pos_bits
            pa = oa & pos_mask
            wa, _, sa = units[uia][0], units[uia][1], units[uia][2]
            for b in range(a + 1, n_occ):
                ob = occs[b]
                uib = ob >> pos_bits
                pb = ob & pos_mask
                wb, _, sb = units[uib][0], units[uib][1], units[uib][2]
                if wa == wb:
                    continue
                if uia < uib:
                    u1, u2, p1, p2, s1, s2 = uia, uib, pa, pb, sa, sb
                else:
                    u1, u2, p1, p2, s1, s2 = uib, uia, pb, pa, sb, sa
                if s1[p1:p1 + PARALLEL_SHINGLE] != s2[p2:p2 + PARALLEL_SHINGLE]:
                    continue  # crc32 collision guard
                ivs = intervals.get((u1, u2))
                if ivs:
                    covered_match = False
                    for la, lb, length in ivs:
                        if la <= p1 and p1 + PARALLEL_SHINGLE <= la + length and p2 - lb == p1 - la:
                            covered_match = True
                            break
                    if covered_match:
                        continue
                la = p1
                lb = p2
                while la > 0 and lb > 0 and s1[la - 1] == s2[lb - 1]:
                    la -= 1
                    lb -= 1
                ra = p1 + PARALLEL_SHINGLE
                rb = p2 + PARALLEL_SHINGLE
                n1 = len(s1)
                n2 = len(s2)
                while ra < n1 and rb < n2 and s1[ra] == s2[rb]:
                    ra += 1
                    rb += 1
                length = ra - la
                if length >= PARALLEL_MIN_OVERLAP:
                    if ivs is None:
                        intervals[(u1, u2)] = [(la, lb, length)]
                        matches[(u1, u2)] = [(la, lb, length)]
                    else:
                        ivs.append((la, lb, length))
                        matches[(u1, u2)].append((la, lb, length))

    entries: list[list] = []
    by_work: dict[int, list[tuple]] = {}
    work_counts: Counter = Counter()
    for (u1, u2), runs in matches.items():
        w1, id1, s1, juan1, head1, lb1a, lb1b = units[u1]
        w2, id2, s2, juan2, head2, lb2a, lb2b = units[u2]
        for la, _lb, length in runs:
            excerpt = s1[la:la + min(length, PARALLEL_EXCERPT_CHARS)]
            entries.append([w1, id1, lb1a, lb1b, w2, id2, lb2a, lb2b, length])
            work_counts[w1] += 1
            work_counts[w2] += 1
            by_work.setdefault(w1, []).append((length, w2, id2, lb2a, lb2b, juan2, head2, excerpt))
            by_work.setdefault(w2, []).append((length, w1, id1, lb1a, lb1b, juan1, head1, excerpt))
    entries.sort(key=lambda e: (e[0], e[4], e[1], e[5], e[2], e[3], e[6], e[7], -e[8]))
    page_top: dict[int, list[tuple]] = {}
    for wi, rows in by_work.items():
        rows.sort(key=lambda x: (-x[0], x[1], x[2], x[3], x[4], x[5], x[6], x[7]))
        page_top[wi] = rows[:PARALLEL_TOP_PER_WORK]
    stats = {
        "units_indexed": len(units),
        "shingle_buckets": len(index),
        "entries": len(entries),
        "works_with_matches": len(by_work),
    }
    method = {
        "rule": PARALLEL_RULE,
        "scope": "Normalized CJK-only text of units from different works",
        "shingle_chars": PARALLEL_SHINGLE,
        "min_overlap_chars": PARALLEL_MIN_OVERLAP,
        "anchor_chars": "".join(anchor_chars),
        "anchor_division": PARALLEL_ANCHOR_DIV,
        "anchor_coverage_permille": round(covered * 1000 / total),
        "max_works_per_shingle": PARALLEL_MAX_WORKS,
        "max_occurrences_per_shingle": PARALLEL_MAX_OCCURRENCES,
        "excerpt_chars": PARALLEL_EXCERPT_CHARS,
        "note": "Candidates are seeded by anchored 8-character shingles and capped common-formula buckets; matches are maximal exact character runs. This is deterministic textual-overlap evidence, not an exhaustive collation and not a claim of derivation.",
    }
    return entries, page_top, work_counts, stats, method


def assistant_panel_html(work_id: str = "") -> str:
    """Optional assistant panel: corpus ask box on /assistant.html, or passage-aware on work pages."""
    if work_id:
        context_html = (
            '<p class="small assistant-context">Asking about <span data-assistant-context-label>this work</span> '
            '<button type="button" class="tool-btn" data-assistant-context-clear="1">Use whole work</button></p>'
        )
    else:
        context_html = '<p class="small assistant-context">Asking across the public library.</p>'
    return (
        '<div class="assistant-box">'
        + context_html
        + '<form id="assistant-form" class="assistant-form" autocomplete="off">'
        '<label for="assistant-question">Your question</label>'
        '<textarea id="assistant-question" name="question" rows="2" maxlength="2000" placeholder="Ask about the public-library passages (e.g. 本來面目)"></textarea>'
        '<div class="assistant-actions"><button type="submit" id="assistant-submit">Ask</button>'
        '<button type="button" class="tool-btn" id="assistant-clear">Clear conversation</button></div>'
        '</form>'
        '<p id="assistant-status" class="status assistant-status" role="status" aria-live="polite">Checking assistant availability…</p>'
        '<div id="assistant-log" class="assistant-log" aria-live="polite"></div>'
        '<noscript><p class="small">The optional assistant needs JavaScript; the reading site works without it.</p></noscript>'
        '<p class="small">The assistant is optional and stays off unless the site owner enables it with a kill switch and the owner-approved daily request/token ceilings and per-client limits (UTC daily reset). It answers only from public-library passages, with numbered references for every item and original-language locators. The conversation is kept only in this browser tab\'s session storage until you clear it or close the tab; prompts are not stored by the server.</p>'
        '</div>'
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--clean", action="store_true", help="remove existing output directory first")
    args = ap.parse_args()
    out: Path = args.out
    if args.clean and out.exists():
        shutil.rmtree(out)
    (out / "works").mkdir(parents=True, exist_ok=True)
    (out / "articles").mkdir(parents=True, exist_ok=True)
    (out / "assets").mkdir(parents=True, exist_ok=True)
    (out / "index").mkdir(parents=True, exist_ok=True)
    (out / "data" / "books").mkdir(parents=True, exist_ok=True)
    (out / "export" / "works").mkdir(parents=True, exist_ok=True)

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
    curated_links_data = load_json(CURATED / "corpus_links.json")
    links_by_target: dict[str, list[dict]] = {}
    for link in curated_links_data["links"]:
        links_by_target.setdefault(link["target"], []).append(link)
    attributions_data = load_json(CURATED / "attributions.json")
    attribution_by_work = {w["work_id"]: w for w in attributions_data["works"]}
    lineage_sources_data = load_json(CURATED / "lineage_sources.json")
    lineage_profile_sources = {
        e["master_id"]: e
        for e in lineage_sources_data["entries"]
        if e.get("kind") == "profile" and e.get("master_id")
    }

    # ---------- Separate book / translation / article / master-enrichment layer ----------
    library_data = load_json(BOOKS / "library.json")
    translations_data = load_json(BOOKS / "translations.json")
    articles_data = load_json(BOOKS / "articles.json")
    enrichments_data = load_json(BOOKS / "enrichments.json")

    def _copy_json(rec: dict) -> dict:
        return json.loads(json.dumps(rec, ensure_ascii=False))

    public_books = [b for b in library_data.get("books", []) if is_public_visible(b)]
    public_related = [r for r in library_data.get("related_reading", []) if is_public_visible(r)]
    public_translations = [t for t in translations_data.get("translations", []) if is_public_visible(t)]
    public_articles = [a for a in articles_data.get("articles", []) if is_public_visible(a)]
    public_enrichments = [e for e in enrichments_data.get("enrichments", []) if is_public_visible(e)]

    book_by_id = {b["id"]: b for b in public_books}
    translation_by_id = {t["id"]: t for t in public_translations}
    article_by_id = {a["id"]: a for a in public_articles}
    master_name_by_id = {m["id"]: (m.get("name_en") or m["id"]) for m in masters}
    books_by_work: dict[str, list[dict]] = {}
    books_by_master: dict[str, list[dict]] = {}
    translations_by_work: dict[str, list[dict]] = {}
    articles_by_work: dict[str, list[dict]] = {}
    articles_by_master: dict[str, list[dict]] = {}
    enrichments_by_master: dict[str, list[dict]] = {}
    for b in public_books:
        for wid in b.get("linked_works") or []:
            books_by_work.setdefault(wid, []).append(b)
        for mid in b.get("linked_masters") or []:
            books_by_master.setdefault(mid, []).append(b)
    for t in public_translations:
        translations_by_work.setdefault(t["work_id"], []).append(t)
    for a in public_articles:
        for wid in a.get("linked_works") or []:
            articles_by_work.setdefault(wid, []).append(a)
        for mid in a.get("linked_masters") or []:
            articles_by_master.setdefault(mid, []).append(a)
    for e in public_enrichments:
        enrichments_by_master.setdefault(e["master_id"], []).append(e)

    def public_book_copy(rec: dict) -> dict:
        c = _copy_json(rec)
        if not is_public_content_allowed(rec):
            c["excerpt"] = None
        return c

    def public_translation_copy(rec: dict) -> dict:
        c = _copy_json(rec)
        if not is_public_content_allowed(rec):
            for seg in c.get("segments") or []:
                seg["text"] = None
            c["whole_work_text"] = None
        return c

    def public_article_copy(rec: dict) -> dict:
        c = _copy_json(rec)
        if not is_public_content_allowed(rec):
            c["body"] = None
        return c

    def public_enrichment_copy(rec: dict) -> dict:
        c = _copy_json(rec)
        if not is_public_content_allowed(rec):
            c["text"] = None
        return c

    public_library_snapshot = {
        "schema": library_data["schema"],
        "verified_date": library_data["verified_date"],
        "note": library_data["note"],
        "books": [public_book_copy(b) for b in public_books],
        "related_reading": [_copy_json(r) for r in public_related],
    }
    public_translations_snapshot = {
        "schema": translations_data["schema"],
        "verified_date": translations_data["verified_date"],
        "note": translations_data["note"],
        "translations": [public_translation_copy(t) for t in public_translations],
    }
    public_articles_snapshot = {
        "schema": articles_data["schema"],
        "verified_date": articles_data["verified_date"],
        "note": articles_data["note"],
        "articles": [public_article_copy(a) for a in public_articles],
    }
    public_enrichments_snapshot = {
        "schema": enrichments_data["schema"],
        "verified_date": enrichments_data["verified_date"],
        "note": enrichments_data["note"],
        "enrichments": [public_enrichment_copy(e) for e in public_enrichments],
    }

    def rights_badge(rec: dict) -> str:
        status = rec["provenance"]["rights"]["status"]
        if status == "cleared_public_display":
            return '<span class="badge">rights: cleared for public display</span>'
        if status == "metadata_link_only":
            return '<span class="badge warn">rights: metadata/link-only</span>'
        return '<span class="badge warn">rights: not cleared</span>'

    def review_badge(rec: dict) -> str:
        review = rec["provenance"]["review"]
        if review["status"] == "reviewed":
            return f'<span class="badge">reviewed {esc(review["reviewed_date"])}</span>'
        label = str(review["status"]).replace("_", " ")
        return f'<span class="badge warn">{esc(label)} — not reviewed; not published</span>'

    def metadata_only_note(rec: dict, what: str = "content") -> str:
        if is_public_content_allowed(rec):
            return ""
        review = rec["provenance"]["review"]
        if review["status"] != "reviewed":
            return (
                f'<p class="small book-metadata-only">Not reviewed and not published — '
                f'no {esc(what)} is displayed. Agent drafts are never authoritative.</p>'
            )
        return (
            f'<p class="small book-metadata-only">Metadata/link-only — no rights-cleared {esc(what)} '
            f'is displayed for this record.</p>'
        )

    def article_state_label(a: dict) -> str:
        if is_public_content_allowed(a) and a.get("body"):
            return f'reviewed {a["provenance"]["review"]["reviewed_date"]}'
        if not is_reviewed(a):
            return f'{str(a["provenance"]["review"]["status"]).replace("_", " ")} — not reviewed; not published'
        return "reviewed — metadata/link-only"

    def render_external_links(links, css: str = "book-links") -> str:
        links = list(links or [])
        if not links:
            return ""
        items = "".join(
            f'<li><a href="{esc(link["url"])}" rel="noopener">{esc(link["label"])}</a></li>'
            for link in links
        )
        return f'<ul class="{css}">{items}</ul>'

    def render_source_register(rec: dict) -> str:
        prov = rec["provenance"]
        rights = prov["rights"]
        review = prov["review"]
        hash_rev = []
        if prov.get("sha256"):
            hash_rev.append(f'SHA-256 <code class="hash">{esc(prov["sha256"])}</code>')
        if prov.get("revision"):
            hash_rev.append(f'revision <code>{esc(prov["revision"])}</code>')
        review_line = esc(review["status"])
        if review.get("reviewed_date"):
            review_line += f' · reviewed {esc(review["reviewed_date"])}'
        if review.get("reviewer"):
            review_line += f' · reviewer {esc(review["reviewer"])}'
        rows = [
            ("Source", f'{esc(prov["source"])} <span class="small">({esc(prov["source_type"])})</span>'),
            ("Capture date", esc(prov["capture_date"])),
            ("Hash / revision", " · ".join(hash_rev) if hash_rev else "—"),
            ("License / rights", f'{esc(rights["license"])} · status {esc(rights["status"])} · public display permission {esc(str(rights["public_display_permission"]).lower())}'),
            ("Rights evidence", esc(rights["evidence"])),
            ("Transformation notes", esc(prov["transformation_notes"])),
            ("Review", review_line),
        ]
        if rights.get("attribution"):
            rows.append(("Attribution", esc(rights["attribution"])))
        return '<dl class="meta-grid compact book-provenance">' + "".join(
            f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows
        ) + "</dl>"

    def master_link(mid: str) -> str:
        return f'<a href="/masters.html#master-{esc(mid)}">{esc(master_name_by_id.get(mid, mid))}</a>'

    def work_link(wid: str) -> str:
        title = entries.get(wid, {}).get("title") or wid
        return f'<a href="/works/{esc(wid)}.html">{esc(title)}</a>'

    def book_link(bid: str) -> str:
        b = book_by_id.get(bid)
        return f'<a href="/books.html#book-{esc(bid)}">{esc(b["title"] if b else bid)}</a>'

    def translation_link(tid: str) -> str:
        t = translation_by_id.get(tid)
        return f'<a href="/books.html#translation-{esc(tid)}">{esc(t["title"] if t else tid)}</a>'

    def article_link(aid: str, text: str | None = None) -> str:
        a = article_by_id.get(aid)
        label = text or (a["title"] if a else aid)
        if a and is_public_content_allowed(a):
            href = f'/articles/{esc(aid)}.html'
        else:
            href = f'/articles.html#article-{esc(aid)}'
        return f'<a href="{href}">{esc(label)}</a>'

    def render_sources(sources) -> str:
        items = []
        for src in sources or []:
            kind = src.get("kind")
            if kind == "book":
                label = book_link(src.get("id", ""))
            elif kind == "translation":
                label = translation_link(src.get("id", ""))
            elif kind == "work":
                wid = src.get("work_id", "")
                if src.get("unit_id"):
                    href = f'/works/{esc(wid)}.html#{esc(src["unit_id"])}'
                    loc = f'unit {esc(src["unit_id"])}'
                    if src.get("lb_start"):
                        loc += f' · lb {esc(src["lb_start"])}–{esc(src["lb_end"])}'
                    label = f'<a href="{href}">{esc(entries.get(wid, {}).get("title") or wid)}</a> <span class="small">{loc}</span>'
                else:
                    label = work_link(wid)
            else:
                label = esc(str(kind))
            locator = f' <span class="small">{esc(src.get("locator", ""))}</span>' if src.get("locator") else ""
            items.append(f"<li>{label}{locator}</li>")
        return f'<ul class="book-sources">{"".join(items)}</ul>'

    def render_book_card(b: dict, anchor_prefix: str = "book") -> str:
        creators = []
        for key, label in (("authors", "Author"), ("translators", "Translator"), ("editors", "Editor")):
            if b.get(key):
                creators.append(f'{label}: {esc(", ".join(b[key]))}')
        pub = b.get("publication") or {}
        linked = []
        for wid in b.get("linked_works") or []:
            linked.append(work_link(wid))
        for mid in b.get("linked_masters") or []:
            linked.append(master_link(mid))
        for aid in b.get("linked_articles") or []:
            if aid in article_by_id:
                linked.append(article_link(aid))
        linked_html = (
            f'<p class="small">Linked works / masters / articles: {" · ".join(linked)}</p>' if linked else ""
        )
        excerpt_html = ""
        if is_public_content_allowed(b) and b.get("excerpt"):
            excerpt_html = (
                f'<blockquote class="book-excerpt">{esc(b["excerpt"])}</blockquote>'
                '<p class="small">Rights-cleared excerpt. Book material is a separate reference layer, not witness evidence.</p>'
            )
        else:
            excerpt_html = metadata_only_note(b, "excerpt or text")
        return (
            f'<article class="card book-card" id="{esc(anchor_prefix)}-{esc(b["id"])}" '
            f'data-book-id="{esc(b["id"])}" data-rights-status="{esc(b["provenance"]["rights"]["status"])}" '
            f'data-review-status="{esc(b["provenance"]["review"]["status"])}">'
            f'<h2>{esc(b["title"])} <span class="small">{esc(b.get("kind", ""))} · {esc(b["language"])}</span></h2>'
            f'<p class="small book-badges">{rights_badge(b)} {review_badge(b)} '
            f'<span class="badge">visibility: public</span></p>'
            f'<p class="small">{esc(" · ".join(creators))} · edition: {esc(b.get("edition", ""))}'
            + (f' · ISBN: {esc(b["isbn"])}' if b.get("isbn") else "")
            + f' · {esc(pub.get("publisher", ""))}, {esc(pub.get("year", ""))} · copyright: {esc(pub.get("copyright", ""))}</p>'
            + (f'<p class="small">{esc(pub["notes"])}</p>' if pub.get("notes") else "")
            + linked_html
            + render_external_links(b.get("links"))
            + render_source_register(b)
            + excerpt_html
            + '</article>'
        )

    def render_translation_card(t: dict, anchor_prefix: str = "translation") -> str:
        wid = t["work_id"]
        method_badge = f'<span class="badge{" warn" if t["method"] == "machine" else ""}">method: {esc(t["method"])}</span>'
        if t.get("alignment") == "passage":
            locators = []
            for seg in t.get("segments") or []:
                href = f'/works/{esc(wid)}.html#{esc(seg["unit_id"])}'
                locators.append(
                    f'<li><a href="{href}">{esc(wid)}/{esc(seg["unit_id"])}</a> '
                    f'<span class="small">lb {esc(seg["lb_start"])}–{esc(seg["lb_end"])}</span></li>'
                )
            locator_html = f'<ul class="translation-locators">{"".join(locators)}</ul>'
        else:
            locator_html = (
                f'<p class="small">Whole-work fallback: <a href="/works/{esc(wid)}.html">{esc(wid)}</a> '
                f'({esc(entries.get(wid, {}).get("title") or wid)})</p>'
            )
        if is_public_content_allowed(t):
            if t.get("alignment") == "passage":
                seg_items = "".join(
                    f'<li><a href="/works/{esc(wid)}.html#{esc(seg["unit_id"])}">{esc(seg["unit_id"])} '
                    f'lb {esc(seg["lb_start"])}–{esc(seg["lb_end"])}</a>'
                    f'<blockquote class="translation-text">{esc(seg.get("text") or "")}</blockquote></li>'
                    for seg in t.get("segments") or []
                )
                content_html = f'<ul class="translation-segments">{seg_items}</ul>'
            else:
                content_html = f'<blockquote class="translation-text">{esc(t.get("whole_work_text") or "")}</blockquote>'
        else:
            content_html = metadata_only_note(t, "translation text")
        return (
            f'<article class="card translation-card" id="{esc(anchor_prefix)}-{esc(t["id"])}" '
            f'data-translation-id="{esc(t["id"])}" data-rights-status="{esc(t["provenance"]["rights"]["status"])}" '
            f'data-review-status="{esc(t["provenance"]["review"]["status"])}">'
            f'<h2>{esc(t["title"])} <span class="small">{esc(t["language"])} · {esc(t.get("alignment", ""))}</span></h2>'
            f'<p class="small book-badges">{rights_badge(t)} {review_badge(t)} {method_badge}</p>'
            f'<p class="small">Work: {work_link(wid)} · translator: {esc(t["translator"])} · '
            f'method: {esc(t["method"])} · source edition: {esc(t["source_edition"])}</p>'
            f'{locator_html}'
            + (
                f'<p class="small">Source book record(s): {" · ".join(book_link(bid) for bid in t.get("book_ids") or [] if bid in book_by_id)}</p>'
                if t.get("book_ids") else ""
            )
            + render_external_links(t.get("links"))
            + render_source_register(t)
            + content_html
            + '</article>'
        )

    def render_article_card(a: dict) -> str:
        published = is_public_content_allowed(a) and bool(a.get("body"))
        if published:
            status_html = (
                f'<p><a href="/articles/{esc(a["id"])}.html">Read the reviewed article</a> '
                f'<span class="small">reviewed {esc(a["provenance"]["review"]["reviewed_date"])}</span></p>'
            )
        else:
            status_html = metadata_only_note(a, "article text")
        linked = []
        for wid in a.get("linked_works") or []:
            linked.append(work_link(wid))
        for mid in a.get("linked_masters") or []:
            linked.append(master_link(mid))
        return (
            f'<article class="card article-card" id="article-{esc(a["id"])}" '
            f'data-article-id="{esc(a["id"])}" data-rights-status="{esc(a["provenance"]["rights"]["status"])}" '
            f'data-review-status="{esc(a["provenance"]["review"]["status"])}">'
            f'<h2>{esc(a["title"])} <span class="small">{esc(a.get("kind", ""))}</span></h2>'
            f'<p class="small book-badges">{rights_badge(a)} {review_badge(a)}</p>'
            f'<p>{esc(a.get("summary", ""))}</p>'
            + (f'<p class="small">Related: {" · ".join(linked)}</p>' if linked else "")
            + f'<p class="small">Sources:</p>{render_sources(a.get("sources"))}'
            + render_external_links(a.get("links"))
            + render_source_register(a)
            + status_html
            + '</article>'
        )

    def render_enrichment_card(e: dict) -> str:
        if is_public_content_allowed(e) and e.get("text"):
            text_html = f'<div class="book-enrichment-text">{esc(e["text"])}</div>'
        else:
            text_html = metadata_only_note(e, "enrichment text")
        return (
            f'<article class="card enrichment-card" id="enrichment-{esc(e["id"])}" '
            f'data-enrichment-id="{esc(e["id"])}" data-rights-status="{esc(e["provenance"]["rights"]["status"])}" '
            f'data-review-status="{esc(e["provenance"]["review"]["status"])}">'
            f'<h3>{esc(e["title"])} <span class="small">{esc(e.get("kind", ""))}</span></h3>'
            f'<p class="small book-badges">{rights_badge(e)} {review_badge(e)}</p>'
            f'<p class="small">Sources:</p>{render_sources(e.get("sources"))}'
            + render_external_links(e.get("links"))
            + render_source_register(e)
            + text_html
            + '</article>'
        )

    def render_related_reading_card(r: dict) -> str:
        linked = [work_link(wid) for wid in r.get("linked_works") or []]
        linked += [master_link(mid) for mid in r.get("linked_masters") or []]
        return (
            f'<article class="card related-reading-card" id="related-{esc(r["id"])}" '
            f'data-related-id="{esc(r["id"])}" data-review-status="{esc(r["provenance"]["review"]["status"])}">'
            f'<h3><a href="{esc(r["url"])}" rel="noopener">{esc(r["title"])}</a></h3>'
            f'<p class="small book-badges">{rights_badge(r)} {review_badge(r)} '
            f'<span class="badge warn">outside the library · not witness evidence</span></p>'
            f'<p>{esc(r.get("description", ""))}</p>'
            + (f'<p class="small">Related: {" · ".join(linked)}</p>' if linked else "")
            + render_source_register(r)
            + '</article>'
        )

    def render_work_book_layer(wid: str) -> str:
        books_here = books_by_work.get(wid, [])
        translations_here = translations_by_work.get(wid, [])
        articles_here = articles_by_work.get(wid, [])
        if not (books_here or translations_here or articles_here):
            return ""
        parts = [
            '<section class="book-layer work-book-layer" id="books-translations">',
            '<h2>Books, translations &amp; reference <span class="badge">separate layer</span></h2>',
            '<p class="small">This provenance-labeled layer sits beside the CBETA witness. Book, translation and article material is never witness evidence and does not alter the source text.</p>',
        ]
        if books_here:
            parts.append('<h3>Book / reference records</h3><div class="cards">')
            parts.extend(render_book_card(b, "work-book") for b in books_here)
            parts.append("</div>")
        if translations_here:
            parts.append('<h3>Translation layer</h3><div class="cards">')
            parts.extend(render_translation_card(t, "work-translation") for t in translations_here)
            parts.append("</div>")
        if articles_here:
            parts.append('<h3>Related reviewed articles</h3><ul class="book-article-links">')
            for a in articles_here:
                label = article_link(a["id"])
                parts.append(f'<li>{label} <span class="small">{esc(article_state_label(a))}</span></li>')
            parts.append("</ul>")
        parts.append("</section>")
        return "\n".join(parts)

    def render_work_attribution(rec: dict) -> str:
        parts = [f'<div class="work-attribution" data-work-id="{esc(rec["work_id"])}">']
        if rec.get("witness_attribution_only"):
            parts.append(
                '<p class="small"><span class="badge warn">witness byline attribution</span> '
                'Traditional ascription preserved from the witness; historical authorship is not asserted.</p>'
            )
        if rec.get("byline") is None:
            parts.append('<p class="small">Blank byline in CBETA metadata; no contributor is recorded (preserved as null).</p>')
        elif rec.get("contributors"):
            items = []
            for c in rec["contributors"]:
                auth = ""
                if c.get("authority_name") or c.get("authority_id"):
                    auth = " · authority " + esc(c.get("authority_name") or "")
                    if c.get("authority_id"):
                        auth += f' ({esc(c["authority_id"])})'
                    if c.get("authority_match") in ("contained", "normalized_variant"):
                        auth += f' · match {esc(c["authority_match"])}'
                raw = f' [raw {esc(c["raw_role"])}]' if c.get("raw_role") else ""
                items.append(
                    f'<li><span lang="zh-Hant">{esc(c["name"])}</span> — '
                    f'<code>{esc(c.get("role") or "unclassified")}</code>{raw}{auth}</li>'
                )
            parts.append('<ul class="attribution-list">' + "".join(items) + "</ul>")
        else:
            parts.append('<p class="small">Byline preserved without named contributors in CBETA metadata.</p>')
        if rec.get("unmatched_cbeta_contributors"):
            names = ", ".join(
                esc(x.get("name") or "") + (f' ({esc(x["authority_id"])})' if x.get("authority_id") else "")
                for x in rec["unmatched_cbeta_contributors"]
            )
            parts.append(f'<p class="small">Additional CBETA authority entry with no matching byline name: {names}.</p>')
        if rec.get("unattributed_byline_roles"):
            parts.append(
                '<p class="small">Byline role token(s) without named contributor: '
                + esc(", ".join(rec["unattributed_byline_roles"])) + '.</p>'
            )
        for note in rec.get("notes") or []:
            parts.append(f'<p class="small">{esc(note)}</p>')
        parts.append(
            f'<p class="small">Derived from committed manifest bylines and CBETA metadata <code>work-info</code> '
            f'at commit <code>{esc(attributions_data["source"]["metadata_commit"])}</code> '
            f'(MIT; accessed {esc(attributions_data["accessed_utc"])}); '
            f'byline <span lang="zh-Hant">{esc(rec.get("byline") or "—")}</span>.</p>'
        )
        parts.append("</div>")
        return "".join(parts)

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
    search_units_by_work: list[list] = []
    work_index = {wid: i for i, wid in enumerate(ordered_ids)}
    heading_ids: dict[str, int] = {}
    juan_ids: dict[str, int] = {}
    people_counts: Counter = Counter()
    people_titles: dict[str, Counter] = {}
    people_works: dict[str, list[str]] = {}
    total_units = 0
    total_chars = 0
    corpus_rules: Counter = Counter()
    parallel_units: list[tuple] = []
    daily_candidates: list[dict] = []

    for seq, wid in enumerate(ordered_ids):
        work = load_json(CORPUS / f"{wid}.json")
        entry = entries[wid]
        if work["work_id"] != wid:
            raise ValueError(f"{wid}: corpus work_id mismatch")
        corpus_rules[work["provenance"]["extraction_rule"]] += 1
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
        canonical_url = f'{SITE_URL}/works/{wid}.html'
        citation_text = f'Chan Wiki. 《{work["title"]}》 (CBETA {work["cbeta_id"]}). Pinned CBETA XML P5 witness, revision {revision}. {canonical_url}'
        parts = [
            f'<article class="work-page" data-work-id="{esc(wid)}" data-cbeta-id="{esc(work["cbeta_id"])}" data-title="{esc(work["title"])}" data-canonical="{esc(canonical_url)}">',
            f'<p class="crumbs"><a href="/works.html">Works</a> / {esc(work["cbeta_id"])}</p>',
            f'<h1 lang="zh-Hant">{esc(work["title"])}</h1>',
            f'<p class="subtitle" lang="zh-Hant">{esc(work["author"] or "Author not recorded")} · {esc(work["extent"] or "")} · {esc(work["dynasty"] or "dynasty not recorded")}</p>',
            f'<p class="work-actions"><a href="/search.html?work={esc(wid)}">Search within this work</a> · <a href="/parallels.html#work-{esc(wid)}">Parallel passages</a> · <a href="#cite">Cite &amp; export</a> · <a href="#provenance">Provenance</a></p>',
            f'<p class="work-stats">{meta["units"]:,} units · {meta["juans"]} juan/fascicles · {meta["characters"]:,} CJK characters · lb {esc(meta["first_lb"])}–{esc(meta["last_lb"])}</p>',
            '<div class="reading-tools" role="group" aria-label="Reading display controls">',
            '<span class="small">Display:</span>',
            '<button type="button" class="tool-btn" id="font-smaller" title="Smaller text (-)">A−</button>',
            '<button type="button" class="tool-btn" id="font-larger" title="Larger text (+)">A+</button>',
            '<button type="button" class="tool-btn" id="line-height-toggle" aria-pressed="false" title="Cycle line spacing (l)">Line spacing</button>',
            '<button type="button" class="tool-btn" id="vertical-toggle" aria-pressed="false" title="Toggle vertical writing (t)">Vertical text</button>',
            '<button type="button" class="tool-btn" id="quiet-toggle" aria-pressed="false" title="Quiet reading: hide page chrome (f)">Quiet reading</button>',
            '<span class="small shortcut-hint">Shortcuts: j/k next/prev passage · [ / ] prev/next work · c copy work citation · d dark mode · l line spacing · t vertical text · f quiet reading · Esc exit quiet</span>',
            '</div>',
            '<button type="button" class="tool-btn quiet-exit" id="quiet-exit" title="Exit quiet reading (Esc)">Exit quiet reading</button>',
            f'<details class="assistant-panel" id="assistant-panel" data-assistant-panel data-assistant-work="{esc(wid)}" data-assistant-title="{esc(work["title"])}"><summary>Ask about this work or passage (optional)</summary>{assistant_panel_html(wid)}</details>',
        ]
        notes_by_unit: dict[str, list[dict]] = {}
        variants_by_unit: dict[str, list[dict]] = {}
        orphan_notes: list[dict] = []
        orphan_variants: list[dict] = []
        for note in work.get("notes", []):
            if note.get("unit_id"):
                notes_by_unit.setdefault(note["unit_id"], []).append(note)
            else:
                orphan_notes.append(note)
        for variant in work.get("variants", []):
            if variant.get("unit_id"):
                variants_by_unit.setdefault(variant["unit_id"], []).append(variant)
            else:
                orphan_variants.append(variant)
        body_parts = ['<div class="body-text" lang="zh-Hant">']
        toc_items: list[tuple[str, str]] = []
        juan_links: list[tuple[str, str]] = []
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
                juan_links.append((jid, f"Juan {u['juan']}"))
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
            if DAILY_MIN_CJK <= len(u["normalized"]) <= DAILY_MAX_CJK and len(u["text"]) <= DAILY_MAX_DISPLAY:
                daily_candidates.append(
                    {
                        "work_id": wid,
                        "title": work["title"],
                        "author": work["author"] or "",
                        "cbeta_id": work["cbeta_id"],
                        "unit_id": u["id"],
                        "juan": u["juan"],
                        "heading": u["heading"] or "",
                        "lb_start": lb0,
                        "lb_end": lb1,
                        "text": u["text"],
                    }
                )
            unit_apparatus = render_apparatus(
                notes_by_unit.get(u["id"]), variants_by_unit.get(u["id"])
            )
            if unit_apparatus:
                body_parts.append(unit_apparatus)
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
            if len(juan_links) > 1:
                parts.append(
                    '<nav class="juan-nav" aria-label="Juan navigation">'
                    + " ".join(
                        f'<a href="#{esc(jid)}">{esc(label)}</a>'
                        for jid, label in juan_links
                    )
                    + '</nav>'
                )
        parts.extend(body_parts)
        orphan_apparatus = render_apparatus(orphan_notes, orphan_variants)
        if orphan_apparatus:
            parts.append(f'<section class="work-apparatus">{orphan_apparatus}</section>')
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
        parts.extend([
            '<section class="citation-box" id="cite">',
            '<h2>Cite &amp; export</h2>',
            f'<p id="work-citation" class="citation-text">{esc(citation_text)}</p>',
            '<p class="small">Passage citations: click a line number (<code>lb</code>) beside any passage to copy its locator citation and stable URL. Export this work: '
            f'<a href="/export/works/{esc(wid)}.txt" download>.txt</a> · <a href="/export/works/{esc(wid)}.json" download>.json</a> · '
            f'<a href="/export/works/{esc(wid)}.json" target="_blank" rel="noopener">view JSON</a></p>',
            '<p><button type="button" class="copy-btn" data-copy-target="work-citation">Copy work citation</button></p>',
            '</section>',
        ])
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
            f'<dt>Structured attribution</dt><dd>{render_work_attribution(attribution_by_work[wid])}</dd>',
            '</dl>',
            '</section>',
        ])
        parts.append(render_work_book_layer(wid))
        parts.append('</article>')
        work_description = (
            f'{work["author"] or "Author not recorded"} · {work["dynasty"] or "dynasty not recorded"} · '
            f'{meta["units"]:,} units · CBETA {work["cbeta_id"]}. Read with locators, citation and provenance.'
        )
        structured = {
            "@context": "https://schema.org",
            "@type": "CreativeWork",
            "name": work["title"],
            "identifier": work["cbeta_id"],
            "url": canonical_url,
            "inLanguage": "zh-Hant",
            "isPartOf": {
                "@type": "Collection",
                "name": "Chan Wiki",
                "url": SITE_URL + "/",
            },
            "description": work_description,
        }
        if work.get("author"):
            structured["author"] = {"@type": "Person", "name": work["author"]}
        (out / "works" / f"{wid}.html").write_text(
            page(
                f'{work["title"]} ({work["cbeta_id"]})',
                "works",
                "\n".join(parts),
                path=f"/works/{wid}.html",
                description=work_description,
                og_type="article",
                structured=structured,
            ),
            encoding="utf-8",
        )
        # Deterministic per-work downloads: plain text with locators, and the corpus JSON.
        export_lines = [
            work["title"],
            f'CBETA {work["cbeta_id"]} · {work["author"] or "Author not recorded"} · {work["extent"] or ""} · {work["dynasty"] or "dynasty not recorded"}',
            f'Source: CBETA XML P5 revision {prov["source_revision"]}; source SHA-256 {prov["source_sha256"]}',
            f'Work digest: {work["digest"]}',
            f'Citation: {citation_text}',
            f'Canonical JSON: {SITE_URL}/export/works/{wid}.json',
            "",
        ]
        prev_export_juan = None
        prev_export_heading = None
        for u in work["units"]:
            if u["juan"] != prev_export_juan:
                prev_export_juan = u["juan"]
                export_lines.append(f'== Juan {u["juan"]} ==')
                prev_export_heading = None
            if u["heading"] and u["heading"] != prev_export_heading:
                export_lines.append(f'## {u["heading"]}')
                prev_export_heading = u["heading"]
            if u["type"] == "verse":
                export_lines.append(f'[{u["id"]} lb {u["lb_start"]}–{u["lb_end"]}]')
                export_lines.extend("  " + line for line in u["text"].split("\n"))
            else:
                export_lines.append(f'[{u["id"]} lb {u["lb_start"]}–{u["lb_end"]}] {u["text"]}')
        (out / "export" / "works" / f"{wid}.txt").write_text("\n".join(export_lines) + "\n", encoding="utf-8")
        (out / "export" / "works" / f"{wid}.json").write_text(pretty_json(work), encoding="utf-8")

        work_search_units = []
        for u in work["units"]:
            h = u["heading"] or ""
            j = u["juan"] or ""
            if h not in heading_ids:
                heading_ids[h] = len(heading_ids)
            if j not in juan_ids:
                juan_ids[j] = len(juan_ids)
            work_search_units.append(
                [work_index[wid], u["id"], juan_ids[j], heading_ids[h], u["lb_start"], u["lb_end"], u["normalized"]]
            )
            if len(u["normalized"]) >= PARALLEL_MIN_OVERLAP:
                parallel_units.append(
                    (seq, u["id"], u["normalized"], u["juan"], u["heading"], u["lb_start"], u["lb_end"])
                )
        search_units_by_work.append(work_search_units)

    parallel_entries, parallel_page_top, parallel_work_counts, parallel_stats, parallel_method = build_parallels(parallel_units)
    del parallel_units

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
    parallels_index = {
        "schema": PARALLEL_RULE,
        "verified": False,
        "note": "Automatic mechanical cross-work exact-overlap index; unverified and incomplete under documented thresholds. Shows textual evidence only and does not assert derivation, direction, or dependence.",
        "method": parallel_method,
        "work_ids": ordered_ids,
        "counts": parallel_stats,
        "entries": parallel_entries,
    }
    (out / "index" / "parallels.json").write_text(compact_json(parallels_index) + "\n", encoding="utf-8")
    del parallel_entries
    (out / "data" / "manifest.json").write_text(pretty_json(manifest), encoding="utf-8")
    (out / "data" / "attributions.json").write_text(pretty_json(attributions_data), encoding="utf-8")
    (out / "data" / "lineage_sources.json").write_text(pretty_json(lineage_sources_data), encoding="utf-8")

    # Deterministic daily reading rhythm: a fixed 366-day cycle over corpus units.
    if not daily_candidates:
        daily_selected = []
    elif len(daily_candidates) >= DAILY_DAYS:
        nc = len(daily_candidates)
        daily_selected = [daily_candidates[(i * nc) // DAILY_DAYS] for i in range(DAILY_DAYS)]
    else:
        daily_selected = list(daily_candidates)
    daily_entries = []
    for i, cand in enumerate(daily_selected, start=1):
        daily_entries.append(
            {
                "day": i,
                "work_id": cand["work_id"],
                "title": cand["title"],
                "author": cand["author"],
                "cbeta_id": cand["cbeta_id"],
                "unit_id": cand["unit_id"],
                "juan": cand["juan"],
                "heading": cand["heading"],
                "lb_start": cand["lb_start"],
                "lb_end": cand["lb_end"],
                "text": cand["text"],
                "url": f'/works/{cand["work_id"]}.html#{cand["unit_id"]}',
            }
        )
    daily_index = {
        "schema": DAILY_RULE,
        "release_date": release_date,
        "source_revision": revision,
        "note": "Static deterministic daily reading rhythm. Each calendar day maps to one passage in a fixed cycle over qualifying corpus units, the same for every reader. Selection happens in the browser from the local date; the site stores no reading state and performs no tracking.",
        "method": {
            "rule": DAILY_RULE,
            "cycle_days": DAILY_DAYS,
            "min_cjk_chars": DAILY_MIN_CJK,
            "max_cjk_chars": DAILY_MAX_CJK,
            "max_display_chars": DAILY_MAX_DISPLAY,
            "selection": "qualifying units in manifest/unit order, sampled at evenly spaced positions for a full cycle",
        },
        "count": len(daily_entries),
        "entries": daily_entries,
    }
    (out / "index" / "daily.json").write_text(compact_json(daily_index) + "\n", encoding="utf-8")

    # ---------- Sanctuary home, daily reading, and Search ----------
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
  <label>Order
    <select id="sort-order">
      <option value="relevance">Relevance (most passages per work)</option>
      <option value="title">Work title</option>
      <option value="work">Manifest order</option>
    </select>
  </label>
</div>"""
    search_body = f"""
<section class="hero">
  <h1>Search the collection</h1>
  <p>Full-text client-side search across {len(works_meta)} works and {total_units:,} structurally extracted units ({total_chars:,} CJK characters) from the pinned CBETA XML P5 witness set. Search is performed in your browser; no login, no server query.</p>
</section>
<form id="search-form" class="search-form" role="search" method="get" action="/search.html">
  <label for="search-q">Search text, title, or author</label>
  <div class="search-row">
    <input id="search-q" name="q" type="search" placeholder="e.g. &quot;本來面目&quot; 趙州 -無門關" autocomplete="off" autofocus>
    <button type="submit">Search</button>
  </div>
  <p class="small">Query syntax: quoted phrases (&quot;…&quot;), whitespace-separated AND terms, and -term exclusion over normalized CJK. Metadata loads first; passage shards load on demand.</p>
  {filters}
</form>
<p id="search-status" class="status" aria-live="polite">Loading search index…</p>
<div id="search-results" class="results"></div>
<noscript><p>Client-side search requires JavaScript. You can still browse <a href="/works.html">Works</a>, <a href="/masters.html">Masters</a>, <a href="/glossary.html">Glossary</a>, and <a href="/gongan.html">Gong'an</a>.</p></noscript>
"""
    (out / "search.html").write_text(page("Search", "search", search_body, path="/search.html", description=f"Full-text client-side search across {len(works_meta)} works and {total_units:,} structurally extracted units from the pinned CBETA XML P5 Chan corpus."), encoding="utf-8")

    reading_body = f"""
<section class="daily-room">
  <h1>Daily Reading</h1>
  <p class="lead">A quiet, static reading rhythm: each calendar day points to one passage from the Chan corpus in a fixed 366-day sequence. Every reader sees the same passage for the same date. The day is computed locally in your browser — no login, no cookies, no reading state stored, and no tracking. Display preferences (theme, text size, line spacing, vertical text) may be kept in your browser's local storage.</p>
  <article class="card daily-reading" id="daily-reading" data-daily-page="1">
    <p class="small">Loading today's passage…</p>
  </article>
  <noscript><p>Selecting today's passage needs JavaScript to read the local date. You can still <a href="/works.html">browse the works</a> directly.</p></noscript>
  <p class="small">The cycle is generated mechanically (<code>{DAILY_RULE}</code>) from qualifying corpus units in manifest order, sampled evenly across the full corpus. It is a reading rhythm, not a recommendation or a claim of authority. See <a href="/about.html">About &amp; Provenance</a>.</p>
</section>
"""
    (out / "reading.html").write_text(page("Daily Reading", "reading", reading_body, path="/reading.html", description="A static, deterministic, zero-tracking daily reading rhythm over the Chan corpus."), encoding="utf-8")

    sanctuary_body = f"""
<section class="sanctuary">
  <p class="eyebrow">Chan Wiki</p>
  <h1>A quiet room for reading Chan.</h1>
  <p class="sanctuary-lead">A provenance-first library of Classical Chinese Chan texts (600–1400 CE), mechanically extracted from pinned CBETA witnesses. Read slowly, cite precisely, and follow every passage back to its source.</p>
  <form id="home-search-form" class="search-form sanctuary-search" role="search" method="get" action="/search.html">
    <label for="home-search-q">Search the collection</label>
    <div class="search-row">
      <input id="home-search-q" name="q" type="search" placeholder="Text, title, or author" autocomplete="off">
      <button type="submit">Search</button>
    </div>
    <p class="small">Searches the full corpus in your browser; no login, no server query.</p>
  </form>
  <section class="card today-card" id="today-reading" data-daily-home="1" aria-labelledby="today-reading-heading">
    <h2 id="today-reading-heading">Today's reading</h2>
    <p class="small">A fixed daily passage from the corpus, the same for every reader. <a href="/reading.html">Enter the daily reading room</a>.</p>
    <div id="today-reading-body" class="daily-teaser"><p class="small">Open the <a href="/reading.html">daily reading room</a> to read today's passage.</p></div>
  </section>
  <nav class="entrances" aria-label="Library entrances">
    <a class="entrance" href="/works.html"><span class="entrance-title">Begin with a work</span><span class="small">Read a full text with juan and heading navigation, locators, and citation exports.</span></a>
    <a class="entrance" href="/books.html"><span class="entrance-title">Book Library</span><span class="small">Separate provenance-labeled book, translation and reference layer; never witness evidence.</span></a>
    <a class="entrance" href="/reading.html"><span class="entrance-title">Daily Reading</span><span class="small">A deterministic, zero-tracking daily passage and reading rhythm.</span></a>
    <a class="entrance" href="/masters.html"><span class="entrance-title">Masters &amp; Lineage</span><span class="small">Curated teacher/disciple profiles and lineage traces linked to verified passages.</span></a>
    <a class="entrance" href="/about.html"><span class="entrance-title">About &amp; Provenance</span><span class="small">Witness pinning, dated inclusion decisions, extraction rules, and citation model.</span></a>
  </nav>
</section>
"""
    (out / "index.html").write_text(page("Home", "home", sanctuary_body, path="/", description="A quiet sanctuary entrance to a provenance-first Classical Chinese Chan corpus (600–1400 CE), with search one step away and a deterministic daily reading rhythm."), encoding="utf-8")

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
    (out / "works.html").write_text(page("Works", "works", works_body, path="/works.html", description=f"Browse {len(works_meta)} included Chan works with metadata, locators and provenance."), encoding="utf-8")

    # ---------- Separate Book Library and Articles surfaces ----------
    book_cards = "".join(render_book_card(b) for b in public_books)
    books_empty = (
        '<p class="card empty-state" id="books-empty">No book or reference records are registered yet. '
        'The owner OneDrive intake (issue #141) is recorded in a geo-only fail-closed source register; '
        'the public register stays empty until owner rights classification and review. '
        'External related reading is never hosted here.</p>'
        if not public_books else ""
    )
    translation_cards = "".join(render_translation_card(t) for t in public_translations)
    translations_empty = (
        '<p class="card empty-state" id="translations-empty">No public translations are registered yet. '
        'The translation layer schema is separate from the witness corpus; machine or agent drafts are never '
        'authoritative and cannot publish without review and recorded rights permission.</p>'
        if not public_translations else ""
    )
    article_links_list = "".join(
        f'<li>{article_link(a["id"])} <span class="small">{rights_badge(a)} {review_badge(a)}</span></li>'
        for a in public_articles
    )
    articles_summary = (
        f'<ul class="book-article-links">{article_links_list}</ul>'
        if public_articles
        else '<p class="small">No reviewed articles are registered yet.</p>'
    )
    enrichment_links_list = "".join(
        f'<li>{master_link(e["master_id"])} — {esc(e["title"])} '
        f'<span class="small">{rights_badge(e)} {review_badge(e)}</span></li>'
        for e in public_enrichments
    )
    enrichments_summary = (
        f'<ul class="book-article-links">{enrichment_links_list}</ul>'
        if public_enrichments
        else '<p class="small">No public Chan Masters enrichments are registered yet.</p>'
    )
    related_cards = "".join(render_related_reading_card(r) for r in public_related)
    related_empty = (
        '<p class="small">No external related reading is registered in the public library.</p>'
        if not public_related else ""
    )
    books_body = f"""
<h1>Book Library</h1>
<p class="lead">A separate, provenance-labeled book and reference layer standing beside the CBETA witness corpus. Books, translations, articles and master enrichments are <strong>never witness evidence</strong> and are never mixed into <code>data/corpus</code> or the source text.</p>
<p class="small">Rights first: public display of any excerpt, translation text, article body or enrichment requires public visibility, recorded rights permission and human review. Otherwise records remain metadata/link-only. Draft or unreviewed material is labeled not reviewed; not published. <code>geo</code>/owner-only records are not emitted into public pages, search, exports or public data copies.</p>
<section id="library-books">
<h2>Books &amp; reference records <span class="small">({len(public_books)} public)</span></h2>
{books_empty}
<div class="cards">{book_cards}</div>
</section>
<section id="library-translations">
<h2>Translations layer <span class="small">({len(public_translations)} public)</span></h2>
<p class="small">Translation records use passage/unit locators (<code>work_id</code>, <code>unit_id</code>, <code>lb</code> range) where possible or a whole-work fallback, and record translator/method, source edition, license, review status and provenance.</p>
{translations_empty}
<div class="cards">{translation_cards}</div>
</section>
<section id="library-articles">
<h2>Chan Wiki articles <span class="small">({len(public_articles)} public)</span></h2>
<p class="small">Reviewed articles are ordinary Chan Wiki pages with sources and review dates, distinct from mechanically extracted witness pages. See the <a href="/articles.html">Articles</a> surface.</p>
{articles_summary}
</section>
<section id="library-enrichments">
<h2>Chan Masters enrichments <span class="small">({len(public_enrichments)} public)</span></h2>
<p class="small">Book-sourced enrichments appear on the <a href="/masters.html">Masters &amp; Lineage</a> profiles, separate from the curated seed profile and automatic index.</p>
{enrichments_summary}
</section>
<section id="related-reading" class="external-reading">
<h2>External related reading</h2>
<p class="small"><span class="badge warn">outside the library</span> External links are related reading only. They are outside the library, never hosted book content, and never witness evidence.</p>
{related_empty}
<div class="cards">{related_cards}</div>
</section>
<section id="library-data">
<h2>Public data copies</h2>
<p class="small">Public-safe filtered copies (restricted records and uncleared content removed): <a href="/data/books/library.json">library.json</a> · <a href="/data/books/translations.json">translations.json</a> · <a href="/data/books/articles.json">articles.json</a> · <a href="/data/books/enrichments.json">enrichments.json</a>. The source register of record is <code>data/books/</code>; the geo-only OneDrive intake register is not published publicly. See <code>docs/BOOKS.md</code>.</p>
</section>
"""
    (out / "books.html").write_text(
        page(
            "Book Library",
            "books",
            books_body,
            path="/books.html",
            description="Separate provenance-labeled book, translation, article and Chan Masters enrichment layer beside the CBETA witness corpus, with fail-closed rights and review labels.",
        ),
        encoding="utf-8",
    )

    article_cards = "".join(render_article_card(a) for a in public_articles)
    articles_empty = (
        '<p class="card empty-state" id="articles-empty">No Chan Wiki articles are registered yet. '
        'Reviewed articles are ordinary pages with sources and review dates; agent drafts never auto-publish.</p>'
        if not public_articles else ""
    )
    articles_body = f"""
<h1>Chan Wiki Articles</h1>
<p class="lead">Reviewed articles created from book and verified source material. They are ordinary reviewed pages — no separate “explanations” label — distinct from mechanically extracted witness pages, and never witness evidence.</p>
<p class="small">Every public article carries sources and review dates. An article body is published only when visibility is public, rights permit public display and the article is reviewed. Draft/unreviewed articles are labeled and not published; <code>geo</code>/owner-only articles do not appear here.</p>
{articles_empty}
<div class="cards">{article_cards}</div>
"""
    (out / "articles.html").write_text(
        page(
            "Chan Wiki Articles",
            "books",
            articles_body,
            path="/articles.html",
            description="Reviewed Chan Wiki articles with sources and review dates, separate from witness pages and governed by fail-closed rights and review rules.",
        ),
        encoding="utf-8",
    )
    published_article_ids = []
    for a in public_articles:
        if not (is_public_content_allowed(a) and a.get("body")):
            continue
        published_article_ids.append(a["id"])
        canonical_url = f'{SITE_URL}/articles/{a["id"]}.html'
        linked = [work_link(wid) for wid in a.get("linked_works") or []]
        linked += [master_link(mid) for mid in a.get("linked_masters") or []]
        paras = "".join(
            f'<p>{esc(p).replace(chr(10), "<br>")}</p>'
            for p in a["body"].split("\n\n") if p.strip()
        )
        article_detail = f"""
<article class="article-page" data-article-id="{esc(a["id"])}">
  <p class="crumbs"><a href="/articles.html">Articles</a> / {esc(a["id"])}</p>
  <h1>{esc(a["title"])}</h1>
  <p class="subtitle">{esc(a.get("summary", ""))}</p>
  <p class="small book-badges">{rights_badge(a)} {review_badge(a)} <span class="badge">reviewed page</span></p>
  <div class="article-body">{paras}</div>
  {('<p class="small">Related: ' + ' · '.join(linked) + '</p>') if linked else ""}
  <section class="article-sources"><h2>Sources</h2>{render_sources(a.get("sources"))}</section>
  <section class="provenance-box"><h2>Provenance</h2>{render_source_register(a)}</section>
  <p class="small">This is a reviewed Chan Wiki article, distinct from witness pages and never witness evidence.</p>
</article>
"""
        (out / "articles" / f'{a["id"]}.html').write_text(
            page(
                a["title"],
                "books",
                article_detail,
                path=f'/articles/{a["id"]}.html',
                description=a.get("summary", ""),
                og_type="article",
                structured={
                    "@context": "https://schema.org",
                    "@type": "Article",
                    "name": a["title"],
                    "url": canonical_url,
                    "inLanguage": "en",
                    "datePublished": a["provenance"]["review"]["reviewed_date"],
                    "isPartOf": {"@type": "Collection", "name": "Chan Wiki", "url": SITE_URL + "/"},
                },
            ),
            encoding="utf-8",
        )
    (out / "data" / "books" / "library.json").write_text(pretty_json(public_library_snapshot), encoding="utf-8")
    (out / "data" / "books" / "translations.json").write_text(pretty_json(public_translations_snapshot), encoding="utf-8")
    (out / "data" / "books" / "articles.json").write_text(pretty_json(public_articles_snapshot), encoding="utf-8")
    (out / "data" / "books" / "enrichments.json").write_text(pretty_json(public_enrichments_snapshot), encoding="utf-8")

    # ---------- Curated-to-corpus evidence ----------
    link_works: dict[str, dict] = {}

    def curated_evidence(target: str, heading: str) -> str:
        links = links_by_target.get(target)
        if not links:
            raise ValueError(f"missing curated corpus link for {target}")
        verified_date = curated_links_data["verified_date"]
        items = []
        for link in links:
            wid = link["work_id"]
            if wid not in link_works:
                link_works[wid] = load_json(CORPUS / f"{wid}.json")
            work = link_works[wid]
            unit = next((u for u in work["units"] if u["id"] == link["unit_id"]), None)
            if unit is None:
                raise ValueError(f"{target}: missing unit {wid}/{link['unit_id']}")
            href = f'/works/{esc(wid)}.html#{esc(link["unit_id"])}'
            note = f'<p class="small link-note">{esc(link["note"])}</p>' if link.get("note") else ""
            items.append(
                f'<div class="curated-link">'
                f'<p class="small"><a class="corpus-locator" href="{href}" data-work-id="{esc(wid)}" data-unit-id="{esc(link["unit_id"])}" data-lb-start="{esc(link["lb_start"])}" data-lb-end="{esc(link["lb_end"])}">'
                f'{esc(work["title"])} ({esc(work["cbeta_id"])}) · {esc(link["unit_id"])} · lb {esc(link["lb_start"])}–{esc(link["lb_end"])}</a></p>'
                f'<blockquote class="curated-passage" lang="zh-Hant" cite="{href}">{esc(link["quote"])}</blockquote>'
                f'{note}</div>'
            )
        return (
            f'<div class="curated-links" data-target="{esc(target)}">'
            f'<p class="small"><span class="badge">curated map</span> {esc(heading)} · verified {esc(verified_date)}</p>'
            f'{"".join(items)}</div>'
        )

    # ---------- Masters & lineage ----------
    master_cards = []
    master_id_set = {m["id"] for m in masters}

    def master_ref(mid: str) -> str:
        if mid in master_id_set:
            return f'<a href="/masters.html#master-{esc(mid)}">{esc(mid)}</a>'
        return esc(mid)

    def master_book_layer(mid: str) -> str:
        book_items = []
        for b in books_by_master.get(mid, []):
            state = (
                "cleared public content"
                if is_public_content_allowed(b)
                else ("not reviewed; not published" if not is_reviewed(b) else "metadata/link-only")
            )
            book_items.append(
                f'<li>{book_link(b["id"])} <span class="small">{esc(state)}</span></li>'
            )
        article_items = []
        for a in articles_by_master.get(mid, []):
            article_items.append(
                f'<li>{article_link(a["id"])} <span class="small">{esc(article_state_label(a))}</span></li>'
            )
        enrichment_cards = "".join(render_enrichment_card(e) for e in enrichments_by_master.get(mid, []))
        parts = []
        if book_items:
            parts.append(
                '<div class="book-layer-links"><p class="small"><span class="badge">book layer</span> '
                'Related library records (separate from the curated profile; never witness evidence):</p>'
                f'<ul>{"".join(book_items)}</ul></div>'
            )
        if article_items:
            parts.append(
                '<div class="book-layer-links"><p class="small"><span class="badge">book layer</span> '
                'Related articles:</p>'
                f'<ul>{"".join(article_items)}</ul></div>'
            )
        if enrichment_cards:
            parts.append(
                '<section class="master-book-enrichments">'
                '<h3>From the book layer <span class="badge">separate from curated profile</span></h3>'
                '<p class="small">Book-sourced enrichment is kept distinct from the curated seed profile and is never witness evidence; review and rights status are shown per item.</p>'
                f'<div class="cards">{enrichment_cards}</div></section>'
            )
        return "".join(parts)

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
            + '</dl>'
            + curated_evidence(f'master:{m["id"]}', "Verified corpus passage(s)")
            + (
                f'<p class="small lineage-provenance"><span class="badge">source locators</span> '
                f'confidence {esc(lineage_profile_sources[m["id"]].get("confidence", ""))} · '
                f'{len(lineage_profile_sources[m["id"]].get("sources") or [])} witness locator(s) · '
                f'<a href="/data/lineage_sources.json">lineage_sources.json</a>'
                + (f' — {esc(lineage_profile_sources[m["id"]]["note"])}' if lineage_profile_sources[m["id"]].get("note") else "")
                + '</p>'
                if m["id"] in lineage_profile_sources
                else ""
            )
            + master_book_layer(m["id"])
            + '</article>'
        )
    # ---------- Interactive lineage tree (deterministic layout) ----------
    master_by_id = {m["id"]: m for m in masters}
    lineage_edges: set[tuple[str, str]] = set()
    for m in masters:
        teacher = m.get("teacher")
        if teacher in master_by_id:
            lineage_edges.add((teacher, m["id"]))
        for d in m.get("disciples") or []:
            if d in master_by_id:
                lineage_edges.add((m["id"], d))
    for a, b in lineage_edges:
        if a == b:
            raise ValueError(f"lineage self-edge in masters.json: {a}")
    parent_of: dict[str, str] = {}
    for a, b in sorted(lineage_edges):
        if b in parent_of and parent_of[b] != a:
            raise ValueError(f"multiple teachers for {b} in masters.json: {parent_of[b]}, {a}")
        parent_of[b] = a
    depth_of: dict[str, int] = {}

    def lineage_depth(mid: str, stack: tuple[str, ...] = ()) -> int:
        if mid in depth_of:
            return depth_of[mid]
        if mid in stack:
            raise ValueError("lineage cycle in masters.json: " + " -> ".join(stack + (mid,)))
        parent = parent_of.get(mid)
        depth = 0 if parent is None else 1 + lineage_depth(parent, stack + (mid,))
        depth_of[mid] = depth
        return depth

    for m in masters:
        lineage_depth(m["id"])

    NODE_W, NODE_H = 152, 34
    COL_PITCH, ROW_PITCH = 204, 44
    MARGIN_X, MARGIN_Y = 24, 28
    layers: dict[int, list[str]] = {}
    for m in masters:
        layers.setdefault(depth_of[m["id"]], []).append(m["id"])
    max_depth = max(layers)
    row_index: dict[str, int] = {}
    for d in range(max_depth + 1):
        ids = layers.get(d, [])
        if d == 0:
            ids.sort()
        else:
            def barycenter(mid: str) -> tuple[int, str]:
                parent = parent_of.get(mid)
                return (row_index.get(parent, 0) if parent is not None else 0, mid)
            ids.sort(key=barycenter)
        for idx, mid in enumerate(ids):
            row_index[mid] = idx
        layers[d] = ids
    positions: dict[str, tuple[int, int]] = {}
    for d, ids in layers.items():
        for idx, mid in enumerate(ids):
            positions[mid] = (MARGIN_X + d * COL_PITCH, MARGIN_Y + idx * ROW_PITCH)
    max_rows = max(len(v) for v in layers.values())
    svg_w = MARGIN_X * 2 + max_depth * COL_PITCH + NODE_W
    svg_h = MARGIN_Y * 2 + (max_rows - 1) * ROW_PITCH + NODE_H

    lineage_edge_svg = []
    for a, b in sorted(lineage_edges):
        ax, ay = positions[a]
        bx, by = positions[b]
        x1, y1 = ax + NODE_W, ay + NODE_H / 2
        x2, y2 = bx, by + NODE_H / 2
        mx = (x1 + x2) / 2
        path_d = f"M {x1:.1f} {y1:.1f} C {mx:.1f} {y1:.1f}, {mx:.1f} {y2:.1f}, {x2:.1f} {y2:.1f}"
        lineage_edge_svg.append(
            f'<path class="lineage-edge" data-from="{esc(a)}" data-to="{esc(b)}" d="{path_d}" marker-end="url(#lineage-arrow)"/>'
        )
    lineage_node_svg = []
    for m in sorted(masters, key=lambda x: x["id"]):
        mid = m["id"]
        x, y = positions[mid]
        label = m.get("name_en") or m.get("name_romaji") or mid
        if len(label) > 22:
            label = label[:21].rstrip() + "…"
        aria_label = ", ".join(
            filter(None, [
                m.get("name_en") or mid,
                m.get("name_zh"),
                m.get("dates"),
                m.get("school"),
                m.get("era"),
            ])
        )
        lineage_node_svg.append(
            f'<g class="lineage-node" tabindex="0" role="button" aria-pressed="false" '
            f'data-id="{esc(mid)}" data-school="{esc(m.get("school", ""))}" data-era="{esc(m.get("era", ""))}" '
            f'transform="translate({x} {y})" aria-label="{esc(aria_label)}">'
            f'<title>{esc(m.get("name_en") or mid)} — {esc(m.get("dates", ""))} · {esc(m.get("school", ""))}</title>'
            f'<rect width="{NODE_W}" height="{NODE_H}" rx="7"></rect>'
            f'<text x="10" y="{NODE_H / 2 + 4:.0f}">{esc(label)}</text>'
            f'</g>'
        )
    school_opts = sorted({m.get("school", "") for m in masters if m.get("school")})
    era_opts = sorted({m.get("era", "") for m in masters if m.get("era")})
    lineage_rows = []
    for m in masters:
        mid = m["id"]
        teacher = m.get("teacher")
        teacher_html = master_ref(teacher) if teacher else "—"
        disciples = m.get("disciples") or []
        disciples_html = ", ".join(master_ref(d) for d in disciples) if disciples else "—"
        lineage_rows.append(
            f'<tr data-id="{esc(mid)}" data-school="{esc(m.get("school", ""))}" data-era="{esc(m.get("era", ""))}">'
            f'<td><a href="/masters.html#master-{esc(mid)}">{esc(m.get("name_en") or mid)}</a> '
            f'<span class="small" lang="zh-Hant">{esc(m.get("name_zh", ""))}</span></td>'
            f'<td>{teacher_html}</td><td>{disciples_html}</td>'
            f'<td>{esc(m.get("school", ""))}</td><td>{esc(m.get("era", ""))}</td></tr>'
        )
    lineage_detail_data = {
        "masters": {
            m["id"]: {
                "id": m["id"],
                "zh": m.get("name_zh", ""),
                "en": m.get("name_en", ""),
                "pinyin": m.get("name_pinyin", ""),
                "title": m.get("title", ""),
                "dates": m.get("dates", ""),
                "era": m.get("era", ""),
                "school": m.get("school", ""),
                "summary": m.get("summary", ""),
                "teacher": parent_of.get(m["id"]),
                "teacher_raw": m.get("teacher") or "",
                "disciples": [
                    {"id": d if d in master_by_id else None, "name": d}
                    for d in (m.get("disciples") or [])
                ],
            }
            for m in masters
        },
        "edges": [list(e) for e in sorted(lineage_edges)],
    }
    lineage_data_json = compact_json(lineage_detail_data).replace("</", "<\\/")
    lineage_section = f"""
<section id="lineage" class="lineage-section">
<h2>Interactive lineage tree <span class="badge">curated</span></h2>
<p class="lead">{len(masters)} curated masters connected by {len(lineage_edges)} teacher–disciple edges between profiled masters. Select or focus a node to highlight its teacher and disciples, filter by school or era, and open each master's profile from the tree or the accessible table fallback (works without JavaScript).</p>
<div class="filters lineage-filters">
  <label>School <select id="lineage-school"><option value="">All schools</option>{''.join(f'<option value="{esc(x)}">{esc(x)}</option>' for x in school_opts)}</select></label>
  <label>Era <select id="lineage-era"><option value="">All eras</option>{''.join(f'<option value="{esc(x)}">{esc(x)}</option>' for x in era_opts)}</select></label>
  <button type="button" id="lineage-reset">Reset view</button>
</div>
<p id="lineage-status" class="status" aria-live="polite">Showing all {len(masters)} masters and {len(lineage_edges)} lineage edges.</p>
<div class="lineage-layout">
  <div class="lineage-tree-wrap" tabindex="0" role="region" aria-label="Interactive lineage tree; scroll horizontally for later generations">
    <svg id="lineage-tree" class="lineage-tree" xmlns="http://www.w3.org/2000/svg" width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}" role="group" aria-labelledby="lineage-tree-title lineage-tree-desc">
      <title id="lineage-tree-title">Curated Chan lineage tree</title>
      <desc id="lineage-tree-desc">{len(masters)} masters and {len(lineage_edges)} teacher–disciple edges laid out by generation. Use Tab to move between masters, Enter or Space to select, and Escape to clear.</desc>
      <defs><marker id="lineage-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 8 4 L 0 8 z" fill="#9aa4ac"></path></marker></defs>
      <g class="lineage-edges">{''.join(lineage_edge_svg)}</g>
      <g class="lineage-nodes">{''.join(lineage_node_svg)}</g>
    </svg>
  </div>
  <aside id="lineage-detail" class="lineage-detail" aria-live="polite">
    <h3>Selected master</h3>
    <p class="small">Select a node in the tree to see its details and profile link.</p>
  </aside>
</div>
<details class="lineage-table-details">
  <summary>Accessible lineage table fallback ({len(masters)} masters, {len(lineage_edges)} edges)</summary>
  <div class="table-wrap"><table id="lineage-table">
  <caption class="small">Curated lineage table with teacher and disciple profile links; works without JavaScript.</caption>
  <thead><tr><th>Master</th><th>Teacher</th><th>Disciples</th><th>School</th><th>Era</th></tr></thead>
  <tbody>
  {''.join(lineage_rows)}
  </tbody></table></div>
</details>
<script type="application/json" id="lineage-data">{lineage_data_json}</script>
</section>
"""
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
<p class="lead">Two layers are kept deliberately separate: {len(masters)} curated lineage profiles (hand-maintained metadata, each with verified corpus passage links from the dated locator map), and an automatic corpus-derived person index marked unverified.</p>
{lineage_section}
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
    (out / "masters.html").write_text(page("Masters & Lineage", "masters", masters_body, path="/masters.html", description=f"{len(masters)} curated Chan lineage profiles plus an explicitly unverified automatic person index."), encoding="utf-8")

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
            + curated_evidence(f'glossary:{term["id"]}', "Verified corpus passage(s)")
            + '</article>'
        )
    glossary_body = f"""
<h1>Glossary</h1>
<p class="lead">{len(glossary)} curated Chan terms. Definitions and references are the curated layer; corpus text itself is Chinese with locators on each work page. Passage links below come from the dated curated-to-corpus locator map (<a href="/about.html#curated-links">verified locators</a>).</p>
<div class="cards">{''.join(gloss_cards)}</div>
"""
    (out / "glossary.html").write_text(page("Glossary", "glossary", glossary_body, path="/glossary.html", description=f"{len(glossary)} curated Classical Chinese Chan terms and references."), encoding="utf-8")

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
        gongan_cards.append(
            f'<article class="card" id="gongan-{esc(g["id"])}">'
            f'<h2 lang="zh-Hant">{esc(g.get("title_zh", ""))} <span class="small">Case {esc(g.get("case_no", ""))}</span></h2>'
            f'<p class="small">{esc(g.get("title_en", ""))} · {esc(g.get("collection", ""))} · {esc(g.get("theme", ""))}' + corpus_note + '</p>'
            f'<p>{esc(g.get("summary", ""))}</p>'
            + (f'<p class="small">Cross-refs: {esc("; ".join(g.get("cross_refs") or []))}</p>' if g.get("cross_refs") else "")
            + curated_evidence(f'gongan:{g["id"]}', "Verified corpus passage")
            + '</article>'
        )
    gongan_body = f"""
<h1>Gong'an</h1>
<p class="lead">{len(gongan)} curated gong'an entries from the existing curated layer, each linked to an exact verified corpus passage (unit and <code>lb</code> range) from the dated curated-to-corpus locator map.</p>
<div class="cards">{''.join(gongan_cards)}</div>
"""
    (out / "gongan.html").write_text(page("Gong'an", "gongan", gongan_body, path="/gongan.html", description=f"{len(gongan)} curated gong'an entries cross-linked to the Chan corpus."), encoding="utf-8")

    # ---------- Scope / manifest browser ----------
    all_entries = manifest["entries"]
    scope_canons = sorted({e["canon"] for e in all_entries})
    scope_rows = []
    for e in all_entries:
        included = bool(e.get("included"))
        decision_label = "Included" if included else "Excluded"
        wid_scope = e.get("work_id", "")
        if included and wid_scope in entries:
            id_html = f'<a href="/works/{esc(wid_scope)}.html">{esc(e["cbeta_id"])}</a>'
        else:
            id_html = esc(e["cbeta_id"])
        search_bits = " ".join(
            str(x or "")
            for x in [e.get("work_id"), e.get("cbeta_id"), e.get("cbeta_meta_id"), e.get("title"), e.get("author"), e.get("canon"), e.get("category"), e.get("orig_category"), e.get("decision"), e.get("reason"), e.get("reason_date")]
        )
        scope_rows.append(
            f'<tr data-decision="{esc(e.get("decision", ""))}" data-canon="{esc(e.get("canon", ""))}" data-search="{esc(search_bits)}">'
            f'<td><span class="badge{" warn" if not included else ""}">{decision_label}</span></td>'
            f'<td>{id_html}<div class="small">{esc(wid_scope)}</div></td>'
            f'<td>{esc(e.get("title", ""))}<div class="small">{esc(e.get("author", ""))}</div></td>'
            f'<td>{esc(e.get("canon", ""))}</td><td>{esc(e.get("orig_category") or e.get("category") or "")}</td>'
            f'<td>{esc(e.get("dynasty") or "—")}</td>'
            f'<td>{esc(e.get("reason", ""))}</td><td class="num">{esc(e.get("reason_date", ""))}</td></tr>'
        )
    scope_body = f"""
<h1>Scope &amp; Manifest</h1>
<p class="lead">Every one of the {len(all_entries):,} CBETA works reviewed for Chan Wiki has a dated inclusion or exclusion reason. Included works ({manifest["counts"]["included"]:,}) link to their corpus pages; excluded works ({manifest["counts"]["excluded"]:,}) remain listed here so the boundary of the corpus is auditable. Machine-readable manifest: <a href="/data/manifest.json">/data/manifest.json</a>.</p>
<p class="small">Source set: T47, T48, T51 and X from <a href="https://github.com/cbeta-org/xml-p5">cbeta-org/xml-p5</a> at revision <code>{esc(revision)}</code>. Owner directive recorded {esc(manifest["source"].get("owner_directive_utc", ""))}: “{esc(manifest["source"].get("owner_directive", ""))}”.</p>
<div class="filters works-filters">
  <label>Filter <input id="scope-q" type="search" placeholder="title, CBETA id, category, reason" autocomplete="off"></label>
  <label>Decision <select id="scope-decision"><option value="">All</option><option value="include">Included</option><option value="exclude">Excluded</option></select></label>
  <label>Canon <select id="scope-canon"><option value="">All</option>{''.join(f'<option value="{esc(x)}">{esc(x)}</option>' for x in scope_canons)}</select></label>
</div>
<p id="scope-status" class="status">Showing {len(all_entries):,} of {len(all_entries):,} manifest entries</p>
<div class="table-wrap"><table id="scope-table">
<thead><tr><th>Decision</th><th>CBETA ID</th><th>Title / author</th><th>Canon</th><th>Category</th><th>Dynasty</th><th>Reason</th><th class="num">Decided</th></tr></thead>
<tbody>
{''.join(scope_rows)}
</tbody></table></div>
"""
    (out / "scope.html").write_text(
        page(
            "Scope & Manifest",
            "scope",
            scope_body,
            path="/scope.html",
            description=f"Searchable dated inclusion and exclusion decisions for all {len(all_entries):,} CBETA works reviewed for Chan Wiki.",
        ),
        encoding="utf-8",
    )

    # ---------- Parallel passages ----------
    parallel_sections = []
    for wi, wid in enumerate(ordered_ids):
        meta = works_meta[wi]
        count = parallel_work_counts.get(wi, 0)
        top = parallel_page_top.get(wi, [])
        if top:
            items = []
            for length, other_wi, other_uid, lb0, lb1, juan, heading, excerpt in top:
                other_meta = works_meta[other_wi]
                other_wid = ordered_ids[other_wi]
                loc_bits = [f"juan {juan}"] if juan else []
                if heading:
                    loc_bits.append(heading)
                loc_bits.append(f"unit {other_uid}")
                loc_bits.append(f"lb {lb0}–{lb1}")
                excerpt_html = esc(excerpt) + ("…" if length > len(excerpt) else "")
                items.append(
                    '<li class="parallel-item">'
                    f'<div><a href="/works/{esc(other_wid)}.html#{esc(other_uid)}">{esc(other_meta["title"])}</a>'
                    f' <span class="small">{esc(" · ".join(loc_bits))} · overlap {length:,} CJK characters</span></div>'
                    f'<blockquote class="zh" lang="zh-Hant">{excerpt_html}</blockquote>'
                    '</li>'
                )
            shown_note = f"showing top {len(top)} of {count:,}" if count > len(top) else f"{count:,} match(es)"
            section = (
                f'<section class="card parallel-work" id="work-{esc(wid)}">'
                f'<h2><a href="/works/{esc(wid)}.html">{esc(meta["title"])}</a> '
                f'<span class="small">{esc(meta["cbeta_id"])} · {shown_note}</span></h2>'
                f'<ul class="parallel-list">{"".join(items)}</ul></section>'
            )
        else:
            section = (
                f'<section class="card parallel-work" id="work-{esc(wid)}">'
                f'<h2><a href="/works/{esc(wid)}.html">{esc(meta["title"])}</a> '
                f'<span class="small">{esc(meta["cbeta_id"])}</span></h2>'
                f'<p class="small">No cross-work overlap of at least {PARALLEL_MIN_OVERLAP} normalized CJK characters was found under the documented thresholds.</p></section>'
            )
        parallel_sections.append(section)
    parallels_body = f"""
<h1>Parallel Passages</h1>
<p class="lead">Cross-work textual overlaps discovered mechanically from the normalized CJK corpus: identical character runs of at least {PARALLEL_MIN_OVERLAP} CJK characters between units of different works, shown with locators and excerpts. This is <strong>textual evidence only</strong> — an overlap can come from quotation, a shared source, liturgical formula, editorial recension, or coincidence — and does not assert derivation, direction of borrowing, or dependence. The automatic index is <span class="badge warn">unverified</span>.</p>
<section>
<h2>Method &amp; thresholds</h2>
<p class="small">Rule <code>{PARALLEL_RULE}</code>. Units are compared in their normalized CJK-only form. Candidate discovery uses {PARALLEL_SHINGLE}-character shingles anchored at the corpus's most frequent CJK characters (covering about 1/{PARALLEL_ANCHOR_DIV} of normalized characters, deterministic from corpus character counts: {esc(parallel_method["anchor_chars"])}). Shingles occurring in more than {PARALLEL_MAX_WORKS} works or more than {PARALLEL_MAX_OCCURRENCES} places are skipped as common formula. Exact matches are extended to maximal runs and kept at {PARALLEL_MIN_OVERLAP}+ characters; excerpts are capped at {PARALLEL_EXCERPT_CHARS} characters. Candidate discovery is bounded, not an exhaustive collation, so some short or formulaic overlaps may be absent. See <a href="/index/parallels.json">/index/parallels.json</a> and the provenance notes in <a href="/about.html">About &amp; Provenance</a>.</p>
<p class="small">Index summary: {parallel_stats["entries"]:,} exact-overlap entries across {parallel_stats["works_with_matches"]:,} works ({parallel_stats["units_indexed"]:,} units of {PARALLEL_MIN_OVERLAP}+ characters indexed; {parallel_stats["shingle_buckets"]:,} shingle buckets). Because the index is mechanical and bounded, check each passage and its locator in the linked work pages.</p>
</section>
<section>
<h2>By work</h2>
<p class="small">Per work, up to the {PARALLEL_TOP_PER_WORK} longest overlap entries are shown; the full list is in <a href="/index/parallels.json">/index/parallels.json</a>.</p>
{''.join(parallel_sections)}
</section>
"""
    (out / "parallels.html").write_text(
        page(
            "Parallel Passages",
            "parallels",
            parallels_body,
            path="/parallels.html",
            description=f"Deterministic cross-work textual overlaps of {PARALLEL_MIN_OVERLAP}+ normalized CJK characters, with locators and excerpts, presented as textual evidence rather than claims of derivation.",
        ),
        encoding="utf-8",
    )
    del parallel_page_top, parallel_work_counts

    # ---------- Ask the Library (optional, bounded backend) ----------
    assistant_body = f"""
<section class="assistant-room">
  <h1>Ask the Library</h1>
  <p class="lead">An optional corpus-wide ask box over the public library. The assistant retrieves passages locally and deterministically, sends only those numbered passages to the remote inference path, and returns a numbered reference with work, unit, <code>lb</code> locator and citation link for every item. It answers in your language while preserving original-language quotations. Conversation turns stay in this browser tab only; prompts are ephemeral and are not stored by the server.</p>
  <div class="card assistant-panel" id="assistant-panel" data-assistant-panel data-assistant-auto-status="1">
    {assistant_panel_html("")}
  </div>
  <p class="small">The assistant is disabled unless the site owner enables it with a kill switch and the owner-approved 2026-12-16 limits: hard daily global ceiling of 100 requests/day, 750,000 input tokens/day and 120,000 output tokens/day (UTC daily reset); per-request caps of 8,000 input tokens and 1,000 output tokens; per-client/IP limits of 10 requests/day and 2 requests/minute. When any hard ceiling or limit is reached the assistant shows a clear unavailable message until the next UTC day or an owner reset; when it is off or unreachable, this page shows a plain message and the rest of the reading site works unchanged. The public assistant stays off until the deferred host work order is approved and deployed. Public-library retrieval covers only the committed corpus works listed as included in the manifest — no translations, private media or live web lookups. Design and deployment status: see <a href="/about.html">About &amp; Provenance</a> and the repository <code>docs/ASSISTANT.md</code>.</p>
</section>
"""
    (out / "assistant.html").write_text(
        page(
            "Ask the Library",
            "assistant",
            assistant_body,
            path="/assistant.html",
            description="Optional question box over the public Chan Wiki library, with numbered passage references, ephemeral prompts, owner kill switch and spending ceiling, and graceful degradation when unavailable.",
        ),
        encoding="utf-8",
    )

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
<p>Displayed body text is mechanically extracted from the witness: CBETA structural headings and paragraphs/verse blocks become units; <code>lb</code> locators are preserved as start/end ranges; each unit is also stored in a normalized CJK-only form for search. No hand-invented speaker/dialogue segmentation is applied. Under extraction rule <code>chanwiki.extract.v2</code>, apparatus notes (<code>note</code>) and variant readings (<code>app</code>/<code>rdg</code>) are captured separately with their own locators and shown on work pages collapsed by default; they are excluded from clean body text and search.</p>
</section>
<section>
<h2>Reading room and daily rhythm</h2>
<p>The <a href="/index.html">home page</a> is a quiet sanctuary entrance with <a href="/search.html">search</a> one step away and no ads, popups, notifications, gamification, or engagement metrics. Work pages use a constrained reading column with juan/heading navigation, citations and exports, and optional reading controls (text size, line spacing, vertical text, dark mode, and quiet reading). <a href="/reading.html">Daily Reading</a> is a static deterministic 366-day cycle (<code>{DAILY_RULE}</code>) selected locally from your calendar date; it stores no reading state and performs no tracking. All pages remain static files with zero runtime dependencies.</p>
</section>
<section>
<h2>Optional assistant</h2>
<p>The <a href="/assistant.html">Ask the Library</a> page and the collapsed panel on work pages are optional and stay off unless the site owner enables the bounded assistant backend with a kill switch and the owner-approved 2026-12-16 limits: hard daily global ceiling 100 requests/day, 750,000 input tokens/day, 120,000 output tokens/day (UTC daily reset); per-request 8,000 input tokens and 1,000 output tokens; per-client/IP 10 requests/day and 2 requests/minute. Retrieval is local and deterministic over the public corpus only; every response carries numbered references with work, unit, <code>lb</code> locator and citation URL. Conversations are kept only in the browser tab where they were typed; server prompts are ephemeral and never logged or persisted. When any hard ceiling or limit is reached the assistant disables with a clear unavailable message until the next UTC day or owner reset; when the backend is unavailable or disabled, the static reading site is unaffected and the panel shows a plain message. The backend is not deployed in the current host state and public assistant stays off until the deferred host work order is approved and deployed; see the repository <code>docs/ASSISTANT.md</code> for the design and deferred work order.</p>
</section>
<section>
<h2>Selection snapshot ({esc(release_date)})</h2>
<ul>
<li>Manifest entries reviewed: <strong>{manifest["counts"]["total"]:,}</strong> works across T47/T48/T51/X</li>
<li>Included: <strong>{manifest["counts"]["included"]:,}</strong> works ({manifest["counts"]["included_source_bytes"] / 1_000_000:.1f} MB of upstream XML)</li>
<li>Explicitly excluded: <strong>{manifest["counts"]["excluded"]:,}</strong> (non-Chan categories, duplicates/alternate records, front-matter fragments, and post-1400 original compositions outside the 600–1400 scope)</li>
<li>Boundary-period later histories/anthologies compiling earlier Chan material, and Korean/Japanese Chan-primary works through the 14th century, are included with a dated reason per work; every inclusion and exclusion reason is recorded in the manifest.</li>
<li>Owner directive recorded {esc(manifest["source"].get("owner_directive_utc", ""))}: “{esc(manifest["source"].get("owner_directive", ""))}”</li>
<li>Every inclusion and exclusion reason is browsable and filterable on the <a href="/scope.html">Scope &amp; Manifest</a> page.</li>
</ul>
<table><thead><tr><th>Included by CBETA category</th><th class="num">Works</th></tr></thead><tbody>{cat_rows}</tbody></table>
</section>
<section>
<h2>Extraction and provenance rules</h2>
<dl class="meta-grid">
<dt>Upstream repository</dt><dd><a href="https://github.com/cbeta-org/xml-p5">cbeta-org/xml-p5</a></dd>
<dt>Pinned revision</dt><dd><code>{esc(revision)}</code></dd>
<dt>Metadata repository</dt><dd><a href="https://github.com/DILA-edu/cbeta-metadata">DILA-edu/cbeta-metadata</a> at <code>{esc(manifest["source"].get("metadata_commit", ""))}</code></dd>
<dt>Extraction rule</dt><dd><code>chanwiki.extract.v2</code> (mechanical, deterministic)</dd>
<dt>Committed corpus rule(s)</dt><dd>{esc(", ".join(f"{rule} ({count} works)" for rule, count in sorted(corpus_rules.items())))}</dd>
<dt>Corpus scale</dt><dd>{len(works_meta)} works · {total_units:,} units · {total_chars:,} CJK characters</dd>
<dt>Reproducibility</dt><dd>Upstream XML is not stored in the repository; <code>scripts/fetch_upstream.py</code> fetches the pinned revision and verifies each committed source SHA-256 before <code>scripts/extract_corpus.py</code> re-extracts the committed corpus JSON.</dd>
</dl>
<p>Every work page shows its witness, source revision, source path, source SHA-256, extraction rule, extraction date, work digest, and inclusion reason. Every unit has a unit id, normalized CJK text, an <code>lb</code> start/end locator range, and a digest in the committed corpus JSON. Apparatus entries carry their unit id, primary <code>lb</code> locators, and are covered by the work digest.</p>
</section>
<section id="curated-links">
<h2>Curated layers vs. automatic index</h2>
<p>Lineage profiles ({len(masters)}), glossary entries ({len(glossary)}), gong'an entries ({len(gongan)}), and aliases are curated metadata carried alongside the witness corpus. The corpus-derived person and work indexes at <a href="/index/people.json">/index/people.json</a> and <a href="/index/works.json">/index/works.json</a> are marked unverified; they are generated automatically and are not a substitute for the curated lineage layer or the dated manifest. The automatic <a href="/parallels.html">Parallel Passages</a> index and <a href="/index/parallels.json">/index/parallels.json</a> are likewise mechanical and marked unverified: exact normalized-CJK overlaps are textual evidence only, not claims of derivation.</p>
<p>Curated gong'an, glossary and master entries link to exact corpus work, unit and <code>lb</code> locators through a dated curated-to-corpus locator map (<code>data/curated/corpus_links.json</code>, verified {esc(curated_links_data["verified_date"])}): {len(curated_links_data["links"])} links covering {len(gongan)} gong'an, {len(glossary)} glossary terms and {len(masters)} masters. Each link records the work id, unit id, matching <code>lb</code> range, quoted passage and a SHA-256 digest of the normalized quote; <code>scripts/validate_curated_links.py</code> verifies every locator and quote against the committed corpus on each gate run. Matched passages are shown inline on the <a href="/gongan.html">Gong'an</a>, <a href="/glossary.html">Glossary</a> and <a href="/masters.html">Masters</a> pages.</p>
<p><strong>Structured attribution layer</strong> (<code>data/curated/attributions.json</code>, <a href="/data/attributions.json">public copy</a>, verified {esc(attributions_data["verified_date"])}): all {attributions_data["counts"]["works"]} included works mirror their committed manifest/CBETA bylines ({attributions_data["counts"]["with_byline"]} with a byline, {attributions_data["counts"]["blank_byline"]} blank bylines preserved as null) and {attributions_data["counts"]["contributions"]} structured contributions mapped onto the controlled role vocabulary ({esc(", ".join(attributions_data["role_vocabulary"]))}). Original CBETA role tokens and bylines are preserved, authority ids come from the pinned CBETA metadata (MIT), the explicit translation team for <code>X63n1222</code> is included, and traditional ascriptions are labeled as witness byline attributions. Modern translations are deliberately excluded from this layer and remain deferred to the bibliography milestone.</p>
<p><strong>Curated lineage provenance</strong> (<code>data/curated/lineage_sources.json</code>, <a href="/data/lineage_sources.json">public copy</a>): {lineage_sources_data["counts"]["entries"]} structured entries record CBETA witness locators, confidence, review status, resolved teacher edges, high-confidence corrections, quarantined unsupported edges and the open <code>touzi_yiqing</code> semantics question. <code>scripts/validate_curated_meta.py</code> verifies both curated provenance layers against the manifest and committed corpus on each gate run.</p>
</section>
<section>
<h2>Book Library and translations layer</h2>
<p>The <a href="/books.html">Book Library</a> and <a href="/articles.html">Articles</a> are a separate provenance-labeled layer over the witness corpus, registered under <code>data/books/</code>: book/reference records, passage-aligned or whole-work translations, reviewed articles, and Chan Masters enrichments. Book material is never witness evidence, is never mixed into <code>data/corpus</code>, and does not alter the source text. The public register is currently empty: the owner OneDrive intake (issue #141) is recorded in a geo-only fail-closed source register (<code>data/books/intake.json</code>, not published) with rights unclassified and no extracted text or bibliographic guessing, and nothing enters public output until owner rights classification and review; deterministic synthetic fixtures exercise the schema and static surfaces in tests.</p>
<p>Rights and visibility are fail-closed: public display of excerpts, translation text, article bodies or enrichments requires public visibility, recorded rights permission and review. Otherwise records stay metadata/link-only. Draft/unreviewed agent material is labeled and never published. <code>geo</code>/owner-only records and uncleared content are not emitted into public pages, search, exports, or public data copies. Every record carries a source register (source, capture date, hash/revision, license and rights, transformation notes, review status). See the repository <code>docs/BOOKS.md</code> and <code>docs/PROVENANCE.md</code>.</p>
</section>
<section>
<h2>Translations</h2>
<p>No translations are included in this release. The site keeps witness text, structural extraction, and curated metadata in separate layers so a future translation layer can be added later without altering the source text; the schema and read-only Book Library surface are now in place, and public translation content remains empty until rights-cleared, reviewed material is ingested.</p>
</section>
<section>
<h2>Attribution</h2>
<p>Source texts: CBETA Chinese Buddhist Electronic Text Association, <a href="https://www.cbeta.org/">https://www.cbeta.org/</a> (XML P5). CBETA availability/attribution terms travel with the witness XML header; this site preserves CBETA identifiers, witnesses and locators so each passage can be checked against the source. The Chinese texts are hosted for study and provenance inspection; see the source CBETA headers and repository license information for reuse terms.</p>
</section>
"""
    (out / "about.html").write_text(page("About & Provenance", "about", about_body, path="/about.html", description="Method, provenance, CBETA witness pinning, manifest scope, and citation/export model for Chan Wiki."), encoding="utf-8")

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
    # Passage shards: contiguous work ranges, each targeting SEARCH_SHARD_TARGET_BYTES.
    shards_dir = out / "assets" / "search-shards"
    if shards_dir.exists():
        shutil.rmtree(shards_dir)
    shards_dir.mkdir(parents=True, exist_ok=True)
    shard_entries = []
    work_shards = [0] * len(ordered_ids)
    shard_rows: list = []
    shard_start = 0
    shard_est_bytes = 0

    def flush_shard(start: int, end: int, rows: list) -> None:
        sid = f"s{len(shard_entries):02d}"
        shard_doc = {
            "schema": "chanwiki.search_shard.v1",
            "shard": sid,
            "units": rows,
        }
        encoded = compact_json(shard_doc) + "\n"
        data = encoded.encode("utf-8")
        (shards_dir / f"{sid}.json").write_bytes(data)
        shard_entries.append(
            {
                "id": sid,
                "url": f"/assets/search-shards/{sid}.json",
                "work_start": start,
                "work_end": end,
                "works": end - start,
                "units": len(rows),
                "bytes": len(data),
            }
        )
        for wi in range(start, end):
            work_shards[wi] = len(shard_entries) - 1

    for wi, work_units in enumerate(search_units_by_work):
        est = len(compact_json(work_units).encode("utf-8")) if work_units else 0
        if shard_rows and shard_est_bytes + est > SEARCH_SHARD_TARGET_BYTES:
            flush_shard(shard_start, wi, shard_rows)
            shard_start = wi
            shard_rows = []
            shard_est_bytes = 0
        shard_rows.extend(work_units)
        shard_est_bytes += est
    if shard_rows or not shard_entries:
        flush_shard(shard_start, len(ordered_ids), shard_rows)

    search_index = {
        "schema": "chanwiki.search.v3",
        "release_date": release_date,
        "source_revision": revision,
        "work_ids": ordered_ids,
        "works": search_works,
        "headings": list(heading_ids),
        "juans": list(juan_ids),
        "curated": curated_search,
        "totals": {
            "works": len(works_meta),
            "units": total_units,
            "curated": len(curated_search),
            "shards": len(shard_entries),
        },
        "shards": shard_entries,
        "work_shards": work_shards,
    }
    (out / "assets" / "search-index.json").write_text(
        compact_json(search_index) + "\n", encoding="utf-8"
    )

    (out / "assets" / "style.css").write_text(CSS, encoding="utf-8")
    (out / "assets" / "app.js").write_text(JS, encoding="utf-8")
    (out / "robots.txt").write_text("User-agent: *\nAllow: /\n", encoding="utf-8")
    sitemap = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for href in ["/", "/search.html", "/reading.html", "/works.html", "/books.html", "/articles.html", "/parallels.html", "/masters.html", "/glossary.html", "/gongan.html", "/scope.html", "/assistant.html", "/about.html"] + [f'/works/{w}.html' for w in ordered_ids] + [f'/articles/{aid}.html' for aid in published_article_ids]:
        sitemap.append(f"<url><loc>https://chanwiki.duckdns.org{href}</loc></url>")
    sitemap.append("</urlset>")
    (out / "sitemap.xml").write_text("\n".join(sitemap) + "\n", encoding="utf-8")

    # Small summary for build logs/tests.
    search_meta_bytes = (out / "assets" / "search-index.json").stat().st_size
    search_shard_bytes = sum(s["bytes"] for s in shard_entries)
    build_summary = {
        "works": len(works_meta),
        "units": total_units,
        "characters": total_chars,
        "search_index_bytes": search_meta_bytes + search_shard_bytes,
        "search_meta_bytes": search_meta_bytes,
        "search_shard_bytes": search_shard_bytes,
        "search_shards": len(shard_entries),
        "search_shard_max_bytes": max(s["bytes"] for s in shard_entries),
        "parallels_index_bytes": (out / "index" / "parallels.json").stat().st_size,
        "parallel_entries": parallel_stats["entries"],
        "daily_entries": len(daily_entries),
        "books_public": len(public_books),
        "related_reading_public": len(public_related),
        "translations_public": len(public_translations),
        "articles_public": len(public_articles),
        "articles_published": len(published_article_ids),
        "enrichments_public": len(public_enrichments),
        "release_date": release_date,
        "source_revision": revision,
    }
    (out / "build-summary.json").write_text(pretty_json(build_summary), encoding="utf-8")
    print(json.dumps(build_summary, ensure_ascii=False, indent=1))
    return 0


CSS = r""":root { --ink:#1e2328; --muted:#5e6770; --line:#d8dde2; --paper:#fbfaf7; --card:#fff; --accent:#7a3e24; --accent2:#2f5d50; --warn:#8a5a00; --code-bg:#f0eee9; --mark:#ffe9a8; --target:#fff3c4; --target-line:#e5c56a; --badge:#e7f0ec; --badge-warn:#fff0d2; --reading-font: "Noto Serif CJK TC", "Noto Serif TC", "Source Han Serif TC", "Songti TC", "STSong", "SimSun", Georgia, serif; --reading-line-height: 1.95; --reading-measure: 46rem; }
html[data-theme="dark"] { --ink:#e7e2d8; --muted:#a9ada8; --line:#393f45; --paper:#15181b; --card:#20252a; --accent:#d79a76; --accent2:#8fc8b4; --warn:#e0b35a; --code-bg:#2b3036; --mark:#5c4b17; --target:#443a18; --target-line:#806c25; --badge:#24352f; --badge-warn:#3c3119; color-scheme: dark; }
html[data-line-height="1"] { --reading-line-height: 2.2; }
html[data-line-height="2"] { --reading-line-height: 1.7; }
* { box-sizing: border-box; }
html { background: var(--paper); color: var(--ink); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans", "PingFang TC", "Noto Sans CJK TC", "Microsoft JhengHei", sans-serif; line-height: 1.7; }
body { margin: 0; }
a { color: var(--accent); text-decoration-thickness: 1px; text-underline-offset: 2px; }
a:hover { color: var(--accent2); }
.wrap { max-width: 1060px; margin: 0 auto; padding: 0 20px; }
.site-header { background: var(--card); border-bottom: 1px solid var(--line); position: sticky; top: 0; z-index: 10; }
.header-inner { display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px 24px; padding-top: 12px; padding-bottom: 12px; }
#theme-toggle { margin-left: auto; padding: 4px 9px; font-size: .8rem; }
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
button:disabled { opacity: .45; cursor: default; }
.tool-btn { padding: 5px 10px; font-size: .82rem; background: var(--card); color: var(--accent); border: 1px solid var(--accent); }
.tool-btn:hover { background: var(--accent); color: #fff; }
.tool-btn[aria-pressed="true"] { background: var(--accent2); border-color: var(--accent2); color: #fff; }
.reading-tools { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 10px 0 14px; }
.reading-tools .shortcut-hint { margin-left: 4px; }
.filters { display: flex; flex-wrap: wrap; gap: 10px 16px; margin-top: 12px; }
.filters label { display: flex; flex-direction: column; gap: 4px; font-size: .8rem; color: var(--muted); }
.filters select, .filters input { padding: 6px 8px; border: 1px solid var(--line); border-radius: 5px; background: var(--card); color: var(--ink); max-width: 280px; }
.works-filters label { flex-direction: row; align-items: center; gap: 8px; font-size: .88rem; }
.status { color: var(--muted); font-size: .9rem; margin: 12px 0; }
.results { display: flex; flex-direction: column; gap: 10px; }
.result { background: var(--card); border: 1px solid var(--line); border-radius: 7px; padding: 10px 14px; }
.result-title { font-weight: 600; margin-bottom: 3px; }
.result-meta { font-size: .8rem; color: var(--muted); margin-bottom: 4px; }
.snippet { font-size: .95rem; }
mark { background: var(--mark); }
.provenance-box, .aliases, .citation-box { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 12px 16px; margin: 14px 0; }
.attribution-list { margin: 4px 0 4px 18px; padding: 0; }
.lineage-provenance { margin: 8px 0 0; }
.citation-text { font-size: .93rem; overflow-wrap: anywhere; }
.meta-grid { display: grid; grid-template-columns: minmax(130px, 180px) 1fr; gap: 4px 14px; margin: 8px 0; font-size: .88rem; }
.meta-grid dt { color: var(--muted); }
.meta-grid dd { margin: 0; overflow-wrap: anywhere; }
.meta-grid.compact { grid-template-columns: 100px 1fr; }
code { background: var(--code-bg); padding: 1px 5px; border-radius: 4px; font-size: .86em; overflow-wrap: anywhere; }
code.hash { font-size: .75rem; }
.work-actions { font-size: .9rem; margin: 0 0 10px; }
.work-stats { color: var(--muted); font-size: .86rem; border-top: 1px solid var(--line); border-bottom: 1px solid var(--line); padding: 8px 0; }
.work-page { max-width: var(--reading-measure); margin: 0 auto; }
.juan-nav { display: flex; flex-wrap: wrap; gap: 6px; margin: 10px 0 4px; }
.juan-nav a { font-size: .85rem; padding: 4px 10px; border: 1px solid var(--line); border-radius: 999px; background: var(--card); text-decoration: none; color: var(--muted); }
.juan-nav a:hover, .juan-nav a:focus { color: var(--accent); border-color: var(--accent); }
details.toc { background: var(--card); border: 1px solid var(--line); border-radius: 7px; padding: 8px 12px; margin: 12px 0; }
details.toc summary { cursor: pointer; font-weight: 600; }
details.apparatus { margin: -4px 0 12px; font-size: .86rem; color: var(--muted); }
details.apparatus summary { cursor: pointer; }
details.apparatus ul { margin: 6px 0 0; padding-left: 20px; }
details.apparatus .apparatus-kind { font-weight: 600; color: var(--accent2); }
details.apparatus .apparatus-loc, details.apparatus .apparatus-meta, details.apparatus .witness { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: .72rem; color: #8a8f94; margin-left: 6px; }
.toc-jump { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-top: 10px; font-size: .86rem; color: var(--muted); }
.toc-jump select { padding: 6px 8px; border: 1px solid var(--line); border-radius: 5px; background: var(--card); color: var(--ink); max-width: 100%; min-width: 240px; }
.body-text { margin: 18px auto 0; max-width: var(--reading-measure); font-family: var(--reading-font); font-size: calc(1.1rem + var(--font-step, 0rem)); line-height: var(--reading-line-height); letter-spacing: .01em; }
html[data-font-size="1"] { --font-step: .1rem; }
html[data-font-size="2"] { --font-step: .2rem; }
html[data-font-size="3"] { --font-step: .32rem; }
html[data-font-size="4"] { --font-step: .46rem; }
.vertical-writing .body-text { writing-mode: vertical-rl; text-orientation: mixed; max-height: 76vh; overflow-x: auto; overflow-y: hidden; padding: 14px; border: 1px solid var(--line); background: var(--card); border-radius: 8px; }
.vertical-writing .body-text .unit { margin: 0 0 0 10px; }
.vertical-writing .body-text .unit.verse { white-space: nowrap; }
.section-heading { margin-top: 28px; padding-bottom: 4px; border-bottom: 1px solid var(--line); color: var(--accent2); }
.juan-heading { margin-top: 32px; padding-bottom: 4px; border-bottom: 1px solid var(--line); color: var(--accent2); }
.section-heading, .juan-heading, .unit { scroll-margin-top: 84px; }
.unit { margin: 0 0 .85em; position: relative; padding-left: 0; }
.unit.verse { white-space: normal; font-family: inherit; }
.unit .lb { display: inline-block; font-size: .68rem; color: var(--muted); margin-right: 6px; vertical-align: baseline; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; cursor: copy; border-bottom: 1px dotted var(--line); }
.unit .lb:hover, .unit .lb:focus { color: var(--accent); outline: 1px solid var(--accent); border-radius: 2px; }
.unit:target, .section-heading:target, .juan-heading:target { background: var(--target); box-shadow: 0 0 0 1px var(--target-line); border-radius: 4px; }
.work-pager { display: flex; justify-content: space-between; gap: 16px; margin: 28px 0; padding-top: 14px; border-top: 1px solid var(--line); font-size: .9rem; }
.work-pager .pager-next { margin-left: auto; text-align: right; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 14px 16px; margin: 12px 0; }
.cards { display: grid; gap: 12px; }
.master-card h2, .card h2 { margin-top: 0; }
.zh { font-size: 1.05rem; }
.badge { display: inline-block; font-size: .7rem; text-transform: uppercase; letter-spacing: .04em; padding: 2px 6px; border-radius: 4px; background: var(--badge); color: var(--accent2); vertical-align: middle; }
.badge.warn { background: var(--badge-warn); color: var(--warn); }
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
.more-btn { background: var(--card); color: var(--accent); border: 1px solid var(--accent); padding: 6px 10px; font-size: .85rem; margin-top: 6px; }
.more-btn:hover { background: var(--accent); color: #fff; }
.parallel-work { scroll-margin-top: 84px; }
.parallel-list { list-style: none; margin: 8px 0 0; padding: 0; }
.parallel-item { border-top: 1px solid var(--line); padding: 8px 0; }
.parallel-item:first-child { border-top: 0; }
.parallel-item blockquote { margin: 4px 0 0; padding: 4px 10px; border-left: 3px solid var(--line); }
.curated-links { margin: 10px 0 2px; padding-top: 8px; border-top: 1px dashed var(--line); }
.curated-link { margin: 6px 0 8px; }
.curated-link .small { margin-bottom: 3px; }
.curated-passage { margin: 4px 0 0; padding: 6px 10px; border-left: 3px solid var(--accent2); background: var(--code-bg); border-radius: 4px; font-size: .95rem; }
.link-note { margin-top: 4px; }
.results .result-section + .result-section { margin-top: 8px; }
.copy-toast { position: fixed; left: 50%; bottom: 18px; transform: translateX(-50%) translateY(20px); opacity: 0; pointer-events: none; background: var(--ink); color: var(--paper); padding: 8px 14px; border-radius: 6px; font-size: .86rem; z-index: 50; transition: opacity .18s ease, transform .18s ease; max-width: calc(100vw - 32px); }
.copy-toast.show { opacity: .96; transform: translateX(-50%) translateY(0); }
.lineage-section { margin-top: 18px; }
.lineage-filters button { border-radius: 5px; padding: 6px 12px; font-size: .85rem; }
.lineage-layout { display: flex; flex-wrap: wrap; gap: 14px; align-items: flex-start; margin-top: 10px; }
.lineage-tree-wrap { flex: 1 1 620px; min-width: 0; overflow-x: auto; border: 1px solid var(--line); border-radius: 8px; background: var(--card); padding: 6px; }
.lineage-tree { display: block; }
.lineage-edge { fill: none; stroke: #b9c0c6; stroke-width: 1.4; }
.lineage-edge-active { stroke: var(--accent); stroke-width: 2.3; }
.lineage-edge.lineage-hidden { display: none; }
.lineage-node { cursor: pointer; outline: none; }
.lineage-node rect { fill: #fff; stroke: #b9c0c6; stroke-width: 1.2; }
.lineage-node text { font-size: 11px; fill: var(--ink); pointer-events: none; user-select: none; }
.lineage-node:hover rect, .lineage-node.lineage-related rect { fill: #f2f6f4; stroke: var(--accent2); }
.lineage-node:focus rect { stroke: var(--accent2); stroke-width: 2; }
.lineage-node.lineage-active rect, .lineage-node.lineage-selected rect { fill: #fff3c4; stroke: var(--accent); stroke-width: 2; }
.lineage-node.lineage-hidden { display: none; }
.lineage-detail { flex: 0 1 300px; background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 12px 14px; }
.lineage-detail h3 { margin-top: 0; }
.lineage-table-details { margin-top: 12px; }
.lineage-table-details summary { cursor: pointer; font-weight: 600; }
.sanctuary { max-width: 720px; margin: 0 auto; padding: 18px 0 10px; }
.eyebrow { font-size: .78rem; letter-spacing: .16em; text-transform: uppercase; color: var(--muted); margin-bottom: 10px; }
.sanctuary h1 { font-size: 2rem; line-height: 1.2; margin-bottom: 12px; font-family: var(--reading-font); font-weight: 600; }
.sanctuary-lead { font-size: 1.05rem; max-width: 38rem; margin-bottom: 22px; }
.sanctuary-search { margin: 0 0 18px; }
.today-card { margin: 18px 0; }
.today-card h2 { margin-top: 0; font-family: var(--reading-font); }
.daily-teaser .daily-text, .daily-text { font-family: var(--reading-font); font-size: 1.05rem; line-height: var(--reading-line-height); margin: 8px 0; white-space: pre-line; letter-spacing: .01em; }
.daily-teaser .daily-meta, .daily-source { font-size: .84rem; color: var(--muted); }
.daily-room { max-width: var(--reading-measure); margin: 0 auto; }
.daily-reading h2 { margin-top: 0; font-family: var(--reading-font); }
.daily-reading .daily-text { font-size: calc(1.15rem + var(--font-step, 0rem)); }
.daily-date { font-size: .82rem; color: var(--muted); letter-spacing: .04em; text-transform: uppercase; }
.daily-source { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--line); }
.daily-source a { font-weight: 600; }
.entrances { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; margin-top: 18px; }
.entrance { display: flex; flex-direction: column; gap: 4px; padding: 12px 14px; border: 1px solid var(--line); border-radius: 8px; background: var(--card); text-decoration: none; color: var(--ink); }
.entrance:hover, .entrance:focus { border-color: var(--accent); }
.entrance-title { font-weight: 600; color: var(--accent); }
.quiet-exit { display: none; }
.assistant-room { max-width: 760px; margin: 0 auto; }
.assistant-panel { margin: 12px 0; }
details.assistant-panel { background: var(--card); border: 1px solid var(--line); border-radius: 8px; padding: 8px 12px; }
details.assistant-panel summary { cursor: pointer; font-weight: 600; color: var(--accent); }
.assistant-box { margin-top: 8px; }
.assistant-context { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.assistant-form { display: flex; flex-direction: column; gap: 8px; margin: 8px 0; }
.assistant-form label { font-weight: 600; font-size: .9rem; }
.assistant-form textarea { width: 100%; padding: 9px 10px; font: inherit; font-size: .95rem; border: 1px solid var(--line); border-radius: 6px; background: var(--paper); color: var(--ink); resize: vertical; }
.assistant-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.assistant-status { margin: 8px 0; }
.assistant-status.assistant-unavailable { color: var(--warn); }
.assistant-log { display: flex; flex-direction: column; gap: 10px; margin-top: 8px; }
.assistant-turn { border-left: 3px solid var(--line); padding: 6px 10px; }
.assistant-turn.assistant-user { border-left-color: var(--accent2); }
.assistant-turn.assistant-answer { border-left-color: var(--accent); }
.assistant-role { font-size: .74rem; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin-bottom: 2px; }
.assistant-answer-text { white-space: pre-wrap; overflow-wrap: anywhere; }
.assistant-references { margin: 8px 0 0; padding-left: 20px; font-size: .86rem; }
.assistant-references li { margin-bottom: 6px; }
.assistant-ref-quote { font-family: var(--reading-font); margin: 3px 0; }
.assistant-error { color: var(--warn); }
.book-card h2, .translation-card h2, .article-card h2, .enrichment-card h3 { margin-top: 0; }
.book-badges .badge { margin-right: 4px; }
.book-provenance { margin: 8px 0; }
.book-links, .book-sources, .translation-locators, .book-article-links { margin: 6px 0; padding-left: 20px; font-size: .88rem; }
.book-excerpt, .translation-text { font-family: var(--reading-font); border-left: 3px solid var(--accent2); padding: 4px 10px; margin: 6px 0; }
.book-metadata-only { color: var(--muted); }
.book-layer { margin-top: 28px; border-top: 1px solid var(--line); padding-top: 14px; }
.book-layer h2 { margin-top: 0; }
.book-layer-links ul { margin: 4px 0; padding-left: 20px; }
.master-book-enrichments { margin-top: 14px; border-top: 1px solid var(--line); padding-top: 10px; }
.article-body p { margin: 0 0 1em; }
.external-reading { border-top: 2px solid var(--line); padding-top: 12px; }
.translation-segments { list-style: none; padding-left: 0; }
.empty-state { color: var(--muted); }
body.quiet-reading .book-layer { display: none; }
body.quiet-reading .assistant-panel { display: none; }
body.quiet-reading .site-header, body.quiet-reading .site-footer, body.quiet-reading .crumbs, body.quiet-reading .subtitle, body.quiet-reading .work-actions, body.quiet-reading .work-stats, body.quiet-reading .reading-tools, body.quiet-reading details.toc, body.quiet-reading .juan-nav, body.quiet-reading .work-pager, body.quiet-reading .citation-box, body.quiet-reading .aliases, body.quiet-reading .provenance-box { display: none; }
body.quiet-reading .quiet-exit { display: inline-block; position: fixed; top: 10px; right: 12px; z-index: 60; box-shadow: 0 1px 4px rgba(0,0,0,.15); }
body.quiet-reading main { padding-top: 18px; }
@media (prefers-reduced-motion: reduce) { .copy-toast { transition: none; } }
@media (max-width: 640px) { .meta-grid { grid-template-columns: 1fr; } .search-row { flex-direction: column; } main { padding-top: 18px; } .entrances { grid-template-columns: 1fr; } .sanctuary h1 { font-size: 1.7rem; } }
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

  function storageGet(key) {
    try { return window.localStorage.getItem(key); } catch (e) { return null; }
  }
  function storageSet(key, val) {
    try { window.localStorage.setItem(key, val); } catch (e) {}
  }

  var toastEl = document.getElementById("copy-toast");
  var toastTimer = null;
  function showToast(msg) {
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.classList.add("show");
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toastEl.classList.remove("show"); }, 2400);
  }

  function fallbackCopy(text) {
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) {}
    document.body.removeChild(ta);
    return ok;
  }
  function copyText(text, done) {
    function finish(ok) { if (done) done(ok); }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () { finish(true); }, function () { finish(fallbackCopy(text)); });
    } else {
      finish(fallbackCopy(text));
    }
  }

  // Site-wide dark mode preference.
  var themeBtn = document.getElementById("theme-toggle");
  function applyTheme(theme) {
    if (theme === "dark") document.documentElement.setAttribute("data-theme", "dark");
    else document.documentElement.removeAttribute("data-theme");
    if (themeBtn) {
      themeBtn.setAttribute("aria-pressed", theme === "dark" ? "true" : "false");
      themeBtn.textContent = theme === "dark" ? "Light mode" : "Dark mode";
    }
  }
  function toggleTheme() {
    var next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    storageSet("chanwiki.theme", next);
    applyTheme(next);
  }
  var initialTheme = storageGet("chanwiki.theme");
  if (!initialTheme) {
    initialTheme = (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) ? "dark" : "light";
  }
  applyTheme(initialTheme);
  if (themeBtn) themeBtn.addEventListener("click", toggleTheme);

  // Work page reading controls, citations and shortcuts.
  var workArticle = document.querySelector(".work-page");
  var verticalBtn = document.getElementById("vertical-toggle");
  var lineHeightBtn = document.getElementById("line-height-toggle");
  var quietBtn = document.getElementById("quiet-toggle");
  var quietExit = document.getElementById("quiet-exit");
  var LINE_HEIGHT_LABELS = ["Comfortable", "Roomy", "Compact"];
  function applyFontSize(size) {
    var clamped = Math.max(0, Math.min(4, size));
    document.documentElement.setAttribute("data-font-size", String(clamped));
    var sm = document.getElementById("font-smaller");
    var lg = document.getElementById("font-larger");
    if (sm) sm.disabled = clamped === 0;
    if (lg) lg.disabled = clamped === 4;
    return clamped;
  }
  function currentFontSize() {
    var v = parseInt(document.documentElement.getAttribute("data-font-size") || "0", 10);
    return isNaN(v) ? 0 : v;
  }
  function setFontSize(size) {
    var v = applyFontSize(size);
    storageSet("chanwiki.fontSize", String(v));
  }
  function applyVertical(on) {
    document.body.classList.toggle("vertical-writing", !!on);
    if (verticalBtn) verticalBtn.setAttribute("aria-pressed", on ? "true" : "false");
  }
  function toggleVertical() {
    var on = !document.body.classList.contains("vertical-writing");
    storageSet("chanwiki.vertical", on ? "1" : "0");
    applyVertical(on);
  }
  function savedFontSize() {
    var raw = parseInt(storageGet("chanwiki.fontSize") || "0", 10);
    return isNaN(raw) ? 0 : raw;
  }
  function applyLineHeight(level) {
    var clamped = Math.max(0, Math.min(2, parseInt(level, 10) || 0));
    document.documentElement.setAttribute("data-line-height", String(clamped));
    if (lineHeightBtn) {
      lineHeightBtn.textContent = "Line spacing: " + LINE_HEIGHT_LABELS[clamped];
      lineHeightBtn.setAttribute("aria-pressed", clamped === 0 ? "false" : "true");
    }
    return clamped;
  }
  function currentLineHeight() {
    var v = parseInt(document.documentElement.getAttribute("data-line-height") || "0", 10);
    return isNaN(v) ? 0 : v;
  }
  function setLineHeight(level) {
    var v = applyLineHeight(level);
    storageSet("chanwiki.lineHeight", String(v));
  }
  function cycleLineHeight() { setLineHeight((currentLineHeight() + 1) % LINE_HEIGHT_LABELS.length); }
  function applyQuiet(on) {
    document.body.classList.toggle("quiet-reading", !!on);
    if (quietBtn) quietBtn.setAttribute("aria-pressed", on ? "true" : "false");
  }
  function toggleQuiet() {
    var on = !document.body.classList.contains("quiet-reading");
    applyQuiet(on);
    if (on) showToast("Quiet reading — press Esc or the exit button to return");
  }
  applyFontSize(savedFontSize());
  applyLineHeight(parseInt(storageGet("chanwiki.lineHeight") || "0", 10));
  applyVertical(storageGet("chanwiki.vertical") === "1");

  if (workArticle) {
    var smBtn = document.getElementById("font-smaller");
    var lgBtn = document.getElementById("font-larger");
    if (smBtn) smBtn.addEventListener("click", function () { setFontSize(currentFontSize() - 1); });
    if (lgBtn) lgBtn.addEventListener("click", function () { setFontSize(currentFontSize() + 1); });
    if (lineHeightBtn) lineHeightBtn.addEventListener("click", cycleLineHeight);
    if (verticalBtn) verticalBtn.addEventListener("click", toggleVertical);
    if (quietBtn) quietBtn.addEventListener("click", toggleQuiet);
    if (quietExit) quietExit.addEventListener("click", function () { applyQuiet(false); });

    Array.prototype.forEach.call(document.querySelectorAll(".copy-btn"), function (btn) {
      btn.addEventListener("click", function () {
        var target = document.getElementById(btn.getAttribute("data-copy-target") || "");
        if (!target) return;
        copyText(target.textContent, function (ok) {
          showToast(ok ? "Copied work citation" : "Copy failed; select the citation text to copy");
        });
      });
    });

    var workTitle = workArticle.getAttribute("data-title") || "";
    var workCbeta = workArticle.getAttribute("data-cbeta-id") || "";
    var workCanonical = workArticle.getAttribute("data-canonical") || window.location.href.split("#")[0];
    function unitCitation(unit, lbRange) {
      var juan = unit.getAttribute("data-juan") || "";
      return "Chan Wiki. 《" + workTitle + "》 (CBETA " + workCbeta + "), juan " + juan +
        ", lb " + lbRange + ". " + workCanonical + "#" + unit.id;
    }
    Array.prototype.forEach.call(document.querySelectorAll(".unit .lb"), function (lb) {
      lb.setAttribute("role", "button");
      lb.setAttribute("tabindex", "0");
      lb.setAttribute("aria-label", "Copy passage citation for lb " + (lb.getAttribute("data-lb") || ""));
      function copyPassage() {
        var unit = lb.parentElement;
        while (unit && !(unit.classList && unit.classList.contains("unit"))) unit = unit.parentElement;
        if (!unit) return;
        var lbRange = lb.getAttribute("data-lb") || ((unit.getAttribute("data-lb-start") || "") + "–" + (unit.getAttribute("data-lb-end") || ""));
        var citation = unitCitation(unit, lbRange);
        copyText(citation, function (ok) {
          showToast(ok ? "Copied passage citation for lb " + lbRange : "Copy failed; select the passage URL to copy");
        });
      }
      lb.addEventListener("click", copyPassage);
      lb.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); copyPassage(); }
      });
    });

    var unitEls = Array.prototype.slice.call(workArticle.querySelectorAll(".unit"));
    var unitCursor = -1;
    function visibleUnitIndex() {
      if (unitCursor >= 0 && unitCursor < unitEls.length) return unitCursor;
      var best = 0;
      for (var i = 0; i < unitEls.length; i++) {
        if (unitEls[i].getBoundingClientRect().top >= 90) { best = i; break; }
        best = i;
      }
      return best;
    }
    document.addEventListener("keydown", function (e) {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      var t = e.target;
      var tag = t && t.tagName ? t.tagName.toUpperCase() : "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable)) return;
      if (e.key === "d") { e.preventDefault(); toggleTheme(); return; }
      if (e.key === "l") { e.preventDefault(); cycleLineHeight(); return; }
      if (e.key === "t") { e.preventDefault(); toggleVertical(); return; }
      if (e.key === "f") { e.preventDefault(); toggleQuiet(); return; }
      if (e.key === "Escape" && document.body.classList.contains("quiet-reading")) {
        e.preventDefault();
        applyQuiet(false);
        return;
      }
      if (e.key === "+" || e.key === "=") { e.preventDefault(); setFontSize(currentFontSize() + 1); return; }
      if (e.key === "-") { e.preventDefault(); setFontSize(currentFontSize() - 1); return; }
      if (e.key === "c") {
        var ct = document.getElementById("work-citation");
        if (ct) {
          e.preventDefault();
          copyText(ct.textContent, function (ok) { showToast(ok ? "Copied work citation" : "Copy failed; select the citation text to copy"); });
        }
        return;
      }
      if (e.key === "j" || e.key === "k") {
        if (!unitEls.length) return;
        e.preventDefault();
        var idx = visibleUnitIndex() + (e.key === "j" ? 1 : -1);
        idx = Math.max(0, Math.min(unitEls.length - 1, idx));
        unitCursor = idx;
        unitEls[idx].scrollIntoView({ block: "start" });
        return;
      }
      if (e.key === "[") {
        var prev = document.querySelector(".work-pager .pager-prev");
        if (prev) { e.preventDefault(); window.location.href = prev.href; }
        return;
      }
      if (e.key === "]") {
        var next = document.querySelector(".work-pager .pager-next");
        if (next) { e.preventDefault(); window.location.href = next.href; }
      }
    });
  } else {
    document.addEventListener("keydown", function (e) {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      var t = e.target;
      var tag = t && t.tagName ? t.tagName.toUpperCase() : "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (t && t.isContentEditable)) return;
      if (e.key === "d") { e.preventDefault(); toggleTheme(); }
    });
  }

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

  // Scope / manifest filter.
  var scopeTable = document.getElementById("scope-table");
  if (scopeTable) {
    var sRows = Array.prototype.slice.call(scopeTable.querySelectorAll("tbody tr"));
    var sqEl = document.getElementById("scope-q");
    var sdEl = document.getElementById("scope-decision");
    var scEl = document.getElementById("scope-canon");
    var sStatus = document.getElementById("scope-status");
    function filterScope() {
      var q = (sqEl && sqEl.value || "").trim().toLowerCase();
      var dec = sdEl ? sdEl.value : "";
      var canon = scEl ? scEl.value : "";
      var shown = 0;
      sRows.forEach(function (r) {
        var ok = (!dec || r.dataset.decision === dec) &&
                 (!canon || r.dataset.canon === canon) &&
                 (!q || (r.dataset.search || "").toLowerCase().indexOf(q) !== -1);
        r.style.display = ok ? "" : "none";
        if (ok) shown++;
      });
      if (sStatus) sStatus.textContent = "Showing " + shown.toLocaleString() + " of " + sRows.length.toLocaleString() + " manifest entries";
    }
    [sqEl, sdEl, scEl].forEach(function (el) {
      if (el) el.addEventListener(el.tagName === "SELECT" ? "change" : "input", filterScope);
    });
    filterScope();
  }

  // Masters page interactive lineage tree.
  var lineageSvg = document.getElementById("lineage-tree");
  if (lineageSvg) {
    var lineageDataEl = document.getElementById("lineage-data");
    var lineageData = null;
    try { lineageData = lineageDataEl ? JSON.parse(lineageDataEl.textContent) : null; } catch (e) {}
    var nodeEls = Array.prototype.slice.call(lineageSvg.querySelectorAll(".lineage-node"));
    var edgeEls = Array.prototype.slice.call(lineageSvg.querySelectorAll(".lineage-edge"));
    var schoolSel = document.getElementById("lineage-school");
    var eraSel = document.getElementById("lineage-era");
    var resetBtn = document.getElementById("lineage-reset");
    var lineageStatus = document.getElementById("lineage-status");
    var detailEl = document.getElementById("lineage-detail");
    var tableEl = document.getElementById("lineage-table");
    var rowEls = tableEl ? Array.prototype.slice.call(tableEl.querySelectorAll("tbody tr")) : [];
    var nodeById = Object.create(null);
    var parents = Object.create(null);
    var children = Object.create(null);
    var selectedId = null;
    var focusedId = null;
    nodeEls.forEach(function (n) {
      nodeById[n.getAttribute("data-id")] = n;
    });
    edgeEls.forEach(function (e) {
      var a = e.getAttribute("data-from"), b = e.getAttribute("data-to");
      (parents[b] = parents[b] || []).push(a);
      (children[a] = children[a] || []).push(b);
    });
    function lineageVisible(el) {
      return (!schoolSel || !schoolSel.value || el.getAttribute("data-school") === schoolSel.value) &&
             (!eraSel || !eraSel.value || el.getAttribute("data-era") === eraSel.value);
    }
    function applyLineageFilter() {
      var vis = Object.create(null);
      var shown = 0;
      nodeEls.forEach(function (n) {
        var id = n.getAttribute("data-id");
        var ok = lineageVisible(n);
        vis[id] = ok;
        n.classList.toggle("lineage-hidden", !ok);
        if (ok) shown++;
      });
      var shownEdges = 0;
      edgeEls.forEach(function (e) {
        var ok = vis[e.getAttribute("data-from")] && vis[e.getAttribute("data-to")];
        e.classList.toggle("lineage-hidden", !ok);
        if (ok) shownEdges++;
      });
      rowEls.forEach(function (r) { r.hidden = !lineageVisible(r); });
      if (lineageStatus) {
        var filtered = (schoolSel && schoolSel.value) || (eraSel && eraSel.value);
        lineageStatus.textContent = "Showing " + shown + " of " + nodeEls.length + " masters and " +
          shownEdges + " of " + edgeEls.length + " lineage edges" + (filtered ? " (filtered)" : "") + ".";
      }
    }
    function clearHighlight() {
      nodeEls.forEach(function (n) { n.classList.remove("lineage-related", "lineage-active"); });
      edgeEls.forEach(function (e) { e.classList.remove("lineage-edge-active"); });
    }
    function highlightLineage(id) {
      clearHighlight();
      if (!id || !nodeById[id]) return;
      nodeById[id].classList.add("lineage-active");
      (parents[id] || []).forEach(function (p) {
        if (nodeById[p]) nodeById[p].classList.add("lineage-related");
      });
      (children[id] || []).forEach(function (c) {
        if (nodeById[c]) nodeById[c].classList.add("lineage-related");
      });
      edgeEls.forEach(function (e) {
        if (e.getAttribute("data-from") === id || e.getAttribute("data-to") === id) {
          e.classList.add("lineage-edge-active");
        }
      });
    }
    function showLineageDetail(id) {
      if (!detailEl) return;
      while (detailEl.firstChild) detailEl.removeChild(detailEl.firstChild);
      var h = document.createElement("h3");
      detailEl.appendChild(h);
      var m = (id && lineageData && lineageData.masters) ? lineageData.masters[id] : null;
      if (!m) {
        h.textContent = "Selected master";
        var hint = document.createElement("p");
        hint.className = "small";
        hint.textContent = "Select a node in the tree to see its details and profile link.";
        detailEl.appendChild(hint);
        return;
      }
      h.textContent = (m.zh || "") + (m.en ? " · " + m.en : "");
      var meta = document.createElement("p");
      meta.className = "small";
      meta.textContent = [m.dates, m.era, m.school].filter(Boolean).join(" · ");
      detailEl.appendChild(meta);
      if (m.summary) {
        var summary = document.createElement("p");
        summary.textContent = m.summary;
        detailEl.appendChild(summary);
      }
      var dl = document.createElement("dl");
      dl.className = "meta-grid compact";
      function addRow(label, nodes) {
        var dt = document.createElement("dt");
        dt.textContent = label;
        dl.appendChild(dt);
        var dd = document.createElement("dd");
        if (!nodes || !nodes.length) {
          dd.textContent = "—";
        } else {
          nodes.forEach(function (item, idx) {
            if (idx) dd.appendChild(document.createTextNode(", "));
            dd.appendChild(item);
          });
        }
        dl.appendChild(dd);
      }
      function refNode(rid, raw) {
        if (rid && lineageData.masters[rid]) {
          var a = document.createElement("a");
          a.href = "#master-" + rid;
          a.textContent = lineageData.masters[rid].en || lineageData.masters[rid].zh || rid;
          return a;
        }
        return document.createTextNode(raw || "");
      }
      var teacherNodes = m.teacher ? [refNode(m.teacher, m.teacher_raw)] : (m.teacher_raw ? [document.createTextNode(m.teacher_raw)] : []);
      addRow("Teacher", teacherNodes);
      addRow("Disciples", (m.disciples || []).map(function (d) { return refNode(d.id, d.name); }));
      detailEl.appendChild(dl);
      var prof = document.createElement("p");
      var pa = document.createElement("a");
      pa.href = "#master-" + id;
      pa.textContent = "Open full profile for " + (m.en || m.zh || id);
      prof.appendChild(pa);
      detailEl.appendChild(prof);
    }
    function selectLineage(id) {
      if (selectedId && nodeById[selectedId]) {
        nodeById[selectedId].classList.remove("lineage-selected");
        nodeById[selectedId].setAttribute("aria-pressed", "false");
      }
      selectedId = id;
      if (id && nodeById[id]) {
        nodeById[id].classList.add("lineage-selected");
        nodeById[id].setAttribute("aria-pressed", "true");
        highlightLineage(id);
      } else {
        clearHighlight();
        if (focusedId) highlightLineage(focusedId);
      }
      showLineageDetail(id);
    }
    nodeEls.forEach(function (n) {
      var id = n.getAttribute("data-id");
      n.addEventListener("mouseenter", function () { focusedId = id; highlightLineage(id); });
      n.addEventListener("mouseleave", function () { focusedId = null; highlightLineage(selectedId); });
      n.addEventListener("focus", function () { focusedId = id; highlightLineage(id); });
      n.addEventListener("blur", function () { focusedId = null; highlightLineage(selectedId); });
      n.addEventListener("click", function () { selectLineage(selectedId === id ? null : id); });
      n.addEventListener("keydown", function (ev) {
        if (ev.key === "Enter" || ev.key === " " || ev.key === "Spacebar") {
          ev.preventDefault();
          selectLineage(selectedId === id ? null : id);
        } else if (ev.key === "Escape") {
          selectLineage(null);
        }
      });
    });
    [schoolSel, eraSel].forEach(function (el) {
      if (el) el.addEventListener("change", applyLineageFilter);
    });
    if (resetBtn) {
      resetBtn.addEventListener("click", function () {
        if (schoolSel) schoolSel.value = "";
        if (eraSel) eraSel.value = "";
        selectLineage(null);
        applyLineageFilter();
      });
    }
    applyLineageFilter();
    if (window.location.hash && window.location.hash.indexOf("#master-") === 0) {
      var hashId = window.location.hash.slice("#master-".length);
      if (nodeById[hashId]) selectLineage(hashId);
    }
  }

  // Optional bounded assistant panel / corpus ask box (off by default; degrades when unavailable).
  var assistantPanels = Array.prototype.slice.call(document.querySelectorAll("[data-assistant-panel]"));
  if (assistantPanels.length) {
    var assistantMeta = document.querySelector('meta[name="chanwiki-assistant-api"]');
    var assistantBase = ((assistantMeta && assistantMeta.getAttribute("content")) || "/assistant-api").replace(/\/+$/, "");
    function assistantSafeHref(url) {
      return /^\/works\/[a-z0-9]+\.html#u\d{6}$/.test(url || "") ? url : "#";
    }
    function assistantRequest(path, opts) {
      return fetch(assistantBase + path, opts).then(function (r) {
        return r.text().then(function (txt) {
          var data = null;
          try { data = txt ? JSON.parse(txt) : null; } catch (e) {}
          if (!r.ok) {
            var m = (data && data.message) || (r.status === 404
              ? "The assistant is not available right now. The reading site works without it."
              : "The assistant is currently unavailable.");
            var err = new Error(m);
            err.assistantMessage = m;
            err.status = r.status;
            throw err;
          }
          if (!data) throw new Error("The assistant returned an unreadable response.");
          return data;
        });
      }, function () {
        var netErr = new Error("The assistant is not available right now. The reading site works without it.");
        netErr.assistantMessage = netErr.message;
        throw netErr;
      });
    }
    function assistantEl(tag, cls, text) {
      var el = document.createElement(tag);
      if (cls) el.className = cls;
      if (text !== undefined) el.textContent = text;
      return el;
    }
    function assistantReferences(refs) {
      var ol = document.createElement("ol");
      ol.className = "assistant-references";
      (Array.isArray(refs) ? refs : []).forEach(function (ref, idx) {
        if (!ref || typeof ref !== "object") return;
        var li = document.createElement("li");
        var a = document.createElement("a");
        a.href = assistantSafeHref(ref.url);
        var title = ref.title || ref.work_id || "Passage";
        a.textContent = "《" + title + "》" + (ref.cbeta_id ? " (" + ref.cbeta_id + ")" : "");
        li.appendChild(a);
        var bits = [];
        if (ref.unit_id) bits.push("unit " + ref.unit_id);
        if (ref.juan) bits.push("juan " + ref.juan);
        if (ref.lb_start || ref.lb_end) bits.push("lb " + (ref.lb_start || "") + "–" + (ref.lb_end || ""));
        if (bits.length) li.appendChild(assistantEl("div", "small", bits.join(" · ")));
        if (ref.quote) {
          var q = assistantEl("blockquote", "assistant-ref-quote zh", ref.quote);
          q.setAttribute("lang", "zh-Hant");
          li.appendChild(q);
        }
        ol.appendChild(li);
      });
      return ol;
    }
    function initAssistantPanel(panel) {
      var workId = panel.getAttribute("data-assistant-work") || "";
      var form = panel.querySelector("#assistant-form");
      var questionEl = panel.querySelector("#assistant-question");
      var submitEl = panel.querySelector("#assistant-submit");
      var clearEl = panel.querySelector("#assistant-clear");
      var statusEl = panel.querySelector("#assistant-status");
      var logEl = panel.querySelector("#assistant-log");
      var labelEl = panel.querySelector("[data-assistant-context-label]");
      var clearCtxEl = panel.querySelector("[data-assistant-context-clear]");
      var storageKey = "chanwiki.assistant.chat.v1:" + (workId || "library");
      var conversation = [];
      var contextUnitId = "";
      var available = false;
      var pending = false;

      try {
        var stored = window.sessionStorage.getItem(storageKey);
        if (stored) conversation = JSON.parse(stored);
      } catch (e) { conversation = []; }
      if (!Array.isArray(conversation)) conversation = [];
      conversation = conversation.filter(function (t) {
        return t && (t.role === "user" || t.role === "assistant") && typeof t.content === "string";
      }).slice(-12);

      function saveConversation() {
        try { window.sessionStorage.setItem(storageKey, JSON.stringify(conversation.slice(-12))); } catch (e) {}
      }
      function setAssistantStatus(msg, bad) {
        if (!statusEl) return;
        statusEl.textContent = msg;
        statusEl.classList.toggle("assistant-unavailable", !!bad);
      }
      function contextObject() {
        if (!workId) return null;
        var ctx = {work_id: workId};
        if (contextUnitId) ctx.unit_id = contextUnitId;
        return ctx;
      }
      function updateContextLabel() {
        if (!labelEl) return;
        if (!workId) { labelEl.textContent = "across the public library"; return; }
        if (!contextUnitId) { labelEl.textContent = "this work"; return; }
        var unitEl = document.getElementById(contextUnitId);
        var lb = unitEl ? (unitEl.getAttribute("data-lb-start") || "") + "–" + (unitEl.getAttribute("data-lb-end") || "") : "";
        labelEl.textContent = "passage " + contextUnitId + (lb ? " · lb " + lb : "");
      }
      function setAssistantContext(unitId) {
        if (!workId) return;
        contextUnitId = /^u\d{6}$/.test(unitId || "") ? unitId : "";
        updateContextLabel();
      }
      function renderConversation() {
        if (!logEl) return;
        logEl.textContent = "";
        conversation.forEach(function (turn) {
          var wrap = assistantEl("div", "assistant-turn " + (turn.role === "user" ? "assistant-user" : "assistant-answer"));
          wrap.appendChild(assistantEl("div", "assistant-role", turn.role === "user" ? "You" : "Assistant"));
          wrap.appendChild(assistantEl("div", "assistant-answer-text", turn.content || ""));
          if (turn.role === "assistant" && Array.isArray(turn.references) && turn.references.length) {
            wrap.appendChild(assistantReferences(turn.references));
          }
          logEl.appendChild(wrap);
        });
      }
      function refreshAssistantStatus() {
        if (submitEl) submitEl.disabled = true;
        setAssistantStatus("Checking assistant availability…", false);
        return assistantRequest("/status").then(function (st) {
          available = !!(st && st.available);
          setAssistantStatus((st && st.message) || (available ? "The assistant is available." : "The assistant is currently unavailable."), !available);
          if (submitEl) submitEl.disabled = !available || pending;
          return available;
        }, function (err) {
          available = false;
          setAssistantStatus(err.assistantMessage || "The assistant is not available right now. The reading site works without it.", true);
          if (submitEl) submitEl.disabled = true;
          return false;
        });
      }
      if (form) {
        form.addEventListener("submit", function (e) {
          e.preventDefault();
          if (pending) return;
          var q = (questionEl && questionEl.value || "").trim();
          if (!q) { setAssistantStatus("Please enter a question.", true); return; }
          var prior = conversation.filter(function (t) {
            return (t.role === "user" || t.role === "assistant") && typeof t.content === "string";
          }).slice(-8).map(function (t) { return {role: t.role, content: t.content}; });
          var userTurn = {role: "user", content: q};
          conversation.push(userTurn);
          renderConversation();
          if (questionEl) questionEl.value = "";
          pending = true;
          if (submitEl) submitEl.disabled = true;
          setAssistantStatus("Asking the public-library assistant…", false);
          var payload = {question: q, messages: prior};
          var ctx = contextObject();
          if (ctx) payload.context = ctx;
          assistantRequest("/ask", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(payload)
          }).then(function (data) {
            pending = false;
            var ans = data && typeof data.answer === "string" ? data.answer : "";
            var refs = data && Array.isArray(data.references) ? data.references : [];
            if (!ans) throw new Error("The assistant returned an empty answer.");
            conversation.push({role: "assistant", content: ans, references: refs});
            conversation = conversation.slice(-12);
            saveConversation();
            renderConversation();
            setAssistantStatus("Answer ready. Every item has a numbered reference; prompts are ephemeral.", false);
            if (submitEl) submitEl.disabled = !available;
          }).catch(function (err) {
            pending = false;
            if (conversation.length && conversation[conversation.length - 1] === userTurn) conversation.pop();
            saveConversation();
            renderConversation();
            if (questionEl && !questionEl.value) questionEl.value = q;
            if (err && (err.status === 503 || err.status === 403)) available = false;
            setAssistantStatus((err && (err.assistantMessage || err.message)) ||
              "The assistant is not available right now. The reading site works without it.", true);
            if (submitEl) submitEl.disabled = !available;
          });
        });
      }
      if (clearEl) {
        clearEl.addEventListener("click", function () {
          conversation = [];
          saveConversation();
          renderConversation();
          setAssistantStatus(available ? "Conversation cleared." : "Conversation cleared; the assistant is still unavailable.", !available);
        });
      }
      if (clearCtxEl) {
        clearCtxEl.addEventListener("click", function () { setAssistantContext(""); });
      }
      if (workId) {
        var workEl = document.querySelector(".work-page");
        if (workEl) {
          workEl.addEventListener("click", function (e) {
            var t = e.target;
            while (t && t !== workEl && !(t.classList && t.classList.contains("unit"))) t = t.parentElement;
            if (t && t.classList && t.classList.contains("unit") && /^u\d{6}$/.test(t.id || "")) {
              setAssistantContext(t.id);
            }
          });
        }
        var hashMatch = (window.location.hash || "").match(/^#(u\d{6})$/);
        if (hashMatch) setAssistantContext(hashMatch[1]);
        updateContextLabel();
      }
      renderConversation();
      if (panel.getAttribute("data-assistant-auto-status") === "1") {
        refreshAssistantStatus();
      } else {
        var detailsEl = panel.closest ? panel.closest("details") : null;
        if (detailsEl) {
          detailsEl.addEventListener("toggle", function () {
            if (detailsEl.open) refreshAssistantStatus();
          });
        }
      }
    }
    assistantPanels.forEach(initAssistantPanel);
  }

  // Deterministic daily reading (no cookies, reading state, or tracking).
  var dailyHome = document.querySelector("[data-daily-home]");
  var dailyPage = document.querySelector("[data-daily-page]");
  if (dailyHome || dailyPage) {
    var dailyCitation = "";
    function dailyPad(n) { return n < 10 ? "0" + n : String(n); }
    function dailyIso(d) {
      return d.getFullYear() + "-" + dailyPad(d.getMonth() + 1) + "-" + dailyPad(d.getDate());
    }
    function dailySelectedDate() {
      var now = new Date();
      try {
        var raw = new URLSearchParams(window.location.search).get("day");
        if (raw && /^\d{4}-\d{2}-\d{2}$/.test(raw)) {
          var parts = raw.split("-");
          var y = parseInt(parts[0], 10), m = parseInt(parts[1], 10), day = parseInt(parts[2], 10);
          var d = new Date(y, m - 1, day);
          if (!isNaN(d.getTime()) && d.getFullYear() === y && d.getMonth() === m - 1 && d.getDate() === day) return d;
        }
      } catch (e) {}
      return now;
    }
    function dailyDayOfYear(d) {
      var start = Date.UTC(d.getFullYear(), 0, 1);
      var cur = Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
      return Math.floor((cur - start) / 86400000) + 1;
    }
    function dailyShift(d, delta) {
      return new Date(d.getFullYear(), d.getMonth(), d.getDate() + delta);
    }
    function dailyMeta(entry) {
      return [entry.author, entry.cbeta_id, entry.juan ? "juan " + entry.juan : "", entry.heading]
        .filter(Boolean).join(" · ");
    }
    function renderDaily(entry, total, data) {
      var lb = (entry.lb_start || "") + "–" + (entry.lb_end || "");
      var today = dailySelectedDate();
      var iso = dailyIso(today);
      dailyCitation = "Chan Wiki. 《" + entry.title + "》 (CBETA " + entry.cbeta_id + "), juan " +
        entry.juan + ", lb " + lb + ". " + (window.location.origin || "https://chanwiki.duckdns.org") + entry.url;
      if (dailyHome && dailyHome.getAttribute("data-daily-home") === "1") {
        var homeBody = document.getElementById("today-reading-body");
        if (homeBody) {
          homeBody.innerHTML =
            '<p class="daily-text" lang="zh-Hant">' + escHtml(entry.text) + '</p>' +
            '<p class="daily-meta"><a href="' + escHtml(entry.url) + '">' + escHtml(entry.title) +
            '</a>' + (dailyMeta(entry) ? ' · ' + escHtml(dailyMeta(entry)) : '') +
            ' · lb ' + escHtml(lb) + '</p>';
        }
      }
      if (dailyPage && dailyPage.getAttribute("data-daily-page") === "1") {
        dailyPage.innerHTML =
          '<p class="daily-date">' + escHtml(iso) + ' · Day ' + escHtml(entry.day) + ' of ' +
          escHtml(total) + '</p>' +
          '<h2 lang="zh-Hant"><a href="' + escHtml(entry.url) + '">' + escHtml(entry.title) + '</a></h2>' +
          '<p class="small">' + escHtml(dailyMeta(entry)) + '</p>' +
          '<p class="daily-text" lang="zh-Hant">' + escHtml(entry.text) + '</p>' +
          '<p class="daily-source">lb ' + escHtml(lb) + ' · <a href="' + escHtml(entry.url) +
          '">Read in context</a> · <a href="/works/' + escHtml(entry.work_id) + '.html">Work page</a></p>' +
          '<p class="small citation-text">' + escHtml(dailyCitation) + '</p>' +
          '<p><button type="button" class="tool-btn" data-daily-copy="1">Copy passage citation</button></p>' +
          '<nav class="work-pager daily-nav" aria-label="Reading rhythm days">' +
          '<a class="pager-prev" href="/reading.html?day=' + escHtml(dailyIso(dailyShift(today, -1))) + '">← Previous day</a>' +
          '<a href="/reading.html">Today</a>' +
          '<a class="pager-next" href="/reading.html?day=' + escHtml(dailyIso(dailyShift(today, 1))) + '">Next day →</a>' +
          '</nav>';
      }
    }
    if (dailyPage) {
      dailyPage.addEventListener("click", function (e) {
        var t = e.target;
        if (!t || !t.getAttribute || t.getAttribute("data-daily-copy") === null) return;
        copyText(dailyCitation, function (ok) {
          showToast(ok ? "Copied daily passage citation" : "Copy failed; select the citation text to copy");
        });
      });
    }
    fetch("/index/daily.json").then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (data) {
      var entries = (data && data.entries) || [];
      if (!entries.length) return;
      var today = dailySelectedDate();
      var entry = entries[(dailyDayOfYear(today) - 1) % entries.length];
      renderDaily(entry, entries.length, data);
    }).catch(function () {
      if (dailyPage) dailyPage.innerHTML = '<p class="small">Could not load the daily reading index. You can still <a href="/works.html">browse the works</a>.</p>';
      if (dailyHome) {
        var homeBody = document.getElementById("today-reading-body");
        if (homeBody) homeBody.innerHTML = '<p class="small">Could not load today\'s passage; you can still <a href="/works.html">browse the works</a>.</p>';
      }
    });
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
  var sortSel = document.getElementById("sort-order");
  var index = null;
  var loaded = false;
  var state = null;
  var shardStates = [];
  var searchSeq = 0;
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
    if (sortSel && p.get("sort") !== null) sortSel.value = p.get("sort");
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
      if (sortSel && sortSel.value && sortSel.value !== "relevance") p.set("sort", sortSel.value);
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

  function parseQuery(raw) {
    var include = [], exclude = [], includeNorms = [], excludeNorms = [];
    var s = raw || "";
    var i = 0;
    while (i < s.length) {
      while (i < s.length && /\s/.test(s.charAt(i))) i++;
      if (i >= s.length) break;
      var excluded = false;
      if (s.charAt(i) === "-") { excluded = true; i++; }
      var phrase = false;
      var term = "";
      if (i < s.length && (s.charAt(i) === '"' || s.charAt(i) === "\u201c" || s.charAt(i) === "\u300c")) {
        phrase = true;
        var first = s.charAt(i);
        var close = first === '"' ? '"' : (first === "\u201c" ? "\u201d" : "\u300d");
        i++;
        while (i < s.length && s.charAt(i) !== close) { term += s.charAt(i); i++; }
        if (i < s.length) i++;
      } else {
        while (i < s.length && !/\s/.test(s.charAt(i))) { term += s.charAt(i); i++; }
      }
      var rawLower = term.toLowerCase();
      var norm = normCJK(term).toLowerCase();
      if (!rawLower) continue;
      var token = {raw: term, rawLower: rawLower, norm: norm, phrase: phrase, excluded: excluded};
      if (excluded) {
        exclude.push(token);
        if (norm) excludeNorms.push(norm);
      } else {
        include.push(token);
        if (norm) includeNorms.push(norm);
      }
    }
    return {include: include, exclude: exclude, includeNorms: includeNorms, excludeNorms: excludeNorms};
  }

  function tokenInHays(tok, hayLower, hayNormLower) {
    return hayLower.indexOf(tok.rawLower) !== -1 ||
      (tok.norm && hayNormLower.indexOf(tok.norm) !== -1);
  }

  function queryMatchesHays(parsed, hayLower, hayNormLower) {
    for (var i = 0; i < parsed.exclude.length; i++) {
      if (tokenInHays(parsed.exclude[i], hayLower, hayNormLower)) return false;
    }
    for (var j = 0; j < parsed.include.length; j++) {
      if (!tokenInHays(parsed.include[j], hayLower, hayNormLower)) return false;
    }
    return true;
  }

  function unitMatches(text, parsed) {
    for (var i = 0; i < parsed.excludeNorms.length; i++) {
      if (text.indexOf(parsed.excludeNorms[i]) !== -1) return false;
    }
    for (var j = 0; j < parsed.includeNorms.length; j++) {
      if (text.indexOf(parsed.includeNorms[j]) === -1) return false;
    }
    return true;
  }

  function workHay(wi) {
    var w = index.works[wi];
    if (w._h === undefined) {
      w._h = [
        index.work_ids[wi], w.t || "", w.a || "", w.b || "", w.m || "",
        w.tz || "", w.te || "", (w.al || []).join(" "), w.cat || "", w.c || "", w.d || ""
      ].join(" ").toLowerCase();
      w._n = normCJK(w._h);
    }
    return w._h;
  }

  function workNormHay(wi) {
    workHay(wi);
    return index.works[wi]._n;
  }

  function currentOrder() {
    return sortSel && sortSel.value ? sortSel.value : "relevance";
  }

  function compareTitle(a, b) {
    return index.works[a].t.localeCompare(index.works[b].t, "zh-Hans-CN");
  }

  function compareWorkMatches(a, b) {
    if (currentOrder() === "work") return a - b;
    return compareTitle(a, b);
  }

  function withMark(text, terms, maxLen) {
    var list = terms || [];
    var pos = -1;
    for (var ti = 0; ti < list.length; ti++) {
      if (!list[ti]) continue;
      var p = text.indexOf(list[ti]);
      if (p !== -1 && (pos === -1 || p < pos)) pos = p;
    }
    var start = pos > 60 ? pos - 60 : 0;
    var snippet = text.slice(start, start + (maxLen || 180));
    if (pos === -1 || !list.length) return escHtml(snippet);
    var matches = [];
    for (var a = 0; a < list.length; a++) {
      var term = list[a];
      if (!term) continue;
      var idx = snippet.indexOf(term);
      while (idx !== -1) {
        matches.push({start: idx, end: idx + term.length, len: term.length});
        idx = snippet.indexOf(term, idx + 1);
      }
    }
    matches.sort(function (x, y) { return x.start - y.start || y.len - x.len; });
    var out = [];
    var cursor = 0;
    for (var mi = 0; mi < matches.length; mi++) {
      var m = matches[mi];
      if (m.start < cursor) continue;
      out.push(escHtml(snippet.slice(cursor, m.start)));
      out.push("<mark>" + escHtml(snippet.slice(m.start, m.end)) + "</mark>");
      cursor = m.end;
    }
    out.push(escHtml(snippet.slice(cursor)));
    return out.join("");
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

  function unitCard(u, parsed) {
    var wi = u[0];
    var w = index.works[wi];
    var heading = index.headings[u[3]] || "";
    var juan = index.juans[u[2]] || "";
    var href = w.u + "#" + u[1];
    var title = w.t + (heading ? " · " + heading : "") + " · juan " + juan;
    return '<div class="result"><div class="result-title"><a href="' + escHtml(href) + '">' +
      escHtml(title) + '</a></div><div class="result-meta">' + escHtml(w.a || "—") +
      ' · lb ' + escHtml((u[4] || "") + "–" + (u[5] || "")) + '</div><div class="snippet">' +
      withMark(u[6], parsed.includeNorms, 190) + '</div></div>';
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
    if (st.hasPassages) {
      if (st.passagesLoading) {
        html.push('<section class="result-section"><h2>Passages by work</h2>' +
          '<p class="small">Loading passage shards…</p></section>');
      } else if (st.groups.length) {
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
          for (var i = 0; i < g.shown; i++) html.push(unitCard(g.hits[i], st.parsed));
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

  function shardState(si) {
    if (!shardStates[si]) shardStates[si] = {status: "idle", units: [], promise: null};
    return shardStates[si];
  }

  function loadShard(si) {
    var st = shardState(si);
    if (st.status === "ready") return Promise.resolve(st);
    if (st.status === "loading") return st.promise;
    st.status = "loading";
    var shard = index.shards[si];
    st.promise = fetch(shard.url).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    }).then(function (data) {
      st.units = data.units || [];
      st.status = "ready";
      return st;
    }).catch(function (err) {
      st.status = "idle";
      st.promise = null;
      throw err;
    });
    return st.promise;
  }

  function neededShardIndices() {
    var seen = Object.create(null);
    var out = [];
    for (var wi = 0; wi < index.works.length; wi++) {
      if (!workAllowed(wi)) continue;
      var si = index.work_shards[wi];
      if (!seen[si]) {
        seen[si] = true;
        out.push(si);
      }
    }
    out.sort(function (a, b) { return a - b; });
    return out;
  }

  function runSearch() {
    if (!loaded) return;
    var seq = ++searchSeq;
    var raw = (qInput && qInput.value || "").trim();
    var parsed = parseQuery(raw);
    var hasQuery = parsed.include.length > 0 || parsed.exclude.length > 0;
    var hasPassages = parsed.includeNorms.length > 0 || parsed.excludeNorms.length > 0;
    if (!raw && !hasUnitFilters()) {
      state = null;
      resultsEl.innerHTML = "";
      syncLocation();
      setStatus("Enter a query or choose a filter. Full text is searched in the normalized CJK form; quoted phrases, AND terms, and -exclusions are supported.");
      return;
    }
    syncLocation();
    var workMatches = [];
    for (var wi = 0; wi < index.works.length; wi++) {
      if (!workAllowed(wi)) continue;
      if (!hasQuery || queryMatchesHays(parsed, workHay(wi), workNormHay(wi))) workMatches.push(wi);
    }
    workMatches.sort(compareWorkMatches);
    if (workMatches.length > 200) workMatches = workMatches.slice(0, 200);
    var curatedMatches = [];
    if (!hasUnitFilters() && hasQuery) {
      var cs = index.curated || [];
      for (var ci = 0; ci < cs.length; ci++) {
        var c = cs[ci];
        if (queryMatchesHays(parsed, c._h, c._n)) curatedMatches.push(c);
      }
      curatedMatches.sort(function (a, b) {
        var am = queryMatchesHays(parsed, a._t, a._tn) ? 0 : 1;
        var bm = queryMatchesHays(parsed, b._t, b._tn) ? 0 : 1;
        return am - bm || a.t.localeCompare(b.t, "zh-Hans-CN");
      });
    }
    var groups = [];
    var totalPassages = 0;
    if (hasPassages) {
      var needed = neededShardIndices();
      var missing = 0;
      for (var ni = 0; ni < needed.length; ni++) {
        if (shardState(needed[ni]).status !== "ready") missing++;
      }
      if (missing > 0) {
        state = {
          raw: raw, parsed: parsed, hasPassages: true, passagesLoading: true,
          workMatches: workMatches, curatedMatches: curatedMatches,
          groups: [], totalPassages: 0, worksShown: WORKS_PAGE
        };
        renderResults();
        setStatus("Loaded " + fmt(index.works.length) + " works metadata; loading " +
          missing + " of " + needed.length + " passage shard(s)…");
        Promise.all(needed.map(loadShard)).then(function () {
          if (seq === searchSeq) runSearch();
        }).catch(function (err) {
          if (seq === searchSeq) setStatus("Could not load passage shard: " + err.message);
        });
        return;
      }
      var byWork = Object.create(null);
      for (var si = 0; si < needed.length; si++) {
        var units = shardState(needed[si]).units;
        for (var i = 0; i < units.length; i++) {
          var u = units[i];
          if (!workAllowed(u[0])) continue;
          if (!unitMatches(u[6], parsed)) continue;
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
        var order = currentOrder();
        if (order === "work") return a.wi - b.wi;
        if (order === "title") return compareTitle(a.wi, b.wi);
        return b.hits.length - a.hits.length || compareTitle(a.wi, b.wi);
      });
      groups.forEach(function (g) { g.shown = Math.min(INITIAL_PER_WORK, g.hits.length); });
    }
    state = {
      raw: raw, parsed: parsed, hasPassages: hasPassages, passagesLoading: false,
      workMatches: workMatches, curatedMatches: curatedMatches,
      groups: groups, totalPassages: totalPassages, worksShown: WORKS_PAGE
    };
    renderResults();
    var bits = [];
    if (workMatches.length) bits.push(fmt(workMatches.length) + " matching work(s)");
    if (curatedMatches.length) bits.push(fmt(curatedMatches.length) + " curated match(es)");
    if (hasPassages) bits.push(fmt(totalPassages) + " passage(s) across " + fmt(groups.length) + " work(s)");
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
    var totalUnits = index.totals ? index.totals.units : 0;
    setStatus(fmt(totalUnits) + " units across " + fmt(index.works.length) +
      " works (" + fmt(index.shards.length) + " passage shard(s), loaded on demand). Search is done locally in your browser.");
    runSearch();
  }).catch(function (err) {
    setStatus("Could not load search index: " + err.message);
  });
  searchForm.addEventListener("submit", function (e) { e.preventDefault(); runSearch(); });
  if (qInput) qInput.addEventListener("input", schedule);
  [canonSel, dynSel, catSel, workSel, sortSel].forEach(function (el) {
    if (el) el.addEventListener("change", schedule);
  });
})();
"""


if __name__ == "__main__":
    raise SystemExit(main())
