#!/usr/bin/env python3
"""Derive the structured CBETA attribution layer from committed manifest bylines
and the pinned CBETA metadata work-info records.

The CBETA metadata files are not committed to this repository. Fetch the two
pinned `work-info/T.json` and `work-info/X.json` files (commit recorded below)
into a local directory and run:

  python3 scripts/build_attributions.py --metadata-dir ~/.cache/chanwiki/cbeta-meta

The output is deterministic (`data/curated/attributions.json`): same manifest
bylines + same metadata revision -> byte-identical JSON. The generator preserves
each byline verbatim (null when CBETA records none), keeps authority ids and
names from the metadata, and maps Chinese role tokens onto the controlled role
vocabulary. Anything not mechanically matched is left without an authority id
or listed under `unmatched_cbeta_contributors`; modern translations are never
part of this layer.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
OUT = ROOT / "data" / "curated" / "attributions.json"
SCHEMA = "chanwiki.curated_attributions.v1"
METADATA_COMMIT = "f111a72885a27656ebf033684279b13a2295338a"
METADATA_BASE = f"https://raw.githubusercontent.com/DILA-edu/cbeta-metadata/{METADATA_COMMIT}/work-info/"
METADATA_FILES = {
    "T.json": "2deb0a4bac7a8eadfee7d0d822360121617bbc0eb4d3ee47eeb0bc1beee8f2c6",
    "X.json": "25d0cc049e89fa251b69cc64a5083589c5074fc46a53077816eac2bfb320d278",
}
VERIFIED_DATE = "2026-12-16"
ACCESSED_UTC = "2026-12-16T02:34:56Z"

CONTROLLED_ROLES = [
    "translator",
    "compiler",
    "recorder",
    "editor",
    "author",
    "commentator",
    "verifier",
]

# Raw CBETA byline role tokens -> controlled role vocabulary. Original tokens are
# preserved verbatim on every contribution as `raw_role`.
ROLE_MAP = {
    # translation
    "傳譯": "translator",
    "譯": "translator",
    # compilation
    "編": "compiler",
    "集": "compiler",
    "輯": "compiler",
    "纂": "compiler",
    "編集": "compiler",
    "續集": "compiler",
    "彙集": "compiler",
    "彙編": "compiler",
    "重集": "compiler",
    "補輯": "compiler",
    "撰輯": "compiler",
    "集錄": "compiler",
    "集梓": "compiler",
    "重續": "compiler",
    "補": "compiler",
    "御選": "compiler",
    # recording
    "錄": "recorder",
    "隨錄": "recorder",
    "記": "recorder",
    # editing
    "編輯": "editor",
    "編次": "editor",
    "編修": "editor",
    "編定": "editor",
    "重編": "editor",
    "編纂": "editor",
    "編校": "editor",
    "編正": "editor",
    "重校編集": "editor",
    # authorship / dialogue
    "撰": "author",
    "述": "author",
    "著": "author",
    "作": "author",
    "說": "author",
    "略說": "author",
    "敘述": "author",
    "問": "author",
    "答": "author",
    "設問": "author",
    "仰答": "author",
    "表": "author",
    # commentary / verse commentary
    "評唱": "commentator",
    "頌古": "commentator",
    "拈古": "commentator",
    "擊節": "commentator",
    "註": "commentator",
    "注": "commentator",
    "釋": "commentator",
    "繼頌": "commentator",
    "並著語": "commentator",
    "拈別": "commentator",
    "下語寄言": "commentator",
    # collation
    "校": "verifier",
    "校勘": "verifier",
    "較定": "verifier",
}
ROLE_TOKENS = sorted(ROLE_MAP, key=len, reverse=True)
DYNASTIES = {
    "唐", "宋", "元", "明", "清", "高麗", "朝鮮", "日本", "梁", "金", "隋",
    "北天竺", "後魏", "漢", "晉", "陳", "齊", "周", "新羅", "百濟", "高句麗",
}
# Name variants normalized to the CBETA authority entry of the same person.
# These are the only non-mechanical byline->authority name matches; each is
# recorded on the contribution with authority_match="normalized_variant".
NAME_NORMALIZATIONS = {
    ("t47n1993", "惠泉"): ("九頂慧泉", "byline 惠泉 vs authority 九頂慧泉 (variant character)"),
    ("t48n2019a", "知訥"): ("普照", "byline 知訥 vs authority 普照 (report 2026-12-16 normalization)"),
    ("t48n2019b", "知訥"): ("普照", "byline 知訥 vs authority 普照 (report 2026-12-16 normalization)"),
    ("t48n2020", "知訥"): ("普照", "byline 知訥 vs authority 普照 (report 2026-12-16 normalization)"),
    ("t48n2025", "德煇"): ("德輝", "byline 德煇 vs authority 德輝 (variant character)"),
    ("x68n1319", "世宗皇帝"): ("清世宗", "byline 世宗皇帝 vs authority 清世宗 (dynastic title)"),
}
# Works whose byline is a traditional ascription rather than a settled
# historical authorship claim. The byline is preserved; the site labels it.
TRADITIONAL_ATTRIBUTION_WORKS = {
    "t48n2010": "Witness byline 隋 僧璨作 — traditional attribution to Sengcan; historical authorship is not asserted.",
    "x63n1217": "Witness byline 梁 菩提達磨說 — traditional attribution to Bodhidharma; historical authorship is not asserted.",
    "x63n1218": "Witness byline 梁 菩提達磨述 — traditional attribution to Bodhidharma; historical authorship is not asserted.",
    "x63n1219": "Witness byline 梁 菩提達磨述 — traditional attribution to Bodhidharma; historical authorship is not asserted.",
    "x63n1220": "Witness byline 梁 菩提達磨述 — traditional attribution to Bodhidharma; historical authorship is not asserted.",
}
WORK_NOTES = {
    "t48n2007": "Edition/witness byline 唐 法海集; kept separate from T48n2008 (元 宗寶編), never merged.",
    "t48n2008": "Edition/witness byline 元 宗寶編; kept separate from T48n2007 (唐 法海集), never merged.",
    "x63n1222": "Explicit translation team in the witness byline: 覺愛 略說, 明恂 隨錄, 慧智 傳譯.",
}


def split_role(token: str, known_names: set[str] | None = None):
    """Return (name_or_None, [raw_role, ...]) for one byline token.

    Two bylines carry adjacent role tokens (e.g. 宗杲集並著語 = 集 + 並著語,
    徐昌治編述 = 編 + 述); strip additional trailing role tokens only while the
    remainder is not already a known CBETA contributor name.
    """
    known_names = known_names or set()
    m = re.match(r"^([^()]+)\(([^()]+)\)$", token)
    if m:
        return m.group(1), [m.group(2)]
    if token.startswith("等"):
        rest = token[1:]
        if rest in ROLE_MAP:
            return None, [rest]
    if token in ROLE_MAP:
        return None, [token]
    roles: list[str] = []
    rest = token
    while True:
        matched = None
        for role in ROLE_TOKENS:
            if rest.endswith(role) and len(rest) > len(role):
                matched = role
                break
        if matched is None:
            break
        prefix = rest[: -len(matched)]
        if prefix.endswith("等"):
            prefix = prefix[:-1]
        roles.append(matched)
        if prefix in known_names:
            rest = prefix
            break
        rest = prefix
        if rest in known_names or not any(rest.endswith(r) and len(rest) > len(r) for r in ROLE_TOKENS):
            break
    if roles:
        roles.reverse()
        return rest, roles
    return token, []


def parse_byline(byline: str, known_names: set[str] | None = None) -> tuple[list[dict], list[str]]:
    if not byline:
        return [], []
    contributions: list[dict] = []
    pending: list[tuple[str, str | None]] = []
    pending_group: str | None = None
    dynasty: str | None = None
    unattributed_roles: list[str] = []

    def emit(name: str, raw_roles: list[str], group: str | None) -> None:
        if not raw_roles:
            contributions.append(
                {
                    "name": name,
                    "role": None,
                    "raw_role": None,
                    "dynasty": dynasty,
                    "group": group,
                }
            )
            return
        for raw_role in raw_roles:
            role = ROLE_MAP.get(raw_role)
            if role is None:
                raise ValueError(f"unmapped byline role token {raw_role!r}")
            contributions.append(
                {
                    "name": name,
                    "role": role,
                    "raw_role": raw_role,
                    "dynasty": dynasty,
                    "group": group,
                }
            )

    for raw in re.split(r"[．、,　\s]+", byline.strip()):
        if not raw:
            continue
        tok = raw
        m = re.match(r"^\(([^)]+)\)(.*)$", tok)
        if m:
            pending_group = m.group(1)
            tok = m.group(2)
            if not tok:
                continue
        if tok in DYNASTIES:
            dynasty = tok
            continue
        name, raw_roles = split_role(tok, known_names or set())
        if name is None:
            if not raw_roles:
                raise ValueError(f"unparsed byline token {raw!r}")
            if not pending:
                unattributed_roles.extend(raw_roles)
                continue
            for pname, pgroup in pending:
                emit(pname, raw_roles, pgroup)
            pending = []
            pending_group = None
        elif raw_roles:
            for pname, pgroup in pending:
                emit(pname, raw_roles, pgroup)
            pending = []
            emit(name, raw_roles, pending_group)
            pending_group = None
        else:
            pending.append((name, pending_group))
    for pname, pgroup in pending:
        emit(pname, [], pgroup)
    return contributions, unattributed_roles


def match_authority(work_id: str, name: str, contributors: list[dict]):
    names = [(c.get("name"), c.get("id")) for c in contributors if c.get("name")]
    norm = NAME_NORMALIZATIONS.get((work_id, name))
    if norm:
        wanted, note = norm
        for cname, cid in names:
            if cname == wanted:
                return cname, cid, "normalized_variant", note
        return None, None, "unmatched", None
    for cname, cid in names:
        if cname == name:
            return cname, cid, "exact", None
    # Conservative containment match (e.g. 語風圓信 -> 圓信, 僧璨 -> 鑑智僧璨).
    candidates = [
        (cname, cid)
        for cname, cid in names
        if cname
        and name
        and (
            cname.endswith(name)
            or name.endswith(cname)
            or cname.startswith(name)
            or name.startswith(cname)
        )
    ]
    if len(candidates) == 1:
        cname, cid = candidates[0]
        return cname, cid, "contained", f"byline name {name} matched to authority name {cname}"
    return None, None, "unmatched", None


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--metadata-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()

    metadata: dict[str, dict] = {}
    for fname, want_sha in METADATA_FILES.items():
        path = args.metadata_dir / fname
        if not path.exists():
            print(f"missing metadata file: {path}", file=sys.stderr)
            return 2
        got_sha = sha256_file(path)
        if got_sha != want_sha:
            print(f"{fname}: sha256 {got_sha} != pinned {want_sha}", file=sys.stderr)
            return 2
        metadata.update(json.loads(path.read_text(encoding="utf-8")))

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    entries = [e for e in manifest["entries"] if e.get("included")]
    works = []
    role_counts: dict[str, int] = {}
    blank = 0
    unmatched_authority = 0
    unmatched_byline = 0
    with_byline = 0
    for e in entries:
        wid = e["work_id"]
        byline = (e.get("author") or "").strip() or None
        meta = metadata.get(e["cbeta_meta_id"])
        if meta is None:
            print(f"{wid}: no CBETA metadata entry {e['cbeta_meta_id']}", file=sys.stderr)
            return 2
        meta_byline = (meta.get("byline") or "").replace("\u3000", " ").strip() or None
        if meta_byline != byline:
            print(f"{wid}: manifest byline {byline!r} != metadata byline {meta_byline!r}", file=sys.stderr)
            return 2
        if byline is None:
            blank += 1
        else:
            with_byline += 1
        raw_contributors = meta.get("contributors") or []
        known_names = {c.get("name") for c in raw_contributors if c.get("name")}
        parsed, unattributed_roles = parse_byline(byline or "", known_names)
        contributions = []
        matched_cnames: set[str] = set()
        for item in parsed:
            aname, aid, match, match_note = match_authority(wid, item["name"], raw_contributors)
            contrib = {
                "name": item["name"],
                "role": item["role"],
                "raw_role": item["raw_role"],
                "dynasty": item["dynasty"],
                "group": item["group"],
                "authority_name": aname,
                "authority_id": aid,
                "authority_match": match,
            }
            if match_note:
                contrib["authority_match_note"] = match_note
            if item["role"]:
                role_counts[item["role"]] = role_counts.get(item["role"], 0) + 1
            if match == "unmatched":
                unmatched_byline += 1
            else:
                matched_cnames.add(aname)
            contributions.append(contrib)
        unmatched_c = [
            {"name": c.get("name"), "authority_id": c.get("id")}
            for c in raw_contributors
            if c.get("name") and c.get("name") not in matched_cnames
        ]
        unmatched_authority += len(unmatched_c)
        rec = {
            "work_id": wid,
            "cbeta_id": e["cbeta_id"],
            "cbeta_meta_id": e["cbeta_meta_id"],
            "title": e["title"],
            "byline": byline,
            "blank_byline": byline is None,
            "contributors": contributions,
            "unmatched_cbeta_contributors": unmatched_c,
            "witness_attribution_only": wid in TRADITIONAL_ATTRIBUTION_WORKS,
        }
        if unattributed_roles:
            rec["unattributed_byline_roles"] = unattributed_roles
        notes = []
        if wid in TRADITIONAL_ATTRIBUTION_WORKS:
            notes.append(TRADITIONAL_ATTRIBUTION_WORKS[wid])
        if wid in WORK_NOTES:
            notes.append(WORK_NOTES[wid])
        if notes:
            rec["notes"] = notes
        works.append(rec)

    doc = {
        "schema": SCHEMA,
        "verified_date": VERIFIED_DATE,
        "accessed_utc": ACCESSED_UTC,
        "source": {
            "manifest": "data/manifest/cbeta_chan_manifest.json",
            "metadata_repository": "https://github.com/DILA-edu/cbeta-metadata",
            "metadata_commit": METADATA_COMMIT,
            "metadata_files": [
                {"name": fname, "url": METADATA_BASE + fname, "sha256": want}
                for fname, want in METADATA_FILES.items()
            ],
            "metadata_license": "MIT (DILA, 2016) for the cbeta-metadata repository; CBETA witness text/header availability and attribution terms remain with the witness XML.",
            "note": "Structured attribution is factual metadata derived transparently from the committed manifest bylines and pinned CBETA work-info contributors. Bylines are preserved verbatim (null when absent); authority ids are attached only on exact/contained/normalized name matches. Modern translations are deliberately kept out of this layer (deferred bibliography milestone).",
        },
        "role_vocabulary": CONTROLLED_ROLES,
        "role_map": {k: ROLE_MAP[k] for k in sorted(ROLE_MAP)},
        "name_normalizations": [
            {"work_id": wid, "byline_name": name, "authority_name": wanted, "note": note}
            for (wid, name), (wanted, note) in sorted(NAME_NORMALIZATIONS.items())
        ],
        "counts": {
            "works": len(works),
            "with_byline": with_byline,
            "blank_byline": blank,
            "contributions": sum(len(w["contributors"]) for w in works),
            "roles": {role: role_counts.get(role, 0) for role in CONTROLLED_ROLES},
            "unmatched_byline_names": unmatched_byline,
            "unmatched_cbeta_contributors": unmatched_authority,
        },
        "works": works,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(
        f"OK attributions: {len(works)} works | bylines={with_byline} blank={blank} | "
        f"contributions={doc['counts']['contributions']} | unmatched byline names={unmatched_byline}, "
        f"unmatched CBETA contributors={unmatched_authority} -> {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
