import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The OPORD multi-agent pipeline is served by LLM_SERVING on :8002
// (`python -m LLM_SERVING.multiagent_server`).  Without this proxy the UI's
// relative `/api/v1/...` calls hit the Vite dev server, 404, and the app
// silently falls back to client-side extraction - which is what used to happen.
// Point VITE_PIPELINE_TARGET at another host to drive a remote pipeline box.
const PIPELINE_TARGET = process.env.VITE_PIPELINE_TARGET || 'http://127.0.0.1:8002'

// The ASR service used by the dictation panel, when it is running.
const ASR_TARGET = process.env.VITE_ASR_TARGET || 'http://127.0.0.1:8000'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api/v1/opord': {
        target: PIPELINE_TARGET,
        changeOrigin: true,
        // A multi-agent run is tens of model calls; do not time it out at the
        // proxy before the pipeline has had a chance to answer.
        timeout: 30 * 60 * 1000,
        proxyTimeout: 30 * 60 * 1000,
      },
      '/api/v1/commands': {
        target: PIPELINE_TARGET,
        changeOrigin: true,
      },
    },
  },
  build: {
    chunkSizeWarningLimit: 2000,
  },
})
