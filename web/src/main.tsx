import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import 'maplibre-gl/dist/maplibre-gl.css'
import './index.css'
import App from './App.tsx'
import AuthPage from './AuthPage'
import { AuthProvider } from './AuthProvider'
import { useAuth } from './auth'

/** Signed in: the app. Otherwise: sign in or create an account. */
function Root() {
  const { user, isAuthLoading } = useAuth()
  if (isAuthLoading) return null
  return user ? <App key={user.id} /> : <AuthPage />
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AuthProvider>
      <Root />
    </AuthProvider>
  </StrictMode>,
)
