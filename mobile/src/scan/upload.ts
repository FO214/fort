/**
 * Sending a finished scan: tell the server about it, put each clip and its
 * motion log where the server says, then say they are all up.
 *
 * Every file goes straight to storage with a plain PUT to a short-lived
 * link. One file failing is retried; if it still fails the scan is kept on
 * the phone so the player can try again without filming the building twice.
 */
import Constants from 'expo-constants';
import { Platform } from 'react-native';
import { api, type ScanInfo, type UploadLink } from '../account/api';
import type { Clip } from './recorder';

const TRIES = 3;

export interface UploadProgress { done: number; total: number }

async function bodyOf(clip: Clip): Promise<Blob> {
  if (clip.blob) return clip.blob;
  // A file on the phone: read as a blob, which stays on disk rather than in memory.
  return (await fetch(clip.uri!)).blob();
}

async function put(link: UploadLink, body: Blob | string): Promise<void> {
  let last: unknown = null;
  for (let i = 0; i < TRIES; i++) {
    try {
      const res = await fetch(link.url, { method: 'PUT', headers: link.headers, body });
      if (res.ok) return;
      last = new Error(`The upload was refused (${res.status}).`);
      if (res.status === 403 || res.status === 413) break;          // an expired link or a file too big will not improve
    } catch (e) {
      last = e;
    }
    await new Promise((r) => setTimeout(r, 600 * (i + 1)));
  }
  throw last instanceof Error && !/network|fetch/i.test(last.message) ? last : new Error('The upload did not get through. Check your connection and try again.');
}

/**
 * Upload a scan. Call again with the same `state` after a failure to carry
 * on from the file that failed rather than start over.
 */
export interface UploadState { scan?: ScanInfo; links?: UploadLink[]; sent: number }

export async function uploadScan(token: string, meta: { name: string; phoneHeightM: number }, clips: Clip[], state: UploadState,
  onProgress: (p: UploadProgress) => void): Promise<ScanInfo> {
  if (!state.scan || !state.links) {
    const made = await api.newScan(token, {
      name: meta.name, phone_height_m: meta.phoneHeightM,
      device: { os: Platform.OS, os_version: String(Platform.Version ?? ''), model: Constants.deviceName ?? '', lidar: false },
      clips: clips.map((c) => ({ duration_s: Math.round(c.durationS * 10) / 10 })),
    });
    state.scan = made.scan; state.links = made.uploads; state.sent = 0;
  }
  const links = state.links;
  onProgress({ done: state.sent, total: links.length });
  for (let i = state.sent; i < links.length; i++) {
    const link = links[i];
    const clip = clips[Number(/clip-(\d+)\./.exec(link.file)?.[1] ?? -1)];
    if (!clip) throw new Error(`The server asked for ${link.file}, which was not recorded.`);
    await put(link, link.file.endsWith('.json') ? JSON.stringify(clip.log) : await bodyOf(clip));
    state.sent = i + 1;
    onProgress({ done: state.sent, total: links.length });
  }
  return (await api.scanDone(token, state.scan.id)).scan;
}
