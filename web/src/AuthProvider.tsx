import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { api, clearToken, getToken, onSessionExpired, setToken, type User } from './api'
import { AuthContext } from './auth'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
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

  // Any call the server turns away (token expired): back to the sign-in page.
  useEffect(() => onSessionExpired(() => setUser(null)), [])

  const login = useCallback(async (email: string, password: string) => {
    const res = await api.login(email, password)
    setToken(res.token)
    setUser(res.user)
  }, [])

  const register = useCallback(async (email: string, password: string, displayName: string) => {
    const res = await api.register(email, password, displayName)
    setToken(res.token)
    setUser(res.user)
  }, [])

  const logout = useCallback(() => {
    clearToken()
    setUser(null)
  }, [])

  const refreshUser = useCallback(async () => setUser(await api.me()), [])

  return (
    <AuthContext.Provider value={{ user, isAuthLoading, login, register, logout, refreshUser }}>
      {children}
    </AuthContext.Provider>
  )
}
