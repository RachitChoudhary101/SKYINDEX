"""Tests for src/fare_source.py — the vendor boundary and the call budget.

Nothing here touches the network. Every HTTP test injects a fake `requests`
module, which is what makes it safe to assert on budget accounting: the whole
point of these tests is the behaviour that protects a free trial, and a test
suite that spent quota to verify quota protection would be self-defeating.

The parser tests are written against a *hypothetical* response shape, because
the real one has never been seen. They therefore prove something narrower than
"the parser works": they prove it never raises, never invents an offer, and
applies the nonstop-only rule. Whether it matches flightapi.io's actual JSON is
a question only `python -m src.probe_fare_api` can answer.
"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402
from src import fare_source as fs  # noqa: E402


class FakeResponse:
    def __init__(self, status_code, body="", payload=None):
        self.status_code = status_code
        self.text = body
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload


class FakeRequests:
    """Stands in for the `requests` module and counts what was asked of it."""

    class RequestException(Exception):
        pass

    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []

    def get(self, url, timeout=None):
        self.urls.append(url)
        result = self.responses.pop(0) if self.responses else FakeResponse(200,
                                                                          payload={})
        if isinstance(result, Exception):
            raise result
        return result


@contextlib.contextmanager
def fake_http(responses):
    """Swap out requests and neutralise the retry sleep."""
    real_requests, real_sleep = fs.requests, fs.time.sleep
    fake = FakeRequests(responses)
    # RequestException must be the fake's, or `except requests.RequestException`
    # in fetch_raw would not catch what the fake raises.
    fs.requests = fake
    fs.time.sleep = lambda _seconds: None
    try:
        yield fake
    finally:
        fs.requests = real_requests
        fs.time.sleep = real_sleep


def budget(tmp, total=10, per_run=4):
    return fs.CallBudget(Path(tmp) / "calls.json", total_budget=total,
                         per_run_cap=per_run)


class TestDotenvParsing(unittest.TestCase):

    def test_missing_file_is_not_an_error(self):
        self.assertEqual(fs.load_dotenv(Path("/nonexistent/.env")), {})

    def test_comments_blanks_and_quotes_are_handled(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "# a comment\n"
                "\n"
                'FLIGHTAPI_KEY="quoted_key"\n'
                "OTHER='single'\n"
                "  SPACED = padded  \n"
                "not_a_pair\n",
                encoding="utf-8")
            values = fs.load_dotenv(path)
        # Quotes stripped: people write KEY="value" and then wonder why the
        # quotes end up in the URL as %22.
        self.assertEqual(values["FLIGHTAPI_KEY"], "quoted_key")
        self.assertEqual(values["OTHER"], "single")
        self.assertEqual(values["SPACED"], "padded")
        self.assertNotIn("not_a_pair", values)

    def test_an_environment_variable_beats_the_file(self):
        # This ordering is what makes deployment work: a host injects secrets as
        # environment variables, and a stale .env must not override them.
        import os
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".env").write_text(
                f"{config.FARE_API_KEY_ENV}=from_file\n", encoding="utf-8")
            real_root, real_env = config.PROJECT_ROOT, os.environ.get(
                config.FARE_API_KEY_ENV)
            config.PROJECT_ROOT = Path(tmp)
            try:
                os.environ.pop(config.FARE_API_KEY_ENV, None)
                self.assertEqual(fs.get_api_key(), "from_file")
                os.environ[config.FARE_API_KEY_ENV] = "from_env"
                self.assertEqual(fs.get_api_key(), "from_env")
            finally:
                config.PROJECT_ROOT = real_root
                os.environ.pop(config.FARE_API_KEY_ENV, None)
                if real_env is not None:
                    os.environ[config.FARE_API_KEY_ENV] = real_env


class TestKeyMasking(unittest.TestCase):

    def test_a_long_key_is_recognisable_but_not_usable(self):
        key = "abcdefghijklmnopqrstuvwxyz"
        masked = fs.mask_key(key)
        self.assertEqual(masked, "abcd...wxyz")
        self.assertNotIn(key, masked)

    def test_a_short_key_is_hidden_entirely(self):
        # Showing 4+4 of an 8-character key would show all of it.
        self.assertEqual(fs.mask_key("12345678"), "*" * 8)

    def test_no_key_says_so(self):
        self.assertEqual(fs.mask_key(""), "(none)")

    def test_the_printable_url_does_not_contain_the_key(self):
        source = fs.FlightApiIoSource("supersecretkey12345")
        safe = source.safe_url("DEL-BOM", date(2026, 9, 5))
        self.assertNotIn("supersecretkey12345", safe)
        self.assertIn("DEL", safe)


class TestCallBudget(unittest.TestCase):

    def test_the_count_survives_between_runs(self):
        # The whole reason for a file. A per-run cap cannot see twenty
        # reasonable runs coming during a rehearsal.
        with tempfile.TemporaryDirectory() as tmp:
            first = budget(tmp)
            first.record(3, note="run one")
            self.assertEqual(fs.CallBudget(first.path, 10, 4).spent, 3)

    def test_the_allowance_is_the_tighter_of_the_two_caps(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = budget(tmp, total=10, per_run=4)
            self.assertEqual(b.allowance_for_this_run(), 4)
            b.record(8)
            # Only 2 lifetime calls left, so the per-run cap of 4 is irrelevant.
            self.assertEqual(b.allowance_for_this_run(), 2)

    def test_an_exhausted_budget_allows_nothing_and_never_goes_negative(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = budget(tmp, total=5, per_run=4)
            b.record(9)
            self.assertEqual(b.remaining, 0)
            self.assertEqual(b.allowance_for_this_run(), 0)

    def test_a_corrupt_counter_assumes_the_budget_is_spent(self):
        # Fail closed. Resetting to zero on a corrupt file would hand back a
        # full budget the counter cannot vouch for, which is how a trial gets
        # burned twice.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "calls.json"
            path.write_text("{not json at all", encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                b = fs.CallBudget(path, total_budget=10, per_run_cap=4)
            self.assertEqual(b.remaining, 0)
            self.assertIn("assuming the budget is spent", out.getvalue())

    def test_the_run_log_does_not_grow_without_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = budget(tmp, total=100, per_run=100)
            for i in range(30):
                b.record(1, note=f"call {i}")
            state = json.loads(b.path.read_text(encoding="utf-8"))
            self.assertEqual(len(state["runs"]), 20)
            # Trimming the log must not lose the count itself.
            self.assertEqual(state["calls_made"], 30)

    def test_the_first_call_timestamp_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = budget(tmp)
            b.record(1)
            first = json.loads(b.path.read_text(encoding="utf-8"))["first_call"]
            b.record(1)
            self.assertEqual(
                json.loads(b.path.read_text(encoding="utf-8"))["first_call"],
                first)


class TestBudgetAccountingOnRealCalls(unittest.TestCase):
    """Calls are banked when attempted, not when they succeed.

    A 401 or a 429 still reached the vendor and, on most metered APIs, still
    counts. If these tests regress, the failure mode is discovering on demo day
    that the quota ran out a week ago.
    """

    def source(self):
        return fs.FlightApiIoSource("testkey1234")

    def test_a_successful_call_costs_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = budget(tmp)
            with fake_http([FakeResponse(200, payload={"itineraries": []})]):
                payload, status = self.source().fetch_raw("DEL-BOM",
                                                          date(2026, 9, 5), b)
            self.assertEqual(status, "ok")
            self.assertEqual(payload, {"itineraries": []})
            self.assertEqual(b.spent, 1)

    def test_a_rejected_call_still_costs_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = budget(tmp)
            with fake_http([FakeResponse(401, body="bad key")]):
                payload, status = self.source().fetch_raw("DEL-BOM",
                                                          date(2026, 9, 5), b)
            self.assertIsNone(payload)
            self.assertIn("401", status)
            self.assertEqual(b.spent, 1)

    def test_a_404_is_not_retried_because_retrying_cannot_help(self):
        # 404 means our URL template is wrong. Retrying an unfixable request is
        # a pure waste of a metered call, and the probe's whole diagnostic value
        # rests on 404 costing exactly one.
        with tempfile.TemporaryDirectory() as tmp:
            b = budget(tmp)
            with fake_http([FakeResponse(404, body="no such path")]) as http:
                self.source().fetch_raw("DEL-BOM", date(2026, 9, 5), b)
            self.assertEqual(len(http.urls), 1)
            self.assertEqual(b.spent, 1)

    def test_a_rate_limit_is_retried_and_every_attempt_is_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = budget(tmp, total=99, per_run=99)
            attempts = config.FARE_API_MAX_RETRIES + 1
            with fake_http([FakeResponse(429, body="slow down")] * attempts) as http:
                # The retry notices go to stdout; swallow them so a passing run
                # stays quiet and a real failure is easy to spot.
                with contextlib.redirect_stdout(io.StringIO()):
                    _, status = self.source().fetch_raw("DEL-BOM",
                                                       date(2026, 9, 5), b)
            self.assertEqual(len(http.urls), attempts)
            self.assertEqual(b.spent, attempts)
            self.assertIn("429", status)

    def test_a_network_error_is_reported_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            b = budget(tmp)
            with fake_http([FakeRequests.RequestException("connection reset")]):
                payload, status = self.source().fetch_raw("DEL-BOM",
                                                          date(2026, 9, 5), b)
            self.assertIsNone(payload)
            self.assertIn("network error", status)

    def test_html_returned_with_a_200_is_diagnosed_not_crashed(self):
        # A captive-portal or maintenance page arrives as 200 + HTML. The status
        # message must quote the body, because that is the only clue.
        with tempfile.TemporaryDirectory() as tmp:
            b = budget(tmp)
            with fake_http([FakeResponse(200, body="<html>maintenance</html>")]):
                payload, status = self.source().fetch_raw("DEL-BOM",
                                                          date(2026, 9, 5), b)
            self.assertIsNone(payload)
            self.assertIn("isn't JSON", status)
            self.assertIn("maintenance", status)


class TestUrlBuilding(unittest.TestCase):

    def test_the_route_code_is_split_into_path_segments(self):
        url = fs.FlightApiIoSource("KEY").build_url("DEL-BOM", date(2026, 9, 5))
        self.assertIn("/DEL/BOM/", url)
        self.assertIn("2026-09-05", url)
        self.assertIn(config.FARE_API_CURRENCY, url)
        self.assertIn("KEY", url)

    def test_every_basket_route_produces_a_url(self):
        source = fs.FlightApiIoSource("KEY")
        for code in config.ROUTES:
            self.assertTrue(source.build_url(code, date(2026, 9, 5)))


class TestOfferParsing(unittest.TestCase):
    """The parser is an unverified hypothesis; these pin its *guarantees*."""

    def payload(self, itineraries, segments=None, legs=None, carriers=None):
        return {
            "itineraries": itineraries,
            "legs": legs if legs is not None else [
                {"id": "L1", "segment_ids": ["S1"]},
                {"id": "L2", "segment_ids": ["S1", "S2"]},
            ],
            "segments": segments if segments is not None else [
                {"id": "S1", "flight_number": "2134",
                 "marketing_carrier_id": "C1"},
                {"id": "S2", "flight_number": "2200",
                 "marketing_carrier_id": "C1"},
            ],
            "carriers": carriers if carriers is not None else [
                {"id": "C1", "display_code": "6E"},
            ],
        }

    def parse(self, payload):
        with contextlib.redirect_stdout(io.StringIO()):
            return fs.FlightApiIoSource("KEY").parse_offers(payload)

    def test_a_nonstop_offer_is_extracted(self):
        offers = self.parse(self.payload([
            {"leg_ids": ["L1"], "price": {"amount": 5299, "currency": "INR"}},
        ]))
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0]["flight_no"], "6E-2134")
        self.assertEqual(offers[0]["airline"], "6E")
        self.assertAlmostEqual(offers[0]["price"], 5299.0)
        self.assertEqual(offers[0]["stops"], 0)

    def test_a_connecting_itinerary_is_skipped(self):
        # Methodology, not laziness: a Delhi-Mumbai via Bengaluru is a different
        # product, and mixing the two would make the index partly a measure of
        # how many connections happened to appear in that day's search results.
        offers = self.parse(self.payload([
            {"leg_ids": ["L2"], "price": {"amount": 4000, "currency": "INR"}},
        ]))
        self.assertEqual(offers, [])

    def test_the_cheapest_pricing_option_wins(self):
        # Matches the dedup rule standardize.py applies, so the two layers
        # cannot disagree about which fare represents an offer.
        offers = self.parse(self.payload([
            {"leg_ids": ["L1"], "pricing_options": [
                {"price": {"amount": 7000, "currency": "INR"}},
                {"price": {"amount": 5100, "currency": "INR"}},
            ]},
        ]))
        self.assertAlmostEqual(offers[0]["price"], 5100.0)

    def test_a_flight_number_that_already_carries_its_code_is_not_doubled(self):
        offers = self.parse(self.payload(
            [{"leg_ids": ["L1"], "price": {"amount": 5000}}],
            segments=[{"id": "S1", "flight_number": "6E2134",
                       "marketing_carrier_id": "C1"}]))
        self.assertEqual(offers[0]["flight_no"], "6E-2134")

    def test_a_spaced_flight_number_is_normalised(self):
        # Dedup matches on flight_no, so "6E 2134" and "6E-2134" surviving as
        # two spellings would let one physical flight through twice.
        offers = self.parse(self.payload(
            [{"leg_ids": ["L1"], "price": {"amount": 5000}}],
            segments=[{"id": "S1", "flight_number": "6E 2134",
                       "marketing_carrier_id": "C1"}]))
        self.assertEqual(offers[0]["flight_no"], "6E-2134")

    def test_a_priceless_itinerary_is_dropped_not_defaulted(self):
        offers = self.parse(self.payload([{"leg_ids": ["L1"]}]))
        self.assertEqual(offers, [])

    def test_an_unrecognisable_payload_yields_nothing_and_does_not_raise(self):
        # The probe relies on this: a wrong guess about the response shape must
        # produce "zero offers parsed", which is a diagnosis, rather than a
        # traceback that looks like a bug in the pipeline.
        for payload in (None, [], "error", 42, {}, {"itineraries": None},
                        {"itineraries": [{"leg_ids": ["missing"],
                                          "price": {"amount": 1}}]},
                        {"itineraries": ["not a dict"]}):
            self.assertEqual(self.parse(payload), [], repr(payload))

    def test_currency_is_carried_through_rather_than_assumed(self):
        # standardize.py converts currency; this layer must not silently relabel
        # a USD fare as rupees, because that conversion would then never happen.
        offers = self.parse(self.payload([
            {"leg_ids": ["L1"], "price": {"amount": 64, "currency": "USD"}},
        ]))
        self.assertEqual(offers[0]["currency"], "USD")


class TestNumberCoercion(unittest.TestCase):

    def test_apis_that_promise_numbers_and_send_strings(self):
        self.assertAlmostEqual(fs._as_float("5,299"), 5299.0)
        self.assertAlmostEqual(fs._as_float("₹5299"), 5299.0)
        self.assertAlmostEqual(fs._as_float("5299.50"), 5299.5)

    def test_booleans_are_not_numbers(self):
        # In Python True == 1, so a bool slipping through would become a fare of
        # one rupee, which is below the plausibility floor and would be deleted
        # later with no explanation.
        self.assertIsNone(fs._as_float(True))
        self.assertIsNone(fs._as_float(False))

    def test_unusable_values_return_none(self):
        for value in (None, "", "n/a", "1.2.3", {}, []):
            self.assertIsNone(fs._as_float(value), repr(value))


class TestFactory(unittest.TestCase):

    def test_an_unknown_provider_names_the_registered_ones(self):
        with self.assertRaises(ValueError) as caught:
            fs.get_source(api_key="KEY", provider="amadeus")
        self.assertIn("flightapi", str(caught.exception))

    def test_a_missing_key_gives_instructions_not_a_stack_trace(self):
        import os
        real_root, real_env = config.PROJECT_ROOT, os.environ.get(
            config.FARE_API_KEY_ENV)
        with tempfile.TemporaryDirectory() as tmp:
            config.PROJECT_ROOT = Path(tmp)
            os.environ.pop(config.FARE_API_KEY_ENV, None)
            try:
                with self.assertRaises(RuntimeError) as caught:
                    fs.get_source()
                message = str(caught.exception)
            finally:
                config.PROJECT_ROOT = real_root
                if real_env is not None:
                    os.environ[config.FARE_API_KEY_ENV] = real_env
        self.assertIn(config.FARE_API_KEY_ENV, message)
        self.assertIn(".env", message)
        # It must also say the pipeline still works without a key, or a judge
        # reading the error concludes the project is broken.
        self.assertIn("runs fine without a key", message)

    def test_the_configured_provider_is_registered(self):
        self.assertIn(config.FARE_API_PROVIDER, fs.PROVIDERS)


class TestProbeDiagnostics(unittest.TestCase):
    """These exist so an unrecognised response can be fixed from evidence."""

    def test_the_shape_summary_reports_sizes_not_values(self):
        lines = fs.describe_json({"itineraries": [{"price": 5299}] * 40})
        text = "\n".join(lines)
        self.assertIn("array, 40 items", text)
        # One representative element, not forty identical ones: a 40-item list
        # of identical shapes teaches you nothing the first item didn't.
        self.assertNotIn("$.itineraries[1]", text)

    def test_candidate_prices_are_found_at_any_depth(self):
        found = fs.find_candidate_fields(
            {"data": {"results": [{"total_price": 5299}]}})
        self.assertTrue(any("total_price" in path for path, _ in found["prices"]))

    def test_implausible_numbers_are_not_offered_as_prices(self):
        # A timestamp or an id in a key called "price_id" would otherwise become
        # the top suggestion and send the parser rewrite in the wrong direction.
        found = fs.find_candidate_fields({"price": 1, "amount": 1759000000})
        self.assertEqual(found["prices"], [])

    def test_flight_numbers_are_found_by_pattern(self):
        found = fs.find_candidate_fields({"segments": [{"code": "6E2134"}]})
        self.assertTrue(any("6E2134" == value for _, value in found["flights"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
