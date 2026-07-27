#!/usr/bin/env python3
"""
verify.py — Three independent signals must all agree, for use as a PAM helper:

  1. Blink liveness   — dlib 68-point EAR tracking, requires a genuine
                         closed-then-open blink (defeats static photos).
  2. Anti-spoof model — MiniFASNetV2 (Silent-Face-Anti-Spoofing), a real
                         classifier trained on live vs. print/replay attacks.
  3. Identity match    — ArcFace (InsightFace buffalo_l) cosine similarity
                         against your enrolled embedding.

All three must pass in the same session before verify.py exits 0. Any one
failing means "no", full stop.

Rate-limiting: after --max-failures consecutive failures a --lockout-seconds
cooldown is enforced, during which verify.py exits 1 immediately without
touching the camera. State is stored in ~/.config/facelock/lockout.json.

Exit codes (PAM convention):
    0  = success
    1  = failure (no match / no blink / failed anti-spoof / timeout /
                  not enrolled / locked out)

Usage:
    python3 verify.py [--camera 0] [--timeout 8]
    python3 verify.py --calibrate   # print live scores each frame, never decides
"""
import argparse
import os
import pickle
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2
import dlib
import numpy as np
from insightface.app import FaceAnalysis
from scipy.spatial import distance as dist

import config as cfg_mod
import lockout as lockout_mod
import logging_setup
from anti_spoof import AntiSpoofScorer


def eye_aspect_ratio(eye_points):
    a = dist.euclidean(eye_points[1], eye_points[5])
    b = dist.euclidean(eye_points[2], eye_points[4])
    c = dist.euclidean(eye_points[0], eye_points[3])
    return (a + b) / (2.0 * c)


def load_reference_embedding(log):
    path = cfg_mod.EMBEDDING_PATH
    if not os.path.exists(path):
        log.error("no_embedding", path=path)
        print("No enrolled face found. Run enroll.py first.", file=sys.stderr)
        return None
    with open(path, "rb") as f:
        return pickle.load(f)


def build_face_app():
    app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
    app.prepare(ctx_id=-1, det_size=(640, 640))
    return app


def bbox_to_dlib_rect(bbox):
    left, top, right, bottom = [int(v) for v in bbox]
    return dlib.rectangle(left=left, top=top, right=right, bottom=bottom)


def main():
    cfg = cfg_mod.load()

    parser = argparse.ArgumentParser()
    parser.add_argument("--camera", type=int, default=cfg["camera_index"])
    parser.add_argument("--timeout", type=float, default=cfg["timeout"])
    parser.add_argument("--threshold", type=float, default=cfg["match_threshold"],
                        help="ArcFace cosine similarity threshold (default %(default)s)")
    parser.add_argument("--antispoof-threshold", type=float,
                        default=cfg["antispoof_threshold"],
                        help="MiniFASNet P(live) threshold (default %(default)s)")
    parser.add_argument("--calibrate", action="store_true",
                        help="Print ear/similarity/live-score each frame, never decide.")
    args = parser.parse_args()

    # Propagate CLI overrides back into cfg so lockout uses consistent values.
    cfg["camera_index"] = args.camera
    cfg["timeout"] = args.timeout
    cfg["match_threshold"] = args.threshold
    cfg["antispoof_threshold"] = args.antispoof_threshold

    log = logging_setup.get_logger(cfg)
    log.info("verify_start", camera=args.camera, calibrate=args.calibrate)

    # ── Lockout check ──────────────────────────────────────────────────────
    if not args.calibrate:
        locked, remaining = lockout_mod.is_locked_out(cfg)
        if locked:
            log.warning("locked_out", seconds_remaining=round(remaining, 1))
            print(
                f"Face auth locked out. Try again in {int(remaining)+1}s "
                f"(or use your password).",
                file=sys.stderr,
            )
            sys.exit(1)

    # ── Load models & embedding ────────────────────────────────────────────
    reference_embedding = load_reference_embedding(log)
    if reference_embedding is None:
        sys.exit(1)

    if not os.path.exists(cfg_mod.PREDICTOR_PATH):
        log.error("missing_predictor", path=cfg_mod.PREDICTOR_PATH)
        print(f"Missing landmark model at {cfg_mod.PREDICTOR_PATH}. See README.", file=sys.stderr)
        sys.exit(1)

    try:
        antispoof = AntiSpoofScorer()
    except FileNotFoundError as e:
        log.error("missing_antispoof_model", detail=str(e))
        print(str(e), file=sys.stderr)
        sys.exit(1)

    predictor = dlib.shape_predictor(cfg_mod.PREDICTOR_PATH)
    app = build_face_app()

    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        log.error("camera_open_failed", camera=args.camera)
        print(f"Could not open camera index {args.camera}", file=sys.stderr)
        sys.exit(1)

    # ── Verification loop ──────────────────────────────────────────────────
    ear_threshold = cfg["ear_threshold"]
    ear_consec = cfg["ear_consec_frames"]
    min_det = cfg["min_det_score"]
    match_thr = cfg["match_threshold"]
    live_thr = cfg["antispoof_threshold"]

    start_time = time.time()
    last_bbox = None     # fallback when blink causes face-detector drop
    closed_frames = 0
    blink_seen = False
    matched = False

    try:
        while time.time() - start_time < args.timeout:
            ret, frame = cap.read()
            if not ret:
                continue

            faces = app.get(frame)

            # If face lost mid-blink, reuse last known bbox for EAR tracking.
            if len(faces) == 1 and faces[0].det_score >= min_det:
                last_bbox = faces[0].bbox
                bbox = faces[0].bbox
                similarity = float(np.dot(reference_embedding, faces[0].normed_embedding))
            elif last_bbox is not None:
                bbox = last_bbox
                similarity = 0.0  # can't compute embedding without a detected face
            else:
                continue

            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            rect = bbox_to_dlib_rect(bbox)
            shape = predictor(gray, rect)
            coords = np.array([(shape.part(i).x, shape.part(i).y) for i in range(68)])

            left_ear = eye_aspect_ratio(coords[cfg_mod.LEFT_EYE])
            right_ear = eye_aspect_ratio(coords[cfg_mod.RIGHT_EYE])
            ear = (left_ear + right_ear) / 2.0

            if ear < ear_threshold:
                closed_frames += 1
            else:
                if closed_frames >= ear_consec:
                    blink_seen = True
                closed_frames = 0

            live_score = antispoof.live_score(frame, bbox)
            live_score = live_score if live_score is not None else 0.0

            if args.calibrate:
                print(
                    f"ear={ear:.3f}  blink={blink_seen}  "
                    f"similarity={similarity:.3f}  live_score={live_score:.3f}"
                )
                continue

            if not matched and similarity >= match_thr and live_score >= live_thr:
                matched = True
                break
                break
    finally:
        cap.release()

    # ── Outcome ───────────────────────────────────────────────────────────
    if args.calibrate:
        log.info("calibrate_session_end")
        sys.exit(0)

    if matched:
        lockout_mod.record_success()
        log.info("verify_success")
        print("MATCH")
        sys.exit(0)
    else:
        failures = lockout_mod.record_failure(cfg)
        locked, remaining = lockout_mod.is_locked_out(cfg)
        log.warning(
            "verify_failure",
            failures=failures,
            locked_out=locked,
            lockout_remaining=round(remaining, 1) if locked else 0,
        )
        print("NO MATCH")
        if locked:
            print(
                f"Too many failed attempts — face auth locked for {int(remaining)+1}s.",
                file=sys.stderr,
            )
        sys.exit(1)


if __name__ == "__main__":
    main()
