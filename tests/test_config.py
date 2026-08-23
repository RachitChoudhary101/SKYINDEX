"""Tests for config.py — the file everyone is told to read first.

config.py already asserts its own invariants at import time, which catches the
worst mistakes the moment anything imports it. These tests cover what an assert
cannot: relationships between constants that only matter to code elsewhere, and
the two bugs that config.py has actually caused in this project.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402


class TestWeights(unittest.TestCase):
    """Weights are the index. If they are wrong, everything downstream is."""

    def test_expenditure_weights_sum_to_one(self):
        # Not decoration: weights that sum to 0.8 shift the whole index down by
        # 20% and it looks exactly like a genuine price collapse.
        total = sum(config.expenditure_weights().values())
        self.assertAlmostEqual(total, 1.0, places=9)

    def test_every_route_has_a_weight(self):
        self.assertEqual(set(config.expenditure_weights()), set(config.ROUTES))

    def test_weights_are_positive(self):
        for route, weight in config.expenditure_weights().items():
            self.assertGreater(weight, 0, f"{route} has a non-positive weight")

    def test_expenditure_weight_is_price_times_volume(self):
        # The defence of these weights is that they are expenditure shares, not
        # invented numbers. This test is what makes that claim checkable: it
        # recomputes them from the route table and requires a match.
        spend = {code: info["base_fare"] * info["monthly_pax"]
                 for code, info in config.ROUTES.items()}
        grand = sum(spend.values())
        for code, weight in config.expenditure_weights().items():
            self.assertAlmostEqual(weight, spend[code] / grand, places=9)

    def test_booking_window_weights_sum_to_one(self):
        total = sum(w["weight"] for w in config.BOOKING_WINDOWS.values())
        self.assertAlmostEqual(total, 1.0, places=9)

    def test_booking_windows_do_not_overlap_or_gap(self):
        # Overlapping windows would double-count an observation; a gap would
        # silently discard every fare booked in it. Neither shows up as an error.
        spans = sorted((w["min_days"], w["max_days"])
                       for w in config.BOOKING_WINDOWS.values())
        for (_, prev_max), (next_min, _) in zip(spans, spans[1:]):
            self.assertEqual(next_min, prev_max + 1,
                             f"gap or overlap between day {prev_max} and {next_min}")


class TestRouteTable(unittest.TestCase):

    def test_route_codes_match_their_airports(self):
        for code in config.ROUTES:
            origin, destination = code.split("-")
            self.assertIn(origin, config.AIRPORT_CITY)
            self.assertIn(destination, config.AIRPORT_CITY)

    def test_city_names_map_back_to_known_airports(self):
        # The standardizer resolves "Bombay" and "Mumbai" to BOM through this
        # table. An entry pointing at an airport that does not exist would drop
        # every row spelled that way, and the only symptom is a lower row count.
        for city, airport in config.CITY_TO_AIRPORT.items():
            self.assertIn(airport, config.AIRPORT_CITY,
                          f"{city!r} maps to unknown airport {airport!r}")

    def test_every_basket_airport_is_reachable_by_name(self):
        named = set(config.CITY_TO_AIRPORT.values())
        for code in config.ROUTES:
            for airport in code.split("-"):
                self.assertIn(airport, named,
                              f"no city name resolves to {airport}, so raw rows "
                              "spelled with the city will never match")


class TestProvenanceConfig(unittest.TestCase):

    def test_every_origin_is_fully_described(self):
        for key, meta in config.DATA_ORIGINS.items():
            for field in ("label", "is_real", "note"):
                self.assertIn(field, meta, f"{key} is missing {field}")

    def test_real_origins_matches_the_is_real_flags(self):
        expected = {k for k, v in config.DATA_ORIGINS.items() if v["is_real"]}
        self.assertEqual(config.real_origins(), expected)

    def test_simulated_sources_excludes_api_sources(self):
        # THE REGRESSION GUARD FOR A REAL BUG. Adding the fare API to SOURCES
        # made the *generator* iterate it and stamp roughly 18,000 invented rows
        # with a real collector's name, which is unfalsifiable once written: the
        # rows claim to come from a source that only ever produces real data.
        # It would never have crashed, which is the worst kind of bug.
        api_sources = {name for name, meta in config.SOURCES.items()
                       if meta.get("type") == "API"}
        self.assertTrue(api_sources, "no API source in SOURCES — has it been renamed?")
        self.assertFalse(api_sources & set(config.simulated_sources()))

    def test_simulated_sources_is_not_empty(self):
        self.assertTrue(config.simulated_sources())


class TestSourceQuirks(unittest.TestCase):

    def test_every_source_declares_the_quirks_the_pipeline_reads(self):
        # standardize.py and generate_data.py index straight into these keys, so
        # a missing one is a KeyError halfway through a run rather than a clear
        # message at import.
        for name, meta in config.SOURCES.items():
            quirks = meta.get("quirks", {})
            for field in ("date_format", "route_style", "price_style",
                          "airline_style"):
                self.assertIn(field, quirks, f"{name} is missing quirks.{field}")

    def test_date_formats_are_usable(self):
        from datetime import date
        for name, meta in config.SOURCES.items():
            fmt = meta["quirks"]["date_format"]
            text = date(2026, 3, 5).strftime(fmt)
            self.assertTrue(text, f"{name} produced an empty date string")


class TestThresholds(unittest.TestCase):

    def test_plausibility_bounds_are_ordered(self):
        self.assertLess(config.MIN_PLAUSIBLE_FARE, config.MAX_PLAUSIBLE_FARE)

    def test_every_base_fare_is_inside_the_plausibility_bounds(self):
        # A base fare outside the bounds would mean the generator produces rows
        # the cleaner then deletes, and the route quietly leaves the basket.
        for code, info in config.ROUTES.items():
            self.assertGreater(info["base_fare"], config.MIN_PLAUSIBLE_FARE, code)
            self.assertLess(info["base_fare"], config.MAX_PLAUSIBLE_FARE, code)

    def test_minimum_cell_size_is_at_least_two(self):
        self.assertGreaterEqual(config.MIN_OBSERVATIONS_PER_CELL, 2)

    def test_mad_threshold_is_positive(self):
        self.assertGreater(config.MAD_THRESHOLD, 0)


class TestApiBudget(unittest.TestCase):

    def test_per_run_cap_does_not_exceed_the_lifetime_budget(self):
        self.assertLessEqual(config.FARE_API_MAX_CALLS_PER_RUN,
                             config.FARE_API_TOTAL_CALL_BUDGET)

    def test_window_priority_names_real_booking_windows(self):
        # A typo here collects nothing and reports success, because the
        # collector simply finds no window to spend its calls on.
        for window in config.FARE_API_WINDOW_PRIORITY:
            self.assertIn(window, config.BOOKING_WINDOWS)

    def test_probe_depths_are_inside_their_windows(self):
        depths = config.probe_depths()
        self.assertTrue(depths)
        for window, days in depths.items():
            span = config.BOOKING_WINDOWS[window]
            self.assertGreaterEqual(days, span["min_days"], window)
            self.assertLessEqual(days, span["max_days"], window)


if __name__ == "__main__":
    unittest.main(verbosity=2)
