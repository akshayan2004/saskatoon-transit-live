/// <reference types="vitest/config" />
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The app calls the API at /api (REST and the /api/ws/vehicles WebSocket). In dev, Vite
// forwards those to FastAPI on port 8000 (`uvicorn src.api.main:app --port 8000`).
const API = process.env.API_URL ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': { target: API, ws: true, rewrite: (path) => path.replace(/^\/api/, '') },
    },
  },
  test: { environment: 'node' },
})
