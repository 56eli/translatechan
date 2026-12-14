#!/usr/bin/env python3
"""Validate the dated CBETA Chan manifest."""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX40 = re.compile(r"^[0-9a-f]{40}$")
WORK_RE = re.compile(r"^(T47|T48|T51|X).*$")


def main() -> int:
    m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    errors = []
    if m.get("schema") != "chanwiki.manifest.v1":
        errors.append("bad schema")
    src = m.get("source", {})
    if not HEX40.match(src.get("revision", "")):
        errors.append("source.revision must be a 40-char git sha")
    if not src.get("owner_directive_utc") or not src.get("owner_directive"):
        errors.append("owner directive record missing")
    entries = m.get("entries", [])
    if not entries:
        errors.append("empty manifest")
    seen_ids = set()
    seen_paths = set()
    included = 0
    excluded = 0
    pending = 0
    for e in entries:
        cid = e.get("cbeta_id", "")
        wid = e.get("work_id", "")
        if not WORK_RE.match(cid):
            errors.append(f"{cid}: not in T47/T48/T51/X scope")
        if wid != cid.lower():
            errors.append(f"{wid}: work_id != lowercase cbeta_id")
        if wid in seen_ids:
            errors.append(f"duplicate work_id {wid}")
        seen_ids.add(wid)
        if e.get("path") in seen_paths:
            errors.append(f"duplicate path {e.get('path')}")
        seen_paths.add(e.get("path"))
        if not e.get("reason") or not e.get("reason_date"):
            errors.append(f"{cid}: missing dated reason")
        if e.get("decision") == "include":
            if not e.get("included"):
                errors.append(f"{cid}: decision include but included=false")
            if not HEX64.match(e.get("source_sha256", "")):
                errors.append(f"{cid}: missing/invalid source_sha256")
            if "source_url" not in e:
                errors.append(f"{cid}: missing source_url")
            if e.get("owner_ruling_required"):
                errors.append(f"{cid}: included work still marked owner_ruling_required")
            included += 1
        elif e.get("decision") == "exclude":
            if e.get("included"):
                errors.append(f"{cid}: decision exclude but included=true")
            excluded += 1
        elif e.get("decision") == "pending_owner_ruling":
            if e.get("included"):
                errors.append(f"{cid}: pending item must not be included")
            pending += 1
        else:
            errors.append(f"{cid}: unknown decision {e.get('decision')}")
    counts = m.get("counts", {})
    expected = {
        "total": len(entries),
        "included": included,
        "excluded": excluded,
        "pending_owner_ruling": pending,
        "included_source_bytes": sum(e.get("source_size", 0) for e in entries if e.get("included")),
    }
    for k, v in expected.items():
        if counts.get(k) != v:
            errors.append(f"counts.{k}: {counts.get(k)} != {v}")
    if pending:
        errors.append(f"{pending} work(s) still pending owner ruling")
    if errors:
        print("MANIFEST VALIDATION FAILED", file=sys.stderr)
        for x in errors[:50]:
            print(" -", x, file=sys.stderr)
        return 1
    by_canon = Counter(e["canon"] for e in entries if e["included"])
    print(
        f"OK manifest: {len(entries)} entries | included={included} ({dict(by_canon)}) | "
        f"excluded={excluded} | pending={pending} | source={expected['included_source_bytes'] / 1e6:.1f} MB"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
