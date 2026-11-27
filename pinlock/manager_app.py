"""PinLock Desktop Manager App — lock/unlock any installed app with RhythmTap or Ghostty-glass PIN."""
from collections.abc import Callable
from dataclasses import replace
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk, Pango

from . import auth as _auth
from . import config as _cfg
from . import desktop_apps as _apps
from . import lock_prompt as _prompt
from . import logging_setup as _log
from . import rhythm as _rhythm
from . import theme as _theme
from .ui_pin import PinSetupView
from .ui_rhythm import RhythmSetupDialog


class PinLockManagerWindow(Adw.ApplicationWindow):
    """Main glass application window for managing locked apps and PIN settings."""

    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title="PinLock")
        self.set_default_size(680, 740)
        self.add_css_class("glass-manager")

        self._toast_overlay = Adw.ToastOverlay()
        self.set_content(self._toast_overlay)

        self._filter_mode = "all"  # "all" | "locked"
        self._search_text = ""
        self._all_apps: list[_apps.DesktopApp] = []
        self._gate_cleanup: Callable[[], None] | None = None

        _auth.migrate_legacy_facelock()

        if _auth.is_pin_configured() or _rhythm.is_rhythm_configured():
            self._show_lock_gate()
        else:
            self._show_first_setup()

    def _wrap_with_minimal_header(self, child: Gtk.Widget) -> Adw.ToolbarView:
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.add_css_class("glass-header")
        header.set_show_title(False)
        toolbar.add_top_bar(header)
        toolbar.set_content(child)
        return toolbar

    # ── Gate & Setup ─────────────────────────────────────────────────────────

    def _show_first_setup(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)
        setup = PinSetupView(on_configured=self._build_dashboard, on_cancel=self.close)
        box.append(setup)
        self._toast_overlay.set_child(self._wrap_with_minimal_header(box))

    def _show_lock_gate(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)
        self._gate_cleanup = _prompt.mount_unlock_pad(
            self,
            box,
            title="PinLock",
            pin_subtitle="Enter PIN to manage app locks",
            rhythm_subtitle="Tap your secret beat to manage app locks",
            icon_ref="pinlock",
            app_id_for_log="pinlock-manager",
            cancel_label="Quit",
            on_unlocked=self._build_dashboard,
            on_cancel=self.close,
        )
        self._toast_overlay.set_child(self._wrap_with_minimal_header(box))

    # ── Dashboard ────────────────────────────────────────────────────────────

    def _build_dashboard(self) -> None:
        if self._gate_cleanup is not None:
            self._gate_cleanup()
            self._gate_cleanup = None

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        header = Adw.HeaderBar()
        header.add_css_class("glass-header")

        title_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title_box.append(_theme.build_app_icon("pinlock", size=22))
        title_lbl = Gtk.Label(label="PinLock")
        title_lbl.add_css_class("glass-title")
        title_box.append(title_lbl)

        self._count_badge = Gtk.Label(label="0 locked")
        self._count_badge.add_css_class("glass-badge")
        title_box.append(self._count_badge)
        header.set_title_widget(title_box)

        self._rhythm_btn = Gtk.Button(label="Rhythm")
        self._rhythm_btn.add_css_class("glass-pill")
        self._rhythm_btn.connect("clicked", lambda _b: self._open_rhythm_setup_dialog())
        header.pack_end(self._rhythm_btn)
        self._refresh_rhythm_button()

        pin_btn = Gtk.Button(label="Change PIN")
        pin_btn.add_css_class("glass-pill")
        pin_btn.connect("clicked", lambda _b: self._open_change_pin_dialog())
        header.pack_end(pin_btn)

        settings_btn = Gtk.Button(icon_name="emblem-system-symbolic")
        settings_btn.set_tooltip_text("Settings & Logs")
        settings_btn.add_css_class("glass-pill")
        settings_btn.connect("clicked", lambda _b: self._open_settings_dialog())
        header.pack_end(settings_btn)

        outer.append(header)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        controls.set_margin_start(18)
        controls.set_margin_end(18)
        controls.set_margin_top(14)
        controls.set_margin_bottom(10)

        self._search_entry = Gtk.SearchEntry()
        self._search_entry.set_hexpand(True)
        self._search_entry.set_property("placeholder-text", "Search apps to lock...")
        self._search_entry.add_css_class("glass-input")
        self._search_entry.connect("search-changed", self._on_search_changed)
        controls.append(self._search_entry)

        self._all_pill = Gtk.Button(label="All")
        self._all_pill.add_css_class("glass-pill")
        self._all_pill.add_css_class("active-filter")
        self._all_pill.connect("clicked", lambda _b: self._set_filter("all"))
        controls.append(self._all_pill)

        self._locked_pill = Gtk.Button(label="Locked")
        self._locked_pill.add_css_class("glass-pill")
        self._locked_pill.connect("clicked", lambda _b: self._set_filter("locked"))
        controls.append(self._locked_pill)

        outer.append(controls)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._listbox = Gtk.ListBox()
        self._listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self._listbox.add_css_class("glass-list")
        self._listbox.set_margin_start(18)
        self._listbox.set_margin_end(18)
        self._listbox.set_margin_bottom(18)
        scrolled.set_child(self._listbox)
        outer.append(scrolled)

        self._toast_overlay.set_child(outer)
        self._reload_apps()

    def _notify(self, message: str) -> None:
        self._toast_overlay.add_toast(Adw.Toast.new(message))

    def _set_filter(self, mode: str) -> None:
        self._filter_mode = mode
        if mode == "all":
            self._all_pill.add_css_class("active-filter")
            self._locked_pill.remove_css_class("active-filter")
        else:
            self._locked_pill.add_css_class("active-filter")
            self._all_pill.remove_css_class("active-filter")
        self._render_rows()

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self._search_text = entry.get_text().strip().casefold()
        self._render_rows()

    def _update_count_badge(self) -> None:
        locked_count = sum(1 for a in self._all_apps if a.locked)
        suffix = "app" if locked_count == 1 else "apps"
        self._count_badge.set_label(f"{locked_count} {suffix} locked")

    def _reload_apps(self) -> None:
        self._all_apps = _apps.discover_apps()
        self._update_count_badge()
        self._render_rows()

    def _render_rows(self) -> None:
        while (child := self._listbox.get_first_child()) is not None:
            self._listbox.remove(child)

        visible = [
            a for a in self._all_apps
            if (self._filter_mode == "all" or a.locked)
            and (
                not self._search_text
                or self._search_text in a.name.casefold()
                or self._search_text in a.app_id.casefold()
            )
        ]

        if not visible:
            empty = Gtk.Label(label="No matching applications.")
            empty.add_css_class("glass-subtitle")
            empty.set_margin_top(40)
            row = Gtk.ListBoxRow()
            row.set_activatable(False)
            row.set_child(empty)
            self._listbox.append(row)
            return

        for app in visible:
            self._listbox.append(self._build_app_row(app))

    def _build_app_row(self, app: _apps.DesktopApp) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.set_activatable(False)
        row.add_css_class("app-row")
        if app.locked:
            row.add_css_class("app-row-locked")

        hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        hbox.set_valign(Gtk.Align.CENTER)
        hbox.append(_theme.build_app_icon(app.icon, size=36))

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text_box.set_hexpand(True)

        top_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        name_lbl = Gtk.Label(xalign=0)
        name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        name_lbl.set_markup(f"<b>{self._esc(app.name)}</b>")
        top_line.append(name_lbl)

        badge = Gtk.Label(label="Locked")
        badge.add_css_class("glass-badge")
        badge.set_visible(app.locked)
        top_line.append(badge)
        if app.is_recovery_terminal:
            warn = Gtk.Label(label="Terminal")
            warn.add_css_class("glass-badge-warn")
            warn.set_tooltip_text("Keep at least one terminal unlocked for recovery.")
            top_line.append(warn)
        text_box.append(top_line)

        sub_lbl = Gtk.Label(label=app.app_id, xalign=0)
        sub_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        sub_lbl.add_css_class("glass-subtitle")
        text_box.append(sub_lbl)
        hbox.append(text_box)

        toggle = Gtk.Switch()
        toggle.set_valign(Gtk.Align.CENTER)
        toggle.set_active(app.locked)
        toggle.connect("state-set", self._on_toggle_app, app.app_id, row, badge)
        hbox.append(toggle)

        row.set_child(hbox)
        return row

    @staticmethod
    def _esc(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def _on_toggle_app(
        self,
        switch: Gtk.Switch,
        desired_state: bool,
        app_id: str,
        row: Gtk.ListBoxRow,
        badge: Gtk.Label,
    ) -> bool:
        if desired_state:
            ok, msg = _apps.lock_app(app_id)
        else:
            ok, msg = _apps.unlock_app(app_id)

        if not ok:
            self._notify(msg)
            switch.set_active(not desired_state)
            return True

        self._all_apps = [
            replace(a, locked=desired_state) if a.app_id == app_id else a
            for a in self._all_apps
        ]
        if desired_state:
            row.add_css_class("app-row-locked")
        else:
            row.remove_css_class("app-row-locked")
        badge.set_visible(desired_state)
        self._update_count_badge()
        if self._filter_mode == "locked" and not desired_state:
            self._listbox.remove(row)
            if self._listbox.get_first_child() is None:
                self._render_rows()

        _log.get_logger().info("app_lock_toggled", app=app_id, locked=desired_state)
        self._notify(msg)
        return False

    # ── Change PIN Dialog ────────────────────────────────────────────────────

    def _open_change_pin_dialog(self) -> None:
        cfg = _cfg.load()
        min_len = int(cfg["pin_min_length"])
        max_len = int(cfg["pin_max_length"])

        dialog = Adw.Dialog(title="Change PIN")
        dialog.set_content_width(380)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        cur_entry = Gtk.PasswordEntry(placeholder_text="Current PIN", show_peek_icon=True)
        cur_entry.add_css_class("glass-input")
        new_entry = Gtk.PasswordEntry(placeholder_text=f"New PIN ({min_len}–{max_len} digits)", show_peek_icon=True)
        new_entry.add_css_class("glass-input")
        conf_entry = Gtk.PasswordEntry(placeholder_text="Confirm New PIN", show_peek_icon=True)
        conf_entry.add_css_class("glass-input")

        status = Gtk.Label(label="")
        status.add_css_class("status-text")

        box.append(cur_entry)
        box.append(new_entry)
        box.append(conf_entry)
        box.append(status)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        actions.set_halign(Gtk.Align.END)
        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.add_css_class("glass-pill")
        cancel_btn.connect("clicked", lambda _b: dialog.close())

        save_btn = Gtk.Button(label="Update PIN")
        save_btn.add_css_class("glass-pill")
        save_btn.add_css_class("active-filter")

        def submit(_btn=None) -> None:
            status.remove_css_class("status-error")
            p_cur = cur_entry.get_text()
            p_new = new_entry.get_text()
            p_conf = conf_entry.get_text()
            if p_new != p_conf:
                status.set_label("New PINs do not match.")
                status.add_css_class("status-error")
                return
            ok, msg = _auth.set_pin(p_new, current_pin=p_cur)
            if not ok:
                status.set_label(msg)
                status.add_css_class("status-error")
                return
            dialog.close()
            self._notify("PIN updated.")

        cur_entry.connect("activate", lambda _e: new_entry.grab_focus())
        new_entry.connect("activate", lambda _e: conf_entry.grab_focus())
        conf_entry.connect("activate", submit)
        save_btn.connect("clicked", submit)
        actions.append(cancel_btn)
        actions.append(save_btn)
        box.append(actions)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        toolbar.set_content(box)
        dialog.set_child(toolbar)
        dialog.present(self)
        cur_entry.grab_focus()

    # ── Settings & Activity Log Dialog ───────────────────────────────────────

    def _refresh_rhythm_button(self) -> None:
        cfg = _cfg.load()
        configured = _rhythm.is_rhythm_configured()
        active = configured and cfg.get("auth_mode") == "rhythm"
        self._rhythm_btn.set_label("Rhythm ✓" if active else ("Rhythm" if configured else "Set Rhythm"))
        if active:
            self._rhythm_btn.add_css_class("active-filter")
        else:
            self._rhythm_btn.remove_css_class("active-filter")

    def _open_rhythm_setup_dialog(self) -> None:
        def on_saved(msg: str) -> None:
            self._refresh_rhythm_button()
            self._notify(msg)

        dialog = RhythmSetupDialog(self, on_saved=on_saved)
        dialog.present(self)

    def _open_settings_dialog(self) -> None:
        cfg = _cfg.load()
        rhythm_ready = _rhythm.is_rhythm_configured()
        dialog = Adw.Dialog(title="Settings & Activity")
        dialog.set_content_width(450)
        dialog.set_content_height(600)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        content.set_margin_top(16)
        content.set_margin_bottom(16)
        content.set_margin_start(18)
        content.set_margin_end(18)

        mode_group = Adw.PreferencesGroup(title="Unlock Method")
        rhythm_mode_row = Adw.SwitchRow(
            title="Use RhythmTap Unlock",
            subtitle=(
                f"Active key: {_rhythm.get_rhythm_info()['key_label']} ({_rhythm.get_rhythm_info()['taps']} beats)"
                if rhythm_ready
                else "Not set yet — tap 'Set Rhythm' first"
            ),
        )
        rhythm_mode_row.set_active(rhythm_ready and cfg.get("auth_mode") == "rhythm")
        rhythm_mode_row.set_sensitive(rhythm_ready)
        mode_group.add(rhythm_mode_row)

        stealth_row = Adw.SwitchRow(
            title="Stealth Rhythm Bar",
            subtitle="Pulse wave only without showing beat count dots",
        )
        stealth_row.set_active(bool(cfg.get("rhythm_stealth", True)))
        mode_group.add(stealth_row)

        pause_row = Adw.SpinRow.new_with_range(450, 2500, 50)
        pause_row.set_title("Rhythm Auto-Submit Pause (ms)")
        pause_row.set_value(float(cfg.get("rhythm_auto_submit_ms", 950)))
        mode_group.add(pause_row)
        content.append(mode_group)

        group = Adw.PreferencesGroup(title="Security Policy")

        max_fail_row = Adw.SpinRow.new_with_range(1, 20, 1)
        max_fail_row.set_title("Max Failed Attempts")
        max_fail_row.set_value(float(cfg["max_failures"]))
        group.add(max_fail_row)

        lock_sec_row = Adw.SpinRow.new_with_range(5, 3600, 5)
        lock_sec_row.set_title("Lockout Duration (seconds)")
        lock_sec_row.set_value(float(cfg["lockout_seconds"]))
        group.add(lock_sec_row)

        auto_row = Adw.SwitchRow(title="Auto-submit PIN when full length typed")
        auto_row.set_active(bool(cfg["auto_submit"]))
        group.add(auto_row)
        content.append(group)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        btn_row.set_halign(Gtk.Align.END)

        unlock_all_btn = Gtk.Button(label="Unlock All Apps")
        unlock_all_btn.add_css_class("glass-pill")

        def do_unlock_all(_b) -> None:
            removed = _apps.unlock_all()
            _log.get_logger().info("apps_unlocked_all", count=removed)
            self._reload_apps()
            dialog.close()
            self._notify(f"Unlocked {removed} app(s).")

        unlock_all_btn.connect("clicked", do_unlock_all)
        btn_row.append(unlock_all_btn)

        save_btn = Gtk.Button(label="Save Policy")
        save_btn.add_css_class("glass-pill")
        save_btn.add_css_class("active-filter")

        def do_save(_b) -> None:
            new_mode = "rhythm" if (rhythm_ready and rhythm_mode_row.get_active()) else "pin"
            _cfg.save({
                "auth_mode": new_mode,
                "rhythm_stealth": bool(stealth_row.get_active()),
                "rhythm_auto_submit_ms": int(pause_row.get_value()),
                "max_failures": int(max_fail_row.get_value()),
                "lockout_seconds": int(lock_sec_row.get_value()),
                "auto_submit": bool(auto_row.get_active()),
            })
            self._refresh_rhythm_button()
            dialog.close()
            self._notify("Security policy saved.")

        save_btn.connect("clicked", do_save)
        btn_row.append(save_btn)
        content.append(btn_row)

        log_lbl = Gtk.Label(label="Recent Lock Events (UTC)", xalign=0)
        log_lbl.add_css_class("glass-subtitle")
        content.append(log_lbl)

        events = _log.read_recent_events(limit=15)
        log_lines = [
            f"{e.get('ts', '')[:19].replace('T', ' ')}Z  [{e.get('event', '')}]  {e.get('app', '')}"
            for e in events
        ] or ["No events logged yet."]
        log_view = Gtk.TextView()
        log_view.set_editable(False)
        log_view.set_cursor_visible(False)
        log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        log_view.set_monospace(True)
        log_view.get_buffer().set_text("\n".join(log_lines))

        scroller = Gtk.ScrolledWindow()
        scroller.set_vexpand(True)
        scroller.add_css_class("glass-panel")
        scroller.set_child(log_view)
        content.append(scroller)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        toolbar.set_content(content)
        dialog.set_child(toolbar)
        dialog.present(self)


class PinLockApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id="dev.pinlock.Manager")

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        _theme.apply_glass_theme()

    def do_activate(self) -> None:
        win = self.props.active_window
        if win is None:
            win = PinLockManagerWindow(self)
        win.present()


def main() -> None:
    app = PinLockApp()
    sys.exit(app.run(sys.argv))


if __name__ == "__main__":
    main()
