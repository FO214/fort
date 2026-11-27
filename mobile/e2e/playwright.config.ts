import { defineConfig } from '@playwright/test';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { ensureFakeCamera } from './fakeCamera';

// Which browser to drive, in order of preference:
//   CHROMIUM_PATH            an explicit binary
//   a sandbox's preinstalled Chromium
//   Google Chrome on this machine (no download needed)
//   Playwright's own Chromium (`npx playwright install chromium`)
const PREINSTALLED = ['/opt/pw-browsers/chromium', '/opt/pw-browsers/chromium-1194/chrome-linux/chrome'];
const MAC_CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const executablePath = process.env.CHROMIUM_PATH ?? PREINSTALLED.find((p) => fs.existsSync(p));
const channel = !executablePath && fs.existsSync(MAC_CHROME) ? 'chrome' : undefined;

// A drawn corridor stands in for the camera (see fakeCamera.ts).
const CAMERA = ensureFakeCamera(path.join(__dirname, 'output'));

// Their own ports, so a dev server on 8000/8081 is left alone and the tests
// always get a backend running the fast test pacing below.
// E2E_BACKEND_PORT / E2E_WEB_PORT move them, for two checkouts testing at once.
export const BACKEND = Number(process.env.E2E_BACKEND_PORT ?? 8010);
export const WEB = Number(process.env.E2E_WEB_PORT ?? 8082);
/** What the test server expects pipeline reports to be signed with. */
export const HOOK_SECRET = 'e2e-pipeline-hook-secret-not-used-anywhere-else';

// Camera positioning and the whole-system test need the mapping pipeline set up
// (../pipeline/README.md) and a test building prepared for the app:
//   cd ../pipeline && .venv/bin/python -m tools.app_fixture
// Those tests start their own game server and positioning service (stack.ts). When the pipeline
// is not set up they are skipped and nothing else changes.
export const PIPELINE_DIR = path.join(__dirname, '..', '..', 'pipeline');
export const PIPELINE_PYTHON = process.env.E2E_PIPELINE_PYTHON ?? path.join(PIPELINE_DIR, '.venv', 'bin', 'python');
export const POSITIONING_FIXTURE = process.env.E2E_POSITIONING_FIXTURE ?? path.join(__dirname, 'output', 'positioning');
export const BACKEND_PYTHON = process.env.E2E_PYTHON ?? (fs.existsSync(path.join(__dirname, '..', '..', 'backend', '.venv', 'bin', 'python')) ? path.join(__dirname, '..', '..', 'backend', '.venv', 'bin', 'python') : 'python3');
export const HAS_POSITIONING = fs.existsSync(PIPELINE_PYTHON) && fs.existsSync(path.join(POSITIONING_FIXTURE, 'fixture.json'));

// A whole mission in about a minute. Same rules, shorter waits and smaller
// waves (a full squad's first wave is 5 zombies here, 8 in the real game).
const TUNING = JSON.stringify({
  grace_s: 2, rest_s: 2, spawn_gap_s: 0.3, zombie_speed: 2, wave_base: 1.5, wave_growth: 0.6,
  hold_grace_s: 2, extract_s: 4, revive_s: 2, bleed_bites: 24,
});

export default defineConfig({
  testDir: '.',
  globalSetup: './globalSetup.ts',
  testMatch: /.*\.spec\.ts/,
  timeout: 120_000,
  expect: { timeout: 8_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list'], ['html', { open: 'never', outputFolder: 'report' }]],
  outputDir: 'output/artifacts',
  use: {
    baseURL: `http://localhost:${WEB}`,
    viewport: { width: 390, height: 844 },      // iPhone 14/15
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    permissions: ['camera', 'geolocation'],
    channel,
    launchOptions: {
      executablePath,
      args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream', `--use-file-for-fake-video-capture=${CAMERA}`],
    },
    trace: 'retain-on-failure',
  },
  // `npm run test:logic` runs only the browserless specs and needs no servers.
  webServer: process.env.LOGIC_ONLY ? undefined : [
    {
      // Use E2E_PYTHON if given, else the backend's virtualenv when there is one.
      command: `cd ../../backend && PY=\${E2E_PYTHON:-$([ -x .venv/bin/python ] && echo .venv/bin/python || echo python3)} && exec $PY -m uvicorn app.main:app --host 127.0.0.1 --port ${BACKEND} --log-level warning`,
      url: `http://127.0.0.1:${BACKEND}/health`,
      // Accounts and saved maps: this server signs people in by name, keeps files in a scratch folder,
      // and takes pipeline reports signed with HOOK_SECRET (a test plays the pipeline's part).
      env: {
        LOONIE_TUNING: TUNING, AUTH_MODE: 'dev', STORAGE: 'local', STORAGE_ROOT: path.join(__dirname, 'output', 'storage'),
        PUBLIC_URL: `http://127.0.0.1:${BACKEND}`, PIPELINE: 'none', PIPELINE_HOOK_SECRET: HOOK_SECRET,
      },
      reuseExistingServer: false,
      timeout: 30_000,
    },
    {
      command: `npx serve -s ../dist -l ${WEB} --no-clipboard`,
      url: `http://localhost:${WEB}`,
      reuseExistingServer: false,
      timeout: 30_000,
    },
  ],
});
