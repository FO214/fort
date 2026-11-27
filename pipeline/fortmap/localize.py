"""Find where one camera frame was taken on a finished map.

The steps:

1. Shrink the frame to at most 640 px on its long side and find SIFT
   keypoints in it, exactly as the map was built.
2. Match each keypoint's descriptor against the map's landmarks (the 3D
   points in `loc.npz`), keeping only matches that are clearly better than
   the runner-up. If the caller gave a rough position, the landmarks seen
   from near there are tried first; the whole map is the fallback, so a
   wrong hint costs time but not correctness.
3. From the matches, solve for the camera pose that puts the landmarks where
   the keypoints are (PnP inside RANSAC, so that wrong matches are voted
   out), then polish it on the matches that agree.
4. Refuse the answer unless it is believable: enough agreeing matches, the
   camera at a height a hand could hold it, the right way up when the phone
   reported gravity, and standing in or beside walkable space.

A frame from somewhere else produces a handful of chance matches that agree
on no pose, and is refused at step 3 or 4 rather than given a made-up
position.

`sigma_m` is an error estimate for the horizontal position: the pose
uncertainty implied by how well the agreeing matches pin the camera down,
scaled by a factor measured on held-out synthetic frames, plus a floor for
the map's own accuracy.

The camera's field of view matters: with the wrong one every distance comes
out wrong. A phone that knows its field of view sends it. One that does not
(most, for stills) is assumed to frame like the scan did, and wider and
narrower lenses are tried as well: the right one makes the most matches
agree. A camera facing one flat wall cannot tell a long lens from standing
further back, so the scan's framing stands unless another is clearly
better, and the answer says both which field of view was used and whether
the picture could tell (`fov_sure`). The phone collects the sure figures
and sends their middle value back as a hint from then on.

If a map has been rescaled after it was built (`loc.scale` in map.json is
not 1), the landmark positions are multiplied by that factor on loading, so
answers come out in the rescaled map's coordinates.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

import cv2
import numpy as np
from scipy.optimize import minimize_scalar

from .features import FeatureBackend, get_backend, to_unit_float
from .geometry import distance_to_walls, inside_walls
from .locdb import LocDb

MAX_QUERY_SIDE = 640
MAX_QUERY_FEATURES = 1200
RATIO = 0.8
MIN_MATCHES = 12
MIN_INLIERS = 15
MIN_INLIER_SHARE = 0.12
REPROJECTION_PX = 3.0
HEIGHT_RANGE_M = (0.5, 2.2)
MAX_TILT_FROM_GRAVITY_DEG = 20.0
NEAR_WALKABLE_M = 0.5
SWEEP_FOV_DEG = (50.0, 58.0, 66.0, 74.0, 82.0)
# With no field of view from the phone: the scan's focal length first, then steps of a tenth either side of it,
# out to a field of view about two thirds and one and a half times the scan's.
FOCAL_TRIES = tuple(1.1 ** k for k in (0, -1, 1, -2, 2, -3, 3, -4, 4, -5, 5))
FOCAL_CLEARLY_BETTER = 1.03    # another focal length must win this many times the matches to replace the expected one
FOCAL_TUNE_SPAN = 0.06         # the chosen focal length is then tuned within this share either side
SIGMA_SCALE = 3.0              # measured: formal uncertainty understates the real error by about this much
SIGMA_FLOOR_M = 0.02
BRUTE_FORCE_LIMIT = 30_000     # landmark subsets up to this size are matched exactly


@dataclass
class LocResult:
    ok: bool
    reason: Optional[str] = None
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    heading_deg: float = 0.0
    pitch_deg: float = 0.0
    inliers: int = 0
    matches: int = 0
    sigma_m: float = 0.0
    fov_h_deg: float = 0.0        # the horizontal field of view the answer was worked out with
    fov_estimated: bool = False   # True when the service worked it out rather than being told
    fov_sure: bool = False        # whether this picture could tell a long lens from standing further back (always, if told)
    timings_ms: dict[str, float] = field(default_factory=dict)


@dataclass
class _Pose:
    R_cw: np.ndarray
    t: np.ndarray
    inliers: np.ndarray           # indices into the match arrays
    focal: float

    @property
    def centre(self) -> np.ndarray:
        return -self.R_cw.T @ self.t


class Localizer:
    """A map loaded and indexed, ready to answer queries."""

    def __init__(self, map_json: dict[str, Any], db: LocDb, backend: Optional[FeatureBackend] = None) -> None:
        self.map = map_json
        self.db = db
        self.backend = backend or get_backend(db.backend)
        self.walls = [tuple(float(v) for v in w) for w in map_json.get("walls", [])]
        self.scale = float((map_json.get("loc") or {}).get("scale", 1.0))
        self.xyz = db.xyz.astype(np.float64) * self.scale
        self.kf_xy = db.kf_xyz[:, :2].astype(np.float64) * self.scale
        self.floor_z = db.floor_z * self.scale
        self.desc = to_unit_float(db.desc)
        cv2.setRNGSeed(0)
        self.index = cv2.flann_Index(self.desc, {"algorithm": 1, "trees": 4})

    @classmethod
    def from_dir(cls, map_dir: Path) -> "Localizer":
        map_dir = Path(map_dir)
        map_json = json.loads((map_dir / "map.json").read_text())
        return cls(map_json, LocDb.load(map_dir / map_json.get("loc", {}).get("db", "loc.npz")))

    # ---- matching ----------------------------------------------------------
    def _landmarks_near(self, prior: dict[str, float]) -> Optional[np.ndarray]:
        """Landmarks seen by scan cameras near the caller's rough position."""
        radius = float(prior.get("radius_m", 8.0)) + 1.0
        near = np.hypot(self.kf_xy[:, 0] - float(prior["x"]), self.kf_xy[:, 1] - float(prior["y"])) <= radius
        if not near.any():
            return None
        seen = np.concatenate([[0], np.cumsum(near[self.db.pt_kf_idx])])
        subset = np.flatnonzero(seen[self.db.pt_kf_ptr[1:]] > seen[self.db.pt_kf_ptr[:-1]])
        return subset if 200 <= len(subset) <= BRUTE_FORCE_LIMIT else None

    def _match(self, q: np.ndarray, subset: Optional[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
        """Indices (query keypoint, landmark) of matches passing the ratio test."""
        if subset is not None:
            sim = q @ self.desc[subset].T
            rows = np.arange(len(q))
            best = sim.argmax(axis=1)
            s1 = sim[rows, best]
            sim[rows, best] = -1.0
            s2 = sim.max(axis=1)
            d1 = np.sqrt(np.maximum(2.0 - 2.0 * s1, 0.0))
            d2 = np.sqrt(np.maximum(2.0 - 2.0 * s2, 0.0))
            landmark = subset[best]
        else:
            idx, dist2 = self.index.knnSearch(q, 2, params={"checks": 96})
            d1, d2 = np.sqrt(dist2[:, 0]), np.sqrt(dist2[:, 1])
            landmark = idx[:, 0]
        keep = np.flatnonzero(d1 < RATIO * d2)
        # Several keypoints may claim one landmark: only the closest keeps it.
        order = keep[np.argsort(d1[keep], kind="stable")]
        _, first = np.unique(landmark[order], return_index=True)
        chosen = order[np.sort(first)]
        return chosen, landmark[chosen]

    # ---- pose --------------------------------------------------------------
    def _camera(self, focal: float, size: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
        K = np.array([[focal, 0.0, size[0] / 2.0], [0.0, focal, size[1] / 2.0], [0.0, 0.0, 1.0]])
        return K, np.array([self.db.radial_k, 0.0, 0.0, 0.0])

    def _polish(self, pts2d: np.ndarray, pts3d: np.ndarray, focal: float, size: tuple[int, int],
                rvec: np.ndarray, tvec: np.ndarray, inl: np.ndarray) -> Optional[_Pose]:
        """Refine a pose on the matches that agree with it, then re-count who agrees. Twice."""
        K, dist = self._camera(focal, size)
        for _ in range(2):
            rvec, tvec = cv2.solvePnPRefineLM(pts3d[inl], pts2d[inl], K, dist, rvec, tvec)
            proj, _ = cv2.projectPoints(pts3d, rvec, tvec, K, dist)
            err = np.linalg.norm(proj.reshape(-1, 2) - pts2d, axis=1)
            depth = (cv2.Rodrigues(rvec)[0] @ pts3d.T + tvec.reshape(3, 1))[2]
            inl = np.flatnonzero((err < REPROJECTION_PX) & (depth > 0))
            if len(inl) < 6:
                return None
        return _Pose(cv2.Rodrigues(rvec)[0], tvec.ravel(), inl, focal)

    def _solve(self, pts2d: np.ndarray, pts3d: np.ndarray, focal: float, size: tuple[int, int]) -> Optional[_Pose]:
        K, dist = self._camera(focal, size)
        cv2.setRNGSeed(0)
        ok, rvec, tvec, inl = cv2.solvePnPRansac(pts3d, pts2d, K, dist, iterationsCount=1500,
                                                 reprojectionError=REPROJECTION_PX, confidence=0.999, flags=cv2.SOLVEPNP_AP3P)
        if not ok or inl is None or len(inl) < 6:
            return None
        return self._polish(pts2d, pts3d, focal, size, rvec, tvec, inl.ravel())

    def _misfit(self, pose: _Pose, pts2d: np.ndarray, pts3d: np.ndarray, size: tuple[int, int], focal: float) -> float:
        """How badly the agreeing matches fit if the focal length were
        `focal`: root-mean-square pixel error after the pose has been
        allowed to adjust to it."""
        obj, img = pts3d[pose.inliers], pts2d[pose.inliers]
        K, dist = self._camera(focal, size)
        rvec, tvec = cv2.solvePnPRefineLM(obj, img, K, dist, cv2.Rodrigues(pose.R_cw)[0], pose.t.reshape(3, 1).copy())
        proj, _ = cv2.projectPoints(obj, rvec, tvec, K, dist)
        return float(np.sqrt(np.mean(np.sum((proj.reshape(-1, 2) - img) ** 2, axis=1))))

    def _tune_focal(self, pose: _Pose, pts2d: np.ndarray, pts3d: np.ndarray, size: tuple[int, int]) -> _Pose:
        """Tune the focal length a little on the agreeing matches: the one
        that lets a pose fit them most tightly. Kept only if the fit really
        is tighter and no match stops agreeing."""
        lo, hi = pose.focal * (1.0 - FOCAL_TUNE_SPAN), pose.focal * (1.0 + FOCAL_TUNE_SPAN)
        found = minimize_scalar(lambda f: self._misfit(pose, pts2d, pts3d, size, float(f)), bounds=(lo, hi), method="bounded",
                                options={"xatol": pose.focal * 0.002, "maxiter": 20})
        focal = float(found.x)
        if not found.success or self._misfit(pose, pts2d, pts3d, size, focal) >= self._misfit(pose, pts2d, pts3d, size, pose.focal):
            return pose
        tuned = self._polish(pts2d, pts3d, focal, size, cv2.Rodrigues(pose.R_cw)[0], pose.t.reshape(3, 1).copy(), pose.inliers)
        return tuned if tuned is not None and len(tuned.inliers) >= len(pose.inliers) else pose

    def _find_focal(self, tries: list[Optional[_Pose]], pts2d: np.ndarray, pts3d: np.ndarray, size: tuple[int, int]) -> tuple[Optional[_Pose], bool]:
        """Nobody said how wide the camera sees. `tries` are the answers got
        by assuming each focal length of FOCAL_TRIES in turn (None where
        there was no answer), the scan's own first.

        The right focal length makes the most matches agree. But a camera
        facing one flat wall cannot tell a long lens from standing further
        back: every focal length then fits about as well. So the scan's own
        is kept unless another is clearly better, and the second value
        returned says whether the picture could tell at all. A caller
        collecting figures to learn a camera's field of view should count
        only the sure ones."""
        got = [p for p in tries if p is not None]
        if not got:
            return None, False
        expected = tries[0]
        winner = max(got, key=lambda p: len(p.inliers))
        if expected is not None and len(winner.inliers) < FOCAL_CLEARLY_BETTER * len(expected.inliers):
            # Nothing beats the scan's own framing clearly. Sure only if it, in turn, clearly beats its neighbours.
            near = [p for p in tries[1:3] if p is not None]
            sure = len(near) == 2 and all(len(expected.inliers) >= FOCAL_CLEARLY_BETTER * len(p.inliers) for p in near)
            return self._tune_focal(expected, pts2d, pts3d, size), sure
        return self._tune_focal(winner, pts2d, pts3d, size), True

    def _sigma(self, pose: _Pose, pts2d: np.ndarray, pts3d: np.ndarray, size: tuple[int, int]) -> float:
        """Horizontal position uncertainty from how tightly the inliers
        constrain the camera (first-order error propagation)."""
        K = np.array([[pose.focal, 0.0, size[0] / 2.0], [0.0, pose.focal, size[1] / 2.0], [0.0, 0.0, 1.0]])
        rvec = cv2.Rodrigues(pose.R_cw)[0]
        tvec = pose.t.reshape(3, 1)
        obj = pts3d[pose.inliers]
        proj, jac = cv2.projectPoints(obj, rvec, tvec, K, None)
        res = (proj.reshape(-1, 2) - pts2d[pose.inliers]).ravel()
        J = jac[:, :6]
        dof = max(1, len(res) - 6)
        noise2 = max(float(res @ res) / dof, 0.5 ** 2)
        try:
            cov = noise2 * np.linalg.inv(J.T @ J)
        except np.linalg.LinAlgError:
            return 99.0

        def centre(p: np.ndarray) -> np.ndarray:
            return -cv2.Rodrigues(p[:3].reshape(3, 1))[0].T @ p[3:]

        p0 = np.concatenate([rvec.ravel(), tvec.ravel()])
        eps = 1e-6
        dC = np.stack([(centre(p0 + eps * e) - centre(p0 - eps * e)) / (2 * eps) for e in np.eye(6)], axis=1)
        cov_c = dC @ cov @ dC.T
        formal = math.sqrt(max(float(cov_c[0, 0] + cov_c[1, 1]), 0.0))
        return math.hypot(SIGMA_SCALE * formal, SIGMA_FLOOR_M)

    def _plausible(self, pose: _Pose, g: Optional[Sequence[float]]) -> bool:
        c = pose.centre
        if not (HEIGHT_RANGE_M[0] <= c[2] - self.floor_z <= HEIGHT_RANGE_M[1]):
            return False
        if g is not None:
            gv = np.asarray(g, dtype=np.float64)
            norm = float(np.linalg.norm(gv))
            if norm > 1e-6:
                down = pose.R_cw.T @ (gv / norm)             # where the phone says "down" is, on the map
                if down[2] > -math.cos(math.radians(MAX_TILT_FROM_GRAVITY_DEG)):
                    return False
        if self.walls:
            xy = c[None, :2]
            if not inside_walls(xy, self.walls)[0] and distance_to_walls(xy, self.walls)[0] > NEAR_WALKABLE_M:
                return False
        return True

    # ---- the query ---------------------------------------------------------
    def localize(self, image: np.ndarray, fov_h_deg: Optional[float] = None, g: Optional[Sequence[float]] = None,
                 prior: Optional[dict[str, float]] = None) -> LocResult:
        t0 = time.perf_counter()
        timings: dict[str, float] = {}
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        scale = MAX_QUERY_SIDE / max(gray.shape[:2])
        if scale < 1.0:
            gray = cv2.resize(gray, (round(gray.shape[1] * scale), round(gray.shape[0] * scale)), interpolation=cv2.INTER_AREA)
        size = (gray.shape[1], gray.shape[0])
        kp, desc = self.backend.extract(gray, MAX_QUERY_FEATURES)
        timings["features"] = (time.perf_counter() - t0) * 1000
        if len(kp) < MIN_MATCHES:
            return LocResult(False, "few_matches", timings_ms=timings)
        q = to_unit_float(desc)
        kp = kp.astype(np.float64)

        told = bool(fov_h_deg and 20.0 <= float(fov_h_deg) <= 150.0)
        expected = False
        if told:
            focals = [size[0] / 2.0 / math.tan(math.radians(float(fov_h_deg)) / 2.0)]
        elif math.isfinite(self.db.focal_ratio) and self.db.focal_ratio > 0:
            # Not told: expect the scan's own framing, and try wider and narrower as well.
            focals = [self.db.focal_ratio * size[0] * k for k in FOCAL_TRIES]
            expected = True
        else:
            focals = [size[0] / 2.0 / math.tan(math.radians(f) / 2.0) for f in SWEEP_FOV_DEG]

        attempts: list[Optional[np.ndarray]] = [None]
        if prior is not None and "x" in prior and "y" in prior:
            near = self._landmarks_near(prior)
            if near is not None:
                attempts.insert(0, near)

        reason = "few_matches"
        n_matches = 0
        for subset in attempts:
            t1 = time.perf_counter()
            qi, li = self._match(q, subset)
            timings["match"] = timings.get("match", 0.0) + (time.perf_counter() - t1) * 1000
            n_matches = max(n_matches, len(qi))
            if len(qi) < MIN_MATCHES:
                continue
            t1 = time.perf_counter()
            pts2d, pts3d = kp[qi], self.xyz[li]
            tries = [self._solve(pts2d, pts3d, f, size) for f in focals]
            best: Optional[_Pose] = None
            sure = told
            if expected:
                best, sure = self._find_focal(tries, pts2d, pts3d, size)
            else:
                got = [p for p in tries if p is not None]
                best = max(got, key=lambda p: len(p.inliers)) if got else None
            timings["pose"] = timings.get("pose", 0.0) + (time.perf_counter() - t1) * 1000
            if best is None or len(best.inliers) < MIN_INLIERS or len(best.inliers) < MIN_INLIER_SHARE * len(qi):
                continue
            if not self._plausible(best, g):
                reason = "implausible"
                continue
            c = best.centre
            forward = best.R_cw.T[:, 2]
            return LocResult(
                ok=True,
                x=float(c[0]), y=float(c[1]), z=float(c[2] - self.floor_z),
                heading_deg=float(math.degrees(math.atan2(forward[0], forward[1])) % 360.0),
                pitch_deg=float(math.degrees(math.asin(max(-1.0, min(1.0, forward[2]))))),
                inliers=int(len(best.inliers)), matches=int(len(qi)),
                sigma_m=float(self._sigma(best, pts2d, pts3d, size)),
                fov_h_deg=float(math.degrees(2.0 * math.atan(size[0] / 2.0 / best.focal))), fov_estimated=not told, fov_sure=bool(sure),
                timings_ms=timings,
            )
        return LocResult(False, reason, matches=n_matches, timings_ms=timings)
