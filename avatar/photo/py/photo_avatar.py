"""Browser driver for ampixa-talkinghead (runs in Pyodide).

Changed for darlow.me on 2026-12-28: Python never waits for a network. It hands out what a network needs and is called
again with the answer, so the browser needs no WebAssembly stack switching; the last network (stitching) runs in JS.

Mirrors ampixa_talkinghead/avatar.py for a single photo, using the package's own ops/, detector.py, gestures.py and
_compositor.PutBack unchanged (copied into the Pyodide filesystem by web/app.js). What differs from avatar.py:
  - networks run in onnxruntime-web; Python calls them through `net()` (JS, awaited with pyodide.ffi.run_sync);
  - MediaPipe runs as the JS face landmarker (same face_landmarker.task model); detector.FaceLandmarks.crop_landmarks
    is reused as is, only mesh() calls JS;
  - the per-frame render (warp + decoder + paste-back + encode) runs in JS; Python returns the per-frame keypoints
    and the paste-back maps.
  - the motion network is Ditto's original one, run in ten steps by the browser (nets.worker.ts), not the one-step copy. Blink timing (`random`)
    is seeded exactly as avatar._seed, so it matches the package.
"""
import io
import json
import math
import random
import sys
import types

import numpy as np


def _install_shims():
    """Modules the package imports but the browser path never uses (or replaces)."""
    def softmax(x, axis=None):  # scipy.special.softmax, same arithmetic (only this function is used by ops/)
        x = np.asarray(x)
        e = np.exp(x - np.amax(x, axis=axis, keepdims=True))
        return e / np.sum(e, axis=axis, keepdims=True)

    def unavailable(mod):
        m = types.ModuleType(mod)

        def __getattr__(name):
            raise RuntimeError(f"{mod}.{name} is not available in the browser build")
        m.__getattr__ = __getattr__
        return m

    scipy, special = types.ModuleType("scipy"), types.ModuleType("scipy.special")
    special.softmax = softmax
    scipy.special = special
    mp, tasks, tasks_py = types.ModuleType("mediapipe"), types.ModuleType("mediapipe.tasks"), types.ModuleType("mediapipe.tasks.python")
    tasks_py.BaseOptions = tasks_py.vision = None  # detector.py imports these; JSFaceLandmarks never touches them
    mp.tasks, tasks.python = tasks, tasks_py
    # librosa for gestures.py: the three functions it uses, same arithmetic; load() gets the sound itself
    librosa, feature = types.ModuleType("librosa"), types.ModuleType("librosa.feature")

    def rms(y, frame_length, hop_length):
        y = np.pad(np.asarray(y, np.float32), frame_length // 2)
        sq = np.concatenate([[0.0], np.cumsum(y.astype(np.float64) ** 2)])
        at = np.arange(0, len(y) - frame_length + 1, hop_length)
        return np.sqrt(np.maximum(0, sq[at + frame_length] - sq[at]) / frame_length)[None]

    def amplitude_to_db(s, ref):
        s = np.abs(s) ** 2
        db = 10 * np.log10(np.maximum(1e-10, s)) - 10 * np.log10(np.maximum(1e-10, np.max(s)))
        return np.maximum(db, db.max() - 80)
    feature.rms, librosa.feature, librosa.amplitude_to_db, librosa.load = rms, feature, amplitude_to_db, lambda y, sr: (y, sr)
    mods = {"scipy": scipy, "scipy.special": special, "mediapipe": mp, "mediapipe.tasks": tasks,
            "mediapipe.tasks.python": tasks_py, "librosa": librosa, "imageio": unavailable("imageio")}
    for k, v in mods.items():
        sys.modules.setdefault(k, v)


_install_shims()

import cv2  # noqa: E402
import js  # noqa: E402
from pyodide.ffi import to_js  # noqa: E402

from ampixa_talkinghead._compositor import PutBack  # noqa: E402
from ampixa_talkinghead.detector import MP203, FaceLandmarks  # noqa: E402
from acting import Acting  # noqa: E402
import mouth  # noqa: E402
from ampixa_talkinghead.ops.audio2motion import Audio2Motion  # noqa: E402
from ampixa_talkinghead.ops.condition_handler import ConditionHandler  # noqa: E402
from ampixa_talkinghead.ops.crop import crop_image  # noqa: E402
from ampixa_talkinghead.ops.eye_info import EyeAttrUtilsByMP  # noqa: E402
from ampixa_talkinghead.ops.motion_stitch import MotionStitch, transform_keypoint  # noqa: E402

HEAD = {"pitch": 1.6, "yaw": 2.4, "roll": 1.9}  # the makers' dial for head movement
EMOTIONS = ("angry", "disgust", "fear", "happy", "neutral", "sad", "surprise", "contempt")  # as avatar.py
# How the lips of a wide open mouth differ from closed ones (one picture of the makers' motion network, lips only).
WARM = 0.5  # LivePortrait's smile, 0 to 1.3; more smears closed lips
RELAX = -0.022  # a smile with teeth, relaxed for speaking: how near the control points of the lips come when they meet
OPEN = 0.72  # so far is the mouth opened for the source picture; more, and lips darken, most of all under a beard (outside/srcs2.py)
TEETH = {6: (0.00060, 0.00060, 0.00000), 12: (0.00001, 0.00028, 0.00004), 14: (0.00068, 0.00318, -0.00002), 17: (0.00156, -0.00087, 0.00201), 19: (-0.00107, 0.04474, 0.01057), 20: (-0.00039, -0.01123, -0.00452)}
FPS, SR, HOP25 = 25, 16000, 640  # as avatar.py / nets/hubert_student.py


def feeds(**f):
    """What a network gets, as JS: {name: {data, shape}}."""
    return to_js({k: {"data": to_js(np.ascontiguousarray(v).ravel()), "shape": list(v.shape)} for k, v in f.items()}, dict_converter=js.Object.fromEntries)


def back(res):
    """What a network answered, as numpy arrays."""
    return {k: np.asarray(getattr(res, k).data.to_py()).reshape(tuple(getattr(res, k).shape.to_py())) for k in res.object_keys()}


class Need(Exception):
    pass


def array(buf, dtype, shape):
    """JS TypedArray -> numpy array (copied) of the given dtype and shape."""
    return np.frombuffer(buf.to_py(), dtype=dtype).reshape(tuple(shape.to_py() if hasattr(shape, "to_py") else shape)).copy()


def load_defaults(meta_text, npz_bytes):
    """avatar.load_defaults, reading the two files' contents instead of paths."""
    raw = npz_bytes.to_py() if hasattr(npz_bytes, "to_py") else npz_bytes
    meta, arrays = json.loads(meta_text), np.load(io.BytesIO(bytes(raw)))

    def build(key):
        m = meta[key]
        if m["type"] == "array":
            return arrays[key]
        if m["type"] == "value":
            return m["value"]
        if m["type"] == "dict":
            return {k: build(f"{key}.{k}") for k in m["keys"]}
        return [build(f"{key}.{i}") for i in range(m["len"])]

    return build("kw")


class JSFaceLandmarks(FaceLandmarks):
    """detector.FaceLandmarks with mesh() answered by the JS MediaPipe face landmarker (CPU delegate)."""

    def __init__(self):
        pass

    def close(self):
        pass

    def mesh(self, img_rgb):
        img = np.ascontiguousarray(img_rgb, dtype=np.uint8)
        res = js.thMesh(to_js(img.ravel()), img.shape[1], img.shape[0])
        if not hasattr(res, "to_py"):  # nothing found: null arrives as JsNull, not as None
            return None
        self.last = np.asarray(res.to_py(), dtype=np.float32).reshape(-1, 3)
        return self.last

    def crop_landmarks(self, img_rgb):
        """As in the package; a head that fills the picture is only found with a margin around it, so that is tried last."""
        lmk = super().crop_landmarks(img_rgb)
        for part in (0.14, 0.5, 0.3):
            if lmk is not None:
                break
            e = int(max(img_rgb.shape[:2]) * part)
            lmk = super().crop_landmarks(np.pad(img_rgb, ((e, e), (e, e), (0, 0)), mode="edge"))
            if lmk is not None:
                lmk = lmk - np.float32(e)
        return lmk

    def again(self, found, lmk, M_o2c):
        """Drawn faces are sometimes seen in the whole picture and not in the close-up: the first find, moved there."""
        ids = np.asarray(MP203)
        A = np.concatenate([found[ids, :2], np.ones((len(ids), 1), np.float32)], 1)
        to_photo = np.linalg.lstsq(A, np.asarray(lmk, np.float64), rcond=None)[0].T  # from where it was seen to the photo
        px = np.concatenate([found[:, :2], np.ones((len(found), 1))], 1) @ to_photo.T
        M = np.asarray(M_o2c, np.float64)[:2]
        q = px @ M[:, :2].T + M[:, 2]
        z = found[:, 2:] * np.linalg.norm(to_photo[:, 0]) * np.linalg.norm(M[:, 0])
        return (np.concatenate([q, z], 1) / 512).astype(np.float32)


class _Motion:
    """Stands in for the motion network: hands out what it needs; the browser runs its steps and answers."""

    seq_frames = 80

    def __init__(self):
        self.answer = self.want = None

    def setup(self, sampling_timesteps):
        pass

    def __call__(self, kp_cond, aud_cond, sampling_timesteps):
        if self.answer is not None:
            got, self.answer = self.answer, None
            return got
        self.want = feeds(kp_cond=np.asarray(kp_cond, np.float32), aud_cond=np.asarray(aud_cond, np.float32))
        raise Need


def _emotion(e, default):
    if e is None:
        return default
    if isinstance(e, str):
        if e.lower() not in EMOTIONS:
            raise ValueError(f"unknown emotion {e!r}; one of {EMOTIONS}")
        return EMOTIONS.index(e.lower())
    raise ValueError(f"emotion must be None or one of {EMOTIONS}, not {e!r}")


def steady(plan, rest):
    """The sideways eye movement the network adds by itself is mostly drift; where to look is chosen in acting.py."""
    for m in plan:
        m["exp"][0, [33, 45]] = rest[0, [33, 45]] + 0.35 * (m["exp"][0, [33, 45]] - rest[0, [33, 45]])
    return plan


class WebAvatar:
    """WebAvatar(img_rgb, kw) registers the photo (the appearance features stay in JS); plan(wav) returns the per-frame
    keypoints for the JS render loop."""

    def __init__(self, img_rgb, kw):
        self.kw = kw
        self._first(np.asarray(img_rgb, dtype=np.uint8))

    def _first(self, img):
        kw = self.kw
        h, w = img.shape[:2]  # avatar._load_frames: longest side <= max_size, even sizes
        s = min(1.0, kw["max_size"] / max(h, w))
        nh, nw = int(round(h * s)), int(round(w * s))
        nh, nw = nh - nh % 2, nw - nw % 2
        if (nh, nw) != (h, w):
            img = cv2.resize(img, (nw, nh))
        face = JSFaceLandmarks()
        lmk = face.crop_landmarks(img)
        if lmk is None or not len(lmk):
            raise ValueError("no usable frontal face found in the photo (MediaPipe face landmarker found no face)")
        seen = face.last.copy()
        crop = crop_image(img, np.asarray(lmk, dtype=np.float32), dsize=512, scale=kw["crop_scale"],
                          vx_ratio=kw["crop_vx_ratio"], vy_ratio=kw["crop_vy_ratio"], flag_do_rot=kw["crop_flag_do_rot"],
                          pt_crop_flag=False)
        img_crop = crop["img_crop"]
        mesh = face.mesh(img_crop)
        if mesh is None:
            mesh = face.again(seen, lmk, crop["M_o2c"])
        attr = EyeAttrUtilsByMP(mesh[None])
        eyes = (attr.LR_open().reshape(-1, 2), attr.LR_ball_move().reshape(-1, 6))
        rgb256 = cv2.resize(img_crop, (256, 256), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
        x = rgb256.transpose(2, 0, 1)[None].copy()
        self.x, self.half = x, (crop, eyes, img)
        d = lambda a, b: float(np.linalg.norm(mesh[a, :2] - mesh[b, :2]))
        self.gap = d(13, 14) / max(d(61, 291), 1e-6)   # how open the mouth is in the photo
        self.press = 0.02 if self.gap < 0.03 else 0.065
        self.grin = max(0.0, d(61, 291) / max(d(234, 454), 1e-6) - 0.41)
        self.apart = max(0.0, d(13, 14) / max(d(234, 454), 1e-6) - 0.002)

    def face(self):
        return feeds(img256=self.x)

    def know(self, pred):
        """The motion extractor's answer; the photo is ready then."""
        pred, (crop, eyes, img) = back(pred), self.half
        kp = {k: pred[k].astype(np.float32) for k in ("pitch", "yaw", "roll", "t", "exp", "scale", "kp")}
        kp["exp"], kp["kp"] = kp["exp"].reshape(1, -1), kp["kp"].reshape(1, -1)
        self.info = {"x_s_info_lst": [kp], "M_c2o_lst": [crop["M_c2o"]], "eye_open_lst": [eyes[0]], "eye_ball_lst": [eyes[1]],
                "sc": kp["kp"].flatten(), "is_image_flag": True, "img_rgb_lst": [img]}

    def relax(self):
        """An open smile in the photo: from here on this person has lips that rest and meet, like everybody else, and the drawing network
        draws that once. Returns the control points of the photo as it is; None if the mouth is shut already."""
        if self.gap <= 0.07:
            return None
        x = self.info["x_s_info_lst"][0]
        was, size = transform_keypoint(x).astype(np.float32), float(np.asarray(x["scale"]).reshape(-1)[0])
        near = lambda k: float(k.reshape(21, 3)[19, 1] - k.reshape(21, 3)[20, 1])
        shut, slim = np.zeros((2, 63), np.float32)
        shut[mouth.LIPS], slim[mouth.LIPS] = mouth.MOVE[0], -self.grin * mouth.MOVE[1]
        x["exp"] = x["exp"] + slim + min(0.0, (RELAX - 0.12 * min(0.4, max(0.0, self.gap - 0.25)) - near(was) - size * near(slim)) / (size * near(shut))) * shut
        self.gap = self.apart = self.grin = 0.0
        self.press = 0.035
        return to_js(was.ravel())

    def teeth(self):
        """The control points of the photo, and those with the mouth open; None if the photo shows teeth itself."""
        if self.gap > 0.07:
            return None
        self.press = 0.035
        x = dict(self.info["x_s_info_lst"][0])
        kp_s = transform_keypoint(x)
        d = np.zeros((21, 3), np.float32)
        for i, v in TEETH.items():
            d[i] = OPEN * np.asarray(v, np.float32)
        x["exp"] = x["exp"] + d.reshape(1, -1)
        return to_js({"kp_s": to_js(kp_s.astype(np.float32).ravel()), "kp_t": to_js(transform_keypoint(x).astype(np.float32).ravel())}, dict_converter=js.Object.fromEntries)

    wide = 1.0   # the light painter opens the mouth less than it is told; photo.ts sets this

    def looks(self, keys):
        """The photo with eight expressions (the first is the photo as it is), before stitching, and the face of the photo in 1024 x 1024: what the light painter is told about this person."""
        x = self.info["x_s_info_lst"][0]
        kp_s = transform_keypoint(x).astype(np.float32)
        crop, _, img = self.half
        M = np.asarray(crop["M_c2o"], dtype=np.float64)[:2].copy()
        M[:, :2] /= 2
        big = cv2.warpAffine(img, M, (1024, 1024), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REFLECT_101)  # the photo goes on beyond its edge, or black comes in when the head moves
        key = kp_s.reshape(1, 21, 3) + float(np.asarray(x["scale"]).reshape(-1)[0]) * np.asarray(keys.to_py(), np.float32).reshape(8, 21, 3)
        return to_js({"kp_s": to_js(kp_s.ravel()), "keys": to_js(key.astype(np.float32).ravel()), "big": to_js(big.astype(np.uint8).ravel())}, dict_converter=js.Object.fromEntries)

    def opened(self, img_rgb):
        """The same person in the same place with the mouth open: what everything is drawn from, with real teeth."""
        crop, _, img = self.half
        h, w = img.shape[:2]
        img2 = np.asarray(img_rgb, dtype=np.uint8)
        if img2.shape[:2] != (h, w):
            img2 = cv2.resize(img2, (w, h), interpolation=cv2.INTER_AREA)
        M = cv2.invertAffineTransform(np.asarray(crop["M_c2o"], dtype=np.float64)[:2])
        c = cv2.warpAffine(img2, M, (512, 512), flags=cv2.INTER_AREA if M[0, 0] < 1 else cv2.INTER_LINEAR)
        return feeds(img256=(cv2.resize(c, (256, 256), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0).transpose(2, 0, 1)[None].copy())

    def opened_points(self, pred, drawn=False):
        if not drawn:
            self.press = 0.057   # the source mouth is wide open, so p, b and m need a firmer press
        pred = back(pred)
        kp = {k: pred[k].astype(np.float32) for k in ("pitch", "yaw", "roll", "t", "exp", "scale", "kp")}
        kp["exp"], kp["kp"] = kp["exp"].reshape(1, -1), kp["kp"].reshape(1, -1)
        return to_js(transform_keypoint(kp).astype(np.float32).ravel())

    def hold(self, firm=0.0):
        """How firmly the lips are shut at rest. Who smiles openly in the photo goes on smiling."""
        return 0.0 if self.gap > 0.07 else self.apart + self.press + firm

    def warm(self):
        """How much it smiles while it listens; who smiles in the photo already does."""
        return 0.0 if self.gap > 0.07 else WARM * max(0.0, 1 - self.grin / 0.05)

    def poses(self):
        """The photo with the mouth from shut to half open, for the averages inside the drawing network."""
        x = dict(self.info["x_s_info_lst"][0])
        d = np.zeros((21, 3), np.float32)
        for i, v in TEETH.items():
            d[i] = v
        wide = 1 if self.gap <= 0.07 else 0.5
        all = [transform_keypoint({**x, "exp": x["exp"] + wide * k * d.reshape(1, -1)}).astype(np.float32).ravel() for k in (0, 0.15, 0.3, 0.45, 0.6)]
        return to_js({"kp_s": to_js(all[0]), "kp": to_js(np.concatenate(all))}, dict_converter=js.Object.fromEntries)

    def image(self):
        """The (possibly resized) photo the render composites onto, as (uint8 bytes, width, height)."""
        img = self.info["img_rgb_lst"][0]
        return to_js(np.ascontiguousarray(img).ravel()), img.shape[1], img.shape[0]

    def putback_maps(self):
        """_compositor.PutBack's cached paste-back for this photo: roi, mask and OpenCV fixed-point sampling maps."""
        img, M = self.info["img_rgb_lst"][0], self.info["M_c2o_lst"][0]
        pb = PutBack()
        pb._prepare(img.shape[0], img.shape[1], M[:2, :])
        if pb.roi is None:
            raise ValueError("the face crop maps outside the photo; nothing to paste back")
        x0, x1, y0, y1 = pb.roi
        return to_js({"roi": [x0, x1, y0, y1], "mask": to_js(pb.mask_roi.astype(np.float32).ravel()),
                      "map1": to_js(pb.map1.astype(np.int16).ravel()), "map2": to_js(pb.map2.astype(np.uint16).ravel())},
                     dict_converter=js.Object.fromEntries)

    def hear(self, wav):
        wav = np.asarray(wav, dtype=np.float32)
        if len(wav) == 0:
            raise ValueError("the audio contains no samples")
        self.wav = wav
        self.n = n = math.ceil(len(wav) / SR * FPS)
        return feeds(wav=np.pad(wav, (0, max(0, n * HOP25 + 400 - len(wav)))).astype(np.float32)[None])

    def hear2(self, res):
        h, n = back(res)["h50"], self.n
        t50 = 2 * n
        if h.shape[1] < t50:  # F.pad(..., mode="replicate") along time
            h = np.concatenate([h, np.repeat(h[:, -1:], t50 - h.shape[1], axis=1)], axis=1)
        return feeds(h25=h[:, :t50].reshape(h.shape[0], n, 2, -1).mean(2).astype(np.float32))

    def _motion_start(self, aud_feat, emo):
        kw = self.kw
        ch = ConditionHandler(use_emo=True, use_sc=True, use_eye_open=True, use_eye_ball=True, seq_frames=80)
        ch.setup(self.info, emo, eye_f0_mode=kw["eye_f0_mode"], ch_info=kw["ch_info"])
        self.acts = Acting(1)
        self.gest = self.acts.choose(self.wav, 0, 0, self.n + 80)
        ch.eye_open_lst = self.acts.eyes(ch.eye_open_lst[0], 0, self.n + 80)
        ch.num_eye_open, ch.eye_open_seq = len(ch.eye_open_lst), None
        self.net = _Motion()
        a2m = Audio2Motion(self.net)
        a2m.setup(ch.x_s_info_0, overlap_v2=kw["overlap_v2"], fix_kp_cond=kw["fix_kp_cond"],
                  fix_kp_cond_dim=kw["fix_kp_cond_dim"], sampling_timesteps=1, online_mode=False,
                  v_min_max_for_clip=kw["v_min_max_for_clip"], smo_k_d=kw["smo_k_d"])
        cond = ch(aud_feat, 0)
        self.job = [a2m, cond, 0, None]

    def move(self, answer=None):
        """Next request to the motion network, or None when the whole motion is there."""
        a2m, cond, idx, res = self.job
        n = len(cond)
        if answer is not None:
            self.net.answer = back(answer)["motion"]
        while idx < n:
            c = cond[idx:idx + a2m.seq_frames][None]
            if c.shape[1] < a2m.seq_frames:
                c = np.concatenate([c, np.stack([c[:, -1]] * (a2m.seq_frames - c.shape[1]), 1)], 1)
            try:
                res = a2m(c, res)
            except Need:
                self.job = [a2m, cond, idx, res]
                return self.net.want
            idx += a2m.valid_clip_len
        res = a2m._smo(res[:, :n], 0, n)
        self.motion = a2m.cvt_fmt(res)
        return None

    def begin(self, res, emotion=None, seed=1):
        """res: the audio network's answer. Then move() until it returns None, then plan()."""
        feat = back(res)["feat"][0]
        random.seed(seed)  # as avatar._seed: MotionStitch draws blink timing from `random` (identical to the package)
        np.random.seed(seed)
        self._motion_start(feat, _emotion(emotion, self.kw["emo"]))

    def plan(self, head_motion=HEAD, said=None, firm=0.0):
        """Returns {"n", "kp_s", "kp_d"} (kp: n x 21 x 3 float32, flattened for JS), before stitching."""
        rest = self.motion[0]["exp"].copy()
        n, motion, kw, info = self.n, steady(self.motion, rest), self.kw, self.info
        first = {k: v.copy() if hasattr(v, "copy") else v for k, v in motion[0].items()}   # all movement is measured from here
        if said is not None:
            mouth.join(motion, said.to_py(), rest, self.apart, self.press + firm, self.grin)
        mouth.rest_shut(motion, mouth.speaking(self.wav, len(motion), HOP25), rest, self.hold(firm), self.warm())
        shut = [m.pop("shut", 0.0) for m in motion]
        ctrl = dict(kw["overall_ctrl_info"])
        ctrl["pose_gain"] = head_motion
        ms = MotionStitch(lambda kp_s, kp_d: kp_d)  # stitching is the last step and runs in JS on the result
        ms.setup(N_d=kw["N_d"], use_d_keys=kw["use_d_keys"], relative_d=kw["relative_d"], drive_eye=kw["drive_eye"],
                 delta_eye_arr=None,  # the network moves the eyes itself, blinks too (see acting.py)
                 fade_out_keys=tuple(kw["fade_out_keys"]), fade_type=kw["fade_type"], flag_stitching=kw["flag_stitching"],
                 is_image_flag=True, x_s_info=info["x_s_info_lst"][0], d0=first, ch_info=kw["ch_info"],
                 overall_ctrl_info=ctrl)
        ms.set_Nd(n)
        kp = [ms(info["x_s_info_lst"][0], motion[i], **self.gest[i]) for i in range(len(motion))]
        kp_s = np.concatenate([k[0] for k in kp]).astype(np.float32)
        kp_d = mouth.tipped(kp_s, np.concatenate([k[1] for k in kp]).astype(np.float32), shut)
        return to_js({"n": len(motion), "kp_s": to_js(kp_s.ravel()), "kp_d": to_js(kp_d.ravel())},
                     dict_converter=js.Object.fromEntries)


class Live:
    """The same planning for a conversation: the motion goes on for ever and can change its mind.

    Pictures are counted from the start. begin(feat, s) asks for the motion of the 80 pictures from s on; accept(answer, e)
    joins it to what was planned before (the makers' cross-fade, over FUSE pictures) and gives the control points up to e.
    """

    FUSE = 10
    LIPS = np.isin(np.repeat(np.arange(21), 3), (6, 12, 14, 17, 19, 20))[None]

    def __init__(self, avatar, emotion=None):
        self.a, kw, info = avatar, avatar.kw, avatar.info
        self.kw = kw
        self.ch = ConditionHandler(use_emo=True, use_sc=True, use_eye_open=True, use_eye_ball=True, seq_frames=80)
        self.ch.setup(info, _emotion(emotion, kw["emo"]), eye_f0_mode=kw["eye_f0_mode"], ch_info=kw["ch_info"])
        self.a2m = Audio2Motion(_Motion())
        self.a2m.setup(self.ch.x_s_info_0, overlap_v2=self.FUSE, fix_kp_cond=kw["fix_kp_cond"], fix_kp_cond_dim=kw["fix_kp_cond_dim"],
                       sampling_timesteps=10, online_mode=False, v_min_max_for_clip=kw["v_min_max_for_clip"], smo_k_d=kw["smo_k_d"])
        self.ms = MotionStitch(lambda kp_s, kp_d: kp_d)
        self.ms.setup(N_d=-1, use_d_keys=kw["use_d_keys"], relative_d=kw["relative_d"], drive_eye=kw["drive_eye"], delta_eye_arr=None,
                      fade_out_keys=tuple(kw["fade_out_keys"]), fade_type=kw["fade_type"],
                      flag_stitching=kw["flag_stitching"], is_image_flag=True, x_s_info=info["x_s_info_lst"][0], d0=None, ch_info=kw["ch_info"],
                      overall_ctrl_info=dict(kw["overall_ctrl_info"], pose_gain=HEAD))
        self.acts = Acting(random.randrange(10 ** 6))
        self.raw = np.zeros((0, 265), np.float32)   # the planned motion of the pictures from `zero` on
        self.zero = 0
        self.rest = None
        self.shown = None

    def react(self, what, s):
        self.acts.react(what, s)

    def begin(self, feat, s, said, at):
        """feat: the audio network's answer for these 80 pictures (80 x 1024). said: what is being said, from its beginning, picture `at`."""
        i = s - self.zero
        if i > len(self.raw):   # late: the last picture was held
            self.raw = np.concatenate([self.raw, np.repeat(self.raw[-1:], i - len(self.raw), 0)])
        self.s = s
        if i > 0:
            self.a2m.clip_idx = 1
            self.a2m._update_kp_cond(self.raw[None], i)
        self.gest = self.acts.choose(np.asarray(said.to_py(), np.float32), at, s, 80)
        self.ch.eye_open_seq = self.acts.eyes(self.ch.eye_open_lst[0], s, 80)
        heard = np.zeros((80, 1024), np.float32) if feat is None else np.asarray(feat.to_py(), np.float32).reshape(80, -1)
        cond = self.ch(heard, 0)
        if feat is None:   # the small motion network (mouth.worker.ts) hears for itself; it only needs the wishes for eyes and mood
            cond = cond[:, 1024:]
        return feeds(kp_cond=np.asarray(self.a2m.kp_cond, np.float32), aud_cond=cond[None].astype(np.float32))

    def accept(self, motion, e, voice, said=None, firm=0.0):
        """voice: per picture, 1 while it speaks, less while it is silent (as the makers' vad_alpha, but for the lips only, so that it still blinks)."""
        voice = np.asarray(voice.to_py(), np.float32)
        new = np.asarray(motion.to_py(), np.float32).reshape(80, 265).copy()
        i = self.s - self.zero
        n = min(self.FUSE, len(self.raw) - i)
        if n > 0:
            w = (np.arange(n, dtype=np.float32) / n)[:, None]
            new[:n] = self.raw[i:i + n] * (1 - w) + new[:n] * w
        self.raw = np.concatenate([self.raw[:i], new])[None]
        self.raw = self.a2m._smo(self.raw, i, self.raw.shape[1])[0][:e - self.zero]
        x = self.a.info["x_s_info_lst"][0]
        self.ms.idx = self.s
        plan = self.a2m.cvt_fmt(self.raw[None, i:])
        if self.rest is None:
            self.rest = plan[0]["exp"].copy()
        steady(plan, self.rest)
        if self.ms.d0 is None:   # all movement is measured from here: before the lips are pressed, or pressing them would cancel itself out
            self.ms.d0 = {k: v.copy() if hasattr(v, "copy") else v for k, v in plan[0].items()}
        if said is not None:
            mouth.join(plan, said.to_py(), self.rest, self.a.apart, self.a.press + firm, self.a.grin, self.a.wide)
        mouth.rest_shut(plan, voice, self.rest, self.a.hold(firm), self.a.warm())
        shut = [m.pop("shut", 0.0) for m in plan]
        kp = [self.ms(x, m, **g) for m, g in zip(plan, self.gest)]
        kp_d = mouth.tipped(kp[0][0], np.concatenate([k[1] for k in kp]).astype(np.float32), shut)
        if self.shown is not None:   # planned too late to join smoothly: what is on the screen glides over instead of jumping
            f, old = self.shown
            off = old[min(max(self.s - 1 - f, 0), len(old) - 1)] - kp_d[0]
            if np.linalg.norm(off) > 0.12:
                w = 0.5 + 0.5 * np.cos(np.pi * np.minimum(np.arange(len(kp_d)) / 12, 1))
                kp_d = (kp_d + w[:, None, None] * off).astype(np.float32)
        self.shown = self.s, kp_d
        if i > 300:   # nobody looks back that far
            self.raw, self.zero = self.raw[i - 50:], self.zero + i - 50
        return to_js({"n": len(kp), "from": self.s, "kp_s": to_js(np.concatenate([k[0] for k in kp]).astype(np.float32).ravel()),
                      "kp_d": to_js(kp_d.ravel())}, dict_converter=js.Object.fromEntries)
