"""Every listed US ETF joins the return comparison without touching the ATH tables."""
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from datetime import date, timedelta
from functools import partial
from pathlib import Path
from unittest.mock import Mock, patch

from src.email_layout import comparison_group, price_title, validate_etf_date_proof
from src.main import (_current_ath_rows, build_etf_info, get_us_etf_comparison, main, send_prepared,
                      synchronize_etf_market_dates, validate_etf_market_dates)
from src.us_etf_market import NoHistory, collect_histories
from tools.preview_email import sample_data

LAST = date(2026, 12, 24)
INFO = {"us_last": LAST, "kr_last": LAST}


def closes(first, start_price, last_price, last=LAST):
    """Weekday closes on a smooth path between two exact prices."""
    days = [first + timedelta(days=offset) for offset in range((last - first).days + 1)]
    days = [day for day in days if day.weekday() < 5]
    path = [start_price * (last_price / start_price) ** (index / (len(days) - 1)) for index in range(len(days))]
    return days, [start_price, *path[1:-1], last_price], [start_price, *path[1:-1], last_price]


class ComparisonCollectionTests(unittest.TestCase):
    def collect(self, histories, *, known=(), us_last=LAST, quotes=None, records=None, independent=None):
        """Run the real collector and its per-fund review against prepared histories."""
        names = {ticker: f"{ticker} Example ETF" for ticker in (*known, *histories)}
        if quotes is None:
            quotes = {ticker: {"name": ticker, "url": f"https://m.stock.naver.com/worldstock/etf/{ticker}", "market_value_usd": 2e9,
                               "close": history[2][-1], "close_date": history[0][-1].isoformat()}
                      for ticker, history in histories.items() if isinstance(history, tuple)}

        def client(symbol, attempt):
            if isinstance(histories[symbol], Exception):
                raise histories[symbol]
            return histories[symbol]
        with (patch("src.main.us_etf_market.us_etf_universe", return_value=(names, quotes, "거래소 공식 상장목록")),
              patch("src.main.us_etf_market.collect_histories", side_effect=partial(collect_histories, client=client, workers=1)),
              patch("src.main.us_etf_market.NaverCloses", return_value=Mock(side_effect=lambda url, *window: independent, requests=0, unanswered=0)),
              patch("src.main.us_etf_metadata.load", return_value=records or {})):
            return get_us_etf_comparison(1450.0, us_last, known)

    def test_every_other_listed_fund_becomes_one_comparison_row(self):
        rows, coverage = self.collect(
            {"OLD": closes(date(2016, 5, 2), 10.0, 40.0), "BOND": closes(date(2020, 1, 2), 25.0, 24.0),
             "YOUNG": closes(date(2026, 9, 1), 20.0, 30.0), "TODAY": NoHistory("fewer than two dated closes")},
            known={"QQQ"}, records={"BOND": {"category": "Ultrashort Bond", "family": "Issuer", "inception": "2020-01-02", "style": "A"}})
        self.assertEqual([row["ticker"] for row in rows], ["OLD", "BOND", "YOUNG", "TODAY"])
        self.assertEqual(coverage, {"source": "거래소 공식 상장목록", "listed": 5})
        self.assertTrue(all(row["comparison_only"] and row["asset_type"] == "ETF" and row["market"] == "US" for row in rows))
        old, bond, young, today = rows
        self.assertEqual((old["initial_adjusted_price"], old["latest_adjusted_price"], old["cumulative_return"]), (10.0, 40.0, 300.0))
        self.assertEqual((old["price_end_date"], old["price_reference_status"], old["mcap"]), ("2026-12-24", "matched", 2.9))
        self.assertEqual((bond["bond_etf"], bond["area_text"], bond["management_style"], bond["issuer"]),
                         (True, "채권·초단기", "Active", "Issuer"))
        self.assertIsNone(old["area_text"])
        self.assertIn("NoHistory", today["history_error"])
        self.assertIsNone(today.get("latest_adjusted_price"))
        self.assertEqual(today["url"], "https://finance.yahoo.com/quote/TODAY/")
        # Nothing is dropped between collection, date audit and the displayed table.
        proof = synchronize_etf_market_dates([], [], INFO, comparison_etfs=rows)
        self.assertEqual(proof["status_counts"], {"market_close": 3, "latest_available": 0, "unavailable": 1})
        info = build_etf_info([], [], rows)
        self.assertEqual([(row["ticker"], comparison_group(row)) for row in info["rows"]],
                         [("OLD", 0), ("BOND", 0), ("YOUNG", 1), ("TODAY", 2)])

    def test_prices_after_the_report_date_are_not_used(self):
        history = closes(date(2020, 1, 2), 10.0, 20.0, last=date(2026, 12, 28))
        rows, _ = self.collect({"FUND": history}, quotes={})
        expected = history[1][history[0].index(LAST)]
        self.assertEqual((rows[0]["price_end_date"], rows[0]["latest_adjusted_price"]), ("2026-12-24", expected))
        self.assertEqual(rows[0]["price_reference_status"], "unverified")

    def test_a_new_listing_unknown_to_the_provider_is_priced_from_labelled_naver_closes(self):
        quote = {"name": "NEW", "url": "https://m.stock.naver.com/worldstock/etf/NEW.K", "market_value_usd": 1e6,
                 "close": 26.0, "close_date": LAST.isoformat()}
        rows, _ = self.collect({"NEW": NoHistory("fewer than two dated closes")}, quotes={"NEW": quote},
                               independent={date(2026, 12, 22): 25.0, date(2026, 12, 23): 25.5, LAST: 26.0})
        proof = synchronize_etf_market_dates([], [], INFO, comparison_etfs=rows)["etfs"][0]
        self.assertEqual((proof["price_start_date"], proof["initial_adjusted_price"], proof["latest_adjusted_price"]), ("2026-12-22", 25.0, 26.0))
        self.assertEqual((proof["price_basis"], proof["price_currency"], proof["date_status"]), ("네이버 차트 종가·배당조정 미확인", "USD", "market_close"))
        self.assertEqual(proof["price_reference_status"], "unverified")  # The same source is no second opinion.
        self.assertIn("네이버 종가(배당조정 미확인)", price_title(rows[0]))

    def test_a_late_provider_day_is_shown_as_the_earlier_date_without_another_request(self):
        rows, _ = self.collect({"FUND": closes(date(2020, 1, 2), 10.0, 20.0, last=date(2026, 12, 23))})
        with patch("src.main.yf.Ticker") as ticker, patch("src.main._refresh_etf_market_history") as refresh:
            proof = synchronize_etf_market_dates([], [], INFO, comparison_etfs=rows)
            ticker.assert_not_called()
            refresh.assert_not_called()
        self.assertEqual((proof["etfs"][0]["date_status"], proof["etfs"][0]["price_end_date"]), ("latest_available", "2026-12-23"))

    def test_a_different_same_day_close_marks_the_quote_as_contradicted(self):
        history = closes(date(2020, 1, 2), 10.0, 20.0)
        for close, day, status in ((20.0, "2026-12-24", "matched"), (20.3, "2026-12-24", "unverified"),
                                   (30.0, "2026-12-24", "mismatch"), (30.0, "2026-12-23", "unverified")):
            quote = {"name": "F", "url": "https://m.stock.naver.com/worldstock/etf/FUND", "market_value_usd": None, "close": close, "close_date": day}
            with self.subTest(close=close, day=day):
                self.assertEqual(self.collect({"FUND": history}, quotes={"FUND": quote})[0][0]["price_reference_status"], status)

    def test_comparison_funds_never_enter_the_ath_tables(self):
        rows, _ = self.collect({"PEAK": closes(date(2020, 1, 2), 10.0, 20.0)})
        major = dict(rows[0], ticker="MAJOR", comparison_only=False, gap=round((20.0 / 20.2 - 1) * 100, 2), price=20.0, ath_price=20.2,
                     ath_date="2026-12-01", ath_start_date="2020-01-02", ath_end_date="2026-12-24", ath_price_basis="원종가")
        extra = dict(major, ticker="PEAK", comparison_only=True)
        self.assertEqual([row["ticker"] for row in _current_ath_rows([], [major, extra], "US", LAST)], ["MAJOR"])


class GuardedReportTests(unittest.TestCase):
    def test_a_failed_complete_list_still_reports_the_major_funds_and_says_so(self):
        data = sample_data()
        majors = data["etf_info"]["rows"][:4]
        us, kr = ([row for row in majors if (row["market"] == "US") == wanted] for wanted in (True, False))

        def collect_us(usd_krw, comparison, **kwargs):
            comparison.extend(majors)
            return us
        previous = os.getcwd()
        with tempfile.TemporaryDirectory() as directory, ExitStack() as patches:
            os.chdir(directory)
            patches.callback(os.chdir, previous)
            for name, value in {"get_trading_info": data["info"], "get_usd_krw": data["usd_krw"], "get_kr_ath": kr,
                                "get_market_indices": data["indices"], "load_snapshots": {"US": {}, "KR": {}}, "compute_new_tickers": []}.items():
                patches.enter_context(patch("src.main." + name, return_value=value))
            patches.enter_context(patch("src.main.get_us_ath", side_effect=collect_us))
            patches.enter_context(patch("src.main.get_us_etf_comparison", side_effect=RuntimeError("both lists are offline")))
            patches.enter_context(patch("src.main.synchronize_etf_market_dates"))
            send = patches.enter_context(patch("src.main.send_email"))
            with self.assertLogs("src.main", "ERROR") as logs:
                main(prepare_only=True)
            self.assertIn("both lists are offline", "\n".join(logs.output))
            body = Path("work/email-body.html").read_text(encoding="utf-8")
            manifest = json.loads(Path("work/report-manifest.json").read_text(encoding="utf-8"))
            proof = json.loads(Path("work/market-date-proof.json").read_text(encoding="utf-8"))
            self.assertIn("오늘은 미국 전체 목록을 받지 못해 주요 미국 ETF만 표시합니다", body)
            self.assertCountEqual(manifest["etf"], [row["ticker"] for row in majors])
            self.assertEqual(validate_etf_date_proof(body, manifest, proof), proof["market_dates"])
            # Preparing never delivers, and delivery refuses a body without its browser proof.
            with self.assertRaises(FileNotFoundError):
                send_prepared()
            send.assert_not_called()
            os.chdir(previous)

    def test_audit_rejects_a_comparison_fund_listed_twice(self):
        row = sample_data()["etf_info"]["rows"][0]
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            validate_etf_market_dates([], [], sample_data()["info"], [row, dict(row)])


if __name__ == "__main__":
    unittest.main()
