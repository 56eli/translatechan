#!/usr/bin/env python3
"""Offline tests for the bounded Chan Wiki assistant slice (stdlib only)."""
from __future__ import annotations

import copy
import io
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assistant_backend as ab  # noqa: E402

CORPUS = ROOT / "data" / "corpus"
MANIFEST = ROOT / "data" / "manifest" / "cbeta_chan_manifest.json"
APPROVED = {
    "global_limits": {
        "requests_per_utc_day": 100,
        "input_tokens_per_utc_day": 750000,
        "output_tokens_per_utc_day": 120000,
    },
    "request_limits": {"input_tokens": 8000, "output_tokens": 1000},
    "client_limits": {"requests_per_utc_day": 10, "requests_per_minute": 2},
}


class FakeClock:
    def __init__(self, dt=None):
        self.t = (dt or datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)).timestamp()

    def __call__(self):
        return self.t

    def advance(self, seconds: float):
        self.t += seconds


class FakeBroker:
    def __init__(self, answer="The passage points to [1].", input_tokens=100, output_tokens=50, error=None):
        self.answer = answer
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.error = error
        self.calls = []

    def complete(self, system, messages, max_output_tokens):
        self.calls.append({"system": system, "messages": messages, "max_output_tokens": max_output_tokens})
        if self.error is not None:
            raise self.error
        return ab.BrokerResult(self.answer, self.input_tokens, self.output_tokens)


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
    cfg = copy.deepcopy(ab.DEFAULT_CONFIG)
    cfg.update(
        {
            "enabled": True,
            "ledger_path": str(td / "ledger.json"),
            "corpus_dir": str(corpus),
            "manifest_path": str(manifest_path),
            "broker_url": "http://broker.invalid/v1/chat",
            "broker_model": "test-model",
            "retrieval_top_k": 3,
            "cache_entries": 8,
        }
    )
    return cfg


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


def test_approved_config_and_disabled(td: Path):
    assert ab.DEFAULT_CONFIG["global_limits"] == APPROVED["global_limits"]
    assert ab.DEFAULT_CONFIG["request_limits"] == APPROVED["request_limits"]
    assert ab.DEFAULT_CONFIG["client_limits"] == APPROVED["client_limits"]
    assert ab.DEFAULT_CONFIG["enabled"] is False
    assert ab.OWNER_APPROVED_LIMITS == APPROVED
    example_path = ROOT / "docs" / "assistant-config.example.json"
    assert example_path.exists(), "missing docs/assistant-config.example.json"
    example = json.loads(example_path.read_text(encoding="utf-8"))
    assert example["enabled"] is False
    assert example["global_limits"] == APPROVED["global_limits"]
    assert example["request_limits"] == APPROVED["request_limits"]
    assert example["client_limits"] == APPROVED["client_limits"]
    docs = (ROOT / "docs" / "ASSISTANT.md").read_text(encoding="utf-8")
    for needle in (
        "2026-12-16", "100 requests/day", "750,000 input tokens/day", "120,000 output tokens/day",
        "8,000 input tokens", "1,000 output tokens", "10 requests/day", "2 requests/minute",
        "loaded service config", "restart the service after changing the config file",
        "never globs the corpus directory",
    ):
        assert needle in docs, f"docs/ASSISTANT.md missing {needle!r}"
    # Built-in defaults are disabled; no broker call happens while disabled.
    broker = FakeBroker()
    service = ab.AssistantService(copy.deepcopy(ab.DEFAULT_CONFIG), broker=broker, clock=FakeClock())
    st = service.status()
    assert st["available"] is False and st["state"] == "disabled"
    assert "not enabled" in st["message"].lower()
    expect_error(lambda: service.ask({"question": "本來面目"}, "client"), 503, "disabled")
    assert broker.calls == []
    # Nested config merge preserves approved defaults for omitted keys.
    partial = td / "partial.json"
    partial.write_text(json.dumps({"enabled": False, "global_limits": {"requests_per_utc_day": 7}}), encoding="utf-8")
    cfg = ab.load_config(partial)
    assert cfg["global_limits"]["requests_per_utc_day"] == 7
    assert cfg["global_limits"]["input_tokens_per_utc_day"] == 750000
    assert cfg["client_limits"] == APPROVED["client_limits"]
    expect_error(lambda: ab.load_config(td / "missing.json"), 500, "config_unreadable")


def test_token_estimator_regression(td: Path):
    # Regression: pure ASCII must not estimate as 0 (CJK_RE removes CJK, leaving other text).
    assert ab.estimate_tokens("hello world this is English text") == 8
    assert ab.estimate_tokens(ab.SYSTEM_PROMPT) > 0
    assert ab.estimate_tokens("本來面目") == 4
    assert ab.estimate_tokens("abc 本來面目 xyz") == 6
    assert ab.estimate_prompt_tokens("hello world this is English text", [{"role": "user", "content": "abc"}]) > 8
    assert ab.estimate_tokens("") == 0


def test_manifest_required_fail_closed(td: Path):
    corpus, manifest_path = make_fixture(td)
    # Missing manifest path: fail closed, never glob the custom corpus (which
    # contains the excluded private work t99n9999).
    cfg = base_config(td, corpus, manifest_path)
    cfg["manifest_path"] = str(td / "missing-manifest.json")
    broker = FakeBroker()
    service = ab.AssistantService(cfg, broker=broker, clock=FakeClock())
    st = service.status()
    assert st["available"] is False and st["state"] == "misconfigured"
    assert "manifest" in st["message"].lower()
    expect_error(lambda: service.ask({"question": "秘密私有文本"}, "client"), 503, "misconfigured")
    assert broker.calls == []
    assert not (td / "ledger.json").exists()

    # Custom corpus directory with no manifest_path configured at all.
    cfg_none = base_config(td, corpus, manifest_path)
    cfg_none["manifest_path"] = None
    broker_none = FakeBroker()
    service_none = ab.AssistantService(cfg_none, broker=broker_none, clock=FakeClock())
    st_none = service_none.status()
    assert st_none["available"] is False and st_none["state"] == "misconfigured"
    assert "manifest" in st_none["message"].lower()
    expect_error(lambda: service_none.ask({"question": "秘密私有文本"}, "client"), 503, "misconfigured")
    assert broker_none.calls == []

    # Direct index load must also fail closed rather than falling back to globbing.
    idx = ab.CorpusIndex(corpus, td / "missing-manifest.json")
    expect_error(idx.load, 503, "misconfigured")
    idx_none = ab.CorpusIndex(corpus, None)
    expect_error(idx_none.load, 503, "misconfigured")

    # An unreadable/invalid manifest fails closed on both status and ask without
    # a broker call or loading any excluded work.
    for name, content in (("not-json", "not json"), ("bad-entries", json.dumps({"entries": "nope"}))):
        bad = td / f"bad-manifest-{name}.json"
        bad.write_text(content, encoding="utf-8")
        cfg_bad = base_config(td, corpus, manifest_path)
        cfg_bad["manifest_path"] = str(bad)
        cfg_bad["ledger_path"] = str(td / f"ledger-bad-{name}.json")
        broker_bad = FakeBroker()
        service_bad = ab.AssistantService(cfg_bad, broker=broker_bad, clock=FakeClock())
        st_bad = service_bad.status()
        assert st_bad["available"] is False and st_bad["state"] == "misconfigured", (name, st_bad)
        assert "manifest" in st_bad["message"].lower()
        expect_error(lambda: service_bad.ask({"question": "秘密私有文本"}, "client"), 503, "misconfigured")
        assert broker_bad.calls == []
        assert not Path(cfg_bad["ledger_path"]).exists()


def test_misconfigured_and_kill_switch(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    cfg["request_limits"] = {"input_tokens": 8000, "output_tokens": 0}
    broker = FakeBroker()
    service = ab.AssistantService(cfg, broker=broker, clock=FakeClock())
    st = service.status()
    assert st["available"] is False and st["state"] == "misconfigured"
    assert "limits" in st["message"].lower()
    expect_error(lambda: service.ask({"question": "本來面目"}, "client"), 503, "misconfigured")
    assert broker.calls == []

    cfg2 = base_config(td, corpus, manifest_path)
    kill = td / "KILL"
    kill.write_text("1", encoding="utf-8")
    cfg2["kill_switch_file"] = str(kill)
    service2 = ab.AssistantService(cfg2, broker=broker, clock=FakeClock())
    st2 = service2.status()
    assert st2["available"] is False and st2["state"] == "kill_switch"
    assert "turned off" in st2["message"].lower()
    expect_error(lambda: service2.ask({"question": "本來面目"}, "client"), 503, "kill_switch")
    assert broker.calls == []
    kill.unlink()
    assert service2.status()["available"] is True
    old = os.environ.get(ab.KILL_ENV)
    os.environ[ab.KILL_ENV] = "1"
    try:
        assert service2.status()["state"] == "kill_switch"
    finally:
        if old is None:
            os.environ.pop(ab.KILL_ENV, None)
        else:
            os.environ[ab.KILL_ENV] = old


def test_per_client_limits_and_utc_reset(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    clock = FakeClock(datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc))
    broker = FakeBroker()
    service = ab.AssistantService(cfg, broker=broker, clock=clock)
    client_a = "198.51.100.20"
    # 2 requests/minute burst for the same client.
    service.ask({"question": "本來面目"}, client_a)
    service.ask({"question": "本來面目"}, client_a)
    exc = expect_error(lambda: service.ask({"question": "本來面目"}, client_a), 429, "rate_limit_minute")
    assert "Retry-After" in exc.headers
    assert "wait" in exc.message.lower()
    # Another client is independent for the burst and daily quota.
    service.ask({"question": "本來面目"}, "198.51.100.21")
    # Advance past the minute burst but stay in the same UTC day; reach 10/day.
    for _ in range(4):
        clock.advance(61)
        service.ask({"question": "本來面目"}, client_a)
        service.ask({"question": "本來面目"}, client_a)
    assert len(broker.calls) == 11  # 10 for client_a + 1 for client_b
    st = service.status(client_a)
    assert st["available"] is False and st["state"] == "client_daily_limit"
    assert "next utc day" in st["message"].lower() and "owner resets" in st["message"].lower()
    exc = expect_error(lambda: service.ask({"question": "本來面目"}, client_a), 503, "client_daily_limit")
    assert "next utc day" in exc.message.lower()
    assert service.status("198.51.100.21")["available"] is True
    # UTC midnight resets the daily per-client count.
    clock.t = datetime(2026, 12, 17, 0, 0, 5, tzinfo=timezone.utc).timestamp()
    assert service.status(client_a)["available"] is True
    service.ask({"question": "本來面目"}, client_a)
    ledger = json.loads((td / "ledger.json").read_text(encoding="utf-8"))
    assert ledger["day"] == "2026-12-17"
    assert ledger["requests"] == 1
    hashed = ab.RateLimiter.client_key(client_a)
    assert ledger["client_requests"] == {hashed: 1}
    assert client_a not in (td / "ledger.json").read_text(encoding="utf-8")


def test_global_request_ceiling_approved_defaults(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    clock = FakeClock()
    broker = FakeBroker()
    service = ab.AssistantService(cfg, broker=broker, clock=clock)
    # 10 clients x 10 requests/day = the approved 100 requests/day global ceiling.
    for round_no in range(5):
        for i in range(10):
            client = f"198.51.100.{100 + i}"
            service.ask({"question": "本來面目"}, client)
            service.ask({"question": "本來面目"}, client)
        if round_no < 4:
            clock.advance(61)
    assert len(broker.calls) == 100
    ledger = json.loads((td / "ledger.json").read_text(encoding="utf-8"))
    assert ledger["requests"] == 100
    st = service.status("198.51.100.200")
    assert st["available"] is False and st["state"] == "ceiling"
    assert "daily request ceiling" in st["message"].lower()
    assert "next utc day" in st["message"].lower() and "owner resets" in st["message"].lower()
    exc = expect_error(lambda: service.ask({"question": "本來面目"}, "198.51.100.200"), 503, "global_request_ceiling")
    assert "daily request ceiling" in exc.message.lower()
    assert len(broker.calls) == 100
    # UTC day rollover re-enables the assistant and resets the counters.
    clock.advance(86400)
    assert service.status("198.51.100.200")["available"] is True
    service.ask({"question": "本來面目"}, "198.51.100.200")
    assert len(broker.calls) == 101
    ledger = json.loads((td / "ledger.json").read_text(encoding="utf-8"))
    assert ledger["day"] == "2026-12-17" and ledger["requests"] == 1


def test_daily_token_ceilings_and_accounting(td: Path):
    corpus, manifest_path = make_fixture(td)
    # Output-token ceiling: reservation is the per-request output cap (1,000);
    # settlement is the broker-reported usage (50).  Remaining 990 < 1000 on the
    # second request must refuse before calling the broker.
    cfg = base_config(td, corpus, manifest_path)
    cfg["global_limits"]["output_tokens_per_utc_day"] = 1040
    clock = FakeClock()
    broker = FakeBroker(input_tokens=100, output_tokens=50)
    service = ab.AssistantService(cfg, broker=broker, clock=clock)
    service.ask({"question": "本來面目"}, "client-o")
    ledger = json.loads((td / "ledger.json").read_text(encoding="utf-8"))
    assert ledger["output_tokens_spent"] == 50 and ledger["output_tokens_reserved"] == 0
    assert ledger["input_tokens_spent"] == 100 and ledger["input_tokens_reserved"] == 0
    assert broker.calls[0]["max_output_tokens"] == 1000
    exc = expect_error(lambda: service.ask({"question": "本來面目"}, "client-o2"), 503, "output_tokens_ceiling")
    assert "output-token ceiling" in exc.message.lower() and "next utc day" in exc.message.lower()
    assert len(broker.calls) == 1
    # Reaching the configured ceiling makes status unavailable with the clear message.
    service.config["global_limits"]["output_tokens_per_utc_day"] = 50
    st = service.status("client-o2")
    assert st["available"] is False and st["state"] == "ceiling"
    assert "output-token ceiling" in st["message"].lower()
    # UTC reset clears the token counters too.
    clock.advance(86400)
    assert service.status("client-o2")["available"] is True

    # Input-token ceiling: after spending 100, a lower limit below the next
    # request's reservation refuses without a broker call; spending to the limit
    # reports unavailable status.
    cfg_in = base_config(td, corpus, manifest_path)
    cfg_in["ledger_path"] = str(td / "ledger-in.json")
    cfg_in["global_limits"]["input_tokens_per_utc_day"] = 1000
    broker_in = FakeBroker(input_tokens=100, output_tokens=10)
    service_in = ab.AssistantService(cfg_in, broker=broker_in, clock=FakeClock())
    service_in.ask({"question": "本來面目"}, "client-i")
    ledger_in = json.loads((td / "ledger-in.json").read_text(encoding="utf-8"))
    assert ledger_in["input_tokens_spent"] == 100 and ledger_in["input_tokens_reserved"] == 0
    service_in.config["global_limits"]["input_tokens_per_utc_day"] = 150
    exc = expect_error(lambda: service_in.ask({"question": "本來面目"}, "client-i2"), 503, "input_tokens_ceiling")
    assert "input-token ceiling" in exc.message.lower() and "next utc day" in exc.message.lower()
    assert len(broker_in.calls) == 1
    service_in.config["global_limits"]["input_tokens_per_utc_day"] = 100
    st_in = service_in.status("client-i2")
    assert st_in["available"] is False and st_in["state"] == "ceiling"
    assert "input-token ceiling" in st_in["message"].lower()


def test_per_request_caps(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    cfg["request_limits"] = {"input_tokens": 10, "output_tokens": 1000}
    broker = FakeBroker()
    service = ab.AssistantService(cfg, broker=broker, clock=FakeClock())
    exc = expect_error(lambda: service.ask({"question": "本來面目"}, "client"), 400, "input_too_large")
    assert "per-request input limit" in exc.message.lower() and "10 tokens" in exc.message
    assert broker.calls == []
    assert not (td / "ledger.json").exists()

    cfg2 = base_config(td, corpus, manifest_path)
    cfg2["request_limits"] = {"input_tokens": 8000, "output_tokens": 7}
    broker2 = FakeBroker(input_tokens=100, output_tokens=5)
    service2 = ab.AssistantService(cfg2, broker=broker2, clock=FakeClock())
    service2.ask({"question": "本來面目"}, "client")
    assert broker2.calls[0]["max_output_tokens"] == 7
    ledger = json.loads((td / "ledger.json").read_text(encoding="utf-8"))
    assert ledger["output_tokens_spent"] == 5 and ledger["output_tokens_reserved"] == 0
    # A broker reporting more output tokens than the per-request cap is rejected
    # and the ledger fails closed.
    cfg3 = base_config(td, corpus, manifest_path)
    cfg3["ledger_path"] = str(td / "ledger3.json")
    cfg3["request_limits"] = {"input_tokens": 8000, "output_tokens": 7}
    broker3 = FakeBroker(input_tokens=100, output_tokens=8)
    service3 = ab.AssistantService(cfg3, broker=broker3, clock=FakeClock())
    exc = expect_error(lambda: service3.ask({"question": "本來面目"}, "client"), 502, "broker_invalid")
    assert "per-request token limit" in exc.message.lower()
    ledger3 = json.loads((td / "ledger3.json").read_text(encoding="utf-8"))
    assert ledger3["frozen"] is True and ledger3["output_tokens_reserved"] == 0
    assert service3.status("client2")["available"] is False


def test_owner_reset(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    cfg["global_limits"]["requests_per_utc_day"] = 1
    clock = FakeClock()
    broker = FakeBroker()
    service = ab.AssistantService(cfg, broker=broker, clock=clock)
    service.ask({"question": "本來面目"}, "client")
    assert service.status("client")["state"] == "ceiling"
    assert service.status("client")["available"] is False
    # Owner reset clears the current-day counters immediately without waiting
    # for UTC midnight (and clears the per-client count).
    service.ledger.reset(ab.utc_day(clock()))
    assert service.status("client")["available"] is True
    service.ask({"question": "本來面目"}, "client")
    assert len(broker.calls) == 2
    # CLI owner reset writes a fresh ledger for the current UTC day.
    cfg_path = td / "reset-config.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "assistant_backend.py"), "--config", str(cfg_path), "--reset-ledger"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    status = json.loads(proc.stdout.strip())
    assert status["available"] is True
    ledger = json.loads((td / "ledger.json").read_text(encoding="utf-8"))
    assert ledger["day"] == datetime.now(timezone.utc).strftime("%Y-%m-%d") and ledger["requests"] == 0
    assert ledger["client_requests"] == {} and ledger["frozen"] is False


def test_retrieval_references_ephemeral(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    broker = FakeBroker(answer="本來面目 is discussed in the recorded case [1].", input_tokens=120, output_tokens=40)
    service = ab.AssistantService(cfg, broker=broker, clock=FakeClock())
    assert service.status("198.51.100.1")["available"] is True
    history = [
        {"role": "user", "content": "What is 本來面目?"},
        {"role": "assistant", "content": "It is a Chan question [1]."},
    ]
    question = "在哪裡出現本來面目？"
    res = service.ask({"question": question, "messages": history}, "198.51.100.1")
    assert res["schema"] == ab.ASSISTANT_API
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
    assert any("本來面目" in r["quote"] for r in refs)
    call = broker.calls[0]
    assert "Public-library passages" in call["system"]
    assert "[1]" in call["system"]
    assert "t99n9999" not in call["system"]
    assert "秘密私有文本" not in call["system"]
    assert call["messages"] == history + [{"role": "user", "content": question}]
    assert call["max_output_tokens"] == 1000
    # Ledger contains only numeric usage plus hashed client keys; no prompt or answer.
    raw_ledger = (td / "ledger.json").read_text(encoding="utf-8")
    for leaked in ("本來面目", "What is", "passage points", "在哪裡", "198.51.100.1"):
        assert leaked not in raw_ledger
    ledger_json = json.loads(raw_ledger)
    assert set(ledger_json) == {
        "day", "requests", "input_tokens_spent", "output_tokens_spent",
        "input_tokens_reserved", "output_tokens_reserved", "client_requests", "frozen",
    }
    assert ledger_json["requests"] == 1
    assert ledger_json["input_tokens_spent"] == 120 and ledger_json["output_tokens_spent"] == 40
    assert ledger_json["input_tokens_reserved"] == 0 and ledger_json["output_tokens_reserved"] == 0
    assert list(ledger_json["client_requests"]) == [ab.RateLimiter.client_key("198.51.100.1")]
    # Retrieval cache keys are hashes, not prompt text.
    assert service.cache._entries
    for key in service.cache._entries:
        assert len(key) == 64 and all(c in "0123456789abcdef" for c in key)
    # Deterministic retrieval: repeating the query returns identical references.
    res_again = service.ask({"question": question, "messages": history}, "198.51.100.2")
    assert res_again["references"] == res["references"]
    # No match on private-only text, and excluded context is rejected; neither
    # consumes a broker request.
    before = json.loads((td / "ledger.json").read_text(encoding="utf-8"))["requests"]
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
    assert json.loads((td / "ledger.json").read_text(encoding="utf-8"))["requests"] == before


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
    res2 = service.ask({"question": "Explain this work.", "context": {"work_id": "t48n2005"}}, "client2")
    assert res2["references"] and all(r["work_id"] == "t48n2005" for r in res2["references"])
    many = [{"role": "user" if i % 2 == 0 else "assistant", "content": "x"} for i in range(ab.MAX_HISTORY_MESSAGES + 1)]
    expect_error(lambda: service.ask({"question": "本來面目", "messages": many}, "client3"), 400, "invalid_messages")
    expect_error(lambda: service.ask({"question": "本來面目", "messages": [{"role": "system", "content": "x"}]}, "client4"), 400, "invalid_messages")
    expect_error(lambda: service.ask({"question": "   "}, "client5"), 400, "invalid_question")
    expect_error(lambda: service.ask({"question": "x" * 3000}, "client6"), 400, "invalid_question")
    expect_error(lambda: service.ask({"question": "本來面目", "context": {"work_id": "t48n2005", "extra": 1}}, "client7"), 400, "invalid_context")


def test_broker_failures_and_freeze(td: Path):
    corpus, manifest_path = make_fixture(td)
    cfg = base_config(td, corpus, manifest_path)
    ledger = td / "ledger.json"
    broker = FakeBroker(error=ab.BrokerError("transport"))
    service = ab.AssistantService(cfg, broker=broker, clock=FakeClock())
    exc = expect_error(lambda: service.ask({"question": "本來面目"}, "client"), 502, "broker_unavailable")
    assert "works without it" in exc.message
    state = json.loads(ledger.read_text(encoding="utf-8"))
    assert state["requests"] == 1
    assert state["input_tokens_reserved"] == 0 and state["output_tokens_reserved"] == 0
    assert state["output_tokens_spent"] == 1000 and state["input_tokens_spent"] > 0

    # Missing usage charges the conservative reservations.
    ledger.unlink()
    broker2 = FakeBroker(input_tokens=None, output_tokens=None)
    service2 = ab.AssistantService(cfg, broker=broker2, clock=FakeClock())
    res = service2.ask({"question": "本來面目"}, "client")
    assert res["answer"]
    state = json.loads(ledger.read_text(encoding="utf-8"))
    assert state["output_tokens_spent"] == 1000 and state["input_tokens_spent"] > 0
    assert state["input_tokens_reserved"] == 0 and state["output_tokens_reserved"] == 0

    # Out-of-range citations are rejected and still charged reported usage.
    ledger.unlink()
    broker3 = FakeBroker(answer="Unknown source [99].", input_tokens=80, output_tokens=20)
    service3 = ab.AssistantService(cfg, broker=broker3, clock=FakeClock())
    expect_error(lambda: service3.ask({"question": "本來面目"}, "client"), 502, "broker_invalid")
    state = json.loads(ledger.read_text(encoding="utf-8"))
    assert state["input_tokens_spent"] == 80 and state["output_tokens_spent"] == 20

    # A broker report above the reservation fails closed (frozen).
    ledger.unlink()
    broker4 = FakeBroker(answer="Cited [1].", input_tokens=9000, output_tokens=30)
    service4 = ab.AssistantService(cfg, broker=broker4, clock=FakeClock())
    exc = expect_error(lambda: service4.ask({"question": "本來面目"}, "client"), 502, "broker_invalid")
    assert "per-request token limit" in exc.message.lower()
    state = json.loads(ledger.read_text(encoding="utf-8"))
    assert state["frozen"] is True and state["input_tokens_reserved"] == 0
    st = service4.status("client2")
    assert st["available"] is False and st["state"] == "ceiling"
    assert "review" in st["message"].lower()
    expect_error(lambda: service4.ask({"question": "本來面目"}, "client2"), 503, "frozen")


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
    # Disabled service still returns a clear message over HTTP, without broker calls.
    app2 = ab.make_wsgi_app(ab.AssistantService(copy.deepcopy(ab.DEFAULT_CONFIG), broker=FakeBroker()))
    status, _, doc = wsgi_call(app2, "GET", "/assistant-api/status")
    assert status == 200 and doc["available"] is False and "not enabled" in doc["message"].lower()
    status, _, doc = wsgi_call(app2, "POST", "/assistant-api/ask", body)
    assert status == 503 and doc["error"] == "disabled"
    # Status/ask are client-aware for the per-client daily limit.
    cfg3 = base_config(td, corpus, manifest_path)
    cfg3["ledger_path"] = str(td / "ledger-wsgi.json")
    cfg3["client_limits"] = {"requests_per_utc_day": 1, "requests_per_minute": 10}
    app3 = ab.make_wsgi_app(ab.AssistantService(cfg3, broker=FakeBroker(), clock=FakeClock()))
    assert wsgi_call(app3, "POST", "/assistant-api/ask", body, remote="203.0.113.9")[0] == 200
    status, _, doc = wsgi_call(app3, "GET", "/assistant-api/status", remote="203.0.113.9")
    assert status == 200 and doc["available"] is False and doc["state"] == "client_daily_limit"
    status, _, doc = wsgi_call(app3, "GET", "/assistant-api/status", remote="203.0.113.10")
    assert status == 200 and doc["available"] is True


def main() -> int:
    tests = [
        test_approved_config_and_disabled,
        test_token_estimator_regression,
        test_manifest_required_fail_closed,
        test_misconfigured_and_kill_switch,
        test_per_client_limits_and_utc_reset,
        test_global_request_ceiling_approved_defaults,
        test_daily_token_ceilings_and_accounting,
        test_per_request_caps,
        test_owner_reset,
        test_retrieval_references_ephemeral,
        test_context_and_message_bounds,
        test_broker_failures_and_freeze,
        test_cache_bound,
        test_wsgi_surface,
    ]
    for fn in tests:
        with tempfile.TemporaryDirectory() as td_s:
            fn(Path(td_s))
    print(f"OK assistant: {len(tests)} backend tests (no network, fixture corpus, owner-approved limits)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
