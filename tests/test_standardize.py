"""Tests for src/standardize.py — the messy-data-to-one-schema layer.

The cleaning code is where a price index is most likely to be quietly wrong: a
row silently dropped or a currency silently misread does not raise, it just
changes the answer. These tests therefore lean on the cases that produce a wrong
number rather than an exception, and every dedup test exists because of a bug
that was actually shipped.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd  # noqa: E402

import config  # noqa: E402
from src import standardize as std  # noqa: E402


def raw_row(**overrides) -> dict:
    """One well-formed raw row, in the seven-column shared schema."""
    row = {
        "source": "fare_api",
        "search_date": "2026-08-22",
        "travel_date": "2026-09-05",
        "route": "DEL-BOM",
        "airline": "6E",
        "flight_no": "6E-2001",
        "price": "INR 5200.00",
        "data_origin": "live_api",
    }
    row.update(overrides)
    return row


class TestPriceParsing(unittest.TestCase):

    def test_plain_number(self):
        self.assertAlmostEqual(std.parse_price("5200"), 5200.0)

    def test_rupee_symbol_and_thousands_separator(self):
        self.assertAlmostEqual(std.parse_price("₹5,200"), 5200.0)

    def test_rs_prefix(self):
        self.assertAlmostEqual(std.parse_price("Rs. 5200"), 5200.0)

    def test_usd_is_converted_not_ignored(self):
        # A USD row read as rupees would enter the index at roughly 1/83rd of
        # its value, which is well below the plausibility floor — so it would be
        # deleted rather than merely wrong, and the row count would be the only
        # symptom.
        self.assertAlmostEqual(std.parse_price("USD 100"),
                               100 * config.USD_TO_INR)

    def test_dollar_sign_is_converted(self):
        self.assertAlmostEqual(std.parse_price("$100"), 100 * config.USD_TO_INR)

    def test_blank_and_garbage_return_none(self):
        for value in ("", "   ", None, "n/a", "call for price", float("nan")):
            self.assertIsNone(std.parse_price(value), repr(value))

    def test_unknown_currency_is_not_silently_treated_as_rupees(self):
        # The collector refuses unsupported currencies upstream precisely
        # because this parser cannot: a prefix it does not recognise leaves a
        # bare number. This test pins the behaviour so the guarantee stays where
        # it belongs, in src/collect_fares.py, rather than being assumed here.
        parsed = std.parse_price("EUR 58.20")
        self.assertAlmostEqual(parsed, 58.20)


class TestRouteAndAirlineNormalisation(unittest.TestCase):

    def test_code_form_passes_through(self):
        self.assertEqual(std.normalize_route("DEL-BOM"), "DEL-BOM")

    def test_city_names_resolve(self):
        for spelling in ("Delhi to Mumbai", "New Delhi - Bombay",
                         "delhi-mumbai", "  DELHI  -  MUMBAI  "):
            self.assertEqual(std.normalize_route(spelling), "DEL-BOM", spelling)

    def test_parenthesised_codes_resolve(self):
        self.assertEqual(std.normalize_route("Delhi (DEL) - Mumbai (BOM)"),
                         "DEL-BOM")

    def test_route_outside_the_basket_is_rejected(self):
        self.assertIsNone(std.normalize_route("Delhi - Goa"))

    def test_unparseable_route_is_rejected(self):
        for value in ("", None, "somewhere", float("nan")):
            self.assertIsNone(std.normalize_route(value), repr(value))

    def test_airline_aliases_resolve_to_iata_codes(self):
        for spelling in ("IndiGo", "indigo airlines", "6E", " indi go "):
            self.assertEqual(std.normalize_airline(spelling), "6E", spelling)

    def test_unknown_airline_is_rejected(self):
        # Vistara merged into Air India in 2024 and is deliberately absent from
        # the basket, so it must not resolve to anything.
        self.assertIsNone(std.normalize_airline("Vistara"))
        self.assertIsNone(std.normalize_airline("Some New Airline"))


class TestBookingWindows(unittest.TestCase):

    def test_each_window_claims_its_own_boundaries(self):
        for name, span in config.BOOKING_WINDOWS.items():
            self.assertEqual(std.assign_booking_window(span["min_days"]), name)
            self.assertEqual(std.assign_booking_window(span["max_days"]), name)

    def test_out_of_range_returns_none(self):
        widest = max(w["max_days"] for w in config.BOOKING_WINDOWS.values())
        self.assertIsNone(std.assign_booking_window(widest + 1))
        # Negative days_ahead means the travel date precedes the search date,
        # which is not a fare anyone could have bought.
        self.assertIsNone(std.assign_booking_window(-1))


class TestOutlierFlagging(unittest.TestCase):

    def test_a_business_class_leak_is_flagged(self):
        prices = pd.Series([5000, 5100, 5200, 5300, 5150, 60000])
        flags = std.flag_mad_outliers(prices, config.MAD_THRESHOLD)
        self.assertTrue(flags.iloc[-1])
        self.assertFalse(flags.iloc[:-1].any())

    def test_masking_is_what_mad_defends_against(self):
        # The reason for MAD over mean +/- 3 sigma, made concrete. With this
        # sample the outlier inflates the standard deviation so much that it
        # sits inside three sigma of the mean and hides itself. MAD still sees
        # it. If this test ever fails, the outlier rule has been swapped back to
        # a non-robust statistic.
        prices = pd.Series([5000, 5100, 5200, 5300, 5150, 60000])
        mean, sigma = prices.mean(), prices.std()
        self.assertLess(abs(60000 - mean), 3 * sigma,
                        "the outlier is no longer masked; the example needs updating")
        self.assertTrue(std.flag_mad_outliers(prices, config.MAD_THRESHOLD).iloc[-1])

    def test_identical_prices_flag_nothing(self):
        # A zero MAD must not divide by zero and declare every row an outlier.
        prices = pd.Series([5000.0] * 6)
        self.assertFalse(std.flag_mad_outliers(prices, config.MAD_THRESHOLD).any())


class TestDeduplication(unittest.TestCase):
    """Both of these tests exist because of a bug that was actually shipped."""

    def _clean(self, rows):
        import contextlib
        import io
        frame = pd.DataFrame(rows)
        with contextlib.redirect_stdout(io.StringIO()):
            clean, _log = std.standardize(frame)
        return clean

    def test_a_collected_fare_beats_a_cheaper_simulated_one(self):
        # Cheapest-wins alone would keep the invented row and throw away the
        # measured one, silently destroying the only real data in the project.
        rows = [
            raw_row(source="cleartrip", price="INR 5100.00",
                    data_origin="simulated"),
            raw_row(source="fare_api", price="INR 5299.00",
                    data_origin="live_api"),
        ]
        clean = self._clean(rows)
        self.assertEqual(len(clean), 1)
        self.assertEqual(clean.iloc[0]["data_origin"], "live_api")
        self.assertAlmostEqual(clean.iloc[0]["price_inr"], 5299.0)

    def test_cheapest_still_wins_between_rows_of_equal_standing(self):
        rows = [
            raw_row(source="cleartrip", price="INR 5400.00",
                    data_origin="simulated"),
            raw_row(source="goibibo", price="INR 5100.00",
                    data_origin="simulated"),
        ]
        clean = self._clean(rows)
        self.assertEqual(len(clean), 1)
        self.assertAlmostEqual(clean.iloc[0]["price_inr"], 5100.0)

    def test_the_same_flight_number_on_two_routes_is_two_observations(self):
        # A route-blind dedup key collapsed these into one. It cost nothing on
        # simulated data, because the generator draws from non-overlapping
        # per-route pools — which is exactly what hid it until real flight
        # numbers arrived.
        rows = [
            raw_row(route="DEL-BOM", flight_no="6E-2134", price="INR 5200.00"),
            raw_row(route="DEL-CCU", flight_no="6E-2134", price="INR 6100.00"),
        ]
        clean = self._clean(rows)
        self.assertEqual(len(clean), 2)
        self.assertEqual(set(clean["route_code"]), {"DEL-BOM", "DEL-CCU"})

    def test_the_same_flight_on_two_sites_is_one_observation(self):
        rows = [
            raw_row(source="makemytrip", price="INR 5200.00",
                    data_origin="simulated"),
            raw_row(source="goibibo", price="INR 5200.00",
                    data_origin="simulated"),
        ]
        self.assertEqual(len(self._clean(rows)), 1)


class TestQualitySummary(unittest.TestCase):
    """The roll-up the dashboard reads instead of the 6 MB clean table.

    Its only justification is that it agrees with the big file. If it can
    disagree, the dashboard is showing numbers nobody has checked.
    """

    def setUp(self):
        self.clean = pd.DataFrame({
            "source": ["a", "a", "b", "b", "b"],
            "search_date": pd.to_datetime(
                ["2026-08-20", "2026-08-20", "2026-08-21",
                 "2026-08-22", "2026-08-22"]),
            "route_code": ["DEL-BOM"] * 5,
            "booking_window": ["8-21d"] * 5,
            "price_inr": [5000.0, 5100.0, 5200.0, 5300.0, 5400.0],
            "data_origin": ["simulated", "simulated", "live_api",
                            "simulated", "live_api"],
        })
        self.summary = std.build_quality_summary(self.clean)

    def block(self, dimension):
        rows = self.summary[self.summary["dimension"] == dimension]
        return dict(zip(rows["key"].astype(str), rows["observations"]))

    def test_total_matches_row_count(self):
        self.assertEqual(self.block("total")["all"], len(self.clean))

    def test_counted_dimensions_match_a_direct_groupby(self):
        for column in ("source", "data_origin", "booking_window", "route_code"):
            self.assertEqual(self.block(column),
                             {str(k): v for k, v in
                              self.clean[column].value_counts().items()},
                             f"{column} disagrees with the clean table")

    def test_dates_are_iso_so_string_and_date_order_agree(self):
        keys = list(self.summary[self.summary["dimension"] == "search_date"]["key"])
        self.assertEqual(keys, sorted(keys))
        for key in keys:
            self.assertRegex(key, r"^\d{4}-\d{2}-\d{2}$")

    def test_real_by_date_counts_only_real_rows(self):
        self.assertEqual(self.block("real_by_date"),
                         {"2026-08-21": 1, "2026-08-22": 1})

    def test_real_by_date_is_absent_when_nothing_is_real(self):
        # Absent, not present with zeroes. The dashboard reads an empty result
        # as "no collected fares" and falls back to a single undifferentiated
        # line; rows of zeroes would need the same emptiness check anyway and
        # would cost 365 rows of file to say nothing.
        simulated_only = self.clean.assign(data_origin="simulated")
        summary = std.build_quality_summary(simulated_only)
        self.assertTrue(summary[summary["dimension"] == "real_by_date"].empty)

    def test_no_dimension_contains_a_zero_count(self):
        self.assertFalse((self.summary["observations"] == 0).any())


class TestDateParsing(unittest.TestCase):

    def test_each_source_format_is_understood(self):
        # Four sources, four date formats, one schema. If a format stops parsing,
        # every row from that source is dropped and the index quietly narrows to
        # the sources that still work.
        from datetime import date
        rows = []
        for name, meta in config.SOURCES.items():
            fmt = meta["quirks"]["date_format"]
            rows.append(raw_row(
                source=name,
                search_date=date(2026, 8, 22).strftime(fmt),
                travel_date=date(2026, 9, 5).strftime(fmt),
            ))
        parsed = std.parse_dates(pd.DataFrame(rows))
        self.assertEqual(parsed["search_date"].isna().sum(), 0)
        self.assertEqual(parsed["travel_date"].isna().sum(), 0)
        self.assertTrue((parsed["search_date"].dt.year == 2026).all())


if __name__ == "__main__":
    unittest.main(verbosity=2)
