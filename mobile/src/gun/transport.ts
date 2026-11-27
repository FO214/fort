/**
 * How the app reaches a gun, whatever is underneath:
 *
 *   native  react-native-ble-plx (bleNative.native.ts), in a development or store build
 *   web     Web Bluetooth (bleWeb.ts), in Chrome on a laptop or an Android phone
 *
 * Both hand the same raw packets to gun/link.ts, which does the pairing and
 * decides what they mean.
 */
import { nativeTransport } from './bleNative';
import { webTransport } from './bleWeb';

export type Stop = () => void;

/** Why Bluetooth cannot be used right now, or 'ok'. */
export type Readiness = 'ok' | 'off' | 'denied' | 'unsupported';

/** One gun the phone is connected to. */
export interface GunPeripheral {
  id: string;
  name: string;
  /** Start receiving event packets. `onDrop` fires once if the gun goes away. */
  start(onPacket: (bytes: Uint8Array) => void, onDrop: () => void): Promise<void>;
  /** Send a command packet. Resolves even if the gun ignores it. */
  send(command: Uint8Array): Promise<void>;
  close(): Promise<void>;
}

export interface GunTransport {
  kind: 'native' | 'web';
  ready(): Promise<Readiness>;
  /**
   * Look for guns for up to `ms`, connecting to each one found (at most
   * `limit`) and handing it to `found`. Resolves when the search is over.
   * `stillWanted` going false ends it early.
   */
  discover(ms: number, limit: number, found: (g: GunPeripheral) => void, stillWanted: () => boolean): Promise<void>;
  /** Connect again to a gun paired before. Null if it cannot be reached now. */
  reconnect(id: string): Promise<GunPeripheral | null>;
}

/** The transport this build has, or null when it has none (Expo Go, Safari). */
export function gunTransport(): GunTransport | null {
  return nativeTransport ?? webTransport();
}
