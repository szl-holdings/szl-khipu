# SPDX-License-Identifier: Apache-2.0
"""An advisory label requires an actual, finite prediction."""

import io
import unittest
from unittest.mock import patch

import numpy as np

from szl_khipu import http_app
from szl_khipu.train import receipt_agent as agent


class AdvisoryEvidenceTests(unittest.TestCase):
    @staticmethod
    def vector():
        x = np.ones(agent.FEATURE_DIM)
        x[[1, 8]] = 0
        return x

    def test_absence_is_neither_agreement_nor_disagreement(self):
        with patch.object(agent, "predict", side_effect=AssertionError("no model")):
            for field, expected in ((None, "ALLOW"), (7, "WARN"), (2, "ESCALATE"), (9, "BLOCKED")):
                x = self.vector()
                if field is not None:
                    x[field] = 0
                result = agent.decide(x)
                self.assertEqual(result["decision"], expected)
                self.assertEqual(result["kernel"], expected)
                self.assertIsNone(result["surrogate"])
                self.assertIsNone(result["agree"])
                self.assertIn("weights", result["reason"])

    def test_single_case_must_be_a_real_unmasked_vector(self):
        x = self.vector()
        for bad in (x.reshape(2, 12), x[None, :], x[:, None], x.astype(str),
                    x.astype(object), x.astype(bool), np.ma.array(x, mask=x == 0)):
            with self.subTest(shape=bad.shape, dtype=bad.dtype):
                with patch.object(agent, "predict", side_effect=AssertionError("invalid input")):
                    self.assertEqual(agent.rule_check(bad), agent.BLOCKED)
                    result = agent.decide(bad, agent.init_weights(1))
                self.assertEqual(result["decision"], "BLOCKED")
                self.assertIsNone(result["agree"])
                self.assertIsNone(result["surrogate"])

    def test_valid_batches_and_single_cases_correspond(self):
        w = agent.init_weights(3)
        x = self.vector()
        for dtype in (np.int32, np.uint8, np.float32, np.float64):
            self.assertEqual(agent.rule_check(x.astype(dtype)), agent.ALLOW)
        self.assertEqual(agent.rule_check(x.tolist()), agent.ALLOW)
        batch = np.stack((x, x, x))
        batch[1, 9] = batch[2, 7] = 0
        np.testing.assert_array_equal(agent.predict(w, batch),
                                      [agent.predict(w, row) for row in batch])
        for row in batch:
            result = agent.decide(row, w)
            self.assertEqual(result["surrogate"], agent.LABELS[agent.predict(w, row)])
            self.assertEqual(result["agree"], result["kernel"] == result["surrogate"])

    def test_invalid_advice_never_becomes_an_argmax_label(self):
        for fault in ("nan", "overflow", "missing", "shape", "complex"):
            with self.subTest(fault=fault):
                w = agent.init_weights(4)
                if fault == "nan":
                    w["b3"][0] = np.nan
                elif fault == "overflow":
                    w["W1"].fill(np.finfo(float).max)
                elif fault == "missing":
                    del w["b2"]
                elif fault == "shape":
                    w["b3"] = np.zeros(1)  # broadcasting would otherwise hide the defect
                else:
                    w["W1"] = w["W1"].astype(complex)
                x = self.vector()
                x[8] = 1
                with self.assertRaises(ValueError):
                    agent.predict(w, x)
                result = agent.decide(x, w)
                self.assertEqual(result["decision"], "BLOCKED")
                self.assertIsNone(result["agree"])
                self.assertIsNone(result["surrogate"])
                self.assertIn("unavailable", result["reason"])

    def test_archive_validation_precedes_float_conversion(self):
        w = agent.init_weights(1)
        for dtype in (str, complex, np.float64):
            with self.subTest(dtype=dtype):
                with io.BytesIO() as buf:
                    np.savez(buf, **{**w, "b3": w["b3"].astype(dtype)})
                    buf.seek(0)
                    if dtype == np.float64:
                        got = agent.load_npz(buf)
                        for key in w:
                            np.testing.assert_array_equal(got[key], w[key])
                    else:
                        with self.assertRaises(ValueError):
                            agent.load_npz(buf)

    def test_http_cannot_emit_success_for_an_unavailable_advisory(self):
        with patch.object(http_app, "_ra_weights", return_value=({}, {})), \
                patch.object(http_app, "CHAIN") as chain:
            with self.assertRaises(http_app.RequestRejected) as caught:
                http_app.api_infer({"kind": "receipt_agent"})
            self.assertEqual(caught.exception.status, 503)
            chain.emit.assert_not_called()
