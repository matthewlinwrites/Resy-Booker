# resy-booker: Dining Intelligence

A backend service that enriches restaurant records with **provenance-tracked booking metadata**.
For each venue it answers four questions:

1. **Where** can I book it? (provider + canonical booking link)
2. **When** should I book? (structured release rule → exact opening time, Day 2)
3. **Can I book for my party size?** (Day 2)
4. **Can I use my Amex Resy credit?** (recorded by hand, dated, never inferred)

See [BUILD_PLAN.md](BUILD_PLAN.md) for the full 2-day plan.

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

**Scope: San Francisco Bay Area.** `REGION=bay_area` (the default in `api/app/settings.py`)
makes the import skip rows outside the Bay Area: 11 of Pearl's 147 rows are kept (San Francisco 9,
Napa 1, Petaluma 1). Widening is a config change, not a code change: clear the database and run
`REGION=california,new_york make seed` (84 rows; the UI then shows a region picker) or
`REGION=all make seed` for every city. `GET /v1/venues?region=` filters the same way. A
venue's location comes from a hand-entered city table (`api/app/domain/city_centroids.py`); a city
not in it is left out rather than guessed.

Map pins are city-level approximations: Pearl's data has no addresses, so `make geocode` places
venues at a hand-entered city centre (no third-party geocoding calls) and the UI labels them as
approximate.

Or run everything in containers: `make up` (db + api + worker), then `make stats`.

## Accounts

Each person signs in with their own account, the same way as `~/travel-bot`: email and password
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

**Shared lists.** The heart on a restaurant puts it on your list. In **Lists**, *Invite someone* makes a
link that works once and lasts 7 days; whoever joins sees the list and adds their own hearts, and places
you both picked come first. Lists share picks and names only, never bookings or calendars. The link
opens this site, so the other person needs to be able to reach it: on localhost that is only you.

Bookings saved in a browser before accounts existed move to the account at first sign-in. The
restaurant data is shared. Anyone signed in can report whether a venue takes the Resy credit; every
other correction, and the review queue, needs an admin:

```bash
ADMIN_EMAILS=you@example.com   # comma-separated; register these accounts before sharing the site
```

## Google Calendar (optional)

Each person connects their own calendar on the **Upcoming** or **Calendar** tab. Once connected,
**I booked it** puts the dinner on your Google Calendar (2 hours, reminder 2 hours before, with
the Resy link to modify or cancel), **Remove** deletes it, **Remind me when it opens** adds a
15-minute event at the moment Resy releases your date, and the **Calendar** tab shows your week.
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

## What Day 1 built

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

## Guardrails (by design)
- **No automated access to Resy, Tock, OpenTable or SevenRooms:** no scraping, no private APIs,
  no availability polling, no booking. Their URLs are parsed as strings and never fetched. Facts
  from those sites, such as Resy credit eligibility, are entered by a human via `POST /v1/claims`
  with the URL they looked at.
- Amex Resy credit eligibility is `human_only` in the field registry, and it goes stale after
  14 days.
- Release-window data © Pearl, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
  (see `data/LICENSE-DATA.md`). Each imported claim records its source and license.
- Geocoding uses public-domain Census data, or Nominatim (opt-in, 1 request/second, identified
  User-Agent). No cached Google content.
- Not affiliated with Pearl, Resy, Tock, OpenTable, SevenRooms or American Express.

## Layout
```
api/app/domain/   pure logic: field registry, schedule parser, URL rules, reconcile
api/app/ingest/   CSV import, matching, claims writer, reconcile job, geocoding
api/app/infra/    models, db, job queue, worker, logging
api/app/routes/   FastAPI routers
api/alembic/      migrations
api/tests/        unit (pure) + integration (real Postgres, migrations under test)
web/              Vite + React + MapLibre GL UI (dark OpenFreeMap vector tiles, globe view, no API key), proxies /v1 to the API
```
