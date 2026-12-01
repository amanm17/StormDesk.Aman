import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// base './' keeps the build working at a domain root or a sub-path.
export default defineConfig({
  base: './',
  plugins: [react()],
  build: {
    chunkSizeWarningLimit: 700,
    rollupOptions: {
      output: {
        manualChunks(id: string) {
          if (id.includes('node_modules/three/')) return 'three';
          if (id.includes('node_modules/echarts/') || id.includes('node_modules/zrender/')) return 'echarts';
        },
      },
    },
  },
});
