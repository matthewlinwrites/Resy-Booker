import { useEffect, useState } from 'react'
import { api, type Submission } from './api'

const STATUS: Record<Submission['status'], string> = {
  open: 'waiting for approval',
  approved: 'approved',
  rejected: 'not added',
}

/**
 * "Missing a place?" Paste its Resy link and address; we never open the link, only read it.
 * It goes to an admin, and shows up in search once they approve it.
 */
export default function AddVenue({ onSuggested, askSignIn }: { onSuggested: () => void; askSignIn?: (why: string) => void }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [url, setUrl] = useState('')
  const [address, setAddress] = useState('')
  const [msg, setMsg] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [mine, setMine] = useState<Submission[]>([])

  useEffect(() => {
    if (open) api.mySubmissions().then(setMine).catch(() => {})
  }, [open])

  if (!open)
    return (
      <button className="link small" onClick={() => (askSignIn ? askSignIn('Sign in to suggest a restaurant.') : setOpen(true))}>
        Missing a Resy restaurant? Suggest it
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
          const s = await api.suggestVenue({
            name,
            resy_url: url.trim(),
            address,
          })
          setMsg(`${s.name} sent for approval. It shows up in search once an admin approves it.`)
          setMine((xs) => [s, ...xs])
          setName('')
          setUrl('')
          setAddress('')
          onSuggested()
        } catch (err) {
          setMsg(err instanceof Error ? err.message : String(err))
        } finally {
          setBusy(false)
        }
      }}
    >
      <b className="small">Suggest a Resy restaurant</b>
      <input placeholder="Name, e.g. Hono" value={name} onChange={(e) => setName(e.target.value)} required />
      <input
        type="url"
        placeholder="Resy link, e.g. https://resy.com/cities/campbell-ca/venues/hono"
        pattern="\s*https://resy\.com/.+"
        title="Must start with https://resy.com/"
        value={url}
        onChange={(e) => setUrl(e.target.value)}
        required
      />
      <input
        placeholder="Street address, e.g. 33 S Central Ave, Campbell, CA"
        value={address}
        onChange={(e) => setAddress(e.target.value)}
        minLength={5}
        required
      />
      <div className="actions">
        <button className="primary" disabled={busy}>
          {busy ? 'Sending…' : 'Send for approval'}
        </button>
        <button type="button" className="link" onClick={() => setOpen(false)}>
          Close
        </button>
      </div>
      {msg && (
        <p className="small muted" role="status">
          {msg}
        </p>
      )}
      {mine.length > 0 && (
        <ul className="suggested small">
          {mine.map((s) => (
            <li key={s.id}>
              {s.name} <span className="muted">· {STATUS[s.status]}{s.note && `: ${s.note}`}</span>
            </li>
          ))}
        </ul>
      )}
    </form>
  )
}
