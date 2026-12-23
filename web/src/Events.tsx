import {
  bookingCalendar,
  type Booking,
  type BookingStore,
} from "./bookings";
import { useState } from "react";
import CalendarView from "./CalendarView";
import EventPopup, { type Opened } from "./EventPopup";
import type { Google } from "./google";
import Modal from "./Modal";
import { RemoveBooking } from "./RemoveConfirm";
import ShareButton from "./ShareButton";
import { clock, mealAt, shortDate } from "./time";

interface Props {
  google: Google;
  bookings: BookingStore;
  /** Booked dinners from today on, soonest first. */
  next: Booking[];
  onAddToGoogle: (b: Booking) => void;
  onRemove: (b: Booking) => Promise<unknown>;
}

/** Your plans in one place: the dinners you've booked, then the week they sit in. */
export default function Events({
  google,
  bookings,
  next,
  onAddToGoogle,
  onRemove,
}: Props) {
  const [opened, setOpened] = useState<Opened | null>(null);
  const [removing, setRemoving] = useState<Booking | null>(null); // asking first
  const [busy, setBusy] = useState(false);
  const [version, setVersion] = useState(0); // bump to load the week again
  return (
    <main className="events">
      <div className="events-head">
        <h2>Booked meals</h2>
        {/* Not connected: the calendar below asks, so there's one button for it. */}
        {google.status?.connected && (
          <div className="gcal muted small">
            Google Calendar: connected
            {google.status.email ? ` as ${google.status.email}` : ""} ·{" "}
            <button className="link" onClick={google.disconnect}>
              Disconnect
            </button>
          </div>
        )}
      </div>
      {bookings.error && <p className="error">{bookings.error}</p>}
      {next.length === 0 && !bookings.error && (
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
                {b.google_event_id && " · ✓ In Google Calendar"}
              </span>
            </div>
            <div className="actions">
              <button className="ghost" onClick={() => setOpened({ booking: b })}>
                Change
              </button>
              {b.google_event_id ? null : google.connected ? (
                <button className="primary" onClick={() => onAddToGoogle(b)}>
                  Add to Google Calendar
                </button>
              ) : (
                <button className="primary" onClick={() => bookingCalendar(b)}>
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
              {b.venue_id && (
                <ShareButton
                  what={{
                    venue: b.venue_id,
                    date: b.date,
                    time: b.time,
                    party: b.party,
                  }}
                  title={`${mealAt(b.time)} at ${b.name}`}
                />
              )}
              <button className="primary" onClick={() => setRemoving(b)}>
                Remove
              </button>
            </div>
          </li>
        ))}
      </ul>
      <CalendarView
        google={google}
        bookings={bookings.items}
        version={version}
        onOpen={(item, booking) => setOpened(booking ? { booking } : { item })}
      />
      {removing && (
        <Modal label="Remove this booking?" onClose={() => !busy && setRemoving(null)}>
          <div className="confirm">
            <RemoveBooking
              b={removing}
              busy={busy}
              onKeep={() => setRemoving(null)}
              onRemove={async () => {
                setBusy(true);
                await onRemove(removing); // says so in the header if it fails
                setBusy(false);
                setRemoving(null);
              }}
            />
          </div>
        </Modal>
      )}
      {opened && (
        <EventPopup
          opened={opened}
          bookings={bookings}
          google={google}
          onClose={() => setOpened(null)}
          onEventRemoved={() => setVersion((n) => n + 1)}
        />
      )}
    </main>
  );
}
