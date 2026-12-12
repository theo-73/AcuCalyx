import { defineConfig } from 'vite';
import fs from 'node:fs';
import path from 'node:path';

function copyRuntimeAssetsPlugin() {
  return {
    name: 'copy-runtime-assets',
    closeBundle() {
      const rootDir = path.resolve('.');
      const distDir = path.resolve(rootDir, 'dist');
      for (const file of ['style.css', 'landing.css', 'layout-manager.js', 'clinical-cockpit.js', 'portal.js']) {
        const src = path.join(rootDir, file);
        const dest = path.join(distDir, file);
        if (fs.existsSync(src)) {
          fs.copyFileSync(src, dest);
        }
      }
      for (const dirName of ['fonts', 'assets']) {
        const dirSrc = path.join(rootDir, dirName);
        const dirDest = path.join(distDir, dirName);
        if (fs.existsSync(dirSrc)) {
          fs.cpSync(dirSrc, dirDest, { recursive: true });
        }
      }
    }
  };
}

export default defineConfig({
  root: '.',
  plugins: [copyRuntimeAssetsPlugin()],
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true
      }
    }
  },
  build: {
    outDir: 'dist',
    assetsDir: 'assets',
    chunkSizeWarningLimit: 800,
    rollupOptions: {
      output: {
        manualChunks: {
          three: [
            'three',
            'three/examples/jsm/controls/OrbitControls.js',
            'three/examples/jsm/loaders/GLTFLoader.js',
            'three/examples/jsm/renderers/CSS2DRenderer.js'
          ]
        }
      }
    }
  }
});
