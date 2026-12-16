#!/usr/bin/env python3
"""Offline tests for the bounded Chan Wiki assistant slice (stdlib only)."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assistant_backend as ab  # noqa: E402

CORPUS = ROOT / "data" / "corpus"
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeBroker:
    def __init__(self, answer="The passage points to [1].", cost_micros=250, error=None):
        self.answer = answer
        self.cost_micros = cost_micros
        self.error = error
        self.calls = []

    def complete(self, system, messages, max_output_tokens):
        self.calls.append({"system": system, "messages": messages, "max_output_tokens": max_output_tokens})
        if self.error is not None:
            raise self.error
        return ab.BrokerResult(self.answer, self.cost_micros)


def make_fixture(td: Path):
    corpus = td / "corpus"
    corpus.mkdir()
    work = json.loads((CORPUS / "t48n2005.json").read_text(encoding="utf-8"))
    (corpus / "t48n2005.json").write_text(json.dumps(work, ensure_ascii=False), encoding="utf-8")
    # An excluded/private work must never be loaded into the public index.
    private = dict(work)
    private["work_id"] = "t99n9999"
    private["title"] = "私有文本"
    private["units"] = [
        {
            "id": "u000001",
            "type": "paragraph",
            "juan": "1",
            "heading": "",
            "text": "秘密私有文本不應被檢索",
            "normalized": "秘密私有文本不應被檢索",
            "lb_start": "0001a01",
            "lb_end": "0001a01",
        }
    ]
    (corpus / "t99n9999.json").write_text(json.dumps(private, ensure_ascii=False), encoding="utf-8")
    manifest = {
        "schema": "chanwiki.manifest.v1",
        "release_date": "2026-12-14",
        "entries": [
            {"work_id": "t48n2005", "included": True, "cbeta_id": "T48n2005"},
            {"work_id": "t99n9999", "included": False, "cbeta_id": "T99n9999"},
        ],
    }
    manifest_path = td / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return corpus, manifest_path


def base_config(td: Path, corpus: Path, manifest_path: Path):
    return {
        "enabled": True,
        "spending_ceiling_micros": 10000,
        "max_request_cost_micros": 1000,
        "ledger_path": str(td / "ledger.json"),
        "corpus_dir": str(corpus),
        "manifest_path": str(manifest_path),
        "broker_url": "http://broker.invalid/v1/chat",
        "broker_model": "test-model",
        "retrieval_top_k": 3,
        "max_output_tokens": 256,
        "rate_limit_per_minute": 20,
        "rate_limit_per_day": 100,
        "cache_entries": 8,
    }


def expect_error(fn, status, code):
    try:
        fn()
    except ab.AssistantError as exc:
        assert exc.status == status, (exc.status, status, exc.code, exc.message)
        assert exc.code == code, (exc.code, code, exc.message)
        return exc
    raise AssertionError(f"expected AssistantError {status}/{code}")


def wsgi_call(app, method, path, body=b"", remote="198.51.100.7", extra=None):
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": io.BytesIO(body),
        "REMOTE_ADDR": remote,
    }
    if extra:
        environ.update(extra)
    captured = {}

    def start_response(status, headers):
        captured["status"] = int(status.split()[0])
        captured["headers"] = dict(headers)

    chunks = app(environ, start_response)
    raw = b"".join(chunks)
    return captured["status"], captured["headers"], json.loads(raw.decode("utf-8"))


def test_config_and_disabled(td: Path):
    cfg = dict(ab.DEFAULT_CONFIG)
    assert cfg["enabled"] is False
    assert cfg["spending_ceiling_micros"] is None
    service = ab.AssistantService(cfg, broker=FakeBroker(), clock=FakeClock())
    st = service.status()
    assert st["available"] is False and st["state"] == "disabled"
    broker = FakeBroker()
    service.broker = broker
    expect_error(lambda: service.ask({"question": "本來面目"}, "client"), 503, "disabled")
    assert broker.calls == []
    # Empty config file still has no default monetary ceiling.
    empty = td / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    cfg2 = ab.load_config(empty)
    assert cfg2["spending_ceiling_micros"] is None
    svc2 = ab.AssistantService(cfg2, broker=FakeBroker())
    assert svc2.status()["state"] == "disabled"
    expect_error(lambda: ab.load_config(td / "missing.json"), 500, "config_unreadable")


def test_no_ceiling_and_kill_switch(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    cfg["spending_ceiling_micros"] = None
    broker = FakeBroker()
    service = ab.AssistantService(cfg, broker=broker)
    st = service.status()
    assert st["available"] is False and st["state"] == "no_ceiling"
    assert "spending ceiling" in st["message"].lower()
    expect_error(lambda: service.ask({"question": "本來面目"}, "client"), 503, "no_ceiling")
    assert broker.calls == []

    cfg2 = base_config(td, corpus, manifest_path)
    kill = td / "KILL"
    kill.write_text("1", encoding="utf-8")
    cfg2["kill_switch_file"] = str(kill)
    service2 = ab.AssistantService(cfg2, broker=broker)
    st2 = service2.status()
    assert st2["available"] is False and st2["state"] == "kill_switch"
    assert "turned off" in st2["message"].lower()
    expect_error(lambda: service2.ask({"question": "本來面目"}, "client"), 503, "kill_switch")
    assert broker.calls == []
    # Environment kill switch also works.
    kill.unlink()
    old = os.environ.get(ab.KILL_ENV)
    os.environ[ab.KILL_ENV] = "1"
    try:
        assert service2.status()["state"] == "kill_switch"
    finally:
        if old is None:
            os.environ.pop(ab.KILL_ENV, None)
        else:
            os.environ[ab.KILL_ENV] = old


def test_ceiling_and_reservations(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    ledger = td / "ledger.json"
    ledger.write_text(json.dumps({"spent_micros": 9500, "reserved_micros": 0, "frozen": False}), encoding="utf-8")
    broker = FakeBroker()
    service = ab.AssistantService(cfg, broker=broker)
    st = service.status()
    assert st["available"] is False and st["state"] == "ceiling"
    assert "spending ceiling" in st["message"].lower()
    expect_error(lambda: service.ask({"question": "本來面目"}, "client"), 503, "ceiling")
    assert broker.calls == []

    # Remaining budget >= reservation is admitted; cost is settled exactly.
    ledger.write_text(json.dumps({"spent_micros": 8500, "reserved_micros": 0, "frozen": False}), encoding="utf-8")
    service2 = ab.AssistantService(cfg, broker=broker)
    assert service2.status()["available"] is True
    res = service2.ask({"question": "本來面目"}, "client")
    assert res["answer"].startswith("The passage")
    state = json.loads(ledger.read_text(encoding="utf-8"))
    assert state == {"spent_micros": 8750, "reserved_micros": 0, "frozen": False}, state
    # After spend 8750, only 1250 remains; 1250 < reservation? no, 1000 <= 1250 so available once more.
    assert service2.status()["available"] is True
    res2 = service2.ask({"question": "本來面目"}, "client")
    assert res2["answer"]
    state = json.loads(ledger.read_text(encoding="utf-8"))
    assert state["spent_micros"] == 9000
    # 1000 remains exactly equals reservation, admitted; then 9250 -> 750 remain -> ceiling state.
    service2.ask({"question": "本來面目"}, "client")
    st3 = service2.status()
    assert st3["available"] is False and st3["state"] == "ceiling"

    # Frozen ledger fails closed.
    ledger.write_text(json.dumps({"spent_micros": 100, "reserved_micros": 0, "frozen": True}), encoding="utf-8")
    st4 = service2.status()
    assert st4["available"] is False and st4["state"] == "ceiling"
    assert "review" in st4["message"].lower()


def test_retrieval_references_ephemeral(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    broker = FakeBroker(answer="本來面目 is discussed in the recorded case [1].", cost_micros=250)
    service = ab.AssistantService(cfg, broker=broker, clock=FakeClock())
    assert service.status()["available"] is True
    history = [
        {"role": "user", "content": "What is 本來面目?"},
        {"role": "assistant", "content": "It is a Chan question [1]."},
    ]
    question = "在哪裡出現本來面目？"
    res = service.ask({"question": question, "messages": history}, "198.51.100.1")
    assert res["schema"] == "assistant.v1" or res["schema"] == ab.ASSISTANT_API
    assert res["ephemeral"] is True and res["public_library_only"] is True
    assert res["answer"].startswith("本來面目")
    refs = res["references"]
    assert 1 <= len(refs) <= 3
    for i, ref in enumerate(refs, start=1):
        assert ref["n"] == i
        for key in ("work_id", "title", "author", "cbeta_id", "unit_id", "juan", "heading", "lb_start", "lb_end", "url", "quote"):
            assert key in ref, (key, ref)
        assert ref["work_id"] == "t48n2005"
        assert ref["url"] == f'/works/{ref["work_id"]}.html#{ref["unit_id"]}'
        assert ref["lb_start"] and ref["lb_end"]
        assert ref["quote"]
    assert any("本來面目" in r["quote"] or "本來面目" in r["quote"] for r in refs)
    # Broker saw numbered public passages and prior turns, and only the question was appended last.
    call = broker.calls[0]
    assert "Public-library passages" in call["system"]
    assert "[1]" in call["system"]
    assert "t99n9999" not in call["system"]
    assert "秘密私有文本" not in call["system"]
    assert call["messages"] == history + [{"role": "user", "content": question}]
    assert call["max_output_tokens"] == 256
    # Only numeric spend in the ledger; no prompt/answer leakage on disk.
    raw_ledger = (td / "ledger.json").read_text(encoding="utf-8")
    for leaked in ("本來面目", "What is", "passage points", "在哪裡"):
        assert leaked not in raw_ledger
    ledger_json = json.loads(raw_ledger)
    assert set(ledger_json) == {"spent_micros", "reserved_micros", "frozen"}
    assert ledger_json["spent_micros"] == 250 and ledger_json["reserved_micros"] == 0
    # Retrieval cache keys are hashes, not prompt text.
    assert service.cache._entries
    for key in service.cache._entries:
        assert len(key) == 64 and all(c in "0123456789abcdef" for c in key)
        assert "本來" not in key
    # Deterministic retrieval: repeating the query returns identical references.
    res_again = service.ask({"question": question, "messages": history}, "198.51.100.2")
    assert res_again["references"] == res["references"]

    # No match on private-only text, and excluded context is rejected.
    expect_error(lambda: service.ask({"question": "秘密私有文本"}, "198.51.100.3"), 422, "no_passages")
    expect_error(
        lambda: service.ask({"question": "本來面目", "context": {"work_id": "t99n9999", "unit_id": "u000001"}}, "198.51.100.4"),
        400,
        "invalid_context",
    )
    expect_error(
        lambda: service.ask({"question": "本來面目", "context": {"work_id": "t48n2005", "unit_id": "u999999"}}, "198.51.100.5"),
        400,
        "invalid_context",
    )


def test_context_and_message_bounds(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    broker = FakeBroker()
    service = ab.AssistantService(cfg, broker=broker, clock=FakeClock())
    work = json.loads((CORPUS / "t48n2005.json").read_text(encoding="utf-8"))
    last_unit = work["units"][-1]
    res = service.ask(
        {"question": "Explain this passage in English.", "context": {"work_id": "t48n2005", "unit_id": last_unit["id"]}},
        "client",
    )
    assert res["references"][0]["unit_id"] == last_unit["id"], res["references"][0]
    assert res["references"][0]["quote"] == last_unit["text"]
    # Work-only context selects a passage from that work.
    res2 = service.ask({"question": "Explain this work.", "context": {"work_id": "t48n2005"}}, "client2")
    assert res2["references"] and all(r["work_id"] == "t48n2005" for r in res2["references"])
    # Message history bounds and validation.
    many = [{"role": "user" if i % 2 == 0 else "assistant", "content": "x"} for i in range(ab.MAX_HISTORY_MESSAGES + 1)]
    expect_error(lambda: service.ask({"question": "本來面目", "messages": many}, "client3"), 400, "invalid_messages")
    expect_error(lambda: service.ask({"question": "本來面目", "messages": [{"role": "system", "content": "x"}]}, "client4"), 400, "invalid_messages")
    expect_error(lambda: service.ask({"question": "   "}, "client5"), 400, "invalid_question")
    expect_error(lambda: service.ask({"question": "x" * 3000}, "client6"), 400, "invalid_question")
    expect_error(lambda: service.ask({"question": "本來面目", "context": {"work_id": "t48n2005", "extra": 1}}, "client7"), 400, "invalid_context")


def test_rate_limits(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    cfg["rate_limit_per_minute"] = 1
    cfg["rate_limit_per_day"] = 10
    clock = FakeClock()
    broker = FakeBroker()
    service = ab.AssistantService(cfg, broker=broker, clock=clock)
    service.ask({"question": "本來面目"}, "198.51.100.9")
    exc = expect_error(lambda: service.ask({"question": "本來面目"}, "198.51.100.9"), 429, "rate_limit_minute")
    assert "Retry-After" in exc.headers
    # Another client is independent.
    service.ask({"question": "本來面目"}, "198.51.100.10")
    clock.t += 61
    service.ask({"question": "本來面目"}, "198.51.100.9")

    cfg_day = base_config(td, corpus, manifest_path)
    cfg_day["ledger_path"] = str(td / "ledger-day.json")
    cfg_day["rate_limit_per_minute"] = 10
    cfg_day["rate_limit_per_day"] = 2
    clock2 = FakeClock()
    service2 = ab.AssistantService(cfg_day, broker=FakeBroker(), clock=clock2)
    service2.ask({"question": "本來面目"}, "198.51.100.11")
    clock2.t += 61
    service2.ask({"question": "本來面目"}, "198.51.100.11")
    clock2.t += 61
    expect_error(lambda: service2.ask({"question": "本來面目"}, "198.51.100.11"), 429, "rate_limit_day")
    # Client keys are hashes; raw addresses are not stored as keys.
    assert all(len(k) == 64 for k in service2.limiter.clients)


def test_broker_failures_and_invalid_citation(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    ledger = td / "ledger.json"
    broker = FakeBroker(error=ab.BrokerError("transport"))
    service = ab.AssistantService(cfg, broker=broker, clock=FakeClock())
    exc = expect_error(lambda: service.ask({"question": "本來面目"}, "client"), 502, "broker_unavailable")
    assert "works without it" in exc.message
    state = json.loads(ledger.read_text(encoding="utf-8"))
    assert state["spent_micros"] == 1000 and state["reserved_micros"] == 0

    # Missing cost charges the conservative reservation.
    ledger.unlink()
    broker2 = FakeBroker(cost_micros=None)
    service2 = ab.AssistantService(cfg, broker=broker2, clock=FakeClock())
    res = service2.ask({"question": "本來面目"}, "client")
    assert res["answer"]
    state = json.loads(ledger.read_text(encoding="utf-8"))
    assert state["spent_micros"] == 1000 and state["reserved_micros"] == 0

    # Out-of-range citations are rejected and still charged.
    ledger.unlink()
    broker3 = FakeBroker(answer="Unknown source [99].", cost_micros=120)
    service3 = ab.AssistantService(cfg, broker=broker3, clock=FakeClock())
    expect_error(lambda: service3.ask({"question": "本來面目"}, "client"), 502, "broker_invalid")
    state = json.loads(ledger.read_text(encoding="utf-8"))
    assert state["spent_micros"] == 120 and state["reserved_micros"] == 0

    # Actual cost above reservation freezes the ledger; the next call fails closed.
    ledger.unlink()
    broker4 = FakeBroker(answer="Cited [1].", cost_micros=1500)
    service4 = ab.AssistantService(cfg, broker=broker4, clock=FakeClock())
    res4 = service4.ask({"question": "本來面目"}, "client")
    assert res4["answer"].startswith("Cited")
    state = json.loads(ledger.read_text(encoding="utf-8"))
    assert state["spent_micros"] == 1500 and state["frozen"] is True and state["reserved_micros"] == 0
    st = service4.status()
    assert st["available"] is False and st["state"] == "ceiling"
    expect_error(lambda: service4.ask({"question": "本來面目"}, "client2"), 503, "ceiling")


def test_cache_bound(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    cfg["cache_entries"] = 1
    service = ab.AssistantService(cfg, broker=FakeBroker(), clock=FakeClock())
    service.index = ab.CorpusIndex(corpus, manifest_path)
    service.retriever = ab.Retriever(service.index, service.cache)
    a = service.retriever.retrieve("本來面目", None, 3)
    b = service.retriever.retrieve("本來面目", None, 3)
    assert a == b and len(service.cache._entries) == 1
    service.retriever.retrieve("無門關", None, 3)
    assert len(service.cache._entries) == 1


def test_wsgi_surface(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    broker = FakeBroker(answer="Answer [1].")
    service = ab.AssistantService(cfg, broker=broker, clock=FakeClock())
    app = ab.make_wsgi_app(service)
    status, headers, doc = wsgi_call(app, "GET", "/assistant-api/status")
    assert status == 200 and doc["available"] is True and headers["Cache-Control"] == "no-store"
    assert "X-Content-Type-Options" in headers
    body = json.dumps({"question": "本來面目", "messages": []}).encode("utf-8")
    status, _, doc = wsgi_call(app, "POST", "/assistant-api/ask", body)
    assert status == 200 and doc["references"] and doc["answer"] == "Answer [1]."
    status, headers, doc = wsgi_call(app, "POST", "/status", body)
    assert status == 405 and headers["Allow"] == "GET"
    status, _, doc = wsgi_call(app, "POST", "/ask", body, remote="198.51.100.77")
    assert status == 200
    status, headers, doc = wsgi_call(app, "GET", "/assistant-api/ask")
    assert status == 405 and headers["Allow"] == "POST"
    status, _, doc = wsgi_call(app, "POST", "/assistant-api/ask", b"{not json")
    assert status == 400 and doc["error"] == "invalid_json"
    big = b"{" + b" " * (ab.MAX_BODY_BYTES + 10) + b"}"
    status, _, doc = wsgi_call(app, "POST", "/assistant-api/ask", big)
    assert status == 413 and doc["error"] == "request_too_large"
    status, _, doc = wsgi_call(app, "GET", "/nope")
    assert status == 404
    # A disabled service still returns a clear message over HTTP, without broker calls.
    cfg_disabled = dict(ab.DEFAULT_CONFIG)
    app2 = ab.make_wsgi_app(ab.AssistantService(cfg_disabled, broker=FakeBroker()))
    status, _, doc = wsgi_call(app2, "GET", "/assistant-api/status")
    assert status == 200 and doc["available"] is False and "not enabled" in doc["message"].lower()
    status, _, doc = wsgi_call(app2, "POST", "/assistant-api/ask", body)
    assert status == 503 and doc["error"] == "disabled"


def main() -> int:
    tests = [
        test_config_and_disabled,
        test_no_ceiling_and_kill_switch,
        test_ceiling_and_reservations,
        test_retrieval_references_ephemeral,
        test_context_and_message_bounds,
        test_rate_limits,
        test_broker_failures_and_invalid_citation,
        test_cache_bound,
        test_wsgi_surface,
    ]
    for fn in tests:
        with tempfile.TemporaryDirectory() as td_s:
            fn(Path(td_s))
    print(f"OK assistant: {len(tests)} backend tests (no network, fixture corpus)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
