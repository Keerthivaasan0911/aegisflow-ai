import { fileURLToPath, URL } from 'node:url'

import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

/**
 * Where the dev server forwards API traffic.
 *
 * Deliberately 127.0.0.1 rather than localhost: on Windows, `localhost`
 * can resolve to the IPv6 address ::1 first, and a uvicorn bound only to
 * 127.0.0.1 is not listening there. Naming the IPv4 address removes that
 * failure mode entirely.
 */
const DEFAULT_BACKEND = 'http://127.0.0.1:8000'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = env.VITE_API_PROXY_TARGET || DEFAULT_BACKEND

  return {
    plugins: [react()],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    server: {
      // The backend's CORS list names http://localhost:5173 only, and
      // strictPort stops Vite silently moving to 5174 if the port is busy.
      port: 5173,
      strictPort: true,
      // Proxying makes API calls same-origin. Besides removing CORS from
      // the picture, it means a backend 500 reaches the dashboard intact
      // with its error body, instead of being blocked by the browser and
      // surfacing as an indistinguishable "could not reach the backend".
      proxy: {
        '/api': { target, changeOrigin: true },
        '/health': { target, changeOrigin: true },
      },
    },
  }
})
