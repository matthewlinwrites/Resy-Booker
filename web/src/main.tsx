import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import 'maplibre-gl/dist/maplibre-gl.css'
import './index.css'
import App from './App.tsx'
import { AuthProvider } from './AuthProvider'
import { useAuth } from './auth'

/** Anyone can search. The key gives each account (and signed-out visitors) a fresh app. */
function Root() {
  const { user, isAuthLoading } = useAuth()
  if (isAuthLoading) return null
  return <App key={user?.id ?? 'visitor'} />
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <AuthProvider>
      <Root />
    </AuthProvider>
  </StrictMode>,
)
