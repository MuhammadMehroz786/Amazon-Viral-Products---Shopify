# Amazon → Shopify Automation

Daily automation that imports top 10 Amazon Movers & Shakers into a Shopify store with AI-generated copy and images.

## Setup
1. `python -m venv .venv && source .venv/bin/activate`
2. `pip install -r requirements.txt`
3. `cp .env.example .env` and fill in keys
4. `make run`

## Test
`pytest -q`

See `docs/superpowers/specs/` for design and `docs/superpowers/plans/` for the build plan.

## Deploy to VPS (168.231.115.119)

1. `ssh root@168.231.115.119` and create user `apps` if missing.
2. `mkdir -p /opt/amazon-shopify-automation && chown apps:apps /opt/amazon-shopify-automation`
3. As `apps`: clone repo, copy `.env.example` → `.env`, fill in keys.
4. `make install`
5. `sudo cp deploy/amazon-shopify-automation.service /etc/systemd/system/`
6. `sudo systemctl daemon-reload && sudo systemctl enable --now amazon-shopify-automation`
7. `sudo cp deploy/nginx.conf.example /etc/nginx/sites-available/amazon-shopify-automation.conf`
   `sudo ln -s /etc/nginx/sites-available/amazon-shopify-automation.conf /etc/nginx/sites-enabled/`
   `sudo nginx -t && sudo systemctl reload nginx`
8. `sudo certbot --nginx -d automation.example.com` for HTTPS.
9. Updates: `make deploy` (runs `git pull && pip install && systemctl restart`).

Daily DB backup via cron:
```
0 2 * * * cd /opt/amazon-shopify-automation && make backup-db
```

## Known limitations (v1)

These are intentional v1 scoping decisions — track for v2:

- **No TLS in the nginx example.** Basic Auth over plain HTTP exposes credentials on the wire. Run `sudo certbot --nginx -d automation.example.com` after deploy to add Let's Encrypt TLS, and replace `listen 80` with `listen 443 ssl` + a redirect from 80.
- **No automated DB backup retention.** `make backup-db` creates a daily backup but doesn't prune old ones. Add `find data/backups -name "data-*.db" -mtime +14 -delete` to a daily cron alongside the backup command.
- **APScheduler in-memory job store.** Job state is rebuilt from `settings.schedule_cron` on every process start, which is correct but means there's no persistent record of last-fired time across restarts.
- **No partial-publish rollback on Shopify.** If `productCreate` succeeds but a later mutation fails, the product is left ACTIVE in a broken state. The orchestrator records the failure in `run_events` for manual cleanup. See `pipeline/shopify_publisher.py:publish()` for the note.
- **No inventory sync after import.** Variants are created with `DEFAULT_INVENTORY` (default 100) and never updated from Amazon stock changes.
- **Variant cap of 100 is silent.** Amazon products with >100 variants are truncated without a logged warning. Will need a callback or warning-return from the publisher to surface this.
- **Run Now button is not disabled during an active run** (UX only — the API still returns 409).
- **Dashboard active-run detail does not auto-refresh.** Clicking an in-progress run loads its event log once; refresh the page to see new events. The `/api/runs/active` endpoint is wired but unused by the dashboard.
- **Single-worker assumption.** `app.py` constructs all singletons at import time including a `BackgroundScheduler`. Running under multiple gunicorn/uvicorn workers would produce multiple schedulers all firing the same cron job concurrently.
