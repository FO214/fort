/**
 * Draws the squad over the camera: a name tag above each teammate, and a
 * tracer for every shot anyone fires.
 *
 * A tag says who it is (their colour, shape and name), how far away, and how
 * they are doing. Behind a wall it is drawn faint rather than hidden: knowing
 * where a friend is matters more than pretending not to.
 */
import React, { useEffect, useRef, useState } from 'react';
import { StyleSheet, View } from 'react-native';
import type { Identity } from '../game/identity';
import { Glide, tagPlace, tracerLine, wallBetween, type ScreenLine } from '../game/squadView';
import { tracking } from '../game/tracking';
import { CAMERA_HFOV_DEG, type Camera } from '../game/zombies';
import type { PlayerSnap } from '../net/types';
import { serverNow, tracers, useStore } from '../store';
import { alpha, colors, radius, space } from '../theme';
import { arDebug } from './ZombieLayer';
import { Icon } from './Icon';
import { PlayerMarker } from './PlayerMarker';
import { ProgressBar } from './ProgressBar';
import { T } from './T';

const FRAME_MS = 33;
const TAG_W = 132;
/** A tag nearer than this to another one above it is pushed down, so two friends in line stay readable. */
const TAG_H = 34;

interface Tag {
  id: string; name: string; identity: Identity; left: number; top: number; dist: number;
  opacity: number; hidden: boolean; st: PlayerSnap['st']; hp: number; bleed: number; reviving: boolean;
}
interface Streak extends ScreenLine { key: number; color: string; opacity: number; mine: boolean }

export function SquadLayer({ width, height, identityOf, nameOf }: {
  width: number; height: number; identityOf: (id: string) => Identity; nameOf: (id: string) => string;
}) {
  const [tags, setTags] = useState<Tag[]>([]);
  const [streaks, setStreaks] = useState<Streak[]>([]);
  const latest = useRef({ width, height, identityOf, nameOf });
  latest.current = { width, height, identityOf, nameOf };

  useEffect(() => {
    let raf = 0, last = 0;
    const glide = new Glide();
    const loop = (ts: number) => {
      raf = requestAnimationFrame(loop);
      if (ts - last < FRAME_MS) return;
      const dt = last ? (ts - last) / 1000 : 0.033;
      last = ts;
      const { width: w, height: h, identityOf: idOf, nameOf: nameFor } = latest.current;
      const pose = tracking.pose();
      const st = useStore.getState();
      const me = st.session?.playerId;
      const outTags: Tag[] = [];
      const outStreaks: Streak[] = [];

      if (pose.heading != null) {
        const cam: Camera = { x: pose.x, y: pose.y, heading: pose.heading, pitch: pose.pitch, width: w, height: h, hfov: CAMERA_HFOV_DEG };
        const walls = st.map?.walls ?? [];
        const seen = new Set<string>();
        for (const p of st.squad) {
          if (p.id === me || !p.on || p.st === 'dead') continue;
          seen.add(p.id);
          const at = glide.move(p.id, p.x, p.y, dt);
          const place = tagPlace(at.x, at.y, cam);
          if (!place) continue;
          const hidden = walls.length > 0 && wallBetween(walls, cam.x, cam.y, at.x, at.y);
          outTags.push({
            id: p.id, name: nameFor(p.id), identity: idOf(p.id), dist: place.dist, hidden,
            left: place.sx - TAG_W / 2, top: Math.max(4, Math.min(h - TAG_H - 4, place.sy - TAG_H)),
            opacity: place.weight * (hidden ? 0.5 : 1),
            st: p.st, hp: p.max > 0 ? p.hp / p.max : 0, bleed: p.bl, reviving: !!p.rb,
          });
        }
        glide.keep(seen);
        // Nearest drawn last, on top. Two tags on the same spot: the farther one steps up out of the way.
        outTags.sort((a, b) => b.dist - a.dist);
        for (let i = 1; i < outTags.length; i++) {
          for (let j = 0; j < i; j++) {
            if (Math.abs(outTags[i].left - outTags[j].left) < TAG_W * 0.8 && Math.abs(outTags[i].top - outTags[j].top) < TAG_H) {
              outTags[j].top = Math.max(4, outTags[i].top - TAG_H - 2);
            }
          }
        }
        for (const t of tracers.live(serverNow())) {
          const line = tracerLine(t, cam);
          if (!line) continue;
          outStreaks.push({ ...line, key: t.key, mine: t.mine, color: t.mine ? colors.brand.amber : idOf(t.by).color, opacity: 1 - t.age * 0.6 });
        }
      }

      arDebug.tags = outTags.map((t) => ({ id: t.id, name: t.name, x: t.left + TAG_W / 2, y: t.top + TAG_H, dist: t.dist, hidden: t.hidden }));
      arDebug.tracers = outStreaks.map((s) => ({ key: s.key, mine: s.mine, x1: s.x1, y1: s.y1, x2: s.x2, y2: s.y2 }));
      setTags((prev) => (prev.length === 0 && outTags.length === 0 ? prev : outTags));
      setStreaks((prev) => (prev.length === 0 && outStreaks.length === 0 ? prev : outStreaks));
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, []);

  return (
    <View style={StyleSheet.absoluteFill} pointerEvents="none" testID="squad-layer">
      {streaks.map((s) => <TracerStreak key={s.key} s={s} />)}
      {tags.map((t) => <NameTag key={t.id} t={t} />)}
    </View>
  );
}

/** A bright core with a soft glow round it, laid along the line from tail to head. */
function TracerStreak({ s }: { s: Streak }) {
  const dx = s.x2 - s.x1, dy = s.y2 - s.y1;
  const length = Math.hypot(dx, dy);
  if (length < 2) return null;
  const thick = s.mine ? 3 : 2.5;
  return (
    <View testID={s.mine ? 'tracer-mine' : 'tracer'} style={{
      position: 'absolute', left: (s.x1 + s.x2) / 2 - length / 2, top: (s.y1 + s.y2) / 2 - thick * 2,
      width: length, height: thick * 4, opacity: s.opacity, justifyContent: 'center',
      transform: [{ rotate: `${Math.atan2(dy, dx)}rad` }],
    }}>
      <View style={{ position: 'absolute', left: 0, right: 0, height: thick * 4, borderRadius: thick * 2, backgroundColor: s.color, opacity: 0.22 }} />
      <View style={{ height: thick, borderRadius: thick, backgroundColor: colors.textPrimary }} />
    </View>
  );
}

function NameTag({ t }: { t: Tag }) {
  const knocked = t.st === 'knocked';
  const tint = knocked ? colors.status.danger : t.hp <= 0.25 ? colors.status.danger : t.hp <= 0.5 ? colors.brand.amber : colors.status.health;
  return (
    <View testID={`tag-${t.name}`} style={[styles.tag, { left: t.left, top: t.top, opacity: t.opacity }]}
      accessibilityLabel={`${t.name}, ${Math.round(t.dist)} metres${knocked ? ', knocked' : ''}${t.hidden ? ', behind a wall' : ''}`}>
      <View style={[styles.plate, knocked && styles.down]}>
        <PlayerMarker identity={t.identity} size={14} numbered={false} />
        <T v="hudSecondary" c={colors.textPrimary} numberOfLines={1} style={styles.name}>{t.name}</T>
        {knocked ? <Icon name="knocked" size={13} color={colors.status.danger} /> : null}
        <T v="hudSecondary" c={colors.textSecondary} style={styles.dist}>{Math.round(t.dist)} m</T>
      </View>
      <ProgressBar value={knocked ? (t.reviving ? 1 : t.bleed) : t.hp} color={knocked && t.reviving ? colors.status.health : tint}
        track={alpha(colors.background, 0.7)} height={3} style={styles.bar} />
      <View style={[styles.stem, { backgroundColor: t.identity.color }]} />
    </View>
  );
}

const styles = StyleSheet.create({
  tag: { position: 'absolute', width: TAG_W, height: TAG_H, alignItems: 'center' },
  plate: {
    flexDirection: 'row', alignItems: 'center', gap: space[1] + 1, height: 22, maxWidth: TAG_W,
    paddingHorizontal: space[2], borderRadius: radius.xs, backgroundColor: alpha(colors.background, 0.86),
    borderWidth: StyleSheet.hairlineWidth, borderColor: alpha(colors.textPrimary, 0.25),
  },
  down: { borderColor: colors.status.danger, borderWidth: 1 },
  name: { flexShrink: 1 },
  dist: { fontVariant: ['tabular-nums'] },
  bar: { width: 56, marginTop: 2 },
  stem: { width: 2, height: 5, marginTop: 1, borderRadius: 1, opacity: 0.9 },
});
