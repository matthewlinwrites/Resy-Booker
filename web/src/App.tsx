import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type Filters,
  type ListName,
  type MyPlace,
  type PlaceName,
  type Scope,
  type Stats,
  type Submission,
  type Venue,
  type VenueFilters,
} from "./api";
import AddVenue from "./AddVenue";
import Approvals from "./Approvals";
import AuthPage from "./AuthPage";
import {
  releaseReminder,
  upcoming,
  useBookings,
  type Booking,
} from "./bookings";
import { useAuth } from "./auth";
import { useGoogle } from "./google";
import CreditReports from "./CreditReports";
import Events from "./Events";
import LinkReports from "./LinkReports";
import MapView from "./MapView";
import Modal from "./Modal";
import MyPlaces from "./MyPlaces";
import PlacePicker from "./PlacePicker";
import ReviewQueue from "./ReviewQueue";
import VenueCard, { ClashList } from "./VenueCard";
import { useConflicts } from "./conflicts";
import VenueDetail from "./VenueDetail";
import { clearShared, readShared } from "./share";
import { compareVenues, rank } from "./sort";
import { withLiveHours } from "./hours";
import { ratingsEnabled, useGooglePlaces } from "./ratings";
import { DateField } from "./DateField";
import { relaxed } from "./relaxed";
import {
  bookable,
  clock,
  defaultSlot,
  isoDay,
  shortDate,
  timesFor,
} from "./time";

type Tab = "find" | "places" | "events" | "approvals";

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

/** What was on screen when someone was asked to sign in. Signing in restarts App; this puts it back. */
interface Kept {
  tab: Tab;
  mode: Mode;
  search: Search;
  searched: boolean;
  refine: Refine;
  place: PlaceName | null;
  selectedId: string | null;
}
let kept: Kept | null = null;

export default function App() {
  const { user, logout, expired } = useAuth();
  const [before] = useState(() => kept);
  useEffect(() => {
    kept = null;
  }, []);
  const [asking, setAsking] = useState<string | null>(
    expired ? "Your session expired. Sign in again." : null,
  );
  const [tab, setTab] = useState<Tab>(before?.tab ?? "find");
  // Someone sent a Share link: open their restaurant, with their date, time and party.
  const [shared] = useState(readShared);
  const [search, setSearch] = useState<Search>(() => {
    if (before?.search) return before.search;
    const start = defaultSlot(); // tonight while a table is realistic, else tomorrow at 7
    return {
      where: "Mountain View",
      date: shared?.date ?? start.date,
      time: shared?.time ?? (shared?.date ? "19:00" : start.time),
      party: shared?.party ?? 2,
    };
  });
  const [mode, setMode] = useState<Mode>(
    before?.mode ?? (shared ? "place" : "browse"),
  );
  const [searched, setSearched] = useState(before?.searched ?? !!shared);
  const [places, setPlaces] = useState<PlaceName[]>([]);
  const [place, setPlace] = useState<PlaceName | null>(before?.place ?? null); // the restaurant they named
  const [placeVenue, setPlaceVenue] = useState<Venue | null>(null); // its answer for this date
  const [refine, setRefine] = useState<Refine>(before?.refine ?? { miles: 10 }); // one city alone is often one restaurant
  const [options, setOptions] = useState<Filters | null>(null);
  const [venues, setVenues] = useState<Venue[]>([]);
  const [planB, setPlanB] = useState<Venue[]>([]);
  // Which search each list answers. Until the lists answer the search on screen, "nothing open"
  // would be a guess, so the page says it is looking. Worked out on render, not in an effect, so
  // not even one frame shows the wrong message.
  const [venuesFor, setVenuesFor] = useState<unknown>(null);
  const [planBFor, setPlanBFor] = useState<[unknown, unknown] | null>(null);
  const [stats, setStats] = useState<Stats | null>(null);
  const [scope, setScope] = useState<Scope | null>(null);
  // Opened from a tab without the map: shown in a pop-up, so you stay where you were.
  const [popupId, setPopupId] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(
    // On a phone the panel covers the card, which has the date and the booking button.
    before?.selectedId ??
      (window.matchMedia("(max-width: 760px)").matches
        ? null
        : (shared?.venue ?? null)),
  );
  // The shared restaurant, until the list of names arrives and it can be picked.
  const sharedId = useRef(before ? null : (shared?.venue ?? null));
  useEffect(() => {
    if (shared) clearShared(); // a reload shouldn't re-open it
  }, [shared]);
  const [error, setError] = useState<string | null>(null);
  const bookings = useBookings(!!user);
  const google = useGoogle(!!user);
  // The dinner you just booked from this search: a success, not a clash with itself.
  // It counts again once the search moves to another date or time.
  const [justBooked, setJustBooked] = useState<{
    booking: Booking;
    date: string;
    time: string;
  } | null>(null);
  const fromThisSearch =
    justBooked &&
    justBooked.date === search.date &&
    justBooked.time === search.time &&
    bookings.items.some((b) => b.id === justBooked.booking.id)
      ? bookings.items.find((b) => b.id === justBooked.booking.id)
      : undefined;
  const clashes = useConflicts(
    search.date,
    search.time,
    bookings.items,
    google.connected,
    fromThisSearch,
  );
  // Searching needs no account; saving does. Undefined once signed in.
  const askSignIn = user
    ? undefined
    : (why: string) => {
        kept = { tab, mode, search, searched, refine, place, selectedId };
        setAsking(why);
      };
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
      .then((names) => {
        setPlaces(names);
        const theirs = names.find((p) => p.id === sharedId.current);
        sharedId.current = null;
        if (theirs) setPlace(theirs);
      })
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
      link_reported: false, // until an admin has checked it, a broken link isn't a result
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
      )
      .finally(() => !stale && setVenuesFor(() => query));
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

  const [mine, setMine] = useState<MyPlace[]>([]);
  const [mineError, setMineError] = useState<string | null>(null);
  const loadMine = useCallback(
    () =>
      api
        .myPlaces({
          date: search.date,
          time: search.time,
          seats: search.party,
        })
        .then((xs) => {
          setMine(xs);
          setMineError(null);
        })
        .catch((e: Error) =>
          setMineError(`Couldn't load your lists: ${e.message}`),
        ),
    [search.date, search.time, search.party],
  );
  const signedIn = !!user;
  useEffect(() => {
    if (signedIn) loadMine();
  }, [loadMine, version, signedIn]);
  const putMine = (venueId: string, list: ListName | null) =>
    (list ? api.putMyPlace(venueId, list) : api.removeMyPlace(venueId)).then(
      loadMine,
    );

  const { ratings, hours } = useGooglePlaces([
    ...venues,
    ...planB,
    ...(named ? [named] : []),
    ...(tab === "places" ? mine.map((p) => p.venue) : []),
  ]);
  // Google's hours are live and know about holidays; ours cover about half the list.
  const live = (v: Venue) =>
    withLiveHours(v, hours[v.id], search.date, search.time, isoDay(0));

  // Plan B: when few places can actually seat you, show the closest ones that can, by distance.
  // Never a place that is closed that day or not open at your time: a fallback must be bookable.
  // The credit filter still applies: someone spending the credit has no use for a place without it.
  const fewSeats = venues.filter((v) => rank(live(v)) < 2).length < 3;
  useEffect(() => {
    if (!searched || !fewSeats) {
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
          page.items
            .filter((v) => !shown.has(v.id) && rank(v) < 2)
            .slice(0, 10), // Google's hours may rule some out
        );
      })
      .catch(() => {})
      .finally(() => !stale && setPlanBFor([venues, query]));
    return () => {
      stale = true;
    };
  }, [searched, fewSeats, venues, query]);
  const loading = searched && mode === "browse" && venuesFor !== query;
  const planBLoading =
    searched &&
    fewSeats &&
    !(planBFor && planBFor[0] === venues && planBFor[1] === query);

  const starsOk = (v: Venue) =>
    !refine.stars || (ratings[v.id]?.stars ?? 0) >= refine.stars;
  const stars = (v: Venue) => ratings[v.id]?.stars ?? 0;
  const byRating = refine.sort === "rating";
  const order = compareVenues(refine.sort ?? "distance", stars);
  // Only places open at the chosen time count as results. Ones whose hours nobody has confirmed
  // are listed apart, and the rest fold away.
  const found = venues.map(live).filter(starsOk).sort(order);
  const open = found.filter((v) => rank(v) === 0);
  const unsure = found.filter((v) => rank(v) === 1);
  const closed = found.filter((v) => rank(v) >= 2);
  const backup = planB
    .map(live)
    .filter((v) => rank(v) < 2 && starsOk(v))
    .sort((a, b) => rank(a) - rank(b) || order(a, b))
    .slice(0, 5);
  const checkingHours =
    ratingsEnabled && venues.some((v) => hours[v.id] === undefined);
  // A search with nothing open: one click to loosen it, so a dead end becomes the next step.
  const narrowed =
    refine.cuisine || refine.stars || refine.credit || refine.walkIns;
  const wider = [5, 10, 25].find((m) => m > (refine.miles ?? 0));
  const widen: [string, Refine][] = [
    ...(narrowed
      ? [
          ["Clear filters", { miles: refine.miles, sort: refine.sort }] as [
            string,
            Refine,
          ],
        ]
      : []),
    ...(wider
      ? [
          [`Widen to ${wider} mi`, { ...refine, miles: wider }] as [
            string,
            Refine,
          ],
        ]
      : []),
  ];
  const around = refine.miles
    ? `within ${refine.miles} mi of ${search.where}`
    : `in ${search.where}`;
  const anyRating = Object.values(ratings).some(Boolean);
  const today = isoDay(0);
  const next = upcoming(bookings.items, today);
  const openIssues = Object.values(stats?.discrepancies_open ?? {}).reduce(
    (a, b) => a + b,
    stats?.credit_reports_open ?? 0,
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

  const card = (v: Venue, why?: string[]) => {
    return (
      <VenueCard
        key={v.id}
        v={v}
        relaxed={why}
        rating={ratings[v.id]}
        date={search.date}
        time={search.time}
        party={search.party}
        selected={v.id === (tab === "find" ? selectedId : popupId)}
        onOpen={() => (tab === "find" ? setSelectedId : setPopupId)(v.id)}
        list={mine.find((p) => p.venue.id === v.id)?.list}
        onList={(list) => putMine(v.id, list)}
        // Saved where you are: the card says so, and offers Wrong time? and Undo.
        onBooked={(b) =>
          bookings.add(b).then((saved) => {
            setJustBooked({
              booking: saved,
              date: search.date,
              time: search.time,
            });
            return saved;
          })
        }
        onCheck={clashes.check}
        onUnbook={async (id) => {
          const calendarError = await bookings.remove(id);
          if (calendarError) google.setNotice(calendarError);
        }}
        onCredit={(eligible) => api.reportCredit(v.id, eligible).then(refresh)}
        onReportLink={(reason) =>
          api.reportLink(v.id, reason).then(() => {
            // It leaves the results, so say why.
            google.setNotice(
              `Thanks. ${v.name} is out of search until we've checked its link.`,
            );
            refresh();
          })
        }
        askSignIn={askSignIn}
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

  // A clash with your plans has to be acknowledged once per date, time and set of plans;
  // after that the banner above the results keeps it in view.
  const clashKey =
    clashes.now.length > 0
      ? [
          search.date,
          search.time,
          ...clashes.now.map((c) => c.title + c.when),
        ].join("|")
      : "";
  const [seenClash, setSeenClash] = useState("");
  const clashModal =
    tab === "find" && searched && clashKey && clashKey !== seenClash ? (
      <Modal
        label="You already have plans"
        onClose={() => setSeenClash(clashKey)}
      >
        <div className="confirm">
          <h2>
            You already have plans around {clock(search.time)} on{" "}
            {shortDate(search.date)}
          </h2>
          <ClashList items={clashes.now} />
          <p className="muted small">Counting 2 hours for a meal.</p>
          <div className="confirm-actions">
            <button
              className="ghost"
              onClick={() => {
                setSeenClash(clashKey);
                document.getElementById("search-time")?.focus();
              }}
            >
              Pick another time
            </button>
            <button
              className="primary"
              autoFocus
              onClick={() => setSeenClash(clashKey)}
            >
              Got it, keep looking
            </button>
          </div>
        </div>
      </Modal>
    ) : null;

  // Said once above the results: it's about your evening, not any one restaurant.
  const booked = fromThisSearch ? (
    <div className="ask booked small" role="status">
      <b>
        Booked: {fromThisSearch.name}, {shortDate(fromThisSearch.date)} at{" "}
        {clock(fromThisSearch.time)}
      </b>
      <span>
        It's in Events
        {fromThisSearch.google_event_id
          ? " and on your Google Calendar"
          : ""}.{" "}
        <button className="link" onClick={() => setTab("events")}>
          See Events
        </button>
      </span>
    </div>
  ) : null;

  const clashNote =
    clashes.now.length > 0 ? (
      <div className="ask clash small" role="status">
        <b>
          You already have plans around {clock(search.time)} on{" "}
          {shortDate(search.date)}
        </b>
        <ClashList items={clashes.now} />
        <span className="muted">Counting 2 hours for a meal.</span>
      </div>
    ) : clashes.calendarFailed ? (
      <p className="muted small">
        Couldn't check your Google Calendar for clashes.
      </p>
    ) : null;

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
      className={`searchbar ${searched ? "compact" : ""}`}
      onSubmit={(e) => {
        e.preventDefault();
        if (byName && !place) return; // typed, but nothing picked from the list
        setSearch({ ...search, ...bookable(search.date, search.time) }); // the page may have sat open
        setSearched(true);
      }}
    >
      {byName ? (
        <PlacePicker
          key={places.length > 0 ? "ready" : "loading"} // a shared restaurant is picked once names load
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
        <DateField
          value={search.date}
          onChange={(date) =>
            setSearch({ ...search, ...bookable(date, search.time) })
          }
        />
      </label>
      <label>
        <span>Time</span>
        <select
          id="search-time"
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
          Resy Booker <span>SF to San Jose</span>
        </h1>
        <nav>
          <button
            className={tab === "find" ? "active" : ""}
            onClick={() => setTab("find")}
          >
            Find a table
          </button>
          <button
            className={tab === "places" ? "active" : ""}
            onClick={() => setTab("places")}
          >
            My places
          </button>
          <button
            className={tab === "events" ? "active" : ""}
            onClick={() => setTab("events")}
          >
            Events{" "}
            {next.length > 0 && <span className="count ok">{next.length}</span>}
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
          {askSignIn ? (
            <button
              className="link"
              onClick={() => askSignIn("Sign in to Resy Booker.")}
            >
              Sign in
            </button>
          ) : (
            <>
              {user?.display_name || user?.email} ·{" "}
              <button className="link" onClick={logout}>
                Sign out
              </button>
            </>
          )}
        </div>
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
          <p className="pitch">
            Plans fell through? Find what's open nearby, then check times on
            Resy.
          </p>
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
                {named && clashNote}
                {named && (
                  <>
                    <ul className="results">{card(live(named))}</ul>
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
                    Ratings and hours from Google Maps
                  </p>
                )}
              </>
            ) : (
              <>
                <div className="refine">
                  <select
                    value={refine.cuisine ?? ""}
                    onChange={(e) =>
                      setRefine({
                        ...refine,
                        cuisine: e.target.value || undefined,
                      })
                    }
                    aria-label="Cuisine"
                  >
                    <option value="">Any cuisine</option>
                    {[...(options?.cuisines ?? [])]
                      .sort((a, b) => a.value.localeCompare(b.value))
                      .map((c) => (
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
                    onClick={() =>
                      setRefine({ ...refine, credit: !refine.credit })
                    }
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
                {loading || (open.length === 0 && planBLoading) ? (
                  <p className="empty">
                    Looking for places open {around} at {clock(search.time)} on{" "}
                    {shortDate(search.date)}…
                  </p>
                ) : open.length > 0 ? (
                  <p className="muted small">
                    {open.length} {open.length === 1 ? "place" : "places"} open{" "}
                    {around} · {shortDate(search.date)}, {clock(search.time)} ·{" "}
                    {search.party} {search.party === 1 ? "person" : "people"} ·{" "}
                    {byRating
                      ? "highest Google rating first"
                      : `nearest to ${search.where} center first`}
                    {checkingHours && " · checking more opening hours…"}
                  </p>
                ) : refine.credit &&
                  unsure.length + closed.length + backup.length === 0 ? (
                  <p className="empty">
                    No matches {around} are marked as taking the Resy Credit.
                    Turn this filter off, check a place on Resy, then answer{" "}
                    <b>Resy Credit?</b> on its card. It will show up here from
                    then on.
                  </p>
                ) : (
                  <p className="empty">
                    Nothing we know is open {around} at {clock(search.time)} on{" "}
                    {shortDate(search.date)}
                    {checkingHours
                      ? " yet. Checking opening hours…"
                      : unsure.length > 0
                        ? ". Check the hours of these first."
                        : backup.length > 0
                          ? ", but these are close."
                          : ". Try another time or a wider distance."}
                  </p>
                )}
                {open.length === 0 &&
                  !loading &&
                  !planBLoading &&
                  !checkingHours &&
                  widen.length > 0 && (
                    <div className="widen">
                      {widen.map(([label, next]) => (
                        <button
                          key={label}
                          className="ghost"
                          onClick={() => setRefine(next)}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  )}
                {booked}
                {clashNote}
                {clashModal}
                <ul className="results">{open.map((v) => card(v))}</ul>
                {unsure.length > 0 && (
                  <>
                    <h3 className="planb">
                      {checkingHours
                        ? "Checking opening hours…"
                        : "Hours not confirmed"}
                    </h3>
                    <ul className="results">{unsure.map((v) => card(v))}</ul>
                  </>
                )}
                {closed.length > 0 && (
                  <details className="closed">
                    <summary>
                      {closed.length} not open at {clock(search.time)} on{" "}
                      {shortDate(search.date)}
                    </summary>
                    <ul className="results">{closed.map((v) => card(v))}</ul>
                  </details>
                )}
                {backup.length > 0 && (
                  <>
                    <h3 className="planb">
                      {open.length > 0
                        ? "Also close by"
                        : "Close, but outside your search"}
                    </h3>
                    <ul className="results">
                      {backup.map((v) =>
                        card(
                          v,
                          relaxed(v, {
                            cuisine: refine.cuisine,
                            miles: refine.miles,
                            where: search.where,
                            walkIns: refine.walkIns,
                          }),
                        ),
                      )}
                    </ul>
                  </>
                )}
                {anyRating && (
                  <p className="muted small attribution">
                    Ratings and hours from Google Maps
                  </p>
                )}
              </>
            )}
            <div className="add-wrap">
              <AddVenue onSuggested={loadApprovals} askSignIn={askSignIn} />
            </div>
          </aside>
          <section className="map-wrap">
            <MapView
              venues={
                mode === "place"
                  ? named
                    ? [live(named)]
                    : []
                  : [...open, ...unsure, ...closed, ...backup]
              }
              at={clock(search.time)}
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

      {popupId && tab !== "find" && (
        <Modal label="Restaurant details" onClose={() => setPopupId(null)}>
          <VenueDetail
            venueId={popupId}
            isAdmin={isAdmin}
            onClose={() => setPopupId(null)}
            onChanged={refresh}
          />
        </Modal>
      )}
      {asking && !user && (
        <Modal
          label="Sign in"
          onClose={() => {
            kept = null;
            setAsking(null);
          }}
        >
          <AuthPage
            why={asking}
            onClose={() => {
              kept = null;
              setAsking(null);
            }}
          />
        </Modal>
      )}
      {askSignIn && (tab === "places" || tab === "events") && (
        <main className="signin">
          <h2>
            {tab === "places"
              ? "Keep track of places"
              : "Keep your bookings together"}
          </h2>
          <p className="muted">
            {tab === "places"
              ? "Save where you want to eat and where you've been."
              : "Save what you booked, see your week, and get warned about clashes."}
          </p>
          <button
            className="primary"
            onClick={() =>
              askSignIn(
                tab === "places"
                  ? "Sign in to see your places."
                  : "Sign in to see your events.",
              )
            }
          >
            Sign in
          </button>
        </main>
      )}
      {tab === "places" && user && (
        <MyPlaces
          items={mine}
          error={mineError}
          places={places}
          onPut={putMine}
          card={(v) => card(live(v))}
        />
      )}
      {tab === "events" && user && (
        <Events
          google={google}
          bookings={bookings}
          next={next}
          onAddToGoogle={addToGoogle}
          onRemove={removeBooking}
        />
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
          <CreditReports version={version} onChanged={refresh} />
          <LinkReports version={version} onChanged={refresh} />
          <ReviewQueue onChanged={refresh} onOpenVenue={setPopupId} />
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
