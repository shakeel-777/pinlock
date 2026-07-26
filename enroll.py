#!/usr/bin/env python3
"""
enroll.py — Capture a face embedding from the webcam using InsightFace's
ArcFace recognition model (buffalo_l) and store it locally.

Run as your normal user (NOT root). Writes to:
    ~/.config/facelock/embedding.pkl

Camera index defaults to the value in ~/.config/facelock/config.json
(key: "camera_index"), overridable with --camera.

Nothing captured here ever leaves the machine — InsightFace runs fully
offline via onnxruntime once its model pack is cached.

Usage:
    python3 enroll.py [--camera 0] [--samples 8]
"""
import argparse
import os
import pickle
import sys
import time

import cv2
import numpy as np
from insightface.app import FaceAnalysis

import config as cfg_mod


def build_face_app():
    app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
    app.prepare(ctx_id=-1, det_size=(640, 640))
    return app


def capture_samples(app, cfg: dict, camera_index: int, num_samples: int):
    cap = cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        print(f"ERROR: could not open camera index {camera_index}", file=sys.stderr)
        sys.exit(1)

    min_det = cfg["min_det_score"]
    embeddings = []
    print("Look at the camera. Capturing samples (press Ctrl+C to abort)...")

    attempts = 0
    max_attempts = num_samples * 25
    while len(embeddings) < num_samples and attempts < max_attempts:
        attempts += 1
        ret, frame = cap.read()
        if not ret:
            time.sleep(0.1)
            continue

        faces = app.get(frame)

        if len(faces) == 0:
            print(f"  [{len(embeddings)}/{num_samples}] no face detected, hold still...")
            time.sleep(0.2)
            continue
        if len(faces) > 1:
            print(f"  [{len(embeddings)}/{num_samples}] multiple faces — only one person should be in frame")
            time.sleep(0.2)
            continue

        face = faces[0]
        if face.det_score < min_det:
            time.sleep(0.15)
            continue

        embeddings.append(face.normed_embedding)
        print(f"  [{len(embeddings)}/{num_samples}] captured sample (det_score={face.det_score:.2f})")
        time.sleep(0.3)

    cap.release()

    if len(embeddings) < num_samples:
        print("ERROR: could not capture enough clean samples. Check lighting and camera index.", file=sys.stderr)
        sys.exit(1)

    return embeddings


def main():
    cfg = cfg_mod.load()

    parser = argparse.ArgumentParser()
    parser.add_argument("--camera", type=int, default=cfg["camera_index"],
                        help="Camera index (default from config)")
    parser.add_argument("--samples", type=int, default=8,
                        help="Number of samples to average (default 8)")
    args = parser.parse_args()

    os.makedirs(cfg_mod.CONFIG_DIR, mode=0o700, exist_ok=True)

    print("Loading InsightFace buffalo_l model pack (first run downloads ~300MB)...")
    app = build_face_app()

    embeddings = capture_samples(app, cfg, args.camera, args.samples)

    mean_embedding = np.mean(np.array(embeddings), axis=0)
    mean_embedding = mean_embedding / np.linalg.norm(mean_embedding)

    with open(cfg_mod.EMBEDDING_PATH, "wb") as f:
        pickle.dump(mean_embedding.astype(np.float32), f)
    os.chmod(cfg_mod.EMBEDDING_PATH, 0o600)

    print(f"\nEnrollment complete. Embedding saved to {cfg_mod.EMBEDDING_PATH}")
    print("Keep this file private — it's biometric data, even though it never leaves your machine.")
    print("\nNext: run `python3 verify.py --calibrate` a few times (as yourself, then try to")
    print("fool it) to see real similarity scores before picking a threshold.")


if __name__ == "__main__":
    main()
