import { useState } from 'react'
import { api, type Submission } from './api'

interface Props {
  items: Submission[]
  /** After a decision: refetch the queue, and the restaurants if one was added. */
  onDecided: () => void
}

/** Admin only: suggested restaurants, waiting to be added or turned down. */
export default function Approvals({ items, onDecided }: Props) {
  const [msg, setMsg] = useState<string | null>(null)

  return (
    <>
      <h2>Restaurants to approve</h2>
      <p className="muted small">
        Open the Resy page and check that the name and address match. Approved restaurants show up in search for
        everyone.
      </p>
      {msg && (
        <p className="notice small" role="status">
          {msg}
        </p>
      )}
      {items.length === 0 && <p className="muted">Nothing waiting for approval.</p>}
      <ul className="results">
        {items.map((s) => (
          <Item
            key={s.id}
            s={s}
            onDone={(m) => {
              setMsg(m)
              onDecided()
            }}
          />
        ))}
      </ul>
    </>
  )
}

function Item({ s, onDone }: { s: Submission; onDone: (msg: string) => void }) {
  const [rejecting, setRejecting] = useState(false)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const run = (decide: () => Promise<string>) => {
    setBusy(true)
    setError(null)
    decide()
      .then(onDone)
      .catch((e: Error) => setError(e.message))
      .finally(() => setBusy(false))
  }
  const approve = () =>
    run(async () => {
      const r = await api.approveSubmission(s.id)
      return r.geocoded
        ? `${r.name} added in ${r.city}.`
        : `${r.name} added, but its address wasn't found, so distance searches won't show it.`
    })
  const reject = () =>
    run(async () => {
      await api.rejectSubmission(s.id, note)
      return `${s.name} not added.`
    })

  return (
    <li className="card">
      <div className="card-head">
        <span className="name">{s.name}</span>
        <span className="muted small">{s.address}</span>
        <span className="muted small">
          Suggested by {s.submitted_by} on {new Date(s.created_at).toLocaleDateString()}
        </span>
      </div>
      <a className="small" href={s.resy_url} target="_blank" rel="noreferrer">
        {s.resy_url.replace(/^https?:\/\//, '')} ↗
      </a>
      {rejecting ? (
        <form
          className="actions"
          onSubmit={(e) => {
            e.preventDefault()
            reject()
          }}
        >
          <input
            aria-label="Reason"
            placeholder="Reason (optional, they'll see it)"
            value={note}
            maxLength={300}
            onChange={(e) => setNote(e.target.value)}
          />
          <button className="primary" disabled={busy}>
            Reject
          </button>
          <button type="button" className="link" onClick={() => setRejecting(false)}>
            Cancel
          </button>
        </form>
      ) : (
        <div className="actions">
          <button className="primary" disabled={busy} onClick={approve}>
            {busy ? 'Adding…' : 'Approve'}
          </button>
          <button className="ghost" disabled={busy} onClick={() => setRejecting(true)}>
            Reject
          </button>
        </div>
      )}
      {error && <p className="error small">{error}</p>}
    </li>
  )
}
