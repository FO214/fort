import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Linking, Pressable, StyleSheet, View, useWindowDimensions } from 'react-native';
import { Image } from 'expo-image';
import { accessToken, useAccount } from '../account/account';
import { api, type MapDetail, type MapSummary, type ScanInfo } from '../account/api';
import { identityForSlot } from '../game/identity';
import { AccountSheet } from '../overlays/AccountSheet';
import { useStore } from '../store';
import { borders, colors, radius, space } from '../theme';
import { Button, IconButton } from '../ui/Button';
import { Icon } from '../ui/Icon';
import { MapView } from '../ui/MapView';
import { Divider } from '../ui/Panel';
import { ProgressBar } from '../ui/ProgressBar';
import { CONTENT_MAX, Screen } from '../ui/Screen';
import { Sheet } from '../ui/Sheet';
import { Spinner } from '../ui/Spinner';
import { StatusChip } from '../ui/StatusChip';
import { T } from '../ui/T';
import { FieldMessage, TextField } from '../ui/TextField';

/** How often to ask again while something is still being processed. */
const POLL_MS = 2500;

/** "120 m², 96 m walked": what a player can check against the place they scanned. */
export function mapLine(stats: MapSummary['stats']): string {
  const parts: string[] = [];
  if (stats.area_m2 != null) parts.push(`${Math.round(stats.area_m2)} m²`);
  if (stats.path_m != null) parts.push(`${Math.round(stats.path_m)} m walked`);
  return parts.join(' · ');
}

/** What a scan is doing, in a player's words. */
export function scanLine(s: ScanInfo): { label: string; tone: 'ok' | 'warn' | 'danger' | 'objective'; busy: boolean } {
  switch (s.status) {
    case 'uploading': return { label: 'Upload not finished', tone: 'warn', busy: false };
    case 'queued': return { label: 'Waiting to start', tone: 'objective', busy: true };
    case 'processing': return { label: s.stage ? `Building the map: ${s.stage}` : 'Building the map', tone: 'objective', busy: true };
    case 'failed': return { label: 'Could not be made into a map', tone: 'danger', busy: false };
    default: return { label: 'Ready', tone: 'ok', busy: false };
  }
}

/** What to say about a map's 3D model: made, on its way, or not coming. */
export function splatLine(m: { status: string; has_splat: boolean }): string {
  if (m.has_splat) return '3D model ready';
  return m.status === 'complete' ? 'no 3D model' : '3D model still being made';
}

/**
 * The maps this player has scanned, and scans still on their way to becoming
 * one. A map can be played on as soon as its floor plan is ready; the 3D view
 * of it follows later and nothing waits for it.
 */
export function MapsScreen() {
  const setPhase = useStore((s) => s.setPhase);
  const account = useAccount();
  const [maps, setMaps] = useState<MapSummary[] | null>(null);
  const [scans, setScans] = useState<ScanInfo[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [signIn, setSignIn] = useState(false);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => { void account.init(); }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  const load = useCallback(async () => {
    const token = await accessToken();
    if (!token) return;
    try {
      const r = await api.myMaps(token);
      setMaps(r.maps); setScans(r.scans); setError(null);
    } catch (e) { setError((e as Error).message); }
  }, []);

  const signedIn = account.status === 'in';
  useEffect(() => { if (signedIn) void load(); else { setMaps(null); setScans([]); } }, [signedIn, load]);

  // Keep asking while a scan is being processed, or a map's 3D view is still on its way.
  const waiting = scans.some((s) => s.status === 'queued' || s.status === 'processing') || (maps ?? []).some((m) => m.status === 'playable');
  useEffect(() => {
    if (!signedIn || !waiting) return;
    const id = setInterval(() => { void load(); }, POLL_MS);
    return () => clearInterval(id);
  }, [signedIn, waiting, load]);

  let body: React.ReactNode;
  if (account.status === 'unknown') {
    body = <View style={styles.centre}><Spinner size={28} /></View>;
  } else if (account.status === 'offline') {
    body = (
      <View style={{ gap: space[3] }}>
        <FieldMessage tone="error" text="Could not reach the server. Your maps are kept there." testID="maps-error" />
        <Button label="Try again" icon="retry" onPress={() => { void account.init(); }} />
      </View>
    );
  } else if (!signedIn) {
    body = (
      <View style={{ gap: space[4] }}>
        <T v="body" c={colors.textSecondary}>
          Walk through a building filming it, and FortIRL turns it into a map: its walls and doorways, where zombies can come from, and what your phone needs to find itself inside without GPS.
        </T>
        <T v="body" c={colors.textSecondary}>Maps are saved to your account, so sign in first.</T>
        <Button label="Sign in" variant="primary" onPress={() => setSignIn(true)} testID="maps-sign-in" />
      </View>
    );
  } else {
    body = (
      <View style={{ gap: space[4] }}>
        <Button label="Scan a new map" variant="primary" icon="scan" onPress={() => setPhase('scan')} testID="new-scan" />
        {error ? <FieldMessage tone="error" text={error} testID="maps-error" /> : null}
        {scans.length > 0 ? (
          <View style={{ gap: space[2] }} testID="scans">
            <T v="overline" c={colors.textSecondary}>In progress</T>
            {scans.map((s) => <ScanRow key={s.id} scan={s} />)}
          </View>
        ) : null}
        <View style={{ gap: space[2] }}>
          <T v="overline" c={colors.textSecondary}>Your maps</T>
          {maps == null ? <View style={styles.centre}><Spinner /></View>
            : maps.length === 0 ? <T v="body" c={colors.textSecondary} testID="no-maps">No maps yet. Scan a building to make your first.</T>
            : maps.map((m) => <MapRow key={m.id} map={m} onPress={() => setOpen(m.id)} />)}
        </View>
      </View>
    );
  }

  return (
    <>
      <Screen backdrop scroll contentStyle={{ paddingTop: space[2], paddingBottom: space[5], gap: space[4] }} testID="maps">
        <View style={{ flexDirection: 'row', alignItems: 'center', marginHorizontal: -space[2], gap: space[1] }}>
          <IconButton icon="back" label="Back" tone="tertiary" onPress={() => setPhase('menu')} testID="back-top" />
          <T v="headingM" accessibilityRole="header" style={{ flex: 1 }}>My maps</T>
          {signedIn ? <IconButton icon="player" label="Account" tone="tertiary" onPress={() => setSignIn(true)} testID="account-open" /> : null}
        </View>
        {body}
      </Screen>
      {signIn ? <AccountSheet onClose={() => setSignIn(false)} /> : null}
      {open ? <MapSheet id={open} onClose={() => setOpen(null)} onChanged={load} /> : null}
    </>
  );
}

function MapRow({ map, onPress }: { map: MapSummary; onPress: () => void }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="button" accessibilityLabel={`${map.name}, ${mapLine(map.stats)}`} testID={`map-${map.name}`}
      style={({ pressed }) => [styles.row, pressed && { backgroundColor: colors.surfaceElevated }]}>
      <View style={styles.thumb}>
        {map.preview_url ? <Image source={{ uri: map.preview_url }} style={StyleSheet.absoluteFill} contentFit="contain" /> : <Icon name="map" size={26} color={colors.textMuted} />}
      </View>
      <View style={{ flex: 1, gap: 2 }}>
        <T v="bodyStrong" numberOfLines={1}>{map.name}</T>
        <T v="label" c={colors.textSecondary} numberOfLines={1}>{mapLine(map.stats) || 'Scanned map'}</T>
        <T v="caption" c={map.status === 'complete' ? colors.textMuted : colors.textSecondary}>
          {map.status === 'complete' ? 'Ready to play' : 'Ready to play. The 3D model is still being made.'}
        </T>
      </View>
      <Icon name="chevronRight" size={20} color={colors.textSecondary} />
    </Pressable>
  );
}

function ScanRow({ scan }: { scan: ScanInfo }) {
  const line = scanLine(scan);
  return (
    <View style={[styles.row, { flexDirection: 'column', alignItems: 'stretch', gap: space[2] }]} testID={`scan-${scan.name}`}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: space[2] }}>
        <T v="bodyStrong" numberOfLines={1} style={{ flex: 1 }}>{scan.name}</T>
        <StatusChip label={line.label} tone={line.tone} busy={line.busy} />
      </View>
      {scan.status === 'processing' || scan.status === 'queued'
        ? <ProgressBar value={scan.fraction} height={6} accessibilityLabel="How far the map has got" testID="scan-progress" />
        : null}
      {scan.status === 'failed' && scan.error ? <T v="label" c={colors.textSecondary}>{scan.error}</T> : null}
    </View>
  );
}

/** One map: its floor plan, and what can be changed about it. */
function MapSheet({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged: () => void }) {
  const { width } = useWindowDimensions();
  const [detail, setDetail] = useState<MapDetail | null>(null);
  const [name, setName] = useState('');
  const [shown, setShown] = useState('');
  const [real, setReal] = useState('');
  const [busy, setBusy] = useState<null | 'name' | 'scale' | 'delete'>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState(false);
  const alive = useRef(true);
  useEffect(() => () => { alive.current = false; }, []);

  useEffect(() => {
    void (async () => {
      const token = await accessToken();
      if (!token) return;
      try { const d = await api.map(token, id); if (alive.current) { setDetail(d); setName(d.name); } } catch (e) { if (alive.current) setError((e as Error).message); }
    })();
  }, [id]);

  const change = async (what: 'name' | 'scale', body: Parameters<typeof api.editMap>[2]) => {
    const token = await accessToken();
    if (!token) return;
    setBusy(what); setError(null);
    try {
      const d = await api.editMap(token, id, body);
      if (!alive.current) return;
      setDetail(d); setName(d.name); setShown(''); setReal('');
      onChanged();
    } catch (e) { if (alive.current) setError((e as Error).message); } finally { if (alive.current) setBusy(null); }
  };
  const remove = async () => {
    const token = await accessToken();
    if (!token) return;
    setBusy('delete'); setError(null);
    try { await api.deleteMap(token, id); onChanged(); onClose(); } catch (e) { if (alive.current) { setError((e as Error).message); setBusy(null); } }
  };

  const a = parseFloat(shown.replace(',', '.')), b = parseFloat(real.replace(',', '.'));
  const scale = a > 0 && b > 0 ? b / a : null;
  const scaleOk = scale != null && scale >= 0.5 && scale <= 2 && Math.abs(scale - 1) > 0.004;
  const planW = Math.min(width, CONTENT_MAX) - space[5] * 2;

  if (confirm) {
    return (
      <Sheet title="Delete this map?" onClose={() => setConfirm(false)} testID="map-delete-confirm">
        <T v="body" c={colors.textSecondary}>{detail?.name ?? 'This map'} and the video it was made from are removed for good.</T>
        {error ? <FieldMessage tone="error" text={error} /> : null}
        <View style={{ flexDirection: 'row', gap: space[3] }}>
          <Button label="Keep it" fill onPress={() => setConfirm(false)} testID="delete-no" />
          <Button label="Delete map" variant="destructive" fill loading={busy === 'delete'} onPress={remove} testID="delete-yes" />
        </View>
      </Sheet>
    );
  }

  return (
    <Sheet title={detail?.name ?? 'Map'} onClose={onClose} testID="map-sheet">
      {detail == null ? (error ? <FieldMessage tone="error" text={error} /> : <View style={styles.centre}><Spinner size={28} /></View>) : (
        <>
          <View style={[styles.plan, { width: planW, height: Math.round(planW * 0.6) }]} testID="map-plan">
            <MapView map={detail.map} me={{ x: detail.map.start[0], y: detail.map.start[1], heading: 0 }} myId="me" squad={[]} zombies={[]}
              identityOf={() => identityForSlot(0)} width={planW} height={Math.round(planW * 0.6)} mode="full" />
          </View>
          <T v="label" c={colors.textSecondary} testID="map-stats">
            {[mapLine(detail.stats), `${detail.map.walls.length} walls`, splatLine(detail)].filter(Boolean).join(' · ')}
          </T>
          {detail.links?.splat ? (
            <View style={{ gap: space[1] }}>
              <Button label="Open the 3D model" size="md" icon="scan" onPress={() => { void Linking.openURL(detail.links!.splat!); }} testID="map-splat" />
              <T v="caption" c={colors.textSecondary}>A Gaussian splat of the scan (.ply). It opens in your browser; drop the file into a splat viewer to look round it.</T>
            </View>
          ) : null}

          <Divider />
          <TextField label="Name" value={name} onChangeText={setName} maxLength={60} returnKeyType="done" testID="map-name" />
          <Button label="Save name" size="md" loading={busy === 'name'} disabled={!name.trim() || name.trim() === detail.name}
            onPress={() => { void change('name', { name: name.trim() }); }} testID="map-rename" />

          <Divider />
          <View style={{ gap: space[2] }}>
            <T v="overline" c={colors.textSecondary}>Is the size right?</T>
            <T v="caption" c={colors.textSecondary}>
              {detail.stats.scale_source === 'measured by the player' ? 'You have set the size of this map by measuring.'
                : detail.stats.scale_source === 'device_tracking' ? 'This map takes its size from the LiDAR capture it was made from, so it should already be right. Change it only if a real distance disagrees.'
                : 'A map made from plain video can be a few percent too big or too small. Measure one thing, such as a doorway, and tell it.'}
            </T>
            <View style={{ flexDirection: 'row', gap: space[3] }}>
              <View style={{ flex: 1 }}><TextField label="Map says (m)" value={shown} onChangeText={setShown} keyboardType="decimal-pad" mono testID="scale-shown" /></View>
              <View style={{ flex: 1 }}><TextField label="Really is (m)" value={real} onChangeText={setReal} keyboardType="decimal-pad" mono testID="scale-real" /></View>
            </View>
            <Button label={scaleOk ? `Resize by ${scale! > 1 ? '+' : ''}${Math.round((scale! - 1) * 100)}%` : 'Resize the map'} size="md"
              loading={busy === 'scale'} disabled={!scaleOk} onPress={() => { void change('scale', { scale: scale! }); }} testID="map-rescale" />
          </View>

          {error ? <FieldMessage tone="error" text={error} testID="map-error" /> : null}
          <Divider />
          <Button label="Delete map" size="md" icon="close" onPress={() => setConfirm(true)} testID="map-delete" />
        </>
      )}
    </Sheet>
  );
}

const styles = StyleSheet.create({
  centre: { alignItems: 'center', justifyContent: 'center', padding: space[5] },
  row: {
    flexDirection: 'row', alignItems: 'center', gap: space[3], padding: space[3],
    backgroundColor: colors.surface, borderRadius: radius.sm, borderWidth: borders.thin, borderColor: colors.border,
  },
  thumb: {
    width: 72, height: 54, borderRadius: radius.xs, backgroundColor: colors.background, overflow: 'hidden',
    alignItems: 'center', justifyContent: 'center', borderWidth: borders.thin, borderColor: colors.border,
  },
  plan: { alignSelf: 'center', borderRadius: radius.sm, overflow: 'hidden', backgroundColor: colors.background, borderWidth: borders.thin, borderColor: colors.border },
});
