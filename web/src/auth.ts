/** The auth context and its hook, apart from AuthProvider so that file only exports a component
 * (React Fast Refresh needs that). Same shape as ~/travel-bot's. */
import { createContext, useContext } from 'react'
import type { User } from './api'

export interface AuthContextType {
  user: User | null
  isAuthLoading: boolean
  /** The server ended the session (not a sign-out): worth saying so. */
  expired: boolean
  login: (email: string, password: string) => Promise<void>
  register: (email: string, password: string, displayName: string) => Promise<void>
  logout: () => void
  refreshUser: () => Promise<void>
}

export const AuthContext = createContext<AuthContextType | null>(null)

export function useAuth(): AuthContextType {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used within AuthProvider')
  return ctx
}
