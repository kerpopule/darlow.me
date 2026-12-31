"""Lips that meet when they should (darlow.me, 2026-12-29).

Two outside models listen to the voice. The motion network (Ditto) moves the whole face; its lips often stay a little open on
p, b, m, f and v. callable-lipsync (Callable, Apache-2.0) moves only lips and jaw, and closes them as people do. Here the lip
control points of the first are drawn towards what the second says, in five measures: how far the lips are apart, how wide the
mouth is, and the height of the upper lip, the lower lip and the corners (in widths of the face, from rest).
SEE turns lip control points into these measures, MOVE turns a change of the measures into the most usual change of the points
(both fitted on pictures of invented people, outside/lipmap1.py, lipmap2.py, lipmix.py). A sixth measure says how round the lips
are meant to be (oh, oo, w, sh), learnt from speech with known sounds (outside/moves/ring.py); the second model hardly shows it.
"""
import numpy as np

LIPS = np.isin(np.repeat(np.arange(21), 3), (6, 12, 14, 17, 19, 20))
GAIN = np.array([1.75, 1.6, 1.5, 1.7, 1.0], np.float32)  # the second model's faces move less than real ones do here
SHARE = 0.6
BITE = np.array([0.0, 0.0, -0.04, -0.04, 0.0], np.float32)  # F and V: the upper teeth on the lower lip (outside/lips2)
RING = 0.075  # how much narrower the mouth gets for a round sound, in widths of the face
SEE = np.array([[-0.27597, -0.049322, 0.37079, -0.21818, 0.20462, -0.48294, 0.37382, 0.36248, -0.67737, -0.2741, 1.3017, 0.18554, -0.009323, 1.3953, 0.90551, 0.01823, -2.0136, -1.1503], [0.22884, 0.37001, -0.37674, -0.11182, 0.54047, -0.19887, -0.60032, -2.8602, 0.37959, 0.01079, 2.3755, 1.3189, 0.28578, -0.22174, 0.59772, -0.46239, -1.7495, -3.4321], [-0.050674, 0.38545, 0.32136, 0.061478, -0.13059, -0.30431, 0.24305, -0.34101, 0.11779, -0.035586, -0.96129, -0.17679, 0.1146, 0.11991, -0.30884, -0.14202, 1.1869, -0.023643], [-0.83134, 0.79602, -0.061888, -0.85062, 1.2498, -0.75486, -0.64613, 1.2214, -0.60306, 0.056031, -1.0552, 0.22698, 0.65225, 1.3122, 1.7449, 0.090756, -0.56516, -0.23871], [-0.28435, 0.024398, 0.22435, -0.47413, 0.4197, 0.014325, 0.018019, 1.4255, -0.24399, -0.6404, -1.0427, -0.13668, -0.11105, 0.42366, 0.010659, 0.53136, 0.80979, -0.20072]], np.float32)
MOVE = np.array([[0.010685, -0.0041892, 5.0189e-05, 0.0033418, 0.0066421, 3.4642e-05, 0.065093, -0.016839, -5.4526e-05, -0.096809, -0.024391, 0.021033, -0.088274, 0.45568, -0.16568, -0.1149, -0.17114, -0.040551], [0.00035108, -0.012344, -2.3423e-05, 3.3821e-05, 0.0020686, 1.1599e-05, 0.00082963, -0.11249, 1.0371e-05, 0.019925, 0.0056587, 0.048595, 0.031332, -0.053449, 0.036908, 0.04122, -0.0041486, -0.094333], [0.012706, 0.013954, 4.7161e-05, 0.010506, 0.0025995, -8.4971e-08, 0.0083763, -0.32357, -1.1882e-05, -0.027704, -0.073177, 0.04034, 0.036327, 0.74021, -0.25034, -0.024466, 0.32496, -0.010724], [-0.011367, 0.0042439, -5.2463e-05, -0.0026811, -0.0094168, 0.0001277, -0.06405, -0.025803, -6.1551e-05, 0.11898, -0.049814, 0.0074872, 0.10003, 0.11768, 0.23455, 0.097342, 0.039813, 0.057686], [-0.00032649, -0.0174, -1.1159e-05, -0.0026138, 0.013502, 0.00014539, 0.0097762, 0.15433, 5.4685e-06, -0.12957, 0.07193, 0.0017668, -0.077862, 0.052987, 0.0037471, -0.031092, 0.16928, -0.081471]], np.float32)


def ease(x):
    x = min(max(float(x), 0.0), 1.0)
    return x * x * (3 - 2 * x)


def join(plan, said, rest, gap=0.0, press=0.02, grin=0.0, wide=1.0):
    """plan: the motion, picture by picture. said: n x 7, what the second model says, how round, and how much like F or V. gap: how far the lips are apart in the
    photo. press: how firmly closed lips are pressed; a picture that is drawn from an open mouth needs more (outside/press2.py).
    grin: how much wider than usual the mouth is in the photo; while speaking a big smile relaxes, or the lips cannot meet.
    wide: how much further than planned the mouth opens, for a painter that opens it too little."""
    said = np.asarray(said, np.float32).reshape(-1, 7)
    bite = np.convolve(np.pad(said[:, 6], 1, mode="edge"), (0.25, 0.5, 0.25), "valid")
    ring = np.clip((np.convolve(np.pad(said[:, 5], 1, mode="edge"), (0.25, 0.5, 0.25), "valid") - 0.17) / 0.32, 0, 1)
    for m, c, r, f in zip(plan, said[:, :5], ring, bite):
        now = SEE @ (m["exp"][0, LIPS] - rest[0, LIPS])
        want = SHARE * GAIN * c + (1 - SHARE) * now
        shut = max(ease((0.014 - c[0]) / 0.010), ease((0.004 - now[0]) / 0.014))  # either of the two may close them
        f = ease((f - 0.35) / 0.3)
        shut *= 1 - f
        want[0] = want[0] * (wide if want[0] > 0 else 1.0) - 0.5 * gap
        want[1] -= 0.7 * grin + RING * r
        want[0] += shut * (-press - gap - want[0])
        want += f * (BITE - want)
        m["exp"] = m["exp"].copy()
        m["exp"][0, LIPS] += (want - now) @ MOVE
        m["shut"] = shut
    return plan


def smile(e):
    """LivePortrait's update_delta_new_smile (live_portrait_wrapper.py, MIT), 21 x 3."""
    d = np.zeros((21, 3), np.float32)
    for i, k, v in ((20, 1, -0.01), (14, 1, -0.02), (17, 1, 0.0065), (17, 2, 0.003), (13, 1, -0.00275), (16, 1, -0.00275), (3, 1, -0.0035), (7, 1, -0.0035)):
        d[i, k] = e * v
    return d.reshape(1, 63)


def rest_shut(plan, voice, rest, press=0.0, warm=0.0):
    """While nobody speaks, the lips stay where they rest, closed: the motion network opens them a little in every blink.
    voice: per picture, 1 while it speaks, less while it is silent. press: how firmly they are held shut (0: as in the photo). warm: a little smile while silent."""
    glad = smile(warm)
    still = rest.copy()
    still[0, LIPS] -= press * MOVE[0]
    for m, v in zip(plan, voice):
        m["exp"] = m["exp"].copy()
        m["exp"][0, LIPS] = still[0, LIPS] + v * (m["exp"][0, LIPS] - still[0, LIPS])
        m["exp"] += (1 - v) * glad
        m["shut"] = 1 - v + v * m.get("shut", 0.0) if press else 0.0
    return plan


def speaking(wav, n, hop):
    """How much each of n pictures is part of speech, from the sound alone."""
    loud = np.array([np.sqrt(np.mean(np.square(wav[i * hop:(i + 1) * hop]))) if i * hop < len(wav) else 0.0 for i in range(n)])
    on = np.flatnonzero(loud > max(0.003, 0.05 * float(loud.max(initial=0.0))))
    if not len(on):
        return np.full(n, 0.0, np.float32)
    near = np.abs(np.arange(n)[:, None] - on[None]).min(1)
    return (0.12 + 0.88 * (0.5 + 0.5 * np.cos(np.pi * np.clip((near - 3) / 7, 0, 1)))).astype(np.float32)


def tipped(kp_s, kp_d, shut):
    """The drawing network opens closed lips a little when the head tips down, so they are pressed more then (outside/nodcal.py).
    kp_s, kp_d: n x 21 x 3, the points of the photo and of each picture. shut: per picture, how much the lips are to be shut."""
    out = kp_d.reshape(-1, 63).copy()
    a = kp_s.reshape(-1, 21, 3)[0]
    a = a - a.mean(0)
    for k, w in zip(out, shut):
        if w < 0.01:
            continue
        b = k.reshape(21, 3)
        u, _, v = np.linalg.svd(a.T @ (b - b.mean(0)))
        q = u @ np.diag([1, 1, np.sign(np.linalg.det(u @ v))]) @ v
        tip = -np.degrees(np.arctan2(q[1, 2], q[2, 2]))
        k[LIPS] -= w * min(0.06, 0.0055 * max(0.0, tip - 2.0)) * MOVE[0]
    return out.reshape(kp_d.shape).astype(np.float32)
