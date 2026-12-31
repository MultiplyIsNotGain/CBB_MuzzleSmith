"""CBB MuzzleSmith - the pin maths. No Nuke and no NumPy in here, so it stays quick while you drag.

The camera sits at 0,0,0 looking down minus z, y up, like Nuke's. A pose is (R, t): a point p of the object
is at R*p + t. A lens is (f, w, h, a): focal length in pixels, picture size and pixel aspect."""
import math


def mul(A, B): return [[sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
def turn(R, p): return [sum(R[i][k] * p[k] for k in range(3)) for i in range(3)]


def about(ax, d):
    c, s = math.cos(d), math.sin(d)
    return {"x": [[1, 0, 0], [0, c, -s], [0, s, c]], "y": [[c, 0, s], [0, 1, 0], [-s, 0, c]], "z": [[c, -s, 0], [s, c, 0], [0, 0, 1]]}[ax]


def from_angles(x, y, z):
    """Nuke's default ZXY order, in degrees."""
    x, y, z = map(math.radians, (x, y, z))
    return mul(about("y", y), mul(about("x", x), about("z", z)))


def to_angles(R, near=(0, 0, 0)):
    """Nuke rotate values, choosing the ones closest to near so the animation never spins the long way round."""
    x = math.asin(max(-1, min(1, -R[1][2])))
    if abs(R[1][2]) < .99999: y, z = math.atan2(R[0][2], R[2][2]), math.atan2(R[1][0], R[1][1])
    else: y, z = math.atan2(-R[2][0], R[0][0]), 0.
    best = None
    for q in ((x, y, z), (math.pi - x, y + math.pi, z + math.pi)):
        q = [math.degrees(a) for a in q]; q = [a + 360 * round((n - a) / 360) for a, n in zip(q, near)]
        far = sum(abs(a - n) for a, n in zip(q, near))
        if best is None or far < best[0]: best = (far, q)
    return best[1]


def see(pose, p, lens):
    f, w, h, a = lens; x, y, z = (u + v for u, v in zip(turn(pose[0], p), pose[1])); z = min(z, -1e-3)
    return w / 2. + f * x / -z, h / 2. + f * a * y / -z


def solve(A, b):
    n = len(b); M = [r[:] + [v] for r, v in zip(A, b)]
    for i in range(n):
        k = max(range(i, n), key=lambda r: abs(M[r][i])); M[i], M[k] = M[k], M[i]
        if abs(M[i][i]) < 1e-14: return [0.] * n
        for r in range(n):
            if r != i:
                q = M[r][i] / M[i][i]; M[r] = [u - q * v for u, v in zip(M[r], M[i])]
    return [M[i][n] / M[i][i] for i in range(n)]


def pull(pose, pins, lens):
    """Move the object so each pin's point lands where the pin is. pins: [(point on the object, (x, y))].

    One pin slides it. Two also roll it and bring it nearer or further. Three or more turn it freely."""
    R, t = pose; f, w, h, a = lens
    if not pins: return pose
    mid = [sum(p[i] for p, _ in pins) / len(pins) for i in range(3)]; c = [u + v for u, v in zip(turn(R, mid), t)]
    if len(pins) == 1:
        (_, (x, y)), z = pins[0], c[2]
        return R, [t[0] + (x - w / 2.) * -z / f - c[0], t[1] + (y - h / 2.) * -z / (f * a) - c[1], t[2]]
    free = 4 if len(pins) == 2 else 6
    def move(q):                                            # slide x, slide y, depth, roll, tip, swing
        Q = mul(about("z", q[3]), R) if free == 4 else mul(about("z", q[3]), mul(about("x", q[4]), mul(about("y", q[5]), R)))
        s = math.exp(max(-2, min(2, q[2]))); z = c[2] * s; k = -c[2]
        g = [(c[0] + q[0] * k) * s, (c[1] + q[1] * k) * s, z]; m = turn(Q, mid)
        return Q, [u - v for u, v in zip(g, m)]
    def off(q):
        P = move(q); r = []
        for p, at in pins: x, y = see(P, p, lens); r += [x - at[0], y - at[1]]
        return r + [.02 * v for v in q[2:]]                 # the faintest pull towards staying put
    q = [0.] * free; r = off(q); cost = sum(v * v for v in r); lam = 1e-3
    for _ in range(40):
        J = []
        for i in range(free):
            e = q[:]; e[i] += 1e-5; J.append([(u - v) / 1e-5 for u, v in zip(off(e), r)])
        A = [[sum(u * v for u, v in zip(J[i], J[j])) for j in range(free)] for i in range(free)]; g = [-sum(u * v for u, v in zip(J[i], r)) for i in range(free)]
        for _ in range(10):
            d = solve([[A[i][j] * (1 + lam * (i == j)) for j in range(free)] for i in range(free)], g)
            e = [u + max(-.4, min(.4, v)) for u, v in zip(q, d)]; s = off(e); new = sum(v * v for v in s)
            if new < cost: break
            lam = max(lam * 6, 1e-6)
        else: break
        small = cost - new < 1e-7 * cost + 1e-9; q, r, cost, lam = e, s, new, lam / 6
        if small: break
    return move(q)


def other_way(pose, mid):
    """The mirror pose: looks nearly the same from here, but tips the opposite way in depth."""
    R, t = pose; c = [u + v for u, v in zip(turn(R, mid), t)]; d = math.sqrt(sum(v * v for v in c)); n = [v / d for v in c]
    col = [[R[i][k] for i in range(3)] for k in range(2)]
    col = [[v - 2 * n[i] * sum(a * b for a, b in zip(q, n)) for i, v in enumerate(q)] for q in col]; x, y = col
    z = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
    Q = [[x[i], y[i], z[i]] for i in range(3)]
    return Q, [u - v for u, v in zip(c, turn(Q, mid))]


def miss(pose, pins, lens):
    """How far the pins are from their places, in pixels: the worst one."""
    return max(math.hypot(x - at[0], y - at[1]) for (x, y), at in ((see(pose, p, lens), at) for p, at in pins))


def settle(pose, pins, lens):
    """pull, but with four or more pins also check the mirror pose, and take it if it clearly fits better."""
    P = pull(pose, pins, lens)
    if len(pins) < 4: return P
    mid = [sum(p[i] for p, _ in pins) / len(pins) for i in range(3)]; Q = pull(other_way(P, mid), pins, lens)
    return Q if miss(Q, pins, lens) * 1.5 + .5 < miss(P, pins, lens) else P


def pick(P, V, T, xy, lens):
    """The place on the object under this spot of the picture, nearest the camera, or None. V, T: its points and triangles."""
    f, w, h, a = lens; R, t = P; dx, dy = (xy[0] - w / 2.) / f, (xy[1] - h / 2.) / (f * a)
    C = [[u + v for u, v in zip(turn(R, p), t)] for p in V]; S = [((c[0] + c[2] * dx), (c[1] + c[2] * dy)) for c in C]; best = None     # sideways miss of the ray at each point
    for i, j, k in T:
        (ax, ay), (bx, by), (cx, cy) = S[i], S[j], S[k]
        u, v, q = bx * cy - by * cx, cx * ay - cy * ax, ax * by - ay * bx; n = u + v + q
        if abs(n) < 1e-12 or not (u >= 0 and v >= 0 and q >= 0 or u <= 0 and v <= 0 and q <= 0): continue
        z = (u * C[i][2] + v * C[j][2] + q * C[k][2]) / n
        if z < -1e-3 and (best is None or z > best[0]): best = z, [(u * V[i][m] + v * V[j][m] + q * V[k][m]) / n for m in range(3)]
    return best and best[1]


def between(P, Q, w):
    """Part of the way from one pose to another, turning the short way."""
    D = mul(Q[0], [list(c) for c in zip(*P[0])]); c = max(-1, min(1, (D[0][0] + D[1][1] + D[2][2] - 1) / 2)); d = math.acos(c); s = math.sin(d)
    t = [u + (v - u) * w for u, v in zip(P[1], Q[1])]
    if d < 1e-7 or s < 1e-6: return (P if w < .5 else Q)[0], t
    x, y, z = ((D[2][1] - D[1][2]) / (2 * s), (D[0][2] - D[2][0]) / (2 * s), (D[1][0] - D[0][1]) / (2 * s)); d *= w; c, s, e = math.cos(d), math.sin(d), 1 - math.cos(d)
    return mul([[c + x * x * e, x * y * e - z * s, x * z * e + y * s], [y * x * e + z * s, c + y * y * e, y * z * e - x * s], [z * x * e - y * s, z * y * e + x * s, c + z * z * e]], P[0]), t
