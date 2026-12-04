import csv
import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import restackor_result as rr


def _fake_result(**kw):
    base = dict(
        v_mps=0.4, F_shaft_N=860.0, F_damper=860.0, dp_total=0.55e6,
        F_stack_N=840.0, h_port=0.12e-3, A_flow_m2=30e-6,
        Q_total_m3s=500e-6, Q_m3s=480e-6, p_up=0.55e6, p_back=0.0,
        p_compression_Pa=0.55e6, p_rebound_Pa=0.0, warnings=[],
    )
    base.update(kw)
    return SimpleNamespace(**base)


class RestackorResultTests(unittest.TestCase):
    def test_maps_compression_fields_and_coefficient(self):
        res = _fake_result()
        row = rr.from_flow_result(
            res, case_id="abs1_comp_closed", direction="compression",
            shaft_speed=0.4, converged=True, iterations=11,
            model_version="flow-fsi-v1.5", mesh_level="24x12")
        self.assertAlmostEqual(row.damping_coefficient, 860.0 / 0.4)
        self.assertAlmostEqual(row.stack_force, 840.0)
        self.assertAlmostEqual(row.area_current, 30e-6)
        self.assertIsNone(row.area_closed)
        self.assertIsNone(row.area_wide_open)
        self.assertAlmostEqual(row.pressure_compression, 0.55e6)
        self.assertEqual(row.liquid_fraction, 1.0)
        self.assertEqual(rr.validate_row(row), [])

    def test_rebound_pressure_mapping(self):
        res = _fake_result(p_compression_Pa=0.0, p_rebound_Pa=0.4e6,
                           F_shaft_N=1200.0, F_damper=1200.0)
        row = rr.from_flow_result(
            res, case_id="abs1_reb_open", direction="rebound",
            shaft_speed=0.3, converged=True)
        self.assertAlmostEqual(row.pressure_rebound, 0.4e6)
        self.assertAlmostEqual(row.pressure_compression, 0.0)
        self.assertAlmostEqual(row.damping_coefficient, 4000.0)

    def test_csv_header_round_trip(self):
        rows = [
            rr.from_flow_result(_fake_result(), case_id="a", direction="compression",
                                shaft_speed=0.2, converged=True, iterations=3),
            rr.from_flow_result(_fake_result(F_shaft_N=0.0), case_id="b",
                                direction="rebound", shaft_speed=0.0,
                                converged=False, iterations=0),
        ]
        text = rr.rows_to_csv(rows)
        reader = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(reader), 2)
        self.assertEqual(tuple(reader[0].keys()), rr.STANDARD_COLUMNS)
        self.assertEqual(reader[0]["case_id"], "a")
        self.assertEqual(reader[0]["converged"], "true")
        self.assertEqual(reader[1]["converged"], "false")
        self.assertEqual(reader[1]["shaft_speed"], "0")
        self.assertEqual(reader[1]["damping_coefficient"], "0")
        self.assertEqual(reader[0]["area_closed"], "")

    def test_invalid_direction_and_row_validation(self):
        with self.assertRaises(ValueError):
            rr.from_flow_result(_fake_result(), case_id="x", direction="side",
                                shaft_speed=0.1)
        bad = rr.ResultPoint(
            case_id="", stroke_direction="side", shaft_speed=0.0,
            pressure_drop=0.0, damping_force=0.0, damping_coefficient=0.0,
            stack_force=0.0, port_edge_lift=0.0, area_closed=None,
            area_current=0.0, area_wide_open=None, volume_flow=0.0,
            pressure_compression=0.0, pressure_rebound=0.0,
            pressure_reservoir=0.0, liquid_fraction=1.0, converged=True,
            iterations=0)
        self.assertGreaterEqual(len(rr.validate_row(bad)), 2)

    def test_write_and_parse(self):
        row = rr.from_flow_result(_fake_result(), case_id="write",
                                  direction="compression", shaft_speed=0.3)
        with tempfile.TemporaryDirectory() as tmp:
            path = rr.write_csv([row], Path(tmp) / "result.csv")
            parsed = rr.parse_csv(path)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["case_id"], "write")
        self.assertAlmostEqual(float(parsed[0]["damping_force"]), 860.0)

    def test_calibration_id_and_provenance_columns(self):
        row = rr.from_flow_result(
            _fake_result(), case_id="cal", direction="compression",
            shaft_speed=0.2, calibration_id="fb5f1fc1652f4fdf",
            input_hash="abc123", mesh_level="12x8")
        self.assertEqual(row.calibration_id, "fb5f1fc1652f4fdf")
        parsed = list(csv.DictReader(io.StringIO(rr.rows_to_csv([row]))))[0]
        self.assertEqual(parsed["calibration_id"], "fb5f1fc1652f4fdf")
        self.assertEqual(parsed["input_hash"], "abc123")
        self.assertEqual(parsed["mesh_level"], "12x8")

    def test_area_closed_and_wide_open_from_branches(self):
        res = _fake_result(A_fixed_m2=4.0e-6, A_needle_m2=3.0e-6,
                           A_clicker_m2=2.0e-6)
        row = rr.from_flow_result(res, case_id="branches",
                                  direction="compression", shaft_speed=0.3)
        self.assertAlmostEqual(row.area_closed, 4.0e-6)
        self.assertAlmostEqual(row.area_wide_open, 9.0e-6)
        parsed = list(csv.DictReader(io.StringIO(rr.rows_to_csv([row]))))[0]
        self.assertEqual(parsed["area_closed"], "4e-06")
        self.assertEqual(parsed["area_wide_open"], "9e-06")




if __name__ == "__main__":
    unittest.main()
