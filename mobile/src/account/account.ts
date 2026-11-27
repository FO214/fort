/**
 * Who is signed in on this phone.
 *
 * An account is only needed for saved maps: scanning a building, and playing
 * on a map you scanned. Creating and joining missions works without one.
 *
 * Two ways of signing in, and the server says which it uses (`/auth/config`):
 *
 *   supabase  production: a code sent by email, or Sign in with Apple
 *   dev       a server run for development issues its own tokens, by name
 */
import AsyncStorage from '@react-native-async-storage/async-storage';
import { createClient, type SupabaseClient } from '@supabase/supabase-js';
import * as Apple from 'expo-apple-authentication';
import { Platform } from 'react-native';
import { create } from 'zustand';
import { ApiError, api, httpBase, type AuthConfig, type Me } from './api';

const KEY = 'fortirl.account.v1';

interface AccountState {
  /** `unknown` until the server has been asked how it signs people in. */
  status: 'unknown' | 'out' | 'in' | 'offline';
  mode: AuthConfig['mode'] | null;
  storage: AuthConfig['storage'];
  user: Me | null;
  /** Sign in with Apple is offered: an iPhone, signing in through Supabase. */
  appleOffered: boolean;
  busy: boolean;
  error: string | null;
  /** Ask the server how it signs people in, and pick up a saved session. Safe to call again. */
  init: () => Promise<void>;
  signInDev: (name: string) => Promise<boolean>;
  sendCode: (email: string) => Promise<boolean>;
  verifyCode: (email: string, code: string) => Promise<boolean>;
  signInWithApple: () => Promise<boolean>;
  signOut: () => Promise<void>;
  clearError: () => void;
}

let supabase: SupabaseClient | null = null;
let devToken: string | null = null;
let initFor: string | null = null;

/** Supabase's own client, for the pieces that must go through it (signing in, uploads to its storage). */
export const supabaseClient = () => supabase;

/** The token to send with account calls and when creating or joining a mission; null when signed out. */
export async function accessToken(): Promise<string | null> {
  if (supabase) return (await supabase.auth.getSession()).data.session?.access_token ?? null;
  return devToken;
}

const say = (e: unknown) => (e instanceof Error && e.message ? e.message : 'Something went wrong. Try again.');

export const useAccount = create<AccountState>((set, get) => {
  /** Run a sign-in step: busy while it runs, its failure shown in words. */
  const attempt = async (step: () => Promise<void>): Promise<boolean> => {
    set({ busy: true, error: null });
    try { await step(); return true; } catch (e) { set({ error: say(e) }); return false; } finally { set({ busy: false }); }
  };
  const signedIn = async () => {
    const token = await accessToken();
    if (!token) { set({ status: 'out', user: null }); return; }
    set({ status: 'in', user: await api.me(token) });
  };

  return {
    status: 'unknown', mode: null, storage: 'local', user: null, appleOffered: false, busy: false, error: null,
    clearError: () => set({ error: null }),

    init: async () => {
      const base = httpBase();
      if (initFor === base && get().status !== 'offline') return;
      initFor = base;
      let cfg: AuthConfig;
      try { cfg = await api.authConfig(); } catch { initFor = null; set({ status: 'offline' }); return; }
      set({ mode: cfg.mode, storage: cfg.storage });
      supabase = null; devToken = null;
      try {
        if (cfg.mode === 'supabase' && cfg.supabase_url && cfg.supabase_anon_key) {
          supabase = createClient(cfg.supabase_url, cfg.supabase_anon_key, {
            auth: { storage: AsyncStorage, autoRefreshToken: true, persistSession: true, detectSessionInUrl: false },
          });
          supabase.auth.onAuthStateChange((event) => { if (event === 'SIGNED_OUT') set({ status: 'out', user: null }); });
          set({ appleOffered: Platform.OS === 'ios' && (await Apple.isAvailableAsync().catch(() => false)) });
        } else {
          const saved = JSON.parse((await AsyncStorage.getItem(KEY)) ?? 'null') as { base: string; token: string } | null;
          if (saved?.base === base) devToken = saved.token;
        }
        await signedIn();
      } catch (e) {
        // A saved session the server no longer accepts: start again signed out.
        if (e instanceof ApiError && e.status === 401) { devToken = null; await AsyncStorage.removeItem(KEY).catch(() => {}); set({ status: 'out', user: null }); }
        else { initFor = null; set({ status: 'offline' }); }
      }
    },

    signInDev: (name) => attempt(async () => {
      const r = await api.devSignIn(name.trim());
      devToken = r.token;
      await AsyncStorage.setItem(KEY, JSON.stringify({ base: httpBase(), token: r.token })).catch(() => {});
      await signedIn();
    }),

    sendCode: (email) => attempt(async () => {
      if (!supabase) throw new Error('Signing in is not set up on this server.');
      const { error } = await supabase.auth.signInWithOtp({ email: email.trim(), options: { shouldCreateUser: true } });
      if (error) throw new Error(error.message);
    }),

    verifyCode: (email, code) => attempt(async () => {
      if (!supabase) throw new Error('Signing in is not set up on this server.');
      const { error } = await supabase.auth.verifyOtp({ email: email.trim(), token: code.trim(), type: 'email' });
      if (error) throw new Error(/expired|invalid/i.test(error.message) ? 'That code is wrong or has expired. Send a new one.' : error.message);
      await signedIn();
    }),

    signInWithApple: () => attempt(async () => {
      if (!supabase) throw new Error('Signing in is not set up on this server.');
      const cred = await Apple.signInAsync({ requestedScopes: [Apple.AppleAuthenticationScope.FULL_NAME, Apple.AppleAuthenticationScope.EMAIL] });
      if (!cred.identityToken) throw new Error('Apple did not finish signing you in. Try again.');
      const { error } = await supabase.auth.signInWithIdToken({ provider: 'apple', token: cred.identityToken });
      if (error) throw new Error(error.message);
      await signedIn();
    }),

    signOut: async () => {
      if (supabase) await supabase.auth.signOut().catch(() => {});
      devToken = null;
      await AsyncStorage.removeItem(KEY).catch(() => {});
      set({ status: 'out', user: null, error: null });
    },
  };
});
