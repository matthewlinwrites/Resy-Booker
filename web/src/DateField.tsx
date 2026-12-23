import { useEffect, useState } from 'react'
import { completeDate, firstDay } from './time'

/**
 * A date box that lets people type. While a year is being typed the browser reports partial
 * dates ("0002-12-22", "0020-12-22"…); acting on those would snap the box back to today mid-word.
 * Typing the day "24" likewise passes through the 2nd. So a typed date counts at once only when it
 * is complete and not in the past; anything else waits until the box loses focus.
 */
export function DateField({ value, onChange }: { value: string; onChange: (date: string) => void }) {
  const [draft, setDraft] = useState(value)
  useEffect(() => setDraft(value), [value])
  const min = firstDay()
  return (
    <input
      type="date"
      value={draft}
      min={min}
      required
      onChange={(e) => {
        const d = e.target.value
        setDraft(d)
        // Only dates from today on count while typing: "2026-12-02" is often the first digit of the 24th.
        if (completeDate(d, min) && d >= min && d !== value) onChange(d)
      }}
      onBlur={() => {
        if (draft !== value) {
          if (completeDate(draft, min)) onChange(draft) // an earlier day is moved up to today
          else setDraft(value) // half-typed or cleared: put the last good date back
        }
      }}
    />
  )
}
