#!/usr/bin/env python3
"""Offline tests for the book/translation/article/enrichment layer validator and site surfaces.

Uses deterministic synthetic fixtures only (no real books, no network). Public data under
data/books is intentionally empty; fixtures are written to temporary directories and marked
fixture_ / [FIXTURE] so they cannot be mistaken for curated content.
"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_book_intake as bi  # noqa: E402
import build_site as bs  # noqa: E402
import validate_books as vb  # noqa: E402

REVIEW_DATE = "2026-12-16"
WB, LB0, LB1 = "t48n2005", "0292a27", "0292b02"


def prov(*, rights_status="cleared_public_display", permission=None, review_status="reviewed",
         reviewer="Fixture Reviewer (synthetic)"):
    if permission is None:
        permission = rights_status == "cleared_public_display"
    return {
        "source": "fixture://synthetic/offline-test-only",
        "source_type": "fixture",
        "capture_date": REVIEW_DATE,
        "sha256": "a" * 64,
        "revision": "fixture-rev-1",
        "rights": {
            "license": "Synthetic fixture placeholder (test-only)",
            "status": rights_status,
            "public_display_permission": permission,
            "evidence": "Synthetic fixture evidence; no real rights claim.",
            "attribution": "Fixture attribution (synthetic)" if rights_status == "cleared_public_display" else None,
        },
        "transformation_notes": "Synthetic deterministic fixture; no real book text or OCR.",
        "review": {
            "status": review_status,
            "reviewed_date": REVIEW_DATE if review_status == "reviewed" else None,
            "reviewer": reviewer if review_status == "reviewed" else None,
        },
    }


def link(label="Fixture link", url="https://example.invalid/fixture/link"):
    return {"label": label, "url": url}


def make_fixture_docs() -> dict[str, dict]:
    books = [
        {
            "id": "fixture_book_cleared",
            "kind": "book",
            "title": "[FIXTURE] Synthetic Cleared Reference",
            "authors": ["Fixture Author (synthetic)"],
            "translators": [],
            "editors": [],
            "edition": "Synthetic ed. 1",
            "isbn": None,
            "language": "en",
            "publication": {
                "publisher": "Fixture Press (synthetic)",
                "year": "2026",
                "copyright": "Synthetic fixture placeholder; not a real publication.",
                "notes": "Test-only fixture metadata.",
            },
            "links": [link("Fixture catalogue record", "https://example.invalid/fixture/cleared")],
            "linked_works": [WB],
            "linked_masters": ["bodhidharma"],
            "linked_articles": ["fixture_article_cleared"],
            "excerpt": "CLEARED_BOOK_EXCERPT_SENTINEL — synthetic fixture text, not a real book",
            "visibility": "public",
            "provenance": prov(),
        },
        {
            "id": "fixture_book_linkonly",
            "kind": "reference",
            "title": "[FIXTURE] Synthetic Metadata Link-Only Reference",
            "authors": ["Fixture Compiler (synthetic)"],
            "translators": [],
            "editors": ["Fixture Editor (synthetic)"],
            "edition": "Synthetic ed. 2",
            "isbn": "FIXTURE-ISBN-000",
            "language": "en",
            "publication": {
                "publisher": "Fixture Press (synthetic)",
                "year": "2026",
                "copyright": "Synthetic fixture placeholder; metadata/link-only test.",
            },
            "links": [link("Fixture metadata link", "https://example.invalid/fixture/link-only")],
            "linked_works": [WB],
            "linked_masters": ["bodhidharma"],
            "linked_articles": [],
            "excerpt": "UNCLEARED_BOOK_SECRET_MUST_NOT_LEAK",
            "visibility": "public",
            "provenance": prov(rights_status="metadata_link_only", review_status="reviewed"),
        },
        {
            "id": "fixture_book_draft",
            "kind": "book",
            "title": "[FIXTURE] Synthetic Draft Reference",
            "authors": ["Fixture Drafter (synthetic)"],
            "translators": [],
            "editors": [],
            "edition": "Synthetic draft",
            "isbn": None,
            "language": "en",
            "publication": {
                "publisher": "Fixture Press (synthetic)",
                "year": "2026",
                "copyright": "Synthetic fixture placeholder; draft test.",
            },
            "links": [link("Fixture draft link", "https://example.invalid/fixture/draft-book")],
            "linked_works": [WB],
            "linked_masters": [],
            "linked_articles": [],
            "excerpt": "DRAFT_BOOK_SECRET_MUST_NOT_LEAK",
            "visibility": "public",
            "provenance": prov(review_status="draft"),
        },
        {
            "id": "fixture_book_geo",
            "kind": "book",
            "title": "[FIXTURE] Synthetic Geo Reference",
            "authors": ["Fixture Geo Author (synthetic)"],
            "translators": [],
            "editors": [],
            "edition": "Synthetic geo",
            "isbn": None,
            "language": "en",
            "publication": {
                "publisher": "Fixture Press (synthetic)",
                "year": "2026",
                "copyright": "Synthetic fixture placeholder; geo test.",
            },
            "links": [link("Fixture geo link", "https://example.invalid/fixture/geo-book")],
            "linked_works": [WB],
            "linked_masters": ["bodhidharma"],
            "linked_articles": [],
            "excerpt": "GEO_BOOK_SECRET_MUST_NOT_LEAK",
            "visibility": "geo",
            "provenance": prov(),
        },
        {
            "id": "fixture_book_owner",
            "kind": "book",
            "title": "[FIXTURE] Synthetic Owner Reference",
            "authors": ["Fixture Owner Author (synthetic)"],
            "translators": [],
            "editors": [],
            "edition": "Synthetic owner",
            "isbn": None,
            "language": "en",
            "publication": {
                "publisher": "Fixture Press (synthetic)",
                "year": "2026",
                "copyright": "Synthetic fixture placeholder; owner test.",
            },
            "links": [link("Fixture owner link", "https://example.invalid/fixture/owner-book")],
            "linked_works": [WB],
            "linked_masters": ["bodhidharma"],
            "linked_articles": [],
            "excerpt": "OWNER_BOOK_SECRET_MUST_NOT_LEAK",
            "visibility": "owner",
            "provenance": prov(),
        },
    ]
    related = [
        {
            "id": "fixture_related_public",
            "title": "[FIXTURE] Synthetic External Reading",
            "description": "SYNTHETIC_FIXTURE_EXTERNAL_READING — outside-library pointer only.",
            "url": "https://example.invalid/fixture/related-public",
            "linked_works": [WB],
            "linked_masters": ["bodhidharma"],
            "visibility": "public",
            "provenance": prov(rights_status="metadata_link_only", review_status="reviewed"),
        },
        {
            "id": "fixture_related_geo",
            "title": "[FIXTURE] Synthetic Geo External Reading",
            "description": "GEO_RELATED_SECRET_MUST_NOT_LEAK",
            "url": "https://example.invalid/fixture/related-geo",
            "linked_works": [WB],
            "linked_masters": ["bodhidharma"],
            "visibility": "geo",
            "provenance": prov(rights_status="metadata_link_only", review_status="reviewed"),
        },
        {
            "id": "fixture_related_owner",
            "title": "[FIXTURE] Synthetic Owner External Reading",
            "description": "OWNER_RELATED_SECRET_MUST_NOT_LEAK",
            "url": "https://example.invalid/fixture/related-owner",
            "linked_works": [WB],
            "linked_masters": ["bodhidharma"],
            "visibility": "owner",
            "provenance": prov(rights_status="metadata_link_only", review_status="reviewed"),
        },
    ]
    translations = [
        {
            "id": "fixture_translation_cleared",
            "work_id": WB,
            "title": "[FIXTURE] Synthetic Cleared Translation",
            "language": "en",
            "translator": "Fixture Translator (synthetic)",
            "method": "human",
            "source_edition": "Synthetic source edition 1",
            "alignment": "passage",
            "whole_work_fallback": False,
            "segments": [
                {
                    "unit_id": "u000001",
                    "lb_start": LB0,
                    "lb_end": LB1,
                    "text": "CLEARED_TRANSLATION_TEXT_SENTINEL — synthetic fixture only, not a translation",
                }
            ],
            "whole_work_text": None,
            "book_ids": ["fixture_book_cleared"],
            "links": [link("Fixture translation note", "https://example.invalid/fixture/translation")],
            "visibility": "public",
            "provenance": prov(),
        },
        {
            "id": "fixture_translation_uncleared",
            "work_id": WB,
            "title": "[FIXTURE] Synthetic Uncleared Translation",
            "language": "en",
            "translator": "Fixture Machine (synthetic)",
            "method": "machine",
            "source_edition": "Synthetic source edition 2",
            "alignment": "whole_work",
            "whole_work_fallback": True,
            "segments": [],
            "whole_work_text": "UNCLEARED_TRANSLATION_SECRET_MUST_NOT_LEAK",
            "book_ids": [],
            "links": [link("Fixture uncleared translation link", "https://example.invalid/fixture/translation-uncleared")],
            "visibility": "public",
            "provenance": prov(rights_status="metadata_link_only", review_status="reviewed"),
        },
        {
            "id": "fixture_translation_draft",
            "work_id": WB,
            "title": "[FIXTURE] Synthetic Draft Translation",
            "language": "en",
            "translator": "Fixture Machine Draft (synthetic)",
            "method": "machine",
            "source_edition": "Synthetic source edition 3",
            "alignment": "passage",
            "whole_work_fallback": False,
            "segments": [
                {
                    "unit_id": "u000001",
                    "lb_start": LB0,
                    "lb_end": LB1,
                    "text": "DRAFT_TRANSLATION_SECRET_MUST_NOT_LEAK",
                }
            ],
            "whole_work_text": None,
            "book_ids": [],
            "links": [],
            "visibility": "public",
            "provenance": prov(review_status="draft"),
        },
        {
            "id": "fixture_translation_geo",
            "work_id": WB,
            "title": "[FIXTURE] Synthetic Geo Translation",
            "language": "en",
            "translator": "Fixture Geo Translator (synthetic)",
            "method": "human",
            "source_edition": "Synthetic source edition 4",
            "alignment": "whole_work",
            "whole_work_fallback": True,
            "segments": [],
            "whole_work_text": "GEO_TRANSLATION_SECRET_MUST_NOT_LEAK",
            "book_ids": [],
            "links": [],
            "visibility": "geo",
            "provenance": prov(),
        },
        {
            "id": "fixture_translation_owner",
            "work_id": WB,
            "title": "[FIXTURE] Synthetic Owner Translation",
            "language": "en",
            "translator": "Fixture Owner Translator (synthetic)",
            "method": "human",
            "source_edition": "Synthetic source edition 5",
            "alignment": "whole_work",
            "whole_work_fallback": True,
            "segments": [],
            "whole_work_text": "OWNER_TRANSLATION_SECRET_MUST_NOT_LEAK",
            "book_ids": [],
            "links": [],
            "visibility": "owner",
            "provenance": prov(),
        },
    ]
    articles = [
        {
            "id": "fixture_article_cleared",
            "kind": "topic",
            "title": "[FIXTURE] Synthetic Reviewed Article",
            "summary": "SYNTHETIC_FIXTURE_ARTICLE_SUMMARY — reviewed fixture article, not a real Chan Wiki claim.",
            "body": (
                "CLEARED_ARTICLE_BODY_SENTINEL — synthetic fixture article body.\n\n"
                "Second synthetic paragraph; no real historical claim."
            ),
            "sources": [
                {"kind": "book", "id": "fixture_book_cleared", "locator": "synthetic p. 1"},
                {"kind": "translation", "id": "fixture_translation_cleared", "locator": "unit u000001"},
                {
                    "kind": "work",
                    "work_id": WB,
                    "unit_id": "u000001",
                    "lb_start": LB0,
                    "lb_end": LB1,
                    "locator": f"lb {LB0}-{LB1}",
                },
            ],
            "linked_works": [WB],
            "linked_masters": ["bodhidharma"],
            "linked_articles": [],
            "links": [link("Fixture article note", "https://example.invalid/fixture/article")],
            "visibility": "public",
            "provenance": prov(),
        },
        {
            "id": "fixture_article_uncleared",
            "kind": "work",
            "title": "[FIXTURE] Synthetic Uncleared Article",
            "summary": "SYNTHETIC_FIXTURE_UNCLEARED_ARTICLE_SUMMARY",
            "body": "UNCLEARED_ARTICLE_SECRET_MUST_NOT_LEAK",
            "sources": [{"kind": "book", "id": "fixture_book_cleared", "locator": "synthetic p. 3"}],
            "linked_works": [WB],
            "linked_masters": ["bodhidharma"],
            "linked_articles": [],
            "links": [link("Fixture uncleared article link", "https://example.invalid/fixture/article-uncleared")],
            "visibility": "public",
            "provenance": prov(rights_status="metadata_link_only", review_status="reviewed"),
        },
        {
            "id": "fixture_article_draft",
            "kind": "master",
            "title": "[FIXTURE] Synthetic Draft Article",
            "summary": "SYNTHETIC_FIXTURE_DRAFT_ARTICLE_SUMMARY",
            "body": "DRAFT_ARTICLE_SECRET_MUST_NOT_LEAK",
            "sources": [{"kind": "book", "id": "fixture_book_cleared", "locator": "synthetic p. 4"}],
            "linked_works": [],
            "linked_masters": ["bodhidharma"],
            "linked_articles": [],
            "links": [],
            "visibility": "public",
            "provenance": prov(review_status="draft"),
        },
        {
            "id": "fixture_article_geo",
            "kind": "master",
            "title": "[FIXTURE] Synthetic Geo Article",
            "summary": "SYNTHETIC_FIXTURE_GEO_ARTICLE_SUMMARY",
            "body": "GEO_ARTICLE_SECRET_MUST_NOT_LEAK",
            "sources": [{"kind": "book", "id": "fixture_book_cleared", "locator": "synthetic p. 5"}],
            "linked_works": [WB],
            "linked_masters": ["bodhidharma"],
            "linked_articles": [],
            "links": [],
            "visibility": "geo",
            "provenance": prov(),
        },
        {
            "id": "fixture_article_owner",
            "kind": "topic",
            "title": "[FIXTURE] Synthetic Owner Article",
            "summary": "SYNTHETIC_FIXTURE_OWNER_ARTICLE_SUMMARY",
            "body": "OWNER_ARTICLE_SECRET_MUST_NOT_LEAK",
            "sources": [{"kind": "book", "id": "fixture_book_cleared", "locator": "synthetic p. 9"}],
            "linked_works": [WB],
            "linked_masters": ["bodhidharma"],
            "linked_articles": [],
            "links": [],
            "visibility": "owner",
            "provenance": prov(),
        },
    ]
    enrichments = [
        {
            "id": "fixture_enrichment_cleared",
            "master_id": "bodhidharma",
            "kind": "biography",
            "title": "[FIXTURE] Synthetic Cleared Enrichment",
            "text": "CLEARED_ENRICHMENT_TEXT_SENTINEL — synthetic fixture enrichment, no historical claim.",
            "sources": [
                {"kind": "book", "id": "fixture_book_cleared", "locator": "synthetic p. 2"},
                {"kind": "translation", "id": "fixture_translation_cleared", "locator": "unit u000001"},
            ],
            "links": [link("Fixture enrichment note", "https://example.invalid/fixture/enrichment")],
            "visibility": "public",
            "provenance": prov(),
        },
        {
            "id": "fixture_enrichment_draft",
            "master_id": "bodhidharma",
            "kind": "teaching",
            "title": "[FIXTURE] Synthetic Draft Enrichment",
            "text": "DRAFT_ENRICHMENT_SECRET_MUST_NOT_LEAK",
            "sources": [{"kind": "book", "id": "fixture_book_cleared", "locator": "synthetic p. 6"}],
            "links": [],
            "visibility": "public",
            "provenance": prov(review_status="draft"),
        },
        {
            "id": "fixture_enrichment_uncleared",
            "master_id": "bodhidharma",
            "kind": "lineage",
            "title": "[FIXTURE] Synthetic Uncleared Enrichment",
            "text": "UNCLEARED_ENRICHMENT_SECRET_MUST_NOT_LEAK",
            "sources": [{"kind": "book", "id": "fixture_book_cleared", "locator": "synthetic p. 7"}],
            "links": [],
            "visibility": "public",
            "provenance": prov(rights_status="metadata_link_only", review_status="reviewed"),
        },
        {
            "id": "fixture_enrichment_geo",
            "master_id": "bodhidharma",
            "kind": "reading",
            "title": "[FIXTURE] Synthetic Geo Enrichment",
            "text": "GEO_ENRICHMENT_SECRET_MUST_NOT_LEAK",
            "sources": [{"kind": "book", "id": "fixture_book_cleared", "locator": "synthetic p. 8"}],
            "links": [],
            "visibility": "geo",
            "provenance": prov(),
        },
        {
            "id": "fixture_enrichment_owner",
            "master_id": "bodhidharma",
            "kind": "biography",
            "title": "[FIXTURE] Synthetic Owner Enrichment",
            "text": "OWNER_ENRICHMENT_SECRET_MUST_NOT_LEAK",
            "sources": [{"kind": "book", "id": "fixture_book_cleared", "locator": "synthetic p. 10"}],
            "links": [],
            "visibility": "owner",
            "provenance": prov(),
        },
    ]
    return {
        "library.json": {
            "schema": vb.SCHEMA_LIBRARY,
            "verified_date": REVIEW_DATE,
            "note": "Synthetic test-only fixture library; not committed public data.",
            "books": books,
            "related_reading": related,
        },
        "translations.json": {
            "schema": vb.SCHEMA_TRANSLATIONS,
            "verified_date": REVIEW_DATE,
            "note": "Synthetic test-only fixture translations; not committed public data.",
            "translations": translations,
        },
        "articles.json": {
            "schema": vb.SCHEMA_ARTICLES,
            "verified_date": REVIEW_DATE,
            "note": "Synthetic test-only fixture articles; not committed public data.",
            "articles": articles,
        },
        "enrichments.json": {
            "schema": vb.SCHEMA_ENRICHMENTS,
            "verified_date": REVIEW_DATE,
            "note": "Synthetic test-only fixture enrichments; not committed public data.",
            "enrichments": enrichments,
        },
    }


def write_books(directory: Path, docs: dict[str, dict]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, doc in docs.items():
        (directory / name).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def expect_mutation_error(base_docs, label, mutate, needle, tmp_root):
    docs = copy.deepcopy(base_docs)
    mutate(docs)
    d = tmp_root / f"mut_{label}"
    write_books(d, docs)
    errors = vb.validate_books(d, intake_required=False)
    if not any(needle in e for e in errors):
        raise AssertionError(f"mutation {label!r} did not produce {needle!r}; errors={errors[:5]}")


def make_fixture_listing() -> dict:
    return {
        "schema": vb.SCHEMA_INTAKE_LISTING,
        "captured_date": REVIEW_DATE,
        "note": "Synthetic test-only rclone listing fixture; no real OneDrive data.",
        "remote": "onedrive",
        "folder": "books-folder-2026-12",
        "reference": vb.INTAKE_SOURCE_REF,
        "capture_method": "fixture lsjson (offline test only)",
        "entries": [
            {"Path": "fixture-folder", "Name": "fixture-folder", "Size": 100, "ModTime": "2026-12-15T10:00:00Z", "IsDir": True, "ID": "FIXTURE#DIR1"},
            {"Path": "fixture-folder/GEO_INTAKE_SECRET_MUST_NOT_LEAK.pdf", "Name": "GEO_INTAKE_SECRET_MUST_NOT_LEAK.pdf", "Size": 100, "ModTime": "2026-12-15T10:00:01Z", "IsDir": False, "ID": "FIXTURE#ITEM1", "Hashes": {"quickxor": "1" * 40}},
            {"Path": "NoExtensionFixture", "Name": "NoExtensionFixture", "Size": 42, "ModTime": "2026-12-15T10:00:02Z", "IsDir": False, "ID": "FIXTURE#ITEM2", "Hashes": {"quickxor": "2" * 40}},
        ],
    }


def make_fixture_intake() -> dict:
    return bi.build_document(make_fixture_listing())


def write_intake(directory: Path, listing_doc: dict, intake_doc: dict) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "intake-listing.json").write_text(json.dumps(listing_doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (directory / "intake.json").write_text(json.dumps(intake_doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def test_repo_data_is_valid() -> None:
    errors = vb.validate_books()
    if errors:
        raise AssertionError(f"committed data/books invalid: {errors[:5]}")
    docs = {}
    for name, schema in vb.EXPECTED_FILES.items():
        doc = json.loads((ROOT / "data" / "books" / name).read_text(encoding="utf-8"))
        docs[name] = doc
        if doc.get("schema") != schema:
            raise AssertionError(f"data/books/{name} bad schema")
    empty_checks = {
        ("library.json", "books"),
        ("library.json", "related_reading"),
        ("translations.json", "translations"),
        ("articles.json", "articles"),
        ("enrichments.json", "enrichments"),
    }
    for fname, key in sorted(empty_checks):
        if docs[fname].get(key) != []:
            raise AssertionError(f"public data/books/{fname} {key} must stay empty until owner rights classification")
    intake = json.loads((ROOT / "data" / "books" / "intake.json").read_text(encoding="utf-8"))
    listing = json.loads((ROOT / "data" / "books" / "intake-listing.json").read_text(encoding="utf-8"))
    if intake.get("schema") != vb.SCHEMA_INTAKE or listing.get("schema") != vb.SCHEMA_INTAKE_LISTING:
        raise AssertionError("committed intake register/listing bad schema")
    if intake.get("captured_date") != "2026-12-17" or intake.get("captured_date") != listing.get("captured_date"):
        raise AssertionError("committed intake captured_date must be 2026-12-17")
    listing_files = [e for e in listing.get("entries", []) if e.get("IsDir") is False]
    items = intake.get("items", [])
    if len(items) != 62 or len(items) != len(listing_files):
        raise AssertionError(f"committed intake item count {len(items)} != listing files {len(listing_files)} != 62")
    if intake.get("counts") != {"files": 62, "directories": 2, "total_bytes": 348657475}:
        raise AssertionError(f"committed intake counts wrong: {intake.get('counts')}")
    for item in items:
        if item.get("visibility") not in ("geo", "owner"):
            raise AssertionError("intake item is not geo/owner restricted")
        prov = item.get("provenance") or {}
        if prov.get("rights", {}).get("status") != "not_cleared" or prov["rights"].get("public_display_permission") is not False:
            raise AssertionError("intake item is not fail-closed rights not_cleared")
        if prov.get("review", {}).get("status") != "draft" or item.get("title") is not None or item.get("metadata_status") != "not_extracted":
            raise AssertionError("intake item is not unreviewed metadata-only")
    if bi.main(["--check"]) != 0:
        raise AssertionError("committed intake register does not match deterministic --check rebuild")


def test_fixture_validator_and_negative_mutations() -> None:
    docs = make_fixture_docs()
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        base = td / "good"
        write_books(base, docs)
        errors = vb.validate_books(base, intake_required=False)
        if errors:
            raise AssertionError(f"good fixture failed validation: {errors[:10]}")
        # Separation guard: books directory may not live inside witness corpus.
        overlap_errors = vb.validate_books(td / "corpus" / "books", corpus_dir=td / "corpus", intake_required=False)
        if not any("overlaps witness corpus" in e for e in overlap_errors):
            raise AssertionError("validator did not reject books dir inside corpus dir")

        def mutate_book(d, bid, fn):
            book = next(b for b in d["library.json"]["books"] if b["id"] == bid)
            fn(book)

        def mutate_translation(d, tid, fn):
            t = next(x for x in d["translations.json"]["translations"] if x["id"] == tid)
            fn(t)

        def mutate_article(d, aid, fn):
            a = next(x for x in d["articles.json"]["articles"] if x["id"] == aid)
            fn(a)

        def mutate_enrichment(d, eid, fn):
            e = next(x for x in d["enrichments.json"]["enrichments"] if x["id"] == eid)
            fn(e)

        expect_mutation_error(docs, "missing_capture_date",
                              lambda d: mutate_book(d, "fixture_book_cleared", lambda b: b["provenance"].pop("capture_date")),
                              "capture_date", td)
        expect_mutation_error(docs, "missing_hash_revision",
                              lambda d: mutate_book(d, "fixture_book_cleared",
                                                    lambda b: (b["provenance"].__setitem__("sha256", None),
                                                               b["provenance"].__setitem__("revision", None))),
                              "requires sha256 or revision", td)
        expect_mutation_error(docs, "missing_transformation_notes",
                              lambda d: mutate_book(d, "fixture_book_cleared",
                                                    lambda b: b["provenance"].__setitem__("transformation_notes", "")),
                              "transformation_notes", td)
        expect_mutation_error(docs, "rights_noncleared_permission_true",
                              lambda d: mutate_book(d, "fixture_book_linkonly",
                                                    lambda b: b["provenance"]["rights"].__setitem__("public_display_permission", True)),
                              "non-cleared rights must have public_display_permission false", td)
        expect_mutation_error(docs, "rights_cleared_permission_false",
                              lambda d: mutate_book(d, "fixture_book_cleared",
                                                    lambda b: b["provenance"]["rights"].__setitem__("public_display_permission", False)),
                              "cleared_public_display requires public_display_permission true", td)
        expect_mutation_error(docs, "metadata_only_without_links",
                              lambda d: mutate_book(d, "fixture_book_linkonly", lambda b: b.__setitem__("links", [])),
                              "requires at least one link", td)
        expect_mutation_error(docs, "book_missing_links",
                              lambda d: mutate_book(d, "fixture_book_cleared", lambda b: b.pop("links")),
                              "missing links list", td)
        expect_mutation_error(docs, "article_missing_links",
                              lambda d: mutate_article(d, "fixture_article_cleared", lambda a: a.pop("links")),
                              "missing links list", td)
        expect_mutation_error(docs, "enrichment_missing_links",
                              lambda d: mutate_enrichment(d, "fixture_enrichment_cleared", lambda e: e.pop("links")),
                              "missing links list", td)
        expect_mutation_error(docs, "fixture_marker_missing",
                              lambda d: mutate_book(d, "fixture_book_cleared",
                                                    lambda b: b.__setitem__("title", "Synthetic Cleared Reference")),
                              "fixture title must contain", td)
        expect_mutation_error(docs, "reviewed_missing_date",
                              lambda d: mutate_article(d, "fixture_article_cleared",
                                                       lambda a: a["provenance"]["review"].__setitem__("reviewed_date", None)),
                              "reviewed_date", td)
        expect_mutation_error(docs, "translation_bad_lb",
                              lambda d: mutate_translation(d, "fixture_translation_cleared",
                                                           lambda t: t["segments"][0].__setitem__("lb_end", "0292b09")),
                              "lb range", td)
        expect_mutation_error(docs, "unknown_master",
                              lambda d: mutate_enrichment(d, "fixture_enrichment_cleared",
                                                          lambda e: e.__setitem__("master_id", "not_a_master")),
                              "unknown master_id", td)
        expect_mutation_error(docs, "public_links_geo_article",
                              lambda d: mutate_book(d, "fixture_book_draft",
                                                    lambda b: b["linked_articles"].append("fixture_article_geo")),
                              "public record links to non-public article", td)
        expect_mutation_error(docs, "public_sources_geo_translation",
                              lambda d: mutate_article(d, "fixture_article_cleared",
                                                       lambda a: a["sources"].append(
                                                           {"kind": "translation", "id": "fixture_translation_geo", "locator": "geo"})),
                              "public record links to non-public translation", td)
        expect_mutation_error(docs, "duplicate_id",
                              lambda d: mutate_book(d, "fixture_book_draft",
                                                    lambda b: b.__setitem__("id", "fixture_book_cleared")),
                              "duplicate id", td)
        expect_mutation_error(docs, "unexpected_json",
                              lambda d: d.__setitem__("extra.json", {"schema": "x"}),
                              "unexpected JSON file", td)
        if vb.is_public_content_allowed(next(b for b in docs["library.json"]["books"] if b["id"] == "fixture_book_draft")):
            raise AssertionError("draft book passed public content gate")
        if vb.is_public_content_allowed(next(b for b in docs["library.json"]["books"] if b["id"] == "fixture_book_geo")):
            raise AssertionError("geo book passed public content gate")


def test_intake_builder_validator_and_negative_mutations() -> None:
    layer_docs = make_fixture_docs()
    listing = make_fixture_listing()
    intake = make_fixture_intake()
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        good = td / "good_intake"
        write_books(good, layer_docs)
        write_intake(good, listing, intake)
        errors = vb.validate_books(good, intake_required=True)
        if errors:
            raise AssertionError(f"good intake fixture failed validation: {errors[:10]}")

        missing = td / "missing_intake"
        write_books(missing, layer_docs)
        missing_errors = vb.validate_books(missing, intake_required=True)
        if not any("intake.json: missing file" in e for e in missing_errors):
            raise AssertionError("validator did not require intake files by default")

        # Determinism: entry order in the listing does not change the register, and --check verifies exact bytes.
        reversed_listing = copy.deepcopy(listing)
        reversed_listing["entries"].reverse()
        doc_a = bi.build_document(listing)
        doc_b = bi.build_document(reversed_listing)
        if doc_a != doc_b or bi.serialize(doc_a) != bi.serialize(doc_b):
            raise AssertionError("intake builder is not deterministic across listing order")
        if vb.validate_intake_consistency(reversed_listing, doc_a):
            raise AssertionError("intake consistency depends on listing order")
        raw_listing = copy.deepcopy(listing["entries"])
        raw_doc = bi.build_document(bi.normalize_listing(raw_listing, captured_date=REVIEW_DATE))
        if raw_doc["items"] != doc_a["items"] or raw_doc["counts"] != doc_a["counts"]:
            raise AssertionError("raw lsjson array produced different intake items/counts from listing wrapper")
        try:
            bi.normalize_listing(raw_listing)
            raise AssertionError("raw lsjson array without captured date was accepted")
        except ValueError:
            pass
        raw_path = td / "raw-lsjson.json"
        raw_path.write_text(
            "Warning: synthetic leading rclone warning line\n" + json.dumps(listing["entries"]),
            encoding="utf-8",
        )
        wrapped_path = td / "wrapped-listing.json"
        with contextlib.redirect_stdout(io.StringIO()):
            if bi.main(["--wrap-raw", str(raw_path), "--captured-date", REVIEW_DATE, "--listing", str(wrapped_path)]) != 0:
                raise AssertionError("builder --wrap-raw failed on raw rclone lsjson array")
        wrapped_doc = json.loads(wrapped_path.read_text(encoding="utf-8"))
        if wrapped_doc.get("schema") != vb.SCHEMA_INTAKE_LISTING:
            raise AssertionError("builder --wrap-raw did not write a wrapped listing schema")
        wrap_errors = vb.validate_intake_listing(wrapped_doc)
        if wrap_errors:
            raise AssertionError(f"builder --wrap-raw wrote invalid listing: {wrap_errors[:5]}")
        if bi.build_document(wrapped_doc)["items"] != doc_a["items"]:
            raise AssertionError("wrapped raw listing produced different intake items")
        wrapped_path.unlink()
        with contextlib.redirect_stderr(io.StringIO()):
            if bi.main(["--wrap-raw", str(raw_path), "--listing", str(wrapped_path)]) == 0:
                raise AssertionError("builder --wrap-raw accepted a raw array without --captured-date")
        with contextlib.redirect_stderr(io.StringIO()):
            if bi.main(["--wrap-raw", str(raw_path), "--captured-date", REVIEW_DATE, "--check", "--listing", str(wrapped_path)]) == 0:
                raise AssertionError("builder accepted --wrap-raw combined with --check")
        listing_path = td / "listing.json"
        out_path = td / "intake-out.json"
        listing_path.write_text(json.dumps(listing, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            if bi.main(["--listing", str(listing_path), "--out", str(out_path)]) != 0:
                raise AssertionError("builder write failed on fixture")
            if bi.main(["--listing", str(listing_path), "--out", str(out_path), "--check"]) != 0:
                raise AssertionError("builder --check failed on fresh fixture output")
        out_path.write_text(out_path.read_text(encoding="utf-8").replace('"geo"', '"public"'), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            if bi.main(["--listing", str(listing_path), "--out", str(out_path), "--check"]) == 0:
                raise AssertionError("builder --check accepted a mutated register")
        raw_bad = copy.deepcopy(listing["entries"])
        raw_bad[1].pop("Hashes")
        try:
            bi.build_document(bi.normalize_listing(raw_bad, captured_date=REVIEW_DATE))
            raise AssertionError("builder accepted a listing entry missing quickxor hash")
        except ValueError:
            pass

        def expect_intake_mutation_error(label, mutate, needle):
            ldoc = copy.deepcopy(listing)
            idoc = copy.deepcopy(intake)
            mutate(ldoc, idoc)
            d = td / f"intake_mut_{label}"
            write_books(d, layer_docs)
            write_intake(d, ldoc, idoc)
            errs = vb.validate_books(d, intake_required=True)
            if not any(needle in e for e in errs):
                raise AssertionError(f"intake mutation {label!r} did not produce {needle!r}; errors={errs[:5]}")

        expect_intake_mutation_error(
            "missing_revision",
            lambda l, i: i["items"][0]["provenance"].__setitem__("revision", None),
            "requires sha256 or revision",
        )
        expect_intake_mutation_error(
            "revision_missing_quickxor",
            lambda l, i: i["items"][0]["provenance"].__setitem__("revision", "onedrive-id=FIXTURE#ITEM1"),
            "must record OneDrive item id and quickxor",
        )
        expect_intake_mutation_error(
            "listing_missing_hash",
            lambda l, i: l["entries"][1].pop("Hashes"),
            "Hashes.quickxor",
        )
        expect_intake_mutation_error(
            "bad_capture_date",
            lambda l, i: (l.__setitem__("captured_date", "2026-13-40"), i.__setitem__("captured_date", "2026-13-40")),
            "captured_date",
        )
        expect_intake_mutation_error(
            "future_capture_date",
            lambda l, i: (l.__setitem__("captured_date", "2999-01-01"), i.__setitem__("captured_date", "2999-01-01")),
            "captured_date",
        )
        expect_intake_mutation_error(
            "listing_secret_host_path",
            lambda l, i: l["entries"][0].__setitem__("Path", "/home/oc1/.config/rclone/rclone.conf"),
            "forbidden host path/secret-like",
        )
        expect_intake_mutation_error(
            "listing_rclone_conf_path",
            lambda l, i: l.__setitem__("capture_method", "rclone --config /config/rclone/rclone.conf lsjson"),
            "forbidden host path/secret-like",
        )
        expect_intake_mutation_error(
            "item_secret_source_path",
            lambda l, i: i["items"][0]["provenance"].__setitem__(
                "source", "onedrive:books-folder-2026-12/../../.config/rclone/rclone.conf"
            ),
            "forbidden host path/secret-like",
        )
        expect_intake_mutation_error(
            "item_absolute_relative_path",
            lambda l, i: i["items"][0].__setitem__("relative_path", "/home/oc1/GEO_INTAKE_SECRET_MUST_NOT_LEAK.pdf"),
            "invalid relative_path",
        )
        expect_intake_mutation_error(
            "open_licensed_public_leak",
            lambda l, i: (
                i["items"][0]["provenance"]["rights"].__setitem__("status", "cleared_public_display"),
                i["items"][0]["provenance"]["rights"].__setitem__("public_display_permission", True),
            ),
            "rights.status not_cleared",
        )
        expect_intake_mutation_error(
            "permission_true_while_not_cleared",
            lambda l, i: i["items"][0]["provenance"]["rights"].__setitem__("public_display_permission", True),
            "public_display_permission false",
        )
        expect_intake_mutation_error(
            "public_visibility_leak",
            lambda l, i: i["items"][0].__setitem__("visibility", "public"),
            "geo/owner-restricted",
        )
        expect_intake_mutation_error(
            "reviewed_status_leak",
            lambda l, i: i["items"][0]["provenance"]["review"].update(
                {"status": "reviewed", "reviewed_date": REVIEW_DATE, "reviewer": "Fixture Reviewer (synthetic)"}
            ),
            "must remain review.status draft",
        )
        expect_intake_mutation_error(
            "guessed_title",
            lambda l, i: i["items"][0].__setitem__("title", "Guessed Book Title"),
            "intake title must be null",
        )
        expect_intake_mutation_error(
            "content_extra_key",
            lambda l, i: i["items"][0].__setitem__("excerpt", "COPYRIGHTED_TEXT_MUST_NOT_BE_IN_INTAKE"),
            "unexpected keys",
        )
        expect_intake_mutation_error(
            "count_mismatch",
            lambda l, i: i["counts"].__setitem__("files", 99),
            "counts.files",
        )
        expect_intake_mutation_error(
            "listing_size_mismatch",
            lambda l, i: l["entries"][1].__setitem__("Size", 101),
            "size mismatch",
        )
        expect_intake_mutation_error(
            "id_mismatch",
            lambda l, i: i["items"][0].__setitem__("id", "onedrive_" + "0" * 16),
            "id does not match deterministic path id",
        )
        expect_intake_mutation_error(
            "extension_mismatch",
            lambda l, i: next(it for it in i["items"] if it["file_name"] == "NoExtensionFixture").__setitem__("extension", "pdf"),
            "differs from file_name extension",
        )


SECRET_SENTINELS = [
    "UNCLEARED_BOOK_SECRET_MUST_NOT_LEAK",
    "DRAFT_BOOK_SECRET_MUST_NOT_LEAK",
    "GEO_BOOK_SECRET_MUST_NOT_LEAK",
    "OWNER_BOOK_SECRET_MUST_NOT_LEAK",
    "GEO_RELATED_SECRET_MUST_NOT_LEAK",
    "OWNER_RELATED_SECRET_MUST_NOT_LEAK",
    "UNCLEARED_TRANSLATION_SECRET_MUST_NOT_LEAK",
    "DRAFT_TRANSLATION_SECRET_MUST_NOT_LEAK",
    "GEO_TRANSLATION_SECRET_MUST_NOT_LEAK",
    "OWNER_TRANSLATION_SECRET_MUST_NOT_LEAK",
    "UNCLEARED_ARTICLE_SECRET_MUST_NOT_LEAK",
    "DRAFT_ARTICLE_SECRET_MUST_NOT_LEAK",
    "GEO_ARTICLE_SECRET_MUST_NOT_LEAK",
    "OWNER_ARTICLE_SECRET_MUST_NOT_LEAK",
    "DRAFT_ENRICHMENT_SECRET_MUST_NOT_LEAK",
    "UNCLEARED_ENRICHMENT_SECRET_MUST_NOT_LEAK",
    "GEO_ENRICHMENT_SECRET_MUST_NOT_LEAK",
    "OWNER_ENRICHMENT_SECRET_MUST_NOT_LEAK",
]
HIDDEN_TITLES = [
    "[FIXTURE] Synthetic Geo Reference",
    "[FIXTURE] Synthetic Owner Reference",
    "[FIXTURE] Synthetic Geo External Reading",
    "[FIXTURE] Synthetic Owner External Reading",
    "[FIXTURE] Synthetic Geo Translation",
    "[FIXTURE] Synthetic Owner Translation",
    "[FIXTURE] Synthetic Geo Article",
    "[FIXTURE] Synthetic Owner Article",
    "[FIXTURE] Synthetic Geo Enrichment",
    "[FIXTURE] Synthetic Owner Enrichment",
]


def test_fixture_site_rendering_and_leakage() -> None:
    docs = make_fixture_docs()
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        books_dir = td / "books"
        write_books(books_dir, docs)
        fixture_listing = make_fixture_listing()
        fixture_intake = make_fixture_intake()
        write_intake(books_dir, fixture_listing, fixture_intake)
        out = td / "dist"
        old_books, old_argv = bs.BOOKS, sys.argv
        try:
            bs.BOOKS = books_dir
            sys.argv = ["build_site.py", "--clean", "--out", str(out)]
            with contextlib.redirect_stdout(io.StringIO()):
                rc = bs.main()
        finally:
            bs.BOOKS, sys.argv = old_books, old_argv
        if rc != 0:
            raise AssertionError(f"fixture build returned {rc}")

        books_html = (out / "books.html").read_text(encoding="utf-8")
        for needle in [
            "[FIXTURE] Synthetic Cleared Reference",
            "CLEARED_BOOK_EXCERPT_SENTINEL",
            "rights: cleared for public display",
            f"reviewed {REVIEW_DATE}",
            "[FIXTURE] Synthetic Metadata Link-Only Reference",
            "Fixture metadata link",
            "Metadata/link-only",
            "[FIXTURE] Synthetic Draft Reference",
            "not reviewed; not published",
            "[FIXTURE] Synthetic Cleared Translation",
            "CLEARED_TRANSLATION_TEXT_SENTINEL",
            f'/works/{WB}.html#u000001',
            f"lb {LB0}–{LB1}",
            "[FIXTURE] Synthetic Uncleared Translation",
            "[FIXTURE] Synthetic Draft Translation",
            "[FIXTURE] Synthetic External Reading",
            "outside the library · not witness evidence",
        ]:
            if needle not in books_html:
                raise AssertionError(f"fixture books.html missing {needle!r}")
        for banned in SECRET_SENTINELS + HIDDEN_TITLES:
            if banned in books_html:
                raise AssertionError(f"fixture books.html leaked {banned!r}")

        articles_html = (out / "articles.html").read_text(encoding="utf-8")
        for needle in [
            "[FIXTURE] Synthetic Reviewed Article",
            "SYNTHETIC_FIXTURE_ARTICLE_SUMMARY",
            f'/articles/fixture_article_cleared.html',
            "[FIXTURE] Synthetic Uncleared Article",
            "[FIXTURE] Synthetic Draft Article",
            "not reviewed; not published",
        ]:
            if needle not in articles_html:
                raise AssertionError(f"fixture articles.html missing {needle!r}")
        for banned in SECRET_SENTINELS + HIDDEN_TITLES:
            if banned in articles_html:
                raise AssertionError(f"fixture articles.html leaked {banned!r}")

        art_detail = out / "articles" / "fixture_article_cleared.html"
        if not art_detail.exists():
            raise AssertionError("cleared reviewed article detail page missing")
        ad = art_detail.read_text(encoding="utf-8")
        for needle in [
            "CLEARED_ARTICLE_BODY_SENTINEL",
            f"reviewed {REVIEW_DATE}",
            "reviewed page",
            f'/books.html#book-fixture_book_cleared',
            f'/works/{WB}.html#u000001',
            "Sources",
        ]:
            if needle not in ad:
                raise AssertionError(f"article detail missing {needle!r}")
        for hidden_id in ("fixture_article_uncleared", "fixture_article_draft", "fixture_article_geo"):
            if (out / "articles" / f"{hidden_id}.html").exists():
                raise AssertionError(f"non-published article rendered as a page: {hidden_id}")

        work_html = (out / "works" / f"{WB}.html").read_text(encoding="utf-8")
        if '<section class="book-layer work-book-layer" id="books-translations">' not in work_html:
            raise AssertionError("work page missing separate book layer section")
        if not (work_html.find('id="provenance"') < work_html.find('<section class="book-layer work-book-layer"')):
            raise AssertionError("work book layer must appear after witness body/provenance")
        for needle in [
            "CLEARED_BOOK_EXCERPT_SENTINEL",
            "CLEARED_TRANSLATION_TEXT_SENTINEL",
            "[FIXTURE] Synthetic Metadata Link-Only Reference",
            "[FIXTURE] Synthetic Draft Translation",
            "not reviewed; not published",
            "reviewed — metadata/link-only",
        ]:
            if needle not in work_html:
                raise AssertionError(f"fixture work page book layer missing {needle!r}")
        if "reviewed — not reviewed" in work_html:
            raise AssertionError("fixture work page mislabeled reviewed-but-uncleared article")
        for banned in SECRET_SENTINELS + HIDDEN_TITLES:
            if banned in work_html:
                raise AssertionError(f"fixture work page leaked {banned!r}")
        body_start = work_html.find('<div class="body-text"')
        body_end = work_html.find("</div>", body_start)
        body_html = work_html[body_start:body_end] if body_start != -1 else ""
        if "CLEARED_TRANSLATION_TEXT_SENTINEL" in body_html or "CLEARED_BOOK_EXCERPT_SENTINEL" in body_html:
            raise AssertionError("book/translation text was mixed into witness body text")

        # Witness exports remain exactly the corpus document and contain no book-layer text.
        exported = json.loads((out / "export" / "works" / f"{WB}.json").read_text(encoding="utf-8"))
        corpus_doc = json.loads((ROOT / "data" / "corpus" / f"{WB}.json").read_text(encoding="utf-8"))
        if exported != corpus_doc:
            raise AssertionError("witness JSON export changed by book layer")
        export_txt = (out / "export" / "works" / f"{WB}.txt").read_text(encoding="utf-8")
        for banned in SECRET_SENTINELS + ["CLEARED_TRANSLATION_TEXT_SENTINEL", "CLEARED_BOOK_EXCERPT_SENTINEL"]:
            if banned in export_txt:
                raise AssertionError(f"witness text export leaked {banned!r}")

        masters_html = (out / "masters.html").read_text(encoding="utf-8")
        for needle in [
            "[FIXTURE] Synthetic Cleared Enrichment",
            "CLEARED_ENRICHMENT_TEXT_SENTINEL",
            "From the book layer",
            "separate from curated profile",
            "[FIXTURE] Synthetic Draft Enrichment",
            "[FIXTURE] Synthetic Uncleared Enrichment",
            "Related library records",
            "reviewed — metadata/link-only",
        ]:
            if needle not in masters_html:
                raise AssertionError(f"fixture masters.html missing {needle!r}")
        if "reviewed — not reviewed" in masters_html:
            raise AssertionError("fixture masters page mislabeled reviewed-but-uncleared article")
        for banned in SECRET_SENTINELS + HIDDEN_TITLES:
            if banned in masters_html:
                raise AssertionError(f"fixture masters.html leaked {banned!r}")

        # Public data copies are filtered and content-stripped fail-closed.
        lib_pub = json.loads((out / "data" / "books" / "library.json").read_text(encoding="utf-8"))
        pub_book_ids = {b["id"] for b in lib_pub["books"]}
        if pub_book_ids != {"fixture_book_cleared", "fixture_book_linkonly", "fixture_book_draft"}:
            raise AssertionError(f"public library copy has wrong book ids {pub_book_ids}")
        lib_by_id = {b["id"]: b for b in lib_pub["books"]}
        if lib_by_id["fixture_book_cleared"]["excerpt"] != "CLEARED_BOOK_EXCERPT_SENTINEL — synthetic fixture text, not a real book":
            raise AssertionError("public library copy lost cleared excerpt")
        if lib_by_id["fixture_book_linkonly"]["excerpt"] is not None or lib_by_id["fixture_book_draft"]["excerpt"] is not None:
            raise AssertionError("public library copy kept hidden excerpt")
        if {r["id"] for r in lib_pub["related_reading"]} != {"fixture_related_public"}:
            raise AssertionError("public related reading copy leaked geo/owner record")

        trans_pub = json.loads((out / "data" / "books" / "translations.json").read_text(encoding="utf-8"))
        t_by_id = {t["id"]: t for t in trans_pub["translations"]}
        if "fixture_translation_geo" in t_by_id or "fixture_translation_owner" in t_by_id:
            raise AssertionError("public translations copy leaked geo/owner translation")
        if t_by_id["fixture_translation_cleared"]["segments"][0]["text"] is None:
            raise AssertionError("public translations copy lost cleared text")
        if t_by_id["fixture_translation_uncleared"]["whole_work_text"] is not None:
            raise AssertionError("public translations copy kept uncleared whole_work_text")
        if t_by_id["fixture_translation_draft"]["segments"][0]["text"] is not None:
            raise AssertionError("public translations copy kept draft segment text")

        art_pub = json.loads((out / "data" / "books" / "articles.json").read_text(encoding="utf-8"))
        a_by_id = {a["id"]: a for a in art_pub["articles"]}
        if "fixture_article_geo" in a_by_id or "fixture_article_owner" in a_by_id:
            raise AssertionError("public articles copy leaked geo/owner article")
        if a_by_id["fixture_article_cleared"]["body"] is None:
            raise AssertionError("public articles copy lost cleared body")
        if a_by_id["fixture_article_uncleared"]["body"] is not None or a_by_id["fixture_article_draft"]["body"] is not None:
            raise AssertionError("public articles copy kept hidden body")

        enr_pub = json.loads((out / "data" / "books" / "enrichments.json").read_text(encoding="utf-8"))
        e_by_id = {e["id"]: e for e in enr_pub["enrichments"]}
        if "fixture_enrichment_geo" in e_by_id or "fixture_enrichment_owner" in e_by_id:
            raise AssertionError("public enrichments copy leaked geo/owner enrichment")
        if e_by_id["fixture_enrichment_cleared"]["text"] is None:
            raise AssertionError("public enrichments copy lost cleared text")
        if e_by_id["fixture_enrichment_draft"]["text"] is not None or e_by_id["fixture_enrichment_uncleared"]["text"] is not None:
            raise AssertionError("public enrichments copy kept hidden text")

        # No restricted/uncleared/draft content may appear anywhere in dist, including search assets.
        all_text = []
        for p in out.rglob("*"):
            if p.is_file():
                try:
                    all_text.append(p.read_text(encoding="utf-8", errors="ignore"))
                except OSError:
                    pass
        blob = "\n".join(all_text)
        for banned in SECRET_SENTINELS + HIDDEN_TITLES:
            if banned in blob:
                raise AssertionError(f"restricted content leaked somewhere in dist: {banned!r}")
        for intake_banned in ["GEO_INTAKE_SECRET_MUST_NOT_LEAK", *[it["id"] for it in fixture_intake["items"]]]:
            if intake_banned in blob:
                raise AssertionError(f"geo-only intake data leaked somewhere in dist: {intake_banned!r}")
        for name in ("intake.json", "intake-listing.json"):
            if (out / "data" / "books" / name).exists():
                raise AssertionError(f"geo-only {name} was copied into public data copies")
        search_blob = "\n".join(
            p.read_text(encoding="utf-8", errors="ignore")
            for p in (out / "assets").rglob("*") if p.is_file()
        )
        for sentinel in ["CLEARED_TRANSLATION_TEXT_SENTINEL", "CLEARED_ARTICLE_BODY_SENTINEL", *SECRET_SENTINELS]:
            if sentinel in search_blob:
                raise AssertionError(f"book-layer content appeared in search assets in this milestone: {sentinel!r}")
        summary = json.loads((out / "build-summary.json").read_text(encoding="utf-8"))
        if summary.get("books_public") != 3 or summary.get("translations_public") != 3 or summary.get("articles_public") != 3 or summary.get("articles_published") != 1:
            raise AssertionError(f"build summary public book counts wrong: {summary}")


def main() -> int:
    tests = [
        test_repo_data_is_valid,
        test_fixture_validator_and_negative_mutations,
        test_intake_builder_validator_and_negative_mutations,
        test_fixture_site_rendering_and_leakage,
    ]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print("OK book layer tests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
