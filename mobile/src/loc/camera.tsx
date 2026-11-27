/**
 * The camera, as the positioning loop needs it: the live view behind the HUD,
 * and a way to take one small still from it.
 *
 * Stills are kept small on purpose. The positioning service works on 640
 * pixels, a small JPEG is quick to send on a phone connection, and a
 * full-size photo once a second would stall the preview.
 */
import React, { useCallback, useEffect, useState } from 'react';
import { Platform, StyleSheet } from 'react-native';
import { CameraView } from 'expo-camera';

/** The widest a still needs to be. */
export const FRAME_PX = 640;
/** Picture sizes worth asking a phone for, best first. Anything bigger is wasted. */
const WANTED = ['640x480', '1280x720', '960x720', '1024x768', 'Medium', '1920x1080', 'High'];

let camera: CameraView | null = null;

export interface Frame {
  b64: string; width: number; height: number;
  /**
   * When the picture was taken, on the caller's clock. Taking a still is not
   * instant, and the player keeps walking while it happens, so the moment
   * matters: a still stamped a third of a second late puts a walking player
   * a third of a metre behind where they are.
   */
  at: number;
}

/**
 * One still from the live camera as base64 JPEG, or null if there is no
 * camera right now. `now` is the caller's clock (seconds).
 */
export async function grabFrame(now: () => number): Promise<Frame | null> {
  const cam = camera;
  if (!cam) return null;
  try {
    const asked = now();
    const pic = await cam.takePictureAsync({
      base64: true, quality: 0.5, exif: false, shutterSound: false,
      // A browser hands back whatever the video is; shrink it there. A phone is asked for a small size up front.
      ...(Platform.OS === 'web' ? { scale: webScale() } : {}),
    });
    if (!pic) return null;
    const b64 = pic.base64 ?? (pic.uri?.startsWith('data:') ? pic.uri.slice(pic.uri.indexOf(',') + 1) : null);
    if (!b64) return null;
    // A browser copies the video frame that is on screen the moment it is asked; the time after that goes on making the
    // JPEG. A phone's camera exposes somewhere inside the call, and the middle of it is the best single guess.
    const at = Platform.OS === 'web' ? asked : (asked + now()) / 2;
    return { b64: b64.replace(/^data:image\/\w+;base64,/, ''), width: pic.width, height: pic.height, at };
  } catch {
    return null;                                       // the camera was busy or going away: try again next time
  }
}

function webScale(): number {
  const video = typeof document !== 'undefined' ? document.querySelector('video') : null;
  const w = video?.videoWidth ?? 0;
  return w > FRAME_PX ? FRAME_PX / w : 1;
}

/**
 * The camera view that fills the screen behind everything. Mounting it makes
 * `grabFrame` work; it also sits behind the deploy screen on a scanned map,
 * so the player can be found before the mission starts.
 */
export function LiveCamera() {
  const [size, setSize] = useState<string | undefined>(undefined);
  const [ready, setReady] = useState(false);
  const attach = useCallback((ref: CameraView | null) => { camera = ref; }, []);
  useEffect(() => () => { camera = null; }, []);

  // Once the camera is up, ask which still sizes it offers and settle on a small one.
  useEffect(() => {
    if (!ready || Platform.OS === 'web') return;
    let alive = true;
    void camera?.getAvailablePictureSizesAsync().then((sizes) => {
      const pick = WANTED.find((w) => sizes.includes(w));
      if (alive && pick) setSize(pick);
    }).catch(() => { /* keep the default size */ });
    return () => { alive = false; };
  }, [ready]);

  return <CameraView ref={attach} style={StyleSheet.absoluteFill} facing="back" pictureSize={size} animateShutter={false} onCameraReady={() => setReady(true)} />;
}
