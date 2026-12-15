#!/usr/bin/env python3
"""Mechanically extract CBETA TEI P5 witnesses into per-work corpus JSON.

The witness XML is not stored in this repository. Fetch it first with
scripts/fetch_upstream.py (or pass --xml-cache). Extraction is deterministic:
same witness + pinned revision + extraction rule -> byte-identical JSON.

Unit model (extraction rule chanwiki.extract.v2):
  * CBETA structural headings (head / mulu / cb:jhead) set the current heading;
    they are attached to the next body unit and recorded in the work's headings.
  * Body blocks (p, lg, byline, and leaf list items / dialogue speeches) become
    units in document order. No hand segmentation or speaker invention.
  * Each unit carries clean display text, a normalized CJK-only form, a primary
    witness lb range (start/end), and a sha256 digest.
  * Apparatus notes (note) and variant readings (app/rdg) are captured separately
    in work-level notes/variants arrays with unit_id and primary lb locators.
    They never enter clean display text, normalized search text, or unit digests.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
EXTRACTION_RULE = "chanwiki.extract.v2"
TEI = "http://www.tei-c.org/ns/1.0"
CB = "http://www.cbeta.org/ns/1.0"

INLINE_SKIP = {"note", "rdg", "charProp", "mapping", "localName"}
BLOCK_EMIT = {"p", "lg", "byline"}
CONTAINER = {"div", "list", "item", "dialog", "sp", "table", "row", "entry", "ab", "seg", "s"}
HEADING_TAGS = {"head", "mulu", "jhead"}

CJK_RE = re.compile(
    "[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3007"
    "\U00020000-\U0002fa1f]"
)
LB_RE = re.compile(r"^\d{4}[a-z]\d{2}$")
WS_RE = re.compile(r"[ \t\r\n\u3000]+")


def local(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_cjk(text: str) -> str:
    return "".join(ch for ch in text if CJK_RE.match(ch))


def attr(el, name: str, ns: str | None = None) -> str | None:
    if ns:
        return el.get(f"{{{ns}}}{name}")
    return el.get(name)


def clean_inline(text: str) -> str:
    return WS_RE.sub("", text)


def extract_text(el, *, verse: bool = False) -> str:
    """Extract clean body display text, dropping apparatus notes and rdg."""
    tag = local(el.tag)
    if tag in INLINE_SKIP:
        return ""
    if tag == "caesura":
        return "\n" if verse else ""
    if tag == "space":
        return " "
    if tag == "l":
        return extract_text_inner(el, verse=True) + "\n"
    if tag == "g":
        return "".join(el.itertext())
    if tag in ("lb", "pb", "anchor", "milestone"):
        return ""
    out = []
    if el.text:
        out.append(el.text)
    for child in el:
        out.append(extract_text(child, verse=verse))
        if child.tail:
            out.append(child.tail)
    return "".join(out)


def extract_text_inner(el, *, verse: bool = False) -> str:
    out = []
    if el.text:
        out.append(el.text)
    for child in el:
        out.append(extract_text(child, verse=verse))
        if child.tail:
            out.append(child.tail)
    return "".join(out)


def format_display(raw: str, *, verse: bool) -> str:
    if verse:
        lines = [clean_inline(part) for part in raw.split("\n")]
        lines = [ln for ln in lines if ln]
        return "\n".join(lines)
    return clean_inline(raw)


class Extractor:
    def __init__(self, entry: dict, canonical_ed: str):
        self.entry = entry
        self.canonical_ed = canonical_ed
        self.primary_ed = "T" if entry["canon"] == "T" else "X"
        self.units: list[dict] = []
        self.headings: list[dict] = []
        self.notes: list[dict] = []
        self.variants: list[dict] = []
        self.juan = "1"
        self.heading = ""
        self.last_lb: str | None = None
        self.seen_primary_lb = False
        self.lb_first: str | None = None
        self.lb_last: str | None = None
        self.anchors: list[dict] = []
        self.anchor_by_id: dict[str, dict] = {}

    def record_anchor(self, el, unit_id: str | None = None):
        aid = el.get("{http://www.w3.org/XML/1998/namespace}id")
        if not aid:
            return
        rec = {"id": aid, "lb": self.last_lb, "unit_id": unit_id}
        self.anchors.append(rec)
        self.anchor_by_id[aid] = rec

    def stamp_anchors(self, start: int, unit_id: str | None):
        for rec in self.anchors[start:]:
            if rec["unit_id"] is None:
                rec["unit_id"] = unit_id

    def on_lb(self, el):
        n = (el.get("n") or "").strip()
        ed = (el.get("ed") or "").strip()
        if not n or not LB_RE.match(n):
            return
        if ed == self.primary_ed or (not self.seen_primary_lb and ed == ""):
            self.last_lb = n
            if not self.seen_primary_lb:
                self.lb_first = n
                self.seen_primary_lb = True
            self.lb_last = n
        elif not self.seen_primary_lb:
            # Keep track only if the work has no canonical-edition lb at all.
            self.last_lb = self.last_lb or n

    def scan_inline_lb(self, el):
        for sub in el.iter():
            if local(sub.tag) == "lb":
                self.on_lb(sub)

    def heading_text(self, el) -> str:
        raw = extract_text(el, verse=False)
        return clean_inline(raw)

    def ensure_primary_lb_seen(self):
        """If a work never uses its canon edition label, accept any lb."""
        if not self.seen_primary_lb and self.last_lb:
            self.lb_first = self.last_lb
            self.seen_primary_lb = True
            self.lb_last = self.last_lb

    def add_unit(self, kind: str, text: str, lb_start: str | None, lb_end: str | None) -> str | None:
        text = text.strip()
        if not text:
            return None
        norm = normalize_cjk(text)
        if not norm:
            return None
        idx = len(self.units) + 1
        unit = {
            "id": f"u{idx:06d}",
            "type": kind,
            "juan": self.juan,
            "heading": self.heading,
            "text": text,
            "normalized": norm,
            "lb_start": lb_start,
            "lb_end": lb_end,
        }
        unit["digest"] = sha256_text(
            json.dumps(
                {k: unit[k] for k in ("id", "type", "juan", "heading", "text", "normalized", "lb_start", "lb_end")},
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
        )
        self.units.append(unit)
        return unit["id"]

    def apparatus_text(self, el) -> str:
        return format_display(extract_text_inner(el, verse=False), verse=False)

    def make_note(self, el, unit_id, lb_start, lb_end) -> dict | None:
        text = self.apparatus_text(el)
        if not text:
            return None
        place = (el.get("place") or "").strip() or None
        n = (el.get("n") or "").strip() or None
        return {
            "unit_id": unit_id,
            "text": text,
            "place": place,
            "n": n,
            "lb_start": lb_start,
            "lb_end": lb_end,
        }

    def make_variant(self, lemma: str, rdg, unit_id, lb_start, lb_end) -> dict | None:
        reading = self.apparatus_text(rdg)
        if not reading:
            return None
        witness = (rdg.get("wit") or "").strip() or None
        return {
            "unit_id": unit_id,
            "lemma": lemma,
            "reading": reading,
            "witness": witness,
            "lb_start": lb_start,
            "lb_end": lb_end,
        }

    def app_entries(self, el, unit_id, lb_start, lb_end) -> list[dict]:
        lemma_el = None
        for sub in el.iter():
            if sub is not el and local(sub.tag) == "lem":
                lemma_el = sub
                break
        lemma = self.apparatus_text(lemma_el) if lemma_el is not None else ""
        out = []
        for child in el:
            if local(child.tag) != "rdg":
                continue
            entry = self.make_variant(lemma, child, unit_id, lb_start, lb_end)
            if entry:
                out.append(entry)
        return out

    def scan_apparatus(self, el, *, track_lb: bool = True) -> list[tuple[str, dict]]:
        """Scan a block in document order: optionally update lb state and collect apparatus."""
        found: list[tuple[str, dict]] = []

        def visit(node, in_app: bool, in_note: bool):
            for child in node:
                tag = local(child.tag)
                if tag == "lb":
                    if track_lb:
                        self.on_lb(child)
                elif tag == "anchor":
                    self.record_anchor(child)
                elif tag == "note":
                    if in_note:
                        visit(child, in_app, True)
                        continue
                    start = self.last_lb
                    visit(child, True, True)
                    end = self.last_lb
                    entry = self.make_note(child, None, start, end)
                    if entry:
                        found.append(("note", entry))
                elif tag == "app":
                    if in_app:
                        visit(child, True, in_note)
                        continue
                    start = self.last_lb
                    visit(child, True, in_note)
                    end = self.last_lb
                    for entry in self.app_entries(child, None, start, end):
                        found.append(("variant", entry))
                elif tag == "rdg":
                    if in_app:
                        visit(child, True, in_note)
                        continue
                    start = self.last_lb
                    visit(child, True, in_note)
                    end = self.last_lb
                    entry = self.make_variant("", child, None, start, end)
                    if entry:
                        found.append(("variant", entry))
                else:
                    visit(child, in_app, in_note)

        visit(el, False, False)
        return found

    def attach_apparatus(self, uid: str | None, found: list[tuple[str, dict]],
                         lb_start: str | None, lb_end: str | None):
        for kind, entry in found:
            entry["unit_id"] = uid
            if entry["lb_start"] is None:
                entry["lb_start"] = lb_start if lb_start is not None else entry["lb_end"]
            if entry["lb_end"] is None:
                entry["lb_end"] = lb_end if lb_end is not None else entry["lb_start"]
            if kind == "note":
                self.notes.append(entry)
            else:
                self.variants.append(entry)

    def apparatus_anchor(self, ref: str | None) -> dict | None:
        if not ref:
            return None
        aid = ref[1:] if ref.startswith("#") else ref
        return self.anchor_by_id.get(aid)

    def record_anchors_in(self, el):
        for sub in el.iter():
            if local(sub.tag) == "anchor":
                self.record_anchor(sub)

    def app_notes(self, el, unit_id, lb_start, lb_end) -> list[dict]:
        out: list[dict] = []

        def visit(node, in_note: bool):
            for child in node:
                if local(child.tag) == "note":
                    if in_note:
                        visit(child, True)
                        continue
                    entry = self.make_note(child, unit_id, lb_start, lb_end)
                    if entry:
                        out.append(entry)
                    visit(child, True)
                else:
                    visit(child, in_note)

        visit(el, False)
        return out

    def add_back_app(self, el):
        from_rec = self.apparatus_anchor(el.get("from"))
        to_rec = self.apparatus_anchor(el.get("to"))
        unit_id = None
        if from_rec and from_rec["unit_id"] is not None:
            unit_id = from_rec["unit_id"]
        elif to_rec and to_rec["unit_id"] is not None:
            unit_id = to_rec["unit_id"]
        lb_start = from_rec["lb"] if from_rec else None
        lb_end = to_rec["lb"] if to_rec else lb_start
        if lb_start is None:
            lb_start = lb_end
        if lb_end is None:
            lb_end = lb_start
        for entry in self.app_entries(el, unit_id, lb_start, lb_end):
            self.variants.append(entry)
        self.notes.extend(self.app_notes(el, unit_id, lb_start, lb_end))

    def walk_apparatus_div(self, el):
        for child in el:
            tag = local(child.tag)
            if tag == "app":
                self.add_back_app(child)
            elif tag == "rdg":
                from_rec = self.apparatus_anchor(child.get("from"))
                to_rec = self.apparatus_anchor(child.get("to"))
                uid = from_rec["unit_id"] if from_rec else (to_rec["unit_id"] if to_rec else None)
                lb_start = from_rec["lb"] if from_rec else (to_rec["lb"] if to_rec else None)
                lb_end = to_rec["lb"] if to_rec else lb_start
                if lb_start is None:
                    lb_start = lb_end
                if lb_end is None:
                    lb_end = lb_start
                entry = self.make_variant("", child, uid, lb_start, lb_end)
                if entry:
                    self.variants.append(entry)
            elif tag == "note":
                rec = self.apparatus_anchor(child.get("target"))
                uid = rec["unit_id"] if rec else None
                lb = rec["lb"] if rec else None
                entry = self.make_note(child, uid, lb, lb)
                if entry:
                    self.notes.append(entry)
            else:
                self.walk_apparatus_div(child)

    def walk_back(self, back):
        """Capture structured CBETA apparatus (<app>/<rdg>/<note>) from <back>."""
        for div in back:
            if local(div.tag) == "div" and (div.get("type") or "") == "apparatus":
                self.walk_apparatus_div(div)

    def emit_apparatus(self, el) -> list[tuple[str, dict]]:
        """Capture apparatus that appears outside an emitted body block."""
        self.record_anchors_in(el)
        tag = local(el.tag)
        found: list[tuple[str, dict]] = []
        if tag == "note":
            entry = self.make_note(el, None, self.last_lb, self.last_lb)
            if entry:
                found.append(("note", entry))
        elif tag == "rdg":
            entry = self.make_variant("", el, None, self.last_lb, self.last_lb)
            if entry:
                found.append(("variant", entry))
        elif tag == "app":
            for entry in self.app_entries(el, None, self.last_lb, self.last_lb):
                found.append(("variant", entry))
        self.attach_apparatus(None, found, self.last_lb, self.last_lb)

    def has_emit_descendant(self, el) -> bool:
        for sub in el.iter():
            if sub is el:
                continue
            if local(sub.tag) in BLOCK_EMIT or local(sub.tag) == "item":
                return True
        return False

    def walk(self, el):
        tag = local(el.tag)
        if tag == "note":
            self.emit_apparatus(el)
            return
        if tag == "rdg":
            self.emit_apparatus(el)
            return
        if tag == "app":
            self.emit_apparatus(el)
            for c in el:
                if local(c.tag) not in ("rdg", "note"):
                    self.walk(c)
            return
        if tag in INLINE_SKIP:
            return
        if tag == "milestone":
            if (el.get("unit") or "") == "juan" and el.get("n"):
                n = el.get("n").strip()
                self.juan = str(int(n)) if n.isdigit() else n
            return
        if tag == "lb":
            self.on_lb(el)
            return
        if tag == "anchor":
            self.record_anchor(el)
            return
        if tag == "pb":
            return
        if tag == "juan":
            n = (el.get("n") or "").strip()
            if n:
                self.juan = str(int(n)) if n.isdigit() else n
            for c in el:
                self.walk(c)
            return
        if tag in HEADING_TAGS:
            txt = self.heading_text(el)
            found = self.scan_apparatus(el, track_lb=False)
            if found:
                self.attach_apparatus(None, found, self.last_lb, self.last_lb)
            if txt:
                self.ensure_primary_lb_seen()
                heading_lb = self.last_lb
                self.heading = txt
                # CBETA often repeats the same title as both mulu and head;
                # keep one structural heading entry for display/navigation.
                if not (
                    self.headings
                    and self.headings[-1]["text"] == txt
                    and self.headings[-1]["juan"] == self.juan
                ):
                    self.headings.append(
                        {"text": txt, "juan": self.juan, "lb": heading_lb}
                    )
            return
        if tag == "p":
            # p is a leaf body block; collect primary lb position within it.
            start = self.last_lb
            a0 = len(self.anchors)
            found = self.scan_apparatus(el)
            end = self.last_lb
            self.ensure_primary_lb_seen()
            uid = self.add_unit(
                "paragraph",
                format_display(extract_text(el, verse=False), verse=False),
                start,
                end,
            )
            self.stamp_anchors(a0, uid)
            self.attach_apparatus(uid, found, start, end)
            return
        if tag == "lg":
            start = self.last_lb
            a0 = len(self.anchors)
            found = self.scan_apparatus(el)
            end = self.last_lb
            self.ensure_primary_lb_seen()
            raw = extract_text(el, verse=True)
            uid = self.add_unit("verse", format_display(raw, verse=True), start, end)
            self.stamp_anchors(a0, uid)
            self.attach_apparatus(uid, found, start, end)
            return
        if tag in ("byline", "sp", "item", "entry", "ab", "seg"):
            if not self.has_emit_descendant(el):
                start = self.last_lb
                a0 = len(self.anchors)
                found = self.scan_apparatus(el)
                end = self.last_lb
                self.ensure_primary_lb_seen()
                kind = {"byline": "byline", "sp": "speech", "item": "item", "entry": "entry"}.get(tag, "block")
                uid = self.add_unit(
                    kind,
                    format_display(extract_text(el, verse=False), verse=False),
                    start,
                    end,
                )
                self.stamp_anchors(a0, uid)
                self.attach_apparatus(uid, found, start, end)
                return
            for c in el:
                self.walk(c)
            return
        if tag in ("div", "list", "dialog", "table", "row", "body", "text", "back", "front"):
            for c in el:
                self.walk(c)
            return
        # Unknown container: recurse so no body text is silently lost.
        if len(el):
            for c in el:
                self.walk(c)
        elif el.text and el.text.strip():
            start = self.last_lb
            a0 = len(self.anchors)
            found = self.scan_apparatus(el)
            self.ensure_primary_lb_seen()
            uid = self.add_unit(
                "block",
                format_display(extract_text(el, verse=False), verse=False),
                start,
                self.last_lb,
            )
            self.stamp_anchors(a0, uid)
            self.attach_apparatus(uid, found, start, self.last_lb)


def extract_work(xml_path: Path, entry: dict) -> dict:
    root = ET.parse(xml_path).getroot()
    body = root.find(f".//{{{TEI}}}text/{{{TEI}}}body")
    if body is None:
        raise ValueError(f"{entry['cbeta_id']}: missing TEI body")
    ex = Extractor(entry, entry["canon"])
    ex.walk(body)
    ex.ensure_primary_lb_seen()
    back = root.find(f".//{{{TEI}}}text/{{{TEI}}}back")
    if back is not None:
        ex.walk_back(back)
    if not ex.units:
        raise ValueError(f"{entry['cbeta_id']}: no units extracted")
    provenance = {
        "witness": entry["cbeta_id"],
        "source_repository": "https://github.com/cbeta-org/xml-p5",
        "source_revision": entry["manifest_revision"],
        "source_path": entry["path"],
        "source_sha256": entry["source_sha256"],
        "extraction_rule": EXTRACTION_RULE,
        "extraction_date": entry["manifest_release_date"],
    }
    work = {
        "schema": "chanwiki.work.v2",
        "work_id": entry["work_id"],
        "cbeta_id": entry["cbeta_id"],
        "title": entry["title"],
        "author": entry["author"],
        "extent": entry["extent"],
        "canon": entry["canon"],
        "volume": entry["volume"],
        "category": entry["category"],
        "orig_category": entry["orig_category"],
        "dynasty": entry["dynasty"],
        "time_from": entry["time_from"],
        "time_to": entry["time_to"],
        "alt": entry["alt"],
        "inclusion_reason": entry["reason"],
        "reason_date": entry["reason_date"],
        "provenance": provenance,
        "stats": {
            "units": len(ex.units),
            "characters": sum(len(u["normalized"]) for u in ex.units),
            "juans": len({u["juan"] for u in ex.units}),
            "headings": len(ex.headings),
            "notes": len(ex.notes),
            "variants": len(ex.variants),
            "first_lb": ex.lb_first,
            "last_lb": ex.lb_last,
        },
        "headings": ex.headings,
        "notes": ex.notes,
        "variants": ex.variants,
        "units": ex.units,
    }
    canonical = json.dumps(work, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    work["digest"] = sha256_text(canonical)
    return work


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--xml-cache", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "corpus")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--check", action="store_true", help="verify existing output instead of writing")
    args = ap.parse_args()

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    revision = manifest["source"]["revision"]
    release_date = manifest["release_date"]
    entries = [e for e in manifest["entries"] if e.get("included")]
    if args.only:
        wanted = {w.lower() for w in args.only}
        entries = [e for e in entries if e["work_id"] in wanted]
    args.out.mkdir(parents=True, exist_ok=True)
    mismatches = 0
    for e in entries:
        entry = dict(e)
        entry["manifest_revision"] = revision
        entry["manifest_release_date"] = release_date
        xml_path = args.xml_cache / e["path"]
        if not xml_path.exists():
            print(f"missing witness: {xml_path}", file=sys.stderr)
            return 2
        work = extract_work(xml_path, entry)
        dest = args.out / f"{e['work_id']}.json"
        text = json.dumps(work, ensure_ascii=False, separators=(",", ":")) + "\n"
        if args.check:
            if not dest.exists() or dest.read_text(encoding="utf-8") != text:
                print(f"MISMATCH {e['work_id']}", file=sys.stderr)
                mismatches += 1
        else:
            dest.write_text(text, encoding="utf-8")
    if args.check:
        if mismatches:
            print(f"{mismatches} work(s) differ from fresh extraction", file=sys.stderr)
            return 1
        print(f"OK fresh extraction matches committed corpus for {len(entries)} works")
    else:
        print(f"extracted {len(entries)} works to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
