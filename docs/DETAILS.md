# Setup and feature details

The short version is in the [README](../README.md). The live site is https://resy-booker.com.

- [Run it](#run-it) · [Accounts](#accounts) · [Features](#features)
- [Hosting](#hosting) · [Production settings on your own machine](#production-settings-on-your-own-machine)
- [Google Maps](#google-maps-ratings-hours-reviews) · [Google Calendar](#google-calendar-optional)
- [How the data pipeline works](#how-the-data-pipeline-works) · [API layout](#api-layout)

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

**Find a table** has the search bar, filters, map and a panel for the restaurant you open. **My places**
and **Events** need an account. **Approvals** is for admins only (accounts listed in `ADMIN_EMAILS`):
suggested restaurants, Resy Credit answers, reported links, then every open discrepancy. Admins also see
each fact's source trail, open issues and the manual-check form in a restaurant's panel.
Other accounts never see any of this, and the API refuses them (403). Every write is credited to
the signed-in account.

**Scope: San Francisco to San Jose.** `REGION=sf_south_bay` (the default in `api/app/settings.py`)
makes the import skip rows outside that area. Widening is a config change, not a code change: clear the database and run
`REGION=california,new_york make seed`, or `REGION=all make seed` for every city. `GET /v1/venues?region=` filters the same way. A
venue's location comes from a hand-entered city table (`api/app/domain/city_centroids.py`); a city
not in it is left out rather than guessed.

Map pins come from OpenStreetMap, Overture Maps or the US Census geocoder. Pearl's data has no addresses, so
`make geocode` puts anything still without a location at a hand-entered city centre, labelled as approximate.

Or run everything in containers: `make up` (db + api + worker), then `make stats`.

## Accounts

Searching needs no account; saving anything does. People sign in with email and password
(bcrypt-hashed), and get a signed token valid for 24 hours that the web app sends with every request.
Ten wrong passwords for one email in 15 minutes lock it out until the 15 minutes pass.
Bookings and the Google Calendar connection belong to the account: two people using the same site
never see each other's bookings or calendar. Set in `api/.env`:

```bash
JWT_SECRET=...        # any long random string: python -c "import secrets; print(secrets.token_urlsafe(48))"
ADMIN_EMAILS=         # comma-separated accounts that approve suggested restaurants; empty: nobody can
ALLOWED_EMAILS=       # optional, comma-separated; empty lets anyone register
```

Anyone signed in can suggest a missing Resy restaurant. It waits in the admin's **Approvals** tab and
is listed only once an admin approves it. Register the admin's account before sharing the site:
emails aren't verified at sign-up.

## Features

**My places.** Two private lists per account: *Want to try* and *Been*. A restaurant is on one or the
other, so marking it *Been* takes it off *Want to try*.

**Opening hours.** Only places open at the chosen date and time are listed as results. Hours come live from
Google (never stored), including holidays in the next seven days; our own record is the fallback. Places
whose hours nobody can confirm are listed separately, and closed ones fold away.

**Meals.** A booking is called Breakfast before 11 AM, Lunch before 4 PM and Dinner after that, here and on
Google Calendar.

**Clashes.** If your date and time overlap a meal you've saved, or a busy event on your connected
Google Calendar, the results say so and *I booked it* asks before saving. A meal counts as two hours.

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
it all. To plan a dinner together, add it to your Google Calendar and share the link.

Bookings and lists are private to each account. The restaurant data is shared, and only an admin can
change it.

## Hosting

The live site is **https://resy-booker.com**, on Render. Every push to `main` redeploys it, so run the
tests first.

`render.yaml` describes the whole hosted app: one Docker web service (the root `Dockerfile` builds
the web app, then runs migrations, the API and the background worker in one container) and a managed
Postgres 16 database on Render's private network. Render
provides HTTPS.

1. Push this repo to GitHub. In Render: **New → Blueprint**, pick the repo, and fill in the values it
   asks for (`sync: false` in `render.yaml`): the Google client ID and the rotated secret, the same
   `GOOGLE_TOKEN_ENCRYPTION_KEY` as `api/.env`, `WEB_URL`, `GOOGLE_REDIRECT_URI`, `ALLOWED_EMAILS`,
   `ADMIN_EMAILS`. `JWT_SECRET` is generated.
2. Copy the data: in the database's **Networking** settings, add your IP to the allow list, put its
   **External Database URL** in `.env.prod` as `RENDER_DATABASE_URL=...`, run `make render-copy`, then
   remove your IP again.
3. Add your domain under the service's **Settings → Custom Domains**, and point its DNS there as Render shows.
   Then set **Render Subdomain** to *Disabled*, so the site has one address. The old `onrender.com`
   address then answers 404.
4. Set the address everywhere it matters. If one is missed, only that feature breaks:

   | Where | Value |
   |---|---|
   | Render → Environment → `WEB_URL` | `https://resy-booker.com` |
   | Render → Environment → `GOOGLE_REDIRECT_URI` | `https://resy-booker.com/v1/google/callback` |
   | Google Cloud → OAuth client → Authorized redirect URIs | `https://resy-booker.com/v1/google/callback` |
   | Google Cloud → Maps key → Website restrictions | `https://resy-booker.com/*` |

**Checks after a deploy:** `/readyz` answers 200 when the database is reachable. Then run one search and look
for Google ratings on the cards: if they're missing, check the Maps key's website restrictions.

In production the interactive API docs are off and `/metrics` needs an admin.

Try the image locally first: `docker build -t resy-booker:prod .`, then run it with `DATABASE_URL` and
the secrets set; it listens on `$PORT` (8000).

## Production settings on your own machine

The live database is Render's. To try production settings locally there is a second Postgres container,
separate from dev: `docker-compose.prod.yml`, container
`resy-booker-prod-db` on `127.0.0.1:5434` (never exposed publicly), its own data volume, and a
generated password in `.env.prod` (gitignored). Every `prod-*` target reads `.env.prod`, so none can
touch the dev database, and none of them touch the live site. (`make render-copy` does: it writes to Render's
database, and refuses if that already has accounts.)

```bash
make prod-db             # start it
make prod-migrate        # bring its schema up to date
make prod-copy-from-dev  # one-time copy of dev; refuses if prod already has accounts (FORCE=1 to replace)
make prod-backup         # dated dump into backups/ (gitignored)
make prod-api            # API against prod on 127.0.0.1:8010, for trying production settings locally
make prod-worker         # background worker against prod
```

## Google Maps: ratings, hours, reviews

Set `VITE_GOOGLE_MAPS_KEY` in `web/.env.local` (and on Render, where it is used at build time). In Google
Cloud, allow the key to use **Maps JavaScript API** and **Places API (New)**. The key is visible in the
page by design, so protect it with website restrictions (including `http://localhost:5174/*` for
development) and a daily quota. Ratings, hours and reviews are shown live with credit to Google and never
stored. Without a key the app still works, using our own record of opening hours.

## Google Calendar (optional)

Each person connects their own calendar on the **Events** tab. Once connected,
**I booked it** puts the meal on your Google Calendar (2 hours, reminder 2 hours before, with
the Resy link to modify or cancel). Click it on the **Events** tab to change its date, time or party size,
or to remove it; the reservation on Resy itself is changed on Resy. **Remind me when it opens** adds a
15-minute event at the moment Resy releases your date, and the **Events** tab shows your week.
Without it, bookings are still saved here, and reminders download as an `.ics` file.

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

The restaurant list started from Pearl's dataset and grew from public web sources (see the caveat in the
[README](../README.md#caveat-why-we-dont-just-check-resy-directly)) and suggestions an admin approved.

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
  admin-only manual checks, stats, `/healthz`, `/readyz` and `/metrics` (Prometheus).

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
api/scripts/      seeding, geocoding, recording facts read from restaurants' own sites, start.sh
web/              Vite + React + MapLibre GL UI (OpenFreeMap tiles, no key needed); in dev it proxies /v1 to the API
```
