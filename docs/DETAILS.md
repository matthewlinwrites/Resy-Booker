# Setup and feature details

The short version is in the [README](../README.md).

## Run it

Needs Docker, [uv](https://docs.astral.sh/uv/) and Node 20+.

```bash
make install     # Python + web deps
make db          # Postgres 16 on localhost:5433
make seed        # migrate + import Pearl's dataset through the job queue + place map pins
make api         # API on http://localhost:8000 (docs at /docs)
make web         # in a second terminal: UI on http://localhost:5174
make test        # unit + integration against Postgres
```

**Find a table** has the search bar, filters, map and a venue panel showing the current answer
per field and its source trail. **Approvals** is for admins only (accounts listed in
`ADMIN_EMAILS`): suggested restaurants to approve, then every open discrepancy with
acknowledge/dismiss. Admins also see a venue's open issues and the manual-check form in its panel.
Other accounts never see any of this, and the API refuses them (403). Every write is credited to
the signed-in account.

**Scope: San Francisco to San Jose.** `REGION=sf_south_bay` (the default in `api/app/settings.py`)
makes the import skip rows outside that area. Widening is a config change, not a code change: clear the database and run
`REGION=california,new_york make seed` (84 rows; the UI then shows a region picker) or
`REGION=all make seed` for every city. `GET /v1/venues?region=` filters the same way. A
venue's location comes from a hand-entered city table (`api/app/domain/city_centroids.py`); a city
not in it is left out rather than guessed.

Map pins are city-level approximations: Pearl's data has no addresses, so `make geocode` places
venues at a hand-entered city centre (no third-party geocoding calls) and the UI labels them as
approximate.

Or run everything in containers: `make up` (db + api + worker), then `make stats`.

## Accounts

Searching needs no account; saving anything does. People sign in with email and password
(bcrypt-hashed), and a signed token valid for 24 hours that the web app sends with every request.
Bookings and the Google Calendar connection belong to the account: two people using the same site
never see each other's bookings or calendar. Set in `api/.env`:

```bash
JWT_SECRET=...        # any long random string: python -c "import secrets; print(secrets.token_urlsafe(48))"
ADMIN_EMAILS=         # comma-separated accounts that approve suggested restaurants; empty: nobody can
ALLOWED_EMAILS=       # optional, comma-separated; empty lets anyone register (fine on localhost only)
```

Anyone signed in can suggest a missing Resy restaurant. It waits in the admin's **Approvals** tab and
is listed only once an admin approves it. Register the admin's account before sharing the site:
emails aren't verified at sign-up.

**My places.** Two private lists per account: *Want to try* and *Been*. A restaurant is on one or the
other, so marking it *Been* takes it off *Want to try*.

**Opening hours.** Only places open at the chosen date and time are listed as results. Hours come live from
Google (never stored), including holidays in the next seven days; our own record is the fallback. Places
whose hours nobody can confirm are listed separately, and closed ones fold away.

**Clashes.** If your date and time overlap a dinner you've saved, or a busy event on your connected
Google Calendar, the results say so and *I booked it* asks before saving. Dinner counts as two hours.

**Google reviews.** Opening a restaurant shows up to five Google reviews (Google's limit), fetched live
in the browser with `VITE_GOOGLE_MAPS_KEY` and never stored. They load only for the restaurant someone
opens, because Google's free monthly allowance for reviews is small.

**Resy Credit.** Resy shows a badge where the credit works. When someone comes back from *Check times
on Resy*, the card asks if they saw it, unless it was checked in the last 14 days. The answer waits
under **Approvals**; the mark changes only after an admin has looked at the page. An admin's own
answer counts as checked.

**Broken links.** Anyone signed in can press *Link broken?* on a restaurant. The restaurant then
leaves search, and its card carries a warning wherever else it shows, until an admin deals with it under
**Approvals**: paste the new Resy link, say the
link works, or mark the restaurant as no longer on Resy, which takes it out of search.

**Share.** Every result card and every upcoming booking has a **Share** button. It copies a link
(on a phone, opens the share sheet) that opens this site on that restaurant, with the date, time and
party filled in. Whoever opens it needs no account; nothing is stored, the link carries
it all. The link opens this site, so the other person needs to be able to reach it: on localhost that
is only you. To plan a dinner together, add it to your Google Calendar and share the link.

Bookings saved in a browser before accounts existed move to the account at first sign-in. The
restaurant data is shared. Corrections and the review queue need an admin:

```bash
ADMIN_EMAILS=you@example.com   # comma-separated; register these accounts before sharing the site
```

## Hosting on Render

`render.yaml` describes the whole hosted app: one Docker web service (the root `Dockerfile` builds
the web app, then runs migrations, the API and the background worker in one container) and a managed
Postgres 16 database on Render's private network. HTTPS and the `*.onrender.com` address come with it.

1. Push this repo to GitHub. In Render: **New → Blueprint**, pick the repo, and fill in the values it
   asks for (`sync: false` in `render.yaml`): the Google client ID and the rotated secret, the same
   `GOOGLE_TOKEN_ENCRYPTION_KEY` as `api/.env`, `WEB_URL`, `GOOGLE_REDIRECT_URI`, `ALLOWED_EMAILS`,
   `ADMIN_EMAILS`. `JWT_SECRET` is generated.
2. Copy the data: in the database's **Networking** settings, add your IP to the allow list, put its
   **External Database URL** in `.env.prod` as `RENDER_DATABASE_URL=...`, run `make render-copy`, then
   remove your IP again.
3. In Google Cloud, add `$WEB_URL/v1/google/callback` to the OAuth client's redirect URIs.

Try the image locally first: `docker build -t resy-booker:prod .`, then run it with `DATABASE_URL` and
the secrets set; it listens on `$PORT` (8000).

## Production database

Production has its own Postgres container, separate from dev: `docker-compose.prod.yml`, container
`resy-booker-prod-db` on `127.0.0.1:5434` (never exposed publicly), its own data volume, and a
generated password in `.env.prod` (gitignored). Every `prod-*` target reads `.env.prod`, so none can
touch the dev database.

```bash
make prod-db             # start it
make prod-migrate        # bring its schema up to date
make prod-copy-from-dev  # one-time copy of dev; refuses if prod already has accounts (FORCE=1 to replace)
make prod-backup         # dated dump into backups/ (gitignored)
make prod-api            # API against prod on 127.0.0.1:8010, for trying production settings locally
make prod-worker         # background worker against prod
```

## Google Calendar (optional)

Each person connects their own calendar on the **Events** tab. Once connected,
**I booked it** puts the dinner on your Google Calendar (2 hours, reminder 2 hours before, with
the Resy link to modify or cancel), **Remove** deletes it, **Remind me when it opens** adds a
15-minute event at the moment Resy releases your date, and the **Events** tab shows your week.
Without it, the same buttons download an `.ics` file.

Setup, in `api/.env` (gitignored):

```bash
GOOGLE_CLIENT_ID=...            # OAuth client, type "Web application"
GOOGLE_CLIENT_SECRET=...
GOOGLE_REDIRECT_URI=http://localhost:8000/v1/google/callback
GOOGLE_TOKEN_ENCRYPTION_KEY=... # python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

In Google Cloud Console, add the redirect URI above to the client's **Authorized redirect URIs**,
enable the Google Calendar API, and (while the app is in Testing) add each person's Google account
as a test user. The app asks only for `calendar.events` (plus `openid email` to show which Google
account is connected). Tokens are stored Fernet-encrypted, one row per account, and refreshed
automatically. Events carry a private tag with the booking's id, so adding the same booking twice
doesn't duplicate it.

## How the data pipeline works

```
Pearl CSV (CC BY 4.0) ─► import_csv job ─► venue matching ─► claims (append-only, with provenance)
                                                                  │
                                       reconcile_venue jobs ◄─────┘
                                                │
                              resolved_fields + discrepancies ─► REST API (/v1/...)
```

- **Claims model:** every observation is an immutable row with its source, method
  (`import` / `regex` / `llm` / `human`), evidence, confidence and timestamp. The current value is
  a deterministic resolution over claims (human > extracted > imported, then newest). Changing the
  rules means recomputing, never losing data.
- **Discrepancy engine:** `conflict`, `stale`, `unverifiable`, `invalid`, `noncanonical_url`,
  `possible_duplicate`. Discrepancies open and auto-close as claims change.
- **Postgres job queue:** `FOR UPDATE SKIP LOCKED`, idempotent enqueue via dedupe keys,
  exponential-backoff retries, and stale-lock recovery. No Redis.
- **Venue matching:** RapidFuzz plus city blocking, exact matches on booking-platform IDs,
  and a review band for near-duplicates.
- **Hygiene checks:** booking links pinned to past dates, legacy URL formats, editorial pages
  used as booking links, missing time zones.
- **API:** search (trigram fuzzy + filters), venue detail, provenance trail, review queue,
  reviewer-key-protected manual claims, stats, `/healthz`, `/readyz` and `/metrics` (Prometheus).

### What it found in Pearl's dataset (147 rows)
- **Liath (Blackrock) is listed twice with contradictory data:** SevenRooms, 41 days ahead
  ("Verified") vs Tock, 42 days ahead ("Unresolved"). Surfaced as 2 conflicts.
- **2 booking links are pinned to past dates** (`?date=2025-05-26`, `?date=2026-12-11`).
- **3 venues have no time zone**, so no exact opening time can be computed.
- **58 release windows are low-confidence** (Pearl's own "Unresolved" label).

## API layout
```
api/app/domain/   pure logic: field registry, schedule parser, URL rules, reconcile
api/app/ingest/   CSV import, matching, claims writer, reconcile job, geocoding
api/app/infra/    models, db, job queue, worker, logging
api/app/routes/   FastAPI routers
api/alembic/      migrations
api/tests/        unit (pure) + integration (real Postgres, migrations under test)
web/              Vite + React + MapLibre GL UI (dark OpenFreeMap vector tiles, globe view, no API key), proxies /v1 to the API
```
