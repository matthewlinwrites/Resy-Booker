import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The API runs on :8000 (make api). Proxying keeps the browser on one origin, so no CORS setup.
const api = process.env.API_URL ?? 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/v1': api, '/readyz': api },
  },
  preview: { proxy: { '/v1': api, '/readyz': api } },
})
