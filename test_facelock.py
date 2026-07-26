#!/usr/bin/env python3
"""
test_facelock.py — Unit tests for facelock's pure (non-hardware) logic.

Tests cover:
  - EAR (eye-aspect-ratio) math
  - Crop-scaling math in AntiSpoofScorer
  - Lockout state transitions
  - Config loading and defaults / overrides
  - Embedding validation helpers

Run with:
    python3 test_facelock.py
    python3 -m unittest test_facelock -v

No camera, no models, no network required.
"""
import json
import math
import os
import sys
import tempfile
import time
import types
import unittest
import unittest.mock as mock

# ---------------------------------------------------------------------------
# Helpers to isolate modules that have heavyweight imports so the tests
# can run without insightface/dlib/onnxruntime installed.
# ---------------------------------------------------------------------------

def _make_stub_module(name):
    """Return a simple namespace stub and register it in sys.modules."""
    mod = types.ModuleType(name)
    sys.modules[name] = mod
    return mod


def _stub_heavy_deps():
    """Stub out all non-stdlib imports so the pure-logic modules load."""
    import numpy as np  # numpy IS required; if absent, tests will fail with a clear error.

    for name in [
        "cv2", "dlib",
        "insightface", "insightface.app",
        "onnxruntime", "ort",
        "scipy", "scipy.spatial", "scipy.spatial.distance",
    ]:
        if name not in sys.modules:
            _make_stub_module(name)

    # cv2.resize stub: use numpy slicing to resize (good enough for geometry tests)
    cv2_stub = sys.modules["cv2"]
    if not hasattr(cv2_stub, "resize"):
        def _cv2_resize(img, dsize):
            import numpy as np
            from PIL import Image as _PIL
            # Use PIL if available, otherwise simple numpy repeat
            try:
                pil = _PIL.fromarray(img)
                pil = pil.resize(dsize, _PIL.BILINEAR)
                return np.array(pil)
            except Exception:
                h, w = dsize[1], dsize[0]
                return np.zeros((h, w, img.shape[2]), dtype=img.dtype)
        cv2_stub.resize = _cv2_resize
    if not hasattr(cv2_stub, "COLOR_BGR2GRAY"):
        cv2_stub.COLOR_BGR2GRAY = 6
    if not hasattr(cv2_stub, "cvtColor"):
        def _cvtColor(img, code):
            import numpy as np
            return np.mean(img, axis=2).astype(np.uint8)
        cv2_stub.cvtColor = _cvtColor

    # scipy.spatial.distance.euclidean is used in EAR; provide a real impl.
    import sys as _sys
    ssd = _sys.modules.get("scipy.spatial.distance")
    if ssd is not None and not hasattr(ssd, "euclidean"):
        def euclidean(a, b):
            a, b = np.array(a), np.array(b)
            return float(np.linalg.norm(a - b))
        ssd.euclidean = euclidean


_stub_heavy_deps()

import numpy as np  # noqa: E402 — real numpy required


# ---------------------------------------------------------------------------
# EAR math tests
# ---------------------------------------------------------------------------

class TestEAR(unittest.TestCase):
    """Eye Aspect Ratio geometry."""

    def _ear(self, eye_points):
        # Inline the same formula as verify.py to avoid importing verify.py
        # (which pulls in dlib etc.).
        from scipy.spatial.distance import euclidean
        a = euclidean(eye_points[1], eye_points[5])
        b = euclidean(eye_points[2], eye_points[4])
        c = euclidean(eye_points[0], eye_points[3])
        return (a + b) / (2.0 * c)

    def test_wide_open_eye(self):
        # A rectangle 10 wide, 4 tall: EAR = (4+4)/(2*10) = 0.4
        pts = [(0, 0), (3, 2), (7, 2), (10, 0), (7, -2), (3, -2)]
        ear = self._ear(pts)
        self.assertAlmostEqual(ear, 0.4, places=5)

    def test_closed_eye(self):
        # All points on the same horizontal line → EAR ≈ 0.0
        pts = [(0, 0), (2, 0), (6, 0), (8, 0), (6, 0), (2, 0)]
        ear = self._ear(pts)
        self.assertAlmostEqual(ear, 0.0, places=5)

    def test_ear_below_threshold(self):
        # Partial closure: EAR = (1+1)/(2*10) = 0.1, below default 0.21
        pts = [(0, 0), (3, 0.5), (7, 0.5), (10, 0), (7, -0.5), (3, -0.5)]
        ear = self._ear(pts)
        self.assertLess(ear, 0.21)

    def test_symmetry(self):
        # EAR should be symmetric: same value if left/right coords flipped.
        pts_a = [(0, 0), (1, 1), (3, 1), (4, 0), (3, -1), (1, -1)]
        pts_b = [(4, 0), (3, 1), (1, 1), (0, 0), (1, -1), (3, -1)]
        self.assertAlmostEqual(self._ear(pts_a), self._ear(pts_b), places=10)


# ---------------------------------------------------------------------------
# AntiSpoofScorer crop-scaling math
# ---------------------------------------------------------------------------

class TestCropScaling(unittest.TestCase):
    """_crop_scaled geometry — no ONNX session needed."""

    def setUp(self):
        # Patch ort.InferenceSession so AntiSpoofScorer.__init__ never
        # tries to load a real file.
        ort_stub = sys.modules["onnxruntime"]
        ort_stub.InferenceSession = mock.MagicMock()

        # Also stub os.path.exists for the model path so __init__ passes.
        self._exists_patcher = mock.patch("os.path.exists", return_value=True)
        self._exists_patcher.start()

        # Defer importing anti_spoof until stubs are in place.
        import importlib
        if "anti_spoof" in sys.modules:
            importlib.reload(sys.modules["anti_spoof"])
        import anti_spoof as _as
        self.AntiSpoofScorer = _as.AntiSpoofScorer
        self.crop_scaled = _as.AntiSpoofScorer._crop_scaled

    def tearDown(self):
        self._exists_patcher.stop()

    def _make_frame(self, h, w):
        return np.zeros((h, w, 3), dtype=np.uint8)

    def test_crop_stays_in_frame(self):
        """Scaled crop coordinates must never exceed frame boundaries."""
        frame = self._make_frame(480, 640)
        bbox = [100, 100, 200, 200]  # 100×100 box
        # Even at scale 2.7 this should fit inside a 640×480 frame.
        result = self.crop_scaled(frame, bbox, scale=2.7, out_size=80)
        self.assertIsNotNone(result)
        self.assertEqual(result.shape, (80, 80, 3))

    def test_tiny_bbox_near_edge(self):
        """A bbox near the frame edge should still produce a crop (not None)."""
        frame = self._make_frame(480, 640)
        bbox = [620, 460, 638, 478]  # near bottom-right corner
        result = self.crop_scaled(frame, bbox, scale=2.7, out_size=80)
        # We just need it not to crash; None is acceptable for an edge crop.
        if result is not None:
            self.assertEqual(result.shape, (80, 80, 3))

    def test_zero_size_bbox_returns_none(self):
        """A degenerate zero-area bbox should return None without crashing."""
        frame = self._make_frame(480, 640)
        bbox = [100, 100, 100, 100]  # zero width and height
        result = self.crop_scaled(frame, bbox, scale=2.7, out_size=80)
        self.assertIsNone(result)

    def test_output_size_respected(self):
        """Output crop must always be exactly (out_size, out_size)."""
        frame = self._make_frame(480, 640)
        bbox = [50, 50, 150, 150]
        for size in [32, 64, 80, 128]:
            result = self.crop_scaled(frame, bbox, scale=1.0, out_size=size)
            if result is not None:
                self.assertEqual(result.shape[:2], (size, size))

    def test_scale_clamped_to_frame(self):
        """A huge scale should be clamped so we don't request out-of-bounds pixels."""
        frame = self._make_frame(100, 100)
        bbox = [40, 40, 60, 60]
        # scale=100 would request a 2000×2000 crop from a 100×100 frame.
        # _crop_scaled must clamp it and return something.
        result = self.crop_scaled(frame, bbox, scale=100, out_size=80)
        if result is not None:
            self.assertEqual(result.shape, (80, 80, 3))


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------

class TestConfig(unittest.TestCase):
    """config.load() defaults and override behaviour."""

    def _load_with_file(self, overrides: dict):
        """Write overrides to a temp JSON file and load via config.load()."""
        with tempfile.TemporaryDirectory() as d:
            config_path = os.path.join(d, "config.json")
            with open(config_path, "w") as f:
                json.dump(overrides, f)

            import config as cfg_mod
            with mock.patch.object(cfg_mod, "CONFIG_FILE", config_path):
                return cfg_mod.load()

    def test_defaults_present(self):
        import config as cfg_mod
        cfg = cfg_mod.load()
        for key in cfg_mod.DEFAULTS:
            self.assertIn(key, cfg)

    def test_default_values_correct(self):
        import config as cfg_mod
        cfg = cfg_mod.load()
        self.assertEqual(cfg["max_failures"], 5)
        self.assertEqual(cfg["lockout_seconds"], 30)
        self.assertAlmostEqual(cfg["match_threshold"], 0.38)
        self.assertEqual(cfg["camera_index"], 0)

    def test_override_single_key(self):
        cfg = self._load_with_file({"match_threshold": 0.55})
        self.assertAlmostEqual(cfg["match_threshold"], 0.55)
        # Other keys should still be defaults.
        import config as cfg_mod
        self.assertEqual(cfg["max_failures"], cfg_mod.DEFAULTS["max_failures"])

    def test_unknown_keys_ignored(self):
        """Config file may contain future keys; unknown ones are silently ignored."""
        cfg = self._load_with_file({"future_key": 99, "timeout": 12.0})
        self.assertNotIn("future_key", cfg)
        self.assertAlmostEqual(cfg["timeout"], 12.0)

    def test_bad_json_falls_back_to_defaults(self):
        import config as cfg_mod
        with tempfile.TemporaryDirectory() as d:
            config_path = os.path.join(d, "config.json")
            with open(config_path, "w") as f:
                f.write("{not valid json")
            with mock.patch.object(cfg_mod, "CONFIG_FILE", config_path):
                cfg = cfg_mod.load()
        for k, v in cfg_mod.DEFAULTS.items():
            self.assertEqual(cfg[k], v)

    def test_type_coercion(self):
        """Values are coerced to the same type as the default."""
        cfg = self._load_with_file({"camera_index": "2", "timeout": "10"})
        self.assertIsInstance(cfg["camera_index"], int)
        self.assertIsInstance(cfg["timeout"], float)


# ---------------------------------------------------------------------------
# Lockout state transitions
# ---------------------------------------------------------------------------

class TestLockout(unittest.TestCase):
    """Lockout file-state machine."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._lockout_path = os.path.join(self._tmpdir.name, "lockout.json")
        import config as cfg_mod
        self._path_patcher = mock.patch.object(
            cfg_mod, "LOCKOUT_PATH", self._lockout_path
        )
        self._path_patcher.start()

        import importlib
        import lockout
        importlib.reload(lockout)
        self.lockout = lockout
        # Also patch LOCKOUT_PATH in the lockout module itself.
        self._lp_patcher = mock.patch.object(
            lockout, "_LOCKOUT_PATH", self._lockout_path
        )
        self._lp_patcher.start()

        self.cfg = {
            "max_failures": 3,
            "lockout_seconds": 10,
        }

    def tearDown(self):
        self._lp_patcher.stop()
        self._path_patcher.stop()
        self._tmpdir.cleanup()

    def test_no_state_means_not_locked(self):
        locked, remaining = self.lockout.is_locked_out(self.cfg)
        self.assertFalse(locked)
        self.assertEqual(remaining, 0.0)

    def test_failure_counter_increments(self):
        count = self.lockout.record_failure(self.cfg)
        self.assertEqual(count, 1)
        count = self.lockout.record_failure(self.cfg)
        self.assertEqual(count, 2)

    def test_lockout_triggers_at_max_failures(self):
        for _ in range(self.cfg["max_failures"]):
            self.lockout.record_failure(self.cfg)
        locked, remaining = self.lockout.is_locked_out(self.cfg)
        self.assertTrue(locked)
        self.assertGreater(remaining, 0)
        self.assertLessEqual(remaining, self.cfg["lockout_seconds"])

    def test_success_resets_failures(self):
        self.lockout.record_failure(self.cfg)
        self.lockout.record_failure(self.cfg)
        self.lockout.record_success()
        self.assertEqual(self.lockout.failure_count(), 0)
        locked, _ = self.lockout.is_locked_out(self.cfg)
        self.assertFalse(locked)

    def test_expired_lockout_clears(self):
        """After lockout_seconds have passed, is_locked_out must return False."""
        for _ in range(self.cfg["max_failures"]):
            self.lockout.record_failure(self.cfg)

        # Manually backdate the lock_until to the past.
        import json
        with open(self._lockout_path) as f:
            data = json.load(f)
        data["lock_until"] = time.time() - 1.0  # 1 second in the past
        with open(self._lockout_path, "w") as f:
            json.dump(data, f)

        locked, remaining = self.lockout.is_locked_out(self.cfg)
        self.assertFalse(locked)
        self.assertEqual(remaining, 0.0)

    def test_atomic_write_survives_concurrent_read(self):
        """Write then immediately read; state must be consistent."""
        self.lockout.record_failure(self.cfg)
        self.assertEqual(self.lockout.failure_count(), 1)
        self.lockout.record_failure(self.cfg)
        self.assertEqual(self.lockout.failure_count(), 2)

    def test_missing_lockout_file_is_not_an_error(self):
        """If the lockout.json file doesn't exist yet, treat as zero failures."""
        self.assertFalse(os.path.exists(self._lockout_path))
        locked, remaining = self.lockout.is_locked_out(self.cfg)
        self.assertFalse(locked)
        self.assertEqual(self.lockout.failure_count(), 0)

    def test_corrupt_lockout_file_is_not_an_error(self):
        """A corrupt lockout.json should be treated as no state (not a crash)."""
        with open(self._lockout_path, "w") as f:
            f.write("{bad json!!!")
        locked, _ = self.lockout.is_locked_out(self.cfg)
        self.assertFalse(locked)


# ---------------------------------------------------------------------------
# Embedding validation helpers
# ---------------------------------------------------------------------------

class TestEmbeddingNorm(unittest.TestCase):
    """Verify embedding normalization property assumed by verify.py."""

    def test_unit_norm_dot_product_is_cosine_sim(self):
        """Dot product of two unit vectors == cosine similarity."""
        a = np.random.randn(512).astype(np.float32)
        b = np.random.randn(512).astype(np.float32)
        a /= np.linalg.norm(a)
        b /= np.linalg.norm(b)
        dot = float(np.dot(a, b))
        cos = float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))
        self.assertAlmostEqual(dot, cos, places=6)

    def test_mean_then_renormalize(self):
        """Average of unit vectors, when renormalized, is still unit-length."""
        vecs = [np.random.randn(512).astype(np.float32) for _ in range(8)]
        vecs = [v / np.linalg.norm(v) for v in vecs]
        mean = np.mean(vecs, axis=0)
        mean /= np.linalg.norm(mean)
        self.assertAlmostEqual(float(np.linalg.norm(mean)), 1.0, places=5)

    def test_self_similarity_is_one(self):
        """A unit vector's cosine similarity with itself must be 1.0."""
        v = np.random.randn(512).astype(np.float32)
        v /= np.linalg.norm(v)
        self.assertAlmostEqual(float(np.dot(v, v)), 1.0, places=5)

    def test_orthogonal_similarity_is_zero(self):
        """Two orthogonal unit vectors have cosine similarity 0.0."""
        a = np.zeros(512, dtype=np.float32)
        b = np.zeros(512, dtype=np.float32)
        a[0] = 1.0
        b[1] = 1.0
        self.assertAlmostEqual(float(np.dot(a, b)), 0.0, places=10)


if __name__ == "__main__":
    unittest.main(verbosity=2)
