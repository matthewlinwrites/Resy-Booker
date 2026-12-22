import { useState } from 'react'
import type { Venue } from './api'
import type { BookingIn } from './api'
import type { Rating } from './ratings'
import type { Wanted } from './lists'
import { TIMES, clock, shortDate, when } from './time'

interface Props {
  v: Venue
  rating?: Rating | null
  date: string
  time: string
  party: number
  selected: boolean
  wanted: Wanted
  /** "Claire wants this", "You both want this" */
  wantedBy: string | null
  onWant: (want: boolean) => Promise<void>
  onOpen: () => void
  onBooked: (b: BookingIn) => void
  /** Save a reminder for when the date opens: on Google Calendar if connected, else a .ics file. */
  onRemind: (opensAt: string, url: string | null) => Promise<'google' | 'file'>
  /** Record what Resy says about the Amex credit; `url` is the page it was seen on. */
  onCredit: (status: 'eligible' | 'not_eligible', url: string) => Promise<void>
}

/**
 * A result card. The action is the point: either go pick a time on Resy for your date, or, if
 * your date isn't released yet, save a reminder for the minute it opens. We never show time
 * slots: those live only in Resy, and a made-up slot is worse than none.
 */
export default function VenueCard({ v, rating, date, time, party, selected, wanted, wantedBy, onWant, onOpen, onBooked, onRemind, onCredit }: Props) {
  const [logging, setLogging] = useState(false)
  const [reminded, setReminded] = useState<string | null>(null) // the date a reminder was saved for
  const [remindError, setRemindError] = useState<string | null>(null)
  const [at, setAt] = useState(time)
  const f = v.for_date
  const url = f?.book_url ?? null
  const cuisine = v.fields.cuisine?.value.groups as string[] | undefined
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
      </button>
      <WantMark name={v.name} wanted={wanted} wantedBy={wantedBy} onWant={onWant} />
      <CreditMark v={v} onCredit={onCredit} />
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
        <p className="status ok">Resy has released {shortDate(date)}</p>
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
              onBooked({ venue_id: v.id, name: v.name, city: v.city, date, time: at, party, resy_url: url })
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
            reminded === date ? (
              <span className="status ok">Reminder on your calendar</span>
            ) : (
              <button
                className="primary"
                onClick={() =>
                  onRemind(f.opens_at!, url).then(
                    (where) => {
                      setRemindError(null)
                      if (where === 'google') setReminded(date)
                    },
                    (e: Error) => setRemindError(`Couldn't add the reminder: ${e.message}`),
                  )
                }
              >
                Remind me when it opens
              </button>
            )
          ) : (
            url &&
            (url.includes('resy.com/cities/') ? (
              <a
                className="primary"
                href={url}
                target="_blank"
                rel="noreferrer"
                title={`Opens Resy on ${shortDate(date)} at ${clock(time)}, party of ${party}. This app can't see Resy's availability.`}
              >
                Check times on Resy
              </a>
            ) : (
              <a className="primary" href={url} target="_blank" rel="noreferrer" title="Their Resy booking is on their own site">
                Book on their website
              </a>
            ))
          )}
          <button className="link" onClick={() => setLogging(true)}>
            I booked it
          </button>
          {remindError && <p className="error small">{remindError}</p>}
        </div>
      )}
    </li>
  )
}

/**
 * Whether the Amex Resy credit works here. Only a person can say (we never read Resy), so an
 * unmarked place asks, and a marked one can be changed: eligibility comes and goes.
 */
function CreditMark({ v, onCredit }: Pick<Props, 'v' | 'onCredit'>) {
  const [editing, setEditing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const field = v.fields.resy_credit
  const status = field?.value.status
  const known = status === 'eligible' || status === 'not_eligible'
  const page = (v.fields.booking_url?.value.url as string | undefined) ?? v.website

  const save = (s: 'eligible' | 'not_eligible') => {
    if (!page) return
    setBusy(true)
    setError(null)
    onCredit(s, page)
      .then(() => setEditing(false))
      .catch((e: Error) => setError(`Couldn't save: ${e.message}`))
      .finally(() => setBusy(false))
  }

  if (known && !editing) {
    return (
      <div className="credit-mark small">
        {status === 'eligible' ? (
          <span className="pill credit">Resy Credit</span>
        ) : (
          <span className="muted">No Resy Credit</span>
        )}
        {field.status === 'stale' && <span className="status wait">Marked over 2 weeks ago, check again</span>}
        {page && (
          <button className="link" onClick={() => setEditing(true)} aria-label={`Change Resy Credit for ${v.name}`}>
            Change
          </button>
        )}
      </div>
    )
  }
  if (!page) return null
  return (
    <div className="credit-mark small" role="group" aria-label={`Does ${v.name} take the Resy Credit?`}>
      <span className="muted">Resy Credit?</span>
      <button className="link" disabled={busy} onClick={() => save('eligible')}>
        Yes
      </button>
      <button className="link" disabled={busy} onClick={() => save('not_eligible')}>
        No
      </button>
      {editing && (
        <button className="link" disabled={busy} onClick={() => setEditing(false)}>
          Cancel
        </button>
      )}
      {error && <span className="error">{error}</span>}
    </div>
  )
}

/** Your heart on the shared list, and who else picked it. */
function WantMark({ name, wanted, wantedBy, onWant }: { name: string } & Pick<Props, 'wanted' | 'wantedBy' | 'onWant'>) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  return (
    <div className="want small">
      <button
        className={`link heart ${wanted.mine ? 'on' : ''}`}
        aria-pressed={wanted.mine}
        aria-label={`Want to try ${name}`}
        disabled={busy}
        onClick={() => {
          setBusy(true)
          setError(null)
          onWant(!wanted.mine)
            .catch((e: Error) => setError(`Couldn't save: ${e.message}`))
            .finally(() => setBusy(false))
        }}
      >
        {wanted.mine ? '♥' : '♡'} Want to try
      </button>
      {wantedBy && <span className={wanted.everyone ? 'pill both' : 'muted'}>{wantedBy}</span>}
      {error && <span className="error">{error}</span>}
    </div>
  )
}
