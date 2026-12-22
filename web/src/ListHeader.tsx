import { useState } from 'react'
import { api } from './api'
import { inviteLink, type Lists } from './lists'

const LOCAL = ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname)

/** Which list, who's on it, and inviting someone. */
export default function ListHeader({ lists, me }: { lists: Lists; me: number }) {
  const { active } = lists
  const [link, setLink] = useState<{ list: string; url: string } | null>(null)
  const [copied, setCopied] = useState(false)
  const [naming, setNaming] = useState(false)
  const [name, setName] = useState('')
  const [confirming, setConfirming] = useState<string | null>(null) // the list about to go
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const run = (work: () => Promise<unknown>) => {
    setBusy(true)
    setError(null)
    work()
      .catch((e: Error) => setError(e.message))
      .finally(() => setBusy(false))
  }

  const owner = active?.owner_id === me
  const others = active?.members.filter((m) => m.id !== me) ?? []
  const shownLink = active && link?.list === active.id ? link.url : null

  return (
    <div className="list-head">
      {lists.lists.length > 1 ? (
        <select aria-label="List" value={active?.id} onChange={(e) => lists.select(e.target.value)}>
          {lists.lists.map((l) => (
            <option key={l.id} value={l.id}>
              {l.name}
            </option>
          ))}
        </select>
      ) : (
        <h2>{active?.name ?? 'Your lists'}</h2>
      )}

      {active && (
        <>
          <p className="muted small">
            {others.length === 0 ? 'Only you so far' : `You and ${others.map((m) => m.name).join(', ')}`}
          </p>
          {owner &&
            others.map((m) => (
              <button
                key={m.id}
                className="link small"
                disabled={busy}
                onClick={() => run(async () => (await api.removeMember(active.id, m.id), await lists.load()))}
              >
                Remove {m.name}
              </button>
            ))}
          {shownLink ? (
            <div className="invite small">
              <input readOnly aria-label="Invite link" value={shownLink} onFocus={(e) => e.target.select()} />
              <button
                className="primary"
                onClick={() => run(async () => (await navigator.clipboard.writeText(shownLink), setCopied(true)))}
              >
                {copied ? 'Copied' : 'Copy'}
              </button>
              <p className="muted">
                Send this to one person. It works once, for 7 days. They'll see this list, not your bookings or calendar.
              </p>
              {LOCAL && <p className="status wait">This link only opens on this computer until the app is hosted online.</p>}
            </div>
          ) : (
            <button
              className="primary"
              disabled={busy}
              onClick={() =>
                run(async () => {
                  const { token } = await api.inviteToList(active.id)
                  setCopied(false)
                  setLink({ list: active.id, url: inviteLink(token) })
                })
              }
            >
              Invite someone
            </button>
          )}
        </>
      )}

      {naming ? (
        <form
          className="actions"
          onSubmit={(e) => {
            e.preventDefault()
            run(async () => {
              await lists.create(name)
              setNaming(false)
              setName('')
            })
          }}
        >
          <input
            autoFocus
            required
            maxLength={60}
            aria-label="List name"
            placeholder="e.g. Tahoe trip"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <button className="primary" disabled={busy}>
            Create
          </button>
          <button type="button" className="link" onClick={() => setNaming(false)}>
            Cancel
          </button>
        </form>
      ) : active && confirming === active.id ? (
        <div className="actions small">
          <span>{owner ? `Delete "${active.name}" for everyone?` : `Leave "${active.name}"? Your picks go too.`}</span>
          <button
            className="ghost"
            disabled={busy}
            onClick={() =>
              run(async () => {
                await (owner ? api.deleteList(active.id) : api.removeMember(active.id, me))
                setConfirming(null)
                await lists.load()
              })
            }
          >
            {owner ? 'Delete' : 'Leave'}
          </button>
          <button className="link" onClick={() => setConfirming(null)}>
            Cancel
          </button>
        </div>
      ) : (
        <div className="actions small">
          <button className="link" onClick={() => setNaming(true)}>
            New list
          </button>
          {active && (
            <button className="link" onClick={() => setConfirming(active.id)}>
              {owner ? 'Delete list' : 'Leave list'}
            </button>
          )}
        </div>
      )}
      {(error || lists.error) && <p className="error small">{error ?? lists.error}</p>}
    </div>
  )
}
