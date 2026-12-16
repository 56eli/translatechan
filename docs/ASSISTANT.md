# Optional assistant: design and offline slice

Status: **not deployed; public assistant disabled by default.** This document records the design and the first
repo-local, offline implementation slice (`scripts/assistant_backend.py`, `/assistant.html`, the work-page panel,
and `scripts/test_assistant.py`). No host, container, Caddy, `geo`, secret, environment or deploy change is part of
this milestone. The backend host work order is deferred (owner decision 2026-12-16, option 3A) until this design is
reviewable; the public assistant stays disabled (`"enabled": false` in `docs/assistant-config.example.json`) until
that host work order is approved and deployed. Media stays private/`geo`-only and is never retrieved or displayed
by the assistant (owner decision 5A).

## Owner-approved limits (2026-12-16)

The owner approved these exact limits for the assistant (relayed in the 2026-12-16 issue-loop decision for PR #139);
they are the defaults in `scripts/assistant_backend.py` and the committed example config
`docs/assistant-config.example.json`. The backend reads them from the loaded service config (applied at service
start; restart the service after changing the config file), so the owner can change them in the service config
without code changes:

| Scope | Limit |
| --- | --- |
| Global hard daily ceiling (UTC daily reset) | 100 requests/day, 750,000 input tokens/day, 120,000 output tokens/day |
| Per-request caps | 8,000 input tokens, 1,000 output tokens |
| Per-client/IP limits | 10 requests/day, 2 requests/minute burst |

- Daily counters reset at 00:00 UTC. The persistent ledger (`ledger_path`) records the UTC day, global request and
  token spent/reserved counters, hashed client daily counts, and a fail-closed `frozen` audit flag. No prompt,
  answer, raw client address or token is stored there. The owner can reset the current UTC day immediately with
  `python3 scripts/assistant_backend.py --config <path> --reset-ledger` (writes a fresh ledger for the current UTC
  day and clears client daily counts); the per-minute burst window is in memory and naturally clears within a minute
  or on service restart.
- When any hard daily ceiling is reached, `status` and `ask` return a clear unavailable message until the next UTC
  day or owner reset: global request ceiling, daily input-token ceiling and daily output-token ceiling all return
  503 with a message naming the ceiling and the reset condition; the per-client daily limit returns 503
  `client_daily_limit` for that client with the same "until the next UTC day or until the owner resets the limits"
  wording while other clients remain governed only by the global ceilings. The per-minute burst limit returns 429
  with `Retry-After` and a short-wait message. The owner kill switch remains immediate at any time.
- Per-request input is checked before admission using the deterministic `estimate_tokens` (1 per CJK character plus
  ~4 UTF-8 bytes of other text); requests over 8,000 input tokens are rejected with 400 `input_too_large` and never
  reach the broker. The per-request output cap is sent to the broker as `max_output_tokens`. Before calling the
  broker the request and its input estimate plus the full output cap are reserved atomically under a file lock;
  after the call the ledger settles to broker-reported `usage.input_tokens`/`usage.output_tokens` (falling back to
  the reservations if usage is missing). Transport errors charge the reservations, and a broker report above its
  reservation freezes the ledger until the owner reviews/resets it, so a hard ceiling is never silently overshot.
- Public assistant remains disabled until the deferred host work order is approved and deployed; tests and example
  config never enable public use by themselves.

## Shape

- **Public reading site stays static, deterministic and zero-dependency.** The optional corpus ask box is the
  static surface `/assistant.html` (nav label "Ask"); work pages add a collapsed `Ask about this work or passage
  (optional)` panel. Both are plain HTML/CSS/vanilla JS with no CDN or framework, and neither is needed to read,
  search or cite the corpus.
- **Separate bounded backend.** `scripts/assistant_backend.py` is a small Python-stdlib WSGI application with two
  routes, `GET /assistant-api/status` and `POST /assistant-api/ask` (also `/status`, `/ask` when mounted under a
  stripped prefix). It performs local deterministic retrieval, quota admission, rate limiting, prompt assembly and
  the remote inference call. The future host work order wraps it in its own memory-capped service behind the
  existing Caddy edge on the same origin at `/assistant-api/`; no port is opened in this milestone.
- **Graceful degradation.** The static page reads the endpoint from `<meta name="chanwiki-assistant-api"
  content="/assistant-api">`. If the endpoint is missing, returns an error, or reports disabled/unavailable, the
  panel displays the backend's plain message (or a local "not available right now; the reading site works without
  it" message) and disables the ask button. No reading, search, daily-reading, citation or export behaviour depends
  on the backend.

## Public-library-only retrieval

- The backend reads only committed `data/corpus/<work_id>.json` works marked `included` in the dated manifest
  (`data/manifest/cbeta_chan_manifest.json`). A readable manifest is required: if it is missing, unreadable or
  invalid the service fails closed as `misconfigured`/unavailable and never globs the corpus directory as a
  fallback. Excluded works, translations, curated-only layers, private/backend media and live web content are not
  in the retrieval index or the prompt.
- Retrieval is deterministic lexical matching over normalized CJK text (unique query bigrams with phrase boost)
  plus ASCII work metadata/alias matching, bounded to `retrieval_top_k` (1–10, default 5). Work-only or unit context
  from a work page boosts the context passage and its immediate neighbours; unknown or excluded context is rejected
  with a 400 `invalid_context` error.
- No embeddings, remote retrieval or query expansion are used. A query with no public passage hit returns 422
  `no_passages` and does not call the broker (nor consume a request/token quota). English semantic questions are
  best asked from a work/passage context or with a Chinese term; the model is instructed to say plainly when
  supplied passages do not answer the question.
- Retrieval caching is an in-memory LRU bounded by `cache_entries`; cache keys are SHA-256 hashes of normalized
  query data, never raw prompt text, and are never written to disk.

## For every answer: numbered references

- Every retrieved passage is returned as a numbered reference with `n`, `work_id`, `title`, `author`, `cbeta_id`,
  `unit_id`, `juan`, `heading`, `lb_start`, `lb_end`, `/works/<work_id>.html#<unit_id>` URL, and an 800-character
  bounded `quote` from the public witness text. The reference list is built by the server independent of what the
  model chooses to cite, so every item offered to the model has a verifiable citation.
- The prompt supplies the numbered passages with their locators and requires the model to answer in the user's
  language, preserve original-language Chinese quotations, cite claims with `[n]`, use only the supplied passages,
  and make no invented lineage/teacher/translator/dedication claims or live lookups. Citation markers outside the
  supplied range cause the answer to be rejected (502 `broker_invalid`).
- The browser renders answer text with `textContent` (no model HTML) and reference links only when they match
  `/works/<id>.html#u<N>`. Responses carry `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`; no CORS
  headers are opened.

## Browser-local conversation and ephemeral prompts

- Multi-turn conversation lives only in the browser tab: `sessionStorage` key `chanwiki.assistant.chat.v1:<work-id
  or library>`, cleared by the **Clear conversation** button or when the tab closes. No cookies, `localStorage`
  assistant history, accounts or server transcript are used. The panel discloses this beside the form.
- The backend is stateless: the client sends the question plus at most the last 8 prior `{role, content}` messages
  (total ≤ 12,000 characters) each time. The backend never logs or persists prompts, answers, history or client
  addresses. On disk it writes only numeric quota/reservation state and hashed client daily counts; in memory it
  keeps hashed retrieval-cache keys and hashed per-minute client keys.

## Owner controls and cost safety

All controls live in a JSON config file (path via `CHANWIKI_ASSISTANT_CONFIG` or `--config`) owned by the service;
secrets such as the broker token are read from the environment variable named by `broker_token_env` and are never
placed in config, argv or logs. Built-in defaults are disabled; current limit values are the owner-approved values
above.

- **Owner kill switch:** `enabled: false` (default) disables the service; setting `kill_switch_file` to an existing
  file path or `CHANWIKI_ASSISTANT_KILL_SWITCH=1` turns it off immediately even when enabled. Status returns 200
  with `available: false`, state `kill_switch`/`disabled`, and a clear message; `/ask` returns 503 with that message.
- **Hard daily ceilings and per-client limits:** enforced from `global_limits`, `request_limits` and `client_limits`
  in the loaded service config with the approved defaults above; see the owner-approved limits section for UTC
  reset, owner reset, reservation/settlement, per-request caps, and clear messages. Changing the config file takes
  effect on service restart (owner ledger reset clears the current UTC day's counters, not config values). There is
  no separate monetary field in this slice; the approved ceiling is expressed as daily request and token limits.
- **Public client identity:** `REMOTE_ADDR` by default, or the first `X-Forwarded-For` value only when `trust_proxy`
  is explicitly true behind Caddy. Only SHA-256 hashes of the client identifier are stored in the ledger and memory;
  raw addresses are not stored.
- **Remote inference (`oc-broker`):** `HttpBroker` POSTs JSON `{model, system, messages, max_output_tokens}` with an
  optional `Authorization: Bearer` token from the configured environment variable and expects
  `{"answer": "...", "usage": {"input_tokens": <int>, "output_tokens": <int>}}`. It is injectable for offline tests;
  the default tests make no network call. The exact broker endpoint/auth contract is to be confirmed in the
  deferred host work order.

Example config (`docs/assistant-config.example.json`, placeholders for paths/URL only; public assistant disabled):

```json
{
  "enabled": false,
  "kill_switch_file": null,
  "ledger_path": "/var/lib/chanwiki-assistant/ledger.json",
  "corpus_dir": "/srv/oc1/translatechan/data/corpus",
  "manifest_path": "/srv/oc1/translatechan/data/manifest/cbeta_chan_manifest.json",
  "broker_url": "http://127.0.0.1:PORT/v1/chat",
  "broker_model": "chanwiki-assistant",
  "broker_token_env": "CHANWIKI_ASSISTANT_BROKER_TOKEN",
  "broker_timeout_seconds": 20,
  "retrieval_top_k": 5,
  "max_question_chars": 2000,
  "trust_proxy": true,
  "cache_entries": 128,
  "global_limits": {
    "requests_per_utc_day": 100,
    "input_tokens_per_utc_day": 750000,
    "output_tokens_per_utc_day": 120000
  },
  "request_limits": {
    "input_tokens": 8000,
    "output_tokens": 1000
  },
  "client_limits": {
    "requests_per_utc_day": 10,
    "requests_per_minute": 2
  }
}
```

## API summary

- `GET /assistant-api/status` (client-aware via `REMOTE_ADDR`/trusted proxy) → 200 JSON `{schema, available, state,
  reason, message, public_library_only: true, ephemeral_prompts: true}`. States include `available`, `disabled`,
  `kill_switch`, `ceiling`, `client_daily_limit`, `ledger_unavailable`, `misconfigured`; `reason` names the
  ceiling/guard (`global_request_ceiling`, `input_tokens_ceiling`, `output_tokens_ceiling`, `frozen`, etc.). It
  never returns broker URL or token; limit messages say "until the next UTC day or until the owner resets the
  limits".
- `POST /assistant-api/ask` with JSON `{question, messages?: [{role, content}], context?: {work_id, unit_id?}}` →
  200 `{schema, answer, references: [...], ephemeral: true, public_library_only: true}` or a JSON error
  `{error, message}`: 400 validation/context/`input_too_large`, 413 oversized body (>32 KiB), 422 no passages,
  429 minute burst, 502 broker failure/invalid answer, 503 disabled/kill switch/global daily ceiling
  (`global_request_ceiling`/`input_tokens_ceiling`/`output_tokens_ceiling`)/`client_daily_limit`/`frozen`/ledger
  unavailable.

## Deferred work and verification

The host work order (future) will need the bounded service/container declaration with memory limit, Caddy
same-origin `/assistant-api/` routing, service-owned config/ledger/secret paths, and live broker integration; the
approved limit values travel in the service config (`docs/assistant-config.example.json`), and public assistant
stays `enabled: false` until that work order is approved and deployed. None of that is changed here.

Offline verification in this milestone: `scripts/test_assistant.py` (14 tests: approved config/defaults and
disabled state, ASCII/mixed token-estimator regression, required-manifest fail-closed regression,
misconfiguration/kill switch, per-client daily/minute limits with UTC reset, 100/day global request
ceiling, daily input/output token ceilings and accounting, per-request caps, owner reset/CLI, public-only retrieval
and numbered references, context/message bounds, ephemeral ledger/cache checks, broker failure/usage fallback/
invalid citation/overspend freeze, cache bound, WSGI surface) and the expanded `scripts/test_site.py` contract
(11 surfaces, assistant page/panel, JS session-storage-only conversation, safe references, CSS, sitemap, graceful
unavailable wording). Full-corpus retrieval performance/memory was not benchmarked in this slice; the test fixture
uses one real work plus an excluded private fixture and no live network or host access.
