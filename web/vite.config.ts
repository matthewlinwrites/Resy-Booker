import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The API runs on :8000 (make api). Proxying keeps the browser on one origin, so no CORS setup.
const api = process.env.API_URL ?? 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    // Fixed: the API sends the browser back here after Google sign-in (web_url in api/app/settings.py).
    port: 5174,
    strictPort: true,
    proxy: { '/v1': api, '/readyz': api },
  },
  preview: { proxy: { '/v1': api, '/readyz': api } },
})
