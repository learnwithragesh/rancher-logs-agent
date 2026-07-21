import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In dev, proxy /api to the Starlette backend so the front-end always talks to
// a same-origin "/api" path (works unchanged in production, where the backend
// serves the built app). The proxy keeps SSE streaming working (no buffering).
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
