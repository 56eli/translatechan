#!/usr/bin/env python3
"""Validate committed extracted corpus against the manifest and digests."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
CORPUS = ROOT / "data" / "corpus"
EXTRACTION_RULE_BY_SCHEMA = {
    "chanwiki.work.v1": "chanwiki.extract.v1",
    "chanwiki.work.v2": "chanwiki.extract.v2",
}
CJK_RE = re.compile(
    "[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3007\U00020000-\U0002fa1f]"
)
NON_CJK_RE = re.compile(
    "[^\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3007\U00020000-\U0002fa1f]"
)
LB_RE = re.compile(r"^\d{4}[a-z]\d{2}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def unit_digest(u: dict) -> str:
    fields = {k: u[k] for k in ("id", "type", "juan", "heading", "text", "normalized", "lb_start", "lb_end")}
    return sha256_text(json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def work_digest(work: dict) -> str:
    copy = dict(work)
    copy.pop("digest", None)
    return sha256_text(json.dumps(copy, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def validate_work(
    wid: str,
    e: dict,
    w: dict,
    revision: str,
    release_date: str,
    lb_anomalies: list[str],
) -> tuple[list[str], dict | None]:
    """Validate one corpus document; return errors and summary counts (None if unusable)."""
    errors: list[str] = []
    schema = w.get("schema")
    expected_rule = EXTRACTION_RULE_BY_SCHEMA.get(schema)
    if expected_rule is None:
        errors.append(f"{wid}: bad schema")
    if w.get("work_id") != wid or w.get("cbeta_id") != e["cbeta_id"]:
        errors.append(f"{wid}: work/cbeta id mismatch")
    if w.get("title") != e["title"] or (w.get("author") or "") != (e["author"] or ""):
        errors.append(f"{wid}: title/author differs from manifest")
    prov = w.get("provenance", {})
    expect_prov = {
        "witness": e["cbeta_id"],
        "source_revision": revision,
        "source_path": e["path"],
        "source_sha256": e["source_sha256"],
        "extraction_rule": expected_rule,
        "extraction_date": release_date,
    }
    for k, v in expect_prov.items():
        if prov.get(k) != v:
            errors.append(f"{wid}: provenance.{k} mismatch")
    if w.get("inclusion_reason") != e["reason"] or w.get("reason_date") != e["reason_date"]:
        errors.append(f"{wid}: inclusion reason differs from manifest")
    if not HEX64.match(w.get("digest", "")):
        errors.append(f"{wid}: missing/invalid work digest")
    elif work_digest(w) != w["digest"]:
        errors.append(f"{wid}: work digest mismatch")
    units = w.get("units")
    if not isinstance(units, list) or not units:
        errors.append(f"{wid}: empty units")
        return errors, None
    juans = set()
    seen_ids = set()
    for i, u in enumerate(units, 1):
        expected_id = f"u{i:06d}"
        if u.get("id") != expected_id or expected_id in seen_ids:
            errors.append(f"{wid}/{expected_id}: non-sequential or duplicate unit id")
            break
        seen_ids.add(expected_id)
        text = u.get("text", "")
        norm = u.get("normalized", "")
        if not text or not norm:
            errors.append(f"{wid}/{expected_id}: empty text/normalized")
        if NON_CJK_RE.sub("", text) != norm:
            errors.append(f"{wid}/{expected_id}: normalized is not CJK-only projection of text")
        if NON_CJK_RE.search(norm):
            errors.append(f"{wid}/{expected_id}: normalized contains non-CJK")
        for k in ("lb_start", "lb_end"):
            if not LB_RE.match(u.get(k, "")):
                errors.append(f"{wid}/{expected_id}: invalid {k} {u.get(k)!r}")
        if u.get("lb_start") and u.get("lb_end") and u["lb_start"] > u["lb_end"]:
            lb_anomalies.append(f"{wid}/{expected_id} ({u['lb_start']}..{u['lb_end']})")
        if not HEX64.match(u.get("digest", "")) or unit_digest(u) != u["digest"]:
            errors.append(f"{wid}/{expected_id}: unit digest mismatch")
        if "W1" in text or "R-A" in text or "R-B" in text:
            errors.append(f"{wid}/{expected_id}: retired taxonomy text leaked")
        juans.add(u.get("juan"))
    notes: list = []
    variants: list = []
    if schema == "chanwiki.work.v2":
        raw_notes = w.get("notes")
        raw_variants = w.get("variants")
        if not isinstance(raw_notes, list) or not isinstance(raw_variants, list):
            errors.append(f"{wid}: v2 work missing notes/variants lists")
        notes = raw_notes if isinstance(raw_notes, list) else []
        variants = raw_variants if isinstance(raw_variants, list) else []
        for kind, entries, fields in (
            ("note", notes, ("text", "place", "n")),
            ("variant", variants, ("lemma", "reading", "witness")),
        ):
            for i, entry in enumerate(entries, 1):
                if not isinstance(entry, dict):
                    errors.append(f"{wid}: {kind} #{i} not an object")
                    continue
                main = "text" if kind == "note" else "reading"
                if not isinstance(entry.get(main), str) or not entry.get(main):
                    errors.append(f"{wid}: {kind} #{i} missing {main}")
                for k in fields:
                    if k not in entry or (entry[k] is not None and not isinstance(entry[k], str)):
                        errors.append(f"{wid}: {kind} #{i} bad {k}")
                for k in ("unit_id", "lb_start", "lb_end"):
                    if k not in entry:
                        errors.append(f"{wid}: {kind} #{i} missing {k}")
                uid = entry.get("unit_id")
                if uid is not None and uid not in seen_ids:
                    errors.append(f"{wid}: {kind} #{i} unknown unit_id {uid!r}")
                for k in ("lb_start", "lb_end"):
                    val = entry.get(k)
                    if val is not None and (not isinstance(val, str) or not LB_RE.match(val)):
                        errors.append(f"{wid}: {kind} #{i} invalid {k} {val!r}")
                if entry.get("lb_start") and entry.get("lb_end") and entry["lb_start"] > entry["lb_end"]:
                    lb_anomalies.append(f"{wid}/{kind}#{i} ({entry['lb_start']}..{entry['lb_end']})")
    stats = w.get("stats", {})
    if stats.get("units") != len(units):
        errors.append(f"{wid}: stats.units mismatch")
    if stats.get("characters") != sum(len(u.get("normalized", "")) for u in units):
        errors.append(f"{wid}: stats.characters mismatch")
    if stats.get("juans") != len(juans):
        errors.append(f"{wid}: stats.juans mismatch")
    if schema == "chanwiki.work.v2":
        if stats.get("notes") != len(notes):
            errors.append(f"{wid}: stats.notes mismatch")
        if stats.get("variants") != len(variants):
            errors.append(f"{wid}: stats.variants mismatch")
    return errors, {
        "units": len(units),
        "characters": stats.get("characters", 0),
        "rule": expected_rule,
    }


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    revision = manifest["source"]["revision"]
    release_date = manifest["release_date"]
    included = {e["work_id"]: e for e in manifest["entries"] if e.get("included")}
    files = {p.stem: p for p in CORPUS.glob("*.json")}
    errors = []
    if set(files) != set(included):
        missing = sorted(set(included) - set(files))
        extra = sorted(set(files) - set(included))
        if missing:
            errors.append(f"missing corpus files: {missing[:10]}")
        if extra:
            errors.append(f"extra corpus files: {extra[:10]}")
    total_units = 0
    total_chars = 0
    lb_anomalies: list[str] = []
    rules_seen: dict[str, int] = {}
    for wid in sorted(included):
        if wid not in files:
            continue
        e = included[wid]
        w = json.loads(files[wid].read_text(encoding="utf-8"))
        work_errors, summary = validate_work(wid, e, w, revision, release_date, lb_anomalies)
        errors.extend(work_errors)
        if summary is None:
            continue
        total_units += summary["units"]
        total_chars += summary["characters"]
        if summary["rule"] is not None:
            rules_seen[summary["rule"]] = rules_seen.get(summary["rule"], 0) + 1
    if errors:
        print("CORPUS VALIDATION FAILED", file=sys.stderr)
        for x in errors[:60]:
            print(" -", x, file=sys.stderr)
        print(f"({len(errors)} total errors)", file=sys.stderr)
        return 1
    rule_summary = ", ".join(f"{r}={n}" for r, n in sorted(rules_seen.items()))
    print(
        f"OK corpus: {len(included)} works | {total_units} units | {total_chars} CJK chars | "
        f"digests and provenance verified ({rule_summary})"
    )
    if lb_anomalies:
        print(f"note: {len(lb_anomalies)} unit(s) have non-lexical lb order preserved from witness: {lb_anomalies[:3]}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
