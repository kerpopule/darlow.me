"""When the head turns, tilts and nods, and when the eyes blink. Only the choice is made here: the movements are the inputs
of the makers' own controls (gesture_offsets, and the eye opening the motion network listens to)."""
import random

import numpy as np

from ampixa_talkinghead.gestures import auto_gestures, gesture_offsets

FPS, SR = 25, 16000
SOFT = (0.62, 0.12, 0.0, 0.1, 0.38, 0.66, 0.85, 0.95)                      # how open, from picture to picture
SLOW = (0.8, 0.4, 0.08, 0.0, 0.0, 0.04, 0.2, 0.42, 0.65, 0.82, 0.94)       # on purpose, with a stressed word


class Acting:
    """Pictures are counted from the start of the talk. What has begun is never changed."""

    def __init__(self, seed=1):
        self.r = random.Random(seed)
        self.moves, self.blinks = [], []       # (picture, gesture) and (picture, shape, how far it closes)
        self.turn, self.blink, self.side, self.strong = 4, self.r.randint(25, 60), self.r.choice((-1, 1)), -200

    def _move(self, f, kind, dur, amp):
        self.moves.append((f, {"type": kind, "dur": dur, "amp": amp}))

    def _shut(self, s, f, shape, low):
        self.blinks = [b for b in self.blinks if b[0] < s or b[0] + len(b[1]) + 6 < f or b[0] > f + len(shape) + 6] + [(f, shape, low)]

    def choose(self, said, at, s, n):
        """said: the speech so far (16 kHz), which began at picture `at`. Plans the pictures s to s + n."""
        r = self.r
        self.moves = [m for m in self.moves if m[0] > s - 130 and (m[0] < s or not m[1].get("word"))]
        self.blinks = [b for b in self.blinks if b[0] > s - 20 and (b[0] < s or b[1] is SOFT)]
        self.strong = max([f for f, g in self.moves if g.get("strong")] + [self.strong if self.strong < s else -200])
        talking = len(said) / SR * FPS + at > s + 5
        while self.turn < s + n:               # the head wanders: a turn, often with a lean, before the last one is over
            f, big = max(self.turn, s), 1.0 if talking else 0.55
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
                self.moves.append((f, g))
        return gesture_offsets([dict(g, t=(f - s) / FPS) for f, g in self.moves], n)

    def eyes(self, open_, s, n):
        """The eye opening the network is asked for: n x 2, from the opening in the photo."""
        out = np.repeat(np.asarray(open_, np.float32).reshape(1, 2), n, 0)
        for f, shape, low in self.blinks:
            for k, w in enumerate(shape):
                if 0 <= f + k - s < n:
                    out[f + k - s] = np.minimum(out[f + k - s], low + (np.maximum(open_, low) - low).reshape(2) * w)
        return out

