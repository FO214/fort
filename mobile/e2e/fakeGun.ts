/**
 * A stand-in for the blaster, for tests. It replaces the browser's Web
 * Bluetooth with one that knows a single gun speaking the real packet format
 * (docs/protocols.md, section 1), so the app's own Bluetooth code, decoder
 * and pairing logic all run for real. Installed in every simulated phone
 * before the app loads; a test then plugs the gun in, pulls its trigger,
 * drops it out of range, and so on through `window.__fakeGun`.
 */
export function installFakeGun(): void {
  const EVENTS = '7e1a0002-5c0f-4b6e-9a3d-f0271b1c0de0';
  const t0 = performance.now();
  const gun = { present: false, connected: false, subscribed: false, state: 0, seq: 0, writes: [] as number[][] };
  let value: DataView | null = null;
  const valueListeners = new Set<() => void>();
  const goneListeners = new Set<() => void>();

  const packet = (changed: number): DataView => {
    const ms = Math.floor(performance.now() - t0) >>> 0;
    const b = new Uint8Array([1, gun.state, changed, gun.seq++ & 255, ms & 255, (ms >>> 8) & 255, (ms >>> 16) & 255, (ms >>> 24) & 255]);
    value = new DataView(b.buffer);
    return value;
  };
  const notify = (changed: number) => {
    packet(changed);
    if (gun.connected && gun.subscribed) valueListeners.forEach((cb) => cb());
  };

  const events = {
    get value() { return value; },
    // A real gun reports its state as soon as a phone subscribes.
    startNotifications: async () => { gun.subscribed = true; setTimeout(() => notify(0), 0); },
    readValue: async () => value ?? packet(0),
    writeValueWithoutResponse: async () => {},
    addEventListener: (_t: string, cb: () => void) => { valueListeners.add(cb); },
    removeEventListener: (_t: string, cb: () => void) => { valueListeners.delete(cb); },
  };
  const command = { ...events, writeValueWithoutResponse: async (d: Uint8Array) => { gun.writes.push(Array.from(d)); } };
  const server = {
    connected: false,
    connect: async () => {
      if (!gun.present) throw new Error('gun out of range');
      gun.connected = true; server.connected = true;
      return server;
    },
    disconnect: () => { gun.connected = false; gun.subscribed = false; server.connected = false; },
    getPrimaryService: async () => ({ getCharacteristic: async (uuid: string) => (uuid === EVENTS ? events : command) }),
  };
  const device = {
    id: 'fake-gun-1', name: 'FortIRL-E2E1', gatt: server,
    addEventListener: (_t: string, cb: () => void) => { goneListeners.add(cb); },
    removeEventListener: (_t: string, cb: () => void) => { goneListeners.delete(cb); },
  };
  const bluetooth = {
    getAvailability: async () => true,
    // The browser's own list: with no gun nearby the player can only close it.
    requestDevice: async () => {
      await new Promise((r) => setTimeout(r, 150));
      if (!gun.present) throw new DOMException('nothing chosen', 'NotFoundError');
      return device;
    },
    getDevices: async () => [device],
  };
  Object.defineProperty(navigator, 'bluetooth', { value: bluetooth, configurable: true });

  (window as unknown as { __fakeGun: unknown }).__fakeGun = {
    /** Power the gun (plug it into the phone): it can now be found. */
    plugIn() { gun.present = true; },
    press(which: 'trigger' | 'reload', down: boolean) {
      const bit = which === 'trigger' ? 1 : 2;
      const next = down ? gun.state | bit : gun.state & ~bit;
      if (next === gun.state) return;
      gun.state = next;
      notify(bit);
    },
    /** Out of range, or unplugged: the link drops. */
    drop() {
      gun.present = false; gun.state = 0;
      if (!gun.connected) return;
      gun.connected = false; gun.subscribed = false; server.connected = false;
      goneListeners.forEach((cb) => cb());
    },
    /** Commands the app has written to the gun, as byte arrays. */
    get writes() { return gun.writes; },
    get connected() { return gun.connected; },
  };
}
