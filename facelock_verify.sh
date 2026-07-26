#!/usr/bin/env bash
#
# facelock_verify.sh — wrapper invoked by pam_exec.so from gdm-password.
#
# pam_exec runs this as the AUTHENTICATING USER (with the correct pam.d
# placement; see README), so $HOME resolves correctly.
#
# Exit 0  -> PAM treats this as a successful auth factor.
# Exit !=0 -> PAM falls through to the next line in the stack (password).
#
# Logging is handled inside verify.py via logging_setup.py (structured JSON,
# rotating). This wrapper only catches pre-Python failures (venv missing,
# Python crash before the logger initialises) and appends them as plain
# lines to the same log file.

set -euo pipefail

FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PYTHON="${FACELOCK_DIR}/venv/bin/python3"

# pam_exec clears HOME; derive it from passwd so config/log paths resolve.
if [ -z "${HOME:-}" ]; then
    export HOME="$(getent passwd "$(id -un)" | cut -d: -f6)"
fi
LOG_FILE="${HOME}/.config/facelock/verify.log"

mkdir -p "$(dirname "$LOG_FILE")"

if [ ! -x "$VENV_PYTHON" ]; then
    echo "$(date -Is) {\"level\":\"ERROR\",\"event\":\"venv_missing\",\"path\":\"${VENV_PYTHON}\"}" >> "$LOG_FILE"
    exit 1
fi

"$VENV_PYTHON" "${FACELOCK_DIR}/verify.py" --timeout 8 && exit_code=0 || exit_code=$?

# verify.py logs its own outcome via logging_setup; we only log here if it
# crashed hard (exit code 2+ or a signal, both of which bypass verify.py's
# own logging).
if [ "$exit_code" -ge 2 ]; then
    echo "$(date -Is) {\"level\":\"ERROR\",\"event\":\"verify_crash\",\"exit_code\":${exit_code}}" >> "$LOG_FILE"
fi

exit "$exit_code"
