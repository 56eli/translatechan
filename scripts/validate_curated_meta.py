#!/usr/bin/env python3
"""Validate the structured attribution and curated lineage-source layers."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
CORPUS = ROOT / "data" / "corpus"
CURATED = ROOT / "data" / "curated"
ATTRS = CURATED / "attributions.json"
LINEAGE = CURATED / "lineage_sources.json"
MASTERS = CURATED / "masters.json"

ATTR_SCHEMA = "chanwiki.curated_attributions.v1"
LINEAGE_SCHEMA = "chanwiki.curated_lineage_sources.v1"
ROLE_VOCAB = ["translator", "compiler", "recorder", "editor", "author", "commentator", "verifier"]
AUTH_RE = re.compile(r"^A\d{6}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
WORK_ID_RE = re.compile(r"^[a-z0-9]+$")
LEGACY_KEYS = {"linji_yulu", "caoshan_benji", "wumenguan", "chuandenglong_full", "chuandenglu_full"}
CBETA_ONLINE = "https://cbetaonline.dila.edu.tw/zh/"


def main() -> int:
    errors: list[str] = []
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    included = {e["work_id"]: e for e in manifest["entries"] if e.get("included")}
    order = [e["work_id"] for e in manifest["entries"] if e.get("included")]
    masters = json.loads(MASTERS.read_text(encoding="utf-8"))
    master_by_id = {m["id"]: m for m in masters}

    attrs = json.loads(ATTRS.read_text(encoding="utf-8"))
    if attrs.get("schema") != ATTR_SCHEMA:
        errors.append(f"attributions: bad schema {attrs.get('schema')!r}")
    if not DATE_RE.match(attrs.get("verified_date", "")):
        errors.append("attributions: bad verified_date")
    if not UTC_RE.match(attrs.get("accessed_utc", "")):
        errors.append("attributions: bad accessed_utc")
    src = attrs.get("source", {})
    if src.get("metadata_commit") != manifest["source"].get("metadata_commit"):
        errors.append("attributions: metadata commit differs from manifest")
    if not isinstance(src.get("metadata_license"), str) or "MIT" not in src.get("metadata_license", ""):
        errors.append("attributions: missing MIT metadata licence note")
    if not src.get("metadata_files"):
        errors.append("attributions: missing metadata file records")
    for f in src.get("metadata_files") or []:
        if not f.get("url") or not re.match(r"^[0-9a-f]{64}$", f.get("sha256", "")):
            errors.append(f"attributions: bad metadata file record {f}")
    if attrs.get("role_vocabulary") != ROLE_VOCAB:
        errors.append("attributions: role_vocabulary differs from controlled vocabulary")
    role_map = attrs.get("role_map") or {}
    if not role_map:
        errors.append("attributions: missing role_map")
    for raw, role in role_map.items():
        if role not in ROLE_VOCAB:
            errors.append(f"attributions: role_map {raw!r} -> unknown role {role!r}")
    works = attrs.get("works") or []
    if [w.get("work_id") for w in works] != order:
        errors.append("attributions: works list does not match included manifest works/order")
    role_counts = {r: 0 for r in ROLE_VOCAB}
    total_contrib = 0
    with_byline = blank = unmatched_byline = unmatched_c = 0
    seen_works: set[str] = set()
    for w in works:
        wid = w.get("work_id")
        if wid in seen_works:
            errors.append(f"attributions: duplicate work {wid}")
        seen_works.add(wid)
        e = included.get(wid)
        if e is None:
            errors.append(f"attributions: non-included work {wid}")
            continue
        for field, expect in (("cbeta_id", e["cbeta_id"]), ("cbeta_meta_id", e["cbeta_meta_id"]), ("title", e["title"])):
            if w.get(field) != expect:
                errors.append(f"attributions {wid}: {field} mismatch")
        expected_byline = (e.get("author") or "").strip() or None
        if w.get("byline") != expected_byline:
            errors.append(f"attributions {wid}: byline differs from manifest author")
        if w.get("blank_byline") != (expected_byline is None):
            errors.append(f"attributions {wid}: blank_byline flag wrong")
        if expected_byline is None:
            blank += 1
            if w.get("contributors") or w.get("unmatched_cbeta_contributors"):
                errors.append(f"attributions {wid}: blank byline carries contributors")
        else:
            with_byline += 1
        if w.get("witness_attribution_only") and not w.get("notes"):
            errors.append(f"attributions {wid}: witness_attribution_only lacks explanatory note")
        for c in w.get("contributors") or []:
            total_contrib += 1
            if not c.get("name"):
                errors.append(f"attributions {wid}: contributor missing name")
            raw_role, role = c.get("raw_role"), c.get("role")
            if raw_role not in role_map:
                errors.append(f"attributions {wid}: raw_role {raw_role!r} not in role_map")
            elif role_map[raw_role] != role:
                errors.append(f"attributions {wid}: role {role!r} != role_map {role_map[raw_role]!r}")
            if role not in ROLE_VOCAB:
                errors.append(f"attributions {wid}: role {role!r} not controlled")
            else:
                role_counts[role] += 1
            if c.get("authority_id") is not None and not AUTH_RE.match(c["authority_id"]):
                errors.append(f"attributions {wid}: bad authority id {c.get('authority_id')!r}")
            if c.get("authority_match") not in ("exact", "contained", "normalized_variant", "unmatched"):
                errors.append(f"attributions {wid}: bad authority_match {c.get('authority_match')!r}")
            if c.get("authority_match") == "unmatched":
                unmatched_byline += 1
        for uc in w.get("unmatched_cbeta_contributors") or []:
            unmatched_c += 1
            if not uc.get("name"):
                errors.append(f"attributions {wid}: unmatched CBETA contributor missing name")
            if uc.get("authority_id") is not None and not AUTH_RE.match(uc["authority_id"]):
                errors.append(f"attributions {wid}: bad unmatched authority id")
        if expected_byline and not (w.get("contributors") or w.get("unattributed_byline_roles")):
            errors.append(f"attributions {wid}: nonblank byline has no parsed contributors or role tokens")
    counts = attrs.get("counts") or {}
    expect_counts = {
        "works": len(works),
        "with_byline": with_byline,
        "blank_byline": blank,
        "contributions": total_contrib,
        "roles": role_counts,
        "unmatched_byline_names": unmatched_byline,
        "unmatched_cbeta_contributors": unmatched_c,
    }
    if counts != expect_counts:
        errors.append(f"attributions: counts mismatch {counts} != {expect_counts}")
    if with_byline + blank != len(order) or len(order) != 266:
        errors.append("attributions: expected 266 included works split into byline/blank")

    # Report/owner-approved key credits and explicit translation team.
    by_work = {w["work_id"]: w for w in works}
    def has_contrib(wid, name, role, auth=None, raw=None, authority_name=None):
        for c in by_work.get(wid, {}).get("contributors", []):
            if c.get("name") == name and c.get("role") == role:
                if auth is not None and c.get("authority_id") != auth:
                    continue
                if raw is not None and c.get("raw_role") != raw:
                    continue
                if authority_name is not None and c.get("authority_name") != authority_name:
                    continue
                return True
        return False
    expected_credits = [
        ("t47n1985", "慧然", "compiler", "A001728", "集", None),
        ("t48n2005", "宗紹", "compiler", "A000590", "編", None),
        ("t48n2007", "法海", "compiler", "A011235", "集", None),
        ("t48n2008", "宗寶", "compiler", "A000609", "編", None),
        ("t48n2003", "重顯", "commentator", "A000885", "頌古", None),
        ("t48n2003", "克勤", "commentator", "A001411", "評唱", None),
        ("t51n2076", "道原", "compiler", "A001523", "纂", None),
        ("t51n2078", "契嵩", "compiler", "A000821", "編", None),
        ("t48n2010", "僧璨", "author", "A001601", "作", "鑑智僧璨"),
        ("t48n2019a", "知訥", "author", "A001227", "撰", "普照"),
        ("t48n2019b", "知訥", "author", "A001227", "撰", "普照"),
        ("t48n2020", "知訥", "author", "A001227", "撰", "普照"),
        ("x63n1222", "覺愛", "author", "A000438", "略說", None),
        ("x63n1222", "明恂", "recorder", "A000661", "隨錄", None),
        ("x63n1222", "慧智", "translator", "A001727", "傳譯", None),
        ("x80n1565", "普濟", "compiler", "A001234", "集", None),
        ("x68n1315", "賾藏主", "compiler", "A001893", "集", None),
    ]
    for wid, name, role, auth, raw, aname in expected_credits:
        if not has_contrib(wid, name, role, auth, raw, aname):
            errors.append(f"attributions: missing approved credit {wid} {name} {role} {auth}")
    if not by_work.get("t48n2010", {}).get("witness_attribution_only"):
        errors.append("attributions: t48n2010 not labeled witness-attribution-only")
    for wid in ("x63n1217", "x63n1218", "x63n1219", "x63n1220"):
        if not by_work.get(wid, {}).get("witness_attribution_only"):
            errors.append(f"attributions: {wid} not labeled witness-attribution-only")
    if by_work.get("t48n2007") == by_work.get("t48n2008"):
        errors.append("attributions: edition records t48n2007/t48n2008 not separate")
    if "translation" in attrs and attrs["translation"]:
        errors.append("attributions: modern translations must stay out of this layer")

    # Curated lineage sources.
    lineage = json.loads(LINEAGE.read_text(encoding="utf-8"))
    if lineage.get("schema") != LINEAGE_SCHEMA:
        errors.append(f"lineage_sources: bad schema {lineage.get('schema')!r}")
    if not DATE_RE.match(lineage.get("verified_date", "")):
        errors.append("lineage_sources: bad verified_date")
    if not UTC_RE.match(lineage.get("accessed_utc", "")):
        errors.append("lineage_sources: bad accessed_utc")
    approval = lineage.get("owner_approval") or {}
    if not approval.get("date") or not approval.get("quote") or not approval.get("scope"):
        errors.append("lineage_sources: missing owner approval record")
    entries = lineage.get("entries") or []
    if not entries:
        errors.append("lineage_sources: empty entries")
    entry_counts = {k: 0 for k in ("profiles", "edges", "corrections", "quarantine", "open_items")}
    entry_ids: set[str] = set()
    referenced_masters: set[str] = set()
    corpus_cache: dict[str, dict] = {}
    for i, ent in enumerate(entries):
        where = f"lineage_sources.entries[{i}]"
        eid = ent.get("id")
        if not eid or eid in entry_ids:
            errors.append(f"{where}: missing/duplicate id {eid!r}")
        entry_ids.add(eid)
        kind = ent.get("kind")
        if kind == "profile":
            entry_counts["profiles"] += 1
            mid = ent.get("master_id")
            if mid not in master_by_id:
                errors.append(f"{where}: unknown master_id {mid!r}")
            referenced_masters.add(mid)
        elif kind == "edge":
            entry_counts["edges"] += 1
            child, teacher = ent.get("child"), ent.get("teacher")
            if child not in master_by_id or teacher not in master_by_id:
                errors.append(f"{where}: edge references unknown master")
            else:
                if master_by_id[child].get("teacher") != teacher:
                    errors.append(f"{where}: edge {child}<-{teacher} not present in masters.json")
                if child not in (master_by_id[teacher].get("disciples") or []):
                    errors.append(f"{where}: edge {child}<-{teacher} missing from teacher's disciples")
            referenced_masters.update(x for x in (child, teacher) if x)
        elif kind == "correction":
            entry_counts["corrections"] += 1
            if ent.get("master_id") in master_by_id:
                referenced_masters.add(ent["master_id"])
        elif kind == "quarantine":
            entry_counts["quarantine"] += 1
            if ent.get("master_id") in master_by_id:
                referenced_masters.add(ent["master_id"])
        elif kind == "open_item":
            entry_counts["open_items"] += 1
            if ent.get("master_id") in master_by_id:
                referenced_masters.add(ent["master_id"])
        else:
            errors.append(f"{where}: unknown kind {kind!r}")
        if not ent.get("review_status"):
            errors.append(f"{where}: missing review_status")
        sources = ent.get("sources")
        if not isinstance(sources, list):
            errors.append(f"{where}: sources not a list")
            sources = []
        if kind in ("profile", "edge") and not sources:
            errors.append(f"{where}: {kind} has no source locators")
        if kind in ("correction", "quarantine", "open_item") and not sources and not ent.get("note"):
            errors.append(f"{where}: {kind} has neither sources nor note")
        for si, loc in enumerate(sources):
            lw = f"{where}.sources[{si}]"
            if loc.get("type") != "cbeta_xml":
                errors.append(f"{lw}: unexpected source type {loc.get('type')!r}")
                continue
            wid, uid = loc.get("work_id"), loc.get("unit_id")
            if wid not in included:
                errors.append(f"{lw}: work {wid!r} not included in manifest")
                continue
            if wid not in corpus_cache:
                p = CORPUS / f"{wid}.json"
                if not p.exists():
                    errors.append(f"{lw}: missing corpus file for {wid}")
                    continue
                corpus_cache[wid] = json.loads(p.read_text(encoding="utf-8"))
            work = corpus_cache[wid]
            u = next((x for x in work["units"] if x["id"] == uid), None)
            if u is None:
                errors.append(f"{lw}: unknown unit {wid}/{uid}")
                continue
            for field in ("lb_start", "lb_end"):
                if loc.get(field) != u[field]:
                    errors.append(f"{lw}: {field} {loc.get(field)!r} != corpus {u[field]!r}")
            cbeta_loc = loc.get("cbeta_locator", "")
            if not re.match(r"^p\d{4}[a-z]\d{2}$", cbeta_loc):
                errors.append(f"{lw}: malformed cbeta_locator {cbeta_loc!r}")
            else:
                lb = cbeta_loc[1:]
                if not (u["lb_start"] <= lb <= u["lb_end"]):
                    errors.append(f"{lw}: cbeta_locator {lb} outside unit range {u['lb_start']}–{u['lb_end']}")
                expected_url = f"{CBETA_ONLINE}{work['cbeta_id']}_{lb}"
                if loc.get("url") != expected_url:
                    errors.append(f"{lw}: url {loc.get('url')!r} != {expected_url!r}")
    counts_l = lineage.get("counts") or {}
    if counts_l.get("entries") != len(entries) or counts_l.get("profiles") != entry_counts["profiles"] or counts_l.get("edges") != entry_counts["edges"] or counts_l.get("corrections") != entry_counts["corrections"] or counts_l.get("quarantine") != entry_counts["quarantine"] or counts_l.get("open_items") != entry_counts["open_items"]:
        errors.append(f"lineage_sources: counts mismatch {counts_l}")
    # Every master marked as reviewed/curated on 2026-12-16 must be covered by a source entry.
    for m in masters:
        if "2026-12-16" in (m.get("profile_status") or "") and m["id"] not in referenced_masters:
            errors.append(f"masters.json: {m['id']} marked 2026-12-16 without lineage_sources coverage")
    # Every profile/edge master id must exist; new profile entries must match masters.
    for ent in entries:
        if ent.get("kind") == "profile":
            m = master_by_id.get(ent.get("master_id"))
            if m and not ("2026-12-16" in (m.get("profile_status") or "")):
                errors.append(f"lineage_sources profile {ent['master_id']} not marked 2026-12-16 in masters.json")
    # linked_corpus_keys must be committed corpus work ids, not legacy keys.
    for m in masters:
        for key in m.get("linked_corpus_keys") or []:
            if key in LEGACY_KEYS:
                errors.append(f"masters.json {m['id']}: stale legacy linked_corpus_keys {key!r}")
            if key not in included:
                errors.append(f"masters.json {m['id']}: linked_corpus_keys {key!r} not an included corpus work")
    # Required corrections/edges present.
    if master_by_id.get("cishou_huaishen", {}).get("teacher") != "changlu_chongxin":
        errors.append("masters.json: cishou_huaishen teacher not corrected to changlu_chongxin")
    if "jingfeng_congzhi" in (master_by_id.get("caoshan_benji", {}).get("disciples") or []) or "jinfeng_congzhi" not in (master_by_id.get("caoshan_benji", {}).get("disciples") or []):
        errors.append("masters.json: caoshan_benji disciple rename not applied")
    if master_by_id.get("zhaozhou_congshen", {}).get("disciples") != ["yanyang_zunzhe"]:
        errors.append("masters.json: zhaozhou_congshen unsupported disciples not quarantined/replaced")
    if "daowu_yuanzhi" in (master_by_id.get("shitou_xiqian", {}).get("disciples") or []):
        errors.append("masters.json: duplicate shitou_xiqian->daowu_yuanzhi edge still present")
    if master_by_id.get("wumen_huikai", {}).get("disciples") != ["shinchi_kakushin"]:
        errors.append("masters.json: wumen_huikai malformed disciple id not cleaned")
    if master_by_id.get("touzi_yiqing", {}).get("teacher") != "Fushan Fayuan — teacher not yet profiled":
        errors.append("masters.json: touzi_yiqing open item was changed without owner decision")
    if not any(e.get("kind") == "open_item" and e.get("master_id") == "touzi_yiqing" for e in entries):
        errors.append("lineage_sources: missing touzi_yiqing open item")

    if errors:
        print("CURATED META VALIDATION FAILED", file=sys.stderr)
        for err in errors[:80]:
            print(" -", err, file=sys.stderr)
        print(f"({len(errors)} total errors)", file=sys.stderr)
        return 1
    print(
        f"OK curated meta: attributions {counts['works']} works ({counts['with_byline']} bylines, {counts['blank_byline']} blank, {counts['contributions']} contributions) | "
        f"lineage_sources {counts_l['entries']} entries ({counts_l['profiles']} profiles, {counts_l['edges']} edges, {counts_l['corrections']} corrections, {counts_l['quarantine']} quarantine, {counts_l['open_items']} open item) | "
        f"locators verified against committed corpus"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
