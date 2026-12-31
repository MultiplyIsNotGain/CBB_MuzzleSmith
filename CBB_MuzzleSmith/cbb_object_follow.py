"""CBB MuzzleSmith - follows a known 3D object through a shot, from a pose you made. NumPy only.

Small patches on the object are matched from the frame before and from the posed frame, then one 3D pose is fitted to
them all, ignoring the odd ones out. Runs as its own program so Nuke stays usable:  python cbb_object_follow.py job.json
It prints one line per frame: {"f": frame, "R": 3x3, "t": [x, y, z], "n": spots that agree, "e": typical miss in pixels}.
Inside: camera at 0, x right, y down, z forward, y counted from the top."""
import json
import struct
import sys

import numpy as np

D = np.diag([1., -1., -1.])
BIG = 500.                      # how long the object may be in the picture, in pixels, before a smaller copy is used


def rot(r):
    a = np.linalg.norm(r)
    if a < 1e-12: return np.eye(3)
    k = np.asarray(r) / a; K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * K @ K


def unrot(R):
    c = np.clip((np.trace(R) - 1) / 2, -1, 1); a = np.arccos(c); v = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
    if a < 1e-7: return v / 2
    if np.pi - a < 1e-4: w, U = np.linalg.eigh(R); return U[:, 2] * a
    return v * a / (2 * np.sin(a))


def grey(path, want="r"):
    """One channel of an uncompressed half float EXR."""
    b = open(path, "rb").read(); i, at = 8, {}
    while b[i]:
        j = b.index(0, i); k = b.index(0, j + 1); n = struct.unpack("<i", b[k + 1:k + 5])[0]; at[b[i:j].decode()] = b[k + 5:k + 5 + n]; i = k + 5 + n
    i += 1; names, q, c = [], 0, at["channels"]
    while c[q]: j = c.index(0, q); names.append((c[q:j].decode().split(".")[-1].lower(), struct.unpack("<i", c[j + 1:j + 5])[0])); q = j + 17
    if at["compression"][0] or any(t != 1 for _, t in names): raise RuntimeError("The plate was not saved the way the tracker needs.")
    x0, y0, x1, y1 = struct.unpack("<4i", at["dataWindow"]); X0, Y0, X1, Y1 = struct.unpack("<4i", at["displayWindow"]); w, h, n = x1 - x0 + 1, y1 - y0 + 1, len(names)
    k = [m[0][0] for m in names].index(want); out = np.zeros((Y1 - Y0 + 1, X1 - X0 + 1), np.float32)
    for o in np.frombuffer(b, "<u8", h, i):
        o = int(o); y = struct.unpack("<i", b[o:o + 4])[0] - Y0
        if 0 <= y < len(out):
            row = np.frombuffer(b, "<f2", w * n, o + 8).reshape(n, w)[k]; a0, a1 = max(x0, X0), min(x1, X1) + 1; out[y, a0 - X0:a1 - X0] = row[a0 - x0:a1 - x0]
    return np.nan_to_num(out, nan=0., posinf=0., neginf=0.)


def blur(a, s):
    r = int(3 * s + 1); k = np.exp(-.5 * (np.arange(-r, r + 1) / s) ** 2); k = (k / k.sum()).astype(np.float32)
    for ax in (0, 1):
        p = [(0, 0), (0, 0)]; p[ax] = (r, r); b = np.pad(a, p, mode="edge"); n = a.shape[ax]
        a = sum(w * (b[i:i + n] if ax == 0 else b[:, i:i + n]) for i, w in enumerate(k))
    return a


def haze(a, s, q=4):
    """A wide blur, worked out on a copy q times smaller: it looks the same and takes a fraction of the time."""
    h, w = a.shape; H, W = -(-h // q), -(-w // q); b = blur(np.pad(a, ((0, H * q - h), (0, W * q - w)), mode="edge").reshape(H, q, W, q).mean((1, 3)), s / q)
    for ax, n in ((0, h), (1, w)):
        x = np.clip((np.arange(n) + .5) / q - .5, 0, b.shape[ax] - 1.001); i = x.astype(int); f = (x - i).astype(np.float32); f = f[:, None] if ax == 0 else f; b = np.take(b, i, ax) * (1 - f) + np.take(b, i + 1, ax) * f
    return b


def sample(a, x, y):
    x = np.clip(x, 0, a.shape[1] - 1.01); y = np.clip(y, 0, a.shape[0] - 1.01); i, j = x.astype(int), y.astype(int); p, q = x - i, y - j
    return (a[j, i] * (1 - p) + a[j, i + 1] * p) * (1 - q) + (a[j + 1, i] * (1 - p) + a[j + 1, i + 1] * p) * q


def lm(fun, p, steps):
    p = np.array(p, float); lam = 1e-3; r = fun(p); c = (r * r).sum()
    for _ in range(steps):
        J = np.empty((len(r), len(p)))
        for i in range(len(p)): h = 1e-6 * max(1, abs(p[i])); q = p.copy(); q[i] += h; J[:, i] = (fun(q) - r) / h
        A = J.T @ J; g = J.T @ r
        for _ in range(12):
            d = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-12), -g); r2 = fun(p + d); c2 = (r2 * r2).sum()
            if c2 < c: break
            lam *= 5
        else: return p
        done = c - c2 < 1e-9 * c; p, r, c, lam = p + d, r2, c2, max(lam / 5, 1e-9)
        if done: break
    return p


class Shot:
    pull = .5                       # how much the pins count when snapping
    def __init__(self, job):
        self.job = job; self.T = np.array(job["tris"]); V = np.array(job["points"], float); c = V @ np.array(job["R"]).T + job["t"]; uv = c[:, :2] / np.maximum(-c[:, 2:], 1e-3) * job["f"]
        self.small = q = int(max(1, min(4, round(np.ptp(uv, axis=0).max() / BIG)))); self.W, self.H = -(-job["w"] // q), -(-job["h"] // q)       # a gun that fills the picture is followed on a smaller copy of it: just as steady, and many times faster
        self.F = np.array([job["f"], job["f"] * job["a"]]) / q; self.C = np.array([job["w"] / 2 / q - .5, job["h"] / 2 / q - .5]); self.k = 85. / np.ptp(V, axis=0).max(); self.base = np.array(job["base"], float); self.V = V * self.k @ self.base.T @ D; self.seen, self.mask = {}, {}; self.lines = self.edges()

    def inward(self, R, t): return np.r_[unrot(D @ np.array(R) @ self.base.T @ D), D @ np.array(t) * self.k]
    def outward(self, P): return (D @ rot(P[:3]) @ D @ self.base).tolist(), (D @ P[3:6] / self.k).tolist()
    def cam(self, P, X): return X @ rot(P[:3]).T + P[3:6]
    def project(self, P, X): c = self.cam(P, X); return c[:, :2] / np.maximum(c[:, 2:3], 1e-3) * self.F + self.C

    def plate(self, f, want="r"):
        a = grey(self.job["frames"] % f, want); q = self.small
        if q == 1: return a
        a = np.pad(a, ((0, self.H * q - a.shape[0]), (0, self.W * q - a.shape[1])), mode="edge"); return a.reshape(self.H, q, self.W, q).mean((1, 3))

    def img(self, f, P=None):
        """Blurred copies, sharp to soft, of just the part around the object, and where that part starts."""
        if f not in self.seen:
            uv = self.project(P, self.V); a = np.clip(uv.min(0) - 110, 0, (self.W - 64, self.H - 64)).astype(int); b = np.clip(uv.max(0) + 110, a + 64, (self.W, self.H)).astype(int)
            g = np.clip(self.plate(f)[a[1]:b[1], a[0]:b[0]], 0, 1.5) * 255; self.seen[f] = [blur(g, s) for s in (.8, 2, 5)], a.astype(float); self.mask[f] = np.clip(self.plate(f, "g")[a[1]:b[1], a[0]:b[0]], 0, 1) if self.job.get("matte") else None
        return self.seen[f]

    def raster(self, P, o, shape):
        """Which triangle covers each pixel, nearest first."""
        H, W = shape; c = self.cam(P, self.V); uv = self.project(P, self.V) - o; z = np.full((H, W), np.inf); who = np.full((H, W), -1)
        for k, t in enumerate(self.T):
            a, b, d = uv[t]
            if (c[t, 2] < 1).any(): continue
            x0, y0 = np.maximum(np.floor(uv[t].min(0)), 0).astype(int); x1, y1 = np.minimum(np.ceil(uv[t].max(0)) + 1, (W, H)).astype(int); den = (b[0] - a[0]) * (d[1] - a[1]) - (d[0] - a[0]) * (b[1] - a[1])
            if x1 <= x0 or y1 <= y0 or abs(den) < 1e-6: continue
            X, Y = np.meshgrid(np.arange(x0, x1), np.arange(y0, y1)); u = ((X - a[0]) * (d[1] - a[1]) - (d[0] - a[0]) * (Y - a[1])) / den; v = ((b[0] - a[0]) * (Y - a[1]) - (X - a[0]) * (b[1] - a[1])) / den
            iz = (1 - u - v) / c[t[0], 2] + u / c[t[1], 2] + v / c[t[2], 2]; m = (u >= 0) & (v >= 0) & (u + v <= 1) & (iz > 0); zz = np.where(m, 1 / np.where(m, iz, 1), np.inf)
            s = z[y0:y1, x0:x1]; n = zz < s; s[n] = zz[n]; who[y0:y1, x0:x1][n] = k
        return z, who

    def choose(self, f, P, n=160, gap=9):
        """Good spots to follow on the object: corners, spread out, with their place and facing in 3D."""
        L, o = self.img(f, P); a = L[0]; z, who = self.raster(P, o, a.shape); gy, gx = np.gradient(a); xx, yy, xy = blur(gx * gx, 4), blur(gy * gy, 4), blur(gx * gy, 4)
        s = (xx + yy) / 2 - np.sqrt(((xx - yy) / 2) ** 2 + xy ** 2); s[who < 0] = 0
        if self.mask[f] is not None: s = np.where(self.mask[f] > .1, s * self.mask[f], 0)      # only follow detail the matte allows, and prefer where it is white
        s[:14] = s[-14:] = 0; s[:, :14] = s[:, -14:] = 0; out = []
        for _ in range(n):
            j, i = np.unravel_index(s.argmax(), s.shape)
            if s[j, i] < 1.: break
            out.append((i, j)); s[max(0, j - gap):j + gap + 1, max(0, i - gap):i + gap + 1] = 0
        if len(out) < 6: return None
        ij = np.array(out); uv = ij + o; d = z[ij[:, 1], ij[:, 0]]; t = self.T[who[ij[:, 1], ij[:, 0]]]; ray = np.c_[(uv - self.C) / self.F, np.ones(len(uv))]; V = self.V
        N = np.cross(V[t[:, 1]] - V[t[:, 0]], V[t[:, 2]] - V[t[:, 0]]); N /= np.linalg.norm(N, axis=1)[:, None] + 1e-12
        return dict(f=f, P=np.array(P), uv=uv, X=(ray * d[:, None] - P[3:6]) @ rot(P[:3]), N=N)

    def match(self, src, f, P, level, reach):
        """Where each spot has gone in frame f, starting from pose P."""
        k = (1, 1.6, 3)[level]; g = G * k; uv, X = src["uv"], src["X"]; R0 = rot(src["P"][:3]); n = src["N"] @ R0.T; c0 = self.cam(src["P"], X); h = (n * c0).sum(1)
        def over(off):                                          # carry the patch over as the flat piece of object it sits on
            ray = np.c_[(uv + off - self.C) / self.F, np.ones(len(uv))]; de = (n * ray).sum(1); de = np.where(np.abs(de) < .15, np.where(de < 0, -.15, .15), de)
            return self.project(P, (ray * np.clip(h / de, c0[:, 2] * .97, c0[:, 2] * 1.03)[:, None] - src["P"][3:6]) @ R0)
        o = self.project(P, X); A = np.stack([(over(np.array([3., 0])) - o) / 3, (over(np.array([0, 3.])) - o) / 3], -1); A = np.where(np.isfinite(A), A, np.eye(2))
        (La, oa), (Lb, ob) = self.img(src["f"]), self.img(f, P); a, b = La[level], Lb[level]; q = o[:, None] + np.einsum("nij,gj->ngi", A, g) - ob; ua = uv - oa
        s = sample(a, ua[:, None, 0] + g[:, 0], ua[:, None, 1] + g[:, 1]); s = s - s.mean(1, keepdims=True); ref = s / (np.sqrt((s ** 2).mean(1)) + 1.5)[:, None]; d = np.zeros_like(o)
        def look(d):
            t = sample(b, q[..., 0] + d[:, None, 0], q[..., 1] + d[:, None, 1]); t = t - t.mean(1, keepdims=True); return t / (np.sqrt((t ** 2).mean(1)) + 1.5)[:, None]
        for _ in range(12):
            gx = (look(d + (1, 0)) - look(d - (1, 0))) / 2; gy = (look(d + (0, 1)) - look(d - (0, 1))) / 2; r = ref - look(d); xx, yy, xy = (gx * gx).sum(1) + .05, (gy * gy).sum(1) + .05, (gx * gy).sum(1)
            bx, by = (gx * r).sum(1), (gy * r).sum(1); de = xx * yy - xy * xy; st = np.clip(np.c_[(yy * bx - xy * by) / de, (xx * by - xy * bx) / de], -3 * k, 3 * k); d += st
            if np.abs(st).max() < .02: break
        good = (look(d) * ref).mean(1); at = o + d; l = at - ob; ok = (good > .6) & (np.hypot(*d.T) < reach) & (l > 8).all(1) & (l[:, 0] < b.shape[1] - 9) & (l[:, 1] < b.shape[0] - 9)
        if self.mask[f] is not None:
            i = np.clip(np.round(l).astype(int), 0, (b.shape[1] - 1, b.shape[0] - 1)); m = self.mask[f]; near = np.zeros(len(i))
            for x, y in ((0, 0), (6, 0), (-6, 0), (0, 6), (0, -6)) if not self.job.get("skip") else ((0, 0),): near = np.maximum(near, m[np.clip(i[:, 1] + y, 0, b.shape[0] - 1), np.clip(i[:, 0] + x, 0, b.shape[1] - 1)])
            ok &= near > .1; good = good * near
        return at, np.where(ok, good, 0)

    def fit(self, P, sets, tol=1.5):
        X, at, w = (np.concatenate([s[i] for s in sets]) for i in range(3)); k = w > 0
        if k.sum() < 6: return P, 0, 99.
        X, at, w = X[k], at[k], np.sqrt(w[k])[:, None]; p = np.array(P, float); hold = np.array([20, 20, 20, .4, .4, .1]) * .3; far = lambda p: np.hypot(*(self.project(p, X) - at).T)
        for t in (12, 5, tol):
            for _ in range(4): u = w * (1 / (1 + (far(p) / t) ** 2))[:, None]; p = lm(lambda q: np.r_[((self.project(q, X) - at) * u).ravel(), hold * (q - P)], p, 12)
        e = far(p); return p, int((e < 3).sum()), float(np.median(e[e < 6])) if (e < 6).any() else 99.

    def edges(self):
        """The object's sharp edges, and every edge that could become its outline: [points a, b, faces on each side, sharp]."""
        V, T = self.V, self.T; N = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]); N /= np.linalg.norm(N, axis=1)[:, None] + 1e-12; at = {}
        for k, t in enumerate(T):
            for i, j in ((0, 1), (1, 2), (2, 0)): at.setdefault((min(t[i], t[j]), max(t[i], t[j])), []).append(k)
        return [(a, b, f, len(f) < 2 or N[f[0]] @ N[f[1]] < .5) for (a, b), f in at.items() if len(f) < 2 or N[f[0]] @ N[f[1]] < .985], N

    def outline(self, P, o, shape, gap=4.):
        """Spots along the edges you can see from this pose: place on the object, and which way is across the edge in the picture."""
        E, N = self.lines; c = self.cam(P, self.V); uv = self.project(P, self.V); z, _ = self.raster(P, o, shape); R = rot(P[:3]); X, D2 = [], []
        for a, b, f, sharp in E:
            if c[a, 2] < 1 or c[b, 2] < 1: continue
            front = [(N[k] @ R.T) @ c[a] < 0 for k in f]
            if not (sharp and any(front) or len(front) == 2 and front[0] != front[1]): continue
            d = uv[b] - uv[a]; L = np.hypot(*d)
            if L < 6: continue
            w = np.arange(.5, max(1, int(L / gap))) / max(1, int(L / gap)); q = self.V[a] + (self.V[b] - self.V[a]) * w[:, None]; p = self.project(P, q); dep = self.cam(P, q)[:, 2]; i = np.round(p - o).astype(int); ok = (i > 3).all(1) & (i < np.array(shape[::-1]) - 4).all(1)
            i = np.clip(i, 3, np.array(shape[::-1]) - 4); near = np.max([z[i[:, 1] + y, i[:, 0] + x] for x, y in ((0, 0), (2, 0), (-2, 0), (0, 2), (0, -2))], 0); ok &= dep < near + .4
            X.append(q[ok]); D2.append(np.tile([-d[1] / L, d[0] / L], (ok.sum(), 1)))
        return np.concatenate(X), np.concatenate(D2)

    def likely(self, P):
        """Object or background, from -1 to 1, judged only against what is right next to the outline. Where the two look
        alike, such as a dark gun on a dark sleeve, it says nothing."""
        inside = (self.raster(P, self.at, self.size)[1] >= 0).astype(np.float32); out = 1 - inside; r = 12.; m = self.allow; bi, bo = haze(inside * m, r), haze(out * m, r); n = 0
        for q in self.looks:
            mi, mo = haze(q * inside * m, r) / (bi + 1e-3), haze(q * out * m, r) / (bo + 1e-3); v = (haze(q * q * inside * m, r) / (bi + 1e-3) - mi * mi + haze(q * q * out * m, r) / (bo + 1e-3) - mo * mo) / 2 + .002; n = n + (mi - mo) / v * (q - (mi + mo) / 2)
        return np.tanh(n) * (bi > .02) * (bo > .02) * m

    def rim(self, P):
        """Spots along the outline only, and the way out of the object from each."""
        E, N = self.lines; c = self.cam(P, self.V); R = rot(P[:3]).T; keep = []
        for a, b, f, _ in E:
            s = [(N[k] @ R) @ c[a] < 0 for k in f]
            if len(s) == 1 or len(s) == 2 and s[0] != s[1]: keep.append((a, b, f, True))
        self.lines = keep, N
        try: X, n = self.outline(P, self.at, self.size)
        finally: self.lines = E, N
        who = self.raster(P, self.at, self.size)[1]; q = self.project(P, X) - self.at; way = np.zeros(len(X))
        for s in (1, -1): i = np.clip(np.round(q + n * s * 4).astype(int), 0, np.array(self.size[::-1]) - 1); way[who[i[:, 1], i[:, 0]] < 0] = s
        k = way != 0; return X[k], n[k] * way[k][:, None]

    def settle(self, P, like, px, at, plan):
        """Slide the outline onto the border between object and background, searching less far each time."""
        a = blur(like, 1.); gy, gx = np.gradient(a)
        for reach in plan:
            X, n = self.rim(P); s = np.arange(-reach, reach + .1, .5); q = self.project(P, X) - self.at; x = q[:, None, 0] + n[:, None, 0] * s; y = q[:, None, 1] + n[:, None, 1] * s
            g = -(sample(gx, x, y) * n[:, None, 0] + sample(gy, x, y) * n[:, None, 1]); k = (g * np.exp(-.5 * (s / (.6 * reach)) ** 2)).argmax(1); w = np.clip((g[np.arange(len(k)), k] - .04) / .2, 0, 1) * (np.abs(s[k]) < reach); goal = ((q + self.at + n * s[k][:, None]) * n).sum(1); P0 = P; u = np.sqrt(w); tol = max(1., reach / 4.)
            if (w > 0).sum() < 30: raise RuntimeError("The outline doesn't stand out enough here to snap to. Use pins and the sliders on this frame.")
            off = lambda p: (self.project(p, X) * n).sum(1) - goal
            far = np.hypot(*(self.project(P, px) - at).T); hold = np.repeat(self.pull / (1 + (far / 4) ** 2), 2)      # a pin that disagrees with the outline is let go
            for _ in range(2): v = u / (1 + (off(P) / tol) ** 2); P = lm(lambda p: np.r_[off(p) * v, np.array([12, 12, 12, .3, .3, .06]) * .3 * (p - P0), (self.project(p, px) - at).ravel() * hold], P, 6)
        return P

    def sharp(self, P):
        """How much of the outline has a real edge of the picture lying along it, from 0 to 1. Fair between any two poses."""
        X, n = self.rim(P); q = self.project(P, X) - self.at; best = np.zeros(len(X))
        for s in (-1.5, 0, 1.5): x, y = (q + n * s).T[:, :, None]; best = np.maximum(best, sum((sample(gx, x, y)[:, 0] * n[:, 0] + sample(gy, x, y)[:, 0] * n[:, 1]) ** 2 for gx, gy in self.slopes))
        return float(np.tanh(np.sqrt(best) / .03).mean()) if len(X) else 0.

    def ready(self, f, P):
        """Get frame f's picture ready for judging outlines on."""
        L, self.at = self.img(f, P); self.size = h, w = L[0].shape; x, y = self.at.astype(int); self.allow = 1. if self.mask[f] is None else blur(self.mask[f], 1.)
        self.looks = [blur(L[0], .8) / 255, 2 * blur(self.plate(f, "b")[y:y + h, x:x + w], 1.2)]; self.slopes = [np.gradient(blur(q, .8))[::-1] for q in self.looks]

    def rolled(self, P, l):
        """The pose with the object rolled l degrees about its own length."""
        e = np.zeros(3); e[np.ptp(np.array(self.job["points"]), axis=0).argmax()] = 1; long = D @ self.base @ e; axis = long * ((self.V.min(0) + self.V.max(0)) / 2 @ long)
        Q = rot(P[:3]) @ rot(long * np.radians(l)); return np.r_[unrot(Q), self.cam(P, axis[None])[0] - Q @ axis]

    def mend(self, P, s):
        """The track is drifting off the outline: try to slide it back on, rolled a little each way. Keeps the best, but never
        turns more than 3 degrees in one frame: looking down a barrel, a wrong roll can fit the outline a little better, and the
        object would tip over at once. A real drift is still taken out over a few frames."""
        none = np.zeros((0, 3)), np.zeros((0, 2)); P0 = P
        for l in (0, -12, 12):
            q = self.rolled(P, l)
            try:
                for plan in ((10, 5), (5, 3)): q = self.settle(q, self.likely(q), *none, plan)
            except RuntimeError: continue
            v = self.sharp(q)
            if v > s + .02: P, s = q, v
        d = np.degrees(np.linalg.norm(unrot(rot(P[:3]) @ rot(P0[:3]).T)))
        if d > 3: P = P0 + (P - P0) * 3 / d; s = self.sharp(P)
        return P, s

    def snap(self, f, R, t, pins=(), tell=lambda d: 0):
        """Nudge a nearly right pose until the object's outline sits on the picture's. How far it is rolled about its own
        length is hard to judge by eye, so a wide range of rolls is tried, and the one whose outline lies on real edges wins."""
        P0 = self.inward(R, t); self.ready(f, P0); stuck, done = [], []
        px = np.array([p for p, _ in pins], float).reshape(-1, 3) * self.k @ self.base.T @ D; at = np.array([[a / self.small - .5, (self.job["h"] - b) / self.small - .5] for _, (a, b) in pins], float).reshape(-1, 2)
        def go(P, *plans):
            for plan in plans:
                try: P = self.settle(P, self.likely(P), px, at, plan)
                except RuntimeError as e: stuck.append(e)
                done.append(1); tell({"part": len(done) / 17.})
            return P
        def best(Ps, n):
            out = []
            for q in sorted(Ps, key=lambda q: -self.sharp(q)):
                if all(np.degrees(np.linalg.norm(unrot(rot(q[:3]).T @ rot(o[:3])))) > .7 for o in out): out.append(q)
            return out[:n]
        A = best([go(self.rolled(P0, l), (12, 6)) for l in (-24, -16, -8, 0, 8, 16, 24)], 3)
        if len(stuck) == 7: raise stuck[0]
        A = best([go(p, (10, 5), (5, 3)) for p in A], 2); P = best([go(p, (5, 3), (4, 2)) for p in A], 1)[0]
        roll = np.degrees(unrot(rot(P0[:3]).T @ rot(P[:3])))[np.ptp(self.V, axis=0).argmax()]; R, t = self.outward(P); return {"R": R, "t": t, "roll": round(float(roll), 1), "from": round(100 * self.sharp(P0), 1), "to": round(100 * self.sharp(P), 1)}

    def run(self, start, end, R, t, tell):
        step = 1 if end > start else -1; P = self.inward(R, t); home = self.choose(start, P); vel = np.zeros(6)
        if home is None: raise RuntimeError("There isn't enough detail on the object on frame %d to follow." % start)
        prev = home; self.ready(start, P); held = [self.sharp(P)]; count = []; no = 0
        for f in range(start + step, end + step, step):
            p = P + vel * .7
            for level, reach in ((2, 70), (1, 25), (0, 12)):
                sets = []
                for s, w in ((prev, 1.), (home, 1.5 if level < 2 else .5)): at, g = self.match(s, f, p, level, reach); sets.append((s["X"], at, g * w))
                p, n, e = self.fit(p, sets)
            self.ready(f, p); s = self.sharp(p); hold = float(np.median(held[-15:]))
            if s < .9 * hold:
                if no < 3 or no % 4 == 0: q, v = self.mend(p, s); no = 0 if v > s else no + 1; p, s = q, v      # not helping: only look now and then
                else: no += 1
            if n < 8 and s < .7 * hold: raise RuntimeError("Lost the object on frame %d. Pose it there, then track again." % f)
            if s > .8 * hold: held.append(s)
            count.append(n); weak = s < .8 * hold or n < .3 * np.median(count[-40:])
            vel = p - P; P = p; R, t = self.outward(P); tell({"f": f, "R": R, "t": t, "n": n, "e": round(e * self.small, 2), "weak": bool(weak), "s": round(100 * s)}); prev = self.choose(f, P) or prev
            for k in list(self.seen):
                if k not in (start, f, prev["f"]): del self.seen[k], self.mask[k]


G = np.stack(np.meshgrid(np.arange(-10, 11, 2), np.arange(-10, 11, 2)), -1).reshape(-1, 2).astype(float)
if __name__ == "__main__":
    job = json.load(open(sys.argv[1])); say = lambda d: print(json.dumps(d), flush=True)
    try:
        if job.get("snap"): say(Shot(job).snap(job["start"], job["R"], job["t"], job["pins"], say))
        else: Shot(job).run(job["start"], job["end"], job["R"], job["t"], say); say({"done": 1})
    except Exception as error: say({"error": str(error) or repr(error)})
