#!/usr/bin/env python3
"""Deterministically build/check the fail-closed OneDrive book intake source register.

Transforms a saved read-only rclone listing/hash JSON snapshot
(data/books/intake-listing.json) into the committed source register
(data/books/intake.json). No network, remote, credentials or file contents are
used: the listing holds only relative paths, sizes, modification times, provider
item IDs and provider quickxor hashes captured separately outside the gate.

The register is metadata/provenance only. It records no book text, no scans and
no guessed bibliographic facts: every item defaults to visibility geo, rights
not_cleared, public_display_permission false, review draft and title null.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import validate_books as vb  # noqa: E402

DEFAULT_LISTING = ROOT / "data" / "books" / "intake-listing.json"
DEFAULT_OUT = ROOT / "data" / "books" / "intake.json"

INTAKE_NOTE = (
    "Fail-closed geo-only source register of the owner OneDrive books intake (issue #141). "
    "Metadata/provenance only: no book text, scans or copyrighted content in Git. Every item "
    "defaults to visibility geo, rights.status not_cleared, public_display_permission false, "
    "review.status draft and title null (bibliographic metadata not extracted)."
)
CAPTURE_METHOD = (
    "rclone lsjson onedrive:books-folder-2026-12 --recursive --hash --no-mimetype "
    "(read-only metadata listing; no files downloaded or opened)"
)
HASH_NOTE = (
    "Records the OneDrive provider quickxor hash, OneDrive item ID and modification time "
    "from the rclone listing. SHA-256 was not computed for this inventory-only milestone; "
    "no file contents were downloaded or hashed locally."
)
RIGHTS_LICENSE = "Unknown (rights not assessed; owner classification pending)"
RIGHTS_EVIDENCE = "Inventory metadata only; no rights classification or license evidence recorded yet."
TRANSFORMATION_NOTES = (
    "None; inventory metadata only (filename, size, modification time, OneDrive item ID and "
    "quickxor hash from the read-only rclone listing). No file content opened, extracted or committed."
)


def normalize_listing(raw, *, captured_date: str | None = None, note: str | None = None) -> dict:
    """Return a listing wrapper document from either a wrapper or raw lsjson array."""
    if isinstance(raw, list):
        if not captured_date:
            raise ValueError("--captured-date is required for a raw rclone lsjson array")
        return {
            "schema": vb.SCHEMA_INTAKE_LISTING,
            "captured_date": captured_date,
            "note": note or (
                f"Read-only rclone lsjson metadata snapshot for onedrive:books-folder-2026-12 captured {captured_date} UTC. "
                "Metadata only (relative paths, sizes, modification times, OneDrive item IDs and quickxor hashes); "
                "no file contents, credentials or host paths. Entries sorted by Path for determinism."
            ),
            "remote": "onedrive",
            "folder": "books-folder-2026-12",
            "reference": vb.INTAKE_SOURCE_REF,
            "capture_method": CAPTURE_METHOD,
            "entries": sorted(raw, key=lambda e: (str(e.get("Path", "")), bool(e.get("IsDir")))),
        }
    if isinstance(raw, dict):
        if captured_date and raw.get("captured_date") != captured_date:
            raise ValueError("--captured-date differs from listing captured_date")
        return raw
    raise ValueError("listing must be a JSON array or wrapper object")


def parse_raw_lsjson(text: str):
    """Parse raw rclone lsjson output, tolerating leading non-JSON warning lines."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        starts = [i for i in (text.find("["), text.find("{")) if i != -1]
        if not starts:
            raise
        return json.loads(text[min(starts):])


def build_document(listing_doc: dict) -> dict:
    """Deterministically derive the source register from a validated listing wrapper."""
    errors = vb.validate_intake_listing(listing_doc)
    if errors:
        raise ValueError("invalid intake listing: " + "; ".join(errors[:10]))
    entries = listing_doc["entries"]
    files = sorted((e for e in entries if e["IsDir"] is False), key=lambda e: e["Path"])
    dirs = [e for e in entries if e["IsDir"] is True]
    items = []
    for entry in files:
        rel_path = entry["Path"]
        file_name = entry["Name"]
        qx = entry["Hashes"]["quickxor"]
        items.append(
            {
                "id": vb.intake_item_id(rel_path),
                "file_name": file_name,
                "relative_path": rel_path,
                "extension": vb.derive_extension(file_name),
                "size_bytes": entry["Size"],
                "modified_utc": entry["ModTime"],
                "title": None,
                "metadata_status": "not_extracted",
                "visibility": "geo",
                "provenance": {
                    "source": f"{vb.INTAKE_SOURCE_REF}/{rel_path}",
                    "source_type": "onedrive",
                    "capture_date": listing_doc["captured_date"],
                    "sha256": None,
                    "revision": f"onedrive-id={entry['ID']};quickxor={qx}",
                    "rights": {
                        "license": RIGHTS_LICENSE,
                        "status": "not_cleared",
                        "public_display_permission": False,
                        "evidence": RIGHTS_EVIDENCE,
                        "attribution": None,
                    },
                    "transformation_notes": TRANSFORMATION_NOTES,
                    "review": {
                        "status": "draft",
                        "reviewed_date": None,
                        "reviewer": None,
                    },
                },
            }
        )
    return {
        "schema": vb.SCHEMA_INTAKE,
        "captured_date": listing_doc["captured_date"],
        "note": INTAKE_NOTE,
        "source": {
            "remote": "onedrive",
            "folder": "books-folder-2026-12",
            "reference": vb.INTAKE_SOURCE_REF,
            "capture_method": listing_doc.get("capture_method") or CAPTURE_METHOD,
            "hash_note": HASH_NOTE,
        },
        "counts": {
            "files": len(items),
            "directories": len(dirs),
            "total_bytes": sum(item["size_bytes"] for item in items),
        },
        "items": items,
    }


def serialize(doc: dict) -> str:
    return json.dumps(doc, ensure_ascii=False, indent=1) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--listing", type=Path, default=DEFAULT_LISTING,
                    help="wrapped chanwiki.books_intake_listing.v1 snapshot (default: data/books/intake-listing.json)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--captured-date", default=None)
    ap.add_argument("--wrap-raw", type=Path, default=None, metavar="RAW_LSJSON",
                    help="write a wrapped listing snapshot to --listing from raw rclone lsjson output (requires --captured-date)")
    ap.add_argument("--check", action="store_true", help="verify --out exactly matches a deterministic rebuild")
    args = ap.parse_args(argv)
    if args.wrap_raw is not None:
        if args.check:
            print("error: --wrap-raw cannot be combined with --check", file=sys.stderr)
            return 1
        try:
            raw = parse_raw_lsjson(args.wrap_raw.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("--wrap-raw expects raw rclone lsjson JSON array output")
            wrapped = normalize_listing(raw, captured_date=args.captured_date)
        except Exception as exc:  # noqa: BLE001 - deterministic CLI error
            print(f"error: cannot wrap raw listing {args.wrap_raw}: {exc}", file=sys.stderr)
            return 1
        errors = vb.validate_intake_listing(wrapped)
        if errors:
            print("INTAKE LISTING VALIDATION FAILED", file=sys.stderr)
            for err in errors[:40]:
                print(" -", err, file=sys.stderr)
            return 1
        args.listing.parent.mkdir(parents=True, exist_ok=True)
        args.listing.write_text(json.dumps(wrapped, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"wrote wrapped listing {args.listing}: entries={len(wrapped['entries'])} captured_date={wrapped['captured_date']}")
        return 0
    try:
        raw = json.loads(args.listing.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - deterministic CLI error
        print(f"error: cannot read listing {args.listing}: {exc}", file=sys.stderr)
        return 1
    try:
        listing_doc = normalize_listing(raw, captured_date=args.captured_date)
        doc = build_document(listing_doc)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    errors = vb.validate_intake_register(doc) + vb.validate_intake_consistency(listing_doc, doc)
    if errors:
        print("INTAKE REGISTER VALIDATION FAILED", file=sys.stderr)
        for err in errors[:40]:
            print(" -", err, file=sys.stderr)
        return 1
    text = serialize(doc)
    counts = doc["counts"]
    summary = f"files={counts['files']} directories={counts['directories']} total_bytes={counts['total_bytes']} captured_date={doc['captured_date']}"
    if args.check:
        if not args.out.exists():
            print(f"error: {args.out} missing for --check", file=sys.stderr)
            return 1
        if args.out.read_text(encoding="utf-8") != text:
            print(f"error: {args.out} differs from deterministic intake rebuild from {args.listing}", file=sys.stderr)
            return 1
        print(f"OK book intake check: {summary}")
        return 0
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}: {summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
