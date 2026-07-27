#!/usr/bin/env python3
"""
verify_fast.py — Lightweight face verification (ArcFace only).
No dlib, no anti-spoof model. Loads in ~3 seconds instead of ~10.
For app lock where speed matters more than anti-spoof.
"""
import os, pickle, sys, time

# Ensure we can find project modules regardless of working directory
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2
import numpy as np
from insightface.app import FaceAnalysis
import config as cfg_mod

def main():
    cfg = cfg_mod.load()
    path = cfg_mod.EMBEDDING_PATH
    if not os.path.exists(path):
        print("NO MATCH", file=sys.stderr)
        sys.exit(1)
    with open(path, "rb") as f:
        reference = pickle.load(f)

    app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
    app.prepare(ctx_id=-1, det_size=(320, 320))  # smaller = faster detection

    cap = cv2.VideoCapture(cfg.get("camera_index", 0))
    if not cap.isOpened():
        sys.exit(1)

    start = time.time()
    timeout = 4.0
    threshold = cfg.get("match_threshold", 0.38)

    try:
        while time.time() - start < timeout:
            ret, frame = cap.read()
            if not ret:
                continue
            faces = app.get(frame)
            if len(faces) != 1:
                continue
            face = faces[0]
            if face.det_score < 0.4:
                continue
            sim = float(np.dot(reference, face.normed_embedding))
            if sim >= threshold:
                print("MATCH")
                sys.exit(0)
    finally:
        cap.release()

    print("NO MATCH")
    sys.exit(1)

if __name__ == "__main__":
    main()
