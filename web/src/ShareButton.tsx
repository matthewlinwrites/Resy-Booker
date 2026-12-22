import { useState } from 'react'
import { share, shareUrl, type Shared } from './share'

/** "Share" → copies (or, on a phone, shares) a link that opens this restaurant in the app. */
export default function ShareButton({ what, title }: { what: Shared; title: string }) {
  const [done, setDone] = useState<string | null>(null)
  return (
    <button
      className="ghost"
      title="Copy a link to send. They sign in with their own account and see this restaurant."
      onClick={() =>
        share(shareUrl(what), title).then(
          (how) => {
            setDone(how === 'copied' ? 'Link copied' : 'Shared')
            setTimeout(() => setDone(null), 2500)
          },
          (e: Error) => {
            if (e.name !== 'AbortError') setDone("Couldn't copy")
          },
        )
      }
    >
      {done ?? 'Share'}
    </button>
  )
}
