import { useCallback, useEffect, useState } from "react";
import {
  api,
  type Filters,
  type PlaceName,
  type Scope,
  type Stats,
  type Submission,
  type Venue,
  type VenueFilters,
} from "./api";
import AddVenue from "./AddVenue";
import Approvals from "./Approvals";
import {
  bookingCalendar,
  releaseReminder,
  upcoming,
  useBookings,
  type Booking,
} from "./bookings";
import { useAuth } from "./auth";
import { useGoogle } from "./google";
import CalendarView from "./CalendarView";
import JoinInvite from "./JoinInvite";
import ListHeader from "./ListHeader";
import MapView from "./MapView";
import PlacePicker from "./PlacePicker";
import ReviewQueue from "./ReviewQueue";
import VenueCard from "./VenueCard";
import VenueDetail from "./VenueDetail";
import { byAgreement, useLists, wanted, wantedLabel } from "./lists";
import { compareVenues, rank } from "./sort";
import { ratingsEnabled, useRatings } from "./ratings";
import { bookable, clock, firstDay, isoDay, shortDate, timesFor } from "./time";

type Tab = "find" | "lists" | "upcoming" | "calendar" | "approvals";

/**
 * Two ways in. "place": you know the restaurant, so name it, then say when and how many.
 * "browse": you don't, so say where, when and how many, then narrow the results.
 */
type Mode = "browse" | "place";

/** The questions a search starts with. Everything else is a filter on the results. */
interface Search {
  where: string; // a city
  date: string;
  time: string;
  party: number;
}

interface Refine {
  cuisine?: string;
  miles?: number;
  credit?: boolean;
  walkIns?: boolean;
  stars?: number;
  sort?: "distance" | "rating";
}

export default function App() {
  const [tab, setTab] = useState<Tab>("find");
  const [search, setSearch] = useState<Search>({
    where: "Mountain View",
    date: isoDay(1),
    time: "19:00",
    party: 2,
  });
  const [mode, setMode] = useState<Mode>("browse");
  const [searched, setSearched] = useState(false);
  const [places, setPlaces] = useState<PlaceName[]>([]);
  const [place, setPlace] = useState<PlaceName | null>(null); // the restaurant they named
  const [placeVenue, setPlaceVenue] = useState<Venue | null>(null); // its answer for this date
  const [refine, setRefine] = useState<Refine>({ miles: 10 }); // one city alone is often one restaurant
  const [options, setOptions] = useState<Filters | null>(null);
  const [venues, setVenues] = useState<Venue[]>([]);
  const [planB, setPlanB] = useState<Venue[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [scope, setScope] = useState<Scope | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const bookings = useBookings();
  const google = useGoogle();
  const { user, logout } = useAuth();
  const [version, setVersion] = useState(0); // bump to refetch after a write
  const refresh = useCallback(() => setVersion((n) => n + 1), []);

  const isAdmin = !!user?.is_admin;
  const [toApprove, setToApprove] = useState<Submission[]>([]);
  const loadApprovals = useCallback(() => {
    if (isAdmin)
      api
        .submissionQueue()
        .then(setToApprove)
        .catch(() => {});
  }, [isAdmin]);
  useEffect(loadApprovals, [loadApprovals, tab]); // tab: someone may have suggested one since

  useEffect(() => {
    api
      .regions()
      .then(setScope)
      .catch(() => {});
  }, []);
  useEffect(() => {
    api
      .stats()
      .then(setStats)
      .catch(() => {});
    api
      .filters()
      .then(setOptions)
      .catch(() => {});
    api
      .venueNames()
      .then(setPlaces)
      .catch(() => {});
  }, [version]);

  const query = useCallback(
    (overrides: Partial<VenueFilters> = {}): VenueFilters => ({
      region: scope?.regions[0]?.key,
      provider: "resy",
      date: search.date,
      seats: search.party,
      time: search.time,
      near: search.where,
      miles: refine.miles,
      cuisine: refine.cuisine,
      resy_credit: refine.credit ? "eligible" : undefined,
      walk_ins: refine.walkIns || undefined,
      ...overrides,
    }),
    [scope, search, refine],
  );

  useEffect(() => {
    if (!searched || mode !== "browse") return;
    let stale = false; // ignore responses that arrive after a newer request was made
    api
      .venues(query())
      .then((page) => {
        if (stale) return;
        setVenues(page.items);
        setError(null);
      })
      .catch(
        (err) =>
          !stale &&
          setError(
            `Can't reach the API (is \`make api\` running?): ${err.message}`,
          ),
      );
    return () => {
      stale = true;
    };
  }, [searched, mode, query, version]);

  const placeId = place?.id;
  useEffect(() => {
    if (!searched || mode !== "place" || !placeId) return;
    let stale = false;
    api
      .venue(placeId, {
        date: search.date,
        time: search.time,
        seats: search.party,
      })
      .then((v) => {
        if (stale) return;
        setPlaceVenue(v);
        setError(null);
      })
      .catch(
        (e: Error) => !stale && setError(`Couldn't look that up: ${e.message}`),
      );
    return () => {
      stale = true;
    };
  }, [searched, mode, placeId, search, version]);
  const named = placeId && placeVenue?.id === placeId ? placeVenue : null;

  // Plan B: when few places can actually seat you, show the closest ones that can, by distance.
  // Never a place that is closed that day or not open at your time: a fallback must be bookable.
  // The credit filter still applies: someone spending the credit has no use for a place without it.
  const seatable = venues.filter((v) => rank(v) < 2).length;
  useEffect(() => {
    if (!searched || seatable >= 3) {
      setPlanB([]);
      return;
    }
    let stale = false;
    api
      .venues(query({ miles: 25, walk_ins: undefined }))
      .then((page) => {
        if (stale) return;
        const shown = new Set(venues.map((v) => v.id));
        setPlanB(
          page.items.filter((v) => !shown.has(v.id) && rank(v) < 2).slice(0, 5),
        );
      })
      .catch(() => {});
    return () => {
      stale = true;
    };
  }, [searched, seatable, venues, query]);

  // The shared list open in the Lists tab, with the same per-date answers as search results.
  const lists = useLists(tab === "lists");
  const [listed, setListed] = useState<Venue[]>([]);
  const listId = lists.active?.id;
  const picked =
    lists.active?.picks
      .map((p) => p.venue_id)
      .sort()
      .join() ?? "";
  useEffect(() => {
    if (tab !== "lists" || !listId || !picked) return setListed([]);
    let stale = false;
    api
      .listVenues(listId, {
        date: search.date,
        time: search.time,
        seats: search.party,
        near: search.where,
      })
      .then((xs) => {
        if (stale) return;
        setListed(xs);
        setError(null);
      })
      .catch(
        (e: Error) =>
          !stale && setError(`Couldn't load this list: ${e.message}`),
      );
    return () => {
      stale = true;
    };
  }, [tab, listId, picked, search, version]);
  const onList = lists.active ? byAgreement(lists.active, listed) : [];

  const ratings = useRatings([
    ...venues,
    ...planB,
    ...listed,
    ...(named ? [named] : []),
  ]);
  const starsOk = (v: Venue) =>
    !refine.stars || (ratings[v.id]?.stars ?? 0) >= refine.stars;
  const stars = (v: Venue) => ratings[v.id]?.stars ?? 0;
  const byRating = refine.sort === "rating";
  const order = compareVenues(refine.sort ?? "distance", stars);
  const open = venues.filter((v) => rank(v) < 3 && starsOk(v)).sort(order);
  const closed = venues.filter((v) => rank(v) === 3 && starsOk(v));
  const backup = planB.filter(starsOk).sort(order);
  const around = refine.miles
    ? `within ${refine.miles} mi of ${search.where}`
    : `in ${search.where}`;
  const anyRating = Object.values(ratings).some(Boolean);
  const today = isoDay(0);
  const next = upcoming(bookings.items, today);
  const openIssues = Object.values(stats?.discrepancies_open ?? {}).reduce(
    (a, b) => a + b,
    0,
  );
  const addToGoogle = (b: Booking) =>
    bookings
      .addToCalendar(b.id)
      .catch((e: Error) =>
        google.setNotice(
          `Couldn't add ${b.name} to Google Calendar: ${e.message}`,
        ),
      );

  const removeBooking = (b: Booking) =>
    bookings
      .remove(b.id)
      .then((calendarError) => calendarError && google.setNotice(calendarError))
      .catch((e: Error) =>
        google.setNotice(`Couldn't remove ${b.name}: ${e.message}`),
      );

  const card = (v: Venue) => {
    const w = wanted(lists.active, v.id, user?.id ?? 0);
    return (
      <VenueCard
        key={v.id}
        v={v}
        wanted={w}
        wantedBy={wantedLabel(w, lists.active?.members.length ?? 0)}
        onWant={(want) => lists.toggle(v.id, want)}
        rating={ratings[v.id]}
        date={search.date}
        time={search.time}
        party={search.party}
        selected={v.id === selectedId}
        onOpen={() => setSelectedId(v.id)}
        onBooked={(b) => {
          setTab("upcoming");
          bookings
            .add(b)
            .then(
              (saved) =>
                saved.calendar_error &&
                google.setNotice(
                  `Saved, but not on Google Calendar: ${saved.calendar_error}`,
                ),
            )
            .catch((e: Error) =>
              google.setNotice(`Couldn't save ${b.name}: ${e.message}`),
            );
        }}
        onCredit={(status, url) =>
          api
            .recordClaim({
              venue_id: v.id,
              field: "resy_credit",
              value: { status },
              source_url: url,
            })
            .then(refresh)
        }
        onRemind={(opensAt, url) =>
          google.connected
            ? google
                .addOpening(v.name, search.date, opensAt, url, v.id)
                .then(() => "google" as const)
            : (releaseReminder(v.name, opensAt, search.date, url),
              Promise.resolve("file" as const))
        }
      />
    );
  };

  const changeMode = (m: Mode) => {
    setMode(m);
    setSelectedId(null);
    setError(null);
  };
  const modes = (
    <div className="modes" role="group" aria-label="How to search">
      <button
        aria-pressed={mode === "browse"}
        className={mode === "browse" ? "on" : ""}
        onClick={() => changeMode("browse")}
      >
        Help me find a place
      </button>
      <button
        aria-pressed={mode === "place"}
        className={mode === "place" ? "on" : ""}
        onClick={() => changeMode("place")}
      >
        I know the restaurant
      </button>
    </div>
  );

  const byName = tab === "find" && mode === "place";
  const searchBar = (
    <form
      className={`searchbar ${searched || tab === "lists" ? "compact" : ""}`}
      onSubmit={(e) => {
        e.preventDefault();
        if (byName && !place) return; // typed, but nothing picked from the list
        setSearch({ ...search, ...bookable(search.date, search.time) }); // the page may have sat open
        setSearched(true);
      }}
    >
      {byName ? (
        <PlacePicker
          places={places}
          value={place}
          onPick={(p) => {
            setPlace(p);
            setSelectedId(null);
          }}
        />
      ) : (
        <label>
          <span>Where</span>
          <select
            value={search.where}
            onChange={(e) => setSearch({ ...search, where: e.target.value })}
          >
            {options?.cities.map((c) => <option key={c}>{c}</option>)}
          </select>
        </label>
      )}
      <label>
        <span>Date</span>
        <input
          type="date"
          value={search.date}
          min={firstDay()}
          required
          onChange={(e) =>
            e.target.value &&
            setSearch({ ...search, ...bookable(e.target.value, search.time) })
          }
        />
      </label>
      <label>
        <span>Time</span>
        <select
          value={search.time}
          onChange={(e) => setSearch({ ...search, time: e.target.value })}
        >
          {timesFor(search.date).map((t) => (
            <option key={t} value={t}>
              {clock(t)}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span>Party</span>
        <select
          value={search.party}
          onChange={(e) =>
            setSearch({ ...search, party: Number(e.target.value) })
          }
        >
          {[1, 2, 3, 4, 5, 6, 7, 8].map((n) => (
            <option key={n} value={n}>
              {n} {n === 1 ? "person" : "people"}
            </option>
          ))}
        </select>
      </label>
      {!searched && tab === "find" && (
        <button className="primary" type="submit" disabled={byName && !place}>
          {byName ? "Check this place" : "Find a table"}
        </button>
      )}
    </form>
  );

  return (
    <div className="app">
      <header className="topbar">
        <h1>
          Table for Two <span>Resy, SF to San Jose</span>
        </h1>
        <nav>
          <button
            className={tab === "find" ? "active" : ""}
            onClick={() => setTab("find")}
          >
            Find a table
          </button>
          <button
            className={tab === "lists" ? "active" : ""}
            onClick={() => setTab("lists")}
          >
            Lists
          </button>
          <button
            className={tab === "upcoming" ? "active" : ""}
            onClick={() => setTab("upcoming")}
          >
            Upcoming{" "}
            {next.length > 0 && <span className="count ok">{next.length}</span>}
          </button>
          <button
            className={tab === "calendar" ? "active" : ""}
            onClick={() => setTab("calendar")}
          >
            Calendar
          </button>
          {isAdmin && (
            <button
              className={tab === "approvals" ? "active" : ""}
              onClick={() => setTab("approvals")}
            >
              Approvals{" "}
              {toApprove.length + openIssues > 0 && (
                <span className="count">{toApprove.length + openIssues}</span>
              )}
            </button>
          )}
        </nav>
        <div className="who muted small">
          {user?.display_name || user?.email} ·{" "}
          <button className="link" onClick={logout}>
            Sign out
          </button>
        </div>
        <JoinInvite lists={lists} onJoined={() => setTab("lists")} />
        {/* In the header so it shows on every tab: Google's sign-in returns you to Find a table. */}
        {google.notice && (
          <p className="notice small" role="status">
            {google.notice}{" "}
            <button className="link" onClick={() => google.setNotice(null)}>
              Dismiss
            </button>
          </p>
        )}
      </header>

      {tab === "find" && !searched && (
        <main className="landing">
          <h2>Where are we eating?</h2>
          {modes}
          {searchBar}
        </main>
      )}

      {tab === "find" && searched && (
        <main className="explore">
          <aside className="sidebar">
            {modes}
            {searchBar}
            {mode === "place" ? (
              <>
                {error && <p className="error">{error}</p>}
                {!place && (
                  <p className="empty">
                    Type the restaurant's name and pick it from the list. This
                    looks across every city we cover.
                  </p>
                )}
                {named && (
                  <>
                    <ul className="results">{card(named)}</ul>
                    <p className="small">
                      Not working out?{" "}
                      <button
                        className="link"
                        onClick={() => {
                          if (options?.cities.includes(named.city))
                            setSearch({ ...search, where: named.city });
                          changeMode("browse");
                        }}
                      >
                        See places near {named.city}
                      </button>
                    </p>
                  </>
                )}
                {named && ratings[named.id] && (
                  <p className="muted small attribution">
                    Ratings from Google Maps
                  </p>
                )}
              </>
            ) : (
              <>
                <div className="refine">
                  <select
                    value={refine.cuisine ?? ""}
                    onChange={(e) =>
                      setRefine({ ...refine, cuisine: e.target.value || undefined })
                    }
                    aria-label="Cuisine"
                  >
                    <option value="">Any cuisine</option>
                    {options?.cuisines.map((c) => (
                      <option key={c.value} value={c.value}>
                        {c.value}
                      </option>
                    ))}
                  </select>
                  <select
                    value={refine.miles ?? 0}
                    onChange={(e) =>
                      setRefine({ ...refine, miles: Number(e.target.value) })
                    }
                    aria-label="Distance"
                  >
                    {[0, 2, 5, 10, 25].map((m) => (
                      <option key={m} value={m}>
                        {m === 0 ? `In ${search.where}` : `Within ${m} mi`}
                      </option>
                    ))}
                  </select>
                  {ratingsEnabled && (
                    <select
                      value={refine.stars ?? 0}
                      onChange={(e) =>
                        setRefine({
                          ...refine,
                          stars: Number(e.target.value) || undefined,
                        })
                      }
                      aria-label="Google rating"
                    >
                      <option value={0}>Any rating</option>
                      <option value={4}>4.0+ stars</option>
                      <option value={4.5}>4.5+ stars</option>
                    </select>
                  )}
                  <select
                    value={refine.sort ?? "distance"}
                    onChange={(e) =>
                      setRefine({
                        ...refine,
                        sort: e.target.value as Refine["sort"],
                      })
                    }
                    aria-label="Sort"
                  >
                    <option value="distance">Nearest first</option>
                    {ratingsEnabled && (
                      <option value="rating">Highest rated</option>
                    )}
                  </select>
                  <button
                    className={`ghost chip ${refine.credit ? "on" : ""}`}
                    onClick={() => setRefine({ ...refine, credit: !refine.credit })}
                    title="Only places marked as taking the Amex Resy credit"
                  >
                    Resy Credit
                  </button>
                  <button
                    className={`ghost chip ${refine.walkIns ? "on" : ""}`}
                    onClick={() =>
                      setRefine({ ...refine, walkIns: !refine.walkIns })
                    }
                  >
                    Walk-ins
                  </button>
                </div>
                {error && <p className="error">{error}</p>}
                {open.length > 0 ? (
                  <p className="muted small">
                    {open.length} {open.length === 1 ? "place" : "places"} {around} ·{" "}
                    {shortDate(search.date)}, {clock(search.time)} · {search.party}{" "}
                    {search.party === 1 ? "person" : "people"} ·{" "}
                    {byRating
                      ? "highest Google rating first"
                      : `nearest to ${search.where} center first`}
                  </p>
                ) : refine.credit && closed.length + backup.length === 0 ? (
                  <p className="empty">
                    No matches {around} are marked as taking the Resy Credit. Turn
                    this filter off, check a place on Resy, then answer{" "}
                    <b>Resy Credit?</b> on its card. It will show up here from then
                    on.
                  </p>
                ) : (
                  <p className="empty">
                    Nothing {around} at {clock(search.time)} on{" "}
                    {shortDate(search.date)}
                    {backup.length > 0
                      ? ", but these are close."
                      : ". Try another time or a wider distance."}
                  </p>
                )}
                <ul className="results">{open.map(card)}</ul>
                {closed.length > 0 && (
                  <details className="closed">
                    <summary>
                      {closed.length} closed on {shortDate(search.date)}
                    </summary>
                    <ul className="results">{closed.map(card)}</ul>
                  </details>
                )}
                {backup.length > 0 && (
                  <>
                    {open.length > 0 && <h3 className="planb">Also close by</h3>}
                    <ul className="results">{backup.map(card)}</ul>
                  </>
                )}
                {anyRating && (
                  <p className="muted small attribution">
                    Ratings from Google Maps
                  </p>
                )}
              </>
            )}
            <div className="add-wrap">
              <AddVenue onSuggested={loadApprovals} />
            </div>
          </aside>
          <section className="map-wrap">
            <MapView
              venues={
                mode === "place"
                  ? named
                    ? [named]
                    : []
                  : [...open, ...closed, ...backup]
              }
              region={scope?.regions[0] ?? null}
              selectedId={selectedId}
              onSelect={setSelectedId}
            />
          </section>
          {selectedId && (
            <VenueDetail
              venueId={selectedId}
              isAdmin={isAdmin}
              onClose={() => setSelectedId(null)}
              onChanged={refresh}
            />
          )}
        </main>
      )}

      {tab === "lists" && (
        <main className="explore">
          <aside className="sidebar">
            <ListHeader lists={lists} me={user?.id ?? 0} />
            {searchBar}
            {error && <p className="error">{error}</p>}
            {!picked && (
              <p className="empty">
                Nothing here yet. Tap <b>♡ Want to try</b> on a restaurant in
                Find a table and it shows up here, for everyone on the list.
              </p>
            )}
            <ul className="results">{onList.map(card)}</ul>
            {onList.some((v) => ratings[v.id]) && (
              <p className="muted small attribution">
                Ratings from Google Maps
              </p>
            )}
          </aside>
          <section className="map-wrap">
            <MapView
              venues={onList}
              region={scope?.regions[0] ?? null}
              selectedId={selectedId}
              onSelect={setSelectedId}
            />
          </section>
          {selectedId && (
            <VenueDetail
              venueId={selectedId}
              isAdmin={isAdmin}
              onClose={() => setSelectedId(null)}
              onChanged={refresh}
            />
          )}
        </main>
      )}

      {tab === "upcoming" && (
        <main className="upcoming">
          <div className="upcoming-head">
            <h2>Upcoming</h2>
            <div className="gcal muted small">
              {google.status?.connected ? (
                <>
                  Google Calendar: connected
                  {google.status.email ? ` as ${google.status.email}` : ""} ·{" "}
                  <button className="link" onClick={google.disconnect}>
                    Disconnect
                  </button>
                </>
              ) : google.status?.configured ? (
                <button className="ghost" onClick={google.connect}>
                  Connect Google Calendar
                </button>
              ) : google.status ? (
                <>
                  Google Calendar isn't set up on the server yet (see README).
                </>
              ) : null}
            </div>
          </div>
          {bookings.error && <p className="error">{bookings.error}</p>}
          {next.length === 0 && (
            <p className="muted">
              Nothing yet. After you book on Resy, tap <b>I booked it</b> on the
              restaurant to keep it here.
            </p>
          )}
          <ul className="results">
            {next.map((b) => (
              <li key={b.id} className="card">
                <div className="card-head">
                  <span className="name">{b.name}</span>
                  <span className="muted small">
                    {shortDate(b.date)} · {clock(b.time)} · {b.party}{" "}
                    {b.party === 1 ? "person" : "people"} · {b.city}
                  </span>
                </div>
                <div className="actions">
                  {b.google_event_id ? (
                    <a
                      className="ghost"
                      href={b.google_link ?? undefined}
                      target="_blank"
                      rel="noreferrer"
                    >
                      ✓ In Google Calendar
                    </a>
                  ) : google.connected ? (
                    <button className="primary" onClick={() => addToGoogle(b)}>
                      Add to Google Calendar
                    </button>
                  ) : (
                    <button
                      className="primary"
                      onClick={() => bookingCalendar(b)}
                    >
                      Add to calendar
                    </button>
                  )}
                  {b.resy_url && (
                    <a
                      className="ghost"
                      href={b.resy_url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      Modify or cancel on Resy
                    </a>
                  )}
                  <button className="link" onClick={() => removeBooking(b)}>
                    Remove
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </main>
      )}

      {tab === "calendar" && (
        <main className="calendar">
          <CalendarView google={google} bookings={bookings.items} />
        </main>
      )}

      {/* Admins only: the tab isn't rendered for anyone else, and the API refuses them too. */}
      {tab === "approvals" && isAdmin && (
        <main className="review">
          <section className="queue approvals">
            <Approvals
              items={toApprove}
              onDecided={() => {
                loadApprovals();
                refresh();
              }}
            />
          </section>
          <ReviewQueue
            onChanged={refresh}
            onOpenVenue={(id) => {
              setSelectedId(id);
              setSearched(true);
              setTab("find");
            }}
          />
        </main>
      )}

      <footer>
        Map © OpenStreetMap contributors · Not affiliated with Resy or American
        Express. Availability and booking happen on Resy; this app never reads
        Resy.
      </footer>
    </div>
  );
}
