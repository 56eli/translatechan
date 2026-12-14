#!/usr/bin/env python3
"""Validate the dated curated-to-corpus locator map against committed corpus."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
CORPUS = ROOT / "data" / "corpus"
CURATED = ROOT / "data" / "curated"
LINKS = CURATED / "corpus_links.json"
SCHEMA = "chanwiki.curated_corpus_links.v1"
CJK_ONLY_RE = re.compile(
    "[^\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3007\U00020000-\U0002fa1f]"
)
LB_RE = re.compile(r"^\d{4}[a-z]\d{2}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
REQUIRED = ["target", "work_id", "unit_id", "lb_start", "lb_end", "quote", "quote_digest"]


def norm_cjk(text: str) -> str:
    return CJK_ONLY_RE.sub("", text or "")


def main() -> int:
    errors: list[str] = []
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    included = {e["work_id"]: e for e in manifest["entries"] if e.get("included")}
    data = json.loads(LINKS.read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        errors.append(f"bad schema: {data.get('schema')!r}")
    if not DATE_RE.match(data.get("verified_date", "")):
        errors.append("missing or invalid verified_date")
    if not isinstance(data.get("note"), str) or not data.get("note"):
        errors.append("missing note")

    targets = {
        "gongan": {x["id"] for x in json.loads((CURATED / "gongan.json").read_text(encoding="utf-8"))},
        "glossary": {x["id"] for x in json.loads((CURATED / "glossary.json").read_text(encoding="utf-8"))},
        "master": {x["id"] for x in json.loads((CURATED / "masters.json").read_text(encoding="utf-8"))},
    }
    terms = {
        x["id"]: norm_cjk(x["term"])
        for x in json.loads((CURATED / "glossary.json").read_text(encoding="utf-8"))
    }
    links = data.get("links")
    if not isinstance(links, list) or not links:
        print("CURATED LINKS VALIDATION FAILED: missing links list", file=sys.stderr)
        return 1

    work_cache: dict[str, dict] = {}
    unit_counts: dict[tuple[str, str], int] = {}
    covered: dict[str, set[str]] = {"gongan": set(), "glossary": set(), "master": set()}
    glossary_term_seen: set[str] = set()
    seen_keys: set[tuple[str, str, str]] = set()

    for i, link in enumerate(links):
        where = f"links[{i}]"
        if not isinstance(link, dict):
            errors.append(f"{where}: not an object")
            continue
        missing = [k for k in REQUIRED if k not in link]
        if missing:
            errors.append(f"{where}: missing fields {missing}")
            continue
        extra = sorted(set(link) - set(REQUIRED) - {"note"})
        if extra:
            errors.append(f"{where}: unexpected fields {extra}")
        target = link["target"]
        if not isinstance(target, str) or ":" not in target:
            errors.append(f"{where}: bad target {target!r}")
            continue
        kind, tid = target.split(":", 1)
        if kind not in targets or tid not in targets[kind]:
            errors.append(f"{where}: unknown target {target!r}")
            continue
        wid, uid = link["work_id"], link["unit_id"]
        if wid not in included:
            errors.append(f"{where} ({target}): work {wid!r} not an included manifest work")
            continue
        if wid not in work_cache:
            path = CORPUS / f"{wid}.json"
            if not path.exists():
                errors.append(f"{where} ({target}): missing corpus file for {wid}")
                continue
            work_cache[wid] = json.loads(path.read_text(encoding="utf-8"))
        work = work_cache[wid]
        units = {u["id"]: u for u in work["units"]}
        unit = units.get(uid)
        if unit is None:
            errors.append(f"{where} ({target}): unit {wid}/{uid} does not exist")
            continue
        for k in ("lb_start", "lb_end"):
            if not LB_RE.match(link[k]):
                errors.append(f"{where} ({target}): invalid {k} {link[k]!r}")
            if link[k] != unit[k]:
                errors.append(f"{where} ({target}): {k} {link[k]} != corpus {unit[k]} for {wid}/{uid}")
        quote = link["quote"]
        if not isinstance(quote, str) or not quote.strip():
            errors.append(f"{where} ({target}): empty quote")
            continue
        nq = norm_cjk(quote)
        if not nq:
            errors.append(f"{where} ({target}): quote has no CJK text")
            continue
        if nq not in unit["normalized"]:
            errors.append(f"{where} ({target}): quote does not match corpus text of {wid}/{uid}")
        digest = hashlib.sha256(nq.encode("utf-8")).hexdigest()
        if not HEX64.match(link["quote_digest"]) or link["quote_digest"] != digest:
            errors.append(f"{where} ({target}): quote_digest mismatch for {wid}/{uid}")
        key = (target, wid, uid)
        if key in seen_keys:
            errors.append(f"{where} ({target}): duplicate locator {wid}/{uid}")
        seen_keys.add(key)
        if kind == "glossary" and terms.get(tid) and terms[tid] in unit["normalized"]:
            glossary_term_seen.add(tid)
        covered[kind].add(tid)
        unit_counts[(wid, uid)] = unit_counts.get((wid, uid), 0) + 1

    for kind, ids in targets.items():
        lacking = sorted(ids - covered[kind])
        if lacking:
            errors.append(f"unmapped {kind} targets: {lacking[:10]}")
    for tid, term in terms.items():
        if tid in covered["glossary"] and tid not in glossary_term_seen:
            errors.append(f"glossary target {tid}: no linked locator contains term {term!r}")
    counts = data.get("counts")
    if counts is not None:
        expect = {
            "gongan": len(targets["gongan"]),
            "glossary": len(targets["glossary"]),
            "masters": len(targets["master"]),
            "links": len(links),
        }
        if counts != expect:
            errors.append(f"counts {counts} != measured {expect}")

    if errors:
        print("CURATED LINKS VALIDATION FAILED", file=sys.stderr)
        for e in errors[:60]:
            print(" -", e, file=sys.stderr)
        print(f"({len(errors)} total errors)", file=sys.stderr)
        return 1
    print(
        f"OK curated links: {len(links)} links | {len(covered['gongan'])} gongan | "
        f"{len(covered['glossary'])} glossary | {len(covered['master'])} masters | "
        f"{len(unit_counts)} corpus units | locators, lb ranges, quotes and digests verified"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
