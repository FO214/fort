/**
 * The other way to make a map: bring in a capture from a LiDAR scanning app.
 *
 * A LiDAR iPhone running a scanning app knows where the camera was, in real
 * metres, for every picture it took. Imported, that gives the map its true
 * size and level with nothing guessed. The capture has to be the kind with
 * the pictures and camera positions in it (Polycam calls it "raw data", 3D
 * Scanner App "all data"), exported as one zip. A finished 3D model on its
 * own is not enough: the map needs the pictures to recognise the place
 * during a match.
 *
 * The zip goes to storage as it is; the mapping pipeline unpacks it and
 * works out which app it came from (docs/protocols.md, section 2).
 */
import Constants from 'expo-constants';
import * as DocumentPicker from 'expo-document-picker';
import { Platform } from 'react-native';
import { api, type ScanInfo, type UploadLink } from '../account/api';

/** The server takes no bigger; and a phone would struggle to send it. */
export const MAX_CAPTURE_BYTES = 2 * 1024 * 1024 * 1024;

export interface PickedCapture {
  name: string;
  bytes: number;
  /** A browser hands over the file itself; a phone, where it is. */
  file?: Blob;
  uri?: string;
}

/** `482 MB`, `1.3 GB`: how big a file is, as a person would say it. */
export function sizeText(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
  if (bytes >= 1024 ** 2) return `${Math.round(bytes / 1024 ** 2)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/** What is wrong with a chosen file, in words, or null if it can be sent. */
export function captureProblem(c: { name: string; bytes: number }): string | null {
  if (!/\.zip$/i.test(c.name)) return 'That is not a zip. Export the capture from the scanning app as a zip (its raw or all-data export) and choose that.';
  if (c.bytes <= 0) return 'That file is empty.';
  if (c.bytes > MAX_CAPTURE_BYTES) return `That file is ${sizeText(c.bytes)}. The most that can be imported is ${sizeText(MAX_CAPTURE_BYTES)}.`;
  return null;
}

/** Let the player choose a zip. Null if they backed out. */
export async function pickCapture(): Promise<PickedCapture | null> {
  const res = await DocumentPicker.getDocumentAsync({ type: ['application/zip', 'application/x-zip-compressed', 'application/octet-stream'], copyToCacheDirectory: true, multiple: false });
  if (res.canceled || !res.assets?.length) return null;
  const a = res.assets[0];
  return { name: a.name, bytes: a.size ?? (a.file as Blob | undefined)?.size ?? 0, file: (a.file as Blob | undefined) ?? undefined, uri: a.uri };
}

/** PUT one large file, reporting how much has gone. */
function put(link: UploadLink, body: Blob, onSent: (bytes: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', link.url);
    for (const [k, v] of Object.entries(link.headers)) xhr.setRequestHeader(k, v);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) onSent(e.loaded); };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else reject(new Error(xhr.status === 413 ? 'The server says that file is too big.' : `The upload was refused (${xhr.status}).`));
    };
    xhr.onerror = () => reject(new Error('The upload did not get through. Check your connection and try again.'));
    xhr.ontimeout = xhr.onerror;
    xhr.send(body);
  });
}

/** Carried between tries, so a second try does not register the scan twice. */
export interface ImportState { scan?: ScanInfo; link?: UploadLink }

/**
 * Send a capture and start the map being built. After a failure, call again
 * with the same `state`: the upload starts over (it is one file) but the
 * scan is not made twice.
 */
export async function uploadCapture(token: string, name: string, picked: PickedCapture, state: ImportState, onProgress: (sent: number, total: number) => void): Promise<ScanInfo> {
  if (!state.scan || !state.link) {
    const made = await api.newScan(token, {
      name, device: { os: Platform.OS, os_version: String(Platform.Version ?? ''), model: Constants.deviceName ?? '', lidar: true, imported: picked.name },
      capture: { bytes: picked.bytes },
    });
    state.scan = made.scan; state.link = made.uploads.find((u) => u.file === 'capture.zip');
    if (!state.link) throw new Error('The server did not say where to send the capture.');
  }
  onProgress(0, picked.bytes);
  // A file on the phone is read as a blob, which stays on disk rather than in memory.
  const body = picked.file ?? await (await fetch(picked.uri!)).blob();
  await put(state.link, body, (sent) => onProgress(Math.min(sent, picked.bytes), picked.bytes));
  onProgress(picked.bytes, picked.bytes);
  return (await api.scanDone(token, state.scan.id)).scan;
}
