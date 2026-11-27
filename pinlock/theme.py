"""Ghostty-inspired smoked-glass GTK4 theme and icon helpers for PinLock."""
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk

GLASS_CSS = """
window.glass-backdrop {
    background-color: rgba(7, 9, 14, 0.72);
    color: #e2e8f0;
    font-family: "JetBrainsMono Nerd Font", "Inter", sans-serif;
}

window.glass-manager {
    background-color: rgba(15, 17, 23, 0.88);
    color: #e2e8f0;
    border: 1px solid rgba(127, 200, 255, 0.20);
}

headerbar.glass-header {
    background-color: rgba(15, 17, 23, 0.55);
    border-bottom: 1px solid rgba(127, 200, 255, 0.14);
    box-shadow: none;
}

.glass-card {
    background-color: rgba(18, 22, 31, 0.90);
    background-image: linear-gradient(
        180deg,
        rgba(255, 255, 255, 0.05) 0%,
        rgba(255, 255, 255, 0.00) 45%
    );
    border: 1px solid rgba(127, 200, 255, 0.28);
    border-radius: 20px;
    padding: 28px 32px;
    box-shadow: 0 24px 64px rgba(0, 0, 0, 0.65);
}

.glass-panel {
    background-color: rgba(22, 27, 38, 0.72);
    border: 1px solid rgba(127, 200, 255, 0.16);
    border-radius: 16px;
    padding: 12px;
}

.glass-title {
    font-size: 19px;
    font-weight: 700;
    color: #f8fafc;
}

.glass-subtitle {
    font-size: 12px;
    color: #94a3b8;
}

.glass-badge {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 11px;
    font-weight: 600;
    color: #7fc8ff;
    background-color: rgba(127, 200, 255, 0.14);
    border: 1px solid rgba(127, 200, 255, 0.30);
    border-radius: 999px;
    padding: 3px 10px;
}

.glass-badge-warn {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 11px;
    color: #facc15;
    background-color: rgba(250, 204, 21, 0.12);
    border: 1px solid rgba(250, 204, 21, 0.28);
    border-radius: 999px;
    padding: 2px 8px;
}

.pin-bar {
    background-color: rgba(10, 12, 18, 0.78);
    border: 1px solid rgba(127, 200, 255, 0.28);
    border-radius: 14px;
    padding: 14px 20px;
    transition: border-color 140ms cubic-bezier(0.23, 1, 0.32, 1),
                background-color 140ms cubic-bezier(0.23, 1, 0.32, 1);
}

.pin-bar-success {
    border-color: rgba(74, 222, 128, 0.65);
    background-color: rgba(20, 40, 32, 0.65);
}

.pin-bar-error {
    border-color: rgba(248, 113, 113, 0.70);
    background-color: rgba(45, 20, 24, 0.65);
}

.pin-dot {
    min-width: 12px;
    min-height: 12px;
    border-radius: 999px;
    background-color: rgba(148, 163, 184, 0.22);
    border: 1px solid rgba(148, 163, 184, 0.38);
    transition: background-color 130ms cubic-bezier(0.23, 1, 0.32, 1),
                border-color 130ms cubic-bezier(0.23, 1, 0.32, 1),
                transform 130ms cubic-bezier(0.23, 1, 0.32, 1);
}

.pin-dot-filled {
    background-color: #7fc8ff;
    border-color: #5eead4;
    transform: scale(1.16);
}

.pin-dot-success {
    background-color: #4ade80;
    border-color: #86efac;
    transform: scale(1.18);
}

.pin-dot-error {
    background-color: #f87171;
    border-color: #fca5a5;
}

.status-text {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 12px;
    color: #94a3b8;
}

.status-error {
    color: #f87171;
}

.status-success {
    color: #4ade80;
}

.hint-text {
    font-family: "JetBrainsMono Nerd Font", monospace;
    font-size: 11px;
    color: #64748b;
}

button.glass-pill {
    background-color: rgba(30, 36, 48, 0.72);
    border: 1px solid rgba(127, 200, 255, 0.22);
    border-radius: 999px;
    color: #cbd5e1;
    padding: 6px 16px;
    transition: background-color 140ms cubic-bezier(0.23, 1, 0.32, 1),
                border-color 140ms cubic-bezier(0.23, 1, 0.32, 1),
                transform 120ms cubic-bezier(0.23, 1, 0.32, 1);
}

button.glass-pill:hover {
    background-color: rgba(127, 200, 255, 0.14);
    border-color: rgba(127, 200, 255, 0.45);
    color: #f8fafc;
}

button.glass-pill:active {
    transform: scale(0.96);
}

button.glass-pill:disabled {
    opacity: 0.38;
}

button.glass-pill.active-filter {
    background-color: rgba(127, 200, 255, 0.20);
    border-color: #7fc8ff;
    color: #7fc8ff;
}

entry.glass-input {
    background-color: rgba(15, 17, 23, 0.78);
    border: 1px solid rgba(127, 200, 255, 0.22);
    border-radius: 12px;
    color: #e2e8f0;
    padding: 8px 12px;
}

entry.glass-input:focus-within {
    border-color: #5eead4;
}

list.glass-list {
    background-color: transparent;
}

list.glass-list > row.app-row {
    background-color: rgba(22, 27, 38, 0.65);
    border: 1px solid rgba(127, 200, 255, 0.12);
    border-radius: 14px;
    margin: 4px 0;
    padding: 10px 14px;
    transition: background-color 140ms cubic-bezier(0.23, 1, 0.32, 1),
                border-color 140ms cubic-bezier(0.23, 1, 0.32, 1);
}

list.glass-list > row.app-row:hover {
    background-color: rgba(30, 38, 54, 0.82);
    border-color: rgba(127, 200, 255, 0.30);
}

list.glass-list > row.app-row-locked {
    border-color: rgba(94, 234, 212, 0.32);
    background-color: rgba(20, 32, 42, 0.72);
}

switch:checked {
    background-color: #5eead4;
}
"""


def apply_glass_theme() -> Gtk.CssProvider:
    """Install Ghostty smoked-glass CSS on the default display."""
    provider = Gtk.CssProvider()
    provider.load_from_string(GLASS_CSS)
    display = Gdk.Display.get_default()
    if display is not None:
        Gtk.StyleContext.add_provider_for_display(
            display,
            provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
    return provider


def build_app_icon(icon_ref: str, size: int = 40) -> Gtk.Image:
    """Build a Gtk.Image from a theme icon name or file path with clean fallback."""
    if icon_ref:
        path = Path(icon_ref)
        if path.is_absolute() and path.exists():
            img = Gtk.Image.new_from_file(str(path))
            img.set_pixel_size(size)
            return img
        img = Gtk.Image.new_from_icon_name(icon_ref)
        img.set_pixel_size(size)
        return img
    img = Gtk.Image.new_from_icon_name("application-x-executable")
    img.set_pixel_size(size)
    return img
