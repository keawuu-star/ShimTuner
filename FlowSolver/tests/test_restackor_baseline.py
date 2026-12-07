import tempfile
import unittest
from pathlib import Path

from FlowSolver.restackor_baseline import (
    ReStackorUnavailable,
    license_info,
    run_case,
)
from FlowSolver.restackor_adapter import demo_sample_case


class RestackorBaselineTests(unittest.TestCase):
    def test_license_info_detects_demo(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "restackor.lic"
            path.write_text("Demo ReStackor  v.0.93.3e\nlicense nu: x", encoding="utf-8")
            info = license_info(path)
            self.assertTrue(info["present"])
            self.assertTrue(info["demo"])
            self.assertIn("Demo", info["header"])

    def test_license_info_missing(self):
        info = license_info(Path("does-not-exist.lic"))
        self.assertFalse(info["present"])
        self.assertIsNone(info["demo"])

    def test_run_case_missing_executable(self):
        with self.assertRaises(ReStackorUnavailable):
            run_case(demo_sample_case(), exe=Path("does-not-exist.exe"))


if __name__ == "__main__":
    unittest.main()
