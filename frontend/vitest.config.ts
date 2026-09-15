/**
 * Vitest configuration.
 *
 * Kept separate from `vite.config.ts` so the build config and the test config do
 * not have to share a type surface. The alias is repeated here because Vitest
 * resolves modules independently of the build.
 */
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import path from 'node:path';

const projectRoot = import.meta.dirname;

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { '@': path.resolve(projectRoot, 'src') },
  },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    // Tailwind is processed by PostCSS; tests do not need real styles.
    css: false,
    coverage: {
      provider: 'v8',
      reporter: ['text', 'json-summary'],
      include: ['src/**/*.{ts,tsx}'],
      exclude: ['src/test/**', 'src/**/*.test.{ts,tsx}', 'src/main.tsx', 'src/lib/types.ts'],
    },
  },
});
