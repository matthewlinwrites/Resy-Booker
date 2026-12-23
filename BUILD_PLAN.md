# Pearl Dining Intelligence: 2-day build plan

> **This is the original plan from Dec 19, 2026, kept for history.** The app changed a lot since.
> See the [README](README.md) for what was built.

**Goal:** a backend service that answers, for any Pearl restaurant:
1. **Where** can I book it? (provider + canonical, dated deep link)
2. **When** should I book? (release rule → exact `opens_at` for *my* dining date, in the venue's time zone)
3. **Can I book for my party size?** (min/max, walk-in policy, large-party contact)
4. **Can I use my Amex Resy credit?** (`eligible` / `not_eligible` / `unknown`, with evidence and a date)

It also needs a thin web UI: search bar + Google Map + filters + a discrepancy review screen.
The emphasis is the backend: **every fact has provenance, conflicts are detected, and verification is auditable.**

---

## 0. What I verified about the inputs (2026-12-19)

| Input | Status | Notes |
|---|---|---|
| `joinpearl.co/data/restaurant-release-windows.csv` | ✅ Real, **CC BY 4.0** | 147 rows, 40 cities. Platforms: resy 131, sevenrooms 6, opentable 5, tock 5. `review_status`: Verified 69 / Partial 19 / **Unresolved 59**. `public_source_audit`: Matched 44 / Corrected 9 / **Unverifiable 94**. 14 LA rows + 9 SF rows. Columns: `venue, city, platform, days_ahead, release_time_local, time_zone, schedule, review_status, last_reviewed, source_url, public_source_audit, verification_status, verified_on` |
| Other Pearl CSVs (Michelin history, hardest reservations, openings…) | ✅ CC BY 4.0 | Optional enrichment. The Chicago and Bangkok booking CSVs show **no license link**, so don't use them |
| Amex Resy credit | ⚠️ Rules changed | Since **Aug 1 2026**, a venue must be **flagged eligible on Resy.com/app at the time of purchase**, and eligibility is "subject to change at any time." Select **Tock** venues were added Sep 15 2026. So you **can't derive eligibility from "is on Resy."** It must be observed, dated and evidenced |
| Resy data access | ❌ No public API | Partner API only. Resy says it doesn't permit unapproved bots or agents to access the platform. **No automated access to resy.com or api.resy.com, of any kind** |
| Google Maps Platform | ⚠️ Caching limits | `place_id` may be stored indefinitely. Other Places content (names, ratings, hours, photos) **must not be cached** beyond what the terms allow |
| Example rows in your note (Azizam 10–15, Mother Wolf 14 days at 9 AM, etc.) | ❓ Unverified | Re-check each one by hand on Day 1 before putting it in the demo |

---

## 1. Legal and ToS guardrails (non-negotiable, put them in the README)

1. **Resy, Tock, OpenTable, SevenRooms: zero automated access.** No scraping, no crawling, no headless browsers, no calls to their private APIs, no availability polling, no auto-booking. Resy facts (credit flag, party limits shown on Resy) are entered **by a human** who looked at the public page in a normal browser. The record stores the URL, timestamp, reviewer and a note. Viewing a public page and writing down a fact is fine. A bot is not.
2. **Restaurants' own websites: polite, minimal fetching only.** Check `robots.txt` (and honor it), cap at **1 request per domain per 10 s**, use an identifiable User-Agent with a contact, fetch only pages linked as booking/FAQ/contact, and fetch on demand (no broad crawl). Store **extracted facts + a short evidence quote (≤ 300 chars) + a SHA-256 hash of the page**, not full page copies. Facts aren't copyrightable, but wholesale copies of pages can be.
3. **Pearl CSV: CC BY 4.0 attribution.** Show "Release-window data © Pearl, CC BY 4.0" in the UI and README, and record `source=pearl_csv` on every imported claim.
4. **Google Maps Platform:** store only `place_id`. Fetch any display details live in the browser. Show the Google attribution, and restrict the API key by HTTP referrer and API. Get coordinates from the **US Census Geocoder** (public domain, free), not from cached Google responses.
5. **Trademarks:** use "Resy" and "Amex" as plain text facts only. No logos, nothing implying endorsement. Add a disclaimer: *"Not affiliated with Resy or American Express. Eligibility can change; confirm on Resy before paying."*
6. **No personal data:** no user accounts or PII in the MVP. Reminders are `.ics` downloads, so there's no stored email or phone number.
7. **The pitch says it plainly:** Level 3 (live availability, in-app booking) **requires** Resy's partner API. The MVP proves the data model and the click-through value, which is what makes that partner conversation possible.

---

## 2. Architecture

```
                ┌─────────────────────────── Ingestion ───────────────────────────┐
 Pearl CSV ───► │ import_csv ─► match_venue ─► fetch_source ─► extract ─► validate │
 (CC BY 4.0)    │                 │  RapidFuzz    robots+rate   Ollama     Pydantic │
 Manual entry ─►│                 │  + Census     limited       JSON mode  + rules  │
 (Resy facts)   │                 ▼  geocoder                                       │
                │           venue_external_ids                                     │
                └────────────────────────────────┬─────────────────────────────────┘
                                                 ▼  every fact = one row
                                      ┌──────── claims ────────┐  (append-only, with provenance)
                                      └──────────┬─────────────┘
                                   reconcile (precedence + freshness rules)
                                    ┌────────────┴─────────────┐
                                    ▼                          ▼
                        resolved_booking (view)        discrepancies ─► review queue (human)
                                    │                                        │ approve/override
                                    ▼                                        ▼ (writes a 'human' claim)
                          FastAPI REST API  ◄── Postgres job queue (SKIP LOCKED) + scheduler
                                    │
                    Next.js UI (search + Google Map + review screen)
```

**Key design decision: a claims-based (provenance-first) data model.** Don't overwrite fields. Each observation, whether from the CSV, a venue site, an LLM extraction or a human, is an immutable `claim`. The "current truth" is a deterministic **resolution** over the claims. That gives you, for free:
- **Discrepancy detection:** active claims for the same field disagree
- **Audit trail:** who said what, when, and from which source
- **Freshness/staleness:** `observed_at` + a time-to-live per field
- **Easy reprocessing:** change the resolution rules and recompute without losing data

This is the part to talk about in the interview.

### Stack (all free for the MVP)

| Layer | Choice | Why |
|---|---|---|
| API | **Python 3.12 + FastAPI + Pydantic v2** | Typed contracts, auto OpenAPI docs to show them |
| DB | **PostgreSQL 16** + `pg_trgm` + `citext` | Fuzzy search in SQL. JSONB for claim values |
| ORM/migrations | **SQLAlchemy 2.0 (async) + Alembic** | Real migrations from commit #1 |
| Jobs | **Postgres-backed queue** (`SELECT … FOR UPDATE SKIP LOCKED`), worker process | No Redis/Celery to run. Exactly-once-ish, retries, visible in SQL |
| Scheduling | APScheduler in the worker (re-verify stale rows nightly) | One process, no cron infrastructure |
| Matching | **RapidFuzz** (`token_set_ratio`) + city/address blocking | Fast, explainable scores |
| Geocoding | **US Census Geocoder** | Public domain, free, storable |
| Extraction | **Ollama** (e.g. `llama3.1:8b` or `qwen2.5:7b`) with JSON-schema output + regex prefilter | Local, $0. Behind an `Extractor` interface |
| HTTP | `httpx` + `urllib.robotparser` + per-domain token bucket | Polite fetching |
| Time | `zoneinfo` | DST-correct release math |
| Frontend | **Next.js** (App Router) + `@vis.gl/react-google-maps` | Map + search + review in about 3 pages |
| Infra | **Docker Compose** (api, worker, db, ollama) · GitHub Actions CI · deploy to Fly.io/Render (optional) | One `make up` |
| Observability | `structlog` JSON logs, `/healthz` + `/readyz`, `/metrics` (Prometheus format via `prometheus-client`) | Shows production habits cheaply |
| Tests | `pytest` + `testcontainers` Postgres, golden-file extraction tests | Real DB in tests |

**Jev:** not required. But define `Extractor` and `Classifier` as interfaces, so you can say: "the 'does this page mention a release policy?' gate is a classifier interface. Today it's a regex plus Ollama. Jev would drop in there to cut LLM calls." That's an AI-forward talking point with zero dependency.

---

## 3. Data model (Postgres)

```sql
-- Core identity
venues(
  id uuid pk, name citext, city citext, country text default 'US',
  address text, lat double precision, lng double precision,
  time_zone text not null,                 -- IANA, e.g. America/Los_Angeles
  pearl_slug text unique,                  -- e.g. coqodaq (when known)
  created_at timestamptz, updated_at timestamptz
);
create index on venues using gin (name gin_trgm_ops);

venue_external_ids(
  venue_id uuid fk, system text,           -- 'google_place' | 'resy' | 'tock' | 'opentable' | 'sevenrooms' | 'pearl'
  external_id text,                        -- place_id / resy city+slug / tock slug
  match_score real, matched_by text,       -- 'exact' | 'fuzzy' | 'human'
  primary key (system, external_id)
);

-- Provenance
sources(
  id uuid pk, kind text,                   -- 'pearl_csv' | 'venue_site' | 'manual_resy_check' | 'manual_other'
  url text, fetched_at timestamptz, http_status int,
  content_sha256 text, robots_allowed bool, license text   -- e.g. 'CC-BY-4.0'
);

claims(                                    -- append-only
  id bigserial pk, venue_id uuid fk, field text,           -- see field registry below
  value jsonb not null, source_id uuid fk,
  method text,                             -- 'import' | 'llm' | 'regex' | 'human'
  evidence text,                           -- ≤300 chars, must appear verbatim in the source (LLM claims)
  confidence real, observed_at timestamptz,
  actor text,                              -- reviewer id / 'system'
  superseded_by bigint null
);
create index on claims (venue_id, field, observed_at desc);

-- Derived
discrepancies(
  id bigserial pk, venue_id uuid, field text,
  claim_ids bigint[], kind text,           -- 'conflict' | 'stale' | 'unverifiable' | 'invalid'
  status text default 'open',              -- 'open' | 'resolved' | 'dismissed'
  resolution_claim_id bigint null, created_at, resolved_at
);

jobs(                                      -- Postgres queue
  id bigserial pk, kind text, payload jsonb, status text,  -- queued|running|done|failed
  attempts int, run_after timestamptz, last_error text, locked_by text, locked_at timestamptz,
  dedupe_key text unique                   -- idempotency: e.g. 'extract:{venue}:{sha}'
);

audit_log(id bigserial, actor text, action text, entity text, entity_id text, diff jsonb, at timestamptz);
```

**Field registry** (each field has a value schema, a time-to-live and a precedence order):

| field | value (Pydantic) | Time to live | Precedence (high → low) |
|---|---|---|---|
| `reservation_provider` | `{provider: resy\|tock\|opentable\|sevenrooms\|phone\|walk_in_only\|none}` | 90 d | human > venue_site > pearl_csv |
| `booking_url` | `{url, provider_venue_id}` | 90 d | human > venue_site > pearl_csv |
| `release_rule` | `{type: rolling, days_ahead, time_local}` \| `{type: monthly, day_of_month, months_ahead, time_local}` \| `{type: nth_weekday, ...}` \| `{type: unknown, note}` | 30 d | human > venue_site(llm, evidence ok) > pearl_csv |
| `party_size` | `{min, max, large_party_contact?}` | 60 d | human > venue_site > pearl_csv |
| `walk_ins` | `{accepted: bool, note}` | 60 d | human > venue_site |
| `resy_credit` | `{status: eligible\|not_eligible\|unknown}` | **14 d** | human (manual Resy check) only |

`resolved_booking` = a view (or a materialized view refreshed on each claim insert) that picks, per (venue, field), the highest-precedence, non-expired, non-superseded claim, and exposes `verification_status`:
- `verified`: the winning claim is `human`, or two independent sources agree
- `single_source`: one source, not contradicted
- `conflict`: an open discrepancy exists
- `stale`: the winner is past its time to live
- `unknown`: no claims

---

## 4. Pipeline (each step is an idempotent job)

1. **`import_csv`:** parse the Pearl CSV and validate rows with Pydantic. Map `schedule` free text to structured `release_rule` types with a small rule-based parser. The rows I saw: "15th of each month for the following month", "Rolling 6 weeks (42 calendar days)", "First Tuesday of each month…", "Rolling 90 calendar days; clock time not disclosed". Anything unparsed becomes `{type: unknown, note: raw}` plus a discrepancy of kind `unverifiable`. Every row becomes claims with `source.kind=pearl_csv, license=CC-BY-4.0`.
2. **`match_venue`:**
   - Block by city, then score name with RapidFuzz `token_set_ratio` after normalizing (lowercase, strip "restaurant", "the", punctuation, accents; `’` → `'`).
   - ≥ 92 auto-match, 75–92 → the review queue, < 75 → new venue.
   - Address → lat/lng via the Census geocoder, stored.
   - Optional: look up the Google `place_id` (ID-only field mask, the cheapest tier; **check current pricing first**) and store only the ID.
   - **Accuracy metric:** hand-label 50 pairs → report precision/recall at each threshold (`scripts/eval_matching.py`).
3. **`fetch_source`** (venue sites only): resolve the restaurant's own website from the CSV `source_url` when it isn't a booking-platform domain, or from manual entry. Check robots.txt → rate-limited GET → store hash and metadata, and extract visible text in memory (`selectolax`). **Domain blocklist:** resy.com, exploretock.com, opentable.com, sevenrooms.com, api.resy.com. The fetcher refuses them in code, and a unit test proves it.
4. **`extract`:**
   - Prefilter: a regex for `reserv|book|days in advance|weeks|walk-?in|party of|large part|private dining`. No hit means no LLM call.
   - Ollama with **JSON schema output** → `ExtractedBooking` (Pydantic).
   - **Hallucination guard:** each extracted field must include an `evidence` quote that is a **verbatim substring** of the page text (whitespace-normalized). Otherwise the claim is dropped. This is deterministic and easy to explain.
   - Golden tests: 10 saved text snippets → expected JSON.
5. **`validate`:** checks like `0 ≤ days_ahead ≤ 400`, `min ≤ max ≤ 50`, a valid IANA time zone, a URL host that matches the provider, and a `booking_url` that matches the provider's URL pattern. Failures become a discrepancy of kind `invalid`.
6. **`reconcile`:** for each affected (venue, field), compare active claims and open or close discrepancies. **Normalize before comparing**, e.g. "4 weeks" == 28 days, and treat "29 days at 10:00" vs "30 days at 10:00" as a conflict. Also catch the **bugs we actually saw** on joinpearl.co: dated deep links in the past (`date=2025-02-14`) and non-canonical Resy URL formats (`/cities/ny/daniel` vs `/cities/new-york-ny/venues/...`). Those become `invalid` discrepancies.
7. **`review`** (human, via UI): approve a claim, override with a value, or dismiss. This writes a `human` claim + an audit_log entry. **Manual Resy checks are done here:** the reviewer opens the venue's Resy page in their own browser, then records the credit flag and party sizes, with the URL and a note.
8. **Scheduler:** nightly, enqueue `fetch_source` for venues whose claims passed their time to live. Mark `resy_credit` stale after 14 days, so the UI shows "last checked Dec 19."

---

## 5. API (FastAPI, versioned `/v1`)

| Method | Path | Answers / purpose |
|---|---|---|
| GET | `/v1/venues?q=&city=&provider=&resy_credit=eligible&party_size=6&bbox=` | Search (pg_trgm) + filters + map bounding box. Paginated with a cursor |
| GET | `/v1/venues/{id}` | Venue + resolved booking summary |
| GET | `/v1/venues/{id}/booking?date=2027-01-18&party_size=4` | **All four questions in one response** (see below) |
| GET | `/v1/venues/{id}/release-window?date=2027-01-18` | `opens_at` (ISO with the venue's time zone + UTC), `rule`, `human_text` |
| GET | `/v1/venues/{id}/release-window.ics?date=` | Calendar reminder for the drop (no PII) |
| GET | `/v1/venues/{id}/claims` | Full provenance trail |
| POST | `/v1/venues/verify` | `{venue_id \| name+city, url?}` → enqueue the pipeline, returns `job_id` |
| GET | `/v1/jobs/{id}` | Job status |
| GET | `/v1/verification/discrepancies?status=open&kind=&city=` | Review queue |
| POST | `/v1/verification/discrepancies/{id}/resolve` | `{action: approve\|override\|dismiss, claim_id?, value?, note}` |
| POST | `/v1/claims` | Manual claim (e.g. a Resy credit check). Requires `X-Reviewer-Key` |
| GET | `/v1/stats` | Demo metrics (below) |
| GET | `/healthz`, `/readyz`, `/metrics` | Ops |

Example `GET /v1/venues/{id}/booking?date=2027-01-18&party_size=4`:
```json
{
  "venue": {"id": "…", "name": "Izakaya Rintaro", "city": "San Francisco", "time_zone": "America/Los_Angeles"},
  "where": {"provider": "resy", "booking_url": "https://resy.com/cities/san-francisco-ca/venues/izakaya-rintaro",
            "deep_link": "…?date=2027-01-18&seats=4", "status": "verified"},
  "when":  {"rule": {"type": "rolling", "days_ahead": 27, "time_local": "10:00"},
            "opens_at": "2026-12-22T10:00:00-08:00", "opens_at_utc": "2026-12-22T18:00:00Z",
            "already_open": false, "human_text": "Opens 27 days ahead at 10:00 AM PT", "status": "verified"},
  "party": {"requested": 4, "bookable_online": true, "min": 1, "max": 6, "walk_ins": {"accepted": true}, "status": "single_source"},
  "resy_credit": {"status": "unknown", "last_checked": null,
                  "disclaimer": "Not affiliated with Resy or American Express. Confirm on Resy before paying."},
  "sources": [{"kind": "pearl_csv", "license": "CC-BY-4.0", "url": "https://joinpearl.co/data/restaurant-release-windows"}],
  "generated_at": "2026-12-19T20:00:00Z"
}
```
(The values above only illustrate the response shape. Fill them from real verified data.)

**Release math detail worth showing:** compute `opens_at` with `zoneinfo` in the **venue's** time zone, including DST transitions. Use calendar arithmetic for `monthly` and `nth_weekday` rules. Include property-based tests (`hypothesis`) for DST weeks.

---

## 6. Frontend (keep it thin: about 4 hours)

- **`/`**: search bar (debounced → `/v1/venues?q=`) + Google Map (`@vis.gl/react-google-maps`, markers from our stored lat/lng) + filter chips: *Resy credit eligible*, *Party size* stepper, *Dining date* picker, *Provider*. Click a marker or row to open a side drawer with the four answers, a "Book on {provider}" deep link, and an "Add drop reminder (.ics)" button.
- **`/review`**: discrepancy table (kind, field, conflicting values side by side, sources). Approve, override or dismiss, plus a "Record manual Resy check" form.
- **`/stats`**: the demo numbers.
- Footer: CC BY attribution, Google attribution, not-affiliated disclaimer.

---

## 7. Two-day schedule (≈ 16–18 focused hours)

### Day 1: data platform (backend-heavy)
| Block | Deliverable |
|---|---|
| H0–1 | Repo, `docker-compose.yml` (db, api, worker, ollama), Makefile, ruff/mypy/pytest, GitHub Actions CI (lint + tests on testcontainers) |
| H1–3 | Alembic migration: all tables + indexes. SQLAlchemy models. Field registry + Pydantic value schemas |
| H3–4 | Postgres job queue (enqueue, claim with `SKIP LOCKED`, retry with backoff, dedupe key) + worker loop + tests |
| H4–5 | `import_csv` + `schedule` text → `release_rule` parser + tests on the 5 real schedule strings |
| H5–6.5 | `match_venue` (RapidFuzz + Census geocoder) + `scripts/eval_matching.py` with 50 hand labels |
| H6.5–8 | `reconcile` + `resolved_booking` view + discrepancy rules (conflict / stale / invalid / unverifiable, including past-dated deep links and non-canonical URLs) |
| **End of Day 1** | `make seed` loads 147 venues. Discrepancies are computed from the CSV alone. `/v1/stats` works |

### Day 2: verification, API, UI, demo
| Block | Deliverable |
|---|---|
| H0–1.5 | Polite fetcher (robots check, per-domain rate limit, platform-domain blocklist + test) + text extraction |
| H1.5–3 | Ollama extractor with JSON-schema output + verbatim-evidence guard + 10 golden tests. Behind the `Extractor` interface |
| H3–4.5 | FastAPI routes (§5), release-window math with DST tests, `.ics`, reviewer key on write endpoints, OpenAPI docs |
| H4.5–5.5 | **Manual verification sprint:** 25–40 LA/SF venues. Prioritize the CSV's *Unresolved* LA rows (American Beauty, Barsha, Felix Trattoria, Ladyhawk, Little Fish, Lucia, Morihiro, MUSE, Wilde's) and record Resy credit + party sizes by hand |
| H5.5–8 | Next.js: map + search + filters + drawer, `/review`, `/stats` |
| H8–9 | README (architecture diagram, guardrails, how to run), 3-minute demo script, record a Loom backup. Optional Fly.io deploy |

### Cut list if behind (in this order)
1. Deploy (run locally for the demo)
2. `/stats` page (show the JSON endpoint instead)
3. Google `place_id` lookup (keep Census lat/lng)
4. Scheduler / nightly re-verify (describe it, show the job kind)
5. LLM extraction (fall back to manual + regex. The claims model still shows the architecture)

**Never cut:** the claims/provenance model, the discrepancy engine, release math with time zones, tests, and the guardrails.

---

## 8. Demo metrics (`/v1/stats`, all computed, none hand-typed)
- Venues imported / matched (auto vs. human) and **matching precision/recall** on the 50-pair labeled set
- Release rules: verified / single-source / conflict / unknown. **How many of the 59 "Unresolved" are now resolved**
- Discrepancies found by kind, including **stale or past-dated booking links** and **non-canonical URLs**
- **Resy-credit-eligible venues confirmed** (manual, dated)
- Extraction: pages fetched, LLM calls avoided by the prefilter, claims dropped by the evidence guard

---

## 9. What to say about "the Resy problem" (three levels)
| Level | What | How | In MVP? |
|---|---|---|---|
| 1 | Know *where* and *whether* (provider, credit, party rules) | Verified registry with provenance | ✅ |
| 2 | Help users *succeed* (dated deep links, drop reminders, pointing to Resy's own Notify) | Release math + `.ics` + deep links | ✅ |
| 3 | Live availability + in-app booking | **Resy partner API** (Amex has said upgraded partner APIs are coming) | ❌ Interface stub only: a `ProviderAdapter.availability()` that raises `NotAuthorized` until there's a partnership |

> "I didn't touch Resy's private API on purpose. What I built is the system you'd plug the partner API into: a provenance-tracked venue registry, a discrepancy engine and release-time math. It already found N stale links and resolved M of your 59 unresolved release windows."

---

## 10. Repo layout
```
resy-booker/
  docker-compose.yml  Makefile  README.md  .github/workflows/ci.yml
  api/
    app/main.py  app/routes/{venues,verification,claims,jobs,stats,ops}.py
    app/domain/{fields.py,release.py,resolve.py,reconcile.py,urls.py}
    app/ingest/{import_csv.py,match.py,fetch.py,extract.py,validate.py}
    app/infra/{db.py,queue.py,worker.py,scheduler.py,logging.py,robots.py}
    alembic/  tests/{unit,integration,golden}/  scripts/{seed.py,eval_matching.py}
  web/   (Next.js: app/page.tsx, app/review/page.tsx, app/stats/page.tsx)
  data/  restaurant-release-windows.csv  LICENSE-DATA.md (CC BY 4.0 attribution)
```

## 11. Before you start
- Ask the founders (or just say in the pitch) whether they're already building this. The CSV's `public_source_audit` column suggests they're actively verifying.
- Google: create a Maps JS key **restricted to localhost/your domain**. A billing account is required, but the demo stays within the free usage.
- `ollama pull qwen2.5:7b` (or llama3.1:8b) ahead of time.

## Sources
- Pearl open data: https://joinpearl.co/data · https://joinpearl.co/data/restaurant-release-windows.csv (CC BY 4.0)
- Resy bot policy / security: https://resy.com/join/platform-security/ · https://blog.resy.com/newsroom/resy-and-partners-support-the-restaurant-reservation-anti-piracy-act/
- Amex Resy credit rules: https://www.americanexpress.com/en-us/credit-cards/credit-intel/resy-credit/ · https://onemileatatime.com/news/amex-resy-credit-changes/ · https://awardwallet.com/news/amex-membership-rewards/resy-credit-tock-venues/
- Google Places caching policy: https://developers.google.com/maps/documentation/places/web-service/policies
- Resy API landscape: https://apis.io/providers/resy/
