import { useEffect, useId, useState } from 'react'
import { api, type PlaceName } from './api'
import { matchPlaces } from './places'

interface Props {
  places: PlaceName[]
  value: PlaceName | null
  onPick: (p: PlaceName | null) => void
}

/** Type a restaurant's name, pick it from the suggestions. Searches every place we list. */
export default function PlacePicker({ places, value, onPick }: Props) {
  const id = useId()
  const [text, setText] = useState(value?.name ?? '')
  const [open, setOpen] = useState(false)
  const [at, setAt] = useState(0)
  const [similar, setSimilar] = useState<{ q: string; items: PlaceName[] } | null>(null)

  const typed = text.trim()
  const exact = value ? [] : matchPlaces(places, typed)
  const misspelt = !value && typed.length >= 3 && places.length > 0 && exact.length === 0
  useEffect(() => {
    if (!misspelt) return
    // Nothing contains it: ask the server for names that look alike ("addachi").
    const timer = setTimeout(() => {
      api
        .venues({ q: typed, provider: 'resy' })
        .then((page) => setSimilar({ q: typed, items: page.items.slice(0, 3).map(({ id, name, city }) => ({ id, name, city })) }))
        .catch(() => {})
    }, 250)
    return () => clearTimeout(timer)
  }, [misspelt, typed])

  const guesses = misspelt && similar?.q === typed ? similar.items : null
  const options = guesses ?? exact
  const show = open && !value && typed.length > 0
  const pick = (p: PlaceName) => {
    onPick(p)
    setText(p.name)
    setOpen(false)
  }

  return (
    <div className="picker">
      <label htmlFor={id}>
        <span>Restaurant</span>
      </label>
      <input
        id={id}
        role="combobox"
        aria-expanded={show && options.length > 0}
        aria-controls={`${id}-list`}
        aria-autocomplete="list"
        aria-activedescendant={show && options[at] ? `${id}-${at}` : undefined}
        autoComplete="off"
        placeholder="Type a name, e.g. Hono"
        value={text}
        required
        onFocus={(e) => {
          e.target.select()
          setOpen(true)
        }}
        onBlur={() => setOpen(false)}
        onChange={(e) => {
          setText(e.target.value)
          setAt(0)
          setOpen(true)
          if (value) onPick(null)
        }}
        onKeyDown={(e) => {
          if (e.key === 'Escape') setOpen(false)
          if (!show || options.length === 0) return
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault()
            setAt((at + (e.key === 'ArrowDown' ? 1 : options.length - 1)) % options.length)
          } else if (e.key === 'Enter') {
            e.preventDefault()
            pick(options[at])
          }
        }}
      />
      {show && (
        <div className="picker-list">
          {guesses && guesses.length > 0 && <p className="muted small">Did you mean</p>}
          <ul role="listbox" id={`${id}-list`} aria-label="Restaurants">
            {options.map((p, i) => (
              <li
                key={p.id}
                id={`${id}-${i}`}
                role="option"
                aria-selected={i === at}
                onMouseEnter={() => setAt(i)}
                onMouseDown={(e) => {
                  e.preventDefault() // keep focus, so blur doesn't close the list first
                  pick(p)
                }}
              >
                {p.name} <span className="muted small">{p.city}</span>
              </li>
            ))}
          </ul>
          {options.length === 0 && (
            <p className="muted small">{misspelt && !guesses ? 'Looking…' : "Not on our list. It may not be on Resy, or we're missing it."}</p>
          )}
        </div>
      )}
    </div>
  )
}
