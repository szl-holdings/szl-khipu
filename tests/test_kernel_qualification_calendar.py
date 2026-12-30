# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Observation times must be real UTC calendar instants."""
import unittest

from kernel_qualification import contracts, graph, qualify, support_matrix

VALID = (
    "2000-02-29T00:00:00Z",
    "2020-02-29T12:00:00Z",
    "2024-02-29T12:00:00Z",
    "2099-12-31T23:59:59Z",
)
INVALID = (
    "2023-02-29T12:00:00Z",
    "2026-04-31T12:00:00Z",
    "2026-00-01T12:00:00Z",
    "2026-13-01T12:00:00Z",
    "2026-01-00T12:00:00Z",
    "2026-01-32T12:00:00Z",
    "2026-01-01T24:00:00Z",
    "2026-01-01T12:60:00Z",
    "2026-01-01T12:00:60Z",
    "2026-01-01",
    "2026-01-01T12:00:00",
    "2026-01-01T12:00:00+00:00",
    "2026-01-01T12:00:00z",
    "2026-01-01T12:00:00Z\n",
    " 2026-01-01T12:00:00Z",
    "2100-01-01T00:00:00Z",
)


class ObservationCalendarTests(unittest.TestCase):
    def energy(self, stamp):
        return support_matrix.energy_state({
            "samples_joules": [1.0],
            "method": "synthetic timestamp validation fixture",
            "device": "fixture",
            "observed_at": stamp,
            "source_file_sha256": "a" * 64,
        })

    def record(self, stamp):
        # External kernel: no imports, builds, measurements or file reads.
        return qualify.qualify(contracts.by_kernel("szl-kernels"), root=".",
                               source_commit="a" * 40, observed_at=stamp)

    def test_valid_calendar_dates_remain_accepted(self):
        for stamp in VALID:
            with self.subTest(stamp=stamp):
                self.assertEqual(self.energy(stamp)["state"], "MEASURED")
                record = self.record(stamp)
                self.assertEqual(record["observed_at"], stamp)
                self.assertEqual(graph.build([record], observed_at=stamp)["observed_at"], stamp)

    def test_impossible_or_noncanonical_dates_cannot_be_measured_energy(self):
        for stamp in INVALID:
            with self.subTest(stamp=stamp):
                self.assertEqual(self.energy(stamp)["state"], "REFUSED")

    def test_impossible_or_noncanonical_dates_cannot_qualify(self):
        for stamp in INVALID:
            with self.subTest(stamp=stamp):
                with self.assertRaises(qualify.QualificationError):
                    self.record(stamp)

    def test_invalid_graph_observation_time_is_refused(self):
        for stamp in INVALID:
            with self.subTest(stamp=stamp):
                with self.assertRaises(graph.GraphError):
                    graph.build([], observed_at=stamp)

    def test_invalid_record_observation_time_is_refused_by_graph(self):
        for stamp in INVALID:
            with self.subTest(stamp=stamp):
                record = self.record(VALID[0])
                record["observed_at"] = stamp
                with self.assertRaises(graph.GraphError):
                    graph.build([record], observed_at=VALID[0])

    def test_nonstring_observation_times_are_refused(self):
        for stamp in (None, True, 0, [], {}):
            with self.subTest(stamp=stamp):
                self.assertEqual(self.energy(stamp)["state"], "REFUSED")
                with self.assertRaises(qualify.QualificationError):
                    self.record(stamp)
                with self.assertRaises(graph.GraphError):
                    graph.build([], observed_at=stamp)


if __name__ == "__main__":
    unittest.main()
