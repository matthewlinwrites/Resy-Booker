import { useEffect, useMemo, useRef, useState } from 'react'
import { api, type CalendarItem } from './api'
import type { Booking } from './bookings'
import { pacific } from './bookings'
import { addDays, groupWeek, layoutDay, localIso, sameDay, startOfWeek, timeRange, weekTitle } from './calendar'
import type { Google } from './google'
import { mealAt } from './time'

const HOUR = 44 // px per hour; keep in sync with .cal-hours in index.css
const SCROLL_TO = 16 // open the grid at 4 PM: dinner is what this app is for
const HOURS = Array.from({ length: 24 }, (_, i) => i)

interface Props {
  google: Google
  bookings: Booking[]
  /** An event was clicked. Dinners saved here come with their booking. */
  onOpen: (it: CalendarItem, booking?: Booking) => void
  /** Change this to load the week again. */
  version: number
}

const hourLabel = (h: number) => (h === 0 ? '12 AM' : h < 12 ? `${h} AM` : h === 12 ? '12 PM' : `${h - 12} PM`)

/** Bookings saved here but not on Google Calendar (made before connecting) still show, marked. */
function localDinners(bookings: Booking[]): CalendarItem[] {
  return bookings
    .filter((b) => !b.google_event_id)
    .map((b) => {
      const start = pacific(b.date, b.time)
      return {
        id: `local:${b.id}`,
        summary: `${mealAt(b.time)} at ${b.name} (${b.party}) · not on Google yet`,
        start: start.toISOString(),
        end: new Date(start.getTime() + 2 * 3_600_000).toISOString(),
        all_day: false,
        location: `${b.name}, ${b.city}`,
        html_link: null,
        kind: 'dinner-local',
        busy: true,
      }
    })
}

function Chip({ it, style, onOpen }: { it: CalendarItem; style?: React.CSSProperties; onOpen: (it: CalendarItem) => void }) {
  const cls = `cal-ev ${it.kind ? `k-${it.kind}` : ''} ${it.busy ? '' : 'free'}`
  const title = [it.summary, timeRange(it), it.location].filter(Boolean).join('\n')
  return (
    <button className={cls} style={style} title={title} onClick={() => onOpen(it)}>
      <b>{it.summary}</b>
      {!it.all_day && <span>{timeRange(it)}</span>}
    </button>
  )
}

export default function CalendarView({ google, bookings, onOpen, version }: Props) {
  const open = (it: CalendarItem) =>
    onOpen(it, bookings.find((b) => b.google_event_id === it.id || `local:${b.id}` === it.id))
  const [weekStart, setWeekStart] = useState(() => startOfWeek(new Date()))
  const [items, setItems] = useState<CalendarItem[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [now, setNow] = useState(() => new Date())
  const grid = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 60_000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    if (!google.connected) return
    let stale = false
    setLoading(true)
    api
      .calendarEvents(localIso(weekStart), localIso(addDays(weekStart, 7)))
      .then((xs) => {
        if (stale) return
        setItems(xs)
        setError(null)
      })
      .catch((e: Error) => !stale && setError(e.message))
      .finally(() => !stale && setLoading(false))
    return () => {
      stale = true
    }
  }, [google.connected, weekStart, bookings, version])

  useEffect(() => {
    if (grid.current) grid.current.scrollTop = SCROLL_TO * HOUR
  }, [google.connected])

  const days = useMemo(() => groupWeek([...items, ...localDinners(bookings)], weekStart), [items, bookings, weekStart])
  const anyAllDay = days.some((d) => d.allDay.length > 0)

  if (!google.status) return null
  if (!google.connected) {
    return (
      <div className="cal-empty">
        <h2>Your calendar</h2>
        {google.status.configured ? (
          <>
            <p className="muted">See your week next to your restaurant plans. Connect Google Calendar to show it here.</p>
            <button className="primary" onClick={google.connect}>
              Connect Google Calendar
            </button>
          </>
        ) : (
          <p className="muted">Google Calendar isn't set up on the server yet (see README).</p>
        )}
      </div>
    )
  }

  return (
    <div className="cal">
      <div className="cal-bar">
        <h2>{weekTitle(weekStart)}</h2>
        <div className="cal-nav">
          <button className="ghost" onClick={() => setWeekStart(startOfWeek(new Date()))}>
            Today
          </button>
          <button className="ghost" aria-label="Previous week" onClick={() => setWeekStart(addDays(weekStart, -7))}>
            ‹
          </button>
          <button className="ghost" aria-label="Next week" onClick={() => setWeekStart(addDays(weekStart, 7))}>
            ›
          </button>
          {loading && <span className="muted small">Loading…</span>}
        </div>
      </div>
      {error && <p className="error">{error}</p>}

      {/* Wide screens: a week grid. */}
      <div className="cal-week">
        <div className="cal-head">
          <div />
          {days.map((d) => (
            <div key={d.date.toISOString()} className={sameDay(d.date, now) ? 'today' : ''}>
              <span>{d.date.toLocaleDateString(undefined, { weekday: 'short' })}</span>
              <b>{d.date.getDate()}</b>
            </div>
          ))}
        </div>
        {anyAllDay && (
          <div className="cal-allday">
            <div className="muted small">all day</div>
            {days.map((d) => (
              <div key={d.date.toISOString()}>
                {d.allDay.map((it) => (
                  <Chip key={it.id} it={it} onOpen={open} />
                ))}
              </div>
            ))}
          </div>
        )}
        <div className="cal-scroll" ref={grid}>
          <div className="cal-hours" style={{ height: 24 * HOUR }}>
            <div className="cal-gutter">
              {HOURS.map((h) => (
                <span key={h} style={{ top: h * HOUR }}>
                  {h > 0 && hourLabel(h)}
                </span>
              ))}
            </div>
            {days.map((d) => (
              <div key={d.date.toISOString()} className="cal-col">
                {HOURS.map((h) => (
                  <div key={h} className="cal-line" style={{ top: h * HOUR }} />
                ))}
                {sameDay(d.date, now) && (
                  <div className="cal-now" style={{ top: ((now.getHours() * 60 + now.getMinutes()) / 60) * HOUR }} />
                )}
                {layoutDay(d.timed).map((p) => (
                  <Chip
                    key={p.item.id}
                    it={p.item}
                    onOpen={open}
                    style={{
                      position: 'absolute',
                      top: (p.startMin / 60) * HOUR,
                      height: ((p.endMin - p.startMin) / 60) * HOUR - 2,
                      left: `calc(${(p.col / p.cols) * 100}% + 2px)`,
                      width: `calc(${100 / p.cols}% - 4px)`,
                    }}
                  />
                ))}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Phones: one list, day by day. */}
      <ol className="cal-agenda">
        {days.map((d) => (
          <li key={d.date.toISOString()} className={sameDay(d.date, now) ? 'today' : ''}>
            <h3>{d.date.toLocaleDateString(undefined, { weekday: 'long', month: 'short', day: 'numeric' })}</h3>
            {d.allDay.length + d.timed.length === 0 ? (
              <p className="muted small">Nothing scheduled</p>
            ) : (
              [...d.allDay, ...d.timed].map((it) => <Chip key={it.id} it={it} onOpen={open} />)
            )}
          </li>
        ))}
      </ol>

      <p className="muted small cal-legend">
        <span className="dot k-dinner" /> booked here <span className="dot k-opening" /> tables open{' '}
        <span className="dot" /> rest of your calendar · times in your time zone
      </p>
    </div>
  )
}
