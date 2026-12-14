# Hosting Chan Wiki on br1

Status: design accepted by the owner; live host changes are **not yet applied** and require the owner-approved botrunner work order plus the owner creating the DuckDNS `chanwiki` label.

## Target design (no new container)

- **Hostname**: `https://chanwiki.duckdns.org` (DuckDNS A record -> `92.5.115.98`, existing DuckDNS updater refreshed once label exists).
- **Edge**: existing `caddy` container from `services/web/docker-compose.yml`, which already publishes ports 80/443 and obtains Let's Encrypt certificates per hostname.
- **Static output directory on host**: `/srv/chanwiki` (dedicated directory, root-created, owned by the deploy user, mode `755`; served read-only by Caddy).
- **Caddy change**: add a `chanwiki.duckdns.org` site block in `services/web/conf/Caddyfile` with `root * /srv/chanwiki`, the standard four security headers, its own access log `/data/logs/chanwiki.log`, and `file_server`. Add a read-only bind mount `/srv/chanwiki:/srv/chanwiki:ro` to the `caddy` service in `services/web/docker-compose.yml`. Recreate only the `caddy` container via the approved host change.
- **DuckDNS change**: owner creates the `chanwiki` label in the DuckDNS web panel (the updater cannot create labels), then add `chanwiki` to `DUCKDNS_SUBDOMAIN` in the live `services/duckdns/.env` and shipped `.env.example` via the botrunner work order, and restart the duckdns service.
- **Source clone on br1**: dedicated clone of this repository, e.g. `/srv/oc1/translatechan` (oc1-owned), used only to run gates/deploy. Built output goes to `/srv/chanwiki`; upstream XML cache stays outside the repo and outside the served directory.
- **Explicit deploy command**: `./bin/deploy-chanwiki /srv/chanwiki` runs `./bin/gate`, then `rsync -a --delete --chmod=D755,F644 dist/ /srv/chanwiki/`. It refuses to run if the target is missing/not writable (use the approved deploy context).
- **GitHub Pages**: retired/unpublish once chanwiki is live and verified over HTTPS.

## Disk measurements (2026-12-14 UTC)

- `/` is a 45 GB filesystem with ~1.7 GB free before deployment (97% used).
- Extracted corpus tree: ~155 MB committed JSON; generated `dist/` ~181 MB (77 MB search index + 105 MB work pages). A repo clone + deployed output plus build scratch is roughly 0.5 GB; check free space again before applying the work order.

## Botrunner work-order checklist

1. Add DuckDNS label `chanwiki` (owner action) and update `DUCKDNS_SUBDOMAIN` in shipped/live config; verify `getent hosts chanwiki.duckdns.org` -> `92.5.115.98`.
2. Create `/srv/chanwiki` owned by oc1 (mode 755), and clone the canonical repo at `/srv/oc1/translatechan` (or approved path).
3. Update `services/web/conf/Caddyfile` and `services/web/docker-compose.yml`; run botrunner's web tests and its gate/review requirements (this touches the web guard/edge paths, so an independent review is required on the botrunner PR).
4. Recreate `caddy` and restart `duckdns` via the approved host procedure; verify `curl -sSI https://chanwiki.duckdns.org` returns 200 with the standard headers and that the search page/work page render.
5. On the br1 clone run `./bin/deploy-chanwiki /srv/chanwiki` (or deploy the built output) and verify read-only serving; publish incrementally thereafter with the same command.
6. Unpublish the old `56eli.github.io/translatechan` Pages site only after HTTPS chanwiki is proven live.

## Rollback

Remove the `chanwiki.duckdns.org` Caddy block and the compose bind mount, recreate `caddy`, remove the label from `DUCKDNS_SUBDOMAIN` (DuckDNS label itself can be deleted in the panel). `/srv/chanwiki` contains only generated static output and can be removed or redeployed at will.
