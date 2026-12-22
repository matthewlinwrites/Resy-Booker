import { useEffect, useState } from 'react'
import { api } from './api'
import { clearJoinToken, joinToken, type Lists } from './lists'

/** Opened from an invite link: say whose list it is, and join only when they agree to. */
export default function JoinInvite({ lists, onJoined }: { lists: Lists; onJoined: () => void }) {
  const [token, setToken] = useState(joinToken)
  const [invite, setInvite] = useState<{ list_name: string; invited_by: string } | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (token) api.previewInvite(token).then(setInvite, (e: Error) => setError(e.message))
  }, [token])

  if (!token || (!invite && !error)) return null
  const close = () => {
    clearJoinToken()
    setToken(null)
  }
  return (
    <p className="notice small" role="status">
      {error ?? `Join ${invite!.invited_by}'s list "${invite!.list_name}"? You'll see each other's picks.`}{' '}
      {!error && (
        <button
          className="primary"
          disabled={busy}
          onClick={() => {
            setBusy(true)
            lists
              .join(token)
              .then(() => {
                close()
                onJoined()
              })
              .catch((e: Error) => setError(e.message))
              .finally(() => setBusy(false))
          }}
        >
          Join list
        </button>
      )}{' '}
      <button className="link" onClick={close}>
        {error ? 'Dismiss' : 'Not now'}
      </button>
    </p>
  )
}
