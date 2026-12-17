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
import hashlib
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
SCHEMA_INTAKE = "chanwiki.books_intake.v1"
SCHEMA_INTAKE_LISTING = "chanwiki.books_intake_listing.v1"
EXPECTED_FILES = {
    "library.json": SCHEMA_LIBRARY,
    "translations.json": SCHEMA_TRANSLATIONS,
    "articles.json": SCHEMA_ARTICLES,
    "enrichments.json": SCHEMA_ENRICHMENTS,
}
INTAKE_FILES = {
    "intake.json": SCHEMA_INTAKE,
    "intake-listing.json": SCHEMA_INTAKE_LISTING,
}

ID_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HTTP_RE = re.compile(r"^https?://")
UNIT_ID_RE = re.compile(r"^u\d{6}$")
LB_RE = re.compile(r"^\d{4}[a-z]\d{2}$")
INTAKE_SOURCE_REF = "onedrive:books-folder-2026-12"
INTAKE_ID_RE = re.compile(r"^onedrive_[0-9a-f]{16}$")
INTAKE_REVISION_RE = re.compile(r"^onedrive-id=[^;]+;quickxor=[0-9a-f]{40}$")
QUICKXOR_RE = re.compile(r"^[0-9a-f]{40}$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
EXTENSION_RE = re.compile(r"^[a-z0-9]{1,10}$")
INTAKE_ITEM_KEYS = {
    "id",
    "file_name",
    "relative_path",
    "extension",
    "size_bytes",
    "modified_utc",
    "title",
    "metadata_status",
    "visibility",
    "provenance",
}
FORBIDDEN_TEXT = (
    "rclone.conf",
    "/config/rclone",
    ".config/rclone",
    "/home/",
    "/root/",
    "/srv/",
    "/etc/",
    "client_secret",
    "refresh_token",
    "access_token",
    "bearer ",
    "begin private key",
    "github_pat_",
)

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


def _valid_nonfuture_date(value) -> bool:
    if not _valid_date(value):
        return False
    return _dt.date.fromisoformat(value) <= _dt.datetime.now(_dt.timezone.utc).date()


def _valid_timestamp(value) -> bool:
    if not isinstance(value, str) or not TIMESTAMP_RE.match(value):
        return False
    try:
        _dt.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def intake_item_id(relative_path: str) -> str:
    """Deterministic id derived from the OneDrive relative path."""
    digest = hashlib.sha256(relative_path.encode("utf-8")).hexdigest()[:16]
    return f"onedrive_{digest}"


def derive_extension(file_name: str):
    """Return the lower-case extension without the dot, or None when absent."""
    if "." not in file_name or file_name.startswith("."):
        return None
    ext = file_name.rsplit(".", 1)[1].lower()
    return ext or None


def _scan_forbidden_text(where: str, value, errors: list[str]) -> None:
    """Reject host paths and secret-looking markers from the intake register/listing."""
    if isinstance(value, str):
        low = value.lower()
        for needle in FORBIDDEN_TEXT:
            if needle in low:
                errors.append(f"{where}: forbidden host path/secret-like text {needle!r}")
                return
    elif isinstance(value, dict):
        for k, v in value.items():
            _scan_forbidden_text(f"{where}.{k}", v, errors)
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _scan_forbidden_text(f"{where}[{i}]", v, errors)


def validate_provenance(where: str, rec: dict, errors: list[str], *, require_title: bool = True) -> None:
    """Validate the required source-register fields and fail-closed rights/review rules."""
    rec_id = rec.get("id")
    title = rec.get("title")
    if not _nonempty(rec_id) or not ID_RE.match(rec_id):
        errors.append(f"{where}: missing/invalid id {rec_id!r}")
    if require_title and not _nonempty(title):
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


def validate_intake_listing(doc) -> list[str]:
    """Validate the saved read-only rclone listing snapshot (no network, no secrets)."""
    errors: list[str] = []
    if not isinstance(doc, dict):
        return ["intake-listing.json: top-level must be an object"]
    if doc.get("schema") != SCHEMA_INTAKE_LISTING:
        errors.append(f"intake-listing.json: bad schema {doc.get('schema')!r}, expected {SCHEMA_INTAKE_LISTING!r}")
    if not _valid_nonfuture_date(doc.get("captured_date")):
        errors.append(f"intake-listing.json: invalid/future captured_date {doc.get('captured_date')!r}")
    if not _nonempty(doc.get("note")):
        errors.append("intake-listing.json: missing note")
    for key, expected in (
        ("remote", "onedrive"),
        ("folder", "books-folder-2026-12"),
        ("reference", INTAKE_SOURCE_REF),
    ):
        if doc.get(key) != expected:
            errors.append(f"intake-listing.json: {key} must be {expected!r}")
    if not _nonempty(doc.get("capture_method")):
        errors.append("intake-listing.json: missing capture_method")
    for key in ("note", "capture_method"):
        _scan_forbidden_text(f"intake-listing.json.{key}", doc.get(key), errors)
    entries = doc.get("entries")
    if not isinstance(entries, list) or not entries:
        errors.append("intake-listing.json: entries must be a non-empty list")
        return errors
    seen_paths: set[str] = set()
    for i, entry in enumerate(entries):
        where = f"intake-listing.json.entries[{i}]"
        if not isinstance(entry, dict):
            errors.append(f"{where}: not an object")
            continue
        _scan_forbidden_text(where, entry, errors)
        allowed = {"Path", "Name", "Size", "ModTime", "IsDir", "ID", "Hashes"}
        extra = set(entry) - allowed
        if extra:
            errors.append(f"{where}: unexpected keys {sorted(extra)}")
        for key in ("Path", "Name", "Size", "ModTime", "IsDir", "ID"):
            if key not in entry:
                errors.append(f"{where}: missing {key}")
        path = entry.get("Path")
        name = entry.get("Name")
        size = entry.get("Size")
        mod = entry.get("ModTime")
        is_dir = entry.get("IsDir")
        item_id = entry.get("ID")
        if not _nonempty(path):
            errors.append(f"{where}: missing/invalid Path")
        else:
            if path.startswith("/") or "\\" in path or path.endswith("/"):
                errors.append(f"{where}: invalid relative Path {path!r}")
            if any(seg in ("", ".", "..") for seg in path.split("/")):
                errors.append(f"{where}: invalid relative Path {path!r}")
            if any(ord(c) < 32 for c in path):
                errors.append(f"{where}: control character in Path")
            if path in seen_paths:
                errors.append(f"{where}: duplicate Path {path!r}")
            seen_paths.add(path)
            if _nonempty(name) and name != path.split("/")[-1]:
                errors.append(f"{where}: Name does not match Path basename")
        if not _nonempty(name) or "/" in name or "\\" in name:
            errors.append(f"{where}: missing/invalid Name")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            errors.append(f"{where}: Size must be a non-negative integer")
        if not _valid_timestamp(mod):
            errors.append(f"{where}: invalid ModTime {mod!r}")
        if not isinstance(is_dir, bool):
            errors.append(f"{where}: IsDir must be boolean")
        if not _nonempty(item_id):
            errors.append(f"{where}: missing/invalid ID")
        hashes = entry.get("Hashes")
        if is_dir is False:
            if not isinstance(hashes, dict) or not isinstance(hashes.get("quickxor"), str) or not QUICKXOR_RE.match(hashes["quickxor"]):
                errors.append(f"{where}: file entry missing valid Hashes.quickxor")
        elif hashes is not None and not isinstance(hashes, dict):
            errors.append(f"{where}: Hashes must be an object")
    return errors


def validate_intake_register(doc) -> list[str]:
    """Validate the committed fail-closed OneDrive intake source register."""
    errors: list[str] = []
    if not isinstance(doc, dict):
        return ["intake.json: top-level must be an object"]
    if doc.get("schema") != SCHEMA_INTAKE:
        errors.append(f"intake.json: bad schema {doc.get('schema')!r}, expected {SCHEMA_INTAKE!r}")
    captured = doc.get("captured_date")
    if not _valid_nonfuture_date(captured):
        errors.append(f"intake.json: invalid/future captured_date {captured!r}")
    if not _nonempty(doc.get("note")):
        errors.append("intake.json: missing note")
    _scan_forbidden_text("intake.json.note", doc.get("note"), errors)
    source = doc.get("source")
    if not isinstance(source, dict):
        errors.append("intake.json: missing source object")
    else:
        for key, expected in (
            ("remote", "onedrive"),
            ("folder", "books-folder-2026-12"),
            ("reference", INTAKE_SOURCE_REF),
        ):
            if source.get(key) != expected:
                errors.append(f"intake.json.source: {key} must be {expected!r}")
        for key in ("capture_method", "hash_note"):
            if not _nonempty(source.get(key)):
                errors.append(f"intake.json.source: missing {key}")
        _scan_forbidden_text("intake.json.source", source, errors)
    items = doc.get("items")
    if not isinstance(items, list) or not items:
        errors.append("intake.json: items must be a non-empty list")
        return errors
    counts = doc.get("counts")
    if not isinstance(counts, dict):
        errors.append("intake.json: missing counts object")
    else:
        for key in ("files", "directories", "total_bytes"):
            if not isinstance(counts.get(key), int) or isinstance(counts.get(key), bool) or counts[key] < 0:
                errors.append(f"intake.json.counts: {key} must be a non-negative integer")
        if counts.get("files") != len(items):
            errors.append(f"intake.json.counts.files {counts.get('files')!r} != items count {len(items)}")

    seen_ids: set[str] = set()
    seen_paths: set[str] = set()
    total_bytes = 0
    for i, item in enumerate(items):
        where = f"intake.json.items[{i}]"
        if not isinstance(item, dict):
            errors.append(f"{where}: not an object")
            continue
        _scan_forbidden_text(where, item, errors)
        keys = set(item)
        missing = INTAKE_ITEM_KEYS - keys
        extra = keys - INTAKE_ITEM_KEYS
        if missing:
            errors.append(f"{where}: missing keys {sorted(missing)}")
        if extra:
            errors.append(f"{where}: unexpected keys {sorted(extra)}")
        validate_provenance(where, item, errors, require_title=False)
        item_id = item.get("id")
        if not isinstance(item_id, str) or not INTAKE_ID_RE.match(item_id):
            errors.append(f"{where}: invalid intake id {item_id!r}")
        file_name = item.get("file_name")
        rel_path = item.get("relative_path")
        if not _nonempty(file_name) or "/" in file_name or "\\" in file_name or any(ord(c) < 32 for c in file_name):
            errors.append(f"{where}: invalid file_name {file_name!r}")
        if not _nonempty(rel_path) or rel_path.startswith("/") or "\\" in rel_path or rel_path.endswith("/"):
            errors.append(f"{where}: invalid relative_path {rel_path!r}")
        else:
            segs = rel_path.split("/")
            if any(seg in ("", ".", "..") for seg in segs) or any(ord(c) < 32 for c in rel_path):
                errors.append(f"{where}: invalid relative_path {rel_path!r}")
            if _nonempty(file_name) and segs[-1] != file_name:
                errors.append(f"{where}: file_name does not match relative_path basename")
            if rel_path in seen_paths:
                errors.append(f"{where}: duplicate relative_path {rel_path!r}")
            seen_paths.add(rel_path)
            if isinstance(item_id, str) and item_id != intake_item_id(rel_path):
                errors.append(f"{where}: id does not match deterministic path id for {rel_path!r}")
        if isinstance(item_id, str):
            if item_id in seen_ids:
                errors.append(f"{where}: duplicate intake id {item_id!r}")
            seen_ids.add(item_id)
        ext = item.get("extension")
        expected_ext = derive_extension(file_name) if _nonempty(file_name) else None
        if ext is not None and (not isinstance(ext, str) or not EXTENSION_RE.match(ext)):
            errors.append(f"{where}: invalid extension {ext!r}")
        if ext != expected_ext:
            errors.append(f"{where}: extension {ext!r} differs from file_name extension {expected_ext!r}")
        size = item.get("size_bytes")
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            errors.append(f"{where}: size_bytes must be a non-negative integer")
        else:
            total_bytes += size
        if not _valid_timestamp(item.get("modified_utc")):
            errors.append(f"{where}: invalid modified_utc {item.get('modified_utc')!r}")
        if item.get("title") is not None:
            errors.append(f"{where}: intake title must be null (bibliographic metadata not extracted)")
        if item.get("metadata_status") != "not_extracted":
            errors.append(f"{where}: metadata_status must be 'not_extracted'")
        if item.get("visibility") not in ("geo", "owner"):
            errors.append(f"{where}: intake item must stay geo/owner-restricted, got {item.get('visibility')!r}")
        prov = item.get("provenance")
        if isinstance(prov, dict):
            if prov.get("source_type") != "onedrive":
                errors.append(f"{where}: intake source_type must be 'onedrive'")
            if _nonempty(rel_path) and prov.get("source") != f"{INTAKE_SOURCE_REF}/{rel_path}":
                errors.append(f"{where}: provenance.source must match relative_path under {INTAKE_SOURCE_REF}")
            if prov.get("capture_date") != captured:
                errors.append(f"{where}: provenance.capture_date must match register captured_date")
            rev = prov.get("revision")
            if not isinstance(rev, str) or not INTAKE_REVISION_RE.match(rev):
                errors.append(f"{where}: provenance.revision must record OneDrive item id and quickxor hash (onedrive-id=<ID>;quickxor=<40hex>)")
            rights = prov.get("rights")
            if isinstance(rights, dict):
                if rights.get("status") != "not_cleared":
                    errors.append(f"{where}: intake item must have rights.status not_cleared (fail-closed)")
                if rights.get("public_display_permission") is not False:
                    errors.append(f"{where}: intake item must have public_display_permission false")
            review = prov.get("review")
            if isinstance(review, dict):
                if review.get("status") != "draft":
                    errors.append(f"{where}: intake item must remain review.status draft")
                if review.get("reviewed_date") is not None or review.get("reviewer") is not None:
                    errors.append(f"{where}: intake draft review must not carry reviewed_date/reviewer")
    if isinstance(counts, dict) and isinstance(counts.get("total_bytes"), int) and counts["total_bytes"] != total_bytes:
        errors.append(f"intake.json.counts.total_bytes {counts['total_bytes']!r} != item size sum {total_bytes}")
    return errors


def validate_intake_consistency(listing_doc, intake_doc) -> list[str]:
    """Ensure the committed register is exactly derived from the saved listing snapshot."""
    errors: list[str] = []
    if not isinstance(listing_doc, dict) or not isinstance(intake_doc, dict):
        return ["intake consistency: listing/register not objects"]
    if listing_doc.get("captured_date") != intake_doc.get("captured_date"):
        errors.append("intake consistency: listing and register captured_date differ")
    entries = listing_doc.get("entries")
    items = intake_doc.get("items")
    if not isinstance(entries, list) or not isinstance(items, list):
        return errors
    listing_files = {e.get("Path"): e for e in entries if isinstance(e, dict) and e.get("IsDir") is False}
    listing_dirs = [e for e in entries if isinstance(e, dict) and e.get("IsDir") is True]
    register_files = {it.get("relative_path"): it for it in items if isinstance(it, dict)}
    counts = intake_doc.get("counts") or {}
    if isinstance(counts, dict):
        if counts.get("files") != len(listing_files):
            errors.append(f"intake consistency: counts.files {counts.get('files')!r} != listing file count {len(listing_files)}")
        if counts.get("directories") != len(listing_dirs):
            errors.append(f"intake consistency: counts.directories {counts.get('directories')!r} != listing directory count {len(listing_dirs)}")
        expected_bytes = sum(e.get("Size", 0) for e in listing_files.values() if isinstance(e.get("Size"), int))
        if counts.get("total_bytes") != expected_bytes:
            errors.append(f"intake consistency: counts.total_bytes {counts.get('total_bytes')!r} != listing total {expected_bytes}")
    missing = sorted(set(listing_files) - set(register_files))
    extra = sorted(set(register_files) - set(listing_files))
    for path in missing:
        errors.append(f"intake consistency: listing file missing from register: {path!r}")
    for path in extra:
        errors.append(f"intake consistency: register item not in listing: {path!r}")
    for path in sorted(set(listing_files) & set(register_files)):
        entry = listing_files[path]
        item = register_files[path]
        if item.get("size_bytes") != entry.get("Size"):
            errors.append(f"intake consistency: size mismatch for {path!r}")
        if item.get("modified_utc") != entry.get("ModTime"):
            errors.append(f"intake consistency: modified_utc mismatch for {path!r}")
        expected_rev = f"onedrive-id={entry.get('ID')};quickxor={(entry.get('Hashes') or {}).get('quickxor')}"
        if ((item.get("provenance") or {}).get("revision")) != expected_rev:
            errors.append(f"intake consistency: revision mismatch for {path!r}")
    return errors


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
    intake_required: bool = True,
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
    expected_names = set(EXPECTED_FILES) | set(INTAKE_FILES)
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

    intake_docs: dict[str, dict] = {}
    for fname in INTAKE_FILES:
        path = books_dir / fname
        if not path.exists():
            if intake_required:
                errors.append(f"{fname}: missing file {path}")
            continue
        doc = _load_json(path, errors, fname)
        if doc is None:
            continue
        if not isinstance(doc, dict):
            errors.append(f"{fname}: top-level must be an object")
            continue
        intake_docs[fname] = doc
        if fname == "intake.json":
            errors.extend(validate_intake_register(doc))
        else:
            errors.extend(validate_intake_listing(doc))
    if "intake.json" in intake_docs and "intake-listing.json" in intake_docs:
        errors.extend(validate_intake_consistency(intake_docs["intake-listing.json"], intake_docs["intake.json"]))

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

    # ---- intake ids stay unique across the layer and out of the witness corpus ----
    intake_ids: list[str] = []
    for item in (intake_docs.get("intake.json") or {}).get("items") or []:
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            intake_ids.append(item["id"])
            if item["id"] in registry:
                errors.append(f"intake.json: id {item['id']!r} duplicates a layer record id")
    # ---- no book-layer ids/names mixed into the witness corpus ----
    if corpus_dir.is_dir():
        for fname in set(EXPECTED_FILES) | set(INTAKE_FILES):
            if (corpus_dir / fname).exists():
                errors.append(f"book layer file {fname!r} found inside witness corpus directory")
        for rid in list(registry) + intake_ids:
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
    intake_path = args.books / "intake.json"
    if intake_path.exists():
        intake = json.loads(intake_path.read_text(encoding="utf-8"))
        counts["intake_items"] = len(intake.get("items") or [])
    print(
        "OK book layer: "
        + " | ".join(f"{k}={v}" for k, v in counts.items())
        + " | separation, provenance, rights, review, visibility and intake checked"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
