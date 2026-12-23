# Resy Booker

**Live: https://resy-booker.com** (no account needed to search) ·
**Repo: https://github.com/matthewlinwrites/Resy-Booker**

[Architecture](#architecture) · [Trade-offs](#trade-offs) · [What's mocked](#whats-mocked) ·
[What we cut](#what-we-cut) · [What's next](#whats-next) · [AI tools used](#ai-tools-used)

Finds restaurants on Resy between San Francisco and San Jose that appear open at your chosen date and
time, then opens Resy to check table availability and book. It keeps your plans together with clash
warnings and Google Calendar.

**Why this.** Resy is good once you know where you want to eat. It doesn't check your calendar, keep one
plan for two people, or make it easy to see which nearby places take the Amex Resy Credit. This began as
an app for two people who plan dinners together.

**What to try**
1. Search Cupertino at 7 PM (the date starts on today until 9 PM). Only places open then count as results.
   Pick Japanese and "In Cupertino": nothing is open, so nearby places appear, each labelled with what it
   relaxes ("In San Jose, 3.1 mi away").
2. Open a restaurant for its details, then press *Check times on Resy*.
3. Signed in: press *I booked it*, open **Events**, then search the same time again for the clash warning.

## Architecture

```
Browser: React + TypeScript + MapLibre ──► FastAPI ──► Postgres 16
   │                                          │
   ├─► Google Places (ratings, hours,         ├─► Google Calendar (each person's own)
   │   reviews; live, never stored)           └─► background worker (Postgres job queue)
   └─► Resy: a deep link with date, time and party filled in; the live app never fetches it
```

One Docker container on Render serves the site, the API and the worker at resy-booker.com, next to a managed
Postgres database (`render.yaml`, `Dockerfile`). GitHub runs every test on each push, and each push to
`main` redeploys the site.

**Where we went deep: trusting the data.** Every fact about a restaurant is stored as a separate claim with
its source, method, evidence and date. Fixed rules pick the current answer (a person's check beats an
extracted fact, which beats an import), and disagreements go to a review queue. People can report a wrong
link or a Resy Credit badge; the stored facts change only after an admin has checked.

## Design decisions

- **Why San Francisco to San Jose?** I live in Mountain View, and this is where I'd actually use my Resy
  Credit. Starting with an area I know also means I can tell when a result is wrong. Next would be other
  parts of California, then the rest of the US, ideally with data straight from Resy's API if they give us
  access. The region is already a setting, so the harder part of growing is keeping the data right.
- **Two ways to search.** Sometimes you know the restaurant and only need a time; sometimes you only know
  where and when. Each gets its own short form.
- **Only places open at your time count as results.** A long list you can't use is worse than a short one.
  Places with unconfirmed hours are listed separately.
- **No account needed to search.** Signing in is asked for only when there's something to save.
- **People report, an admin decides.** Anyone signed in can flag a wrong link or a Resy Credit badge. A
  flagged link hides the restaurant from search until it's checked, but the facts themselves change only
  when an admin confirms.
- **Keep every source, never overwrite.** For eight restaurants we had release dates from both Pearl's dataset
  and the restaurant's own website. Seven differed by exactly one day, which is why every fact here keeps its
  source and disagreements get reviewed.

More questions and answers, including what breaks first at scale: [docs/DESIGN.md](docs/DESIGN.md).

## Trade-offs

- **The live app never fetches Resy** or any booking platform, so there are no live table times. You check those on Resy with one tap. A made-up
  time slot would be worse than none. [Why](#caveat-why-we-dont-just-check-resy-directly)
- **Hours come live from Google**, with our own record as the fallback. Google's terms don't let us store
  them, so every visitor's search costs lookups. That is the first cost to manage as use grows.
- **A Postgres job queue instead of Redis**: one less service to run, and enough at this size.
- **One container** for the site, API and worker: simple and cheap. The worker is the first thing to split
  out at scale.
- **Restaurants with a reported booking link are hidden** until checked: fewer results, but fewer dead ends.

## Cost and scale

| Cost | Amount | Notes |
| --- | --- | --- |
| Web service (Render Starter) | $7/month | Always on; site, API and worker in one container |
| Postgres (Render Basic 256 MB) | $6/month + $0.30 per GB stored | Daily backups; about $6.30 at 1 GB |
| Domain (resy-booker.com, Cloudflare) | about $10.50/year | At cost, no markup on renewal |
| Google Places (ratings, hours, reviews) | $0 billed so far | Within Google's free monthly allowance at demo traffic |
| Google Calendar API | $0 | No charge for Calendar calls |
| AI at run time | $0 | The app makes no model calls |
| Build (one-time) | existing Claude subscription | Claude Code on a plan already paid for; no separate API spend |

- **Monthly run rate today:** about $13.30, plus about $0.90 a month for the domain spread over the year.
- **First cost to grow:** Google lookups. Ratings and hours are fetched for each restaurant on screen, reviews
  only when someone opens one. Next steps: a daily cap on the key, and looking up only the cards in view.
- **First limits to hit:** the worker shares the container with the site, and sign-in lockouts are kept in
  memory. Both need splitting out before running a second copy.

## What's mocked

- **Mocked:** nothing in the live app. Automated tests use stand-ins for Google Calendar and geocoding.
- **Not real-time:** Resy Credit marks are what a person saw on Resy, with the date. Most restaurants are
  unchecked, which means unknown, not "no credit".
- **Self-reported:** *I booked it* records what you tell it. The app can't see, make or cancel a reservation.
- **No live table times:** *Check times on Resy* is a link; availability is checked on Resy itself.

## What we cut

- **Booking inside the app:** needs Resy's permission.
- **Shared lists that friends edit:** prototype in `docs/future/shared-lists.patch`.
- **Other booking platforms and other cities:** see [Design decisions](#design-decisions) and
  [What's next](#whats-next).
- **Known limits:** emails aren't verified at sign-up, and creating an account can be limited to invited
  emails. While Google's sign-in is in testing mode, only added testers can connect a calendar.

## What's next

1. **All of California: LA, Orange County, San Diego and the rest.** Areas are already defined in one place
   (`api/app/domain/regions.py`), but two routes still name the Bay Area directly, and each new metro needs
   its own restaurant import and checking. Google lookups grow with every restaurant on screen, so the daily
   cap in [Cost and scale](#cost-and-scale) comes first.
2. **Lists shared among friends.** "Want to try" lists that a group adds to and votes on. A working prototype
   is in `docs/future/shared-lists.patch`. It was cut to keep the first version small.
3. **Reviews written in the app.** This is what would bring people back. Google's terms don't allow keeping
   Google reviews, but reviews written here are ours to keep and show. Tying a review to *I booked it* or
   *Been* shows it as a self-reported visit; neither proves anyone ate there.
4. **Rewards for writing reviews.** Perks at partner restaurants, such as a free dessert or priority on a
   waitlist, for people who review regularly. The reward must be for writing a review, never for a good one,
   and the review must say a reward was given: US rules on endorsements require that. Restaurants would sign
   up as partners, which is also a way to make money.

## AI tools used

**Claude Code** wrote most of the code, tests and documentation, directed and reviewed feature by feature.
It was also used to:
- read restaurants' own websites for hours and booking links, recorded with method `llm` and a quote as
  evidence, so those facts rank below anything a person checked
- compare the restaurant list with other sources and file suspect booking links for review
- check features in a real browser

The app itself makes no AI calls while running.

## Run it locally

Needs Docker, [uv](https://docs.astral.sh/uv/) and Node 20+.

```bash
make install && make db && make seed
make api    # http://localhost:8000
make web    # second terminal: http://localhost:5174
make test
```

Settings, hosting, accounts, Google setup and the data pipeline: [docs/DETAILS.md](docs/DETAILS.md).
The original two-day plan, kept for history: [BUILD_PLAN.md](BUILD_PLAN.md).

## Rules we follow
- **No automated access to Resy, Tock, OpenTable or SevenRooms:** no scraping, no private APIs,
  no availability polling, no booking. Their URLs are parsed as strings and never fetched. Facts
  from those sites, such as Resy credit eligibility, are entered by a person who looked at the page.
  See the caveat below.
- Amex Resy credit eligibility is `human_only` in the field registry, and it goes stale after
  14 days.
- Release-window data © Pearl, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
  (see `data/LICENSE-DATA.md`). Each imported claim records its source and license.
- Geocoding uses public-domain Census data, or Nominatim (opt-in, 1 request/second, identified
  User-Agent). No cached Google content.
- Not affiliated with Pearl, Resy, Tock, OpenTable, SevenRooms or American Express.

### Caveat: why we don't just check Resy directly

A script could probably open every restaurant's Resy page and look for the Resy Credit badge. We chose
not to:

- **Permission.** Resy's terms (June 9, 2025 version, read Dec 21, 2026) limit the site to personal,
  non-commercial use and forbid crawling or scraping any page without its written consent. A page being
  public doesn't make it ours to collect.
- **Bot protection.** Getting past it would mean disguising a script as a person.
- **Account risk.** Running it through a signed-in browser could get that person's Resy account restricted.
- **Partnership.** We'd like to work with Resy, so we'd rather ask than scrape.

**What this costs:** the app can't show live availability, and Resy Credit marks are only as complete
and recent as the people checking them. Unmarked means "nobody has checked", not "no credit".

**What we do instead:** people report what they saw, an admin verifies it, and marks go stale after 14
days. **What would change this:** a list of eligible restaurants from Resy, or its written permission.

**How the starting data touched Resy.** The restaurant list was partly built from resy.com page addresses
found in public web archives and search results, and from a one-time, rate-limited read of Resy's
article site, blog.resy.com. That read was a one-off and is no longer part of any workflow; the live app
never fetches a booking platform. Its robots.txt allowed that read, but Resy's terms may not, so it shouldn't be
repeated without permission. An archived address shows that a page once
existed, not that the restaurant is still on Resy.
