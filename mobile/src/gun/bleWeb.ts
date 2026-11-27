/**
 * Bluetooth in a browser, through Web Bluetooth (Chrome and Edge, on a laptop
 * or an Android phone; not Safari, not iOS browsers).
 *
 * A web page may not scan by itself: the browser shows its own list and the
 * player picks the gun there. So `discover` here finds at most one gun.
 */
import { GUN_COMMAND, GUN_EVENTS, GUN_SERVICE } from './protocol';
import type { GunPeripheral, GunTransport, Readiness } from './transport';

// The slice of the Web Bluetooth API this file uses.
interface BtCharacteristic {
  value?: DataView | null;
  startNotifications(): Promise<unknown>;
  readValue(): Promise<DataView>;
  writeValueWithoutResponse(data: Uint8Array): Promise<void>;
  addEventListener(type: 'characteristicvaluechanged', cb: () => void): void;
  removeEventListener(type: 'characteristicvaluechanged', cb: () => void): void;
}
interface BtService { getCharacteristic(uuid: string): Promise<BtCharacteristic> }
interface BtServer { connected: boolean; connect(): Promise<BtServer>; disconnect(): void; getPrimaryService(uuid: string): Promise<BtService> }
interface BtDevice {
  id: string; name?: string; gatt?: BtServer;
  addEventListener(type: 'gattserverdisconnected', cb: () => void): void;
  removeEventListener(type: 'gattserverdisconnected', cb: () => void): void;
}
interface Bt {
  requestDevice(options: { filters: { services: string[] }[]; optionalServices?: string[] }): Promise<BtDevice>;
  getAvailability?: () => Promise<boolean>;
  getDevices?: () => Promise<BtDevice[]>;
}

const bluetooth = (): Bt | null =>
  (typeof navigator !== 'undefined' ? (navigator as unknown as { bluetooth?: Bt }).bluetooth : undefined) ?? null;

/** Guns picked on this page, so a dropped one can be reconnected without asking again. */
const known = new Map<string, BtDevice>();

const bytesOf = (v: DataView) => new Uint8Array(v.buffer, v.byteOffset, v.byteLength);

function peripheral(device: BtDevice): GunPeripheral {
  let events: BtCharacteristic | null = null;
  let command: BtCharacteristic | null = null;
  let onValue: (() => void) | null = null;
  let onGone: (() => void) | null = null;
  let closed = false;
  return {
    id: device.id,
    name: device.name ?? 'Blaster',
    async start(onPacket, onDrop) {
      const service = await device.gatt!.getPrimaryService(GUN_SERVICE);
      events = await service.getCharacteristic(GUN_EVENTS);
      command = await service.getCharacteristic(GUN_COMMAND).catch(() => null);
      onValue = () => { if (events?.value) onPacket(bytesOf(events.value)); };
      onGone = () => { if (!closed) { closed = true; onDrop(); } };
      events.addEventListener('characteristicvaluechanged', onValue);
      device.addEventListener('gattserverdisconnected', onGone);
      await events.startNotifications();
      // The gun reports its state when a phone subscribes. If that packet beat
      // the listener, this read fetches it; the decoder drops the repeat otherwise.
      try { onPacket(bytesOf(await events.readValue())); } catch { /* notifications alone will do */ }
    },
    async send(bytes) {
      try { await command?.writeValueWithoutResponse(bytes); } catch { /* the gun went away */ }
    },
    async close() {
      closed = true;
      if (events && onValue) events.removeEventListener('characteristicvaluechanged', onValue);
      if (onGone) device.removeEventListener('gattserverdisconnected', onGone);
      try { device.gatt?.disconnect(); } catch { /* already gone */ }
    },
  };
}

async function connect(device: BtDevice): Promise<GunPeripheral | null> {
  try {
    await device.gatt!.connect();
    known.set(device.id, device);
    return peripheral(device);
  } catch {
    return null;
  }
}

export function webTransport(): GunTransport | null {
  const bt = bluetooth();
  if (!bt) return null;
  return {
    kind: 'web',
    async ready(): Promise<Readiness> {
      try { return !bt.getAvailability || (await bt.getAvailability()) ? 'ok' : 'off'; } catch { return 'ok'; }
    },
    async discover(_ms, _limit, found, stillWanted) {
      let device: BtDevice;
      try { device = await bt.requestDevice({ filters: [{ services: [GUN_SERVICE] }] }); } catch { return; }   // closed the list, or nothing there
      const g = await connect(device);
      if (!g) return;
      if (stillWanted()) found(g); else void g.close();
    },
    async reconnect(id) {
      let device = known.get(id);
      if (!device && bt.getDevices) {
        try { device = (await bt.getDevices()).find((d) => d.id === id); } catch { /* not allowed */ }
      }
      return device ? connect(device) : null;
    },
  };
}
