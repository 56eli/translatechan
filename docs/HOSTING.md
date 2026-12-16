# Hosting Chan Wiki on br1

Status: **live** at `https://chanwiki.duckdns.org` (verified 2026-12-14). The br1 host change was applied through botrunner work orders #1007 and #1008 under the owner's 2026-12-14 go-ahead; the old GitHub Pages site is retired/unpublished once HTTPS was proven live.

## Target design (no new container)

- **Hostname**: `https://chanwiki.duckdns.org` (DuckDNS A record -> `92.5.115.98`, existing DuckDNS updater refreshed once label exists).
- **Edge**: existing `caddy` container from `services/web/docker-compose.yml`, which already publishes ports 80/443 and obtains Let's Encrypt certificates per hostname.
- **Static output directory on host**: `/srv/chanwiki` (dedicated directory, root-created, owned by the deploy user, mode `755`; served read-only by Caddy).
- **Caddy change**: `services/web/conf/Caddyfile` has a `chanwiki.duckdns.org` site block with `root * /chanwiki`, the standard four security headers, `encode gzip`, its own access log `/data/logs/chanwiki.log`, and `file_server`. The `caddy` service mounts host `/srv/chanwiki` read-only at `/chanwiki` (`/srv/chanwiki:/chanwiki:ro` in `services/web/docker-compose.yml`). The container-side path is `/chanwiki`, not `/srv/chanwiki`: `/srv` is already the read-only `./site` mount and a nested mountpoint cannot be created there at container init (fixed in botrunner #1008).
- **DuckDNS change**: the `chanwiki` label resolves to `92.5.115.98`; `chanwiki` is in the authoritative `DUCKDNS_SUBDOMAIN` set in `services/duckdns/docker-compose.yml` and `.env.example` (`geobots,nonduality,dndmcserver,duckdoc,chanwiki`), and the `duckdns` container was recreated via botrunner #1007.
- **Source clone on br1**: `/srv/oc1/translatechan` (oc1-owned) is the dedicated clone used to run gates/deploy. Built output goes to `/srv/chanwiki`; upstream XML cache stays outside the repo and outside the served directory.
- **Explicit deploy command**: `./bin/deploy-chanwiki /srv/chanwiki` runs `./bin/gate`, then `rsync -a --delete --chmod=D755,F644 dist/ /srv/chanwiki/`. It refuses to run if the target is missing/not writable (use the approved deploy context).
- **GitHub Pages**: retired/unpublish once chanwiki is live and verified over HTTPS.

## Disk measurements (2026-12-14 UTC)

- `/` is a 45 GB filesystem with ~1.7 GB free before deployment (97% used).
- Extracted corpus tree: ~155 MB committed JSON; generated `dist/` is ~404 MiB (~424 MB decimal: 61.3 MB search data split into 1.0 MB metadata `assets/search-index.json` + 16 lazy passage shards under `assets/search-shards/` (max 4.2 MB) + 114.3 MB work pages + 243.1 MB per-work citation/JSON exports under `/export/works/`). A repo clone plus one built/deployed copy is roughly 0.8 GB, and gate build plus deploy plus scratch can exceed 1 GB; check free space before redeploying.
- Mobile transfer/parse baseline (Node `JSON.parse`, 2026-12-14 UTC): full old 61.3 MB index 604 ms / 28.3 MB gzip vs 1.0 MB metadata 9 ms / 0.37 MB gzip; one work-filter shard 4.2 MB 23 ms / 1.9 MB gzip.

## Applied host state (2026-12-14)

1. `/srv/chanwiki` exists (owned by `oc1`, mode `755`) and holds the generated static site (266 work pages + search index + curated/index data).
2. Botrunner PR #1007 added the `chanwiki.duckdns.org` Caddy block, read-only Caddy mount, DuckDNS `chanwiki` label, docs, tests, and Caddyfile pin. Botrunner PR #1008 moved the container-side mount/root to `/chanwiki` after runc rejected a nested mountpoint under the read-only `/srv` mount.
3. The live botrunner checkout was fast-forwarded to `1453fcd8` (PR #1008); `caddy` and `duckdns` were recreated; `bin/post-pull-check` confirmed Caddy config parity and running declarations (the only live-inventory FAILs were pre-existing unrelated drift rows in `/etc/cron.d/botrunner-heartbeat` and `/home/oc1/bin/br1-clean`).
4. On 2026-12-14, `curl -sSI https://chanwiki.duckdns.org/` returned HTTP 200 with the four security headers; `/works/t48n2005.html`, the eight surfaces existing at that time, `/assets/search-index.json` (gzip), `/index/people.json` and `/data/manifest.json` returned 200.

Maintenance: update the canonical clone, run `./bin/gate`, then `./bin/deploy-chanwiki /srv/chanwiki`; no Caddy restart is needed for static file updates (the container mount is read-only and the site files are replaced in place). The deploy publishes thirteen HTML surfaces (Sanctuary home, Search, Daily Reading, Works, Book Library, Articles, Parallels, Masters & Lineage, Glossary, Gong'an, Scope & Manifest, Ask the Library, About & Provenance), 266 work pages, published `/articles/<id>.html` article pages, per-work `.txt`/`.json` exports, public-safe `/data/books/*.json` copies, `index/daily.json`, the client-side search metadata index, and its passage shards.

The optional assistant backend (`/assistant-api/`, `docs/ASSISTANT.md`) is **not deployed** and no host/Caddy/container/secret change for it is applied. Its static `/assistant.html` page and work-page panel degrade to an unavailable message when no backend is routed; the host work order is deferred until the design is reviewed (owner decision 2026-12-16, option 3A). The owner-approved 2026-12-16 limits (global daily ceiling 100 requests/day, 750,000 input tokens/day, 120,000 output tokens/day; per-request 8,000 input tokens and 1,000 output tokens; per-client 10 requests/day and 2 requests/minute) are recorded in `docs/ASSISTANT.md` and `docs/assistant-config.example.json`; public assistant stays `enabled: false` until the host work order is approved and deployed.

## Rollback

Remove the `chanwiki.duckdns.org` Caddy block and the compose bind mount, recreate `caddy`, remove the label from `DUCKDNS_SUBDOMAIN` (DuckDNS label itself can be deleted in the panel). `/srv/chanwiki` contains only generated static output and can be removed or redeployed at will.
