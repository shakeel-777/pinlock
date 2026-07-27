#!/usr/bin/env bash
# facelock_check.sh — instant face check via the pre-loaded daemon.
# Falls back to verify.py if daemon isn't running.

SOCK="${XDG_RUNTIME_DIR:-/tmp}/facelock.sock"
FACELOCK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Try daemon first (instant — models already loaded)
if [ -S "$SOCK" ]; then
    result=$(python3 -c "
import socket
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(5)
try:
    s.connect('$SOCK')
    s.sendall(b'check')
    print(s.recv(1024).decode())
except: print('error')
" 2>/dev/null)
    [ "$result" = "ok" ] && exit 0
    exit 1
fi

# Fallback: slow direct verify
exec "${FACELOCK_DIR}/venv/bin/python3" "${FACELOCK_DIR}/verify.py" "$@"
