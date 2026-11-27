/**
 * Bluetooth on iOS and Android, through react-native-ble-plx.
 *
 * This library is native code, so it exists only in a development or store
 * build, never in Expo Go. If it is missing, `nativeTransport` is null and the
 * app says Bluetooth is not available rather than crashing.
 */
import { PermissionsAndroid, Platform } from 'react-native';
import { BleManager, State, type Device, type Subscription } from 'react-native-ble-plx';
import { GUN_COMMAND, GUN_EVENTS, GUN_SERVICE, fromBase64, toBase64 } from './protocol';
import type { GunPeripheral, GunTransport, Readiness } from './transport';

const CONNECT_TIMEOUT_MS = 6000;

let manager: BleManager | null = null;
try { manager = new BleManager(); } catch { manager = null; }

async function androidPermissions(): Promise<boolean> {
  if (Platform.OS !== 'android') return true;
  // Android 12 and later ask for Bluetooth itself; earlier versions tie scanning to location.
  const wanted = Number(Platform.Version) >= 31
    ? [PermissionsAndroid.PERMISSIONS.BLUETOOTH_SCAN, PermissionsAndroid.PERMISSIONS.BLUETOOTH_CONNECT]
    : [PermissionsAndroid.PERMISSIONS.ACCESS_FINE_LOCATION];
  const got = await PermissionsAndroid.requestMultiple(wanted);
  return wanted.every((p) => got[p] === PermissionsAndroid.RESULTS.GRANTED);
}

function peripheral(m: BleManager, device: Device): GunPeripheral {
  let events: Subscription | null = null;
  let gone: Subscription | null = null;
  let closed = false;
  return {
    id: device.id,
    name: device.name ?? device.localName ?? 'Blaster',
    async start(onPacket, onDrop) {
      gone = m.onDeviceDisconnected(device.id, () => { if (!closed) { closed = true; onDrop(); } });
      events = device.monitorCharacteristicForService(GUN_SERVICE, GUN_EVENTS, (error, ch) => {
        if (error || !ch?.value) return;                       // a drop is reported by onDeviceDisconnected
        onPacket(fromBase64(ch.value));
      });
    },
    async send(command) {
      try { await device.writeCharacteristicWithoutResponseForService(GUN_SERVICE, GUN_COMMAND, toBase64(command)); } catch { /* the gun went away */ }
    },
    async close() {
      closed = true;
      events?.remove(); gone?.remove();
      try { await m.cancelDeviceConnection(device.id); } catch { /* already gone */ }
    },
  };
}

async function connect(m: BleManager, id: string): Promise<GunPeripheral | null> {
  try {
    const device = await m.connectToDevice(id, { timeout: CONNECT_TIMEOUT_MS });
    await device.discoverAllServicesAndCharacteristics();
    // A trigger should not wait for a lazy radio: ask Android for its fastest link.
    if (Platform.OS === 'android') { try { await device.requestConnectionPriority(1); } catch { /* optional */ } }
    return peripheral(m, device);
  } catch {
    return null;
  }
}

function build(m: BleManager): GunTransport {
  return {
    kind: 'native',
    async ready(): Promise<Readiness> {
      if (!(await androidPermissions())) return 'denied';
      const state = await m.state();
      if (state === State.PoweredOn) return 'ok';
      if (state === State.Unauthorized) return 'denied';
      if (state === State.Unsupported) return 'unsupported';
      if (state === State.PoweredOff) return 'off';
      // Just starting up: give the radio a moment to say which it is.
      return new Promise<Readiness>((resolve) => {
        const sub = m.onStateChange((s) => {
          if (s === State.PoweredOn) { sub.remove(); resolve('ok'); }
          if (s === State.PoweredOff) { sub.remove(); resolve('off'); }
          if (s === State.Unauthorized) { sub.remove(); resolve('denied'); }
        }, true);
        setTimeout(() => { sub.remove(); resolve('off'); }, 3000);
      });
    },
    discover(ms, limit, found, stillWanted) {
      return new Promise<void>((resolve) => {
        const seen = new Set<string>();
        let done = false;
        const finish = () => { if (!done) { done = true; clearInterval(poll); clearTimeout(end); m.stopDeviceScan(); resolve(); } };
        const end = setTimeout(finish, ms);
        const poll = setInterval(() => { if (!stillWanted()) finish(); }, 150);
        m.startDeviceScan([GUN_SERVICE], { allowDuplicates: false }, (error, device) => {
          if (error) { finish(); return; }
          if (!device || seen.has(device.id) || seen.size >= limit) return;
          seen.add(device.id);
          void connect(m, device.id).then((g) => {
            if (!g) return;
            if (done || !stillWanted()) void g.close(); else found(g);
          });
        });
      });
    },
    reconnect: (id) => connect(m, id),
  };
}

export const nativeTransport: GunTransport | null = manager ? build(manager) : null;
