"""Fullscreen Ghostty-glass RhythmTap / PIN prompt executed before launching locked apps."""
from collections.abc import Callable
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from . import auth as _auth
from . import config as _cfg
from . import desktop_apps as _apps
from . import rhythm as _rhythm
from . import theme as _theme
from .ui_pin import PinPadView, PinSetupView
from .ui_rhythm import RhythmPadView


def mount_unlock_pad(
    host_win: Gtk.Window,
    container: Gtk.Box,
    *,
    title: str,
    pin_subtitle: str,
    rhythm_subtitle: str,
    icon_ref: str,
    app_id_for_log: str,
    cancel_label: str,
    on_unlocked: Callable[[], None],
    on_cancel: Callable[[], None] | None,
    initial_mode: str | None = None,
) -> Callable[[], None]:
    """Mount RhythmTap or PIN unlock widget inside `container` with live mode switching.

    Returns a cleanup callable that removes the attached window key controller.
    """
    ctrl_holder: dict[str, Gtk.EventControllerKey | None] = {"ctrl": None}

    def clear_existing() -> None:
        ctrl = ctrl_holder["ctrl"]
        if ctrl is not None:
            host_win.remove_controller(ctrl)
            ctrl_holder["ctrl"] = None
        while (child := container.get_first_child()) is not None:
            container.remove(child)

    def render(mode: str) -> None:
        clear_existing()
        pin_ok = _auth.is_pin_configured()
        rhythm_ok = _rhythm.is_rhythm_configured()
        use_rhythm = (mode == "rhythm" and rhythm_ok) or (not pin_ok and rhythm_ok)

        if use_rhythm:
            pad = RhythmPadView(
                title=title,
                subtitle=rhythm_subtitle,
                icon_ref=icon_ref,
                app_id_for_log=app_id_for_log,
                cancel_label=cancel_label,
                on_unlocked=on_unlocked,
                on_cancel=on_cancel,
                on_switch_to_pin=(lambda: render("pin")) if pin_ok else None,
            )
        else:
            pad = PinPadView(
                title=title,
                subtitle=pin_subtitle,
                icon_ref=icon_ref,
                app_id_for_log=app_id_for_log,
                cancel_label=cancel_label,
                on_unlocked=on_unlocked,
                on_cancel=on_cancel,
                on_switch_to_rhythm=(lambda: render("rhythm")) if rhythm_ok else None,
            )
        ctrl_holder["ctrl"] = pad.attach_key_controller(host_win)
        container.append(pad)

    cfg = _cfg.load()
    start_mode = initial_mode or (
        "rhythm" if cfg.get("auth_mode") == "rhythm" and _rhythm.is_rhythm_configured() else "pin"
    )
    render(start_mode)
    return clear_existing


class LockPromptApp(Adw.Application):
    """GTK4/Adwaita prompt that returns exit code 0 only on valid unlock."""

    def __init__(self, app_id: str) -> None:
        super().__init__(application_id=None)
        self._target_app_id = app_id
        self.unlocked = False

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        _theme.apply_glass_theme()

    def do_activate(self) -> None:
        _auth.migrate_legacy_facelock()

        win = Gtk.Window(application=self)
        win.set_title("PinLock")
        win.set_decorated(False)
        win.add_css_class("glass-backdrop")
        win.fullscreen()
        win.connect("close-request", self._on_close_request)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        root.set_halign(Gtk.Align.CENTER)
        root.set_valign(Gtk.Align.CENTER)
        root.set_hexpand(True)
        root.set_vexpand(True)
        win.set_child(root)

        if _auth.is_pin_configured() or _rhythm.is_rhythm_configured():
            app_name, icon_ref = _apps.resolve_app_info(self._target_app_id)
            mount_unlock_pad(
                win,
                root,
                title=f"Unlock {app_name}",
                pin_subtitle="Enter your PIN to launch",
                rhythm_subtitle="Tap your secret beat to launch",
                icon_ref=icon_ref,
                app_id_for_log=self._target_app_id,
                cancel_label="Cancel",
                on_unlocked=self._unlock_and_quit,
                on_cancel=self._cancel_and_quit,
            )
        else:
            setup = PinSetupView(
                on_configured=self._unlock_and_quit,
                on_cancel=self._cancel_and_quit,
            )
            root.append(setup)

        win.present()

    def _unlock_and_quit(self) -> None:
        self.unlocked = True
        self.quit()

    def _cancel_and_quit(self) -> None:
        self.unlocked = False
        self.quit()

    def _on_close_request(self, _win: Gtk.Window) -> bool:
        self.quit()
        return False


def run_prompt(app_id: str) -> int:
    """Display lock prompt for `app_id` and return 0 if unlocked, 1 otherwise."""
    app = LockPromptApp(app_id)
    app.run([])
    return 0 if app.unlocked else 1


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else "Application"
    sys.exit(run_prompt(target))


if __name__ == "__main__":
    main()
