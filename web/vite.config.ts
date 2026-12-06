import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { fileURLToPath } from 'node:url';

// Где запущен бэкенд (Nginx из docker-compose или Go API напрямую). В mock-режиме запросы /api/v1 перехватывает MSW до сети.
const backend = process.env.VITE_PROXY_TARGET ?? 'http://localhost:8080';

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  server: { warmup: { clientFiles: ['./src/main.tsx', './src/pages/landing/LandingPage.tsx', './src/scenes/orbit/OrbitScene.tsx', './src/pages/workspace/WorkspacePage.tsx'] }, proxy: { '/api': { target: backend, changeOrigin: true }, '/layers': { target: backend, changeOrigin: true } } },
  preview: { proxy: { '/api': { target: backend, changeOrigin: true }, '/layers': { target: backend, changeOrigin: true } } },
  // Тяжёлые библиотеки подгружаются лениво; без предсборки dev-сервер находит их по ходу и перезагружает страницу.
  optimizeDeps: { include: ['three', '@react-three/fiber', 'maplibre-gl', 'echarts/core', 'echarts/charts', 'echarts/components', 'echarts/features', 'echarts/renderers', 'gsap', 'gsap/ScrollTrigger', '@gsap/react', 'motion', 'lenis', 'three/examples/jsm/loaders/GLTFLoader.js', 'three/examples/jsm/controls/OrbitControls.js', 'three/examples/jsm/libs/meshopt_decoder.module.js'] },
  build: { chunkSizeWarningLimit: 900 },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
  },
});
