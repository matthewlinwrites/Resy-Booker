import { useState } from 'react'
import type { Venue } from './api'
import type { Booking } from './bookings'
import { releaseReminder } from './bookings'
import type { Rating } from './ratings'
import { TIMES, clock, shortDate, when } from './time'

interface Props {
  v: Venue
  rating?: Rating | null
  date: string
  time: string
  party: number
  selected: boolean
  onOpen: () => void
  onBooked: (b: Omit<Booking, 'id'>) => void
}

/**
 * A result card. The action is the point: either go pick a time on Resy for your date, or, if
 * your date isn't released yet, save a reminder for the minute it opens. We never show time
 * slots: those live only in Resy, and a made-up slot is worse than none.
 */
export default function VenueCard({ v, rating, date, time, party, selected, onOpen, onBooked }: Props) {
  const [logging, setLogging] = useState(false)
  const [at, setAt] = useState(time)
  const f = v.for_date
  const url = f?.book_url ?? null
  const cuisine = v.fields.cuisine?.value.groups as string[] | undefined
  const credit = v.fields.resy_credit?.value.status === 'eligible'
  const notYet = f?.bookable_now === false && f.opens_at

  return (
    <li className={`card ${selected ? 'selected' : ''}`}>
      <button className="card-head" onClick={onOpen}>
        <span className="name">{v.name}</span>
        <span className="muted small">
          {[cuisine?.join(', '), v.city, v.distance_miles !== null && `${v.distance_miles} mi`]
            .filter(Boolean)
            .join(' · ')}
        </span>
        {credit && <span className="pill credit">Resy Credit</span>}
      </button>
      {rating && (
        <a className="stars small" href={rating.url ?? undefined} target="_blank" rel="noreferrer">
          ★ {rating.stars.toFixed(1)} <span className="muted">({rating.count.toLocaleString()} on Google)</span>
        </a>
      )}

      {f?.hours_note && (
        <p className={`status ${f.open_state === 'closed' || f.open_at_time === false ? 'bad' : f.open_state === 'unknown' ? 'wait' : 'muted'}`}>
          {f.open_at_time === false && f.open_state === 'open'
            ? `Not open at ${clock(time)} · ${f.hours}`
            : f.hours_note}
        </p>
      )}
      {notYet ? (
        <p className="status wait">{shortDate(date)} opens {when(f.opens_at!)}</p>
      ) : f?.bookable_now ? (
        <p className="status ok">{shortDate(date)} is open for booking</p>
      ) : null}

      {logging ? (
        <div className="actions">
          <select value={at} onChange={(e) => setAt(e.target.value)} aria-label="Booked time">
            {TIMES.map((t) => (
              <option key={t} value={t}>
                {clock(t)}
              </option>
            ))}
          </select>
          <button
            className="primary"
            onClick={() => {
              onBooked({ venueId: v.id, name: v.name, city: v.city, date, time: at, party, resyUrl: url })
              setLogging(false)
            }}
          >
            Save to Upcoming
          </button>
          <button className="link" onClick={() => setLogging(false)}>
            Cancel
          </button>
        </div>
      ) : (
        <div className="actions">
          {notYet ? (
            <button className="primary" onClick={() => releaseReminder(v.name, f.opens_at!, date, url)}>
              Remind me when it opens
            </button>
          ) : (
            url && (
              <a className="primary" href={url} target="_blank" rel="noreferrer">
                See {shortDate(date)} times on Resy
              </a>
            )
          )}
          <button className="link" onClick={() => setLogging(true)}>
            I booked it
          </button>
        </div>
      )}
    </li>
  )
}
