# -*- coding: utf-8 -*-
"""计算模型目录/接口契约测试：核心 ID、预置组合、API 与参数校验一致."""
from __future__ import annotations

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import model_registry as mr  # noqa: E402
from backend import service  # noqa: E402
from backend.schemas import IterateParams  # noqa: E402
import physics_models as pm  # noqa: E402


class ModelApiTest(unittest.TestCase):
    def test_models_endpoint(self):
        from backend.app import models as models_endpoint
        data = models_endpoint()
        self.assertIn("categories", data)
        self.assertIn("recommended", data)
        self.assertEqual(data["backend_version"], service.BACKEND_VERSION)
        self.assertEqual(data["presets"]["kernel"], "layered2d")


class ModelRegistryTest(unittest.TestCase):
    def test_catalog_categories_and_recommended_are_valid(self):
        data = mr.catalog()
        self.assertEqual([c["id"] for c in data["categories"]],
                         ["load", "flow", "force", "kernel"])
        ids = {m["id"] for c in data["categories"] for m in c["models"]}
        for preset in data["recommended"]:
            for cat in mr.CATEGORY_ORDER:
                self.assertIn(preset[cat], mr.valid_ids(cat))
                self.assertIn(preset[cat], ids)
            mr.validate_physics(preset["load"], preset["flow"],
                                preset["force"], preset["kernel"])

    def test_core_and_registry_ids_agree(self):
        self.assertEqual(tuple(pm.LOAD_MODELS), mr.valid_ids("load"))
        self.assertEqual(tuple(pm.FLOW_MODELS), mr.valid_ids("flow"))
        self.assertEqual(tuple(pm.FORCE_MODELS), mr.valid_ids("force"))
        self.assertEqual(mr.DEFAULTS["kernel"], "layered2d")
        self.assertEqual(mr.DEFAULTS["force"], "pressure_drop_sum")
        self.assertNotIn("pressure_plus_channel", mr.valid_ids("force"))
        self.assertNotIn("pressure_plus_viscous", mr.valid_ids("force"))
        with self.assertRaises(KeyError):
            mr.get_model("pressure_plus_channel")

    def test_invalid_model_rejected(self):
        with self.assertRaises(KeyError):
            mr.get_model("not_a_model")
        with self.assertRaises(ValueError):
            mr.validate_physics("ports", "paper_perimeter", "dp_effective",
                                kernel="not_a_kernel")

    def test_paper_warnings(self):
        warn = mr.validate_physics("paper_annulus", "curtain", "dp_effective")
        self.assertTrue(any("paper_perimeter" in w for w in warn))
        self.assertFalse(mr.validate_physics("legacy_full_land", "min_normal",
                                             "dp_effective"))

    def test_service_catalog_and_request_fields(self):
        data = service.models()
        self.assertEqual(data["backend_version"], service.BACKEND_VERSION)
        self.assertIn("iterate.kernel", data["request_fields"]["kernel"])
        self.assertTrue(data["recommended"])
        self.assertEqual(data["presets"]["kernel"], "layered2d")

    def test_kernel_is_a_pydantic_field(self):
        par = IterateParams()
        self.assertEqual(par.kernel, "layered2d")
        self.assertEqual(IterateParams(kernel="axisymmetric").kernel,
                         "axisymmetric")
        with self.assertRaises(Exception):
            IterateParams(kernel="nope")


if __name__ == "__main__":
    unittest.main()
