import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';
import { viteSingleFile } from 'vite-plugin-singlefile';
import { fileURLToPath } from 'node:url';

/** Автономная сборка: один HTML-файл, открывается двойным кликом (file://), без сервера и service worker. */
export default defineConfig({
  plugins: [react(), tailwindcss(), viteSingleFile()],
  base: './',
  publicDir: false,
  define: { 'import.meta.env.VITE_STANDALONE': '"1"' },
  resolve: { alias: { '@': fileURLToPath(new URL('./src', import.meta.url)) } },
  build: { outDir: 'dist-standalone', assetsInlineLimit: 100_000_000, chunkSizeWarningLimit: 100_000, cssCodeSplit: false },
});
