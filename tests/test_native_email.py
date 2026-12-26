"""Complete native delivery: every security and field in one directly rendered body."""
import unittest
from unittest.mock import patch

from src import native_email
from src.email_layout import (CSS, RETURN_HEADINGS, STOCK_HEADINGS, inventory, parse_report, render_email,
                              validate_etf_date_proof, validate_inventory)
from src.main import build_etf_info, compose_email_message, validate_etf_market_dates
from tools.preview_email import large_data, manifest_for, render_sample, sample_data


def rows_of(source, table_id):
    """(text, title, class) of every body cell, as delivered to the mail client."""
    doc = parse_report(source) if isinstance(source, str) else source
    return [[(cell.text_content(), cell.get("title"), cell.get("class")) for cell in row.iterfind("td")]
            for row in doc.xpath(f"//table[@id='{table_id}']/tbody/tr")]


def headings_of(source, table_id):
    return [cell.text_content() for cell in parse_report(source).xpath(f"//table[@id='{table_id}']/thead/tr/th")]


class NativeEmailTests(unittest.TestCase):
    def test_recent_and_ath_price_columns_are_exact_in_every_country_table(self):
        data = sample_data()
        for country in ("us", "kr"):
            data[country] = data[country][:1]
            data["new_" + country] = data[country]
            data[country][0].update(price=123.456789, ath_price=150.123456, ath_date="2026-08-21",
                                    ath_start_date="2010-01-04", ath_end_date="2026-10-07",
                                    ath_price_basis="검증용 동일 가격 기준",
                                    gap=round((123.456789 / 150.123456 - 1) * 100, 2))
        source = render_email(**data)
        self.assertEqual(inventory(source), manifest_for(data))
        for table_id in ("us", "kr", "new-us", "new-kr"):
            self.assertEqual(headings_of(source, table_id)[7:10], ["최근가격", "ATH가격", "ATH 괴리율"])
            recent, peak, gap = rows_of(source, table_id)[0][7:10]
            self.assertEqual((recent[0], peak[0]), ("123.46", "150.12") if table_id.endswith("us") else ("123", "150"))
            self.assertIn("정확값 123.456789 · 기준일 2026-10-07", recent[1])
            self.assertIn("정확값 150.123456 · 기준일 2026-08-21", peak[1])
            self.assertIn("조회기간 2010-01-04 → 2026-10-07", peak[1])
            self.assertEqual(gap[0], "-17.8%")

    def test_comparison_only_etf_is_listed_without_entering_the_ath_country_table(self):
        data = sample_data()
        candidate = next(row for row in data["us"] if row.get("asset_type") == "ETF")
        candidate["gap"] = -28.6
        data["us"] = [row for row in data["us"] if row is not candidate]
        data["new_us"] = [row for row in data["us"] if row.get("asset_type") == "ETF"][:2]
        source, manifest = render_email(**data), manifest_for(data)
        proof = validate_etf_market_dates(data["us"], data["kr"], data["info"], comparison_etfs=data["etf_info"]["rows"])
        self.assertNotIn(candidate["ticker"], manifest["us"])
        self.assertIn(candidate["ticker"], manifest["etf"])
        record = next(row for row in proof["etfs"] if (row["country"], row["ticker"]) == ("US", candidate["ticker"]))
        self.assertFalse(record["in_ath_report"])
        self.assertTrue(record["in_comparison_universe"])
        self.assertEqual(validate_etf_date_proof(source, manifest, proof), proof["market_dates"])
        self.assertEqual(inventory(source), manifest)

    def test_earlier_available_prices_show_their_own_date_and_say_so(self):
        data = sample_data()
        data["new_us"] = [row for row in data["us"] if row.get("asset_type") == "ETF"][:2]
        data["new_kr"] = [row for row in data["kr"] if row.get("asset_type") == "ETF"][:2]
        data["info"]["us_last"] = "2026-10-08"
        source, manifest = render_email(**data), manifest_for(data)
        proof = validate_etf_market_dates(data["us"], data["kr"], data["info"])
        self.assertEqual({row["date_status"] for row in proof["etfs"] if row["country"] == "US"}, {"latest_available"})
        # The displayed rows carry the status that the report's own date check assigned.
        for row in data["etf_info"]["rows"]:
            if row["market"] == "US":
                row["date_status"] = "latest_available"
        source = render_email(**data)
        self.assertEqual(validate_etf_date_proof(source, manifest, proof), proof["market_dates"])
        for row, cells in zip(data["etf_info"]["rows"], rows_of(source, "returns")):
            self.assertEqual(len(cells), 19)
            self.assertEqual(cells[14][:2], ("26-10-07", "2026-10-07" + (" · 이전 가능 시세일" if row["market"] == "US" else "")))

    def test_only_subunit_initial_prices_are_red(self):
        data = sample_data()
        cases = ((.2051851749420166, "0.21", True), (.999, "1.00", True),
                 (.9999999999996, "1.00", True), (1.0, "1", False),
                 (1.999, "1", False), (None, "-", False))
        for row, (initial, _, _) in zip(data["etf_info"]["rows"], cases):
            row.update(initial_adjusted_price=initial, latest_adjusted_price=.5)
        source = render_email(**data)
        self.assertIn(".data-table .r{color:#c23932}", CSS)
        for cells, (initial, text, red) in zip(rows_of(source, "returns"), cases):
            self.assertEqual((cells[15][0], cells[15][2]), (text, "r" if red else None))
            self.assertEqual((cells[16][0], cells[16][2]), ("0", None))
            if initial:
                self.assertTrue(cells[15][1].startswith(format(initial, ".12g") + " "))

    def test_long_ticker_stays_complete_in_the_bold_third_column(self):
        data = sample_data()
        data["us"][0]["ticker"] = "USLONGTICKER0000"
        data["kr"][0]["ticker"] = "KRLONGTICKER0000"
        data["etf_info"]["rows"][0]["ticker"] = "COMPARISONONLY0000"
        data["new_us"], data["new_kr"] = data["us"][:1], data["kr"][:1]
        source, manifest = render_email(**data), manifest_for(data)
        self.assertEqual(inventory(source), manifest)
        for table_id, ticker in (("returns", "COMPARISONONLY0000"), ("us", "USLONGTICKER0000"), ("new-us", "USLONGTICKER0000"),
                                 ("kr", "KRLONGTICKER0000"), ("new-kr", "KRLONGTICKER0000")):
            text, title, _ = rows_of(source, table_id)[0][2]
            self.assertTrue(text.startswith(ticker))
            self.assertEqual(title, ticker)
        self.assertIsNone(rows_of(source, "returns")[1][2][1])
        for kind in "cv":
            self.assertRegex(CSS, r"\n\." + kind + r" td\+td\+td\{text-align:left;font-weight:bold\}")
            self.assertRegex(CSS, r"\n\." + kind + r" td\+td\+td\+td\{font-weight:normal\}")

    def test_every_etf_and_a_large_ath_table_stay_complete_inline(self):
        data = large_data()
        source, manifest = render_sample(data), manifest_for(data)
        self.assertEqual((len(manifest["etf"]), len(manifest["us"])), (7500, 520))
        doc = parse_report(source)
        self.assertEqual(validate_inventory(doc, manifest), manifest)
        proof = validate_etf_market_dates(data["us"], data["kr"], data["info"], comparison_etfs=data["comparison_etfs"])
        self.assertEqual(validate_etf_date_proof(source, manifest, proof), proof["market_dates"])
        for table_id, count in (("returns", 7500), ("us", 520), ("kr", 7), ("new-us", 29), ("new-kr", 4)):
            rows = rows_of(doc, table_id)
            self.assertEqual([row[0][0] for row in rows], [str(number) for number in range(1, count + 1)])
            self.assertEqual({len(row) for row in rows},
                             {len(RETURN_HEADINGS) if table_id == "returns" else len(STOCK_HEADINGS) - table_id.startswith("new")})
        rows = rows_of(doc, "returns")
        self.assertEqual([row[3][0] for row in rows], [row["name"] for row in data["etf_info"]["rows"]])
        self.assertTrue(all(row[4][0] != "-" for row in rows[:5800]))
        self.assertTrue(all(row[4][0] == "-" and row[10][0] != "-" for row in rows[5800:7450]))
        self.assertTrue(all(row[4][0] == row[10][0] == row[16][0] == "-" for row in rows[7450:]))
        self.assertEqual({image.get("src") for image in doc.iter("img")}, {"cid:u", "cid:k"})
        size, canonical = native_email.validate_delivery_size(source)
        self.assertEqual(size, len(source.encode("utf-8")))
        self.assertGreater(canonical, size)
        self.assertTrue(native_email.clipping_risk(source))
        self.assertLessEqual(max(len(line.encode("utf-8")) for line in source.splitlines()), 998)
        self.assertTrue(3000 < len(CSS) < native_email.MAX_STYLE_CHARACTERS)
        message = compose_email_message(source, "test", "sender@example.test", "reader@example.test")
        wire = message.as_bytes()
        # Large reports stay complete inline without an automatic HTML file.
        self.assertFalse(any(part.get_content_disposition() == "attachment" for part in message.walk()))
        self.assertEqual([part.get_payload(decode=True).decode("utf-8").replace("\r\n", "\n")
                          for part in message.walk() if part.get_content_type() == "text/html"], [source])
        self.assertLessEqual(len(wire), 20000000)
        self.assertIn(b"Content-Type: text/plain", wire)

    def test_missing_misnumbered_or_relabelled_rows_are_rejected(self):
        data = sample_data()
        source, manifest = render_email(**data), manifest_for(data)
        proof = validate_etf_market_dates(data["us"], data["kr"], data["info"])
        self.assertEqual(validate_etf_date_proof(source, manifest, proof), proof["market_dates"])
        start = source.index("id=returns")
        first, second = (source.index("<tr", source.index("<tbody>", start) + offset) for offset in (0, 20))
        row = source[first:second]
        self.assertIn("<td>1<td>", row)
        ticker = data["etf_info"]["rows"][0]["ticker"]
        for kind, changed in (("omitted", ""), ("repeated", row + row), ("number", row.replace("<td>1<td>", "<td>9<td>", 1)),
                              ("ticker", row.replace(f">{ticker}</a>", ">OTHER</a>", 1)),
                              ("flag", row.replace("cid:k alt=태극기", "cid:u alt=성조기", 1) if "태극기" in row else
                               row.replace("cid:u alt=성조기", "cid:k alt=태극기", 1))):
            with self.subTest(kind=kind):
                self.assertNotEqual(changed, row)
                with self.assertRaises(RuntimeError):
                    validate_etf_date_proof(source[:first] + changed + source[second:], manifest, proof)

    def test_clipping_margins_are_hints_instead_of_delivery_failures(self):
        self.assertFalse(native_email.clipping_risk("<p>Small report</p>"))
        raw_large = "<p>" + "x" * native_email.CLIPPING_HTML_BYTES + "</p>"
        self.assertTrue(native_email.clipping_risk(raw_large))
        native_email.validate_delivery_size(raw_large)
        # Optional closing tags can expand a small wire body past the old guard.
        compact = "<table><tr>" + "<td>x" * 13000 + "</table>"
        self.assertLess(len(compact.encode("utf-8")), native_email.CLIPPING_HTML_BYTES)
        self.assertTrue(native_email.clipping_risk(compact))
        native_email.validate_delivery_size(compact)

    def test_hard_budgets_still_reject_excessive_bodies(self):
        with self.assertRaisesRegex(RuntimeError, "never remove candidates"):
            native_email.validate_delivery_size("<p>" + "x" * native_email.MAX_HTML_BYTES + "</p>")
        # Exercise the independent canonical guard with a smaller test budget.
        compact = "<table><tr>" + "<td>x" * 130 + "</table>"
        self.assertLess(len(compact.encode("utf-8")), native_email.MAX_HTML_BYTES)
        with patch.object(native_email, "MAX_CANONICAL_BYTES", 1000), self.assertRaisesRegex(RuntimeError, "delivery safety budget"):
            native_email.validate_delivery_size(compact)
        with self.assertRaisesRegex(RuntimeError, "style budget"):
            native_email.validate_delivery_size("<style>" + " " * native_email.MAX_STYLE_CHARACTERS + "</style>")

    def test_an_empty_report_is_still_complete_and_auditable(self):
        info = sample_data()["info"]
        source = render_email([], [], info, 1342, etf_info=build_etf_info([], []))
        manifest = {"us": [], "kr": [], "new": [], "etf": []}
        self.assertEqual(inventory(source), manifest)
        proof = validate_etf_market_dates([], [], info)
        self.assertEqual(validate_etf_date_proof(source, manifest, proof), {"US": "2026-10-07", "KR": "2026-10-07"})
        self.assertIn("해당 ETF 없음", source)
        native_email.validate_delivery_size(source)
        with self.assertRaises(RuntimeError):
            validate_inventory(source, dict(manifest, us=["US0000"]))


if __name__ == "__main__":
    unittest.main()
