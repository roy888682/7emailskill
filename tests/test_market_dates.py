"""ETF market-date integrity before calculation, preparation, and SMTP."""
import copy
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from src.main import (_etf_price_performance, build_etf_info, main,
                      get_trading_info, synchronize_etf_market_dates, validate_etf_market_dates)


def market_info(us_day="2026-10-28", kr_day="2026-10-28"):
    return {"us_last": date.fromisoformat(us_day), "kr_last": date.fromisoformat(kr_day),
            "us_last_str": us_day, "kr_last_str": kr_day,
            "us_holiday": False, "kr_holiday": False,
            "us_holiday_msg": "", "kr_holiday_msg": ""}


def etf(ticker="QQQM", market="US", end="2026-10-28", latest=260.0):
    item = {"ticker": ticker, "asset_type": "ETF", "market": market,
            "name": ticker, "inception": "2020-10-13", "mcap": 1.0,
            "price": latest, "gap": -1.0, "change": 1.0,
            "index": ["NASDAQ" if market == "US" else "KOSPI"],
            "url": "https://example.test/" + ticker}
    item.update(_etf_price_performance(
        [date(2020, 10, 13), date.fromisoformat(end)], [100.0, latest],
        price_basis="Yahoo 제공 수정주가(auto_adjust)",
        price_currency="USD" if market == "US" else "KRW"))
    return item


def yahoo_history(days, prices):
    return pd.DataFrame({"Close": prices, "Adj Close": prices}, index=pd.to_datetime(days))


class MarketDateValidationTests(unittest.TestCase):
    def test_comparison_only_fund_is_audited_without_being_inserted_into_ath(self):
        ath = etf("QQQM")
        comparison_only = etf("TQQQ")
        comparison_only["gap"] = -28.6
        us, pool = [ath], [ath, comparison_only]
        before = copy.deepcopy((us, pool))
        proof = validate_etf_market_dates(us, [], market_info(), pool)
        self.assertEqual((us, pool), before)
        self.assertEqual(proof["comparison_universe"], ["US:QQQM", "US:TQQQ"])
        self.assertEqual(proof["counts"], {"US": 2, "KR": 0})
        tqqq = next(row for row in proof["etfs"] if row["ticker"] == "TQQQ")
        self.assertFalse(tqqq["in_ath_report"])
        self.assertTrue(tqqq["in_comparison_universe"])
        self.assertEqual(tqqq["management_style"], "Passive")

    def test_independent_comparison_inventory_beyond_old_limit_is_displayed_and_checked(self):
        pool = [etf(f"EXAMPLE{index}") for index in range(325)]
        self.assertEqual(len(build_etf_info([], [], pool)["rows"]), 325)
        pool[-1]["price_end_date"] = "2026-10-29"
        with self.assertRaises(RuntimeError):
            validate_etf_market_dates([], [], market_info(), pool)

    def test_two_separate_objects_cannot_claim_the_same_shared_candidate(self):
        ath = etf()
        with self.assertRaisesRegex(RuntimeError, "same ETF candidate object"):
            validate_etf_market_dates([ath], [], market_info(), [copy.deepcopy(ath)])

    def test_period_evidence_is_bound_to_actual_dates_prices_and_cumulative_formula(self):
        item = etf()
        item.update(_etf_price_performance(
            [date(2020, 10, 13), date(2023, 10, 27), date(2024, 10, 25),
             date(2025, 12, 31), date(2026, 10, 28)],
            [100, 150, 175, 200, 260], price_basis="Yahoo 제공 수정주가(auto_adjust)", price_currency="USD"))
        record = validate_etf_market_dates([item], [], market_info())["etfs"][0]
        self.assertEqual(record["return_ytd"], 30.0)
        self.assertEqual(record["return2y"], 48.6)
        self.assertEqual(record["period_returns"]["2y"]["target_date"], "2024-10-28")
        self.assertEqual(record["period_returns"]["2y"]["start_date"], "2024-10-25")
        self.assertEqual(record["return3y"], 73.3)
        self.assertEqual(record["period_returns"]["3y"]["start_date"], "2023-10-27")
        mutations = [
            lambda row: row.update(return3y=20.1),  # Prior annualized display cannot pass.
            lambda row: row["period_returns"]["3y"].update(return_pct=20.1),
            lambda row: row["period_returns"]["3y"].update(end_price=261),
            lambda row: row["period_returns"]["3y"].update(end_date="2026-10-27"),
            lambda row: row["period_returns"]["3y"].update(target_date="2023-10-29"),
            lambda row: row["period_returns"]["3y"].update(start_date="2023-10-29"),
            lambda row: row.update(return2y=21.9),  # A two-year CAGR is not the cumulative return.
            lambda row: row["period_returns"]["2y"].update(target_date="2021-10-28"),
            lambda row: row["period_returns"].pop("ytd"),
            lambda row: row.update(return10y=0.0),
        ]
        for mutation in mutations:
            changed = copy.deepcopy(item)
            mutation(changed)
            with self.subTest(changed=changed), self.assertRaises(RuntimeError):
                validate_etf_market_dates([changed], [], market_info())

    def test_market_anchors_exclude_today_partial_quotes_and_respect_korean_holiday(self):
        histories = {"SPY": yahoo_history(["2026-10-27", "2026-10-28", "2026-10-29"], [100, 101, 999]),
                     "005930.KS": yahoo_history(["2026-10-26", "2026-10-27", "2026-10-29"], [100, 101, 999])}
        with patch("src.main.datetime") as clock, patch("src.main.yf.Ticker") as ticker:
            clock.now.return_value = datetime(2026, 10, 29, 12, 0)
            ticker.side_effect = lambda symbol: SimpleNamespace(history=lambda **kwargs: histories[symbol])
            info = get_trading_info()
        self.assertEqual(info["expected"], date(2026, 10, 28))
        self.assertEqual(info["us_last"], date(2026, 10, 28))
        self.assertEqual(info["kr_last"], date(2026, 10, 27))
        self.assertFalse(info["us_holiday"])
        self.assertTrue(info["kr_holiday"])

    def test_each_market_uses_its_own_trading_calendar_without_mutating_candidates(self):
        us = [etf(end="2026-10-28")]
        kr = [etf("123456", "KOSPI", end="2026-10-27")]
        before = copy.deepcopy((us, kr))
        proof = validate_etf_market_dates(us, kr, market_info(kr_day="2026-10-27"))
        self.assertIsInstance(proof, dict)
        self.assertEqual((us, kr), before)

    def test_latest_available_price_date_is_truthfully_audited_without_forward_dating(self):
        item = etf(end="2026-10-27", latest=254.5)
        before = copy.deepcopy(item)
        proof = validate_etf_market_dates([item], [], market_info())
        record = proof["etfs"][0]
        self.assertEqual(proof["version"], 3)
        self.assertEqual(record["date_status"], "latest_available")
        self.assertEqual(record["requested_market_date"], "2026-10-28")
        self.assertEqual(record["return_as_of"], "2026-10-27")
        self.assertEqual(record["price_end_date"], "2026-10-27")
        self.assertEqual(record["lifetime_years"], 2205 / 365.25)
        self.assertEqual(item, before)

    def test_missing_invalid_and_future_observation_dates_are_rejected(self):
        for value in (None, "2026-02-30", "not-a-date", "2026-10-29"):
            with self.subTest(price_end_date=value):
                item = etf()
                item["price_end_date"] = value
                item["last_date"] = value
                with self.assertRaises(RuntimeError):
                    validate_etf_market_dates([item], [], market_info())

    def test_copying_the_requested_date_over_an_older_observation_is_rejected(self):
        item = etf(end="2026-10-27")
        item["price_end_date"] = "2026-10-28"
        with self.assertRaises(RuntimeError):
            validate_etf_market_dates([item], [], market_info())

    def test_past_date_status_does_not_excuse_invalid_prices_or_false_metadata(self):
        for changed in ({"initial_adjusted_price":0}, {"latest_adjusted_price":float("nan")},
                        {"price_basis":None}, {"price_currency":"KRW"},
                        {"return_as_of":"2026-10-28"}, {"date_status":"market_close"},
                        {"requested_market_date":"2026-10-29"}):
            with self.subTest(changed=changed):
                item = dict(etf(end="2026-10-27"), date_status="latest_available",
                            requested_market_date="2026-10-28", return_as_of="2026-10-27")
                item.update(changed)
                with self.assertRaises(RuntimeError):
                    validate_etf_market_dates([item], [], market_info())

    def test_lowest_ranked_candidate_is_displayed_and_checked(self):
        candidates = [etf("ETF%03d" % index, latest=1000.0-index) for index in range(301)]
        stale = etf("STALE_LOWEST", end="2026-10-27", latest=100.01)
        candidates.append(stale)
        self.assertEqual(build_etf_info(candidates, [])["rows"][-1]["ticker"], stale["ticker"])
        proof = validate_etf_market_dates(candidates, [], market_info())
        self.assertEqual(len(proof["etfs"]), 302)
        audited = next(row for row in proof["etfs"] if row["ticker"] == stale["ticker"])
        self.assertEqual((audited["date_status"], audited["price_end_date"]), ("latest_available", "2026-10-27"))
        stale.update(price_end_date="2026-10-29", last_date="2026-10-29")
        with self.assertRaises(RuntimeError):
            validate_etf_market_dates(candidates, [], market_info())
        self.assertEqual(len(candidates), 302)

    def test_missing_market_date_fails_when_that_market_has_an_etf(self):
        for value in (None, "bad", "2026-02-30"):
            info = market_info()
            info["us_last"] = value
            with self.subTest(market_date=value), self.assertRaises(RuntimeError):
                validate_etf_market_dates([etf()], [], info)


class MarketDateSynchronizationTests(unittest.TestCase):
    def test_comparison_only_quote_is_refetched_and_keeps_its_universe_membership(self):
        item = etf("TQQQ", end="2026-10-27")
        pool = [item]
        with patch("src.main.yf.Ticker") as ticker:
            ticker.return_value.history.return_value = yahoo_history(["2020-10-13", "2026-10-28"], [100, 300])
            proof = synchronize_etf_market_dates([], [], market_info(), attempts=1, comparison_etfs=pool)
        self.assertIs(pool[0], item)
        self.assertEqual(item["price_end_date"], "2026-10-28")
        self.assertEqual(proof["comparison_universe"], ["US:TQQQ"])
        self.assertFalse(proof["etfs"][0]["in_ath_report"])
        self.assertTrue(proof["etfs"][0]["in_comparison_universe"])

    def test_stale_history_is_refetched_and_future_partial_session_is_trimmed(self):
        item = etf(end="2026-10-27", latest=254.5)
        candidates = [item, {"ticker": "STOCK", "asset_type": "주식", "market": "US"}]
        before_ids = [id(row) for row in candidates]
        history = yahoo_history(["2020-10-13", "2026-10-27", "2026-10-28", "2026-10-29"],
                                [100.0, 254.5, 260.0, 999.0])
        with patch("src.main.yf.Ticker") as ticker:
            ticker.return_value.history.return_value = history
            synchronize_etf_market_dates(candidates, [], market_info(), attempts=2)
            self.assertTrue(ticker.return_value.history.called)
            self.assertNotIn("end", ticker.return_value.history.call_args.kwargs)
            self.assertFalse(ticker.return_value.history.call_args.kwargs["auto_adjust"])
        self.assertEqual([id(row) for row in candidates], before_ids)
        self.assertEqual([row["ticker"] for row in candidates], ["QQQM", "STOCK"])
        self.assertEqual(item["price_end_date"], "2026-10-28")
        self.assertEqual(item["last_date"], "2026-10-28")
        self.assertEqual(item["price_start_date"], "2020-10-13")
        self.assertEqual((item["initial_adjusted_price"], item["latest_adjusted_price"]), (100.0, 260.0))
        self.assertEqual(item["cumulative_return"], 160.0)
        self.assertEqual(item["gap"], 0.0)
        self.assertIsInstance(validate_etf_market_dates(candidates, [], market_info()), dict)

    def test_fresh_candidates_do_not_trigger_network_or_alter_calculation(self):
        us, kr = [etf()], [etf("123456", "KOSPI")]
        before = copy.deepcopy((us, kr))
        expected_cagr = build_etf_info(us, kr)["rows"][0]["lifetime_cagr"]
        with patch("src.main.yf.Ticker") as ticker:
            synchronize_etf_market_dates(us, kr, market_info(), attempts=2)
            ticker.assert_not_called()
        for current, original in zip(us + kr, before[0] + before[1]):
            for key, value in original.items():
                self.assertEqual(current[key], value)
        self.assertEqual(build_etf_info(us, kr)["rows"][0]["lifetime_cagr"], expected_cagr)

    def test_two_older_provider_replies_keep_the_newer_existing_history(self):
        item = etf(end="2026-10-27", latest=254.5)
        before = copy.deepcopy(item)
        with patch("src.main.yf.Ticker") as ticker, patch("src.main.time.sleep"):
            ticker.return_value.history.return_value = yahoo_history(["2020-10-13", "2026-10-26"], [100, 200])
            proof = synchronize_etf_market_dates([item], [], market_info(), attempts=2)
            self.assertEqual(ticker.return_value.history.call_count, 2)
        for key, value in before.items():
            self.assertEqual(item[key], value)
        self.assertEqual(proof["etfs"][0]["date_status"], "latest_available")
        self.assertEqual(proof["etfs"][0]["price_end_date"], "2026-10-27")

    def test_korean_naver_history_keeps_its_provider_and_excludes_future_partial_prices(self):
        item = etf("123456", "KOSPI", end="2026-10-27", latest=254.5)
        item["price_basis"] = "네이버 차트 종가·배당조정 미확인"
        dates = [date(2020, 10, 13), date(2026, 10, 27), date(2026, 10, 28), date(2026, 10, 29)]
        with patch("src.main._kr_price_history_dated", return_value=(dates, [100, 254.5, 260, 999])) as naver, \
                patch("src.main.yf.Ticker") as yahoo:
            synchronize_etf_market_dates([], [item], market_info(), attempts=2)
            naver.assert_called_once_with("123456", count=8000)
            yahoo.assert_not_called()
        self.assertEqual((item["price_end_date"], item["latest_adjusted_price"]), ("2026-10-28", 260.0))
        self.assertEqual(item["price_basis"], "네이버 차트 종가·배당조정 미확인")
        self.assertEqual(item["price_currency"], "KRW")

    def test_refetch_cannot_silently_discard_known_initial_history(self):
        item = etf(end="2026-10-27", latest=254.5)
        before = copy.deepcopy(item)
        with patch("src.main.yf.Ticker") as ticker, patch("src.main.time.sleep"):
            ticker.return_value.history.return_value = yahoo_history(["2021-10-13", "2026-10-28"], [100, 260])
            proof = synchronize_etf_market_dates([item], [], market_info(), attempts=2)
            self.assertEqual(ticker.return_value.history.call_count, 2)
        for key, value in before.items():
            self.assertEqual(item[key], value)
        self.assertEqual(proof["etfs"][0]["date_status"], "latest_available")

    def test_dfac_refetch_filters_pre_etf_observations_and_clears_obsolete_mismatch_flag(self):
        item = etf("DFAC", end="2026-10-27", latest=35.0)
        item.update(_etf_price_performance([date(2021, 6, 14), date(2026, 10, 27)], [20, 35],
                                           price_basis="Yahoo 제공 수정주가(auto_adjust)", price_currency="USD"))
        item.update(inception="2026-10-02", price_history_inception_mismatch=True)
        with patch("src.main.yf.Ticker") as ticker:
            ticker.return_value.history.return_value = yahoo_history(["2007-10-04", "2021-06-14", "2026-10-28"],
                                                                    [10, 20, 40])
            synchronize_etf_market_dates([item], [], market_info(), attempts=2)
        self.assertEqual(item["price_start_date"], "2021-06-14")
        self.assertEqual(item["price_end_date"], "2026-10-28")
        self.assertEqual(item["inception"], "2021-06-14")
        self.assertFalse(item.get("price_history_inception_mismatch", False))
        self.assertEqual((item["initial_adjusted_price"], item["latest_adjusted_price"]), (20, 40))
        self.assertIsNotNone(item["return2y"])
        self.assertIsNone(item["return10y"])

    def test_gbtc_refetch_trims_otc_history_and_preserves_distinct_launch_dates(self):
        item = etf("GBTC", end="2026-10-27", latest=59.09)
        item.update(inception="2013-09-25", price_history_inception_mismatch=True)
        with patch("src.main.yf.Ticker") as ticker, patch("src.main.time.sleep"):
            ticker.return_value.history.return_value = yahoo_history(
                ["2015-05-04", "2024-01-10", "2024-01-11", "2026-10-28", "2026-10-29"],
                [.5, 35, 36, 59.09, 999])
            proof = synchronize_etf_market_dates([item], [], market_info(), attempts=2,
                                                 comparison_etfs=[item])
        self.assertEqual(item["inception"], "2024-01-11")
        self.assertEqual(item["price_start_date"], "2024-01-11")
        self.assertEqual(item["price_end_date"], "2026-10-28")
        self.assertEqual((item["initial_adjusted_price"], item["latest_adjusted_price"]), (36.0, 59.09))
        self.assertFalse(item.get("price_history_inception_mismatch", False))
        self.assertIsNone(item["return3y"])
        self.assertEqual([row["ticker"] for row in build_etf_info([], [], [item])["rows"]], ["GBTC"])
        record = next(row for row in proof["etfs"] if row["ticker"] == "GBTC")
        self.assertTrue(record["in_comparison_universe"])
        self.assertEqual(record["trust_inception"], "2013-09-25")
        self.assertEqual(record["public_quotation_date"], "2015-05-04")
        self.assertEqual(record["etf_listing_date"], "2024-01-11")
        self.assertEqual(record["date_status"], "market_close")

    def test_failed_retry_sends_valid_previous_prices_without_dropping_the_candidate(self):
        item = etf(end="2026-10-27", latest=254.5)
        candidates, before = [item], copy.deepcopy(item)
        with (patch("src.main.get_trading_info", return_value=market_info()),
              patch("src.main.get_usd_krw", return_value=1342),
              patch("src.main.get_market_indices", return_value={}),
              patch("src.main.get_us_ath", return_value=candidates),
              patch("src.main.get_kr_ath", return_value=[]),
              patch("src.main.get_us_etf_comparison", return_value=([], {"source": "거래소 공식 상장목록", "listed": 1})),
              patch("src.main.yf.Ticker") as ticker,
              patch("src.main.time.sleep"),
              patch("src.main.send_email") as send,
              patch("src.main.smtplib.SMTP_SSL") as smtp,
              patch("src.main.load_snapshots", return_value={}) as load,
              patch("src.main.save_snapshots") as save):
            ticker.return_value.history.side_effect = RuntimeError("price provider unavailable")
            main()
            self.assertGreaterEqual(ticker.return_value.history.call_count, 2)
            send.assert_called_once()
            smtp.assert_not_called()
            load.assert_called_once()
            save.assert_called_once()
            self.assertIn("26-10-27", send.call_args.args[0])
            self.assertIn("2026-10-27", send.call_args.args[0])
        self.assertEqual(len(candidates), 1)
        self.assertIs(candidates[0], item)
        for key in ("ticker", "price_start_date", "price_end_date", "initial_adjusted_price",
                    "latest_adjusted_price", "cumulative_return"):
            self.assertEqual(item[key], before[key])

    def test_no_usable_history_preserves_candidate_but_never_fabricates_a_return(self):
        item = {"ticker":"NO_HISTORY", "asset_type":"ETF", "market":"US", "name":"No history",
                "price":123.0, "change":1.0, "gap":-2.0, "mcap":1.0}
        candidates = [item]
        with patch("src.main.yf.Ticker") as ticker, patch("src.main.time.sleep"):
            ticker.return_value.history.side_effect = RuntimeError("provider unavailable")
            proof = synchronize_etf_market_dates(candidates, [], market_info(), attempts=2)
        self.assertEqual(len(candidates), 1)
        self.assertIs(candidates[0], item)
        self.assertEqual(proof["etfs"][0]["date_status"], "unavailable")
        for key in ("price", "change", "gap", "return_ytd", "return1y", "return2y", "return3y", "return10y",
                    "cumulative_return", "cumulative_growth", "lifetime_cagr", "lifetime_years",
                    "price_start_date", "price_end_date", "first_date", "last_date", "return_as_of",
                    "initial_adjusted_price", "latest_adjusted_price"):
            self.assertIsNone(item.get(key), key)
        self.assertEqual(item["period_returns"], {key:None for key in ("ytd", "1y", "2y", "3y", "10y")})
        report = build_etf_info(candidates, [])
        self.assertEqual([(row["ticker"], row["date_status"]) for row in report.pop("rows")], [("NO_HISTORY", "unavailable")])
        self.assertEqual(report, {"pool":1, "with_ret":0, "eligible_count":0, "below_minimum_years":0})
        mixed = dict(item, latest_adjusted_price=123.0)
        with self.assertRaises(RuntimeError):
            validate_etf_market_dates([mixed], [], market_info())


if __name__ == "__main__":
    unittest.main()
