"""Comprehensive unit, security, desktop, and GTK4 UI tests for PinLock."""
import json
import logging
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock as mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pinlock import auth, config, desktop_apps, lockout, logging_setup, rhythm  # noqa: E402


class TestConfig(unittest.TestCase):
    def test_defaults_clamping_and_bool_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_file = Path(td) / "config.json"
            cfg_file.write_text(
                json.dumps({
                    "max_failures": True,  # bool must not coerce to int(1)
                    "lockout_seconds": 1,
                    "log_max_bytes": 10,
                    "log_backup_count": 0,
                    "auto_submit": "yes",  # non-bool must not coerce
                    "auth_mode": "invalid",  # invalid enum falls back to pin
                    "rhythm_auto_submit_ms": 100,
                    "unknown": "x",
                }),
                encoding="utf-8",
            )
            with mock.patch.object(config, "CONFIG_FILE", cfg_file):
                cfg = config.load()
            self.assertNotIn("unknown", cfg)
            self.assertEqual(cfg["max_failures"], config.DEFAULTS["max_failures"])
            self.assertEqual(cfg["lockout_seconds"], 5)
            self.assertEqual(cfg["log_max_bytes"], 4096)
            self.assertEqual(cfg["log_backup_count"], 1)
            self.assertIs(cfg["auto_submit"], True)
            self.assertEqual(cfg["auth_mode"], "pin")
            self.assertEqual(cfg["rhythm_auto_submit_ms"], 450)

    def test_save_and_corrupt_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td) / "cfg"
            cfg_file = cfg_dir / "config.json"
            with mock.patch.object(config, "CONFIG_DIR", cfg_dir), mock.patch.object(config, "CONFIG_FILE", cfg_file):
                saved = config.save({"max_failures": 8, "auto_submit": False})
                self.assertEqual(saved["max_failures"], 8)
                self.assertIs(saved["auto_submit"], False)
                self.assertEqual(stat.S_IMODE(cfg_dir.stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(cfg_file.stat().st_mode), 0o600)

                cfg_file.write_text("{broken", encoding="utf-8")
                fallback = config.load()
                self.assertEqual(fallback["max_failures"], config.DEFAULTS["max_failures"])


class TestLogging(unittest.TestCase):
    def tearDown(self) -> None:
        logger = logging.getLogger("pinlock")
        for h in list(logger.handlers):
            h.close()
        logger.handlers.clear()

    def test_jsonl_rotation_and_permissions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td) / "cfg"
            log_file = cfg_dir / "pinlock.log"
            cfg = {**config.DEFAULTS, "log_max_bytes": 4096, "log_backup_count": 2}
            with mock.patch.object(config, "CONFIG_DIR", cfg_dir), mock.patch.object(config, "LOG_FILE", log_file):
                log = logging_setup.get_logger(cfg)
                for i in range(80):
                    log.info("pin_unlocked", app=f"app-{i}-" + ("x" * 60))
                self.assertEqual(stat.S_IMODE(log_file.stat().st_mode), 0o600)
                rotated = log_file.with_name("pinlock.log.1")
                self.assertTrue(rotated.exists())
                self.assertEqual(stat.S_IMODE(rotated.stat().st_mode), 0o600)
                recent = logging_setup.read_recent_events(limit=5)
                self.assertEqual(len(recent), 5)
                self.assertEqual(recent[0]["event"], "pin_unlocked")


class TestLockout(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.lock_path = Path(self.tmp.name) / "lockout.json"
        self.cfg = {"max_failures": 3, "lockout_seconds": 15}

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_triggers_clamps_and_resets(self) -> None:
        self.assertEqual(lockout.is_locked_out(self.cfg, self.lock_path), (False, 0.0))
        self.assertEqual(lockout.record_failure(self.cfg, self.lock_path)[:2], (1, False))
        self.assertEqual(lockout.record_failure(self.cfg, self.lock_path)[:2], (2, False))
        f3, l3, rem = lockout.record_failure(self.cfg, self.lock_path)
        self.assertEqual((f3, l3), (3, True))
        self.assertGreater(rem, 0.0)

        # Calling record_failure while already locked does not extend or crash
        f4, l4, _ = lockout.record_failure(self.cfg, self.lock_path)
        self.assertEqual((f4, l4), (3, True))

        # Future clock-skewed lock_until gets clamped to lockout_seconds
        data = json.loads(self.lock_path.read_text(encoding="utf-8"))
        data["lock_until"] = time.time() + 99999
        self.lock_path.write_text(json.dumps(data), encoding="utf-8")
        locked, rem2 = lockout.is_locked_out(self.cfg, self.lock_path)
        self.assertTrue(locked)
        self.assertLessEqual(rem2, self.cfg["lockout_seconds"] + 0.1)

        lockout.record_success(self.lock_path)
        self.assertEqual(lockout.failure_count(self.lock_path), 0)

    def test_expired_lockout_resets_counter(self) -> None:
        for _ in range(3):
            lockout.record_failure(self.cfg, self.lock_path)
        data = json.loads(self.lock_path.read_text(encoding="utf-8"))
        data["lock_until"] = time.time() - 2.0
        self.lock_path.write_text(json.dumps(data), encoding="utf-8")

        self.assertFalse(lockout.is_locked_out(self.cfg, self.lock_path)[0])
        self.assertEqual(lockout.failure_count(self.lock_path), 0)
        self.assertEqual(lockout.record_failure(self.cfg, self.lock_path)[:2], (1, False))


class TestAuth(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.auth_file = self.root / "auth.json"
        self.lock_file = self.root / "lockout.json"
        self.log_file = self.root / "pinlock.log"
        self.cfg = {**config.DEFAULTS, "max_failures": 2, "lockout_seconds": 10}
        self._p1 = mock.patch.object(config, "CONFIG_DIR", self.root)
        self._p2 = mock.patch.object(config, "LOG_FILE", self.log_file)
        self._p1.start()
        self._p2.start()

    def tearDown(self) -> None:
        logger = logging.getLogger("pinlock")
        for h in list(logger.handlers):
            h.close()
        logger.handlers.clear()
        self._p2.stop()
        self._p1.stop()
        self.tmp.cleanup()

    def test_validation_unicode_spaces_and_lockout(self) -> None:
        for bad in ("12a4", "123", " 1234", "1234 ", "١٢٣٤"):  # ASCII digits only
            ok, _ = auth.set_pin(bad, cfg=self.cfg, auth_file=self.auth_file, lockout_file=self.lock_file)
            self.assertFalse(ok, f"Should reject {bad!r}")

        ok, _ = auth.set_pin("2580", cfg=self.cfg, auth_file=self.auth_file, lockout_file=self.lock_file)
        self.assertTrue(ok)
        self.assertEqual(stat.S_IMODE(self.auth_file.stat().st_mode), 0o600)
        self.assertNotIn("2580", self.auth_file.read_text(encoding="utf-8"))

        self.assertTrue(auth.verify_pin("2580", cfg=self.cfg, auth_file=self.auth_file, lockout_file=self.lock_file).ok)

        # Corrupt auth.json is rejected safely
        broken = self.root / "broken_auth.json"
        broken.write_text("{corrupt", encoding="utf-8")
        self.assertFalse(auth.is_pin_configured(broken))
        self.assertFalse(auth.verify_pin("2580", cfg=self.cfg, auth_file=broken, lockout_file=self.lock_file).ok)

        # Concurrent verify_pin race check: total failure count stops at max_failures
        results: list[auth.VerifyResult] = []
        lock = threading.Lock()

        def attempt() -> None:
            r = auth.verify_pin("0000", cfg=self.cfg, auth_file=self.auth_file, lockout_file=self.lock_file)
            with lock:
                results.append(r)

        threads = [threading.Thread(target=attempt) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(sum(1 for r in results if not r.locked_out), 1)
        self.assertEqual(sum(1 for r in results if r.locked_out), 4)

    def test_legacy_migration_and_guards(self) -> None:
        legacy = self.root / "legacy_facelock"
        legacy.mkdir()
        (legacy / "pin").write_text("4321", encoding="utf-8")
        (legacy / "config.json").write_text(json.dumps({"max_failures": 7}), encoding="utf-8")

        with mock.patch.object(config, "CONFIG_FILE", self.root / "config.json"):
            self.assertTrue(auth.migrate_legacy_facelock(legacy, self.auth_file, self.lock_file))
        self.assertFalse((legacy / "pin").exists())
        self.assertTrue(auth.verify_pin("4321", cfg=self.cfg, auth_file=self.auth_file, lockout_file=self.lock_file).ok)

        # Does not overwrite existing auth.json
        (legacy / "pin").write_text("9999", encoding="utf-8")
        self.assertFalse(auth.migrate_legacy_facelock(legacy, self.auth_file, self.lock_file))


class TestDesktopApps(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.sys_dir = self.root / "sys_apps"
        self.user_dir = self.root / "user_apps"
        self.backup_dir = self.root / "backups"
        self.manifest = self.root / "locked_apps.json"
        # Include space, quote, and '$' in launcher path to verify XDG + GKeyFile escaping!
        self.launcher = self.root / 'bin "$test' / "pinlock-launch"
        self.sys_dir.mkdir()
        self.user_dir.mkdir()
        self.launcher.parent.mkdir()
        self.launcher.write_text("#!/bin/sh\n", encoding="utf-8")
        self.launcher.chmod(0o755)

        (self.sys_dir / "org.gnome.Nautilus.desktop").write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Files\n"
            "Exec = nautilus --new-window %U\n"
            "Icon=org.gnome.Nautilus\n"
            "DBusActivatable = true\n"
            "\n"
            "[Desktop Action new-window]\n"
            "Name=New Window\n"
            "Exec = nautilus --new-window\n",
            encoding="utf-8",
        )
        (self.sys_dir / "missing_bin.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Missing\nTryExec=/no/such/binary\nExec=/no/such/binary\n",
            encoding="utf-8",
        )
        # app_id with '%' and user override mentioning 'pinlock-launch' in Comment & Exec args
        (self.user_dir / "my%uapp.desktop").write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Percent App\n"
            "Comment=Mentions pinlock-launch safely\n"
            "Exec=echo pinlock-launch %u\n"
            "Icon=utilities-terminal\n",
            encoding="utf-8",
        )
        # Symlink user override
        sym_target = self.root / "gta-real.desktop"
        sym_target.write_text(
            "[Desktop Entry]\nType=Application\nName=GTA SA\nExec=/bin/true\nIcon=games\n",
            encoding="utf-8",
        )
        (self.user_dir / "gta-sa.desktop").symlink_to(sym_target)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_security_wrapping_symlinks_and_gio_parse(self) -> None:
        # Path traversal & reserved IDs rejected
        self.assertFalse(desktop_apps.validate_app_id("../evil"))
        self.assertFalse(desktop_apps.validate_app_id("a/b"))
        self.assertFalse(desktop_apps.lock_app("../evil", launcher_path=self.launcher, user_dir=self.user_dir)[0])
        self.assertFalse(desktop_apps.lock_app("pinlock", launcher_path=self.launcher, user_dir=self.user_dir)[0])

        apps = desktop_apps.discover_apps(
            user_dir=self.user_dir,
            system_dirs=(self.sys_dir,),
            manifest_path=self.manifest,
            backup_dir=self.backup_dir,
        )
        self.assertEqual([a.app_id for a in apps], ["org.gnome.Nautilus", "gta-sa", "my%uapp"])

        # Whitespace around '=' must still be wrapped; DBusActivatable=true -> false
        self.assertTrue(desktop_apps.lock_app(
            "org.gnome.Nautilus",
            launcher_path=self.launcher,
            user_dir=self.user_dir,
            system_dirs=(self.sys_dir,),
            manifest_path=self.manifest,
            backup_dir=self.backup_dir,
        )[0])
        wrapped = (self.user_dir / "org.gnome.Nautilus.desktop").read_text(encoding="utf-8")
        self.assertIn("DBusActivatable=false", wrapped)
        self.assertNotIn("DBusActivatable = true", wrapped)
        self.assertEqual(wrapped.count("pinlock-launch"), 2)  # main + Desktop Action

        # Special chars in launcher_path & '%' in app_id parse cleanly via GLib
        self.assertTrue(desktop_apps.lock_app(
            "my%uapp",
            launcher_path=self.launcher,
            user_dir=self.user_dir,
            system_dirs=(self.sys_dir,),
            manifest_path=self.manifest,
            backup_dir=self.backup_dir,
        )[0])
        import gi
        gi.require_version("GioUnix", "2.0")
        from gi.repository import GioUnix
        info = GioUnix.DesktopAppInfo.new_from_filename(str(self.user_dir / "my%uapp.desktop"))
        self.assertIsNotNone(info)
        cmd = info.get_commandline()
        self.assertIn("my%%uapp", cmd)

        # Lock symlink user override, then unlock_all and verify symlink restored!
        self.assertTrue(desktop_apps.lock_app(
            "gta-sa",
            launcher_path=self.launcher,
            user_dir=self.user_dir,
            system_dirs=(self.sys_dir,),
            manifest_path=self.manifest,
            backup_dir=self.backup_dir,
        )[0])
        self.assertFalse((self.user_dir / "gta-sa.desktop").is_symlink())

        removed = desktop_apps.unlock_all(
            user_dir=self.user_dir,
            manifest_path=self.manifest,
            backup_dir=self.backup_dir,
        )
        self.assertEqual(removed, 3)
        self.assertTrue((self.user_dir / "gta-sa.desktop").is_symlink())
        self.assertIn("Exec=echo pinlock-launch %u", (self.user_dir / "my%uapp.desktop").read_text(encoding="utf-8"))
        self.assertFalse((self.user_dir / "org.gnome.Nautilus.desktop").exists())
        self.assertEqual(desktop_apps.resolve_app_info("org.gnome.Nautilus", user_dir=self.user_dir, system_dirs=(self.sys_dir,))[0], "Files")


class TestLauncherCLI(unittest.TestCase):
    def test_pinlock_launch_cli_paths(self) -> None:
        launcher = str(ROOT / "bin" / "pinlock-launch")
        bad1 = subprocess.run([launcher, "firefox"], capture_output=True, text=True)
        self.assertEqual(bad1.returncode, 2)
        bad2 = subprocess.run([launcher, "firefox", "--"], capture_output=True, text=True)
        self.assertEqual(bad2.returncode, 2)

        # Denied run_prompt -> never executes target binary
        out_file = Path(tempfile.gettempdir()) / f"pinlock_test_{os.getpid()}.txt"
        out_file.unlink(missing_ok=True)
        try:
            deny_code = (
                "import sys; sys.path.insert(0, %r); "
                "import pinlock.lock_prompt as lp; lp.run_prompt = lambda _a: 1; "
                "import runpy; sys.argv = ['pinlock-launch', 'test', '--', 'touch', %r]; "
                "runpy.run_path(%r, run_name='__main__')"
            ) % (str(ROOT), str(out_file), launcher)
            r_deny = subprocess.run([sys.executable, "-c", deny_code], capture_output=True)
            self.assertEqual(r_deny.returncode, 1)
            self.assertFalse(out_file.exists())

            allow_code = (
                "import sys; sys.path.insert(0, %r); "
                "import pinlock.lock_prompt as lp; lp.run_prompt = lambda _a: 0; "
                "import runpy; sys.argv = ['pinlock-launch', 'test', '--', 'echo', 'unlocked-ok']; "
                "runpy.run_path(%r, run_name='__main__')"
            ) % (str(ROOT), launcher)
            r_allow = subprocess.run([sys.executable, "-c", allow_code], capture_output=True, text=True)
            self.assertEqual(r_allow.returncode, 0)
            self.assertEqual(r_allow.stdout.strip(), "unlocked-ok")
        finally:
            out_file.unlink(missing_ok=True)


class TestThemeAndUI(unittest.TestCase):
    def test_css_and_gtk4_widgets(self) -> None:
        import gi
        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gdk, Gtk
        from pinlock import manager_app, theme, ui_pin

        errors: list[str] = []
        provider = Gtk.CssProvider()
        provider.connect("parsing-error", lambda _p, _s, err: errors.append(str(err)))
        provider.load_from_string(theme.GLASS_CSS)
        self.assertEqual(errors, [])

        Adw.init()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            auth_f = root / "auth.json"
            lock_f = root / "lockout.json"
            log_f = root / "pinlock.log"
            with (
                mock.patch.object(config, "CONFIG_DIR", root),
                mock.patch.object(config, "AUTH_FILE", auth_f),
                mock.patch.object(config, "LOCKOUT_FILE", lock_f),
                mock.patch.object(config, "LOG_FILE", log_f),
            ):
                auth.set_pin("1234", auth_file=auth_f, lockout_file=lock_f)
                unlocked = []
                pad = ui_pin.PinPadView(
                    title="Test",
                    subtitle="Sub",
                    on_unlocked=lambda: unlocked.append(True),
                    on_cancel=lambda: None,
                )
                # Verify modifier keys do not type digits
                self.assertFalse(pad._on_key_pressed(None, Gdk.KEY_1, 0, Gdk.ModifierType.CONTROL_MASK))
                pad._push_digit("1")
                pad._push_digit("2")
                pad._backspace()
                self.assertEqual(pad._digits, "1")
                pad._on_destroy(pad)

                # Test RhythmPadView key-repeat guard & live mode switcher
                rhythm_f = root / "rhythm.json"
                cfg_f = root / "config.json"
                with (
                    mock.patch.object(config, "RHYTHM_FILE", rhythm_f),
                    mock.patch.object(config, "CONFIG_FILE", cfg_f),
                ):
                    ok_e, _, _ = rhythm.enroll_rhythm(
                        [0.0, 0.18, 0.36, 0.88, 1.06],
                        [1.0, 1.19, 1.37, 1.91, 2.09],
                        rhythm_file=rhythm_f,
                        lockout_file=lock_f,
                        config_file=cfg_f,
                    )
                    self.assertTrue(ok_e)

                    from pinlock import lock_prompt, ui_rhythm
                    r_pad = ui_rhythm.RhythmPadView(
                        title="RTest",
                        subtitle="RSub",
                        on_unlocked=lambda: None,
                        on_cancel=lambda: None,
                        on_switch_to_pin=lambda: None,
                    )
                    # Unmapped widget ignores keys cleanly; once mapped, repeat is suppressed until release
                    self.assertFalse(r_pad._on_key_pressed(None, Gdk.KEY_space, 0, Gdk.ModifierType(0)))
                    with mock.patch.object(r_pad, "get_mapped", return_value=True):
                        self.assertFalse(r_pad._on_key_pressed(None, Gdk.KEY_space, 0, Gdk.ModifierType.CONTROL_MASK))
                        self.assertTrue(r_pad._on_key_pressed(None, Gdk.KEY_space, 0, Gdk.ModifierType(0)))
                        self.assertTrue(r_pad._on_key_pressed(None, Gdk.KEY_space, 0, Gdk.ModifierType(0)))
                        self.assertEqual(len(r_pad._timestamps), 1)
                        r_pad._on_key_released(None, Gdk.KEY_space, 0, Gdk.ModifierType(0))
                        self.assertTrue(r_pad._on_key_pressed(None, Gdk.KEY_space, 0, Gdk.ModifierType(0)))
                        self.assertEqual(len(r_pad._timestamps), 2)
                    r_pad._on_destroy(r_pad)

                    # Test full Adw lifecycle including RhythmSetupDialog & mode switch
                    class SmokeApp(Adw.Application):
                        def __init__(self) -> None:
                            super().__init__(application_id=None)

                        def do_startup(self) -> None:
                            Adw.Application.do_startup(self)
                            theme.apply_glass_theme()

                        def do_activate(self) -> None:
                            win = manager_app.PinLockManagerWindow(self)
                            box = Gtk.Box()
                            cleanup = lock_prompt.mount_unlock_pad(
                                win,
                                box,
                                title="T",
                                pin_subtitle="P",
                                rhythm_subtitle="R",
                                icon_ref="pinlock",
                                app_id_for_log="test",
                                cancel_label="Quit",
                                on_unlocked=lambda: None,
                                on_cancel=lambda: None,
                            )
                            cleanup()
                            win._build_dashboard()
                            win._open_change_pin_dialog()
                            win._open_rhythm_setup_dialog()
                            win._open_settings_dialog()
                            win.close()
                            self.quit()

                    app = SmokeApp()
                    self.assertEqual(app.run([]), 0)

        logger = logging.getLogger("pinlock")
        for h in list(logger.handlers):
            h.close()
        logger.handlers.clear()


class TestRhythm(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.rhythm_file = self.root / "rhythm.json"
        self.lock_file = self.root / "lockout.json"
        self.cfg_file = self.root / "config.json"
        self.log_file = self.root / "pinlock.log"
        self.cfg = {**config.DEFAULTS, "max_failures": 2, "lockout_seconds": 10}
        self._p1 = mock.patch.object(config, "CONFIG_DIR", self.root)
        self._p2 = mock.patch.object(config, "LOG_FILE", self.log_file)
        self._p1.start()
        self._p2.start()

    def tearDown(self) -> None:
        logger = logging.getLogger("pinlock")
        for h in list(logger.handlers):
            h.close()
        logger.handlers.clear()
        self._p2.stop()
        self._p1.stop()
        self.tmp.cleanup()

    def test_key_normalization_entropy_and_two_take_enrollment(self) -> None:
        self.assertIsNone(rhythm.normalize_key_name("Return"))
        self.assertIsNone(rhythm.normalize_key_name("Escape"))
        self.assertIsNone(rhythm.normalize_key_name("BackSpace"))
        self.assertEqual(rhythm.normalize_key_name("KP_Space"), "space")
        self.assertEqual(rhythm.normalize_key_name("J"), "j")

        # Monotonous equal-interval beat is rejected
        flat_t = [0.0, 0.25, 0.50, 0.75, 1.00]
        ok_flat, _, msg_flat = rhythm.enroll_rhythm(
            flat_t, flat_t, rhythm_file=self.rhythm_file, lockout_file=self.lock_file, config_file=self.cfg_file
        )
        self.assertFalse(ok_flat)
        self.assertIn("contrast", msg_flat.lower())

        # Mismatched takes are rejected
        t1 = [0.0, 0.18, 0.36, 0.88, 1.06]
        t_bad = [0.0, 0.50, 0.68, 0.86, 1.35]
        ok_mis, _, _ = rhythm.enroll_rhythm(
            t1, t_bad, rhythm_file=self.rhythm_file, lockout_file=self.lock_file, config_file=self.cfg_file
        )
        self.assertFalse(ok_mis)

        # Clean matching takes succeed, save 0600, activate mode, and hide ratios in public info
        t2 = [1.0, 1.19, 1.38, 1.92, 2.11]
        ok, sim, _ = rhythm.enroll_rhythm(
            t1, t2, rhythm_file=self.rhythm_file, lockout_file=self.lock_file, config_file=self.cfg_file
        )
        self.assertTrue(ok)
        self.assertGreater(sim, 85.0)
        self.assertEqual(stat.S_IMODE(self.rhythm_file.stat().st_mode), 0o600)
        self.assertEqual(config.load(self.cfg_file)["auth_mode"], "rhythm")
        info = rhythm.get_rhythm_info(self.rhythm_file)
        self.assertEqual(info["taps"], 5)
        self.assertEqual(info["trigger_key"], "space")
        self.assertNotIn("ratios", info)

    def test_speed_invariance_key_check_and_lockout(self) -> None:
        t1 = [0.0, 0.18, 0.36, 0.88, 1.06]
        t2 = [0.0, 0.18, 0.37, 0.90, 1.08]
        ok, _, _ = rhythm.enroll_rhythm(
            t1, t2, trigger_key="j", rhythm_file=self.rhythm_file, lockout_file=self.lock_file, config_file=self.cfg_file
        )
        self.assertTrue(ok)

        # 0.8x faster + uppercase J (CapsLock) still unlocks
        fast = [t * 0.80 for t in t1]
        self.assertTrue(
            rhythm.verify_rhythm(
                fast, key_name="J", cfg=self.cfg, rhythm_file=self.rhythm_file, lockout_file=self.lock_file
            ).ok
        )

        # 1.4x slower still unlocks
        slow = [t * 1.40 for t in t1]
        self.assertTrue(
            rhythm.verify_rhythm(
                slow, key_name="j", cfg=self.cfg, rhythm_file=self.rhythm_file, lockout_file=self.lock_file
            ).ok
        )

        # Wrong key fails even with exact timing
        self.assertFalse(
            rhythm.verify_rhythm(
                t1, key_name="space", cfg=self.cfg, rhythm_file=self.rhythm_file, lockout_file=self.lock_file
            ).ok
        )

        # Second bad attempt triggers shared brute-force lockout
        res2 = rhythm.verify_rhythm(
            [0.0, 0.2, 0.4, 0.6], key_name="j", cfg=self.cfg, rhythm_file=self.rhythm_file, lockout_file=self.lock_file
        )
        self.assertFalse(res2.ok)
        self.assertTrue(res2.locked_out)

    def test_rhythm_verify_cli_status_and_stdin(self) -> None:
        verifier = str(ROOT / "bin" / "pinlock-rhythm-verify")
        t1 = [0.0, 0.18, 0.36, 0.88, 1.06]
        t2 = [0.0, 0.19, 0.37, 0.90, 1.09]
        ok, _, _ = rhythm.enroll_rhythm(
            t1, t2, rhythm_file=self.rhythm_file, lockout_file=self.lock_file, config_file=self.cfg_file
        )
        self.assertTrue(ok)

        # Isolate CLI subprocess via XDG_CONFIG_HOME pointing to self.root parent?
        # Wait: config.py reads XDG_CONFIG_HOME / "pinlock"
        pinlock_sub = self.root / "pinlock"
        pinlock_sub.mkdir()
        (pinlock_sub / "rhythm.json").write_text(self.rhythm_file.read_text(encoding="utf-8"), encoding="utf-8")
        (pinlock_sub / "config.json").write_text(self.cfg_file.read_text(encoding="utf-8"), encoding="utf-8")
        env = {**os.environ, "XDG_CONFIG_HOME": str(self.root)}

        st = subprocess.run([verifier, "--status"], capture_output=True, text=True, env=env)
        self.assertEqual(st.returncode, 0)
        st_data = json.loads(st.stdout)
        self.assertTrue(st_data["active"])
        self.assertEqual(st_data["trigger_key"], "space")

        good = subprocess.run(
            [verifier],
            input=json.dumps({"timestamps": t1, "key_name": "space", "app_name": "gnome-lockscreen"}),
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(good.returncode, 0)
        self.assertTrue(json.loads(good.stdout)["ok"])

        bad = subprocess.run(
            [verifier],
            input=json.dumps({"timestamps": [0.0, 0.25, 0.50, 0.75], "key_name": "space"}),
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(bad.returncode, 1)
        self.assertFalse(json.loads(bad.stdout)["ok"])

    def test_gnome_extension_uses_safe_deactivate_and_signal_cleanup(self) -> None:
        ext_js = (ROOT / "gnome-extension" / "rhythm-lockscreen@shakeel" / "extension.js").read_text(
            encoding="utf-8"
        )
        code_lines = "\n".join(
            line for line in ext_js.splitlines() if not line.lstrip().startswith("//")
        )
        self.assertIn("deactivate(false)", code_lines)
        self.assertNotIn("deactivate(true)", code_lines)
        self.assertIn("connectObject('key-release'", code_lines)
        self.assertIn("Gio.Cancellable", code_lines)
        self.assertIn("Main.screenShield.locked || Main.screenShield.active", code_lines)
        self.assertIn("'locked-changed'", code_lines)
        self.assertIn("!dialog._clock", code_lines)


if __name__ == "__main__":
    unittest.main(verbosity=2)
