#!/usr/bin/env python3
"""
doctor.py — Self-test / diagnostic tool for facelock.

Checks every prerequisite and reports exactly what is and isn't ready.
Run this before wiring into PAM to make sure everything is set up correctly.

Usage:
    python3 doctor.py
    python3 doctor.py --camera 1   # test a non-default camera index

Exit codes:
    0  = all checks passed
    1  = one or more checks failed (details printed to stdout)
"""
import argparse
import os
import sys

PASS = "\033[32m✓\033[0m"
FAIL = "\033[31m✗\033[0m"
WARN = "\033[33m⚠\033[0m"


def check(label: str, ok: bool, detail: str = "") -> bool:
    icon = PASS if ok else FAIL
    msg = f"  {icon}  {label}"
    if detail:
        msg += f"\n       {detail}"
    print(msg)
    return ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--camera", type=int, default=None,
                        help="Camera index to test (default: from config)")
    args = parser.parse_args()

    print("facelock doctor — checking setup\n")
    failures = 0

    # ── Python imports ────────────────────────────────────────────────────
    print("[ Python dependencies ]")

    def try_import(module, pip_name=None):
        nonlocal failures
        try:
            __import__(module)
            return check(module, True)
        except ImportError:
            pkg = pip_name or module
            failures += 1
            return check(module, False, f"pip install {pkg}")

    try_import("cv2", "opencv-python")
    try_import("dlib")
    try_import("numpy")
    try_import("scipy")
    try_import("insightface")
    try_import("onnxruntime")

    # ── Config ────────────────────────────────────────────────────────────
    print("\n[ Configuration ]")
    try:
        import config as cfg_mod
        cfg = cfg_mod.load()
        check("config module", True)
        config_file_present = os.path.exists(cfg_mod.CONFIG_FILE)
        check(
            f"config file ({cfg_mod.CONFIG_FILE})",
            True,
            "(using defaults)" if not config_file_present else "found",
        )
    except Exception as e:
        failures += 1
        check("config module", False, str(e))
        cfg = {}
        cfg_mod = None

    # ── Required model files ──────────────────────────────────────────────
    print("\n[ Model files ]")
    if cfg_mod:
        emb_ok = os.path.exists(cfg_mod.EMBEDDING_PATH)
        failures += 0 if emb_ok else 1
        check(
            f"enrolled embedding ({cfg_mod.EMBEDDING_PATH})",
            emb_ok,
            "" if emb_ok else "Run: python3 enroll.py",
        )

        pred_ok = os.path.exists(cfg_mod.PREDICTOR_PATH)
        failures += 0 if pred_ok else 1
        check(
            f"dlib 68-point predictor ({cfg_mod.PREDICTOR_PATH})",
            pred_ok,
            "" if pred_ok else "See README step 3 to download shape_predictor_68_face_landmarks.dat",
        )

        spoof_ok = os.path.exists(cfg_mod.ANTISPOOF_MODEL_PATH)
        failures += 0 if spoof_ok else 1
        check(
            f"anti-spoof ONNX model ({cfg_mod.ANTISPOOF_MODEL_PATH})",
            spoof_ok,
            "" if spoof_ok else "See README step 4 to get anti_spoof_model.onnx",
        )

    # ── Embedding validity ────────────────────────────────────────────────
    if cfg_mod and os.path.exists(cfg_mod.EMBEDDING_PATH):
        print("\n[ Embedding ]")
        try:
            import pickle
            import numpy as np
            with open(cfg_mod.EMBEDDING_PATH, "rb") as f:
                emb = pickle.load(f)
            shape_ok = hasattr(emb, "shape") and len(emb.shape) == 1 and emb.shape[0] == 512
            check("shape (512,)", shape_ok,
                  f"got shape {getattr(emb, 'shape', 'unknown')}" if not shape_ok else "")
            norm = float(np.linalg.norm(emb)) if hasattr(emb, "shape") else 0
            norm_ok = abs(norm - 1.0) < 0.01
            check(f"unit-norm ({norm:.4f})", norm_ok,
                  "embedding may not have been re-normalized after averaging" if not norm_ok else "")
            if not shape_ok or not norm_ok:
                failures += 1
        except Exception as e:
            failures += 1
            check("load embedding", False, str(e))

    # ── Anti-spoof model loads ────────────────────────────────────────────
    if cfg_mod and os.path.exists(cfg_mod.ANTISPOOF_MODEL_PATH):
        print("\n[ Anti-spoof model ]")
        try:
            from anti_spoof import AntiSpoofScorer
            AntiSpoofScorer()
            check("model loads via onnxruntime", True)
        except Exception as e:
            failures += 1
            check("model loads via onnxruntime", False, str(e))

    # ── Camera ────────────────────────────────────────────────────────────
    print("\n[ Camera ]")
    camera_index = args.camera if args.camera is not None else cfg.get("camera_index", 0)
    try:
        import cv2
        cap = cv2.VideoCapture(camera_index)
        opened = cap.isOpened()
        if opened:
            ret, frame = cap.read()
            cap.release()
            frame_ok = ret and frame is not None and frame.size > 0
            check(f"camera {camera_index} opens", opened)
            check(f"camera {camera_index} reads a frame", frame_ok,
                  f"shape={frame.shape}" if frame_ok else "no frame returned")
            if not frame_ok:
                failures += 1
        else:
            failures += 1
            cap.release()
            check(f"camera {camera_index} opens", False,
                  f"Try --camera with a different index (0, 1, 2…)")
    except Exception as e:
        failures += 1
        check(f"camera {camera_index}", False, str(e))

    # ── Lockout state ────────────────────────────────────────────────────
    print("\n[ Lockout state ]")
    try:
        import lockout as lockout_mod
        locked, remaining = lockout_mod.is_locked_out(cfg)
        fail_count = lockout_mod.failure_count()
        if locked:
            print(f"  {WARN}  currently locked out — {int(remaining)+1}s remaining, {fail_count} failures")
        else:
            check(f"not locked out ({fail_count} recorded failure(s))", True)
    except Exception as e:
        failures += 1
        check("lockout module", False, str(e))

    # ── Summary ──────────────────────────────────────────────────────────
    print()
    if failures == 0:
        print(f"{PASS} All checks passed — facelock is ready.")
    else:
        print(f"{FAIL} {failures} check(s) failed — fix the issues above before using facelock.")
    sys.exit(0 if failures == 0 else 1)


if __name__ == "__main__":
    main()
