/**
 * The web build has no native Bluetooth library. The real one is in
 * bleNative.native.ts, which iOS and Android builds pick up instead of this file.
 */
import type { GunTransport } from './transport';

export const nativeTransport: GunTransport | null = null;
