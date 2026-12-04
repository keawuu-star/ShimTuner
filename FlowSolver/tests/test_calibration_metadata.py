import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "FlowSolver", ROOT / "DeflectionSolver"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import calibration as cal


class CalibrationMetadataTests(unittest.TestCase):
    def test_calibration_id_is_stable_and_sensitive(self):
        p = dict(cal.DEFAULT_PARAMS)
        a = cal.calibration_id(p, 12, 8)
        b = cal.calibration_id(dict(p), 12, 8)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 16)
        q = dict(p)
        q["C_d_comp"] += 0.01
        self.assertNotEqual(a, cal.calibration_id(q, 12, 8))
        self.assertNotEqual(a, cal.calibration_id(p, 24, 12))

    def test_validation_payload_shape(self):
        p = dict(cal.DEFAULT_PARAMS)
        cid = cal.calibration_id(p, 12, 8)
        payload = dict(
            schema_version=cal.CALIBRATION_SCHEMA_VERSION,
            calibration_id=cid,
            model_version="flow-fsi-v1.5",
            dataset_id=cal.DATASET_ID,
            n_radial=12, n_theta=8,
            train_speeds=list(cal.TRAIN_SPEEDS),
            validation_speeds=list(cal.VALID_SPEEDS),
            params=p,
            train={"MAPE": 6.54}, validation={"MAPE": 6.40},
            all={"MAPE": 6.39},
        )
        self.assertEqual(payload["calibration_id"], cid)
        self.assertEqual(payload["train_speeds"], [0.05, 0.2, 0.4])
        self.assertEqual(payload["validation_speeds"], [0.1, 0.3])


if __name__ == "__main__":
    unittest.main()
