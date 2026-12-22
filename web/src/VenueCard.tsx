import { useEffect, useState } from 'react'
import type { Venue } from './api'
import type { Booking, BookingIn, LinkProblem, ListName } from './api'
import { ago } from './format'
import type { Rating } from './ratings'
import ShareButton from './ShareButton'
import { TIMES, clock, shortDate, when } from './time'

interface Props {
  v: Venue
  rating?: Rating | null
  date: string
  time: string
  party: number
  selected: boolean
  onOpen: () => void
  /** Which of your lists it's on, if any. */
  list?: ListName
  /** Move it to a list, or take it off with null. */
  onList: (list: ListName | null) => Promise<void>
  /** Save the booking to Events (and Google Calendar, if linked). Resolves to what was saved. */
  onBooked: (b: BookingIn) => Promise<Booking>
  /** Take a saved booking back off Events (and Google Calendar). */
  onUnbook: (id: string) => Promise<void>
  /** Save a reminder for when the date opens: on Google Calendar if connected, else a .ics file. */
  onRemind: (opensAt: string, url: string | null) => Promise<'google' | 'file'>
  /** They saw (or didn't see) the Resy Credit badge. An admin checks before the mark changes. */
  onCredit: (eligible: boolean) => Promise<void>
  onReportLink: (reason: LinkProblem) => Promise<void>
}

/**
 * A result card. The action is the point: either go pick a time on Resy for your date, or, if
 * your date isn't released yet, save a reminder for the minute it opens. We never show time
 * slots: those live only in Resy, and a made-up slot is worse than none.
 */
export default function VenueCard({ v, rating, date, time, party, selected, onOpen, list, onList, onBooked, onUnbook, onRemind, onCredit, onReportLink }: Props) {
  const [logging, setLogging] = useState(false) // choosing a different time for a saved booking
  const [saved, setSaved] = useState<Booking | null>(null)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [reminded, setReminded] = useState<string | null>(null) // the date a reminder was saved for
  const [remindError, setRemindError] = useState<string | null>(null)
  const [at, setAt] = useState(time)
  const [onResy, setOnResy] = useState(false) // they opened Resy and haven't come back yet
  const [askCredit, setAskCredit] = useState(false)
  const f = v.for_date
  const url = f?.book_url ?? null
  const cuisine = v.fields.cuisine?.value.groups as string[] | undefined
  const notYet = f?.bookable_now === false && f.opens_at

  // Back from Resy, where the badge is: the moment they can answer. See CreditQuestion.
  useEffect(() => {
    if (!onResy) return
    const back = () => {
      if (document.visibilityState !== 'visible') return
      setOnResy(false)
      setAskCredit(true)
    }
    document.addEventListener('visibilitychange', back)
    window.addEventListener('focus', back) // Resy opened in another window
    return () => {
      document.removeEventListener('visibilitychange', back)
      window.removeEventListener('focus', back)
    }
  }, [onResy])

  /** Save at `t`. A time change replaces the earlier booking (and its calendar event). */
  const save = async (t: string, replacing?: Booking) => {
    setSaving(true)
    setSaveError(null)
    try {
      if (replacing) await onUnbook(replacing.id)
      setSaved(await onBooked({ venue_id: v.id, name: v.name, city: v.city, date, time: t, party, resy_url: url }))
      setAt(t)
      setLogging(false)
    } catch (e) {
      setSaveError(`Couldn't save: ${e instanceof Error ? e.message : String(e)}`)
      if (replacing) setSaved(null) // the old one is gone; show "I booked it" again
    } finally {
      setSaving(false)
    }
  }

  const undo = async () => {
    if (!saved) return
    setSaving(true)
    setSaveError(null)
    try {
      await onUnbook(saved.id)
      setSaved(null)
    } catch (e) {
      setSaveError(`Couldn't undo: ${e instanceof Error ? e.message : String(e)}`)
    } finally {
      setSaving(false)
    }
  }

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
      <ListMark name={v.name} list={list} onList={onList} />
      <CreditMark v={v} />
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

      {saved ? (
        <div className="saved small" role="status">
          <span className="status ok">
            Saved to Events for {shortDate(saved.date)} at {clock(saved.time)}
            {saved.google_event_id ? ', and on your Google Calendar' : ''}
          </span>
          {saved.calendar_error && <span className="error">Not on Google Calendar: {saved.calendar_error}</span>}
          {logging ? (
            <span className="actions">
              <select value={at} onChange={(e) => setAt(e.target.value)} aria-label="Booked time">
                {TIMES.map((t) => (
                  <option key={t} value={t}>
                    {clock(t)}
                  </option>
                ))}
              </select>
              <button className="ghost" disabled={saving} onClick={() => save(at, saved)}>
                Save
              </button>
              <button className="link" onClick={() => setLogging(false)}>
                Cancel
              </button>
            </span>
          ) : (
            <span className="actions">
              <button className="link" disabled={saving} onClick={() => setLogging(true)}>
                Wrong time?
              </button>
              <button className="link" disabled={saving} onClick={undo}>
                Undo
              </button>
            </span>
          )}
          {saveError && <span className="error">{saveError}</span>}
        </div>
      ) : (
        <div className="actions main">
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
                onClick={() => setOnResy(needsCredit(v))}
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
          <button className="ghost" disabled={saving} onClick={() => save(time)}>
            {saving ? 'Saving…' : 'I booked it'}
          </button>
          <ShareButton what={{ venue: v.id, date, time, party }} title={v.name} />
          {remindError && <p className="error small">{remindError}</p>}
          {saveError && <p className="error small">{saveError}</p>}
        </div>
      )}
      {askCredit && !logging && !v.credit_waiting && (
        <CreditQuestion name={v.name} onCredit={onCredit} onDone={() => setAskCredit(false)} />
      )}
      {url && !logging && <LinkMark name={v.name} reported={v.link_reported} onReport={onReportLink} />}
    </li>
  )
}

/** Want to try / Been. Pressing the one it's on takes it off. */
function ListMark({ name, list, onList }: { name: string; list?: ListName; onList: Props['onList'] }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const button = (which: ListName, label: string) => (
    <button
      className={`chip ${list === which ? 'on' : ''}`}
      aria-pressed={list === which}
      disabled={busy}
      onClick={() => {
        setBusy(true)
        setError(null)
        onList(list === which ? null : which)
          .catch((e: Error) => setError(`Couldn't save: ${e.message}`))
          .finally(() => setBusy(false))
      }}
    >
      {list === which ? '✓ ' : ''}
      {label}
    </button>
  )
  return (
    <div className="credit-mark small" role="group" aria-label={`Your lists: ${name}`}>
      {button('want', 'Want to try')}
      {button('been', 'Been')}
      {error && <span className="error">{error}</span>}
    </div>
  )
}

const PROBLEMS: [LinkProblem, string][] = [
  ['not_loading', "Page doesn't load"],
  ['wrong_restaurant', 'Wrong restaurant'],
  ['not_on_resy', 'Not on Resy any more'],
]

/** Flag a booking link that doesn't work. Until an admin checks it, everyone sees a warning. */
function LinkMark({ name, reported, onReport }: { name: string; reported: boolean; onReport: Props['onReportLink'] }) {
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  if (reported) return <p className="status wait">Someone reported this booking link as broken. We're checking it.</p>
  if (!asking) {
    return (
      <button className="chip quiet" onClick={() => setAsking(true)} aria-label={`Report a broken link for ${name}`}>
        Link broken?
      </button>
    )
  }
  return (
    <div className="credit-mark small" role="group" aria-label={`What's wrong with the link for ${name}?`}>
      <span className="muted">What's wrong?</span>
      {PROBLEMS.map(([reason, label]) => (
        <button
          key={reason}
          className="chip"
          disabled={busy}
          onClick={() => {
            setBusy(true)
            setError(null)
            onReport(reason)
              .then(() => setAsking(false))
              .catch((e: Error) => setError(`Couldn't send that: ${e.message}`))
              .finally(() => setBusy(false))
          }}
        >
          {label}
        </button>
      ))}
      <button className="chip quiet" disabled={busy} onClick={() => setAsking(false)}>
        Cancel
      </button>
      {error && <span className="error">{error}</span>}
    </div>
  )
}

const FRESH_DAYS = 14 // eligibility comes and goes; the server calls it stale after this too

/** Worth asking about: never checked or checked too long ago, and nobody's answer is waiting. */
function needsCredit(v: Venue): boolean {
  if (v.credit_waiting) return false
  const known = ['eligible', 'not_eligible'].includes(String(v.fields.resy_credit?.value.status))
  const at = v.credit_checked_at
  return !known || !at || Date.now() - new Date(at).getTime() > FRESH_DAYS * 86_400_000
}

/** What an admin last saw on Resy about the Amex Resy Credit. Silent when nobody has checked. */
function CreditMark({ v }: { v: Venue }) {
  const status = v.fields.resy_credit?.value.status
  const known = status === 'eligible' || status === 'not_eligible'
  if (!known && !v.credit_waiting) return null
  return (
    <div className="credit-mark small">
      {status === 'eligible' && <span className="pill credit">Resy Credit</span>}
      {status === 'not_eligible' && <span className="muted">No Resy Credit</span>}
      {known && v.credit_checked_at && <span className="muted">checked {ago(v.credit_checked_at)}</span>}
      {v.credit_waiting && (
        <span className="status wait">
          {known ? 'Someone reported a change. We\'re checking.' : 'Resy Credit reported. We\'re checking.'}
        </span>
      )}
    </div>
  )
}

/** Asked when they come back from Resy, having just had the badge in front of them. */
function CreditQuestion({ name, onCredit, onDone }: { name: string; onCredit: Props['onCredit']; onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const answer = (eligible: boolean) => {
    setBusy(true)
    setError(null)
    onCredit(eligible)
      .then(onDone)
      .catch((e: Error) => {
        setBusy(false)
        setError(`Couldn't send that: ${e.message}`)
      })
  }
  return (
    <div className="ask small" role="group" aria-label={`Resy Credit at ${name}`}>
      <b>Did you see the Resy Credit badge?</b>
      <div className="credit-mark">
        <button className="chip" disabled={busy} onClick={() => answer(true)}>
          Yes
        </button>
        <button className="chip" disabled={busy} onClick={() => answer(false)}>
          No
        </button>
        <button className="chip quiet" disabled={busy} onClick={onDone}>
          Didn't notice
        </button>
      </div>
      {error && <span className="error">{error}</span>}
    </div>
  )
}
