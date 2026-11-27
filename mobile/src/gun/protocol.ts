/**
 * The gun's Bluetooth packets. See docs/protocols.md, section 1.
 *
 * Pure logic, no Bluetooth in here: the transports hand raw bytes in and this
 * turns them into "trigger down", "trigger up" and "reload".
 */

export const GUN_SERVICE = '7e1a0001-5c0f-4b6e-9a3d-f0271b1c0de0';
export const GUN_EVENTS = '7e1a0002-5c0f-4b6e-9a3d-f0271b1c0de0';
export const GUN_COMMAND = '7e1a0003-5c0f-4b6e-9a3d-f0271b1c0de0';
export const GUN_NAME_PREFIX = 'FortIRL-';

export const BIT_TRIGGER = 1;
export const BIT_MAGAZINE = 2;
const PROTOCOL_VERSION = 1;
const PACKET_BYTES = 8;

export interface GunPacket {
  /** bit 0: trigger pulled. bit 1: magazine up. */
  state: number;
  /** Which bits changed to cause this packet; 0 for a plain state report. */
  changed: number;
  seq: number;
  /** Milliseconds since the gun booted, at the moment of the change. */
  ms: number;
}

export type GunEvent = { k: 'trigger'; down: boolean } | { k: 'reload' };

/** Null for anything that is not a packet this app understands. */
export function parsePacket(bytes: Uint8Array): GunPacket | null {
  if (bytes.length < PACKET_BYTES || bytes[0] !== PROTOCOL_VERSION) return null;
  const ms = (bytes[4] | (bytes[5] << 8) | (bytes[6] << 16) | (bytes[7] << 24)) >>> 0;
  return { state: bytes[1] & 3, changed: bytes[2] & 3, seq: bytes[3], ms };
}

/** For tests and the simulated gun: the bytes a gun would send. */
export function encodePacket(p: GunPacket): Uint8Array {
  return new Uint8Array([PROTOCOL_VERSION, p.state & 3, p.changed & 3, p.seq & 255,
    p.ms & 255, (p.ms >>> 8) & 255, (p.ms >>> 16) & 255, (p.ms >>> 24) & 255]);
}

/**
 * Follows one gun's packets and says what happened.
 *
 * The state byte is the truth. Normally each packet differs from the last by
 * the bits in `changed`, but packets can be missed, so events come from the
 * difference between this state and the last one seen. Only the very first
 * packet has no "last": there, `changed` is believed.
 */
export class GunDecoder {
  private state: number | null = null;
  private seq: number | null = null;
  /** Packets that never arrived, counted from gaps in the sequence. */
  missed = 0;

  feed(bytes: Uint8Array): GunEvent[] {
    const p = parsePacket(bytes);
    if (!p) return [];
    if (this.seq !== null) {
      if (p.seq === this.seq) return [];                     // the same packet twice (a read after a notify)
      this.missed += ((p.seq - this.seq + 256) % 256) - 1;
    }
    const flipped = this.state === null ? p.changed : p.state ^ this.state;
    this.state = p.state;
    this.seq = p.seq;
    const out: GunEvent[] = [];
    if (flipped & BIT_TRIGGER) out.push({ k: 'trigger', down: (p.state & BIT_TRIGGER) !== 0 });
    if ((flipped & BIT_MAGAZINE) && (p.state & BIT_MAGAZINE)) out.push({ k: 'reload' });
    return out;
  }

  /** True while the last packet said the trigger is held. */
  get triggerDown(): boolean { return this.state !== null && (this.state & BIT_TRIGGER) !== 0; }
}

// ---- commands, app to gun --------------------------------------------------

/** Pulse the gun's light and rumble for `ms` (rounded to 10 ms, at most 2.55 s). */
export const cmdPulse = (ms: number) => new Uint8Array([0x01, Math.max(1, Math.min(255, Math.round(ms / 10)))]);
/** Set the debounce time until the gun loses power. */
export const cmdDebounce = (ms: number) => new Uint8Array([0x02, Math.max(5, Math.min(100, Math.round(ms)))]);
/** Blink the gun's light for two seconds, to tell which gun this is. */
export const cmdIdentify = () => new Uint8Array([0x03, 0]);

// ---- base64, for the native Bluetooth library, which speaks nothing else -----

const B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';

export function toBase64(bytes: Uint8Array): string {
  let out = '';
  for (let i = 0; i < bytes.length; i += 3) {
    const a = bytes[i], b = bytes[i + 1], c = bytes[i + 2];
    out += B64[a >> 2] + B64[((a & 3) << 4) | ((b ?? 0) >> 4)]
      + (b === undefined ? '=' : B64[((b & 15) << 2) | ((c ?? 0) >> 6)])
      + (c === undefined ? '=' : B64[c & 63]);
  }
  return out;
}

export function fromBase64(text: string): Uint8Array {
  const clean = text.replace(/[^A-Za-z0-9+/]/g, '');
  const out = new Uint8Array(Math.floor((clean.length * 3) / 4));
  let n = 0;
  for (let i = 0; i < clean.length; i += 4) {
    const v = [0, 1, 2, 3].map((k) => (i + k < clean.length ? B64.indexOf(clean[i + k]) : -1));
    const word = ((v[0] & 63) << 18) | ((v[1] & 63) << 12) | ((v[2] < 0 ? 0 : v[2]) << 6) | (v[3] < 0 ? 0 : v[3]);
    out[n++] = (word >> 16) & 255;
    if (v[2] >= 0) out[n++] = (word >> 8) & 255;
    if (v[3] >= 0) out[n++] = word & 255;
  }
  return out.subarray(0, n);
}
