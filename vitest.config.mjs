import { defineConfig } from 'vitest/config';

// The one vitest file in this repo is the test-changed selector test (scripts/test-changed.test.mjs). The template's own
// checks (validate_template.py, run_template_tests.mjs, ...) are plain scripts and stay plain scripts.
// A path that matches no test file makes `vitest run` exit 1, so a wrong name cannot pass silently.
export default defineConfig({
  test: {
    include: ['scripts/**/*.test.mjs'],
  },
});
