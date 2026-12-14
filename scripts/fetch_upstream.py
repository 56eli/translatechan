#!/usr/bin/env python3
"""Fetch the pinned CBETA XML P5 witnesses into a local cache.

The upstream XML is never committed to this repository. This script downloads
the exact pinned revision recorded in the manifest, verifies each file's
SHA-256 against the manifest, and refuses mismatches.

Usage:
  python3 scripts/fetch_upstream.py [--cache ~/.cache/chanwiki/cbeta-xml]
                                    [--only t48n2005 ...]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
DEFAULT_CACHE = Path.home() / ".cache" / "chanwiki" / "cbeta-xml"


def fetch_one(entry: dict, cache: Path, revision: str) -> tuple[str, str]:
    rel = entry["path"]
    dest = cache / rel
    want = entry["source_sha256"]
    if dest.exists():
        data = dest.read_bytes()
        got = hashlib.sha256(data).hexdigest()
        if got == want:
            return entry["cbeta_id"], "cached"
        # A corrupt/incomplete cache entry is re-fetched, never trusted.
    url = f"https://raw.githubusercontent.com/cbeta-org/xml-p5/{revision}/{rel}"
    last = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "chanwiki/1"})
            with urllib.request.urlopen(req, timeout=90) as r:
                data = r.read()
            got = hashlib.sha256(data).hexdigest()
            if got != want:
                raise RuntimeError(f"sha256 mismatch: got {got}, want {want}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
            return entry["cbeta_id"], "fetched"
        except Exception as exc:  # retry transient network/checksum errors
            last = exc
            time.sleep(1 + attempt * 2)
    raise RuntimeError(f"{entry['cbeta_id']} {url}: {last}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--only", nargs="*", help="lowercase work ids")
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    revision = manifest["source"]["revision"]
    entries = [e for e in manifest["entries"] if e.get("included")]
    if args.only:
        wanted = {w.lower() for w in args.only}
        entries = [e for e in entries if e["work_id"] in wanted]
        missing = wanted - {e["work_id"] for e in entries}
        if missing:
            print(f"unknown or excluded work ids: {sorted(missing)}", file=sys.stderr)
            return 2
    errors: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futs = {pool.submit(fetch_one, e, args.cache, revision): e for e in entries}
        for fut in concurrent.futures.as_completed(futs):
            try:
                cid, status = fut.result()
                print(f"{cid}: {status}")
            except Exception as exc:
                errors.append(str(exc))
                print(f"ERROR: {exc}", file=sys.stderr)
    if errors:
        print(f"{len(errors)} error(s)", file=sys.stderr)
        return 1
    print(f"OK {len(entries)} witness file(s) at revision {revision}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
