/**
 * Vite build configuration.
 *
 * The dev server port and the API base URL both come from the environment
 * (`FRONTEND_PORT`, `VITE_API_BASE_URL` in the repository `.env`), so no host or
 * port is written into the source. `envDir` points at the repository root so the
 * frontend and backend read one shared `.env` file.
 *
 * Test configuration lives in `vitest.config.ts` to keep the two type surfaces
 * separate.
 */
import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import path from 'node:path';

// `import.meta.dirname` avoids `__dirname`, which does not exist in an ES module.
const projectRoot = import.meta.dirname;
const repoRoot = path.resolve(projectRoot, '..');

// Third-party code split out of the main bundle so the assessment page - the one
// users actually land on - is not delayed by charting code it does not need.
const VENDOR_CHUNKS: Record<string, string[]> = {
  'vendor-react': ['react', 'react-dom', 'react-router'],
  'vendor-charts': ['recharts', 'd3-', 'victory-'],
  'vendor-query': ['@tanstack'],
};

export default defineConfig(({ mode }) => {
  // Load the repo-root .env so VITE_* and FRONTEND_PORT are both visible here.
  const env = loadEnv(mode, repoRoot, '');
  const port = Number(env.FRONTEND_PORT ?? 5180);

  return {
    plugins: [react()],
    envDir: repoRoot,
    resolve: {
      alias: { '@': path.resolve(projectRoot, 'src') },
    },
    server: { port, strictPort: true, host: true },
    preview: { port, strictPort: true },
    build: {
      outDir: 'dist',
      sourcemap: mode !== 'production',
      rollupOptions: {
        output: {
          // Vite 8 requires a function here rather than an object map.
          manualChunks(id: string) {
            if (!id.includes('node_modules')) return undefined;
            for (const [chunk, packages] of Object.entries(VENDOR_CHUNKS)) {
              if (packages.some((name) => id.includes(name))) return chunk;
            }
            return 'vendor';
          },
        },
      },
    },
  };
});
