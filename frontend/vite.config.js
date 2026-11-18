import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // Forward the API to Django (python manage.py runserver 8020), so the page and the API
    // are one site to the browser and no CORS setup is needed. PaperScout uses port 8020,
    // not Django's default 8000, so it can run next to RunBoard's backend.
    proxy: {
      '/api': {
        // API_TARGET lets the end-to-end tests point at their own backend later.
        target: process.env.API_TARGET ?? 'http://127.0.0.1:8020',
        // Keep the browser's Host (localhost:5173), so Django's CSRF origin check passes
        // on POST requests once the paste box arrives.
        changeOrigin: false,
      },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: './src/test/setup.js',
    include: ['src/**/*.test.{js,jsx}'],
  },
})
