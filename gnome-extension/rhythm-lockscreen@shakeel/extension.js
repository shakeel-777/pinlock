import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import { UnlockDialog } from 'resource:///org/gnome/shell/ui/unlockDialog.js';

const MIN_TAPS = 4;
const MAX_TAPS = 16;
const MAX_GAP_S = 4.0;
const PULSE_FLASH_MS = 130;

const MOD_MASK = Clutter.ModifierType.CONTROL_MASK |
    Clutter.ModifierType.MOD1_MASK |
    Clutter.ModifierType.MOD4_MASK |
    (Clutter.ModifierType.SUPER_MASK ?? 0) |
    (Clutter.ModifierType.META_MASK ?? 0);

const KEY_LABELS = {
    space: 'Space',
    comma: ',',
    period: '.',
    slash: '/',
    semicolon: ';',
    apostrophe: "'",
    minus: '-',
    equal: '=',
};

const DISALLOWED_KEYS = new Set([
    'Return', 'KP_Enter', 'Escape', 'BackSpace', 'Delete', 'Tab',
    'ISO_Left_Tab', 'Caps_Lock', 'Num_Lock', 'Scroll_Lock',
    'Control_L', 'Control_R', 'Alt_L', 'Alt_R', 'Super_L', 'Super_R',
    'Meta_L', 'Meta_R', 'Shift_L', 'Shift_R',
]);

let _origOpen = null;
let _origOnKeyPress = null;
let _activeExtension = null;

function _normalizeKeyName(rawName) {
    if (typeof rawName !== 'string')
        return null;
    const name = rawName.trim();
    if (!name || DISALLOWED_KEYS.has(name))
        return null;
    if (name === 'KP_Space')
        return 'space';
    if (name.length > 32 || /\s/.test(name))
        return null;
    if (name.length === 1 && /^[a-zA-Z]$/.test(name))
        return name.toLowerCase();
    return name;
}

function _keyLabel(triggerKey) {
    if (KEY_LABELS[triggerKey])
        return KEY_LABELS[triggerKey];
    if (triggerKey.length === 1)
        return triggerKey.toUpperCase();
    return triggerKey.replace(/_/g, ' ');
}

function _readJsonSafe(path) {
    try {
        const [ok, bytes] = GLib.file_get_contents(path);
        if (!ok)
            return null;
        return JSON.parse(new TextDecoder().decode(bytes));
    } catch {
        return null;
    }
}

function _loadPinLockSettings() {
    const cfgHome = GLib.getenv('XDG_CONFIG_HOME') ||
        GLib.build_filenamev([GLib.get_home_dir(), '.config']);
    const dir = GLib.build_filenamev([cfgHome, 'pinlock']);
    const cfg = _readJsonSafe(GLib.build_filenamev([dir, 'config.json'])) || {};
    const rhythm = _readJsonSafe(GLib.build_filenamev([dir, 'rhythm.json']));
    const lockout = _readJsonSafe(GLib.build_filenamev([dir, 'lockout.json'])) || {};

    if (!rhythm || cfg.auth_mode !== 'rhythm')
        return { active: false };

    const triggerKey = _normalizeKeyName(rhythm.trigger_key);
    if (!triggerKey || !Array.isArray(rhythm.ratios) || rhythm.ratios.length < MIN_TAPS - 1)
        return { active: false };

    const rawPause = Number(cfg.rhythm_auto_submit_ms);
    const autoSubmitMs = Number.isFinite(rawPause)
        ? Math.max(450, Math.min(2500, Math.round(rawPause)))
        : 950;

    const nowWall = Date.now() / 1000.0;
    const rawLockSec = Number(cfg.lockout_seconds);
    const maxLockSec = Number.isFinite(rawLockSec) ? Math.max(5, Math.min(3600, rawLockSec)) : 30;
    const rawUntil = Number(lockout.lock_until) || 0;
    const lockUntil = rawUntil > nowWall ? Math.min(rawUntil, nowWall + maxLockSec) : rawUntil;
    const lockedOut = lockUntil > nowWall;

    return {
        active: true,
        triggerKey,
        keyHint: triggerKey === 'space' ? _keyLabel(triggerKey) : 'secret key',
        stealth: cfg.rhythm_stealth !== false,
        autoSubmitMs,
        lockedOut,
        secondsRemaining: lockedOut ? Math.max(1, Math.ceil(lockUntil - nowWall)) : 0,
    };
}

export default class RhythmLockscreenExtension extends Extension {
    enable() {
        if (_activeExtension)
            return;
        _activeExtension = this;
        this._verifyBin = GLib.build_filenamev([
            GLib.get_home_dir(), '.local', 'bin', 'pinlock-rhythm-verify',
        ]);
        this._states = new WeakMap();

        if (!_origOpen)
            _origOpen = UnlockDialog.prototype.open;
        if (!_origOnKeyPress)
            _origOnKeyPress = UnlockDialog.prototype._onKeyPress;

        const ext = this;
        UnlockDialog.prototype.open = function (...args) {
            const ret = _origOpen.apply(this, args);
            ext._attachDialog(this);
            return ret;
        };
        UnlockDialog.prototype._onKeyPress = function (...args) {
            return ext._handleKeyPress(this, ...args);
        };

        Main.screenShield?.connectObject(
            'lock-screen-shown', () => {
                const dlg = Main.screenShield?._dialog;
                if (dlg instanceof UnlockDialog)
                    this._attachDialog(dlg);
            },
            'locked-changed', () => {
                if (Main.screenShield?.locked) {
                    const dlg = Main.screenShield?._dialog;
                    if (dlg instanceof UnlockDialog)
                        this._attachDialog(dlg);
                }
            },
            this
        );

        const currentDialog = Main.screenShield?._dialog;
        if (currentDialog instanceof UnlockDialog)
            this._attachDialog(currentDialog);
    }

    disable() {
        Main.screenShield?.disconnectObject(this);

        const currentDialog = Main.screenShield?._dialog;
        if (currentDialog instanceof UnlockDialog)
            this._detachDialog(currentDialog);

        if (_origOpen && UnlockDialog.prototype.open !== _origOpen)
            UnlockDialog.prototype.open = _origOpen;
        if (_origOnKeyPress && UnlockDialog.prototype._onKeyPress !== _origOnKeyPress)
            UnlockDialog.prototype._onKeyPress = _origOnKeyPress;

        _activeExtension = null;
        this._states = null;
    }

    _attachDialog(dialog) {
        if (!dialog || !this._states)
            return;

        const settings = _loadPinLockSettings();
        const existing = this._states.get(dialog);
        if (existing) {
            if (!settings.active) {
                this._detachDialog(dialog);
                return;
            }
            this._clearTimers(existing);
            existing.settings = settings;
            existing.keyDown = null;
            existing.busy = false;
            if (settings.lockedOut) {
                this._resetVisuals(existing, `Too many attempts · Wait ${settings.secondsRemaining}s`);
                existing.bar.add_style_class_name('rhythm-lock-bar-err');
                existing.statusLabel.add_style_class_name('rhythm-lock-status-err');
                this._startLockoutCountdown(existing, settings.secondsRemaining);
            } else {
                this._resetVisuals(existing);
            }
            return;
        }

        if (!settings.active || !dialog._clock)
            return;

        const container = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            style_class: 'rhythm-lock-container',
            x_align: Clutter.ActorAlign.CENTER,
        });

        const bar = new St.BoxLayout({
            orientation: Clutter.Orientation.VERTICAL,
            style_class: 'rhythm-lock-bar',
            x_align: Clutter.ActorAlign.CENTER,
        });

        const pipsBox = new St.BoxLayout({
            style_class: 'rhythm-lock-pips',
            x_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });
        bar.add_child(pipsBox);

        const defaultMsg = settings.lockedOut
            ? `Too many attempts · Wait ${settings.secondsRemaining}s`
            : `Tap ${settings.keyHint} rhythm to unlock`;
        const statusLabel = new St.Label({
            style_class: settings.lockedOut
                ? 'rhythm-lock-status rhythm-lock-status-err'
                : 'rhythm-lock-status',
            text: defaultMsg,
            x_align: Clutter.ActorAlign.CENTER,
        });
        bar.add_child(statusLabel);

        const hintLabel = new St.Label({
            style_class: 'rhythm-lock-hint',
            text: 'Type any other key or click for password',
            x_align: Clutter.ActorAlign.CENTER,
        });
        bar.add_child(hintLabel);

        if (settings.lockedOut)
            bar.add_style_class_name('rhythm-lock-bar-err');

        container.add_child(bar);
        dialog._clock?.add_child(container);

        const state = {
            settings,
            container,
            bar,
            pipsBox,
            statusLabel,
            taps: [],
            keyDown: null,
            busy: false,
            destroyed: false,
            cancellable: null,
            autoTimerId: 0,
            pulseTimerId: 0,
            errorTimerId: 0,
            lockoutTimerId: 0,
        };

        // Scope signal lifetimes to `container` so child/dialog disposal never triggers
        // `.disconnect()` on already-disposed GObjects during UnlockDialog teardown.
        dialog._keyController?.connectObject('key-release', () => {
            if (state.destroyed || !dialog._keyController)
                return;
            const [, keyval] = dialog._keyController.get_key();
            const norm = _normalizeKeyName(Clutter.keyval_name(keyval));
            if (norm && state.keyDown === norm)
                state.keyDown = null;
        }, container);

        dialog._promptBox?.connectObject('notify::visible', () => {
            if (state.destroyed)
                return;
            if (dialog._promptBox.visible) {
                state.cancellable?.cancel();
                state.cancellable = null;
                state.busy = false;
                state.keyDown = null;
                this._resetVisuals(state);
            }
        }, container);

        container.connect('destroy', () => {
            state.destroyed = true;
            this._clearTimers(state);
            this._states?.delete(dialog);
        });

        this._states.set(dialog, state);
        if (settings.lockedOut)
            this._startLockoutCountdown(state, settings.secondsRemaining);
    }

    _detachDialog(dialog) {
        const state = this._states?.get(dialog);
        if (!state)
            return;

        state.destroyed = true;
        this._clearTimers(state);
        this._states.delete(dialog);
        if (state.container && state.container.get_parent())
            state.container.destroy();
    }

    _clearTimers(state) {
        if (state.cancellable) {
            state.cancellable.cancel();
            state.cancellable = null;
        }
        for (const key of ['autoTimerId', 'pulseTimerId', 'errorTimerId', 'lockoutTimerId']) {
            if (state[key]) {
                GLib.source_remove(state[key]);
                state[key] = 0;
            }
        }
    }

    _startLockoutCountdown(state, initialSeconds) {
        if (state.lockoutTimerId) {
            GLib.source_remove(state.lockoutTimerId);
            state.lockoutTimerId = 0;
        }
        const deadline = (GLib.get_monotonic_time() / 1_000_000.0) + Math.max(1, initialSeconds);
        state.lockoutTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 500, () => {
            if (state.destroyed) {
                state.lockoutTimerId = 0;
                return GLib.SOURCE_REMOVE;
            }
            const rem = deadline - (GLib.get_monotonic_time() / 1_000_000.0);
            if (rem > 0) {
                state.statusLabel.text = `Too many attempts · Wait ${Math.ceil(rem)}s`;
                return GLib.SOURCE_CONTINUE;
            }
            state.lockoutTimerId = 0;
            state.settings.lockedOut = false;
            this._resetVisuals(state);
            return GLib.SOURCE_REMOVE;
        });
    }

    _clearAutoTimer(state) {
        if (state.autoTimerId) {
            GLib.source_remove(state.autoTimerId);
            state.autoTimerId = 0;
        }
    }

    _resetVisuals(state, message = null) {
        this._clearAutoTimer(state);
        state.taps = [];
        state.pipsBox.destroy_all_children();
        state.pipsBox.visible = false;
        state.bar.remove_style_class_name('rhythm-lock-bar-pulse');
        state.bar.remove_style_class_name('rhythm-lock-bar-ok');
        state.bar.remove_style_class_name('rhythm-lock-bar-err');
        state.statusLabel.remove_style_class_name('rhythm-lock-status-ok');
        state.statusLabel.remove_style_class_name('rhythm-lock-status-err');
        state.statusLabel.text = message ?? `Tap ${state.settings.keyHint} rhythm to unlock`;
    }

    _flashBeat(state) {
        state.bar.remove_style_class_name('rhythm-lock-bar-err');
        state.bar.remove_style_class_name('rhythm-lock-bar-ok');
        state.statusLabel.remove_style_class_name('rhythm-lock-status-err');
        state.statusLabel.remove_style_class_name('rhythm-lock-status-ok');
        state.bar.add_style_class_name('rhythm-lock-bar-pulse');

        if (!state.settings.stealth) {
            state.pipsBox.visible = true;
            state.pipsBox.add_child(new St.Widget({ style_class: 'rhythm-lock-pip' }));
        }
        state.statusLabel.text = `Tap ${state.settings.keyHint} rhythm to unlock`;

        if (state.pulseTimerId) {
            GLib.source_remove(state.pulseTimerId);
            state.pulseTimerId = 0;
        }
        state.pulseTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, PULSE_FLASH_MS, () => {
            state.pulseTimerId = 0;
            if (!state.destroyed)
                state.bar.remove_style_class_name('rhythm-lock-bar-pulse');
            return GLib.SOURCE_REMOVE;
        });
    }

    _handleKeyPress(dialog, ...args) {
        const state = this._states?.get(dialog);
        if (!state || state.destroyed || !state.settings.active || !dialog._keyController)
            return _origOnKeyPress.apply(dialog, args);

        if (dialog._activePage === dialog._promptBox ||
            (dialog._promptBox && dialog._promptBox.visible))
            return _origOnKeyPress.apply(dialog, args);

        const [ok, keyval] = dialog._keyController.get_key();
        if (!ok)
            return _origOnKeyPress.apply(dialog, args);

        const [, pressedMods] = dialog._keyController.get_state();
        if (pressedMods & MOD_MASK)
            return Clutter.EVENT_PROPAGATE;

        if (state.busy)
            return Clutter.EVENT_STOP;

        const keyName = Clutter.keyval_name(keyval);
        const norm = _normalizeKeyName(keyName);

        if (norm && norm === state.settings.triggerKey) {
            if (state.keyDown === norm)
                return Clutter.EVENT_STOP;
            state.keyDown = norm;
            dialog.emit('wake-up-screen');

            const now = GLib.get_monotonic_time() / 1_000_000.0;
            if (state.taps.length > 0 && (now - state.taps[state.taps.length - 1]) > MAX_GAP_S)
                this._resetVisuals(state);

            if (state.taps.length >= MAX_TAPS) {
                this._submitRhythm(dialog, state);
                return Clutter.EVENT_STOP;
            }

            state.taps.push(now);
            this._flashBeat(state);

            this._clearAutoTimer(state);
            if (state.taps.length >= MIN_TAPS) {
                state.autoTimerId = GLib.timeout_add(
                    GLib.PRIORITY_DEFAULT,
                    state.settings.autoSubmitMs,
                    () => {
                        state.autoTimerId = 0;
                        if (!state.destroyed && !state.busy && state.taps.length >= MIN_TAPS)
                            this._submitRhythm(dialog, state);
                        return GLib.SOURCE_REMOVE;
                    }
                );
            }
            return Clutter.EVENT_STOP;
        }

        if (state.taps.length > 0 &&
            (keyval === Clutter.KEY_Return || keyval === Clutter.KEY_KP_Enter)) {
            this._submitRhythm(dialog, state);
            return Clutter.EVENT_STOP;
        }

        if (state.taps.length > 0 &&
            (keyval === Clutter.KEY_BackSpace || keyval === Clutter.KEY_Delete)) {
            this._resetVisuals(state);
            return Clutter.EVENT_STOP;
        }

        // Any other key clears partial taps and opens the stock Linux password prompt safely.
        this._resetVisuals(state);
        return _origOnKeyPress.apply(dialog, args);
    }

    _submitRhythm(dialog, state) {
        if (state.busy || state.taps.length === 0)
            return;

        this._clearAutoTimer(state);
        state.busy = true;
        const payload = JSON.stringify({
            timestamps: state.taps,
            key_name: state.settings.triggerKey,
            app_name: 'gnome-lockscreen',
        });

        try {
            const cancellable = new Gio.Cancellable();
            state.cancellable = cancellable;
            const proc = Gio.Subprocess.new(
                [this._verifyBin],
                Gio.SubprocessFlags.STDIN_PIPE |
                    Gio.SubprocessFlags.STDOUT_PIPE |
                    Gio.SubprocessFlags.STDERR_SILENT
            );
            proc.communicate_utf8_async(payload, cancellable, (_proc, res) => {
                let parsed = { ok: false, reason: 'Verification failed' };
                try {
                    const [, stdout] = proc.communicate_utf8_finish(res);
                    if (stdout)
                        parsed = JSON.parse(stdout.trim());
                } catch {
                    // Fall through to safe failure handling
                }

                if (state.destroyed || state.cancellable !== cancellable)
                    return;

                state.cancellable = null;
                state.busy = false;
                if (parsed.ok) {
                    state.keyDown = null;
                    this._resetVisuals(state, 'Unlocked');
                    state.bar.add_style_class_name('rhythm-lock-bar-ok');
                    state.statusLabel.add_style_class_name('rhythm-lock-status-ok');
                    // Must use animate=false (matching logind Unlock): deactivate(true) starts a
                    // second translation_y ease in _continueDeactivate that cancels _hideLockScreenComplete(),
                    // wedging ScreenShield._lockScreenState in HIDING and breaking subsequent Super+L locks.
                    if (Main.screenShield && (Main.screenShield.locked || Main.screenShield.active))
                        Main.screenShield.deactivate(false);
                    return;
                }

                this._resetVisuals(state, parsed.reason || 'Wrong rhythm');
                state.bar.add_style_class_name('rhythm-lock-bar-err');
                state.statusLabel.add_style_class_name('rhythm-lock-status-err');
                if (state.errorTimerId) {
                    GLib.source_remove(state.errorTimerId);
                    state.errorTimerId = 0;
                }
                if (parsed.locked_out) {
                    state.settings.lockedOut = true;
                    this._startLockoutCountdown(state, Number(parsed.seconds_remaining) || 30);
                } else {
                    state.errorTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 2200, () => {
                        state.errorTimerId = 0;
                        if (!state.destroyed && state.taps.length === 0)
                            this._resetVisuals(state);
                        return GLib.SOURCE_REMOVE;
                    });
                }
            });
        } catch {
            state.cancellable = null;
            state.busy = false;
            this._resetVisuals(state, 'Use password to unlock');
            state.bar.add_style_class_name('rhythm-lock-bar-err');
            state.statusLabel.add_style_class_name('rhythm-lock-status-err');
        }
    }
}
