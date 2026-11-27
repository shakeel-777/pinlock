"""Compact Ghostty-glass PIN verification and setup widgets (GTK4)."""
from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk

from . import auth as _auth
from . import config as _cfg
from . import theme as _theme
from .ui_common import MOD_MASK, GlassPadBase


def _keyval_to_digit(keyval: int) -> str | None:
    if Gdk.KEY_0 <= keyval <= Gdk.KEY_9:
        return chr(ord("0") + (keyval - Gdk.KEY_0))
    if Gdk.KEY_KP_0 <= keyval <= Gdk.KEY_KP_9:
        return chr(ord("0") + (keyval - Gdk.KEY_KP_0))
    return None


class PinPadView(GlassPadBase):
    """Compact keyboard-first Ghostty-glass PIN bar with rate-limiting countdown."""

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
        on_switch_to_rhythm: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(
            title=title,
            subtitle=subtitle,
            icon_ref=icon_ref,
            default_prompt="Type PIN on keyboard",
        )
        self._app_id = app_id_for_log
        self._on_unlocked = on_unlocked
        self._on_cancel = on_cancel
        self._on_switch_to_rhythm = on_switch_to_rhythm
        self._pin_len = _auth.expected_pin_length()
        self._digits = ""

        # Compact Ghostty-glass PIN bar
        self._pin_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._pin_bar.add_css_class("pin-bar")
        self._pin_bar.set_halign(Gtk.Align.FILL)
        self._pin_bar.set_margin_top(4)

        self._dots_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._dots_box.set_halign(Gtk.Align.CENTER)
        self._dots_box.set_valign(Gtk.Align.CENTER)
        self._dots_box.set_hexpand(True)
        self._dot_widgets: list[Gtk.Box] = []
        self._ensure_dot_count(self._pin_len)
        self._pin_bar.append(self._dots_box)

        self._clear_btn = Gtk.Button(label="⌫")
        self._clear_btn.add_css_class("glass-pill")
        self._clear_btn.set_tooltip_text("Backspace")
        self._clear_btn.set_can_focus(False)
        self._clear_btn.connect("clicked", lambda _b: self._backspace())
        self._pin_bar.append(self._clear_btn)
        self.append(self._pin_bar)

        self.append(self._status_lbl)

        hint_lbl = Gtk.Label(label="Enter: unlock · Esc: cancel")
        hint_lbl.add_css_class("hint-text")
        self.append(hint_lbl)

        # Action pills
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        actions.set_halign(Gtk.Align.CENTER)
        actions.set_margin_top(2)

        if self._on_cancel is not None:
            cancel_btn = Gtk.Button(label=cancel_label)
            cancel_btn.add_css_class("glass-pill")
            cancel_btn.set_can_focus(False)
            cancel_btn.connect("clicked", lambda _b: self._on_cancel())
            actions.append(cancel_btn)

        if self._on_switch_to_rhythm is not None:
            rhythm_btn = Gtk.Button(label="Use Rhythm")
            rhythm_btn.add_css_class("glass-pill")
            rhythm_btn.set_can_focus(False)
            rhythm_btn.connect("clicked", lambda _b: self._on_switch_to_rhythm())
            actions.append(rhythm_btn)

        self._unlock_btn = Gtk.Button(label="Unlock")
        self._unlock_btn.add_css_class("glass-pill")
        self._unlock_btn.add_css_class("active-filter")
        self._unlock_btn.set_can_focus(False)
        self._unlock_btn.connect("clicked", lambda _b: self._submit())
        actions.append(self._unlock_btn)
        self.append(actions)

        self._sync_lockout_state()

    def _ensure_dot_count(self, count: int) -> None:
        while len(self._dot_widgets) < count:
            dot = Gtk.Box()
            dot.add_css_class("pin-dot")
            self._dots_box.append(dot)
            self._dot_widgets.append(dot)
        while len(self._dot_widgets) > count:
            dot = self._dot_widgets.pop()
            self._dots_box.remove(dot)

    def attach_key_controller(self, widget: Gtk.Widget) -> Gtk.EventControllerKey:
        """Bind hardware keyboard digits, backspace, Enter, and Escape to this PIN bar."""
        ctrl = Gtk.EventControllerKey()
        ctrl.connect("key-pressed", self._on_key_pressed)
        widget.add_controller(ctrl)
        return ctrl

    def _on_key_pressed(self, _ctrl, keyval: int, _keycode: int, state: Gdk.ModifierType) -> bool:
        if not self.get_mapped():
            return False
        if state & MOD_MASK:
            return False
        if self._busy:
            return True
        digit = _keyval_to_digit(keyval)
        if digit is not None:
            self._push_digit(digit)
            return True
        if keyval in (Gdk.KEY_BackSpace, Gdk.KEY_Delete):
            self._backspace()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._submit()
            return True
        if keyval == Gdk.KEY_Escape and self._on_cancel is not None:
            self._on_cancel()
            return True
        return False

    def _set_input_enabled(self, enabled: bool) -> None:
        self._clear_btn.set_sensitive(enabled)
        self._unlock_btn.set_sensitive(enabled)

    def _on_visual_state(self, state: str) -> None:
        self._refresh_dots(state)

    def _on_lockout_cleared(self) -> None:
        self._digits = ""

    def _refresh_dots(self, state: str = "normal") -> None:
        target_dots = max(self._pin_len, len(self._digits))
        self._ensure_dot_count(target_dots)

        self._pin_bar.remove_css_class("pin-bar-error")
        self._pin_bar.remove_css_class("pin-bar-success")
        if state == "error":
            self._pin_bar.add_css_class("pin-bar-error")
        elif state == "success":
            self._pin_bar.add_css_class("pin-bar-success")

        for idx, dot in enumerate(self._dot_widgets):
            dot.remove_css_class("pin-dot-filled")
            dot.remove_css_class("pin-dot-error")
            dot.remove_css_class("pin-dot-success")
            if state == "error":
                dot.add_css_class("pin-dot-error")
            elif state == "success":
                dot.add_css_class("pin-dot-success")
            elif idx < len(self._digits):
                dot.add_css_class("pin-dot-filled")

    def _push_digit(self, digit: str) -> None:
        if self._busy or self._sync_lockout_state():
            return
        max_cfg = max(self._pin_len, int(self._cfg["pin_max_length"]))
        max_accept = self._pin_len if self._cfg.get("auto_submit", True) else max_cfg
        if len(self._digits) >= max_accept:
            return
        self._digits += digit
        self._refresh_dots()
        self._set_status(self._default_prompt)
        if self._cfg.get("auto_submit", True) and len(self._digits) == self._pin_len:
            self._busy = True
            self._schedule_once(90, self._submit_after_render)

    def _submit_after_render(self) -> None:
        self._busy = False
        self._submit()

    def _backspace(self) -> None:
        if self._busy or self._sync_lockout_state():
            return
        if self._digits:
            self._digits = self._digits[:-1]
            self._refresh_dots()

    def _submit(self) -> None:
        if self._busy or self._sync_lockout_state():
            return
        if not self._digits:
            return
        result = _auth.verify_pin(self._digits, app_name=self._app_id, cfg=self._cfg)
        if result.ok:
            self._busy = True
            self._refresh_dots("success")
            self._set_status("Unlocked", "success")
            self._schedule_once(140, self._on_unlocked)
            return

        self._digits = ""
        self._refresh_dots("error")
        self._set_status(result.reason, "error")
        self._trigger_shake(self._pin_bar)
        if result.locked_out:
            self._sync_lockout_state()


class PinSetupView(Gtk.Box):
    """First-time PIN setup card inside the same Ghostty-glass aesthetic."""

    def __init__(
        self,
        *,
        on_configured: Callable[[], None],
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.add_css_class("glass-card")
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.set_size_request(380, -1)

        self._on_configured = on_configured
        self._on_cancel = on_cancel
        cfg = _cfg.load()
        min_len = int(cfg["pin_min_length"])
        max_len = int(cfg["pin_max_length"])

        self.append(_theme.build_app_icon("changes-prevent-symbolic", size=44))

        title = Gtk.Label(label="Create PinLock PIN")
        title.add_css_class("glass-title")
        self.append(title)

        sub = Gtk.Label(label=f"Choose a {min_len}–{max_len} digit PIN to protect locked apps.")
        sub.add_css_class("glass-subtitle")
        sub.set_wrap(True)
        sub.set_justify(Gtk.Justification.CENTER)
        self.append(sub)

        self._pin_entry = Gtk.PasswordEntry()
        self._pin_entry.set_show_peek_icon(True)
        self._pin_entry.set_property("placeholder-text", f"New PIN ({min_len}–{max_len} digits)")
        self._pin_entry.add_css_class("glass-input")
        self.append(self._pin_entry)

        self._confirm_entry = Gtk.PasswordEntry()
        self._confirm_entry.set_show_peek_icon(True)
        self._confirm_entry.set_property("placeholder-text", "Confirm PIN")
        self._confirm_entry.add_css_class("glass-input")
        self._pin_entry.connect("activate", lambda _e: self._confirm_entry.grab_focus())
        self._confirm_entry.connect("activate", lambda _e: self._save())
        self.append(self._confirm_entry)

        self._status = Gtk.Label(label="")
        self._status.add_css_class("status-text")
        self.append(self._status)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        btn_row.set_halign(Gtk.Align.CENTER)
        if self._on_cancel is not None:
            cancel_btn = Gtk.Button(label="Cancel")
            cancel_btn.add_css_class("glass-pill")
            cancel_btn.connect("clicked", lambda _b: self._on_cancel())
            btn_row.append(cancel_btn)

        save_btn = Gtk.Button(label="Save PIN")
        save_btn.add_css_class("glass-pill")
        save_btn.add_css_class("active-filter")
        save_btn.connect("clicked", lambda _b: self._save())
        btn_row.append(save_btn)
        self.append(btn_row)

        if self._on_cancel is not None:
            ctrl = Gtk.EventControllerKey()
            ctrl.connect("key-pressed", self._on_key_pressed)
            self.add_controller(ctrl)

        self.connect("map", lambda _w: self._pin_entry.grab_focus())

    def _on_key_pressed(self, _ctrl, keyval: int, _keycode: int, _state: Gdk.ModifierType) -> bool:
        if keyval == Gdk.KEY_Escape and self._on_cancel is not None:
            self._on_cancel()
            return True
        return False

    def _save(self) -> None:
        self._status.remove_css_class("status-error")
        pin1 = self._pin_entry.get_text()
        pin2 = self._confirm_entry.get_text()
        if pin1 != pin2:
            self._status.set_label("PINs do not match.")
            self._status.add_css_class("status-error")
            return
        ok, msg = _auth.set_pin(pin1)
        if not ok:
            self._status.set_label(msg)
            self._status.add_css_class("status-error")
            return
        self._on_configured()
