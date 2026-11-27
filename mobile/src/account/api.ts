/**
 * The game server's HTTP side: signing in, scans and saved maps.
 * See docs/protocols.md, section 6. The game itself is on the WebSocket (net/client.ts).
 */
import { useStore } from '../store';
import type { MapInfo } from '../net/types';

export interface AuthConfig { mode: 'dev' | 'supabase'; supabase_url: string | null; supabase_anon_key: string | null; storage: 'local' | 'supabase' }
export interface Me { id: string; name: string; email: string | null }

export type ScanStatus = 'uploading' | 'queued' | 'processing' | 'playable' | 'complete' | 'failed';
export interface ScanInfo {
  id: string; name: string; map_id: string; status: ScanStatus;
  /** `video`: filmed in the app. `import`: a capture from a scanning app. */
  kind?: 'video' | 'import';
  /** What the pipeline is doing right now, in its own words, and how far through it is (0 to 1). */
  stage: string; fraction: number; error: string | null; created_at: number; updated_at: number;
}
export interface MapStats { area_m2?: number; path_m?: number; frames?: number; points?: number; scale_source?: string; scale_confidence?: number }
export interface MapSummary {
  id: string; name: string; status: 'playable' | 'complete'; stats: MapStats; has_splat: boolean;
  preview_url?: string | null; created_at: number; updated_at: number;
}
/** A saved map in full: the floor plan the game plays on, and links to its pictures. */
export interface MapDetail extends MapSummary { map: MapInfo & { stats?: MapStats; loc?: { scale?: number } }; links?: { preview?: string | null; splat?: string | null } }

/** One place to send one file of a scan. */
export type UploadLink =
  | { file: string; via: 'put'; url: string; headers: Record<string, string> }
  | { file: string; via: 'supabase'; bucket: string; path: string; token: string; url: string; headers: Record<string, string> };

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

/** `ws://host:8000/ws` is where the game is; `http://host:8000` is where this API is. */
export function httpBase(serverUrl = useStore.getState().serverUrl): string {
  return serverUrl.replace(/^ws/, 'http').replace(/\/ws\/?$/, '').replace(/\/$/, '');
}

async function call<T>(method: string, path: string, opts: { token?: string | null; body?: unknown } = {}): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${httpBase()}${path}`, {
      method,
      headers: { ...(opts.body !== undefined ? { 'content-type': 'application/json' } : {}), ...(opts.token ? { authorization: `Bearer ${opts.token}` } : {}) },
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
    });
  } catch {
    throw new ApiError('Could not reach the server. Check your connection and try again.', 0);
  }
  let data: unknown = null;
  try { data = await res.json(); } catch { /* an empty answer */ }
  if (!res.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    throw new ApiError(typeof detail === 'string' ? detail : `The server said no (${res.status}).`, res.status);
  }
  return data as T;
}

export const api = {
  authConfig: () => call<AuthConfig>('GET', '/auth/config'),
  devSignIn: (name: string) => call<{ token: string; user: { id: string; name: string } }>('POST', '/auth/dev', { body: { name } }),
  me: (token: string) => call<Me>('GET', '/me', { token }),
  rename: (token: string, name: string) => call<Me>('PATCH', '/me', { token, body: { name } }),

  myMaps: (token: string) => call<{ maps: MapSummary[]; scans: ScanInfo[] }>('GET', '/maps/mine', { token }),
  map: (token: string, id: string) => call<MapDetail>('GET', `/maps/${id}`, { token }),
  editMap: (token: string, id: string, body: { name?: string; scale?: number; start?: [number, number]; helicopter?: [number, number] }) =>
    call<MapDetail>('PATCH', `/maps/${id}`, { token, body }),
  deleteMap: (token: string, id: string) => call<{ deleted: string }>('DELETE', `/maps/${id}`, { token }),

  /** A scan is either the clips of a walk filmed in the app, or one capture exported from a scanning app. */
  newScan: (token: string, body: { name: string; phone_height_m?: number; device: Record<string, unknown> } & ({ clips: { duration_s: number }[] } | { capture: { bytes: number } })) =>
    call<{ scan: ScanInfo; uploads: UploadLink[] }>('POST', '/scans', { token, body }),
  scanDone: (token: string, id: string) => call<{ scan: ScanInfo }>('POST', `/scans/${id}/done`, { token }),
  scan: (token: string, id: string) => call<{ scan: ScanInfo }>('GET', `/scans/${id}`, { token }),
};
