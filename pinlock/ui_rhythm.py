"""Ghostty-glass Cairo waveform RhythmTap verification and 2-take enrollment UI (GTK4)."""
import math
import time
from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gtk

from . import config as _cfg
from . import rhythm as _rhythm
from .ui_common import MOD_MASK, GlassPadBase

_RIPPLE_LIFE_S = 0.52


class RhythmPulseBar(Gtk.DrawingArea):
    """Reactive Ghostty-glass Cairo pulse strip with stealth and setup pip modes."""

    def __init__(self, *, stealth: bool = True) -> None:
        super().__init__()
        self._stealth = stealth
        self._beat_count = 0
        self._state = "normal"  # "normal" | "success" | "error"
        self._ripples: list[float] = []
        self._auto_deadline: float | None = None
        self._auto_window_s = 0.95
        self._tick_id: int | None = None

        self.set_content_height(46)
        self.set_hexpand(True)
        self.set_draw_func(self._on_draw)
        self.connect("destroy", lambda _w: self._stop_tick())

    def set_stealth(self, stealth: bool) -> None:
        self._stealth = stealth
        self.queue_draw()

    def set_state(self, state: str) -> None:
        self._state = state
        self.queue_draw()

    def set_beat_count(self, count: int) -> None:
        self._beat_count = max(0, count)
        self.queue_draw()

    def pulse(self, beat_count: int) -> None:
        now = time.monotonic()
        self._beat_count = beat_count
        self._state = "normal"
        self._ripples = [t for t in self._ripples if (now - t) < _RIPPLE_LIFE_S]
        self._ripples.append(now)
        self._ensure_tick()
        self.queue_draw()

    def start_auto_progress(self, window_ms: int) -> None:
        self._auto_window_s = max(0.2, window_ms / 1000.0)
        self._auto_deadline = time.monotonic() + self._auto_window_s
        self._ensure_tick()
        self.queue_draw()

    def clear_auto_progress(self) -> None:
        self._auto_deadline = None
        self.queue_draw()

    def reset(self) -> None:
        self._beat_count = 0
        self._state = "normal"
        self._ripples.clear()
        self._auto_deadline = None
        self._stop_tick()
        self.queue_draw()

    def _ensure_tick(self) -> None:
        if self._tick_id is None:
            self._tick_id = self.add_tick_callback(self._on_tick)

    def _stop_tick(self) -> None:
        if self._tick_id is not None:
            self.remove_tick_callback(self._tick_id)
            self._tick_id = None

    def _on_tick(self, _widget, _clock) -> bool:
        now = time.monotonic()
        self._ripples = [t for t in self._ripples if (now - t) < _RIPPLE_LIFE_S]
        active = bool(self._ripples) or (self._auto_deadline is not None and now < self._auto_deadline)
        self.queue_draw()
        if not active:
            self._tick_id = None
            return False
        return True

    def _palette(self) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        if self._state == "success":
            return (0.29, 0.87, 0.50), (0.53, 0.94, 0.67)
        if self._state == "error":
            return (0.97, 0.44, 0.44), (0.99, 0.65, 0.65)
        return (0.50, 0.78, 1.00), (0.37, 0.92, 0.83)

    def _on_draw(self, _area, ctx, w: int, h: int) -> None:
        now = time.monotonic()
        cy = h * 0.52
        c1, c2 = self._palette()

        # Calm horizontal obsidian waveguide baseline
        ctx.set_line_width(1.2)
        ctx.set_source_rgba(c1[0], c1[1], c1[2], 0.25)
        ctx.move_to(10, cy)
        ctx.line_to(w - 10, cy)
        ctx.stroke()

        # Animated harmonic waveform modulated ONLY by recent transient ripples
        energy = 0.0
        for t0 in self._ripples:
            age = max(0.0, (now - t0) / _RIPPLE_LIFE_S)
            if age < 1.0:
                energy += math.sin(age * math.pi) * (1.0 - age * 0.5)
        energy = min(1.3, energy)

        if energy > 0.01:
            ctx.set_line_width(2.0)
            ctx.set_source_rgba(c2[0], c2[1], c2[2], min(0.95, 0.45 + energy * 0.5))
            pts = 56
            phase = now * 16.0
            for i in range(pts + 1):
                frac = i / pts
                px = 10.0 + frac * max(1, w - 20)
                env = math.sin(frac * math.pi) ** 1.4
                amp = env * energy * (h * 0.34) * math.sin(frac * math.pi * 6.0 - phase)
                py = cy + amp
                if i == 0:
                    ctx.move_to(px, py)
                else:
                    ctx.line_to(px, py)
            ctx.stroke()

            # Soft glowing center halo
            newest = self._ripples[-1]
            age0 = max(0.0, min(1.0, (now - newest) / _RIPPLE_LIFE_S))
            rad = 6.0 + age0 * min(w * 0.28, 72.0)
            ctx.set_line_width(1.6)
            ctx.set_source_rgba(c1[0], c1[1], c1[2], (1.0 - age0) * 0.65)
            ctx.arc(w * 0.5, cy, rad, 0, 2 * math.pi)
            ctx.stroke()

        # In non-stealth / setup mode, show crisp glowing pips cleanly
        if not self._stealth and self._beat_count > 0:
            shown = min(self._beat_count, _rhythm.MAX_TAPS)
            spacing = min(18.0, (w - 36.0) / max(1, shown))
            start_x = (w - (shown - 1) * spacing) * 0.5
            for idx in range(shown):
                px = start_x + idx * spacing
                ctx.set_source_rgba(c2[0], c2[1], c2[2], 0.92)
                ctx.arc(px, cy, 4.0, 0, 2 * math.pi)
                ctx.fill()

        # Subtle bottom auto-submit progress hairline after >= MIN_TAPS
        if self._auto_deadline is not None:
            rem = max(0.0, self._auto_deadline - now)
            frac = max(0.0, min(1.0, 1.0 - (rem / self._auto_window_s)))
            ctx.set_line_width(2.0)
            ctx.set_source_rgba(c2[0], c2[1], c2[2], 0.72)
            ctx.move_to(12, h - 4)
            ctx.line_to(12 + (w - 24) * frac, h - 4)
            ctx.stroke()


class RhythmPadView(GlassPadBase):
    """Compact Ghostty-glass RhythmTap unlock view with key-repeat guard and PIN fallback."""

    def __init__(
        self,
        *,
        title: str,
        subtitle: str,
        icon_ref: str = "changes-prevent-symbolic",
        app_id_for_log: str = "pinlock",
        cancel_label: str = "Cancel",
        on_unlocked: Callable[[], None],
        on_cancel: Callable[[], None] | None = None,
        on_switch_to_pin: Callable[[], None] | None = None,
    ) -> None:
        info = _rhythm.get_rhythm_info()
        key_hint = info["key_label"] if info and info["trigger_key"] == "space" else "your rhythm key"
        prompt = f"Tap {key_hint} beat · Enter submits"

        super().__init__(
            title=title,
            subtitle=subtitle,
            icon_ref=icon_ref,
            default_prompt=prompt,
        )
        self._app_id = app_id_for_log
        self._on_unlocked = on_unlocked
        self._on_cancel = on_cancel
        self._on_switch_to_pin = on_switch_to_pin
        self._timestamps: list[float] = []
        self._attempt_key: str | None = None
        self._key_down: str | None = None
        self._auto_tid: int | None = None

        self._bar_frame = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._bar_frame.add_css_class("pin-bar")
        self._bar_frame.set_halign(Gtk.Align.FILL)
        self._bar_frame.set_margin_top(4)

        self._pulse_bar = RhythmPulseBar(stealth=bool(self._cfg.get("rhythm_stealth", True)))
        self._bar_frame.append(self._pulse_bar)

        self._reset_btn = Gtk.Button(label="⌫")
        self._reset_btn.add_css_class("glass-pill")
        self._reset_btn.set_tooltip_text("Reset rhythm")
        self._reset_btn.set_can_focus(False)
        self._reset_btn.connect("clicked", lambda _b: self._reset_attempt())
        self._bar_frame.append(self._reset_btn)
        self.append(self._bar_frame)

        self.append(self._status_lbl)

        hint = Gtk.Label(label="Pause briefly or press Enter · Esc: cancel")
        hint.add_css_class("hint-text")
        self.append(hint)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        actions.set_halign(Gtk.Align.CENTER)
        actions.set_margin_top(2)

        if self._on_cancel is not None:
            cancel_btn = Gtk.Button(label=cancel_label)
            cancel_btn.add_css_class("glass-pill")
            cancel_btn.set_can_focus(False)
            cancel_btn.connect("clicked", lambda _b: self._on_cancel())
            actions.append(cancel_btn)

        if self._on_switch_to_pin is not None:
            pin_btn = Gtk.Button(label="Use PIN")
            pin_btn.add_css_class("glass-pill")
            pin_btn.set_can_focus(False)
            pin_btn.connect("clicked", lambda _b: self._on_switch_to_pin())
            actions.append(pin_btn)

        self._unlock_btn = Gtk.Button(label="Unlock")
        self._unlock_btn.add_css_class("glass-pill")
        self._unlock_btn.add_css_class("active-filter")
        self._unlock_btn.set_can_focus(False)
        self._unlock_btn.connect("clicked", lambda _b: self._submit())
        actions.append(self._unlock_btn)
        self.append(actions)

        self._sync_lockout_state()

    def attach_key_controller(self, widget: Gtk.Widget) -> Gtk.EventControllerKey:
        """Bind rhythm taps using CAPTURE phase and key-release tracking to block key-repeat."""
        ctrl = Gtk.EventControllerKey()
        ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        ctrl.connect("key-pressed", self._on_key_pressed)
        ctrl.connect("key-released", self._on_key_released)
        widget.add_controller(ctrl)
        return ctrl

    def _on_key_released(self, _ctrl, keyval: int, _keycode: int, _state: Gdk.ModifierType) -> None:
        norm = _rhythm.normalize_key_name(Gdk.keyval_name(keyval))
        if norm is not None and self._key_down == norm:
            self._key_down = None

    def _on_key_pressed(self, _ctrl, keyval: int, _keycode: int, state: Gdk.ModifierType) -> bool:
        if not self.get_mapped():
            return False
        if state & MOD_MASK:
            return False
        if self._busy:
            return True

        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._submit()
            return True
        if keyval in (Gdk.KEY_BackSpace, Gdk.KEY_Delete):
            self._reset_attempt()
            return True
        if keyval == Gdk.KEY_Escape and self._on_cancel is not None:
            self._on_cancel()
            return True

        norm = _rhythm.normalize_key_name(Gdk.keyval_name(keyval))
        if norm is not None:
            if self._key_down == norm:
                return True  # ignore OS auto-repeat while key stays held
            self._key_down = norm
            self._record_tap(norm)
            return True
        return False

    def _set_input_enabled(self, enabled: bool) -> None:
        self._reset_btn.set_sensitive(enabled)
        self._unlock_btn.set_sensitive(enabled)

    def _on_visual_state(self, state: str) -> None:
        self._bar_frame.remove_css_class("pin-bar-error")
        self._bar_frame.remove_css_class("pin-bar-success")
        if state == "error":
            self._bar_frame.add_css_class("pin-bar-error")
        elif state == "success":
            self._bar_frame.add_css_class("pin-bar-success")
        self._pulse_bar.set_state(state)

    def _on_lockout_cleared(self) -> None:
        self._timestamps.clear()
        self._attempt_key = None
        self._pulse_bar.reset()

    def _cancel_auto_submit(self) -> None:
        self._cancel_timer(self._auto_tid)
        self._auto_tid = None
        self._pulse_bar.clear_auto_progress()

    def _record_tap(self, key_name: str, now: float | None = None) -> None:
        if self._busy or self._sync_lockout_state():
            return
        t = time.monotonic() if now is None else now
        if self._timestamps and (t - self._timestamps[-1]) > _rhythm.MAX_GAP_S:
            self._timestamps.clear()
            self._attempt_key = None
        if self._attempt_key is None:
            self._attempt_key = key_name
        elif key_name != self._attempt_key:
            # Switching key mid-attempt invalidates the key match silently
            self._attempt_key = "__mismatch__"

        if len(self._timestamps) >= _rhythm.MAX_TAPS:
            self._submit()
            return

        self._timestamps.append(t)
        self._on_visual_state("normal")
        self._pulse_bar.pulse(len(self._timestamps))
        self._set_status(self._default_prompt)

        self._cancel_auto_submit()
        if len(self._timestamps) >= _rhythm.MIN_TAPS:
            wait_ms = int(self._cfg.get("rhythm_auto_submit_ms", 950))
            self._pulse_bar.start_auto_progress(wait_ms)
            self._auto_tid = self._schedule_once(wait_ms, self._on_auto_timeout)

    def _on_auto_timeout(self) -> None:
        self._auto_tid = None
        self._pulse_bar.clear_auto_progress()
        self._submit()

    def _reset_attempt(self) -> None:
        if self._busy or self._sync_lockout_state():
            return
        self._cancel_auto_submit()
        self._timestamps.clear()
        self._attempt_key = None
        self._on_visual_state("normal")
        self._pulse_bar.reset()
        self._set_status(self._default_prompt)

    def _submit(self) -> None:
        if self._busy or self._sync_lockout_state():
            return
        self._cancel_auto_submit()
        if not self._timestamps:
            return
        result = _rhythm.verify_rhythm(
            self._timestamps,
            key_name=self._attempt_key or "space",
            app_name=self._app_id,
            cfg=self._cfg,
        )
        if result.ok:
            self._busy = True
            self._on_visual_state("success")
            self._set_status("Unlocked", "success")
            self._schedule_once(140, self._on_unlocked)
            return

        self._timestamps.clear()
        self._attempt_key = None
        self._pulse_bar.reset()
        self._on_visual_state("error")
        self._set_status(result.reason, "error")
        self._trigger_shake(self._bar_frame)
        if result.locked_out:
            self._sync_lockout_state()


class RhythmSetupDialog(Adw.Dialog):
    """2-take calibration dialog for setting and verifying a RhythmTap cadence."""

    def __init__(self, parent_win: Gtk.Window, *, on_saved: Callable[[str], None]) -> None:
        super().__init__(title="Setup RhythmTap")
        self.set_content_width(440)
        self._parent_win = parent_win
        self._on_saved = on_saved

        cfg = _cfg.load()
        existing = _rhythm.get_rhythm_info()
        self._trigger_key = existing["trigger_key"] if existing else "space"
        self._binding_key = False
        self._key_down: str | None = None
        self._stage = "take1"  # "take1" | "take2" | "ready"
        self._ready_at = 0.0
        self._take1: list[float] = []
        self._take2: list[float] = []
        self._active_taps: list[float] = []

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        content.set_margin_top(16)
        content.set_margin_bottom(18)
        content.set_margin_start(18)
        content.set_margin_end(18)

        header_sub = Gtk.Label(
            label="Tap a memorable 4–12 beat cadence twice (e.g. tap-tap ... tap-tap-tap).",
            xalign=0,
        )
        header_sub.add_css_class("glass-subtitle")
        header_sub.set_wrap(True)
        content.append(header_sub)

        # Key picker + stealth option
        opts = Adw.PreferencesGroup()
        self._key_row = Adw.ActionRow(title="Trigger Key", subtitle="Any non-reserved key (Space is stealthiest)")
        self._key_btn = Gtk.Button(label=_rhythm.key_display_name(self._trigger_key))
        self._key_btn.add_css_class("glass-pill")
        self._key_btn.set_valign(Gtk.Align.CENTER)
        self._key_btn.set_can_focus(False)
        self._key_btn.connect("clicked", lambda _b: self._enter_key_bind_mode())
        self._key_row.add_suffix(self._key_btn)
        opts.add(self._key_row)

        self._stealth_row = Adw.SwitchRow(
            title="Stealth Unlock Bar",
            subtitle="Hide beat count pips while unlocking apps",
        )
        self._stealth_row.set_active(bool(cfg.get("rhythm_stealth", True)))
        opts.add(self._stealth_row)
        content.append(opts)

        # Live Waveform Strip (non-stealth during setup so user sees tap feedback)
        self._bar_frame = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._bar_frame.add_css_class("pin-bar")
        self._pulse_bar = RhythmPulseBar(stealth=False)
        self._bar_frame.append(self._pulse_bar)
        content.append(self._bar_frame)

        self._status = Gtk.Label(
            label=f"Take 1/2: Tap beats on [{_rhythm.key_display_name(self._trigger_key)}], then press Enter"
        )
        self._status.add_css_class("status-text")
        self._status.set_wrap(True)
        content.append(self._status)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        actions.set_halign(Gtk.Align.END)

        self._redo_btn = Gtk.Button(label="Start Over")
        self._redo_btn.add_css_class("glass-pill")
        self._redo_btn.set_can_focus(False)
        self._redo_btn.connect("clicked", lambda _b: self._reset_all())
        actions.append(self._redo_btn)

        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.add_css_class("glass-pill")
        cancel_btn.set_can_focus(False)
        cancel_btn.connect("clicked", lambda _b: self.close())
        actions.append(cancel_btn)

        self._save_btn = Gtk.Button(label="Save Rhythm")
        self._save_btn.add_css_class("glass-pill")
        self._save_btn.add_css_class("active-filter")
        self._save_btn.set_can_focus(False)
        self._save_btn.set_sensitive(False)
        self._save_btn.connect("clicked", lambda _b: self._save_rhythm())
        actions.append(self._save_btn)
        content.append(actions)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        toolbar.set_content(content)
        self.set_child(toolbar)

        ctrl = Gtk.EventControllerKey()
        ctrl.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        ctrl.connect("key-pressed", self._on_key_pressed)
        ctrl.connect("key-released", self._on_key_released)
        toolbar.add_controller(ctrl)

    def _set_status(self, text: str, style: str = "normal") -> None:
        self._status.set_label(text)
        self._status.remove_css_class("status-error")
        self._status.remove_css_class("status-success")
        self._bar_frame.remove_css_class("pin-bar-error")
        self._bar_frame.remove_css_class("pin-bar-success")
        if style == "error":
            self._status.add_css_class("status-error")
            self._bar_frame.add_css_class("pin-bar-error")
            self._pulse_bar.set_state("error")
        elif style == "success":
            self._status.add_css_class("status-success")
            self._bar_frame.add_css_class("pin-bar-success")
            self._pulse_bar.set_state("success")
        else:
            self._pulse_bar.set_state("normal")

    def _enter_key_bind_mode(self) -> None:
        self._binding_key = True
        self._key_btn.set_label("Press key…")
        self._set_status("Press the keyboard key you want to tap (Space recommended)")

    def _reset_all(self) -> None:
        self._binding_key = False
        self._stage = "take1"
        self._ready_at = 0.0
        self._take1.clear()
        self._take2.clear()
        self._active_taps.clear()
        self._save_btn.set_sensitive(False)
        self._pulse_bar.reset()
        lbl = _rhythm.key_display_name(self._trigger_key)
        self._key_btn.set_label(lbl)
        self._set_status(f"Take 1/2: Tap beats on [{lbl}], then press Enter")

    def _on_key_released(self, _ctrl, keyval: int, _keycode: int, _state: Gdk.ModifierType) -> None:
        norm = _rhythm.normalize_key_name(Gdk.keyval_name(keyval))
        if norm is not None and self._key_down == norm:
            self._key_down = None

    def _on_key_pressed(self, _ctrl, keyval: int, _keycode: int, state: Gdk.ModifierType) -> bool:
        if state & MOD_MASK:
            return False
        raw_name = Gdk.keyval_name(keyval)

        if self._binding_key:
            if keyval == Gdk.KEY_Escape:
                self._binding_key = False
                self._key_btn.set_label(_rhythm.key_display_name(self._trigger_key))
                self._reset_all()
                return True
            cand = _rhythm.normalize_key_name(raw_name)
            if cand is None:
                self._set_status("Reserved key — pick Space or another character key.", "error")
                return True
            self._trigger_key = cand
            self._reset_all()
            return True

        if keyval == Gdk.KEY_Escape:
            self.close()
            return True

        if keyval in (Gdk.KEY_BackSpace, Gdk.KEY_Delete):
            self._active_taps.clear()
            self._pulse_bar.reset()
            if self._stage == "take2":
                self._set_status(f"Take 2/2 ({len(self._take1)} beats): Repeat on [{_rhythm.key_display_name(self._trigger_key)}]")
            else:
                self._reset_all()
            return True

        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._advance_stage()
            return True

        norm = _rhythm.normalize_key_name(raw_name)
        if norm is not None and norm == self._trigger_key and self._stage in ("take1", "take2"):
            if self._key_down == norm:
                return True
            self._key_down = norm
            self._record_setup_tap()
            return True
        return False

    def _record_setup_tap(self, now: float | None = None) -> None:
        t = time.monotonic() if now is None else now
        if self._active_taps and (t - self._active_taps[-1]) > _rhythm.MAX_GAP_S:
            self._active_taps.clear()
        if len(self._active_taps) >= _rhythm.MAX_TAPS:
            self._advance_stage()
            return
        self._active_taps.append(t)
        self._pulse_bar.pulse(len(self._active_taps))
        lbl = _rhythm.key_display_name(self._trigger_key)
        if self._stage == "take1":
            self._set_status(f"Take 1/2: {len(self._active_taps)} beats recorded · Press Enter when done")
        else:
            self._set_status(f"Take 2/2: {len(self._active_taps)}/{len(self._take1)} beats on [{lbl}] · Press Enter")
            if len(self._active_taps) == len(self._take1):
                self._advance_stage()

    def _advance_stage(self) -> None:
        lbl = _rhythm.key_display_name(self._trigger_key)
        if self._stage == "take1":
            intervals, err = _rhythm.timestamps_to_intervals(self._active_taps)
            if err:
                self._set_status(err, "error")
                return
            ok_ent, ent_msg = _rhythm.validate_cadence(intervals)
            if not ok_ent:
                self._set_status(ent_msg, "error")
                return
            self._take1 = list(self._active_taps)
            self._active_taps.clear()
            self._stage = "take2"
            self._pulse_bar.reset()
            self._set_status(f"Take 2/2: Repeat those {len(self._take1)} beats on [{lbl}]")
            return

        if self._stage == "take2":
            intervals2, err2 = _rhythm.timestamps_to_intervals(self._active_taps)
            if err2:
                self._active_taps.clear()
                self._pulse_bar.reset()
                self._set_status(f"{err2} Try Take 2 again.", "error")
                return
            i1, _ = _rhythm.timestamps_to_intervals(self._take1)
            if len(intervals2) != len(i1):
                self._active_taps.clear()
                self._pulse_bar.reset()
                self._set_status(
                    f"Need {len(self._take1)} beats (got {len(intervals2) + 1}). Repeat Take 2.",
                    "error",
                )
                return
            r1 = [d / sum(i1) for d in i1]
            ok_pair, sim, _ = _rhythm.match_intervals(intervals2, r1, sum(i1), strict=True)
            if not ok_pair:
                self._active_taps.clear()
                self._pulse_bar.reset()
                self._set_status(f"Consistency {sim:.0f}% — repeat Take 2 closer to Take 1.", "error")
                return
            self._take2 = list(self._active_taps)
            self._stage = "ready"
            self._ready_at = time.monotonic()
            self._save_btn.set_sensitive(True)
            self._set_status(f"Locked in! {sim:.0f}% match across {len(self._take1)} beats.", "success")
            return

        if self._stage == "ready" and self._save_btn.get_sensitive():
            if (time.monotonic() - self._ready_at) >= 0.65:
                self._save_rhythm()

    def _save_rhythm(self) -> None:
        ok, _sim, msg = _rhythm.enroll_rhythm(
            self._take1,
            self._take2,
            trigger_key=self._trigger_key,
            activate=True,
        )
        if not ok:
            self._set_status(msg, "error")
            return
        _cfg.save({"rhythm_stealth": bool(self._stealth_row.get_active()), "auth_mode": "rhythm"})
        self.close()
        self._on_saved(msg)
