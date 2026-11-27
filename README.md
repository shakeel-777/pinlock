# PinLock

Smoked-glass **RhythmTap** & PIN application locker for Arch Linux / GNOME Wayland (GTK4 + Libadwaita + Cairo), styled to match Ghostty.

## Features
- **RhythmTap unlock mode**: Unlock locked apps and your GNOME `Super+L` lockscreen (`rhythm-lockscreen@shakeel`) by tapping a secret beat cadence on `Space` (or any custom key). Speed-invariant ratio matching adapts to natural tempo shifts, with optional Stealth mode that hides tap count pips on screen.
- **2-take rhythm enrollment**: Calibrate inside **PinLock** (`Set Rhythm`) with live Cairo pulse feedback and consistency scoring.
- **Linux password & PIN backups**: GDM cold-boot login and `Super+L` password entry remain untouched as fallback (type any other key on `Super+L`, or click **Use PIN** on app locks with `scrypt` `~/.config/pinlock/auth.json`).
- **Brute-force protection**: Process-safe `fcntl.flock` lockout state (`~/.config/pinlock/lockout.json`) shared across RhythmTap and PIN with live countdown on screen.
- **Lock any app**: Toggle locks on `/usr/share/applications`, Flatpak, and `~/.local/share/applications` entries via the **PinLock** desktop app.
- **XDG & Wayland safe**: Forces `DBusActivatable=false`, wraps `[Desktop Action ...]` entries too, preserves `%u`/`%U`/`%f`/`%F` arguments, and backs up existing user `.desktop` overrides before modifying.
- **Zero idle RAM**: Runs on system Python 3 + GTK4/Adwaita only when opening PinLock or launching a locked app.

## Install
```bash
bash install.sh
```
Open **PinLock** from your GNOME app grid or run `pinlock` in Ghostty.

## Tests
```bash
python3 -m unittest discover -s tests -v
```

## Uninstall
```bash
bash uninstall.sh        # restores all locked apps and removes desktop integration
bash uninstall.sh --purge # also deletes ~/.config/pinlock
```
