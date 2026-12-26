"""Complete US ETF inventory and price-history rules, without any network access."""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from src import us_etf_market as market

HEADER = "Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\n"
FOOTER = "File Creation Time: 1226202612:03|||||||\n"
DIRECTORY = (HEADER + "AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N\n"
             "QQQ|Invesco QQQ Trust, Series 1|G|N|N|100|Y|N\n"
             "ZTEST|NASDAQ TEST ETF|G|Y|N|100|Y|N\n" + FOOTER)


def answer(status=200, text="", data=None):
    return SimpleNamespace(status_code=status, text=text, json=lambda: data)


def weekdays(count, start=date(2024, 1, 2)):
    days, day = [], start
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def chart(observations, *, events=None, currency="USD", offset=-18000):
    stamp = [int(datetime(day.year, day.month, day.day, 14, 30, tzinfo=timezone.utc).timestamp()) for day, _, _ in observations]
    return {"chart": {"error": None, "result": [{
        "meta": {"currency": currency, "gmtoffset": offset}, "timestamp": stamp, "events": events or {},
        "indicators": {"quote": [{"close": [raw for _, _, raw in observations]}],
                       "adjclose": [{"adjclose": [adjusted for _, adjusted, _ in observations]}]}}]}}


class UniverseTests(unittest.TestCase):
    def test_directory_keeps_every_listed_etf_and_no_test_issue_or_stock(self):
        self.assertEqual(market.parse_symbol_directory(DIRECTORY, "Symbol"), {"QQQ": "Invesco QQQ Trust, Series 1"})

    def test_error_page_truncated_or_malformed_directory_is_never_read_as_a_shorter_market(self):
        for text in ("<html>Service unavailable</html>", "", DIRECTORY.replace(FOOTER, ""), DIRECTORY.replace("QQQ|", "QQQ")):
            with self.subTest(text=text[:20]), self.assertRaises(ValueError):
                market.parse_symbol_directory(text, "Symbol")

    def test_official_list_retries_and_rejects_an_implausibly_small_market(self):
        other = DIRECTORY.replace("Symbol|", "ACT Symbol|", 1).replace("QQQ|Invesco QQQ Trust, Series 1", "SPY|SPDR S&P 500")
        with patch("src.us_etf_market.time.sleep"), patch.object(market, "MINIMUM_UNIVERSE", 2), \
                patch("src.us_etf_market.requests.get", side_effect=[answer(503), answer(text=DIRECTORY), answer(text=other)]) as get:
            self.assertEqual(sorted(market.official_us_etfs()), ["QQQ", "SPY"])
        self.assertEqual(get.call_count, 3)
        with patch("src.us_etf_market.requests.get", side_effect=[answer(text=DIRECTORY), answer(text=other)]), \
                self.assertRaisesRegex(RuntimeError, "incomplete"):
            market.official_us_etfs()

    @staticmethod
    def naver_row(symbol, **changes):
        return {"symbolCode": symbol, "nationType": "USA", "stockNameEng": symbol + " Fund", "marketValueRaw": "1500000000",
                "closePrice": "1,234.56", "localTradedAt": "2026-12-24T16:00:00-05:00",
                "endUrl": f"https://m.stock.naver.com/worldstock/etf/{symbol}.O", **changes}

    def test_naver_row_supplies_link_market_value_and_dated_close(self):
        self.assertEqual(market.parse_naver_etf(self.naver_row("QQQ")),
                         ("QQQ", {"name": "QQQ Fund", "url": "https://m.stock.naver.com/worldstock/etf/QQQ.O",
                                  "market_value_usd": 1.5e9, "close": 1234.56, "close_date": "2026-12-24"}))
        self.assertIsNone(market.parse_naver_etf(self.naver_row("QQQ", marketValueRaw="-"))[1]["market_value_usd"])
        for change in ({"nationType": "JPN"}, {"endUrl": "https://example.test/QQQ"}, {"endUrl": None}, {"symbolCode": ""}):
            with self.subTest(change=change):
                self.assertIsNone(market.parse_naver_etf(self.naver_row("QQQ", **change)))

    def test_every_naver_page_is_required(self):
        rows = [self.naver_row("E%03d" % number) for number in range(150)]

        def get(url, **kwargs):
            page = int(url.split("page=")[1].split("&")[0])
            return answer(data={"totalCount": 150, "etfs": rows[(page - 1) * 60:page * 60]})
        with patch.object(market, "MINIMUM_UNIVERSE", 150), patch("src.us_etf_market.time.sleep"):
            with patch("src.us_etf_market.requests.get", side_effect=get):
                self.assertEqual(len(market.naver_us_etfs()), 150)
            with patch("src.us_etf_market.requests.get", side_effect=lambda url, **kwargs: answer(500) if "page=3&" in url else get(url)), \
                    self.assertRaisesRegex(RuntimeError, "3쪽"):
                market.naver_us_etfs()

    def test_universe_prefers_the_exchange_and_falls_back_visibly(self):
        quotes = {"QQQ": {"name": "Naver QQQ"}}
        failure = RuntimeError("offline")
        with patch.object(market, "naver_us_etfs", return_value=quotes), patch.object(market, "official_us_etfs", return_value={"SPY": "S"}):
            self.assertEqual(market.us_etf_universe(), ({"SPY": "S"}, quotes, "거래소 공식 상장목록"))
        with patch.object(market, "official_us_etfs", side_effect=failure):
            with patch.object(market, "naver_us_etfs", return_value=quotes):
                self.assertEqual(market.us_etf_universe(), ({"QQQ": "Naver QQQ"}, quotes, "네이버 미국 ETF 목록"))
            with patch.object(market, "naver_us_etfs", side_effect=failure):
                with patch.object(market, "last_saved_us_etfs", return_value={"VTI": "V"}):
                    self.assertEqual(market.us_etf_universe(), ({"VTI": "V"}, {}, "직전 저장 목록"))
                with patch.object(market, "last_saved_us_etfs", return_value={}), self.assertRaisesRegex(RuntimeError, "모두"):
                    market.us_etf_universe()

    def test_saved_names_are_used_only_when_they_describe_the_whole_market(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, "names.json")
            path.write_text(json.dumps({"funds": {"QQQ": ["Invesco QQQ"], "NEW": [None]}}), encoding="utf-8")
            self.assertEqual(market.last_saved_us_etfs(path), {})
            with patch.object(market, "MINIMUM_UNIVERSE", 2):
                self.assertEqual(market.last_saved_us_etfs(path), {"QQQ": "Invesco QQQ", "NEW": "NEW"})
            path.write_text("{", encoding="utf-8")
            self.assertEqual(market.last_saved_us_etfs(path), {})

    def test_display_name_skips_share_class_wording_and_lost_characters(self):
        for official, recorded, listed, expected in (
                ("Vanguard  S&P 500 ETF", "Other", "Third", "Vanguard S&P 500 ETF"),
                ("Common Shares of Beneficial Interest", "Real Fund ETF", "Third", "Real Fund ETF"),
                ("Fund? Name", None, "Listed Fund", "Listed Fund"), ("ABC", "ABC", None, "ABC"), (None, None, None, "ABC")):
            with self.subTest(official=official):
                self.assertEqual(market.display_name("ABC", official, recorded, listed), expected)


class ChartTests(unittest.TestCase):
    def test_dates_use_the_exchange_day_and_the_last_quote_of_a_day_wins(self):
        days = weekdays(2)
        dates, adjusted, raw = market.parse_chart(chart([(days[0], 9.0, 10.0), (days[1], 10.5, 11.0), (days[1], 11.2, 11.5)]))
        self.assertEqual((dates, adjusted, raw), (days, [9.0, 11.2], [10.0, 11.5]))

    def test_untraded_zero_and_empty_quotes_are_not_prices(self):
        days = weekdays(4)
        dates, _, raw = market.parse_chart(chart([(days[0], 10, 10), (days[1], 0, 0), (days[2], None, None), (days[3], 11, 11)]))
        self.assertEqual((dates, raw), ([days[0], days[3]], [10, 11]))

    def test_missing_series_is_final_while_malformed_prices_are_errors(self):
        days = weekdays(2)
        for payload in ({"chart": {"error": {"description": "No data found"}, "result": None}}, {"chart": {"error": None, "result": []}},
                        chart([]), chart([(days[0], 10, 10)])):
            with self.assertRaises(market.NoHistory):
                market.parse_chart(payload)
        for payload in ({}, chart([(days[0], 11, 10), (days[1], 10, 10)]), chart([(days[0], -1, 10), (days[1], 10, 10)]),
                        chart([(days[0], 10, 10), (days[1], 10, 10)], currency="CAD")):
            with self.assertRaises(ValueError):
                market.parse_chart(payload)

    def test_adjustment_scale_may_jump_only_on_a_recorded_action(self):
        days = weekdays(3)
        observations = [(days[0], 5.0, 10.0), (days[1], 10.0, 10.0), (days[2], 10.1, 10.1)]
        with self.assertRaisesRegex(ValueError, "mixed"):
            market.parse_chart(chart(observations))
        stamp = int(datetime(days[1].year, days[1].month, days[1].day, 14, 30, tzinfo=timezone.utc).timestamp())
        dates, _, _ = market.parse_chart(chart(observations, events={"splits": {str(stamp): {"date": stamp}}}))
        self.assertEqual(dates, days)


class HistoryReviewTests(unittest.TestCase):
    """Synthetic daily closes that differ from an independent series in one way at a time."""
    def setUp(self):
        self.days = weekdays(400)
        self.true = [20 * 1.001 ** index * (1.004 if index % 2 else 1) for index in range(400)]

    def review(self, prices, reference="true"):
        self.asked = []
        closes = dict(zip(self.days, self.true)) if reference == "true" else reference

        def answer_window(start, end):
            self.asked.append((start, end))
            return None if closes is None else {day: price for day, price in closes.items() if start <= day <= end}
        return market.review_history(self.days, prices, list(prices), answer_window)

    def test_ordinary_volatility_needs_no_second_source(self):
        dates, adjusted, _, notes = self.review(self.true)
        self.assertEqual((dates, adjusted, notes, self.asked), (self.days, self.true, [], []))

    def test_a_move_recorded_by_both_sources_is_kept(self):
        self.true = [price * (.3 if index >= 200 else 1) for index, price in enumerate(self.true)]
        dates, adjusted, _, notes = self.review(self.true)
        self.assertEqual((dates, adjusted, notes), (self.days, self.true, []))
        self.assertTrue(self.asked)

    def test_a_short_run_of_wrong_closes_is_treated_as_missing(self):
        prices = [price * (8 if 200 <= index < 203 else 1) for index, price in enumerate(self.true)]
        dates, adjusted, _, notes = self.review(prices)
        self.assertEqual(dates, self.days[:200] + self.days[203:])
        self.assertEqual(adjusted, self.true[:200] + self.true[203:])
        self.assertIn("오류 시세 3일 제외", notes[0])

    def test_quotes_from_before_the_listing_belong_to_another_security(self):
        prices = [3.0] * 5 + self.true[5:]
        dates, adjusted, _, notes = self.review(prices, dict(zip(self.days[5:], self.true[5:])))
        self.assertEqual((dates[0], adjusted[0]), (self.days[5], self.true[5]))
        self.assertIn("상장 전 시세 제외", notes[0])

    def test_a_lasting_scale_difference_makes_the_series_unusable(self):
        # An unrecorded 10:1 reverse split would otherwise report a tenfold gain.
        prices = [price * (10 if index >= 200 else 1) for index, price in enumerate(self.true)]
        with self.assertRaises(market.ContradictedHistory):
            self.review(prices)

    def test_without_a_second_source_only_extreme_moves_end_the_history(self):
        doubled = [price * (2 if index >= 200 else 1) for index, price in enumerate(self.true)]
        self.assertEqual(self.review(doubled, None)[0], self.days)
        extreme = [price * (5 if index >= 200 else 1) for index, price in enumerate(self.true)]
        dates, _, _, notes = self.review(extreme, None)
        self.assertEqual(dates, self.days[200:])
        self.assertIn("이전 시세 확인 불가", notes[0])

    def test_an_exclusion_never_leaves_a_single_price(self):
        self.days, prices = self.days[:4], [1.0, 1.0, 1.0, 20.0]
        with self.assertRaises(market.NoHistory):
            self.review(prices, None)


class SecondSourceTests(unittest.TestCase):
    """Which source supplies a fund's history when the provider's own one cannot be used."""
    def setUp(self):
        self.days = weekdays(200)
        self.true = [20 * 1.001 ** index * (1.004 if index % 2 else 1) for index in range(200)]
        self.split = [price * (10 if index >= 100 else 1) for index, price in enumerate(self.true)]  # Not recorded.

    def choose(self, provider, independent):
        self.asked = []

        def reference(start, end):
            self.asked.append((start, end))
            return None if independent is None else {day: price for day, price in zip(self.days, independent) if start <= day <= end}
        days = self.days if provider else []
        return market.usable_history(days, list(provider), list(provider), reference, self.days[-1])

    def test_a_sound_provider_history_keeps_its_adjusted_prices(self):
        dates, adjusted, _, notes, basis = self.choose(self.true, self.split)
        self.assertEqual((dates, adjusted, notes, basis, self.asked), (self.days, self.true, [], market.PRICE_BASIS, []))

    def test_a_new_listing_the_provider_does_not_know_uses_every_independent_close(self):
        dates, adjusted, raw, notes, basis = self.choose([], self.true)
        self.assertEqual((dates, adjusted, raw, basis), (self.days, self.true, self.true, market.CLOSE_BASIS))
        self.assertEqual(notes, ["네이버 종가로 계산 · Yahoo 일별 이력 없음"])
        self.assertEqual(self.asked, [(market.REFERENCE_START, self.days[-1])])

    def test_a_wrong_split_of_the_provider_is_replaced_and_never_rescaled(self):
        crash = [price * (.4 if index >= 150 else 1) for index, price in enumerate(self.true)]
        wrong = [price * (10 if index >= 100 else 1) for index, price in enumerate(crash)]
        dates, adjusted, _, _, basis = self.choose(wrong, crash)  # Both sources recorded the crash.
        self.assertEqual((dates, adjusted, basis), (self.days, crash, market.CLOSE_BASIS))

    def test_a_move_only_the_independent_closes_show_leaves_the_fund_unpriced(self):
        later = [price * (3 if index >= 160 else 1) for index, price in enumerate(self.true)]
        with self.assertRaisesRegex(market.ContradictedHistory, "독립 시세와 불일치"):
            self.choose(self.split, later)
        with self.assertRaises(market.NoHistory):
            self.choose([], self.split)

    def test_a_fund_older_than_the_independent_closes_is_never_given_a_later_beginning(self):
        for first, usable in ((market.REFERENCE_FIRST_DAY, False), (date(2010, 7, 12), True)):
            closes = {first + timedelta(days=index): 20 + index for index in range(5)}
            with self.subTest(first=first):
                if usable:
                    self.assertEqual(market.independent_history(closes, {})[0][0], first)
                else:
                    with self.assertRaisesRegex(market.NoHistory, "older than"):
                        market.independent_history(closes, {})

    def test_without_an_independent_answer_the_original_reason_remains(self):
        with self.assertRaises(market.NoHistory):
            self.choose([], None)
        with self.assertRaises(market.NoHistory):
            self.choose([], self.true[:1])


class CollectionTests(unittest.TestCase):
    def test_only_unanswered_symbols_are_retried_and_every_failure_keeps_its_reason(self):
        calls = []

        def client(symbol, attempt):
            calls.append((symbol, attempt))
            if symbol in ("GONE", "NEW"):
                raise market.NoHistory("no data")
            if symbol == "SLOW" and attempt == 0 or symbol == "DOWN":
                raise RuntimeError("HTTP 500")
            return [date(2026, 1, 2), date(2026, 1, 5)], [1.0, 2.0], [1.0, 2.0]

        def summarize(symbol, dates, adjusted, raw):
            if symbol == "WRONG":
                raise market.ContradictedHistory("2026-01-05 불일치")
            if symbol == "GONE":
                raise market.NoHistory("unknown everywhere")
            return adjusted[-1] if dates else "another source"
        with patch("src.us_etf_market.time.sleep"):
            results, failures = market.collect_histories(["GOOD", "SLOW", "GONE", "NEW", "DOWN", "WRONG", "GOOD"], summarize,
                                                         workers=2, attempts=3, client=client)
        self.assertEqual(results, {"GOOD": 2.0, "SLOW": 2.0, "NEW": "another source"})
        self.assertEqual({symbol: reason.split(" ")[0] for symbol, reason in failures.items()},
                         {"GONE": "NoHistory:", "DOWN": "RuntimeError:", "WRONG": "ContradictedHistory:"})
        self.assertIn("no data", failures["GONE"])
        self.assertEqual({symbol: sum(name == symbol for name, _ in calls) for symbol, _ in calls},
                         {"GOOD": 1, "SLOW": 2, "GONE": 1, "NEW": 1, "DOWN": 3, "WRONG": 1})

    def test_an_exhausted_time_budget_reports_every_symbol_without_a_price(self):
        with patch("src.us_etf_market.time.sleep"):
            results, failures = market.collect_histories(["A", "B"], lambda *args: 1, budget_seconds=-1, client=lambda *args: ())
        self.assertEqual(results, {})
        self.assertEqual(set(failures), {"A", "B"})

    def test_a_rate_limit_pauses_every_worker_before_the_next_request(self):
        client = market.ChartClient()
        client.local.session = SimpleNamespace(get=lambda *args, **kwargs: answer(429))
        with self.assertRaisesRegex(RuntimeError, "rate limited"):
            client("QQQ", 1)
        self.assertEqual(client.throttled, 1)
        client.local.session = SimpleNamespace(get=lambda *args, **kwargs: answer(404, data={"chart": {"error": {"description": "delisted"}}}))
        with patch("src.us_etf_market.time.sleep") as sleep, self.assertRaisesRegex(market.NoHistory, "delisted"):
            client("QQQ", 0)
        self.assertGreater(sleep.call_args.args[0], 5)

    def test_independent_closes_are_dated_and_an_outage_is_not_an_empty_history(self):
        reference = market.NaverCloses()
        rows = [{"localDate": "20261223", "closePrice": 10.5}, {"localDate": "20261224", "closePrice": 0}, {"localDate": "", "closePrice": 3},
                {"localDate": "20261228", "closePrice": 11}]  # A close after the requested window is never used.
        reference.local.session = SimpleNamespace(get=lambda *args, **kwargs: answer(data=rows))
        window = (date(2026, 12, 1), date(2026, 12, 24))
        url = "https://m.stock.naver.com/worldstock/etf/QQQ.O"
        self.assertEqual(reference(url, *window), {date(2026, 12, 23): 10.5})
        reference.local.session = SimpleNamespace(get=lambda *args, **kwargs: answer(500))
        with patch("src.us_etf_market.time.sleep"):
            self.assertIsNone(reference(url, *window))
        self.assertEqual((reference.requests, reference.unanswered), (2, 1))


if __name__ == "__main__":
    unittest.main()
