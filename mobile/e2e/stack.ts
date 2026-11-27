/**
 * A game server and a positioning service of a test's own.
 *
 * Most tests share one fast-paced game server (playwright.config.ts). The
 * positioning and whole-system tests need things that one does not have: the
 * real positioning service beside it, a mission slow enough to walk a
 * building in, and (for the system test) the real mapping pipeline started
 * by the server. So they start their own pair here, on their own ports,
 * with their own storage folder.
 */
import { spawn, type ChildProcess } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { BACKEND_PYTHON, HOOK_SECRET, PIPELINE_DIR, PIPELINE_PYTHON } from './playwright.config';

export const LOC_SECRET = 'e2e-positioning-secret-not-used-anywhere-else';
const BACKEND_DIR = path.join(__dirname, '..', '..', 'backend');

export interface Stack {
  /** The game server over HTTP, and its WebSocket. */
  api: string; ws: string;
  /** The positioning service. */
  loc: string;
  /** The game server's storage folder: uploaded scans and built maps. */
  storage: string;
  /** Where a locally run pipeline keeps its work, one folder per scan. */
  work: string;
  /** Everything the two processes have printed, for a failing test to show. */
  log: () => string;
  stop: () => Promise<void>;
}

export interface StackOptions {
  backendPort: number;
  locPort: number;
  /** A folder for this stack's files; emptied first. */
  dir: string;
  /** Pacing and balance overrides for the game server (LOONIE_TUNING). */
  tuning?: Record<string, number>;
  /** `local`: the server runs the real mapping pipeline on this machine when a scan is uploaded. */
  pipeline?: 'none' | 'local';
}

async function up(url: string, what: string, child: ChildProcess, log: () => string, timeoutMs = 60_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (child.exitCode != null) throw new Error(`${what} stopped at once:\n${log()}`);
    try { if ((await fetch(url)).ok) return; } catch { /* not up yet */ }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`${what} did not come up at ${url}:\n${log()}`);
}

export async function startStack(o: StackOptions): Promise<Stack> {
  fs.rmSync(o.dir, { recursive: true, force: true });
  const storage = path.join(o.dir, 'storage'), work = path.join(o.dir, 'work'), maps = path.join(o.dir, 'loc-maps');
  for (const d of [storage, work, maps]) fs.mkdirSync(d, { recursive: true });
  const api = `http://127.0.0.1:${o.backendPort}`, loc = `http://127.0.0.1:${o.locPort}`;
  let out = '';
  const keep = (name: string, child: ChildProcess) => {
    for (const s of [child.stdout, child.stderr]) s?.on('data', (b: Buffer) => { out = (out + b.toString().split('\n').map((l) => (l ? `[${name}] ${l}` : l)).join('\n')).slice(-60_000); });
  };

  const server = spawn(BACKEND_PYTHON, ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', String(o.backendPort), '--log-level', 'warning'], {
    cwd: BACKEND_DIR,
    env: {
      ...process.env,
      LOONIE_TUNING: JSON.stringify(o.tuning ?? {}), AUTH_MODE: 'dev', STORAGE: 'local', STORAGE_ROOT: storage, PUBLIC_URL: api,
      PIPELINE: o.pipeline ?? 'none', PIPELINE_HOOK_SECRET: HOOK_SECRET, PIPELINE_SERVER_URL: api, PIPELINE_WORK_DIR: work,
      LOCAL_PIPELINE_CMD: `${PIPELINE_PYTHON} ${path.join(PIPELINE_DIR, 'worker.py')}`,
      LOC_URL: loc, LOC_TOKEN_SECRET: LOC_SECRET,
    },
  });
  keep('server', server);
  const service = spawn(PIPELINE_PYTHON, ['-m', 'fortmap.serve', '--maps', maps, '--storage-root', storage, '--host', '127.0.0.1', '--port', String(o.locPort)], {
    cwd: PIPELINE_DIR, env: { ...process.env, LOC_TOKEN_SECRET: LOC_SECRET },
  });
  keep('positioning', service);

  const stop = async () => {
    for (const c of [server, service]) if (c.exitCode == null) c.kill('SIGTERM');
    await new Promise((r) => setTimeout(r, 300));
    for (const c of [server, service]) if (c.exitCode == null) c.kill('SIGKILL');
  };
  try {
    await up(`${api}/health`, 'the game server', server, () => out);
    await up(`${loc}/health`, 'the positioning service', service, () => out);
  } catch (e) { await stop(); throw e; }
  return { api, ws: `ws://127.0.0.1:${o.backendPort}/ws`, loc, storage, work, log: () => out, stop };
}
