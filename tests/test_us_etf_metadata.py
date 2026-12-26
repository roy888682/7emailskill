"""Recorded US ETF facts: safe storage, bounded refresh and unchanged provenance."""
import json
import tempfile
import unittest
from pathlib import Path

from src import etf_strategy, us_etf_metadata as metadata
from src.email_layout import validate_management_style_evidence


def record(**changes):
    return {"name": "Example ETF", "category": "Large Blend", "family": "Example", "inception": "2020-01-02",
            "style": None, "checked": "2026-12-01", **changes}


class StorageTests(unittest.TestCase):
    def test_records_survive_a_round_trip_with_one_readable_line_per_fund(self):
        records = {"ZZZ": record(name="둘째"), "AAA": record(category=None)}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "data", "funds.json")
            self.assertTrue(metadata.save(records, path))
            self.assertEqual(metadata.load(path), records)
            self.assertFalse(metadata.save(records, path))
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual([line[:5] for line in lines[1:3]], ['"AAA"', '"ZZZ"'])
            self.assertEqual(len(lines), 4)
            self.assertNotIn(b"\r", path.read_bytes())

    def test_absent_or_damaged_file_means_nothing_is_known(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "funds.json")
            self.assertEqual(metadata.load(path), {})
            for text in ("{", "[]", '{"schema_version":2,"fields":[],"funds":{}}', '{"schema_version":1,"fields":["name"],"funds":{"A":["a"]}}'):
                path.write_text(text, encoding="utf-8")
                with self.subTest(text=text), self.assertLogs("src.us_etf_metadata", "WARNING"):
                    self.assertEqual(metadata.load(path), {})

    def test_committed_file_describes_the_market_with_valid_fields(self):
        records = metadata.load(Path(__file__).resolve().parents[1] / metadata.PATH)
        self.assertGreater(len(records), 4000)
        for ticker, item in records.items():
            self.assertRegex(ticker, r"^[A-Z0-9.]+$")
            self.assertRegex(item["checked"], r"^\d{4}-\d{2}-\d{2}$")
            self.assertIn(item["style"], (None, *etf_strategy.RECORDED_STYLES))
            if item["inception"] is not None:
                self.assertRegex(item["inception"], r"^\d{4}-\d{2}-\d{2}$")


class RefreshTests(unittest.TestCase):
    TODAY = "2026-12-26"

    def refresh(self, records, tickers, answers, **options):
        asked = []

        def fetch(ticker):
            asked.append(ticker)
            value = answers[ticker]
            if isinstance(value, Exception):
                raise value
            return {"quoteType": "ETF", **value}
        counts = metadata.refresh(records, tickers, today=self.TODAY, fetch=fetch, workers=1, **options)
        return asked, counts

    def test_unknown_then_oldest_records_are_refreshed_within_the_limit(self):
        records = {"FRESH": record(), "OLD": record(checked="2026-07-01"), "OLDER": record(checked="2026-05-01"),
                   "PARTIAL": record(category=None, checked="2026-12-10"), "RECENT_PARTIAL": record(category=None, checked="2026-12-24")}
        answers = {ticker: {"longName": ticker} for ticker in ("NEW", "OLDER", "OLD", "PARTIAL")}
        asked, counts = self.refresh(records, ["FRESH", "OLD", "PARTIAL", "OLDER", "RECENT_PARTIAL", "NEW", "NEW"], answers, limit=3)
        self.assertEqual(asked, ["NEW", "OLDER", "OLD"])
        self.assertEqual((counts["due"], counts["updated"]), (4, 3))
        self.assertEqual(records["OLD"]["checked"], self.TODAY)
        self.assertEqual(records["FRESH"], record())

    def test_a_missing_field_never_erases_a_recorded_fact(self):
        records = {"A": record(checked="2026-01-01")}
        self.refresh(records, ["A"], {"A": {"longName": "Renamed ETF", "category": None}})
        self.assertEqual(records["A"], record(name="Renamed ETF", checked=self.TODAY))

    def test_failures_keep_the_record_and_a_rate_limit_stops_further_requests(self):
        records = {"A": record(checked="2026-01-01"), "B": record(checked="2026-02-01"), "C": record(checked="2026-03-01")}
        before = json.loads(json.dumps(records))
        asked, counts = self.refresh(records, ["A", "B", "C"], {"A": ValueError("empty"), "B": RuntimeError("HTTP 429")})
        self.assertEqual(asked, ["A", "B"])
        self.assertEqual(records, before)
        self.assertEqual({key: counts[key] for key in ("updated", "failed", "skipped", "throttled")},
                         {"updated": 0, "failed": 2, "skipped": 1, "throttled": True})

    def test_an_answer_without_a_fund_is_asked_again_and_never_recorded_as_checked(self):
        records = {"A": record(category=None, checked="2026-12-01")}
        before = json.loads(json.dumps(records))
        for _ in range(2):
            asked, counts = self.refresh(records, ["A", "NEW"], dict.fromkeys(("A", "NEW"), {"quoteType": None, "trailingPegRatio": None}))
            self.assertEqual((asked, counts["updated"], counts["failed"], records), (["NEW", "A"], 0, 2, before))

    def test_a_spent_time_budget_asks_nothing(self):
        asked, counts = self.refresh({}, ["A"], {}, budget_seconds=-1)
        self.assertEqual((asked, counts["skipped"]), ([], 1))


class ProvenanceTests(unittest.TestCase):
    def test_answer_is_reduced_to_facts_without_its_description(self):
        prose = "The fund is actively managed and invests in anything it likes."
        item = metadata.record_from_info("ABCD", {"longName": "  Some   ETF ", "category": "Large Blend", "fundFamily": "",
                                                  "fundInceptionDate": 1577923200, "longBusinessSummary": prose}, "2026-12-26")
        self.assertEqual(item, {"name": "Some ETF", "category": "Large Blend", "family": None, "inception": "2020-01-02",
                                "style": "A", "checked": "2026-12-26"})
        for value in (None, True, 0, -5, float("nan"), "2020"):
            self.assertIsNone(metadata.record_from_info("ABCD", {"fundInceptionDate": value}, "2026-12-26")["inception"])

    def test_recorded_finding_rebuilds_the_same_evidence_as_a_live_answer(self):
        for info, code in (({"longBusinessSummary": "The fund is actively managed."}, "A"),
                           ({"longBusinessSummary": "The fund is a passively managed index fund."}, None),
                           ({"managementStyle": "Active"}, "a"), ({"managementStyle": "Passive"}, "p"), ({}, None)):
            with self.subTest(info=info):
                live = etf_strategy.management_style_metadata({"ticker": "ABCD", "market": "US"}, info)
                recorded = etf_strategy.recorded_style_code(live)
                if code:
                    self.assertEqual(recorded, code)
                rebuilt = etf_strategy.recorded_us_style("ABCD", recorded)
                self.assertEqual(rebuilt, live)
                validate_management_style_evidence(rebuilt)

    def test_checked_issuer_documents_always_win_over_a_recorded_finding(self):
        ticker, official = next(iter(etf_strategy.OFFICIAL_STYLES.items()))
        rebuilt = etf_strategy.recorded_us_style(ticker, "A" if official[0] == "Passive" else "P")
        self.assertEqual((rebuilt["management_style"], rebuilt["management_style_verified"]), (official[0], True))
        self.assertIsNone(etf_strategy.recorded_style_code(rebuilt))
        self.assertEqual(etf_strategy.recorded_us_style("ABCD", "unknown code"), etf_strategy.unknown_management_style())


if __name__ == "__main__":
    unittest.main()
