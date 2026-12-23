import { useState } from "react";
import { api, type CalendarItem } from "./api";
import type { Booking, BookingStore } from "./bookings";
import { timeRange } from "./calendar";
import { eventsOn, findConflicts, type Conflict } from "./conflicts";
import type { Google } from "./google";
import Modal from "./Modal";
import RemoveConfirm, { RemoveBooking } from "./RemoveConfirm";
import ShareButton from "./ShareButton";
import { TIMES, clock, isoDay, mealAt, shortDate, timesFor } from "./time";
import { ClashList } from "./VenueCard";

/** What was clicked: a dinner saved here, or anything else on the calendar. */
export type Opened = { booking: Booking } | { item: CalendarItem };

interface Props {
  opened: Opened;
  bookings: BookingStore;
  google: Google;
  onClose: () => void;
  /** An event that isn't a saved dinner was deleted from Google Calendar. */
  onEventRemoved: () => void;
}

export default function EventPopup(props: Props) {
  const { opened, onClose } = props;
  const label =
    "booking" in opened ? `${mealAt(opened.booking.time)} at ${opened.booking.name}` : opened.item.summary;
  return (
    <Modal label={label} onClose={onClose}>
      <div className="confirm">
        {"booking" in opened ? (
          <DinnerForm {...props} b={opened.booking} />
        ) : (
          <OtherEvent {...props} it={opened.item} />
        )}
        {/* Last, so the first field gets the focus; CSS puts it top right. */}
        <button className="ghost close" onClick={onClose} aria-label="Close">
          ✕
        </button>
      </div>
    </Modal>
  );
}

function DinnerForm({ b, bookings, google, onClose }: Props & { b: Booking }) {
  const [date, setDate] = useState(b.date);
  const [time, setTime] = useState(b.time);
  const [party, setParty] = useState(b.party);
  const [clash, setClash] = useState<Conflict[]>([]);
  const [removing, setRemoving] = useState(false); // asking first
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const moved = date !== b.date || time !== b.time;
  const changed = moved || party !== b.party;
  // Its own time stays on offer even if it isn't one of ours, or has passed.
  const times = [
    ...new Set([...timesFor(date), ...(date === b.date ? [b.time] : [])]),
  ].sort();

  const run = async (work: () => Promise<string | null | undefined>) => {
    setBusy(true);
    setError(null);
    try {
      const calendarError = await work();
      if (calendarError) google.setNotice(calendarError);
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  };
  const save = async (evenIfClash: boolean) => {
    if (moved && !evenIfClash) {
      setBusy(true);
      const events = google.connected ? await eventsOn(date).catch(() => []) : [];
      const found = findConflicts(date, time, bookings.items, events, b);
      setBusy(false);
      if (found.length > 0) return setClash(found);
    }
    await run(async () => (await bookings.update(b.id, { date, time, party })).calendar_error);
  };
  const pickDate = (d: string) => {
    if (!d) return;
    setDate(d);
    setClash([]);
    const open = timesFor(d);
    if (d !== b.date && !open.includes(time)) setTime(open[0] ?? TIMES[0]);
  };

  // Takes over the pop-up; "Keep it" brings the form back with any edits.
  if (removing)
    return (
      <RemoveBooking
        b={b}
        busy={busy}
        error={error}
        onKeep={() => setRemoving(false)}
        onRemove={() => run(() => bookings.remove(b.id))}
      />
    );
  return (
    <>
      <h2>{mealAt(b.time)} at {b.name}</h2>
      <p className="muted">
        {b.city} · {shortDate(b.date)}, {clock(b.time)}
        {b.google_event_id ? " · on your Google Calendar" : ""}
      </p>
      <div className="event-form">
        <label>
          Date
          <input
            type="date"
            value={date}
            min={isoDay(0)}
            onChange={(e) => pickDate(e.target.value)}
          />
        </label>
        <label>
          Time
          <select
            value={time}
            onChange={(e) => {
              setTime(e.target.value);
              setClash([]);
            }}
          >
            {times.map((t) => (
              <option key={t} value={t}>
                {clock(t)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Party
          <select
            value={party}
            onChange={(e) => setParty(Number(e.target.value))}
          >
            {[...new Set([1, 2, 3, 4, 5, 6, 7, 8, b.party])]
              .sort((x, y) => x - y)
              .map((n) => (
                <option key={n} value={n}>
                  {n} {n === 1 ? "person" : "people"}
                </option>
              ))}
          </select>
        </label>
      </div>
      <p className="muted small">
        This updates your plans here{b.google_event_id ? " and on Google Calendar" : ""},
        not the reservation. Change that{" "}
        {b.resy_url ? (
          <a href={b.resy_url} target="_blank" rel="noreferrer">
            on Resy ↗
          </a>
        ) : (
          "on Resy"
        )}{" "}
        too.
      </p>
      {clash.length > 0 && (
        <div className="ask clash small" role="alert">
          <b>You already have plans then</b>
          <ClashList items={clash} />
        </div>
      )}
      {error && <p className="error">{error}</p>}
      <div className="confirm-actions">
        {b.venue_id && (
          <ShareButton
            what={{ venue: b.venue_id, date: b.date, time: b.time, party: b.party }}
            title={`${mealAt(b.time)} at ${b.name}`}
          />
        )}
        {google.connected && !b.google_event_id && (
          <button
            className="ghost"
            disabled={busy}
            onClick={() =>
              run(async () => (await bookings.addToCalendar(b.id)).calendar_error)
            }
          >
            Add to Google Calendar
          </button>
        )}
        <span className="gap" />
        <button
          className="primary"
          disabled={busy}
          onClick={() => {
            setError(null);
            setRemoving(true);
          }}
        >
          Remove
        </button>
        <button
          className="primary save"
          disabled={busy || !changed}
          onClick={() => save(clash.length > 0)}
        >
          {busy ? "Saving…" : clash.length > 0 ? "Save anyway" : "Save changes"}
        </button>
      </div>
    </>
  );
}

/** Reminders we made can be removed here. The rest of your calendar is only shown. */
function OtherEvent({
  it,
  onClose,
  onEventRemoved,
}: Props & { it: CalendarItem }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false); // asking first
  const ours = it.kind === "opening" || it.kind === "dinner";
  const day = it.all_day ? it.start : new Date(it.start).toLocaleDateString("en-CA");
  const remove = () => {
    setBusy(true);
    setError(null);
    api
      .deleteCalendarEvent(it.id)
      .then(() => {
        onEventRemoved();
        onClose();
      })
      .catch((e: Error) => {
        setError(e.message);
        setBusy(false);
      });
  };
  if (removing)
    return (
      <RemoveConfirm
        title={it.kind === "opening" ? "Remove this reminder?" : "Remove this event?"}
        what={`${it.summary}, ${shortDate(day)}`}
        effect="It comes off your Google Calendar. This can't be undone here."
        busy={busy}
        error={error}
        onKeep={() => setRemoving(false)}
        onRemove={remove}
      />
    );
  return (
    <>
      <h2>{it.summary}</h2>
      <p>
        {shortDate(day)} · {timeRange(it)}
      </p>
      {it.location && <p className="muted">{it.location}</p>}
      {!ours && (
        <p className="muted small">
          From your Google Calendar. Resy Booker only changes events it added.
        </p>
      )}
      {error && <p className="error">{error}</p>}
      {ours && (
        <div className="confirm-actions">
          <button
            className="primary"
            disabled={busy}
            onClick={() => {
              setError(null);
              setRemoving(true);
            }}
          >
            Remove
          </button>
        </div>
      )}
    </>
  );
}
