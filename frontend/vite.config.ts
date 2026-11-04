import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// En développement, /api est relayé vers l'API FastAPI (flowmon serve) : pas de CORS à gérer.
// Autre adresse d'API : FLOWMON_API=http://hote:port npm run dev
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': { target: process.env.FLOWMON_API ?? 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
  build: { chunkSizeWarningLimit: 2000 },
  test: { environment: 'node', include: ['src/**/*.test.ts'] },
})
