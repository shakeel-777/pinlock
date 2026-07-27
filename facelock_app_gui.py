#!/usr/bin/env python3
"""
facelock_app_gui.py — Android-style app lock screen.
Shows a PIN keypad immediately while face verification runs in background.
Whichever succeeds first unlocks the app.

Uses the same lightweight ArcFace-only pipeline as verify_fast.py:
no dlib, no anti-spoof — loads in ~3 seconds.

Usage:
    python3 facelock_app_gui.py <app_name>
    Exit 0 = success (face or PIN), Exit 1 = denied
"""
import os
import sys
import threading
import time

# Ensure we can find project modules
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2
import numpy as np
import pickle
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, GLib, Gdk, Pango

import config as cfg_mod

# ── Paths ────────────────────────────────────────────────────────────────────
PIN_FILE = os.path.join(cfg_mod.CONFIG_DIR, "pin")

# ── CSS ──────────────────────────────────────────────────────────────────────
CSS = b"""
window {
    background-color: #0d0d0d;
}

.lock-icon {
    font-size: 64px;
    color: #ffffff;
}

.title-label {
    font-size: 22px;
    font-weight: 600;
    color: #cccccc;
    margin-top: 6px;
}

.app-label {
    font-size: 16px;
    color: #888888;
    margin-bottom: 28px;
}

.pin-dots {
    font-size: 34px;
    font-weight: bold;
    color: #ffffff;
    letter-spacing: 14px;
    margin-bottom: 32px;
}

.pin-dots.error {
    color: #ff4444;
}

.num-button {
    font-size: 26px;
    font-weight: 500;
    color: #ffffff;
    background-color: #1a1a1a;
    border: 1px solid #333333;
    border-radius: 50px;
    min-width: 90px;
    min-height: 90px;
    margin: 8px;
    transition: background-color 150ms;
}

.num-button:hover {
    background-color: #2a2a2a;
}

.num-button:active {
    background-color: #3a3a3a;
}

.num-button.confirm {
    background-color: #1a3a1a;
    border-color: #2d5a2d;
}

.num-button.confirm:hover {
    background-color: #2a4a2a;
}

.num-button.backspace {
    font-size: 22px;
}

.status-label {
    font-size: 15px;
    color: #666666;
    margin-top: 28px;
}

.status-label.success {
    color: #4caf50;
}

.status-label.denied {
    color: #ff4444;
}

.cancel-button {
    font-size: 13px;
    color: #888888;
    background: transparent;
    border: 1px solid #444444;
    border-radius: 20px;
    padding: 6px 24px;
}

.cancel-button:hover {
    color: #ffffff;
    border-color: #888888;
}
"""


# ── Face verification thread ─────────────────────────────────────────────────

class FaceVerifier(threading.Thread):
    """Runs ArcFace identity check in background. Same logic as verify_fast.py."""

    def __init__(self, cfg, on_match, on_timeout):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.on_match = on_match          # called via GLib.idle_add on success
        self.on_timeout = on_timeout      # called via GLib.idle_add on timeout
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        try:
            self._run_verify()
        except Exception:
            pass  # Camera or model failure → silent, PIN still works

    def _run_verify(self):
        # Load embedding
        emb_path = cfg_mod.EMBEDDING_PATH
        if not os.path.exists(emb_path):
            return
        with open(emb_path, "rb") as f:
            reference = pickle.load(f)

        # Load InsightFace (this takes ~2-3s — happens in background)
        from insightface.app import FaceAnalysis
        app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
        app.prepare(ctx_id=-1, det_size=(320, 320))

        camera_idx = self.cfg.get("camera_index", 0)
        cap = cv2.VideoCapture(camera_idx)
        if not cap.isOpened():
            return

        threshold = self.cfg.get("match_threshold", 0.38)
        timeout = 4.0
        start = time.time()

        try:
            while time.time() - start < timeout and not self._stop.is_set():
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
                    GLib.idle_add(self.on_match)
                    return
        finally:
            cap.release()

        # Timeout — face not recognized
        GLib.idle_add(self.on_timeout)


# ── Main GUI window ──────────────────────────────────────────────────────────

class LockScreen(Gtk.Window):
    def __init__(self, app_name):
        super().__init__(title="FaceLock")
        self.app_name = app_name
        self.pin_digits = ""
        self.stored_pin = self._read_pin()
        self.unlocked = False
        self.face_matched = False
        self.face_done = False

        # Window: fullscreen, always on top
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_keep_above(True)
        self.fullscreen()

        # Style
        style_provider = Gtk.CssProvider()
        style_provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            style_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        # ── Layout ────────────────────────────────────────────────────────
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        vbox.set_halign(Gtk.Align.CENTER)
        vbox.set_valign(Gtk.Align.CENTER)
        self.add(vbox)

        # Spacer top
        vbox.pack_start(Gtk.Label(), True, True, 0)

        # Lock icon
        icon = Gtk.Label(label="🔒")
        icon.get_style_context().add_class("lock-icon")
        vbox.pack_start(icon, False, False, 0)

        # Title
        title = Gtk.Label(label="FaceLock")
        title.get_style_context().add_class("title-label")
        vbox.pack_start(title, False, False, 0)

        # App name
        app_label = Gtk.Label(label=f"Unlock {self.app_name}?")
        app_label.get_style_context().add_class("app-label")
        vbox.pack_start(app_label, False, False, 6)

        # PIN dots
        self.dots_label = Gtk.Label(label="● ● ● ●")
        self.dots_label.get_style_context().add_class("pin-dots")
        vbox.pack_start(self.dots_label, False, False, 16)

        # Number pad (3 columns × 4 rows)
        grid = Gtk.Grid()
        grid.set_row_spacing(4)
        grid.set_column_spacing(4)
        grid.set_halign(Gtk.Align.CENTER)

        buttons = [
            ("1", 0, 0), ("2", 0, 1), ("3", 0, 2),
            ("4", 1, 0), ("5", 1, 1), ("6", 1, 2),
            ("7", 2, 0), ("8", 2, 1), ("9", 2, 2),
            ("⌫", 3, 0, "backspace"), ("0", 3, 1), ("✓", 3, 2, "confirm"),
        ]

        for btn_info in buttons:
            label = btn_info[0]
            row, col = btn_info[1], btn_info[2]
            btn = Gtk.Button(label=label)
            btn.get_style_context().add_class("num-button")

            if len(btn_info) > 3:
                extra = btn_info[3]
                if extra == "backspace":
                    btn.get_style_context().add_class("backspace")
                    btn.connect("clicked", self.on_backspace)
                elif extra == "confirm":
                    btn.get_style_context().add_class("confirm")
                    btn.connect("clicked", self.on_confirm)
            else:
                btn.connect("clicked", self.on_digit, label)

            grid.attach(btn, col, row, 1, 1)

        vbox.pack_start(grid, False, False, 0)

        # Status label
        self.status = Gtk.Label(label="😶  Scanning face…")
        self.status.get_style_context().add_class("status-label")
        vbox.pack_start(self.status, False, False, 24)

        # Spacer bottom
        vbox.pack_start(Gtk.Label(), True, True, 0)

        # Cancel button
        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.get_style_context().add_class("cancel-button")
        cancel_btn.connect("clicked", lambda b: self._deny("Cancelled"))
        cancel_btn.set_halign(Gtk.Align.CENTER)
        vbox.pack_start(cancel_btn, False, False, 16)

        # ── Keyboard events ───────────────────────────────────────────────
        self.connect("key-press-event", self.on_key_press)

        # ── Start face verification in background ─────────────────────────
        cfg = cfg_mod.load()
        self.verifier = FaceVerifier(cfg, self.on_face_match, self.on_face_timeout)
        self.verifier.start()

        # ── Auto-close if face scan finishes very fast ────────────────────
        GLib.timeout_add(200, self._check_timeout)

    # ── PIN handling ─────────────────────────────────────────────────────

    def _read_pin(self):
        try:
            with open(PIN_FILE) as f:
                return f.read().strip()
        except Exception:
            return None

    def _update_dots(self):
        filled = len(self.pin_digits)
        total = len(self.stored_pin) if self.stored_pin else 4
        dots = []
        for i in range(total):
            if i < filled:
                dots.append("●")
            else:
                dots.append("○")
        self.dots_label.set_label("  ".join(dots))
        self.dots_label.get_style_context().remove_class("error")

    def on_digit(self, btn, digit):
        if self.unlocked:
            return
        if self.stored_pin and len(self.pin_digits) < len(self.stored_pin):
            self.pin_digits += digit
            self._update_dots()
            # Auto-submit when all digits entered (Android-style)
            if len(self.pin_digits) == len(self.stored_pin):
                GLib.timeout_add(150, self._auto_confirm)
        elif not self.stored_pin:
            # No PIN set — digits accumulate up to 8 for potential future use
            if len(self.pin_digits) < 8:
                self.pin_digits += digit
                self._update_dots()

    def _auto_confirm(self):
        """Called after a brief delay to show the last dot before verifying."""
        if self.pin_digits == self.stored_pin:
            self._unlock("pin")
        else:
            self._shake_pin()

    def on_backspace(self, btn):
        if self.unlocked:
            return
        if self.pin_digits:
            self.pin_digits = self.pin_digits[:-1]
            self._update_dots()

    def on_confirm(self, btn):
        if self.unlocked:
            return
        if not self.stored_pin:
            self._deny("No PIN configured")
            return
        if self.pin_digits == self.stored_pin:
            self._unlock("pin")
        else:
            self._shake_pin()

    def _shake_pin(self):
        self.pin_digits = ""
        self._update_dots()
        self.dots_label.get_style_context().add_class("error")
        self.status.set_label("❌  Wrong PIN — try again")
        self.status.get_style_context().add_class("denied")

    def on_key_press(self, widget, event):
        if self.unlocked:
            return False
        key = Gdk.keyval_name(event.keyval)
        if key in ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9"):
            self.on_digit(None, key)
        elif key in ("BackSpace", "Delete"):
            self.on_backspace(None)
        elif key in ("Return", "KP_Enter"):
            self.on_confirm(None)
        elif key == "Escape":
            self._deny("Cancelled")
        return True

    # ── Face verification callbacks ──────────────────────────────────────

    def on_face_match(self):
        """Called from background thread via GLib.idle_add."""
        if self.unlocked:
            return False
        self.face_matched = True
        self.face_done = True
        self._unlock("face")
        return False

    def on_face_timeout(self):
        """Called from background thread via GLib.idle_add."""
        if self.unlocked:
            return False
        self.face_done = True
        ctx = self.status.get_style_context()
        ctx.remove_class("success")
        self.status.set_label("😶  Face not recognized — enter PIN")
        return False

    # ── Outcome ──────────────────────────────────────────────────────────

    def _unlock(self, method):
        self.unlocked = True
        if self.verifier and self.verifier.is_alive():
            self.verifier.stop()
        ctx = self.status.get_style_context()
        ctx.remove_class("denied")
        ctx.add_class("success")

        if method == "face":
            self.status.set_label("✅  Face matched!")
        else:
            self.status.set_label("✅  Unlocked!")

        # Brief flash then close
        GLib.timeout_add(400, self._exit_success)

    def _deny(self, reason=""):
        self.unlocked = True
        if self.verifier and self.verifier.is_alive():
            self.verifier.stop()
        ctx = self.status.get_style_context()
        ctx.add_class("denied")
        self.status.set_label(f"❌  {reason}" if reason else "❌  Denied")
        GLib.timeout_add(1200, self._exit_failure)

    def _check_timeout(self):
        """Safety: if face scan was instant (unlikely but handle it)."""
        if self.face_done and not self.face_matched and not self.unlocked:
            # Face scan finished, didn't match — PIN is the only way now.
            pass
        return self.unlocked  # stop polling once unlocked

    def _exit_success(self):
        self.close()
        Gtk.main_quit()
        sys.exit(0)

    def _exit_failure(self):
        self.close()
        Gtk.main_quit()
        sys.exit(1)


# ── Entry point ──────────────────────────────────────────────────────────────

def main():
    app_name = sys.argv[1] if len(sys.argv) > 1 else "app"
    win = LockScreen(app_name)
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    Gtk.main()
    sys.exit(1)  # Window closed without unlocking


if __name__ == "__main__":
    main()
