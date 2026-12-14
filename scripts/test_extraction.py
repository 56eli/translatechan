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

FIXTURE = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0" xmlns:cb="http://www.cbeta.org/ns/1.0">
<text><body>
<milestone n="1" unit="juan"/>
<lb n="0001a01" ed="T"/>
<cb:div type="other"><cb:mulu level="1" type="其他">趙州狗子</cb:mulu><head>趙州狗子</head>
<lb n="0001a02" ed="T"/>
<p>僧問：「狗子還有佛性也無？」師云：「無。」<note place="inline">注釋不應入正文</note>
<lb n="0001a03" ed="T"/><app><lem>州</lem><rdg>洲</rdg></app>云：「無門關。」</p>
<lb n="0001a04" ed="T"/>
<lg><l>大道無門、<caesura/>千差有路，</l><l>透得此關，<lb n="0001a05" ed="T"/>乾坤獨步。</l></lg>
<lb n="0001a06" ed="T"/>
<lb n="0010b01" ed="R999"/>
</cb:div>
</body></text></TEI>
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
        assert work["stats"]["units"] == 2, work["stats"]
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
        # deterministic re-extraction
        work2 = ec.extract_work(p, entry)
        assert work2 == work
        # digest must fail if a unit changes
        bad = json.loads(json.dumps(work))
        bad["units"][0]["text"] += "改"
        assert ec.sha256_text(json.dumps({k: bad["units"][0][k] for k in ("id", "type", "juan", "heading", "text", "normalized", "lb_start", "lb_end")}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))) != bad["units"][0]["digest"]
    print("OK extraction rule tests (fixture, notes/rdg excluded, lb ranges, determinism)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
