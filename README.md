# Facelock — face-unlock for GNOME lock screen (Arch, GDM/PAM)

A production-hardened face-unlock system for a regular RGB webcam, wired into
PAM so it's a real auth factor on your GDM lock screen — not a screensaver hack.

**Built for:** Arch Linux, GNOME/GDM, a plain (non-IR) webcam.

---

## Honest security summary

This is **not** as strong as Howdy + an IR camera. Without IR depth data there's
no hardware-level way to fully rule out a well-executed, high-resolution video
replay engineered specifically to beat this pipeline by someone who has your
enrolled photo and time to test. Three independent signals are required together —
blink liveness, MiniFASNetV2 anti-spoofing, and ArcFace identity — which closes
most of the gap any single RGB signal leaves open, but the fundamental RGB
limitation remains.

What this **is**: a strong convenience factor with real anti-spoofing, full local
operation (no network, no cloud), and production-grade engineering around it —
rate-limiting, structured logging, a self-test tool, a safe installer, and a real
test suite. All biometric data stays on your machine.

---

## File overview

| File | Purpose |
|------|---------|
| `enroll.py` | Capture and store your face embedding |
| `verify.py` | Main auth logic — runs on every lock-screen attempt (dlib + anti-spoof + ArcFace) |
| `verify_fast.py` | Lightweight auth — ArcFace only, no dlib/anti-spoof (~3s vs ~10s load) |
| `anti_spoof.py` | MiniFASNetV2 liveness scorer (ONNX) |
| `config.py` | All defaults; override via `~/.config/facelock/config.json` |
| `lockout.py` | Rate-limiting — locks out after N failures |
| `logging_setup.py` | Structured rotating JSONL logs |
| `doctor.py` | Self-test: checks every dependency and model file before you touch PAM |
| `install.sh` | Safe installer — creates venv, installs deps, sets up config dir |
| `uninstall.sh` | Removes everything; refuses to run if PAM line is still present |
| `facelock_verify.sh` | Shell wrapper PAM calls; catches pre-Python failures |
| `facelock_app.sh` | App lock wrapper — calls the lock screen GUI |
| `facelock_app_gui.py` | Android-style fullscreen lock screen (PIN keypad + face scan simultaneously) |
| `facelock_lock_all.sh` | Wraps all installed apps behind face/PIN verification |
| `facelock_unlock_all.sh` | Restores original .desktop files, removes app wrappers |
| `pam-gdm-password.snippet` | The one line to add to `/etc/pam.d/gdm-password` |
| `test_facelock.py` | 27 unit tests — EAR math, crop geometry, config, lockout logic |

---

## How it works

Every lock-screen attempt runs `verify.py`. Three independent signals must all
agree **in the same session** before access is granted:

1. **Blink liveness** — dlib 68-point EAR tracking. Requires a genuine
   closed-then-open blink, defeating static photos.
2. **Anti-spoof classifier** — MiniFASNetV2 (Silent-Face-Anti-Spoofing), a
   real model trained on live vs. print/replay attacks, defeating most video-loop
   and screen-replay attempts that blink detection alone would miss.
3. **Identity match** — ArcFace (InsightFace `buffalo_l`) cosine similarity
   against your enrolled embedding.

InsightFace's SCRFD detector runs once per frame; that bounding box is reused for
both the dlib shape predictor (blink/EAR) and the anti-spoof crop — one detection
pass per frame, no redundant work.

**Rate-limiting:** after 5 consecutive failures, face auth is locked out for 30
seconds. State survives crashes via atomic file writes. Lockout is configurable.

**Logging:** every auth outcome is written as a structured JSON line to
`~/.config/facelock/verify.log`, auto-rotated at 1MB (3 backups kept). Queryable
with `jq`:

```bash
jq 'select(.event == "verify_failure")' ~/.config/facelock/verify.log
```

**CPU/GPU/battery:** facelock only runs during authentication — it is not a
background daemon, so idle battery drain is zero. During the ~2–8 second auth
window it uses CPU only (`CPUExecutionProvider` throughout — GPU is never
touched). On a mid-range laptop expect ~30–60% of one core during that window.
Total energy cost per unlock is negligible.

---

## Install

### 0. Prerequisites

```bash
sudo pacman -S python cmake base-devel python-gobject
```

`python-gobject` is needed for the app lock GUI (GTK3). If you skip app lock, it's optional.

### 1. Get the files

Unzip into `~/facelock`. If you put it elsewhere, update `pam-gdm-password.snippet`
to match.

### 2. Run the installer

```bash
cd ~/facelock
bash install.sh
```

This creates the virtualenv, installs all Python dependencies (dlib compiles from
source, ~5–10 min), creates `~/.config/facelock/` with correct permissions, and
prints the next steps.

Pass `--camera N` if your webcam isn't index 0:

```bash
bash install.sh --camera 1
```

### 3. Get the dlib landmark model

```bash
cd ~/.config/facelock
curl -L -o shape_predictor_68_face_landmarks.dat.bz2 \
  http://dlib.net/files/shape_predictor_68_face_landmarks.dat.bz2
bunzip2 shape_predictor_68_face_landmarks.dat.bz2
```

### 4. Get the anti-spoofing model

Search GitHub or Hugging Face for: `Silent-Face-Anti-Spoofing onnx`
(the `2.7_80x80_MiniFASNetV2` model, Apache 2.0). Place it at:

```bash
~/.config/facelock/anti_spoof_model.onnx
```

Verify it loads:

```bash
source ~/facelock/venv/bin/activate
python3 -c "import onnxruntime as ort; ort.InferenceSession('$HOME/.config/facelock/anti_spoof_model.onnx')"
```

Get it from a repo with visible history and reasonable stars — not a random
file-sharing link.

### 5. Run the doctor

```bash
source ~/facelock/venv/bin/activate
python3 ~/facelock/doctor.py
```

Fix anything it flags before continuing. Don't proceed until all checks pass.

### 6. Enroll your face

```bash
python3 ~/facelock/enroll.py
```

Sit in the lighting conditions you'll actually use at your lock screen.

### 7. Calibrate — do this before touching PAM

```bash
python3 ~/facelock/verify.py --calibrate
```

This prints live scores each frame without making any pass/fail decision:

```
ear=0.312  blink_seen=False  similarity=0.451  live_score=0.973
ear=0.085  blink_seen=True   similarity=0.449  live_score=0.971
```

Run it several times: as yourself under normal lighting, in worse light, and
while holding a photo or video of yourself up to the camera. Watch:

- **`similarity`** — ArcFace match. Default threshold `0.38`. Genuine-you should
  score well above it; impostor attempts well below.
- **`live_score`** — MiniFASNet P(live). Default threshold `0.85`. Live face
  should be close to 1.0; a phone screen significantly lower. If your setup
  doesn't show a clear gap, treat this signal with reduced trust.

Then test for real:

```bash
python3 ~/facelock/verify.py
```

Confirm it matches you, rejects a photo/video of you, times out cleanly, and
rejects someone else. **Do not proceed to step 8 until this behaves correctly.**

### 8. ⚠️ Wire into PAM

**Before touching anything**, open a second terminal as root and keep it open:

```bash
sudo -i
```

Do not close it until you've confirmed the lock screen still works. If
`gdm-password` is misconfigured this root shell is how you recover.

```bash
sudo nano /etc/pam.d/gdm-password
```

Add the line from `pam-gdm-password.snippet` **above** all existing `auth` lines,
replacing `YOUR_USERNAME` and the path as instructed in the snippet.

Lock your screen (`Super+L`) and test. Face unlock should trigger on a successful
blink + match; on failure or timeout it should fall through to your password.

**If you get locked out:** use the root terminal to remove the line you added, or
switch to a TTY (`Ctrl+Alt+F3`) and fix it from there.

### 9. (Optional) Wire into `sudo` or screensaver

The same `pam_exec.so` line works in `/etc/pam.d/sudo` or
`/etc/pam.d/gnome-screensaver`. Test each independently with the same caution as
step 8.

---

## Configuration

All tunable values live in `~/.config/facelock/config.json`. Create or edit this
file — unknown keys are ignored (safe to add future options). Missing keys fall
back to the defaults shown below.

```json
{
    "camera_index": 0,
    "timeout": 8.0,
    "match_threshold": 0.38,
    "antispoof_threshold": 0.85,
    "max_failures": 5,
    "lockout_seconds": 30,
    "log_max_bytes": 1048576,
    "log_backup_count": 3
}
```

Changes take effect on the next verify attempt — no restart needed.

---

## Running the tests

No camera, models, or network required:

```bash
source ~/facelock/venv/bin/activate
python3 ~/facelock/test_facelock.py
```

Expected output: `Ran 27 tests ... OK`

Tests cover EAR geometry, anti-spoof crop math, config loading and override
behaviour, and all lockout state transitions including expiry, corruption, and
atomic write consistency.

---

## Viewing logs

```bash
# All events, newest first
tac ~/.config/facelock/verify.log | head -20

# Only failures
jq 'select(.event == "verify_failure")' ~/.config/facelock/verify.log

# Lockout events
jq 'select(.event == "locked_out")' ~/.config/facelock/verify.log

# Successes today
jq 'select(.event == "verify_success")' ~/.config/facelock/verify.log
```

---

## What's solid vs. what to improve further

**Solid:**
- Real PAM integration with `sufficient` (never `requisite`) — a bug or camera
  failure falls through to your password, never locks you out.
- Three independent signals — blink, anti-spoof, identity — all required.
- Rate-limiting with persistent, crash-safe lockout state.
- Structured rotating logs — queryable with `jq`, never grows unbounded.
- `doctor.py` self-test catches misconfigurations before they touch PAM.
- Safe installer and uninstaller (uninstaller checks PAM state first).
- 27 passing unit tests on all pure logic.
- 100% local — no network calls anywhere, biometric data never leaves the machine.

**If you want to push further:**
- Add the full 3-scale anti-spoof ensemble (scales 1, 2.7, and 4) — meaningfully
  more accurate per the upstream repo's benchmarks.
- Add an active challenge-response prompt (e.g. random head-turn direction) — a
  genuinely different defense class that requires real-time response to an
  unpredictable cue.
- Package as an AUR package for cleaner installation and updates.

---

## Lock screen watcher (for GNOME Wayland)

PAM alone doesn't trigger face unlock on the GNOME lock screen under Wayland
because `pam_authenticate()` isn't called until the user types a password.
The watcher bridges this gap by listening for screen-lock events via DBus
and running `verify.py` automatically.

### Setup

```bash
# Enable user service persistence across reboots
sudo loginctl enable-linger $USER

# Start the watcher (auto-starts on login)
systemctl --user daemon-reload
systemctl --user enable --now facelock-watcher.service
```

### How it works

`facelock_watcher.sh` listens to `org.gnome.ScreenSaver.ActiveChanged` on the
session DBus. When the screen locks, it runs `verify.py`. On success it calls
`loginctl unlock-session`. On failure it falls through to the password prompt.

The watcher is idle when not in use (~1MB RAM, 0% CPU).

### Files

| File | Purpose |
|------|---------|
| `facelock_watcher.sh` | DBus monitor + unlock loop |
| `facelock-watcher.service` | systemd user service definition |

---

## App lock — face-verify before launching any application

Wraps all installed applications so they require face verification (or PIN)
before opening from the app grid, terminal, or Alt+F2.

### How it works

1. `facelock_lock_all.sh` creates wrapper scripts in `/usr/local/bin/` (which
   is before `/usr/bin` in `$PATH`) for every installed app.
2. It **backs up** each app's `.desktop` file (`.facelock.bak`), then modifies
   the `Exec=` line to point to the wrapper.
3. When you open an app, a **fullscreen lock screen** appears immediately with a
   PIN number pad (Android-style). Face verification runs **simultaneously in
   the background** using the lightweight ArcFace-only pipeline (`verify_fast.py`
   logic — no dlib, no anti-spoof, loads in ~3s).
4. **Whichever succeeds first wins** — face match auto-dismisses the lock screen,
   or enter your PIN and it auto-submits on the 4th digit (no Enter needed).
5. Uses the **same CPU/RAM/battery** as before — no extra load. The GUI exits
   completely after auth, no background daemon.

### Setup

```bash
# Install the GTK dependency (needed for the lock screen GUI)
sudo pacman -S python-gobject

# Set your PIN (only needed once)
echo -n "YOUR_PIN" > ~/.config/facelock/pin
chmod 600 ~/.config/facelock/pin

# Lock all apps
sudo bash ~/facelock/facelock_lock_all.sh
```

### Maintenance — after `pacman -Syu`

Package updates restore original `.desktop` files for updated packages.
**Just re-run the script** — it skips already-locked apps and re-locks the rest:

```bash
sudo bash ~/facelock/facelock_lock_all.sh
```

**Do NOT delete `/usr/local/bin/*` first** — that breaks the locks on
already-locked apps (their `.desktop` files still point to missing wrappers).

### Unlock all apps (safe)

```bash
sudo bash ~/facelock/facelock_unlock_all.sh
```

This restores `.desktop` files from backups and removes wrappers.
No packages need reinstalling.

### Troubleshooting

**Apps disappeared from app grid?** The `.desktop` files point to deleted
wrappers. Run the unlock script to restore them:

```bash
sudo bash ~/facelock/facelock_unlock_all.sh
```

Then re-lock if desired:

```bash
sudo bash ~/facelock/facelock_lock_all.sh
```

To change your PIN, edit `~/.config/facelock/pin`.

---

## Uninstall

```bash
bash ~/facelock/uninstall.sh
```

The uninstaller will refuse to proceed if it detects facelock is still referenced
in `/etc/pam.d/gdm-password`. Remove that line first (with a root terminal open),
then re-run.

Manual steps if you prefer:

```bash
sudo nano /etc/pam.d/gdm-password   # remove the pam_exec.so line
rm -rf ~/facelock ~/.config/facelock
```
