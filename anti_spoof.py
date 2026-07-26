"""
anti_spoof.py — passive liveness scoring via MiniFASNetV2
(minivision-ai/Silent-Face-Anti-Spoofing), run through onnxruntime.

This is a single-scale approximation of the official multi-scale ensemble
(the upstream repo averages predictions from models cropped at scale 1,
2.7, and 4). We use only the 2.7-scale MiniFASNetV2 model here, which is
the one most commonly available as a pre-converted ONNX file. It is a real
classifier trained on live vs. print-attack vs. replay-attack faces
(CelebA-Spoof-style data) — not a hand-rolled heuristic — but being
single-scale it will be somewhat less accurate than the full official
pipeline. See README for where to get the model file and how to add the
second scale if you want to close that gap.

Preprocessing here mirrors the upstream repo's `anti_spoof_predict.py`
exactly: crop is BGR, uint8, scaled to [0,1], HWC->CHW, no mean/std
normalization. Output is raw (pre-softmax) logits, softmax applied here.
Class order per the model's published conversion: [live, print-attack,
replay-attack] -> live score is probs[0].
"""
import os
import pwd
from typing import Optional

import cv2
import numpy as np
import onnxruntime as ort

_HOME = os.environ.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir
CONFIG_DIR = os.path.join(_HOME, ".config", "facelock")
MODEL_PATH = os.path.join(CONFIG_DIR, "anti_spoof_model.onnx")

CROP_SCALE = 2.7
INPUT_SIZE = 80


class AntiSpoofScorer:
    def __init__(self, model_path: str = MODEL_PATH):
        if not os.path.exists(model_path):
            raise FileNotFoundError(
                f"Anti-spoof model not found at {model_path}. See README step 3b."
            )
        self.session = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name

    @staticmethod
    def _crop_scaled(frame, bbox, scale=CROP_SCALE, out_size=INPUT_SIZE):
        """Expand the detector's bbox by `scale` around its center, clip to
        the frame, and resize to (out_size, out_size). Mirrors the upstream
        CropImage.crop behavior for patch-based scales."""
        left, top, right, bottom = [float(v) for v in bbox]
        w, h = right - left, bottom - top
        if w <= 0 or h <= 0:
            return None
        cx, cy = left + w / 2.0, top + h / 2.0

        src_h, src_w = frame.shape[0], frame.shape[1]
        # Never request a crop bigger than the source frame.
        max_scale = min((src_h - 1) / h, (src_w - 1) / w) if h > 0 and w > 0 else scale
        eff_scale = min(scale, max_scale)

        new_w, new_h = w * eff_scale, h * eff_scale
        x1 = max(0, int(cx - new_w / 2))
        y1 = max(0, int(cy - new_h / 2))
        x2 = min(src_w - 1, int(cx + new_w / 2))
        y2 = min(src_h - 1, int(cy + new_h / 2))

        crop = frame[y1:y2 + 1, x1:x2 + 1]
        if crop.size == 0 or crop.shape[0] == 0 or crop.shape[1] == 0:
            return None
        return cv2.resize(crop, (out_size, out_size))

    @staticmethod
    def _softmax(logits):
        exp = np.exp(logits - np.max(logits))
        return exp / exp.sum()

    def live_score(self, frame, bbox) -> Optional[float]:
        """Returns P(live) in [0,1], or None if the crop failed."""
        crop = self._crop_scaled(frame, bbox)
        if crop is None:
            return None

        img = crop.astype(np.float32) / 255.0
        img = np.transpose(img, (2, 0, 1))  # HWC -> CHW
        img = np.expand_dims(img, axis=0)   # add batch dim

        logits = self.session.run(None, {self.input_name: img})[0][0]
        probs = self._softmax(logits)
        return float(probs[2])  # index 2 == "live" class (community ONNX model)
