#!/usr/bin/env python3
"""
facelock_daemon.py — Pre-loaded face verification daemon.
Loads all AI models once at startup, then accepts check requests
via a Unix socket. Eliminates the 5-10 second model-load delay
on every verify attempt.

Usage:
    python3 facelock_daemon.py          # start daemon
    echo check | nc -U /tmp/facelock.sock   # trigger face check

Exit codes from check: 0=matched, 1=not matched
"""
import json
import os
import pickle
import socket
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

SOCKET_PATH = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "facelock.sock")
CAMERA_INDEX = 0
TIMEOUT = 4.0
MATCH_THRESHOLD = 0.38
LIVE_THRESHOLD = 0.85

# ── Model loading (once) ─────────────────────────────────────────────────────
print("[facelock_daemon] Loading models...", file=sys.stderr)

app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
app.prepare(ctx_id=-1, det_size=(640, 640))

predictor = dlib.shape_predictor(cfg_mod.PREDICTOR_PATH)
antispoof = AntiSpoofScorer()

# Load embedding
with open(cfg_mod.EMBEDDING_PATH, "rb") as f:
    reference = pickle.load(f)

print("[facelock_daemon] Models loaded. Ready.", file=sys.stderr)
sys.stderr.flush()


def verify() -> bool:
    """Run one face verification attempt. Returns True on match."""
    cfg = cfg_mod.load()
    cap = cv2.VideoCapture(CAMERA_INDEX)
    if not cap.isOpened():
        return False

    start = time.time()
    try:
        while time.time() - start < TIMEOUT:
            ret, frame = cap.read()
            if not ret:
                continue

            faces = app.get(frame)
            if len(faces) != 1:
                continue
            face = faces[0]
            if face.det_score < 0.4:
                continue

            similarity = float(np.dot(reference, face.normed_embedding))
            live_score = antispoof.live_score(frame, face.bbox) or 0.0

            if similarity >= MATCH_THRESHOLD and live_score >= LIVE_THRESHOLD:
                return True
    finally:
        cap.release()
    return False


# ── Socket server ─────────────────────────────────────────────────────────────
if os.path.exists(SOCKET_PATH):
    os.unlink(SOCKET_PATH)

server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
server.bind(SOCKET_PATH)
os.chmod(SOCKET_PATH, 0o600)
server.listen(1)

print(f"[facelock_daemon] Listening on {SOCKET_PATH}", file=sys.stderr)

while True:
    conn, _ = server.accept()
    try:
        data = conn.recv(1024).decode().strip()
        if data == "check":
            matched = verify()
            conn.sendall(b"ok" if matched else b"no")
        elif data == "ping":
            conn.sendall(b"pong")
        else:
            conn.sendall(b"unknown")
    except Exception:
        conn.sendall(b"error")
    finally:
        conn.close()
