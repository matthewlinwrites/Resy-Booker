import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { api, clearToken, getToken, onSessionExpired, setToken, type User } from './api'
import { AuthContext } from './auth'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [expired, setExpired] = useState(false)
  // Only a stored token needs checking; without one there's nothing to load.
  const [isAuthLoading, setIsAuthLoading] = useState(() => getToken() !== null)

  useEffect(() => {
    if (!getToken()) return
    api
      .me()
      .then(setUser)
      .catch(() => clearToken())
      .finally(() => setIsAuthLoading(false))
  }, [])

  // Any call the server turns away (token expired): signed out, and asked to sign in again.
  useEffect(
    () =>
      onSessionExpired(() => {
        setExpired(true)
        setUser(null)
      }),
    [],
  )

  const login = useCallback(async (email: string, password: string) => {
    const res = await api.login(email, password)
    setToken(res.token)
    setExpired(false)
    setUser(res.user)
  }, [])

  const register = useCallback(async (email: string, password: string, displayName: string) => {
    const res = await api.register(email, password, displayName)
    setToken(res.token)
    setExpired(false)
    setUser(res.user)
  }, [])

  const logout = useCallback(() => {
    clearToken()
    setExpired(false)
    setUser(null)
  }, [])

  const refreshUser = useCallback(async () => setUser(await api.me()), [])

  return (
    <AuthContext.Provider value={{ user, isAuthLoading, expired, login, register, logout, refreshUser }}>
      {children}
    </AuthContext.Provider>
  )
}
