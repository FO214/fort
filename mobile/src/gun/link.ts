/**
 * The player's gun: pairing it, keeping it connected, and turning what it
 * sends into trigger and reload events. One instance for the whole app.
 *
 * Pairing needs no server. The app looks for guns, connects to the ones it
 * finds, and keeps the first whose trigger is pulled inside ten seconds. That
 * gun's id is remembered on the phone, so next time it reconnects by itself.
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { PAIR_WINDOW_S, useStore } from '../store';
import { GunDecoder, cmdIdentify, cmdPulse, type GunEvent } from './protocol';
import { gunTransport, type GunPeripheral, type GunTransport, type Stop } from './transport';

const KEY = 'fortirl.gun.v1';
const MAX_CANDIDATES = 4;
const RETRY_EVERY_MS = 2000;
/** A browser cannot find a gun again after the page reloads; stop asking after this many tries. */
const WEB_RETRIES = 3;

interface Saved { id: string; name: string }
interface Candidate { gun: GunPeripheral; decoder: GunDecoder }

class GunLinkManager {
  private transportCache: GunTransport | null | undefined;
  private current: Candidate | null = null;
  private saved: Saved | null = null;
  private listeners = new Set<(e: GunEvent) => void>();
  /** Bumped by every pair, forget and reconnect, so slow work from an older one can tell it is stale. */
  private attempt = 0;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private windowTimer: ReturnType<typeof setTimeout> | null = null;

  private get transport(): GunTransport | null {
    if (this.transportCache === undefined) this.transportCache = gunTransport();
    return this.transportCache;
  }

  /** Trigger and reload from the paired gun. Returns an unsubscribe. */
  onEvent(cb: (e: GunEvent) => void): Stop {
    this.listeners.add(cb);
    return () => { this.listeners.delete(cb); };
  }

  /** Open the pairing window. Safe to call again to start over. */
  async pair(): Promise<void> {
    const my = ++this.attempt;
    this.clearTimers();
    await this.release();
    const st = useStore.getState();
    const t = this.transport;
    if (!t) { st.setGun({ gun: 'unavailable', gunNote: 'unsupported' }); return; }

    // A phone scans by itself, so the ten seconds start now. A browser first
    // shows its own list; there the ten seconds start once a gun is picked.
    if (t.kind === 'native') st.setGun({ gun: 'pairing', gunNote: null, pairingUntil: Date.now() / 1000 + PAIR_WINDOW_S });
    else st.setGun({ gun: 'searching', gunNote: null });

    const ready = await t.ready();
    if (my !== this.attempt) return;
    if (ready !== 'ok') { st.setGun({ gun: 'unavailable', gunNote: ready }); return; }

    const candidates: Candidate[] = [];
    let won = false;
    const live = () => my === this.attempt && !won;
    const giveUp = () => {
      if (!live()) return;
      this.attempt++;                                         // anything still arriving is now stale
      candidates.forEach((c) => void c.gun.close());
      useStore.getState().setGun({ gun: 'timeout', gunNote: candidates.length ? 'no_pull' : 'none_found' });
    };
    const openWindow = () => {
      if (this.windowTimer) clearTimeout(this.windowTimer);
      this.windowTimer = setTimeout(giveUp, PAIR_WINDOW_S * 1000);
    };
    if (t.kind === 'native') openWindow();

    const found = (gun: GunPeripheral) => {
      if (!live()) { void gun.close(); return; }
      const c: Candidate = { gun, decoder: new GunDecoder() };
      candidates.push(c);
      if (t.kind === 'web' && candidates.length === 1) {
        useStore.getState().setGun({ gun: 'pairing', gunNote: null, pairingUntil: Date.now() / 1000 + PAIR_WINDOW_S });
        openWindow();
      }
      void gun.start((bytes) => {
        const events = c.decoder.feed(bytes);
        if (this.current === c) { events.forEach((e) => this.emit(e)); return; }
        // Not chosen yet: a pull (or a trigger already held) picks this gun.
        // That pull pairs; it is not passed on as a shot.
        if (live() && (c.decoder.triggerDown || events.some((e) => e.k === 'trigger' && e.down))) {
          won = true;
          candidates.filter((o) => o !== c).forEach((o) => void o.gun.close());
          this.adopt(c);
        }
      }, () => this.dropped(c)).catch(() => { /* could not subscribe: it will simply never win */ });
    };

    await t.discover(PAIR_WINDOW_S * 1000, MAX_CANDIDATES, found, live);
    // A browser's search ends when its list closes. With nothing picked, say so now.
    if (t.kind === 'web' && live() && candidates.length === 0) giveUp();
  }

  /** At app start: go back to the gun paired last time, if there was one. */
  async resume(): Promise<void> {
    if (this.current || !this.transport) return;
    try {
      const raw = await AsyncStorage.getItem(KEY);
      this.saved = raw ? (JSON.parse(raw) as Saved) : null;
    } catch { this.saved = null; }
    if (!this.saved) return;
    const st = useStore.getState();
    if (st.gun !== 'none') return;                            // the player is already pairing
    st.setGun({ gun: 'lost', gunName: this.saved.name, gunNote: null });
    this.reconnectSoon(0, 0);
  }

  /** Unpair: drop the link and forget the gun. */
  async forget(): Promise<void> {
    this.attempt++;
    this.clearTimers();
    await this.release();
    this.saved = null;
    try { await AsyncStorage.removeItem(KEY); } catch { /* storage unavailable */ }
    useStore.getState().setGun({ gun: 'none', gunName: null, gunNote: null });
  }

  /** Light and rumble on the gun, for a shot or a hit. Does nothing with no gun. */
  pulse(ms: number): void { void this.current?.gun.send(cmdPulse(ms)); }
  identify(): void { void this.current?.gun.send(cmdIdentify()); }

  // ---- inside ---------------------------------------------------------------

  private emit(e: GunEvent) { this.listeners.forEach((cb) => cb(e)); }

  private adopt(c: Candidate) {
    this.clearTimers();
    this.current = c;
    this.saved = { id: c.gun.id, name: c.gun.name };
    void AsyncStorage.setItem(KEY, JSON.stringify(this.saved)).catch(() => { /* storage unavailable */ });
    useStore.getState().setGun({ gun: 'paired', gunName: c.gun.name, gunNote: null });
  }

  private dropped(c: Candidate) {
    if (this.current !== c) return;
    // Never leave a gun firing after it goes away.
    if (c.decoder.triggerDown) this.emit({ k: 'trigger', down: false });
    this.current = null;
    useStore.getState().setGun({ gun: 'lost' });
    this.reconnectSoon(RETRY_EVERY_MS, 0);
  }

  private reconnectSoon(delayMs: number, tries: number) {
    const my = ++this.attempt;
    if (this.retryTimer) clearTimeout(this.retryTimer);
    this.retryTimer = setTimeout(async () => {
      const t = this.transport;
      if (my !== this.attempt || !t || !this.saved) return;
      const gun = (await t.ready()) === 'ok' ? await t.reconnect(this.saved.id) : null;
      if (my !== this.attempt) { void gun?.close(); return; }
      if (!gun) {
        if (t.kind === 'web' && tries + 1 >= WEB_RETRIES) { useStore.getState().setGun({ gun: 'none', gunNote: null }); return; }
        this.reconnectSoon(RETRY_EVERY_MS, tries + 1);
        return;
      }
      const c: Candidate = { gun, decoder: new GunDecoder() };
      this.current = c;
      try {
        await gun.start((bytes) => { if (this.current === c) c.decoder.feed(bytes).forEach((e) => this.emit(e)); }, () => this.dropped(c));
        if (this.current === c) useStore.getState().setGun({ gun: 'paired', gunName: gun.name, gunNote: null });
      } catch {
        if (this.current === c) { this.current = null; this.reconnectSoon(RETRY_EVERY_MS, tries + 1); }
      }
    }, delayMs);
  }

  private async release() {
    const c = this.current;
    this.current = null;
    if (c) { if (c.decoder.triggerDown) this.emit({ k: 'trigger', down: false }); await c.gun.close(); }
  }

  private clearTimers() {
    if (this.retryTimer) { clearTimeout(this.retryTimer); this.retryTimer = null; }
    if (this.windowTimer) { clearTimeout(this.windowTimer); this.windowTimer = null; }
  }
}

export const gunLink = new GunLinkManager();
