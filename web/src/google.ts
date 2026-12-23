import { useCallback, useEffect, useState } from 'react'
import { api, type GoogleStatus } from './api'

const NOTICES: Record<string, string> = {
  connected: 'Google Calendar connected. New bookings go on it automatically.',
  cancelled: 'Google Calendar not connected: the sign-in was cancelled.',
  failed: "Google Calendar didn't connect. Try again, and tick the calendar permission.",
}

/**
 * The signed-in person's own Google Calendar connection.
 * After Google's sign-in the API sends the browser back with ?google=connected|cancelled|failed;
 * that becomes a one-time notice and is removed from the address bar.
 */
export function useGoogle(signedIn: boolean) {
  const [status, setStatus] = useState<GoogleStatus | null>(null)
  const [notice, setNotice] = useState<string | null>(() => {
    const flag = new URLSearchParams(window.location.search).get('google')
    return flag ? (NOTICES[flag] ?? null) : null
  })

  const refresh = useCallback(() => {
    api.googleStatus().then(setStatus).catch(() => setStatus(null))
  }, [])

  useEffect(() => {
    if (signedIn) refresh()
    const url = new URL(window.location.href)
    if (url.searchParams.has('google')) {
      url.searchParams.delete('google')
      window.history.replaceState(null, '', url)
    }
  }, [refresh, signedIn])

  const connect = async () => {
    try {
      window.location.href = (await api.googleAuthUrl()).auth_url
    } catch (e) {
      setNotice(`Couldn't start Google sign-in: ${(e as Error).message}`)
    }
  }

  const disconnect = async () => {
    try {
      setStatus(await api.googleDisconnect())
      setNotice('Google Calendar disconnected. Events already added stay on your calendar.')
    } catch (e) {
      setNotice(`Couldn't disconnect: ${(e as Error).message}`)
    }
  }

  const addOpening = (name: string, date: string, opensAt: string, url: string | null, venueId: string) =>
    api.addOpening({ key: `${venueId}:${date}`, name, date, opens_at: opensAt, resy_url: url })

  return {
    status,
    connected: !!status?.connected,
    notice,
    setNotice,
    connect,
    disconnect,
    addOpening,
  }
}

export type Google = ReturnType<typeof useGoogle>
