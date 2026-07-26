#!/usr/bin/env bash
# install.sh — Safe installer for facelock.
#
# What this does:
#   1. Validates you're NOT running as root.
#   2. Creates the virtualenv and installs Python dependencies.
#   3. Creates ~/.config/facelock/ with correct permissions.
#   4. Makes scripts executable.
#   5. Reminds you of the manual steps (landmark model, anti-spoof model,
#      enroll, calibrate) before recommending you touch PAM.
#
# What this does NOT do automatically:
#   - Edit /etc/pam.d/gdm-password  (that's intentional — see step 8 below)
#   - Download binary model files   (you choose which source to trust)
#
# Usage:
#   bash install.sh [--camera N]
#
# After running this, follow the numbered steps it prints.

set -euo pipefail

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CAMERA_INDEX=0

for arg in "$@"; do
    case "$arg" in
        --camera=*) CAMERA_INDEX="${arg#*=}" ;;
        --camera)   shift; CAMERA_INDEX="$1" ;;
    esac
done

# ── Safety checks ────────────────────────────────────────────────────────
if [ "$(id -u)" -eq 0 ]; then
    echo "ERROR: do not run install.sh as root. Run as your normal user." >&2
    exit 1
fi

echo "=== facelock installer ==="
echo "Installing to: $FACELOCK_DIR"
echo "User:          $USER"
echo ""

# ── Virtualenv ───────────────────────────────────────────────────────────
VENV="${FACELOCK_DIR}/venv"
if [ -d "$VENV" ]; then
    echo "[1/4] Virtualenv already exists at $VENV — skipping creation."
else
    echo "[1/4] Creating virtualenv..."
    python3 -m venv "$VENV"
fi

echo "[2/4] Installing Python dependencies (dlib compiles from source, ~5-10 min)..."
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install insightface onnxruntime opencv-python dlib scipy numpy

# ── Config directory ─────────────────────────────────────────────────────
CONFIG_DIR="${HOME}/.config/facelock"
echo "[3/4] Creating config directory at $CONFIG_DIR..."
mkdir -p "$CONFIG_DIR"
chmod 700 "$CONFIG_DIR"

# Write a default config.json only if one doesn't exist yet.
CONFIG_FILE="${CONFIG_DIR}/config.json"
if [ ! -f "$CONFIG_FILE" ]; then
    cat > "$CONFIG_FILE" << JSON
{
    "camera_index": ${CAMERA_INDEX},
    "timeout": 8.0,
    "match_threshold": 0.38,
    "antispoof_threshold": 0.85,
    "max_failures": 5,
    "lockout_seconds": 30
}
JSON
    chmod 600 "$CONFIG_FILE"
    echo "    Created default config at $CONFIG_FILE"
else
    echo "    Config already exists at $CONFIG_FILE — not overwritten."
fi

# ── Permissions ──────────────────────────────────────────────────────────
echo "[4/4] Making scripts executable..."
chmod +x "${FACELOCK_DIR}/facelock_verify.sh"
chmod +x "${FACELOCK_DIR}/install.sh"
chmod +x "${FACELOCK_DIR}/uninstall.sh"

# ── Next steps ──────────────────────────────────────────────────────────
echo ""
echo "=== Installation complete. Now follow these steps: ==="
echo ""
echo "STEP A — Get the dlib landmark model:"
echo "  cd ~/.config/facelock"
echo "  curl -L -o shape_predictor_68_face_landmarks.dat.bz2 \\"
echo "    http://dlib.net/files/shape_predictor_68_face_landmarks.dat.bz2"
echo "  bunzip2 shape_predictor_68_face_landmarks.dat.bz2"
echo ""
echo "STEP B — Get the anti-spoof ONNX model:"
echo "  Search GitHub/Hugging Face for: Silent-Face-Anti-Spoofing onnx"
echo "  Place the file at: ~/.config/facelock/anti_spoof_model.onnx"
echo "  Verify: python3 -c \"import onnxruntime as ort; \\"
echo "    ort.InferenceSession('\$HOME/.config/facelock/anti_spoof_model.onnx')\""
echo ""
echo "STEP C — Run the doctor to confirm setup:"
echo "  source $VENV/bin/activate"
echo "  python3 ${FACELOCK_DIR}/doctor.py"
echo ""
echo "STEP D — Enroll your face:"
echo "  python3 ${FACELOCK_DIR}/enroll.py"
echo ""
echo "STEP E — Calibrate and test BEFORE touching PAM:"
echo "  python3 ${FACELOCK_DIR}/verify.py --calibrate"
echo "  python3 ${FACELOCK_DIR}/verify.py"
echo ""
echo "STEP F — Wire into PAM (read README step 8 carefully first):"
echo "  sudo nano /etc/pam.d/gdm-password"
echo "  # Add the line from pam-gdm-password.snippet ABOVE existing auth lines."
echo "  # Keep a root terminal open until you've confirmed it works."
echo ""
echo "See README.md for full details, calibration guidance, and the uninstall procedure."
