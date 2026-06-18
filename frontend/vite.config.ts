import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  build: {
    outDir: '../backend/static/workspace',
    emptyOutDir: true,
  },
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
      '/scan': 'http://127.0.0.1:8000',
      '/ws': { target: 'ws://127.0.0.1:8000', ws: true },
      '/screenshots': 'http://127.0.0.1:8000',
      '/report': 'http://127.0.0.1:8000',
      '/health': 'http://127.0.0.1:8000',
      '/source': 'http://127.0.0.1:8000',
    },
  },
});
