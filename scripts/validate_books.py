#!/usr/bin/env python3
"""Validate the separate book, translation, article and Chan Masters enrichment layer.

Enforces the #141 settled constraints:
- book/translation/article/enrichment material stays out of the CBETA witness corpus;
- every record has source-register provenance, rights, review status and visibility;
- public display of content requires public visibility, recorded rights permission and review;
- metadata/link-only records may be public without content;
- draft/unreviewed material is never treated as reviewed or published;
- geo/owner records and uncleared content fail closed (never public).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BOOKS = ROOT / "data" / "books"
DEFAULT_CORPUS = ROOT / "data" / "corpus"
DEFAULT_MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
DEFAULT_CURATED = ROOT / "data" / "curated"

SCHEMA_LIBRARY = "chanwiki.books_library.v1"
SCHEMA_TRANSLATIONS = "chanwiki.books_translations.v1"
SCHEMA_ARTICLES = "chanwiki.books_articles.v1"
SCHEMA_ENRICHMENTS = "chanwiki.books_enrichments.v1"
EXPECTED_FILES = {
    "library.json": SCHEMA_LIBRARY,
    "translations.json": SCHEMA_TRANSLATIONS,
    "articles.json": SCHEMA_ARTICLES,
    "enrichments.json": SCHEMA_ENRICHMENTS,
}

ID_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HTTP_RE = re.compile(r"^https?://")
UNIT_ID_RE = re.compile(r"^u\d{6}$")
LB_RE = re.compile(r"^\d{4}[a-z]\d{2}$")

VISIBILITY_VALUES = ("public", "geo", "owner")
SOURCE_TYPE_VALUES = ("onedrive", "public_url", "fixture")
RIGHTS_STATUS_VALUES = ("cleared_public_display", "metadata_link_only", "not_cleared")
REVIEW_STATUS_VALUES = ("draft", "in_review", "reviewed", "rejected")
BOOK_KINDS = ("book", "reference")
METHOD_VALUES = ("human", "machine", "mixed")
ALIGNMENT_VALUES = ("passage", "whole_work")
ARTICLE_KINDS = ("topic", "work", "master", "practice", "history", "context")
ENRICHMENT_KINDS = ("biography", "teaching", "lineage", "reading")
SOURCE_REF_KINDS = ("book", "translation", "work")


def is_public_visible(record: dict) -> bool:
    """Only records explicitly marked public may appear anywhere in public output."""
    return record.get("visibility") == "public"


def is_reviewed(record: dict) -> bool:
    return ((record.get("provenance") or {}).get("review") or {}).get("status") == "reviewed"


def is_public_content_allowed(record: dict) -> bool:
    """Fail-closed gate for displaying content (excerpt, translation, article body, enrichment)."""
    if not is_public_visible(record):
        return False
    prov = record.get("provenance") or {}
    rights = prov.get("rights") or {}
    review = prov.get("review") or {}
    return (
        rights.get("status") == "cleared_public_display"
        and rights.get("public_display_permission") is True
        and review.get("status") == "reviewed"
    )


def _nonempty(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_date(value) -> bool:
    if not isinstance(value, str) or not DATE_RE.match(value):
        return False
    try:
        _dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def validate_provenance(where: str, rec: dict, errors: list[str]) -> None:
    """Validate the required source-register fields and fail-closed rights/review rules."""
    rec_id = rec.get("id")
    title = rec.get("title")
    if not _nonempty(rec_id) or not ID_RE.match(rec_id):
        errors.append(f"{where}: missing/invalid id {rec_id!r}")
    if not _nonempty(title):
        errors.append(f"{where}: missing title")
    if rec.get("visibility") not in VISIBILITY_VALUES:
        errors.append(f"{where}: invalid visibility {rec.get('visibility')!r}")
    prov = rec.get("provenance")
    if not isinstance(prov, dict):
        errors.append(f"{where}: missing provenance object")
        return
    for key in ("source", "transformation_notes"):
        if not _nonempty(prov.get(key)):
            errors.append(f"{where}: provenance.{key} missing/empty")
    source_type = prov.get("source_type")
    if source_type not in SOURCE_TYPE_VALUES:
        errors.append(f"{where}: invalid provenance.source_type {source_type!r}")
    if not _valid_date(prov.get("capture_date")):
        errors.append(f"{where}: invalid provenance.capture_date {prov.get('capture_date')!r}")
    sha = prov.get("sha256")
    rev = prov.get("revision")
    if sha is None and rev is None:
        errors.append(f"{where}: provenance requires sha256 or revision")
    if sha is not None and not (isinstance(sha, str) and HEX64_RE.match(sha)):
        errors.append(f"{where}: invalid provenance.sha256")
    if rev is not None and not _nonempty(rev):
        errors.append(f"{where}: invalid provenance.revision")
    if source_type == "fixture":
        # Fixtures must be unmistakably synthetic/test-only and cannot be mistaken for curated data.
        if not (isinstance(rec_id, str) and rec_id.startswith("fixture_")):
            errors.append(f"{where}: fixture id must start with 'fixture_'")
        if not (isinstance(title, str) and "fixture" in title.lower()):
            errors.append(f"{where}: fixture title must contain 'FIXTURE'")
    rights = prov.get("rights")
    if not isinstance(rights, dict):
        errors.append(f"{where}: missing provenance.rights")
    else:
        if not _nonempty(rights.get("license")):
            errors.append(f"{where}: provenance.rights.license missing/empty")
        status = rights.get("status")
        if status not in RIGHTS_STATUS_VALUES:
            errors.append(f"{where}: invalid rights.status {status!r}")
        perm = rights.get("public_display_permission")
        if not isinstance(perm, bool):
            errors.append(f"{where}: rights.public_display_permission must be boolean")
        elif status == "cleared_public_display" and perm is not True:
            errors.append(f"{where}: cleared_public_display requires public_display_permission true")
        elif status != "cleared_public_display" and perm is not False:
            errors.append(f"{where}: non-cleared rights must have public_display_permission false")
        if not _nonempty(rights.get("evidence")):
            errors.append(f"{where}: rights.evidence missing/empty")
        if rights.get("attribution") is not None and not isinstance(rights.get("attribution"), str):
            errors.append(f"{where}: rights.attribution must be string or null")
    review = prov.get("review")
    if not isinstance(review, dict):
        errors.append(f"{where}: missing provenance.review")
    else:
        status = review.get("status")
        if status not in REVIEW_STATUS_VALUES:
            errors.append(f"{where}: invalid review.status {status!r}")
        rdate = review.get("reviewed_date")
        reviewer = review.get("reviewer")
        if status == "reviewed":
            if not _valid_date(rdate):
                errors.append(f"{where}: reviewed record requires valid reviewed_date")
            if not _nonempty(reviewer):
                errors.append(f"{where}: reviewed record requires reviewer")
        else:
            if rdate is not None:
                errors.append(f"{where}: unreviewed record must not carry reviewed_date")
            if reviewer is not None and not isinstance(reviewer, str):
                errors.append(f"{where}: reviewer must be string or null")
    return


def validate_links(
    where: str,
    links,
    errors: list[str],
    *,
    required: bool = False,
    nonempty: bool = False,
) -> None:
    if links is None:
        if required:
            errors.append(f"{where}: missing links list")
        return
    if not isinstance(links, list):
        errors.append(f"{where}: links must be a list")
        return
    if nonempty and not links:
        errors.append(f"{where}: metadata/link-only record requires at least one link")
    for i, link in enumerate(links):
        if not isinstance(link, dict):
            errors.append(f"{where}: links[{i}] not an object")
            continue
        if not _nonempty(link.get("label")):
            errors.append(f"{where}: links[{i}] missing label")
        if not _nonempty(link.get("url")) or not HTTP_RE.match(link["url"]):
            errors.append(f"{where}: links[{i}] url must be http(s)")


def validate_id_list(where: str, rec: dict, key: str, errors: list[str]) -> None:
    val = rec.get(key)
    if not isinstance(val, list):
        errors.append(f"{where}: {key} must be a list")
        return
    seen = set()
    for item in val:
        if not _nonempty(item):
            errors.append(f"{where}: {key} contains empty/non-string id")
        elif item in seen:
            errors.append(f"{where}: {key} contains duplicate {item!r}")
        else:
            seen.add(item)


def validate_sources_shape(where: str, sources, errors: list[str]) -> None:
    if not isinstance(sources, list) or not sources:
        errors.append(f"{where}: sources must be a non-empty list")
        return
    for i, src in enumerate(sources):
        sw = f"{where}.sources[{i}]"
        if not isinstance(src, dict):
            errors.append(f"{sw}: not an object")
            continue
        kind = src.get("kind")
        if kind not in SOURCE_REF_KINDS:
            errors.append(f"{sw}: invalid kind {kind!r}")
            continue
        if not _nonempty(src.get("locator")):
            errors.append(f"{sw}: missing locator")
        if kind in ("book", "translation"):
            if not _nonempty(src.get("id")):
                errors.append(f"{sw}: {kind} source missing id")
        elif kind == "work":
            if not _nonempty(src.get("work_id")):
                errors.append(f"{sw}: work source missing work_id")
            uid = src.get("unit_id")
            if uid is not None and (not isinstance(uid, str) or not UNIT_ID_RE.match(uid)):
                errors.append(f"{sw}: invalid unit_id {uid!r}")
            for lk in ("lb_start", "lb_end"):
                if src.get(lk) is not None and not (isinstance(src[lk], str) and LB_RE.match(src[lk])):
                    errors.append(f"{sw}: invalid {lk} {src.get(lk)!r}")
            if (src.get("lb_start") is None) != (src.get("lb_end") is None):
                errors.append(f"{sw}: lb_start and lb_end must be paired")


def _load_json(path: Path, errors: list[str], label: str):
    if not path.exists():
        errors.append(f"{label}: missing file {path}")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - report deterministic validation error
        errors.append(f"{label}: unreadable JSON ({exc})")
        return None


def validate_books(
    books_dir: Path = DEFAULT_BOOKS,
    corpus_dir: Path = DEFAULT_CORPUS,
    manifest_path: Path = DEFAULT_MANIFEST,
    curated_dir: Path = DEFAULT_CURATED,
) -> list[str]:
    errors: list[str] = []
    books_dir = Path(books_dir)
    corpus_dir = Path(corpus_dir)
    manifest_path = Path(manifest_path)
    curated_dir = Path(curated_dir)

    # Layer separation: the books layer may never live inside the witness corpus.
    try:
        b_res, c_res = books_dir.resolve(), corpus_dir.resolve()
        if b_res == c_res or c_res in b_res.parents or b_res in c_res.parents:
            errors.append("books layer directory overlaps witness corpus directory")
    except OSError:
        pass

    manifest = _load_json(manifest_path, errors, "manifest")
    if not isinstance(manifest, dict):
        return errors
    included = {e["work_id"] for e in manifest.get("entries", []) if e.get("included")}
    masters_doc = _load_json(curated_dir / "masters.json", errors, "masters")
    master_ids = {m["id"] for m in masters_doc} if isinstance(masters_doc, list) else set()
    if not master_ids:
        errors.append("curated masters.json missing/unusable")

    docs: dict[str, dict] = {}
    expected_names = set(EXPECTED_FILES)
    if not books_dir.is_dir():
        errors.append(f"books directory missing: {books_dir}")
    else:
        for p in sorted(books_dir.glob("*.json")):
            if p.name not in expected_names:
                errors.append(f"books layer has unexpected JSON file {p.name!r}")
        for fname, schema in EXPECTED_FILES.items():
            doc = _load_json(books_dir / fname, errors, fname)
            if doc is None:
                continue
            if not isinstance(doc, dict):
                errors.append(f"{fname}: top-level must be an object")
                continue
            if doc.get("schema") != schema:
                errors.append(f"{fname}: bad schema {doc.get('schema')!r}, expected {schema!r}")
            if not _valid_date(doc.get("verified_date")):
                errors.append(f"{fname}: invalid verified_date {doc.get('verified_date')!r}")
            if not _nonempty(doc.get("note")):
                errors.append(f"{fname}: missing note")
            docs[fname] = doc

    library = docs.get("library.json", {})
    translations_doc = docs.get("translations.json", {})
    articles_doc = docs.get("articles.json", {})
    enrichments_doc = docs.get("enrichments.json", {})

    books = library.get("books")
    related = library.get("related_reading")
    translations = translations_doc.get("translations")
    articles = articles_doc.get("articles")
    enrichments = enrichments_doc.get("enrichments")
    for fname, key, val in (
        ("library.json", "books", books),
        ("library.json", "related_reading", related),
        ("translations.json", "translations", translations),
        ("articles.json", "articles", articles),
        ("enrichments.json", "enrichments", enrichments),
    ):
        if fname in docs and not isinstance(val, list):
            errors.append(f"{fname}: {key} must be a list")
    books = books if isinstance(books, list) else []
    related = related if isinstance(related, list) else []
    translations = translations if isinstance(translations, list) else []
    articles = articles if isinstance(articles, list) else []
    enrichments = enrichments if isinstance(enrichments, list) else []

    # Global id registry (across every record kind) prevents ambiguous anchors/URLs.
    registry: dict[str, tuple[str, dict]] = {}

    def register(kind: str, rec: dict, where: str) -> None:
        rid = rec.get("id")
        if isinstance(rid, str) and rid:
            if rid in registry:
                errors.append(f"{where}: duplicate id {rid!r} (also in {registry[rid][0]})")
            else:
                registry[rid] = (kind, rec)

    work_cache: dict[str, dict | None] = {}

    def load_work(wid: str):
        if wid not in work_cache:
            path = corpus_dir / f"{wid}.json"
            if wid not in included or not path.exists():
                work_cache[wid] = None
            else:
                try:
                    work_cache[wid] = json.loads(path.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001
                    work_cache[wid] = None
        return work_cache[wid]

    def validate_work_ref(where: str, wid, errors_list: list[str]) -> None:
        if not _nonempty(wid) or wid not in included:
            errors_list.append(f"{where}: unknown/non-included work_id {wid!r}")
        elif load_work(wid) is None:
            errors_list.append(f"{where}: corpus work {wid!r} unreadable/missing")

    def validate_unit_locator(where: str, wid: str, uid, lb0, lb1, errors_list: list[str]) -> None:
        validate_work_ref(where, wid, errors_list)
        work = load_work(wid) if _nonempty(wid) else None
        if work is None:
            return
        units = {u["id"]: u for u in work.get("units", [])}
        if not isinstance(uid, str) or uid not in units:
            errors_list.append(f"{where}: unknown unit_id {uid!r} for {wid}")
            return
        u = units[uid]
        if (lb0, lb1) != (u.get("lb_start"), u.get("lb_end")):
            errors_list.append(
                f"{where}: lb range ({lb0!r},{lb1!r}) differs from {wid}/{uid} "
                f"({u.get('lb_start')!r},{u.get('lb_end')!r})"
            )

    # ---- books ----
    for i, rec in enumerate(books):
        where = f"library.json.books[{i}]"
        if not isinstance(rec, dict):
            errors.append(f"{where}: not an object")
            continue
        register("book", rec, where)
        validate_provenance(where, rec, errors)
        if rec.get("kind") not in BOOK_KINDS:
            errors.append(f"{where}: invalid book kind {rec.get('kind')!r}")
        for key in ("title", "edition", "language"):
            if not _nonempty(rec.get(key)):
                errors.append(f"{where}: missing {key}")
        if rec.get("isbn") is not None and not isinstance(rec.get("isbn"), str):
            errors.append(f"{where}: isbn must be string or null")
        creator_count = 0
        for key in ("authors", "translators", "editors"):
            val = rec.get(key)
            if not isinstance(val, list) or any(not _nonempty(x) for x in val):
                errors.append(f"{where}: {key} must be a list of non-empty strings")
            else:
                creator_count += len(val)
        if creator_count == 0:
            errors.append(f"{where}: at least one author/translator/editor required")
        pub = rec.get("publication")
        if not isinstance(pub, dict):
            errors.append(f"{where}: missing publication object")
        else:
            for k in ("publisher", "year", "copyright"):
                if not _nonempty(pub.get(k)):
                    errors.append(f"{where}: publication.{k} missing/empty")
        for key in ("linked_works", "linked_masters", "linked_articles"):
            validate_id_list(where, rec, key, errors)
        for wid in rec.get("linked_works") or []:
            validate_work_ref(f"{where}.linked_works", wid, errors)
        for mid in rec.get("linked_masters") or []:
            if mid not in master_ids:
                errors.append(f"{where}: unknown linked master {mid!r}")
        if rec.get("excerpt") is not None and not isinstance(rec.get("excerpt"), str):
            errors.append(f"{where}: excerpt must be string or null")
        rights = ((rec.get("provenance") or {}).get("rights") or {})
        validate_links(
            where,
            rec.get("links"),
            errors,
            required=True,
            nonempty=rights.get("status") == "metadata_link_only",
        )

    # ---- related reading (always outside-library, link/metadata only) ----
    for i, rec in enumerate(related):
        where = f"library.json.related_reading[{i}]"
        if not isinstance(rec, dict):
            errors.append(f"{where}: not an object")
            continue
        register("related_reading", rec, where)
        validate_provenance(where, rec, errors)
        for key in ("description", "url"):
            if not _nonempty(rec.get(key)):
                errors.append(f"{where}: missing {key}")
        if _nonempty(rec.get("url")) and not HTTP_RE.match(rec["url"]):
            errors.append(f"{where}: url must be http(s)")
        for key in ("linked_works", "linked_masters"):
            validate_id_list(where, rec, key, errors)
        for wid in rec.get("linked_works") or []:
            validate_work_ref(f"{where}.linked_works", wid, errors)
        for mid in rec.get("linked_masters") or []:
            if mid not in master_ids:
                errors.append(f"{where}: unknown linked master {mid!r}")

    # ---- translations ----
    for i, rec in enumerate(translations):
        where = f"translations.json.translations[{i}]"
        if not isinstance(rec, dict):
            errors.append(f"{where}: not an object")
            continue
        register("translation", rec, where)
        validate_provenance(where, rec, errors)
        for key in ("title", "language", "translator", "source_edition"):
            if not _nonempty(rec.get(key)):
                errors.append(f"{where}: missing {key}")
        if rec.get("method") not in METHOD_VALUES:
            errors.append(f"{where}: invalid method {rec.get('method')!r}")
        wid = rec.get("work_id")
        validate_work_ref(where, wid, errors)
        alignment = rec.get("alignment")
        if alignment not in ALIGNMENT_VALUES:
            errors.append(f"{where}: invalid alignment {alignment!r}")
        fallback = rec.get("whole_work_fallback")
        if not isinstance(fallback, bool):
            errors.append(f"{where}: whole_work_fallback must be boolean")
        segments = rec.get("segments")
        if not isinstance(segments, list):
            errors.append(f"{where}: segments must be a list")
            segments = []
        whole_text = rec.get("whole_work_text")
        if alignment == "passage":
            if fallback is not False:
                errors.append(f"{where}: passage alignment requires whole_work_fallback false")
            if not segments:
                errors.append(f"{where}: passage alignment requires at least one segment")
            if whole_text is not None:
                errors.append(f"{where}: passage alignment must not carry whole_work_text")
        elif alignment == "whole_work":
            if fallback is not True:
                errors.append(f"{where}: whole_work alignment requires whole_work_fallback true")
            if segments:
                errors.append(f"{where}: whole_work fallback must not carry passage segments")
            if not _nonempty(whole_text):
                errors.append(f"{where}: whole_work fallback requires whole_work_text")
        for j, seg in enumerate(segments):
            sw = f"{where}.segments[{j}]"
            if not isinstance(seg, dict):
                errors.append(f"{sw}: not an object")
                continue
            if not _nonempty(seg.get("text")):
                errors.append(f"{sw}: missing translation text")
            validate_unit_locator(sw, wid, seg.get("unit_id"), seg.get("lb_start"), seg.get("lb_end"), errors)
        if "book_ids" in rec:
            validate_id_list(where, rec, "book_ids", errors)
        validate_links(where, rec.get("links"), errors)

    # ---- articles ----
    for i, rec in enumerate(articles):
        where = f"articles.json.articles[{i}]"
        if not isinstance(rec, dict):
            errors.append(f"{where}: not an object")
            continue
        register("article", rec, where)
        validate_provenance(where, rec, errors)
        if rec.get("kind") not in ARTICLE_KINDS:
            errors.append(f"{where}: invalid article kind {rec.get('kind')!r}")
        for key in ("title", "summary", "body"):
            if not _nonempty(rec.get(key)):
                errors.append(f"{where}: missing {key}")
        validate_sources_shape(where, rec.get("sources"), errors)
        for key in ("linked_works", "linked_masters", "linked_articles"):
            validate_id_list(where, rec, key, errors)
        for wid in rec.get("linked_works") or []:
            validate_work_ref(f"{where}.linked_works", wid, errors)
        for mid in rec.get("linked_masters") or []:
            if mid not in master_ids:
                errors.append(f"{where}: unknown linked master {mid!r}")
        validate_links(where, rec.get("links"), errors, required=True)

    # ---- Chan Masters enrichments ----
    for i, rec in enumerate(enrichments):
        where = f"enrichments.json.enrichments[{i}]"
        if not isinstance(rec, dict):
            errors.append(f"{where}: not an object")
            continue
        register("enrichment", rec, where)
        validate_provenance(where, rec, errors)
        if rec.get("master_id") not in master_ids:
            errors.append(f"{where}: unknown master_id {rec.get('master_id')!r}")
        if rec.get("kind") not in ENRICHMENT_KINDS:
            errors.append(f"{where}: invalid enrichment kind {rec.get('kind')!r}")
        for key in ("title", "text"):
            if not _nonempty(rec.get(key)):
                errors.append(f"{where}: missing {key}")
        validate_sources_shape(where, rec.get("sources"), errors)
        validate_links(where, rec.get("links"), errors, required=True)

    # ---- cross references + fail-closed public visibility links ----
    def check_link_target(where: str, owner: dict, kind: str, rid: str, errors_list: list[str]) -> None:
        if rid not in registry:
            errors_list.append(f"{where}: unknown {kind} reference {rid!r}")
            return
        target_kind, target = registry[rid]
        if target_kind != kind:
            errors_list.append(f"{where}: {rid!r} is a {target_kind}, not a {kind}")
            return
        if is_public_visible(owner) and not is_public_visible(target):
            errors_list.append(
                f"{where}: public record links to non-public {kind} {rid!r} "
                f"(visibility {target.get('visibility')!r})"
            )

    def check_sources(where: str, rec: dict) -> None:
        for i, src in enumerate(rec.get("sources") or []):
            sw = f"{where}.sources[{i}]"
            if not isinstance(src, dict):
                continue
            kind = src.get("kind")
            if kind in ("book", "translation"):
                rid = src.get("id")
                if isinstance(rid, str):
                    check_link_target(sw, rec, kind, rid, errors)
            elif kind == "work":
                wid = src.get("work_id")
                validate_work_ref(sw, wid, errors)
                uid = src.get("unit_id")
                if uid is not None:
                    validate_unit_locator(sw, wid, uid, src.get("lb_start"), src.get("lb_end"), errors)
                elif src.get("lb_start") is not None or src.get("lb_end") is not None:
                    errors.append(f"{sw}: lb range requires unit_id")

    for i, rec in enumerate(books):
        where = f"library.json.books[{i}]"
        if not isinstance(rec, dict):
            continue
        for aid in rec.get("linked_articles") or []:
            if isinstance(aid, str):
                check_link_target(f"{where}.linked_articles", rec, "article", aid, errors)
    for i, rec in enumerate(translations):
        where = f"translations.json.translations[{i}]"
        if not isinstance(rec, dict):
            continue
        for bid in rec.get("book_ids") or []:
            if isinstance(bid, str):
                check_link_target(f"{where}.book_ids", rec, "book", bid, errors)
    for i, rec in enumerate(articles):
        where = f"articles.json.articles[{i}]"
        if not isinstance(rec, dict):
            continue
        check_sources(where, rec)
        for aid in rec.get("linked_articles") or []:
            if isinstance(aid, str):
                check_link_target(f"{where}.linked_articles", rec, "article", aid, errors)
    for i, rec in enumerate(enrichments):
        where = f"enrichments.json.enrichments[{i}]"
        if not isinstance(rec, dict):
            continue
        check_sources(where, rec)

    # ---- no book-layer ids/names mixed into the witness corpus ----
    if corpus_dir.is_dir():
        for fname in EXPECTED_FILES:
            if (corpus_dir / fname).exists():
                errors.append(f"book layer file {fname!r} found inside witness corpus directory")
        for rid in registry:
            if (corpus_dir / f"{rid}.json").exists():
                errors.append(f"book-layer id {rid!r} collides with a witness corpus file")
    return errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--books", type=Path, default=DEFAULT_BOOKS)
    ap.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--curated", type=Path, default=DEFAULT_CURATED)
    args = ap.parse_args(argv)
    errors = validate_books(args.books, args.corpus, args.manifest, args.curated)
    if errors:
        print("BOOK LAYER VALIDATION FAILED", file=sys.stderr)
        for x in errors[:80]:
            print(" -", x, file=sys.stderr)
        print(f"({len(errors)} total errors)", file=sys.stderr)
        return 1
    docs = {
        fname: json.loads((args.books / fname).read_text(encoding="utf-8"))
        for fname in EXPECTED_FILES
    }
    counts = {
        "books": len(docs["library.json"].get("books") or []),
        "related_reading": len(docs["library.json"].get("related_reading") or []),
        "translations": len(docs["translations.json"].get("translations") or []),
        "articles": len(docs["articles.json"].get("articles") or []),
        "enrichments": len(docs["enrichments.json"].get("enrichments") or []),
    }
    print(
        "OK book layer: "
        + " | ".join(f"{k}={v}" for k, v in counts.items())
        + " | separation, provenance, rights, review and visibility checked"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
