import { totalmem } from 'node:os';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

// One worker per core overloads a machine this small, and findBy/waitFor time out at random.
const SMALL_MACHINE_BYTES = 4 * 1024 ** 3;

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    environmentOptions: {
      jsdom: {
        url: 'http://localhost/',
      },
    },
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    globalSetup: ['./src/test/heavyRunLock.ts'],
    ...(totalmem() < SMALL_MACHINE_BYTES ? { maxWorkers: 2 } : {}),
    // The Tiptap-mounting cases in EventSubmit.test.tsx blow past the 5s
    // default under load — 13/13 pass at 30s, reproduced flaky-then-stable
    // across two separate runs at the default.
    testTimeout: 30000,
    // Passing tests log act() warnings and expected errors that bury a failure.
    silent: 'passed-only',
    env: {
      TZ: 'UTC',
    },
    coverage: {
      provider: 'v8',
      reporter: ['text', 'html'],
      include: ['src/**', 'scripts/**', 'functions/**'],
      exclude: [
        'src/_generated/**',
        'src/**/*.module.css',
        'src/main.tsx',
        'src/**/index.ts',
      ],
    },
  },
});
