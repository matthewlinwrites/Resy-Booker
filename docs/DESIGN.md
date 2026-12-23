# Design decisions

The questions worth asking about Resy Booker, and the answers. Counts are from Dec 22, 2026.

## Product

**Why San Francisco to San Jose?**
I live in Mountain View, and this is where I'd actually use my Resy Credit. It also means I can tell when a
result is wrong. Next would be other parts of California, then the rest of the US, ideally with data straight
from Resy's API if they give us access. The region is already a setting. What doesn't scale by itself is
checking the facts, so I'd grow one area at a time.

**Resy already exists. Why build this?**
Resy answers "is there a table at this restaurant?" This answers what comes before and after: what's open
near me at that time, does it clash with my evening, is it somewhere I could use the credit, and did I save
the plan? Booking stays on Resy, which already does it well.

**Why not show available times?**
Because we can't know them without reading Resy, which its terms forbid. A guessed time is worse than none:
people would plan around it. So the button says *Check times on Resy*, and opens the right restaurant with the
date, time and party size filled in where the link allows it.

**Why does "I booked it" rely on the person telling us?**
It's the only honest signal available. It takes one tap, saves right away and can be undone, and it's enough to
power the calendar and the clash warnings.

**Why show only places open at your time?**
A long list you can't use is worse than a short one. Places we know are closed fold away, and places whose
hours we can't confirm get their own section. "We don't know" is never shown as "open".

**Why warn about clashes instead of blocking them?**
We assume a meal takes two hours, and that's a guess. The person knows better, so the app asks once and
then lets them decide.

## Data

**What was the hardest part?**
Working out what's true when sources disagree. We had release dates from both Pearl's dataset and the
restaurant's own website for eight restaurants. One matched. **The other seven were off by exactly one day.**
That may only be a difference in how days are counted, but for a restaurant that fills in minutes, one day
decides whether you get a table.

**So how do you decide what to show?**
Nothing is overwritten. Each fact is stored as a claim with its source, evidence and date, and fixed rules pick
the current answer: a person's check first, then something read from the restaurant's site, then a bulk import.
Disagreements go to a review queue. If a rule turns out to be wrong, we change it and recompute; no history
is lost.

**How do you know which sources to trust?**
We measured it. An audit of booking links flagged 42 of the 76 that came from articles, search results and web
archives, but only 3 of the 85 found on restaurants' own websites. That's why a restaurant's own site is the
better place to look, and why flagged restaurants stay out of search until someone has checked them.

**Why do people report, but an admin decides?**
Reports are quick and plentiful, but they can be mistaken. A flagged link hides the restaurant from search right
away, because sending someone to a dead page is the worse mistake. The stored fact changes only once an admin
confirms it.

**Why do Resy Credit marks expire?**
Eligibility changes, so an old "yes" can cost someone money. After 14 days a mark counts as out of date and the
app asks again. An unmarked restaurant means "nobody has checked", never "no credit".

**Where does AI fit, and where doesn't it?**
AI read restaurants' websites once, and had to give a word-for-word quote for each fact. Those facts can never
outrank a person's check. The app makes no AI calls while running, so search is predictable and costs nothing
in AI fees.

## Engineering

**Why Postgres for the job queue as well?**
It's one less service to run, pay for and back up. Row locking (`SKIP LOCKED`) lets several workers share the
queue safely, failed jobs retry with growing delays, and a crashed worker's jobs are picked up again. Redis
would earn its place when the queue starts slowing down the main database, which is a long way off.

**Why one container?**
At this size, simple beats scalable. The site, API and worker ship together, so versions can't drift apart. The
worker is already its own process, so it can move out without a rewrite.

**Why get hours and ratings from Google live?**
Google's terms don't let us store them, and live hours know about holidays, which a saved schedule doesn't. If
Google is unavailable, search still works with our own record. The cost is that every search uses lookups.

**What breaks first at 100 times the traffic?**
The Google bill, well before the servers. I'd cap the key, look up only the restaurants in view, and talk to
Google about terms for higher volume. After that, I'd move the worker out and share the sign-in limits between
copies of the site.

**How is people's data protected?**
Passwords are hashed, Google Calendar access is encrypted in the database, and the calendar permission covers
events only. Each account sees only its own bookings and lists. The main gap is that emails aren't verified
at sign-up.

## What I'd do differently

- **Start with one question, not a dataset.** The first version was a data-checking tool. It became useful once
  it was built around "where can we eat tonight?"
- **Check links at the source from day one.** Bulk lists were quick to import and slow to clean up.

## What's next

The roadmap is in the [README](../README.md#whats-next). Two things come before it:

- **Verify emails,** then open sign-up to everyone.
- **Ask Resy for access,** or for its list of restaurants that take the credit. That would replace most of the
  manual checking.
