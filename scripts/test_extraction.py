#!/usr/bin/env python3
"""Focused tests for the mechanical CBETA extractor (no network)."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import extract_corpus as ec  # noqa: E402
import validate_corpus as vc  # noqa: E402

FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0" xmlns:cb="http://www.cbeta.org/ns/1.0">
<text><body>
<milestone n="1" unit="juan"/>
<lb n="0001a01" ed="T"/>
<cb:div type="other"><cb:mulu level="1" type="其他">趙州狗子</cb:mulu><head>趙州狗子</head>
<lb n="0001a02" ed="T"/>
<p>僧問：「狗子還有佛性也無？」師云：「無。」<note place="inline" n="1">注釋不應入正文</note>
<lb n="0001a03" ed="T"/><anchor xml:id="beg0001a03"/><app><lem>州</lem><rdg wit="R142">洲</rdg><rdg>洲洲</rdg></app>云：「無門關。」<anchor xml:id="end0001a03"/></p>
<lb n="0001a04" ed="T"/>
<lg><l>大道無門、<caesura/>千差有路，<note place="foot">偈注不應入正文</note></l><l>透得此關，<lb n="0001a05" ed="T"/>乾坤獨步。</l></lg>
<lb n="0001a06" ed="T"/>
<lb n="0010b01" ed="R999"/>
</cb:div>
<note place="margin" n="2"><anchor xml:id="begOrphan"/>孤注不應入正文</note>
<rdg wit="R777">異文</rdg>
</body>
<back>
<cb:div type="apparatus"><head>校注</head><p>
<app from="#beg0001a03" to="#end0001a03"><lem>州</lem><rdg wit="R555">洲</rdg><note type="cf1">異文注</note></app>
<app from="#begOrphan" to="#begOrphan"><lem>孤注</lem><rdg wit="R888">附注異文</rdg></app>
<app from="#missing" to="#end0001a03"><lem>已</lem><rdg wit="R666">世</rdg></app>
<app from="#missing2" to="#missing3"><lem>空</lem><rdg>空讀</rdg></app>
<rdg from="#beg0001a03" to="#end0001a03" wit="R999">獨立</rdg>
<rdg wit="R777">無錨</rdg>
<note place="margin" n="x" target="#end0001a03">後置注</note>
</p></cb:div>
<cb:div type="taisho-notes"><p><note n="1">平板重複注</note></p></cb:div>
</back>
</text></TEI>
"""


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "fixture.xml"
        p.write_text(FIXTURE, encoding="utf-8")
        entry = {
            "work_id": "t48n9999",
            "cbeta_id": "T48n9999",
            "canon": "T",
            "title": "Fixture",
            "author": "Test",
            "extent": "1卷",
            "volume": "T48",
            "category": "禪宗部類",
            "orig_category": "諸宗部",
            "dynasty": "宋",
            "time_from": 1000,
            "time_to": 1000,
            "alt": None,
            "path": "T/T48/T48n9999.xml",
            "source_sha256": "0" * 64,
            "reason": "test fixture",
            "reason_date": "2026-12-14",
            "manifest_revision": "1" * 40,
            "manifest_release_date": "2026-12-14",
        }
        work = ec.extract_work(p, entry)
        assert work["schema"] == "chanwiki.work.v2"
        assert work["provenance"]["extraction_rule"] == "chanwiki.extract.v2"
        assert work["stats"]["units"] == 2, work["stats"]
        assert work["stats"]["notes"] == 5 and work["stats"]["variants"] == 9, work["stats"]
        assert work["stats"]["first_lb"] == "0001a01"
        assert work["stats"]["last_lb"] == "0001a06"
        u1, u2 = work["units"]
        assert u1["type"] == "paragraph" and u1["heading"] == "趙州狗子"
        assert u1["text"] == "僧問：「狗子還有佛性也無？」師云：「無。」州云：「無門關。」", u1["text"]
        assert "注釋" not in u1["text"] and "洲" not in u1["text"]
        assert u1["normalized"] == "僧問狗子還有佛性也無師云無州云無門關"
        assert (u1["lb_start"], u1["lb_end"]) == ("0001a02", "0001a03"), u1
        assert u2["type"] == "verse"
        assert u2["text"].count("\n") == 2, repr(u2["text"])
        assert "大道無門" in u2["text"] and "乾坤獨步" in u2["text"]
        assert "大道無門" in u2["normalized"] and "乾坤獨步" in u2["normalized"]
        assert u2["lb_end"] == "0001a05"
        # apparatus is captured separately with unit ids and witness locators;
        # clean body text above is unchanged and never contains apparatus text.
        assert work["notes"] == [
            {
                "unit_id": "u000001",
                "text": "注釋不應入正文",
                "place": "inline",
                "n": "1",
                "lb_start": "0001a02",
                "lb_end": "0001a02",
            },
            {
                "unit_id": "u000002",
                "text": "偈注不應入正文",
                "place": "foot",
                "n": None,
                "lb_start": "0001a04",
                "lb_end": "0001a04",
            },
            {
                "unit_id": None,
                "text": "孤注不應入正文",
                "place": "margin",
                "n": "2",
                "lb_start": "0001a06",
                "lb_end": "0001a06",
            },
            {
                "unit_id": "u000001",
                "text": "異文注",
                "place": None,
                "n": None,
                "lb_start": "0001a03",
                "lb_end": "0001a03",
            },
            {
                "unit_id": "u000001",
                "text": "後置注",
                "place": "margin",
                "n": "x",
                "lb_start": "0001a03",
                "lb_end": "0001a03",
            },
        ], work["notes"]
        assert work["variants"] == [
            {
                "unit_id": "u000001",
                "lemma": "州",
                "reading": "洲",
                "witness": "R142",
                "lb_start": "0001a03",
                "lb_end": "0001a03",
            },
            {
                "unit_id": "u000001",
                "lemma": "州",
                "reading": "洲洲",
                "witness": None,
                "lb_start": "0001a03",
                "lb_end": "0001a03",
            },
            {
                "unit_id": None,
                "lemma": "",
                "reading": "異文",
                "witness": "R777",
                "lb_start": "0001a06",
                "lb_end": "0001a06",
            },
            {
                "unit_id": "u000001",
                "lemma": "州",
                "reading": "洲",
                "witness": "R555",
                "lb_start": "0001a03",
                "lb_end": "0001a03",
            },
            {
                "unit_id": None,
                "lemma": "孤注",
                "reading": "附注異文",
                "witness": "R888",
                "lb_start": "0001a06",
                "lb_end": "0001a06",
            },
            {
                "unit_id": "u000001",
                "lemma": "已",
                "reading": "世",
                "witness": "R666",
                "lb_start": "0001a03",
                "lb_end": "0001a03",
            },
            {
                "unit_id": None,
                "lemma": "空",
                "reading": "空讀",
                "witness": None,
                "lb_start": None,
                "lb_end": None,
            },
            {
                "unit_id": "u000001",
                "lemma": "",
                "reading": "獨立",
                "witness": "R999",
                "lb_start": "0001a03",
                "lb_end": "0001a03",
            },
            {
                "unit_id": None,
                "lemma": "",
                "reading": "無錨",
                "witness": "R777",
                "lb_start": None,
                "lb_end": None,
            },
        ], work["variants"]
        assert "注釋" not in u1["text"] and "洲" not in u1["text"]
        assert "偈注" not in u2["text"] and "異文" not in u1["text"] and "異文" not in u2["text"]
        # deterministic re-extraction
        work2 = ec.extract_work(p, entry)
        assert work2 == work
        # digest must fail if a unit changes
        bad = json.loads(json.dumps(work))
        bad["units"][0]["text"] += "改"
        assert ec.sha256_text(json.dumps({k: bad["units"][0][k] for k in ("id", "type", "juan", "heading", "text", "normalized", "lb_start", "lb_end")}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))) != bad["units"][0]["digest"]
        # stored work digest covers the full work document, including apparatus.
        canonical = json.dumps({k: v for k, v in work.items() if k != "digest"}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        assert ec.sha256_text(canonical) == work["digest"]
        assert vc.work_digest(work) == work["digest"]
        bad2 = json.loads(json.dumps(work))
        bad2["variants"][0]["reading"] += "改"
        assert vc.work_digest(bad2) != work["digest"]
        # v2 validation accepts the extracted fixture and rejects malformed shapes.
        def reseal(doc):
            doc = json.loads(json.dumps(doc))
            doc.pop("digest", None)
            doc["digest"] = vc.work_digest(doc)
            return doc

        vb = []
        errs, summary = vc.validate_work(
            entry["work_id"], entry, work, entry["manifest_revision"], entry["manifest_release_date"], vb
        )
        assert errs == [], errs
        assert summary == {
            "units": 2,
            "characters": work["stats"]["characters"],
            "rule": "chanwiki.extract.v2",
        }, summary
        for key in ("unit_id", "lb_start", "lb_end"):
            bad_missing = json.loads(json.dumps(work))
            del bad_missing["notes"][0][key]
            errs, _ = vc.validate_work(
                entry["work_id"], entry, reseal(bad_missing),
                entry["manifest_revision"], entry["manifest_release_date"], [],
            )
            assert any(f"missing {key}" in e for e in errs), (key, errs)
        bad_null = json.loads(json.dumps(work))
        bad_null["notes"] = None
        bad_null["variants"] = None
        errs, _ = vc.validate_work(
            entry["work_id"], entry, reseal(bad_null),
            entry["manifest_revision"], entry["manifest_release_date"], [],
        )
        assert any("missing notes/variants lists" in e for e in errs), errs
        bad_uid = json.loads(json.dumps(work))
        bad_uid["notes"][0]["unit_id"] = "u999999"
        errs, _ = vc.validate_work(
            entry["work_id"], entry, reseal(bad_uid),
            entry["manifest_revision"], entry["manifest_release_date"], [],
        )
        assert any("unknown unit_id" in e for e in errs), errs
    print("OK extraction rule tests (fixture, notes/rdg/variants separated with locators, orphan apparatus, clean body unchanged, lb ranges, digest coverage, v2 validation, determinism)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
