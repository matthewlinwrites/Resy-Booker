import { useState, type FormEvent } from 'react'
import { useAuth } from './auth'

/** Sign in, or create an account. Each person has their own bookings and Google Calendar. */
export default function AuthPage({ why, onClose }: { why: string; onClose: () => void }) {
  const { login, register } = useAuth()
  const [mode, setMode] = useState<'login' | 'register'>('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const creating = mode === 'register'

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      if (creating) await register(email, password, name)
      else await login(email, password)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Something went wrong')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="auth">
      <form className="auth-card" onSubmit={submit}>
        <h1>{creating ? 'Create your account' : 'Welcome back'}</h1>
        <p className="muted">
          {creating ? 'Your bookings and calendar stay yours.' : why}
        </p>
        {creating && (
          <label>
            <span>Name</span>
            <input value={name} onChange={(e) => setName(e.target.value)} autoComplete="given-name" />
          </label>
        )}
        <label>
          <span>Email</span>
          <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
        </label>
        <label>
          <span>Password</span>
          <input
            type="password"
            required
            minLength={creating ? 8 : undefined}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={creating ? 'new-password' : 'current-password'}
          />
          {creating && <small className="muted">At least 8 characters</small>}
        </label>
        {error && <p className="error">{error}</p>}
        <button className="primary" type="submit" disabled={loading}>
          {loading ? 'One moment…' : creating ? 'Create account' : 'Sign in'}
        </button>
        <p className="muted small">
          {creating ? 'Already have an account? ' : 'New here? '}
          <button
            type="button"
            className="link"
            onClick={() => {
              setMode(creating ? 'login' : 'register')
              setError('')
            }}
          >
            {creating ? 'Sign in' : 'Create an account'}
          </button>
        </p>
        {/* Last, so the first field gets the focus; CSS puts it top right. */}
        <button type="button" className="ghost close" onClick={onClose} aria-label="Close">
          ✕
        </button>
      </form>
    </div>
  )
}
