"""When the head turns, tilts and nods, when the eyes blink or look aside, and when the eyebrows rise. Only the choice is
made here: the movements are the inputs of the makers' own controls (gesture_offsets, the eye opening the motion network
listens to, and LivePortrait's controls for the gaze and the eyebrows, live_portrait_wrapper.py, MIT)."""
import random

import numpy as np

from ampixa_talkinghead.gestures import auto_gestures, gesture_offsets

FPS, SR = 25, 16000
SOFT = (0.62, 0.12, 0.0, 0.1, 0.38, 0.66, 0.85, 0.95)                      # how open, from picture to picture
SLOW = (0.8, 0.4, 0.08, 0.0, 0.0, 0.04, 0.2, 0.42, 0.65, 0.82, 0.94)       # on purpose, with a stressed word


def brow(e):
    """LivePortrait's update_delta_new_eyebrow: up (above 0) or together (below 0), 21 x 3."""
    d = np.zeros((21, 3), np.float32)
    if e > 0:
        d[1, 1], d[2, 1] = e * 0.001, -e * 0.001
    else:
        d[1, 0], d[2, 0], d[1, 1], d[2, 1] = -e * 0.001, e * 0.001, e * 0.0003, -e * 0.0003
    return d


def gaze(x, y):
    """LivePortrait's update_delta_new_eyeball_direction, 21 x 3."""
    d = np.zeros((21, 3), np.float32)
    d[11, 0], d[15, 0] = (x * 0.0007, x * 0.001) if x > 0 else (x * 0.001, x * 0.0007)
    b = -y / 2
    d[11, 1], d[13, 1], d[15, 1], d[16, 1] = -(y + b) * 0.001, b * 0.0003, -(y + b) * 0.001, b * 0.0003
    return d


def bump(k, up, hold, down):
    """0 to 1 and back, softly; k: pictures since it began."""
    if k < 0 or k > up + hold + down:
        return 0.0
    w = k / up if k < up else 1.0 if k <= up + hold else (up + hold + down - k) / down
    return w * w * (3 - 2 * w)


class Acting:
    """Pictures are counted from the start of the talk. What has begun is never changed."""

    def __init__(self, seed=1):
        self.r = random.Random(seed)
        self.moves, self.blinks = [], []       # (picture, gesture) and (picture, shape, how far it closes)
        self.looks, self.brows, self.rests = [], [], [(-99, 0.0, 0.0)]   # (picture, pictures, x, y); (picture, up, hold, down, how much, for a word); (picture, x, y)
        self.look, self.lift, self.talking = self.r.randint(60, 110), self.r.randint(40, 90), False
        self.turn, self.blink, self.side, self.strong = 4, self.r.randint(25, 60), self.r.choice((-1, 1)), -200
        self.mood, self.nodded = "", -200        # "listen" while the other person speaks, "think" until the answer comes

    def _move(self, f, kind, dur, amp):
        self.moves.append((f, {"type": kind, "dur": dur, "amp": amp}))

    def _shut(self, s, f, shape, low):
        self.blinks = [b for b in self.blinks if b[0] < s or b[0] + len(b[1]) + 6 < f or b[0] > f + len(shape) + 6] + [(f, shape, low)]

    def react(self, what, s):
        """The other person: "listen": began to speak, "nod": made a short pause, "think": is done and waits for an answer, "rest": it was nothing.
        The answer to it begins at picture s; what was only planned for later gives way."""
        r = self.r
        if what == "nod":
            if self.mood == "listen" and s - self.nodded > 38 and r.random() < 0.85:
                self.nodded = s
                twice = r.random() < 0.35
                much, dur = r.uniform(5.0, 7.5), r.uniform(0.6, 0.76)
                self._move(s + 1, "look_up", dur, -much)      # down and back up again; the makers' "nod" swings the chin up as well
                if twice:
                    self._move(s + 1 + round(dur * FPS * 0.8), "look_up", dur * 0.85, -0.6 * much)
                if r.random() < 0.35:
                    self._shut(s, s + 3, SOFT, r.uniform(0.38, 0.5))
                if r.random() < 0.4:
                    self.brows.append((s + 1, 5, r.randint(5, 10), 12, r.uniform(8, 13), False))
            return
        self.mood = what if what in ("listen", "think") else ""
        self.moves = [m for m in self.moves if m[0] < s]
        self.looks, self.brows = [q for q in self.looks if q[0] < s], [q for q in self.brows if q[0] < s]
        self.look, self.lift, self.turn = s + r.randint(90, 170), s + r.randint(60, 120), s + r.randint(25, 50)
        if what == "listen":                   # turns to them: a slight lean of the head, brows up for a moment
            self._move(s + 1, "tilt", r.uniform(3.2, 4.6), r.uniform(2.2, 3.4) * r.choice((-1, 1)))
            self.brows.append((s + 1, 6, r.randint(10, 18), 14, r.uniform(10, 14), False))
        elif what == "think":                  # looks aside and a little up, then back at them
            side, dur = r.choice((-1, 1)), r.randint(18, 30)
            f = max(s + 2, self.nodded + 14)
            self.looks.append((f, dur, -side * r.uniform(8, 11), r.uniform(4, 7)))
            self._move(f, "look_right" if side > 0 else "look_left", dur / FPS + 0.9, r.uniform(3.0, 4.5))
            self.brows.append((f + 2, 7, dur, 12, r.uniform(7, 11), False))
            self._shut(s, f, SOFT, r.uniform(0.38, 0.5))

    def choose(self, said, at, s, n):
        """said: the speech so far (16 kHz), which began at picture `at`. Plans the pictures s to s + n."""
        r = self.r
        self.moves = [m for m in self.moves if m[0] > s - 130 and (m[0] < s or not m[1].get("word"))]
        self.blinks = [b for b in self.blinks if b[0] > s - 20 and (b[0] < s or b[1] is SOFT)]
        self.strong = max([f for f, g in self.moves if g.get("strong")] + [self.strong if self.strong < s else -200])
        talking = len(said) / SR * FPS + at > s + 5
        if talking:
            self.mood = ""
        while self.turn < s + n:               # the head wanders: a turn, often with a lean, before the last one is over
            f, big = max(self.turn, s), 1.0 if talking else 0.3 if self.mood == "listen" else 0.55   # stays with who is speaking
            dur = r.uniform(1.8, 3.4)
            self._move(f, "look_right" if self.side > 0 else "look_left", dur, big * r.uniform(3.0, 6.5))
            if r.random() < 0.7:
                self._move(f + r.randint(0, 8), "tilt", dur * r.uniform(0.8, 1.1), big * r.uniform(1.4, 3.0) * r.choice((-1, 1)))
            if r.random() < 0.45:
                self._shut(s, f + r.randint(1, 5), SOFT, r.uniform(0.38, 0.5))
            self.side = -self.side if r.random() < 0.7 else self.side
            self.turn = f + int(dur * FPS * r.uniform(0.55, 1.0))
        while self.blink < s + n:
            f = max(self.blink, s)
            if all(abs(f - b[0]) > 28 for b in self.blinks):
                self._shut(s, f, SOFT, r.uniform(0.36, 0.52))
            self.blink = f + (12 if r.random() < 0.08 else int(min(160, max(40, r.lognormvariate(4.4, 0.4)))))
        self._face(s, n, talking)
        if len(said) > SR // 2:
            for g in auto_gestures(said, 1.0, seed=1):
                f = at + int(round(g["t"] * FPS))
                if f < s or any(abs(f - q) < 25 for q, m in self.moves if m.get("word")):
                    continue
                g = dict(g, word=True)
                if g["type"] == "nod" and f - self.strong > 85 and f - at > 20:
                    self.strong = f
                    g.update(strong=True, amp=g["amp"] * 1.5, dur=g["dur"] * 1.25)
                    self.moves.append((max(s, f - 3), {"type": "tilt", "dur": 1.2, "amp": 3.0 * (1 if f % 2 else -1), "word": True}))
                    self._shut(s, f + 1, SLOW, 0.3)
                if g["type"] == "nod" and (g.get("strong") or r.random() < 0.6):
                    self.brows.append((max(s, f - 3), 4, 5, 11, 20 if g.get("strong") else r.uniform(9, 15), True))
                self.moves.append((f, g))
        out = gesture_offsets([dict(g, t=(f - s) / FPS) for f, g in self.moves], n)
        for k, o in enumerate(out):
            o["delta_exp"] = self._at(s + k).reshape(1, 63)
        return out

    def _face(self, s, n, talking):
        """The eyes stay with the viewer; now and then they go aside for a moment, more while it speaks. Eyebrows likewise."""
        r = self.r
        self.looks = [q for q in self.looks if q[0] > s - 80]
        self.brows = [q for q in self.brows if q[0] > s - 80 and (q[0] < s or not q[5])]
        if talking != self.talking:            # looks at the viewer first
            self.talking = talking
            self.look, self.lift = s + r.randint(30, 60), s + r.randint(2, 8)
            self.looks, self.brows = [q for q in self.looks if q[0] < s], [q for q in self.brows if q[0] < s]
        while self.look < s + n:
            f, side, far = max(self.look, s), r.choice((-1, 1)), r.uniform(7, 11)
            dur = int(r.uniform(9, 22))
            self.looks.append((f, dur, -side * far, r.choice((-5, 0, 0, 4))))   # x is against the turn of the head
            if r.random() < 0.65:
                self._move(max(s, f - 1), "look_right" if side > 0 else "look_left", dur / FPS + 0.7, r.uniform(2.5, 4.5))
            if r.random() < 0.4:
                self._shut(s, f, SOFT, r.uniform(0.38, 0.5))
            self.look = f + dur + int(FPS * (r.uniform(2.6, 5.5) if talking else r.uniform(8, 14) if self.mood == "listen" else r.uniform(5, 10)))
        while self.lift < s + n:
            f = max(self.lift, s)
            e = -r.uniform(3, 7) if talking and r.random() < 0.2 else r.uniform(7, 14) * (1 if talking else 0.7)
            self.brows.append((f, r.randint(5, 8), r.randint(4, 22), r.randint(10, 16), e, False))
            self.lift = f + int(FPS * (r.uniform(2.0, 4.5) if talking else r.uniform(5, 9)))
        while self.rests[-1][0] < s + n:       # eyes are never quite still
            self.rests.append((max(self.rests[-1][0], s - 1) + r.randint(14, 48), r.uniform(-1.1, 1.1), r.uniform(-0.8, 0.8)))
        self.rests = [q for i, q in enumerate(self.rests) if i > len(self.rests) - 12]

    def _at(self, f):
        x = y = 0.0
        for a, u, v in self.rests:
            if a <= f:
                x, y = u, v
        for a, dur, u, v in self.looks:        # eyes jump: there in three pictures
            w = bump(f - a, 3, dur, 3)
            x, y = x * (1 - w) + u * w, y * (1 - w) + v * w
        e = 0.0
        for a, up, hold, down, much, _ in self.brows:
            q = much * bump(f - a, up, hold, down)
            e = max(e, q) if q > 0 else e + q
        return gaze(x, y) + brow(e)

    def eyes(self, open_, s, n):
        """The eye opening the network is asked for: n x 2, from the opening in the photo."""
        out = np.repeat(np.asarray(open_, np.float32).reshape(1, 2), n, 0)
        for f, shape, low in self.blinks:
            for k, w in enumerate(shape):
                if 0 <= f + k - s < n:
                    out[f + k - s] = np.minimum(out[f + k - s], low + (np.maximum(open_, low) - low).reshape(2) * w)
        return out

