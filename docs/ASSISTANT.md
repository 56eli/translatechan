# Optional assistant: design and offline slice

Status: **not deployed; public assistant disabled by default.** This document records the design and the first
repo-local, offline implementation slice (`scripts/assistant_backend.py`, `/assistant.html`, the work-page panel,
and `scripts/test_assistant.py`). No host, container, Caddy, `geo`, secret, environment or deploy change is part of
this milestone. The backend host work order is deferred (owner decision 2026-12-16, option 3A) until this design is
reviewable; the public assistant stays off until the owner configures a spending ceiling (owner decision 4A, amount
not chosen) and enables it. Media stays private/`geo`-only and is never retrieved or displayed by the assistant
(owner decision 5A).

## Shape

- **Public reading site stays static, deterministic and zero-dependency.** The optional corpus ask box is the
  static surface `/assistant.html` (nav label "Ask"); work pages add a collapsed `Ask about this work or passage
  (optional)` panel. Both are plain HTML/CSS/vanilla JS with no CDN or framework, and neither is needed to read,
  search or cite the corpus.
- **Separate bounded backend.** `scripts/assistant_backend.py` is a small Python-stdlib WSGI application with two
  routes, `GET /assistant-api/status` and `POST /assistant-api/ask` (also `/status`, `/ask` when mounted under a
  stripped prefix). It performs local deterministic retrieval, budget admission, rate limiting, prompt assembly and
  the remote inference call. The future host work order wraps it in its own memory-capped service behind the
  existing Caddy edge on the same origin at `/assistant-api/`; no port is opened in this milestone.
- **Graceful degradation.** The static page reads the endpoint from `<meta name="chanwiki-assistant-api"
  content="/assistant-api">`. If the endpoint is missing, returns an error, or reports disabled/unavailable, the
  panel displays the backend's plain message (or a local "not available right now; the reading site works without
  it" message) and disables the ask button. No reading, search, daily-reading, citation or export behaviour depends
  on the backend.

## Public-library-only retrieval

- The backend reads only committed `data/corpus/<work_id>.json` works marked `included` in the dated manifest
  (`data/manifest/cbeta_chan_manifest.json`). Excluded works, translations, curated-only layers, private/backend
  media and live web content are not in the retrieval index or the prompt.
- Retrieval is deterministic lexical matching over normalized CJK text (unique query bigrams with phrase boost)
  plus ASCII work metadata/alias matching, bounded to `retrieval_top_k` (1–10, default 5). Work-only or unit context
  from a work page boosts the context passage and its immediate neighbours; unknown or excluded context is rejected
  with a 400 `invalid_context` error.
- No embeddings, remote retrieval or query expansion are used. A query with no public passage hit returns 422
  `no_passages` and does not call the broker. English semantic questions are best asked from a work/passage context
  or with a Chinese term; the model is instructed to say plainly when supplied passages do not answer the question.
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
  addresses. On disk it writes only numeric spend/reservation state; in memory it keeps hashed retrieval-cache keys
  and hashed rate-limit client keys.

## Owner controls and cost safety

All controls live in a JSON config file (path via `CHANWIKI_ASSISTANT_CONFIG` or `--config`) owned by the service;
secrets such as the broker token are read from the environment variable named by `broker_token_env` and are never
placed in config, argv or logs. Built-in defaults are disabled and have **no monetary ceiling**.

- **Owner kill switch:** `enabled: false` (default) disables the service; setting `kill_switch_file` to an existing
  file path or `CHANWIKI_ASSISTANT_KILL_SWITCH=1` turns it off immediately even when enabled. Status returns 200
  with `available: false`, state `kill_switch`/`disabled`, and a clear message; `/ask` returns 503 with that message.
- **Hard spending ceiling:** `spending_ceiling_micros` must be a positive integer chosen by the owner (no default
  exists in the repo). `max_request_cost_micros` is the configured upper bound reserved before each broker call.
  The persistent ledger (`ledger_path`) atomically tracks `spent_micros`, `reserved_micros` and `frozen` under a
  file lock. A call is admitted only when `spent + reserved + max_request_cost <= ceiling`. After the call the
  reservation is settled to the broker-reported `cost_micros` (or the reservation if cost is missing); transport
  errors/timeouts keep the reservation as spend so an unknown spend can never exceed the ceiling; a reported cost
  above the reservation freezes the ledger until the owner reviews it. When the ceiling is unset, reached, or the
  ledger is frozen, status and ask return clear unavailable messages and no broker call is made. The owner has not
  yet chosen an amount; tests use small synthetic fixture amounts only.
- **Public rate limits/quotas:** in-memory sliding windows per hashed client key (`REMOTE_ADDR`, or first
  `X-Forwarded-For` only when `trust_proxy` is explicitly true behind Caddy), with configurable defaults of 6/minute
  and 100/day. Over-limit requests return 429 with `Retry-After` and a plain message. Keys are SHA-256 hashes of the
  client identifier; raw addresses are not stored.
- **Remote inference (`oc-broker`):** `HttpBroker` POSTs JSON `{model, system, messages, max_output_tokens}` with an
  optional `Authorization: Bearer` token from the configured environment variable and expects
  `{"answer": "...", "cost_micros": <int>}`. It is injectable for offline tests; the default tests make no network
  call. The exact broker endpoint/auth contract is to be confirmed in the deferred host work order.

Example config shape (values are placeholders; no ceiling amount is chosen here):

```json
{
  "enabled": false,
  "kill_switch_file": null,
  "spending_ceiling_micros": null,
  "max_request_cost_micros": null,
  "ledger_path": "/var/lib/chanwiki-assistant/ledger.json",
  "corpus_dir": "/srv/oc1/translatechan/data/corpus",
  "manifest_path": "/srv/oc1/translatechan/data/manifest/cbeta_chan_manifest.json",
  "broker_url": "http://127.0.0.1:PORT/v1/chat",
  "broker_model": "chanwiki-assistant",
  "broker_token_env": "CHANWIKI_ASSISTANT_BROKER_TOKEN",
  "broker_timeout_seconds": 20,
  "retrieval_top_k": 5,
  "max_output_tokens": 512,
  "max_question_chars": 2000,
  "rate_limit_per_minute": 6,
  "rate_limit_per_day": 100,
  "trust_proxy": true,
  "cache_entries": 128
}
```

## API summary

- `GET /assistant-api/status` → 200 JSON `{schema, available, state, message, public_library_only: true,
  ephemeral_prompts: true}`. States include `available`, `disabled`, `kill_switch`, `no_ceiling`, `ceiling`,
  `ledger_unavailable`, `misconfigured`. It never returns the ceiling amount, broker URL or token.
- `POST /assistant-api/ask` with JSON `{question, messages?: [{role, content}], context?: {work_id, unit_id?}}` →
  200 `{schema, answer, references: [...], ephemeral: true, public_library_only: true}` or a JSON error
  `{error, message}`: 400 validation/context, 413 oversized body (>32 KiB), 422 no passages, 429 rate/quota,
  502 broker failure/invalid citation, 503 disabled/kill switch/ceiling/ledger unavailable.

## Deferred work and verification

The host work order (future) will need the bounded service/container declaration with memory limit, Caddy
same-origin `/assistant-api/` routing, service-owned config/ledger/secret paths, owner-chosen ceiling and
`max_request_cost_micros`, and live broker integration; none of that is changed here.

Offline verification in this milestone: `scripts/test_assistant.py` (9 tests: disabled/no-ceiling/kill-switch
messages, ceiling/reservation/freeze behavior, public-only retrieval and numbered references, context handling,
ephemeral ledger/cache checks, message/body bounds, rate/quota limits, broker failure and invalid citations, cache
bound, WSGI surface) and the expanded `scripts/test_site.py` contract (11 surfaces, assistant page/panel, JS
session-storage-only conversation, safe references, CSS, sitemap, graceful unavailable wording). Full-corpus
retrieval performance/memory was not benchmarked in this slice; the test fixture uses one real work plus an
excluded private fixture and no live network or host access.
