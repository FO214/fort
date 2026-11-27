import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Platform, StyleSheet, View, useWindowDimensions } from 'react-native';
import { Camera, CameraView } from 'expo-camera';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { accessToken } from '../account/account';
import { useLandscape } from '../game/useLandscape';
import { useStayAwake } from '../game/useStayAwake';
import { captureProblem, pickCapture, sizeText, uploadCapture, type ImportState, type PickedCapture } from '../scan/importCapture';
import { CLIP_S, MAX_SCAN_S, MIN_SCAN_S, ScanRecorder, type Clip, type RecorderState } from '../scan/recorder';
import { uploadScan, type UploadProgress, type UploadState } from '../scan/upload';
import { useStore } from '../store';
import { alpha, colors, radius, space } from '../theme';
import { Button, IconButton } from '../ui/Button';
import { Icon } from '../ui/Icon';
import { Divider } from '../ui/Panel';
import { ProgressBar } from '../ui/ProgressBar';
import { Screen } from '../ui/Screen';
import { StatusChip } from '../ui/StatusChip';
import { T } from '../ui/T';
import { FieldMessage, TextField } from '../ui/TextField';

type Step = 'brief' | 'capture' | 'upload' | 'import' | 'importing';

const TIPS = [
  'Walk slowly. A fast turn blurs the picture.',
  'Point at walls and doorways, not at the floor.',
  'Go through every doorway zombies should use.',
  'Finish back where you started, looking the same way.',
];

/**
 * Five megabits a second: plenty for the mapping pipeline, which works on
 * frames 960 pixels wide, and it keeps a 40-second clip near 25 MB, under
 * the 50 MB a file may be on Supabase's free plan.
 */
const SCAN_BITRATE = 5_000_000;

/** Minutes and seconds. */
export const mmss = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;

/** A phone height people can check against themselves. */
function heightError(text: string): string | null {
  const v = parseFloat(text.replace(',', '.'));
  if (!(v >= 0.6 && v <= 2.0)) return 'Between 0.6 and 2.0 metres.';
  return null;
}

/**
 * Scanning a building: a short briefing, the walk itself, then the upload.
 *
 * The walk is filmed sideways, like the game is played. What makes a good
 * scan is said before it starts and kept on screen while it runs, because a
 * bad scan costs a second walk round the building.
 */
export function ScanScreen() {
  const setPhase = useStore((s) => s.setPhase);
  const insets = useSafeAreaInsets();
  const { width, height } = useWindowDimensions();
  const landscape = width > height;
  // Scanning needs the camera and nothing else, so only the camera is asked for, when Start is pressed.
  const [cameraOk, setCameraOk] = useState(true);

  const [step, setStep] = useState<Step>('brief');
  const [name, setName] = useState('');
  const [phoneHeight, setPhoneHeight] = useState('1.35');
  const [rec, setRec] = useState<RecorderState>({ recording: false, elapsedS: 0, clips: 0, steps: 0, turningFast: false });
  const [clips, setClips] = useState<Clip[]>([]);
  const [progress, setProgress] = useState<UploadProgress>({ done: 0, total: 0 });
  const [error, setError] = useState<string | null>(null);
  const [tip, setTip] = useState(0);

  // Importing a capture from a scanning app instead of filming.
  const [picked, setPicked] = useState<PickedCapture | null>(null);
  const [sent, setSent] = useState(0);
  const importing = useRef<ImportState>({});

  const camera = useRef<CameraView | null>(null);
  const recorder = useRef<ScanRecorder | null>(null);
  const upload = useRef<UploadState>({ sent: 0 });
  if (!recorder.current) recorder.current = new ScanRecorder(() => camera.current, setRec);

  useLandscape(step === 'capture');
  useStayAwake('scan');
  useEffect(() => () => { void recorder.current?.cancel(); }, []);
  useEffect(() => {
    if (step !== 'capture') return;
    const id = setInterval(() => setTip((t) => (t + 1) % TIPS.length), 6000);
    return () => clearInterval(id);
  }, [step]);

  const send = useCallback(async (recorded: Clip[]) => {
    setStep('upload'); setError(null);
    const token = await accessToken();
    if (!token) { setError('You are signed out. Sign in again from My maps; this scan is kept until you leave this screen.'); return; }
    try {
      await uploadScan(token, { name: name.trim(), phoneHeightM: parseFloat(phoneHeight.replace(',', '.')) }, recorded, upload.current, setProgress);
      setPhase('maps');
    } catch (e) {
      setError((e as Error).message);
    }
  }, [name, phoneHeight, setPhase]);

  const sendCapture = useCallback(async () => {
    if (!picked) return;
    setStep('importing'); setError(null);
    const token = await accessToken();
    if (!token) { setError('You are signed out. Sign in again from My maps, then import the capture.'); return; }
    try {
      await uploadCapture(token, name.trim(), picked, importing.current, (done) => setSent(done));
      setPhase('maps');
    } catch (e) {
      setError((e as Error).message);
    }
  }, [name, picked, setPhase]);

  const finish = useCallback(async () => {
    const recorded = await recorder.current!.finish();
    setClips(recorded);
    if (recorded.length === 0) { setError('Nothing was recorded. Check that the camera is allowed, then try again.'); setStep('brief'); return; }
    await send(recorded);
  }, [send]);

  // The scan stops itself at the longest length.
  const full = rec.recording === false && step === 'capture' && rec.elapsedS >= MAX_SCAN_S - 1;
  useEffect(() => { if (full) void finish(); }, [full, finish]);

  // ---------------------------------------------------------------- briefing
  if (step === 'brief') {
    const hErr = heightError(phoneHeight);
    return (
      <Screen backdrop scroll contentStyle={{ paddingTop: space[2], paddingBottom: space[5], gap: space[4] }} testID="scan-brief">
        <View style={{ flexDirection: 'row', alignItems: 'center', marginHorizontal: -space[2], gap: space[1] }}>
          <IconButton icon="back" label="Back" tone="tertiary" onPress={() => setPhase('maps')} testID="back-top" />
          <T v="headingM" accessibilityRole="header" style={{ flex: 1 }}>Scan a building</T>
        </View>
        <T v="body" c={colors.textSecondary}>
          You will walk through the place filming it. FortIRL turns the video into a map: walls, doorways, and what your phone needs to find itself inside.
        </T>
        <View style={{ gap: space[2] }}>
          {['Turn the lights on, and leave doors open.', ...TIPS, `Up to ${MAX_SCAN_S / 60} minutes. A flat takes about two.`].map((line) => (
            <View key={line} style={{ flexDirection: 'row', gap: space[2], alignItems: 'flex-start' }}>
              <View style={{ paddingTop: 3 }}><Icon name="check" size={16} color={colors.brand.amber} /></View>
              <T v="body" style={{ flex: 1 }}>{line}</T>
            </View>
          ))}
        </View>
        <TextField label="Name of this map" value={name} onChangeText={setName} placeholder="Home, ground floor" maxLength={60} returnKeyType="done" testID="scan-name" />
        <TextField label="How high you hold the phone (m)" value={phoneHeight} onChangeText={setPhoneHeight} keyboardType="decimal-pad" mono
          error={phoneHeight && hErr ? hErr : null} testID="scan-height"
          hint="From the floor to the phone while you film. Chest height is about 1.3 m for most adults. This is what gives the map its real size, so keep to it as you walk." />
        {error ? <FieldMessage tone="error" text={error} testID="scan-error" /> : null}
        {!cameraOk ? <FieldMessage tone="error" text="The camera is not allowed. Allow it for FortIRL in Settings." /> : null}
        <Button label="Start scanning" variant="primary" icon="scan" disabled={!name.trim() || !!hErr}
          onPress={async () => {
            setError(null);
            const allowed = Platform.OS === 'web' || (await Camera.requestCameraPermissionsAsync().catch(() => null))?.status === 'granted';
            setCameraOk(allowed);
            if (!allowed) return;
            upload.current = { sent: 0 };
            setStep('capture');
          }} testID="scan-start" />

        <Divider />
        <View style={{ gap: space[2] }}>
          <T v="overline" c={colors.textSecondary}>Scanned it with LiDAR already?</T>
          <T v="caption" c={colors.textSecondary}>
            A capture from a LiDAR scanning app can be imported instead. It knows the building's real size, so nothing has to be guessed.
          </T>
          <Button label="Import a capture" size="md" icon="map" onPress={() => { setError(null); setStep('import'); }} testID="scan-import" />
        </View>
      </Screen>
    );
  }

  // ---------------------------------------------------------------- importing: choose the file
  if (step === 'import') {
    const problem = picked ? captureProblem(picked) : null;
    return (
      <Screen backdrop scroll contentStyle={{ paddingTop: space[2], paddingBottom: space[5], gap: space[4] }} testID="scan-import-screen">
        <View style={{ flexDirection: 'row', alignItems: 'center', marginHorizontal: -space[2], gap: space[1] }}>
          <IconButton icon="back" label="Back" tone="tertiary" onPress={() => { setError(null); setStep('brief'); }} testID="back-top" />
          <T v="headingM" accessibilityRole="header" style={{ flex: 1 }}>Import a capture</T>
        </View>
        <T v="body" c={colors.textSecondary}>
          Export the capture from the scanning app as a zip that includes its pictures and where the camera was for each one.
        </T>
        <View style={{ gap: space[2] }}>
          {['Polycam: export "Raw data".', '3D Scanner App: export "All data".', 'A 3D model on its own (OBJ, USDZ, PLY) will not do: the map needs the pictures to recognise the place during a match.'].map((line, i) => (
            <View key={line} style={{ flexDirection: 'row', gap: space[2], alignItems: 'flex-start' }}>
              <View style={{ paddingTop: 3 }}><Icon name={i < 2 ? 'check' : 'info'} size={16} color={i < 2 ? colors.brand.amber : colors.textSecondary} /></View>
              <T v="body" style={{ flex: 1 }}>{line}</T>
            </View>
          ))}
        </View>
        <TextField label="Name of this map" value={name} onChangeText={setName} placeholder="Home, ground floor" maxLength={60} returnKeyType="done" testID="scan-name" />
        <Button label={picked ? 'Choose a different file' : 'Choose the zip'} icon="map"
          onPress={async () => { setError(null); try { const c = await pickCapture(); if (c) { setPicked(c); importing.current = {}; } } catch { setError('The file could not be opened.'); } }}
          testID="capture-pick" />
        {picked ? (
          <View style={{ gap: space[1] }} testID="capture-picked">
            <T v="label" numberOfLines={1}>{picked.name}</T>
            <T v="caption" c={colors.textSecondary}>{sizeText(picked.bytes)}</T>
          </View>
        ) : null}
        {problem ? <FieldMessage tone="error" text={problem} testID="capture-problem" /> : null}
        {error ? <FieldMessage tone="error" text={error} testID="scan-error" /> : null}
        <Button label="Upload and build the map" variant="primary" disabled={!name.trim() || !picked || !!problem}
          onPress={() => { void sendCapture(); }} testID="capture-send" />
      </Screen>
    );
  }

  // ---------------------------------------------------------------- importing: sending it
  if (step === 'importing') {
    const total = picked?.bytes ?? 0;
    return (
      <Screen backdrop contentStyle={{ justifyContent: 'center', gap: space[4], flexGrow: 1 }} testID="scan-importing">
        <T v="headingM" accessibilityRole="header">{error ? 'The upload stopped' : 'Uploading your capture'}</T>
        <ProgressBar value={total ? sent / total : 0} height={8} accessibilityLabel="Upload progress" testID="upload-bar" />
        <T v="body" c={colors.textSecondary} testID="upload-count">{`${sizeText(sent)} of ${sizeText(total)}`}</T>
        {error ? (
          <>
            <FieldMessage tone="error" text={error} testID="scan-error" />
            <Button label="Try again" variant="primary" icon="retry" onPress={() => { void sendCapture(); }} testID="upload-retry" />
            <Button label="Choose a different file" onPress={() => { setError(null); setStep('import'); }} testID="upload-back" />
          </>
        ) : <T v="caption" c={colors.textSecondary}>Keep the app open. Building the map starts as soon as this finishes.</T>}
      </Screen>
    );
  }

  // ---------------------------------------------------------------- uploading
  if (step === 'upload') {
    const frac = progress.total ? progress.done / progress.total : 0;
    return (
      <Screen backdrop contentStyle={{ justifyContent: 'center', gap: space[4], flexGrow: 1 }} testID="scan-upload">
        <T v="headingM" accessibilityRole="header">{error ? 'The upload stopped' : 'Uploading your scan'}</T>
        <ProgressBar value={frac} height={8} accessibilityLabel="Upload progress" testID="upload-bar" />
        <T v="body" c={colors.textSecondary} testID="upload-count">
          {progress.total ? `${Math.ceil(progress.done / 2)} of ${progress.total / 2} clips sent` : 'Getting ready'}
        </T>
        {error ? (
          <>
            <FieldMessage tone="error" text={error} testID="scan-error" />
            <Button label="Try again" variant="primary" icon="retry" onPress={() => { void send(clips); }} testID="upload-retry" />
            <Button label="Throw this scan away" onPress={() => setPhase('maps')} testID="upload-discard" />
          </>
        ) : <T v="caption" c={colors.textSecondary}>Keep the app open. Building the map starts as soon as this finishes, and takes a few minutes.</T>}
      </Screen>
    );
  }

  // ---------------------------------------------------------------- the walk
  const left = MAX_SCAN_S - rec.elapsedS;
  const canFinish = rec.recording && rec.elapsedS >= MIN_SCAN_S;
  return (
    <View style={styles.root} testID="scan-capture">
      {cameraOk ? <CameraView ref={camera} style={StyleSheet.absoluteFill} facing="back" mode="video" mute videoQuality="720p" videoBitrate={SCAN_BITRATE} /> : null}
      {!landscape ? (
        <View style={[StyleSheet.absoluteFill, styles.turn]}>
          <Icon name="rotate" size={44} color={colors.textPrimary} />
          <T v="headingM" center>Turn your phone sideways</T>
          <T v="body" c={colors.textSecondary} center>The scan is filmed the way the game is played.</T>
          <Button label="Cancel" onPress={() => { void recorder.current?.cancel(); setStep('brief'); }} testID="scan-cancel" />
        </View>
      ) : (
        <View style={[StyleSheet.absoluteFill, { paddingTop: insets.top + space[3], paddingBottom: insets.bottom + space[3], paddingLeft: insets.left + space[4], paddingRight: insets.right + space[4] }]}
          pointerEvents="box-none">
          <View style={styles.topRow} pointerEvents="box-none">
            <View style={styles.plate}>
              <View style={[styles.dot, !rec.recording && { backgroundColor: colors.textMuted }]} />
              <T v="hudValue" testID="scan-time">{mmss(rec.elapsedS)}</T>
              <T v="hudSecondary" c={colors.textSecondary} testID="scan-clips">{rec.recording ? `clip ${rec.clips}` : 'ready'}</T>
            </View>
            {rec.turningFast ? <StatusChip hud icon="warning" label="Slower" tone="warn" testID="scan-slow" /> : null}
            {rec.recording && left < 45 ? <StatusChip hud label={`${Math.max(0, Math.ceil(left))} s left`} tone="warn" /> : null}
          </View>

          <View style={{ flex: 1 }} pointerEvents="none" />

          <View style={styles.bottomRow} pointerEvents="box-none">
            <View style={[styles.plate, { flex: 1 }]}>
              <Icon name="info" size={18} color={colors.textSecondary} />
              <T v="hudSecondary" numberOfLines={2} style={{ flex: 1 }} testID="scan-tip">
                {rec.stoppedEarly ? (rec.clips > 0 ? 'The camera stopped recording. Finish to use what you filmed, or start again.' : 'The camera would not record. Close other apps using it, then start again.')
                  : !rec.recording ? 'Stand where the squad will start. Press Start, then walk.'
                  : rec.elapsedS < MIN_SCAN_S ? `Keep going. At least ${MIN_SCAN_S} seconds.` : TIPS[tip]}
              </T>
            </View>
            {rec.recording ? (
              <>
                <Button label="Cancel" size="md" onPress={() => { void recorder.current?.cancel(); setStep('brief'); }} testID="scan-cancel" />
                <Button label="Finish" size="md" variant="primary" icon="check" disabled={!canFinish} onPress={() => { void finish(); }} testID="scan-finish" />
              </>
            ) : rec.stoppedEarly && rec.clips > 0 ? (
              <>
                <Button label="Start again" size="md" onPress={() => recorder.current?.start()} testID="scan-record" />
                <Button label="Finish" size="md" variant="primary" icon="check" onPress={() => { void finish(); }} testID="scan-finish" />
              </>
            ) : (
              <>
                <Button label="Back" size="md" onPress={() => setStep('brief')} testID="scan-cancel" />
                <Button label="Start" size="md" variant="primary" onPress={() => recorder.current?.start()} testID="scan-record" />
              </>
            )}
          </View>
        </View>
      )}
    </View>
  );
}

/** For the scan's clip length to be shown in the docs and tests without importing the recorder. */
export const SCAN_CLIP_S = CLIP_S;

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.background },
  turn: { alignItems: 'center', justifyContent: 'center', gap: space[3], padding: space[6], backgroundColor: alpha(colors.background, 0.92) },
  topRow: { flexDirection: 'row', alignItems: 'center', gap: space[3] },
  bottomRow: { flexDirection: 'row', alignItems: 'center', gap: space[3] },
  plate: {
    flexDirection: 'row', alignItems: 'center', gap: space[2], minHeight: 44, paddingHorizontal: space[3],
    backgroundColor: alpha(colors.background, 0.82), borderRadius: radius.sm,
  },
  dot: { width: 12, height: 12, borderRadius: 6, backgroundColor: colors.status.danger },
});
