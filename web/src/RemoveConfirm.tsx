import { useEffect, useRef, type ReactNode } from "react";
import type { Booking } from "./bookings";
import { clock, mealAt, shortDate } from "./time";

interface Props {
  /** The question, e.g. "Remove this dinner?" */
  title: string;
  /** What it is, so nobody removes the wrong one. */
  what: string;
  /** Where it disappears from, and what stays. */
  effect: ReactNode;
  busy: boolean;
  error?: string | null;
  onKeep: () => void;
  onRemove: () => void;
}

/** Asked before anything is removed: there's no undo. Fills a pop-up; closing that keeps it. */
export default function RemoveConfirm({ title, what, effect, busy, error, onKeep, onRemove }: Props) {
  // Start on the safe answer. After the pop-up opens, which would focus the first link instead.
  const keep = useRef<HTMLButtonElement>(null);
  useEffect(() => keep.current?.focus(), []);
  return (
    <>
      <h2>{title}</h2>
      <p>
        <b>{what}</b>
      </p>
      <p className="muted">{effect}</p>
      {error && <p className="error">{error}</p>}
      <div className="confirm-actions">
        <button className="ghost" ref={keep} disabled={busy} onClick={onKeep}>
          Keep it
        </button>
        <button className="primary" disabled={busy} onClick={onRemove}>
          {busy ? "Removing…" : "Yes, remove it"}
        </button>
      </div>
    </>
  );
}

/** The same question for a saved booking, wherever it's asked. */
export function RemoveBooking({ b, ...rest }: { b: Booking } & Pick<Props, "busy" | "error" | "onKeep" | "onRemove">) {
  const meal = mealAt(b.time);
  return (
    <RemoveConfirm
      {...rest}
      title={`Remove this ${meal.toLowerCase()}?`}
      what={`${b.name}, ${shortDate(b.date)} at ${clock(b.time)}, ${b.party} ${b.party === 1 ? "person" : "people"}`}
      effect={
        <>
          It comes off your Events{b.google_event_id ? " and your Google Calendar" : ""}. This doesn't cancel your
          reservation. To do that,{" "}
          {b.resy_url ? (
            <a href={b.resy_url} target="_blank" rel="noreferrer">
              go to Resy ↗
            </a>
          ) : (
            "go to Resy"
          )}
          .
        </>
      }
    />
  );
}
