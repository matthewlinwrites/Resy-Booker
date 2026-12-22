import { useState } from 'react'
import { api } from './api'
import type { Reviewer } from './reviewer'

/** "Missing a place?" Paste its Resy link and address; we never open the link, only read it. */
export default function AddVenue({ reviewer, onAdded }: { reviewer: Reviewer; onAdded: (id: string) => void }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [address, setAddress] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  if (!open)
    return (
      <button className="link small" onClick={() => setOpen(true)}>
        Missing a Resy restaurant? Add it
      </button>
    )

  return (
    <form
      className="add-venue"
      onSubmit={async (e) => {
        e.preventDefault()
        setBusy(true)
        setMsg(null)
        try {
          const r = await api.addVenue(reviewer.key, {
            name,
            resy_url: /^https?:\/\//.test(url.trim()) ? url.trim() : `https://${url.trim()}`,
            address,
            reviewer: reviewer.name || 'Table for Two user',
          })
          setMsg(r.created ? `Added in ${r.city}.` : `Already here (${r.city}); confirmed.`)
          setName('')
          setUrl('')
          setAddress('')
          onAdded(r.venue_id)
        } catch (err) {
          setMsg(err instanceof Error ? err.message : String(err))
        } finally {
          setBusy(false)
        }
      }}
    >
      <b className="small">Add a Resy restaurant</b>
      <input placeholder="Name, e.g. Hono" value={name} onChange={(e) => setName(e.target.value)} required />
      <input
        placeholder="Resy link, e.g. resy.com/cities/campbell-ca/venues/hono"
        value={url}
        onChange={(e) => setUrl(e.target.value)}
        required
      />
      <input
        placeholder="Street address, e.g. 33 S Central Ave, Campbell, CA"
        value={address}
        onChange={(e) => setAddress(e.target.value)}
        required
      />
      <div className="actions">
        <button className="primary" disabled={busy}>
          {busy ? 'Adding…' : 'Add'}
        </button>
        <button type="button" className="link" onClick={() => setOpen(false)}>
          Close
        </button>
      </div>
      {msg && <p className="small muted">{msg}</p>}
    </form>
  )
}
