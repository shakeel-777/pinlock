"""Shared GTK4 Ghostty-glass card chrome, GLib timer lifecycle, shake, and lockout helpers."""
from collections.abc import Callable

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk

from . import config as _cfg
from . import lockout as _lockout
from . import theme as _theme

MOD_MASK = (
    Gdk.ModifierType.CONTROL_MASK
    | Gdk.ModifierType.ALT_MASK
    | Gdk.ModifierType.SUPER_MASK
    | Gdk.ModifierType.META_MASK
)


class GlassPadBase(Gtk.Box):
    """Base Ghostty-glass authentication card with unified timers, shake, and lockout sync."""

    def __init__(
        self,
        *,
        title: str,
        subtitle: str,
        icon_ref: str = "changes-prevent-symbolic",
        default_prompt: str = "",
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.add_css_class("glass-card")
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.set_size_request(380, -1)

        self._cfg = _cfg.load()
        self._busy = False
        self._default_prompt = default_prompt
        self._timer_ids: set[int] = set()
        self._shake_tid: int | None = None
        self._countdown_id: int | None = None

        header_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        header_row.set_halign(Gtk.Align.CENTER)
        header_row.set_valign(Gtk.Align.CENTER)
        header_row.append(_theme.build_app_icon(icon_ref, size=44))

        title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title_col.set_valign(Gtk.Align.CENTER)
        self._title_lbl = Gtk.Label(label=title, xalign=0)
        self._title_lbl.add_css_class("glass-title")
        self._title_lbl.set_wrap(True)
        title_col.append(self._title_lbl)

        self._subtitle_lbl = Gtk.Label(label=subtitle, xalign=0)
        self._subtitle_lbl.add_css_class("glass-subtitle")
        title_col.append(self._subtitle_lbl)
        header_row.append(title_col)
        self.append(header_row)

        self._status_lbl = Gtk.Label(label=default_prompt)
        self._status_lbl.add_css_class("status-text")

        self.connect("destroy", self._on_destroy)

    def _schedule_once(self, delay_ms: int, callback: Callable[[], None]) -> int:
        holder: dict[str, int] = {}

        def _wrapper() -> bool:
            tid = holder.get("id")
            if tid is not None:
                self._timer_ids.discard(tid)
            callback()
            return False

        tid = GLib.timeout_add(delay_ms, _wrapper)
        holder["id"] = tid
        self._timer_ids.add(tid)
        return tid

    def _cancel_timer(self, tid: int | None) -> None:
        if tid is not None:
            self._timer_ids.discard(tid)
            GLib.source_remove(tid)

    def _on_destroy(self, _w: Gtk.Widget) -> None:
        for tid in list(self._timer_ids):
            GLib.source_remove(tid)
        self._timer_ids.clear()
        if self._shake_tid is not None:
            GLib.source_remove(self._shake_tid)
            self._shake_tid = None
        if self._countdown_id is not None:
            GLib.source_remove(self._countdown_id)
            self._countdown_id = None

    def _set_status(self, text: str, style: str = "normal") -> None:
        self._status_lbl.set_label(text)
        self._status_lbl.remove_css_class("status-error")
        self._status_lbl.remove_css_class("status-success")
        if style == "error":
            self._status_lbl.add_css_class("status-error")
        elif style == "success":
            self._status_lbl.add_css_class("status-success")

    def _set_input_enabled(self, enabled: bool) -> None:
        pass

    def _on_visual_state(self, state: str) -> None:
        pass

    def _on_lockout_cleared(self) -> None:
        pass

    def _sync_lockout_state(self) -> bool:
        locked, remaining = _lockout.is_locked_out(self._cfg)
        if locked:
            self._set_input_enabled(False)
            self._on_visual_state("error")
            self._set_status(f"Too many attempts · Wait {int(remaining) + 1}s", "error")
            if self._countdown_id is None:
                self._countdown_id = GLib.timeout_add(500, self._tick_lockout)
            return True
        self._set_input_enabled(True)
        return False

    def _tick_lockout(self) -> bool:
        locked, remaining = _lockout.is_locked_out(self._cfg)
        if locked:
            self._set_status(f"Too many attempts · Wait {int(remaining) + 1}s", "error")
            return True
        self._countdown_id = None
        self._on_lockout_cleared()
        self._on_visual_state("normal")
        self._set_input_enabled(True)
        self._set_status(self._default_prompt)
        return False

    def _trigger_shake(self, target_widget: Gtk.Widget) -> None:
        if self._shake_tid is not None:
            GLib.source_remove(self._shake_tid)
            self._shake_tid = None

        offsets = [10, -10, 7, -7, 3, -3, 0]
        state = {"i": 0}

        def step() -> bool:
            idx = state["i"]
            if idx >= len(offsets):
                self._shake_tid = None
                target_widget.set_margin_start(0)
                target_widget.set_margin_end(0)
                if not self._busy and not _lockout.is_locked_out(self._cfg)[0]:
                    self._on_visual_state("normal")
                return False
            off = offsets[idx]
            target_widget.set_margin_start(max(0, off))
            target_widget.set_margin_end(max(0, -off))
            state["i"] += 1
            return True

        self._shake_tid = GLib.timeout_add(35, step)
