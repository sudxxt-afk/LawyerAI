import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // In Docker the API lives in the `backend` service, not on the
    // frontend container's localhost — override with
    // VITE_API_PROXY_TARGET=http://backend:8000 (set in docker-compose).
    // Plain `npm run dev` on the host keeps the localhost default.
    proxy: {
      '/api': {
        target:
          process.env.VITE_API_PROXY_TARGET || 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
