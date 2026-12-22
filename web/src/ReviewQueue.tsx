import { useCallback, useEffect, useState } from 'react'
import { api, type Discrepancy } from './api'
import { FIELD_LABEL } from './format'
import type { Reviewer } from './reviewer'

const KINDS = ['', 'conflict', 'invalid', 'stale', 'unverifiable', 'noncanonical_url', 'possible_duplicate']

interface Props {
  reviewer: Reviewer
  onOpenVenue: (id: string) => void
  onChanged: () => void
}

export default function ReviewQueue({ reviewer, onOpenVenue, onChanged }: Props) {
  const [kind, setKind] = useState('')
  const [items, setItems] = useState<Discrepancy[]>([])
  const [total, setTotal] = useState(0)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      const page = await api.discrepancies({ kind: kind || undefined })
      setItems(page.items)
      setTotal(page.total)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [kind])

  useEffect(() => {
    load()
  }, [load])

  async function resolve(d: Discrepancy, action: 'dismiss' | 'acknowledge') {
    if (!reviewer.name) {
      setError('Set your reviewer name (top right) first.')
      return
    }
    try {
      await api.resolve(reviewer.key, d.id, action, reviewer.name)
      await load()
      onChanged()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  return (
    <div className="queue">
      <div className="queue-head">
        <h2>Review queue</h2>
        <label>
          Kind
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {k ? k.replace('_', ' ') : 'All'}
              </option>
            ))}
          </select>
        </label>
        <span className="muted">{total} open</span>
      </div>
      <p className="muted small">
        Issues the reconciler found. Fixing the data (a manual check on the venue) closes them
        automatically; dismiss only when the finding itself is wrong.
      </p>
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr>
            <th>Kind</th>
            <th>Venue</th>
            <th>Field</th>
            <th>Detail</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {items.map((d) => (
            <tr key={d.id}>
              <td>
                <span className={`kind kind-${d.kind}`}>{d.kind.replace('_', ' ')}</span>
              </td>
              <td>
                <button className="link" onClick={() => onOpenVenue(d.venue_id)}>
                  {d.venue_name}
                </button>
                <div className="muted small">{d.city}</div>
              </td>
              <td>{FIELD_LABEL[d.field] ?? d.field}</td>
              <td className="detail-cell">{d.detail}</td>
              <td className="actions">
                <button className="ghost" onClick={() => resolve(d, 'acknowledge')}>
                  Acknowledge
                </button>
                <button className="ghost" onClick={() => resolve(d, 'dismiss')}>
                  Dismiss
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
