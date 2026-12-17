"""Delivery regressions: complete native bodies and explicit HTML backups."""
import hashlib
import json
import os
import tempfile
import unittest
from email import message_from_bytes
from pathlib import Path
from unittest.mock import patch

from src.main import (compose_email_message, send_email, build_subject, main, send_prepared,
                      validate_etf_market_dates, bind_market_date_proof, build_etf_info)
from tools.preview_email import sample_data, make_stock
from datetime import date
import re
from src.email_layout import inventory, render_email, validate_size
from src import native_email, email_flags


class EmailDeliveryTests(unittest.TestCase):
    def test_inline_cid_flags_have_matching_png_parts(self):
        html = '<img src="cid:u"><img src="cid:k"><h1>ETF</h1>'
        message = compose_email_message(html, "test", "sender@example.test", "reader@example.test")
        parts = list(message.walk())
        images = [part for part in parts if part.get_content_type() == "image/png"]
        self.assertEqual({part["Content-ID"] for part in images}, {"<u>", "<k>"})
        self.assertEqual(len(images), 2)
        self.assertTrue(any(part.get_content_type() == "multipart/related" for part in parts))
        for part in images:
            self.assertEqual(part.get_content_disposition(), "inline")
            self.assertTrue(part.get_payload(decode=True).startswith(b"\x89PNG\r\n\x1a\n"))
        body = [part for part in parts if part.get_content_type() == "text/html"][0]
        self.assertEqual(body.get_payload(decode=True).decode("utf-8"), html)
        self.assertTrue(any(part.get_content_type() == "text/plain" for part in parts))
        self.assertTrue(message["Date"])
        self.assertTrue(message["Message-ID"])
        self.assertTrue(message["Message-ID"].endswith("@example.test>"))
        self.assertLessEqual(len(message.as_bytes()), 95000)

    def test_actual_serialized_size_and_smtp_lines_are_bounded(self):
        # UTF-8 content is transported directly rather than inflated with Base64.
        html = "<p>한글 표</p>\n" * 1000
        message = compose_email_message(html,"test","a@example.test","b@example.test")
        wire = message.as_bytes()
        parsed = message_from_bytes(wire)
        body = next(part for part in parsed.walk() if part.get_content_type()=="text/html")
        self.assertEqual(body["Content-Transfer-Encoding"],"8bit")
        self.assertEqual(body.get_payload(decode=True).decode("utf-8").replace("\r\n","\n"),html)
        self.assertLessEqual(len(wire),95000)
        self.assertLessEqual(max(map(len,wire.split(b"\r\n"))),998)
        with self.assertRaisesRegex(RuntimeError,"SMTP line limit"):
            compose_email_message("x"*999,"test","a@example.test","b@example.test")

    def test_oversized_html_is_rejected_before_smtp_without_dropping_rows(self):
        html = '<img src="cid:u">' + "가" * native_email.MAX_HTML_BYTES
        with self.assertRaisesRegex(RuntimeError, "never remove candidates"):
            compose_email_message(html, "test", "a@example.test", "b@example.test")
        with patch.dict(os.environ, {"GMAIL_USER":"a", "GMAIL_APP_PASSWORD":"b"}):
            with patch("src.main.smtplib.SMTP_SSL") as smtp:
                with self.assertRaises(RuntimeError):
                    send_email(html, "test")
                smtp.assert_not_called()

    def test_large_live_sized_report_reaches_smtp_with_every_row_without_attachment(self):
        data = sample_data()
        base_etfs = data["etf_info"]["rows"]
        etf_count = 750
        compared = [dict(base_etfs[index % len(base_etfs)], ticker="ETF%03d" % index)
                    for index in range(etf_count)]
        data["etf_info"].update(rows=compared, pool=etf_count, with_ret=etf_count,
                                eligible_count=etf_count, below_minimum_years=0)
        data["us"] = [make_stock("US%04d" % number, number=number) for number in range(240)]
        for row in data["us"]:
            row["name"] = "Example Semiconductor Company " + row["ticker"]
            row["industry"] = "반도체 장비 및 소재"
        data["new_us"] = data["us"][:25]
        source = render_email(**data)
        expected = inventory(source)
        self.assertEqual(expected["etf"], ["ETF%03d" % number for number in range(etf_count)])
        with tempfile.TemporaryDirectory() as directory:
            delivery, _ = native_email.prepare(source, expected, directory)
            self.assertTrue(native_email.clipping_risk(delivery))
            original = os.getcwd()
            try:
                os.chdir(directory)
                with patch.dict(os.environ, {"GMAIL_USER": "sender@example.test",
                                             "GMAIL_APP_PASSWORD": "test-password",
                                             "RECIPIENT_EMAIL": "reader@example.test",
                                             "ATTACH_FULL_REPORT_HTML": "0"}), patch("src.main.smtplib.SMTP_SSL") as smtp:
                    smtp.return_value.__enter__.return_value.sendmail.return_value = {}
                    send_email(delivery, "large daily report")
                    smtp.return_value.__enter__.return_value.sendmail.assert_called_once()
                    sent = smtp.return_value.__enter__.return_value.sendmail.call_args.args[2]
                    message = message_from_bytes(sent)
                    body = next(part for part in message.walk() if part.get_content_type() == "text/html")
                    body_html = body.get_payload(decode=True).decode("utf-8").replace("\r\n", "\n")
                    self.assertEqual(body_html, delivery.replace("\r\n", "\n"))
                    self.assertEqual(inventory(body_html), expected)
                    attachments = [part for part in message.walk() if part.get_content_disposition() == "attachment"]
                    self.assertEqual(attachments, [])
                    receipt = json.loads(Path("work/smtp-accepted.json").read_text(encoding="utf-8"))
                    self.assertEqual(receipt["status"], "smtp_accepted")
                    self.assertEqual(receipt["attachment_count"], 0)
                    self.assertEqual(receipt["body_sha256"], hashlib.sha256(delivery.encode("utf-8")).hexdigest())
                    self.assertEqual(receipt["wire_sha256"], hashlib.sha256(sent).hexdigest())
                    self.assertEqual(receipt["wire_bytes"], len(sent))
                    self.assertLessEqual(max(map(len, sent.split(b"\r\n"))), 998)
            finally:
                os.chdir(original)

    def test_html_backup_requires_explicit_opt_in_and_preserves_complete_body(self):
        html = '<img src="cid:u">' + '<p>전체 종목 백업</p>\n' * 3500
        self.assertTrue(native_email.clipping_risk(html))
        plain = compose_email_message(html, "test", "a@example.test", "b@example.test")
        opted_in = compose_email_message(html, "test", "a@example.test", "b@example.test",
                                         attach_full_report=True)
        self.assertFalse(any(part.get_content_disposition() == "attachment" for part in plain.walk()))
        attachments = [part for part in opted_in.walk() if part.get_content_disposition() == "attachment"]
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0].get_filename(), "ath-full-report.html")
        attached_html = attachments[0].get_payload(decode=True).decode("utf-8")
        self.assertEqual(attached_html, email_flags.inline_flag_sources(html))
        self.assertNotIn("cid:", attached_html)
        for message in (plain, opted_in):
            body = next(part for part in message.walk() if part.get_content_type() == "text/html")
            self.assertEqual(body.get_payload(decode=True).decode("utf-8").replace("\r\n", "\n"), html)
        self.assertLess(len(plain.as_bytes()), len(opted_in.as_bytes()))

    def test_smtp_receipt_identifies_acceptance_without_claiming_inbox_delivery(self):
        html = "<p>receipt identity</p>"
        with tempfile.TemporaryDirectory() as directory:
            original = os.getcwd()
            try:
                os.chdir(directory)
                with patch.dict(os.environ, {"GMAIL_USER": "sender@example.test",
                                             "GMAIL_APP_PASSWORD": "private-password",
                                             "RECIPIENT_EMAIL": "Receiver <reader@example.test>",
                                             "ATTACH_FULL_REPORT_HTML": "0"}), patch("src.main.smtplib.SMTP_SSL") as smtp:
                    smtp.return_value.__enter__.return_value.sendmail.return_value = {}
                    send_email(html, "receipt test")
                    sent = smtp.return_value.__enter__.return_value.sendmail.call_args.args[2]
                    message = message_from_bytes(sent)
                    raw_receipt = Path("work/smtp-accepted.json").read_text(encoding="utf-8")
                    receipt = json.loads(raw_receipt)
                    self.assertEqual(receipt["message_id"], message["Message-ID"])
                    self.assertTrue(receipt["message_id"].endswith("@example.test>"))
                    self.assertEqual(message["From"], "sender@example.test")
                    self.assertEqual(message["To"], "reader@example.test")
                    self.assertEqual(receipt["recipient_count"], 1)
                    self.assertNotIn("reader@example.test", raw_receipt)
                    self.assertEqual(receipt["refused_recipient_count"], 0)
                    self.assertFalse(receipt["inbox_delivery_verified"])
                    self.assertRegex(receipt["accepted_at_utc"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
                    self.assertEqual(receipt["body_bytes"], len(html.encode("utf-8")))
                    self.assertEqual(receipt["body_sha256"], hashlib.sha256(html.encode("utf-8")).hexdigest())
                    self.assertEqual(receipt["wire_sha256"], hashlib.sha256(sent).hexdigest())
                    self.assertNotIn("private-password", raw_receipt)
                    self.assertNotIn(html, raw_receipt)
                    self.assertNotIn("sender@example.test", raw_receipt)
            finally:
                os.chdir(original)

    def test_smtp_refusal_never_creates_or_leaves_an_acceptance_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            original = os.getcwd()
            try:
                os.chdir(directory)
                Path("work").mkdir()
                receipt = Path("work/smtp-accepted.json")
                receipt.write_text('{"status":"smtp_accepted"}', encoding="utf-8")
                with patch.dict(os.environ, {"GMAIL_USER": "sender@example.test",
                                             "GMAIL_APP_PASSWORD": "private-password",
                                             "RECIPIENT_EMAIL": "reader@example.test"}), patch("src.main.smtplib.SMTP_SSL") as smtp:
                    smtp.return_value.__enter__.return_value.sendmail.return_value = {"reader@example.test": (550, b"rejected")}
                    with self.assertRaisesRegex(RuntimeError, "did not accept every recipient"):
                        send_email("<p>test</p>", "refusal test")
                    self.assertFalse(receipt.exists())
                    smtp.return_value.__enter__.return_value.sendmail.assert_called_once()
            finally:
                os.chdir(original)

    def test_empty_multiple_or_invalid_recipients_fail_before_smtp(self):
        with tempfile.TemporaryDirectory() as directory:
            original = os.getcwd()
            try:
                os.chdir(directory)
                for recipient in ("", "not-an-email", "a@@example.test",
                                  "a@example.test,b@example.test", "a@example.test\r\nBcc: b@example.test"):
                    with self.subTest(recipient=recipient), patch.dict(os.environ, {
                            "GMAIL_USER": "sender@example.test", "GMAIL_APP_PASSWORD": "private-password",
                            "RECIPIENT_EMAIL": recipient}), patch("src.main.smtplib.SMTP_SSL") as smtp:
                        with self.assertRaisesRegex(RuntimeError, "one valid email address"):
                            send_email("<p>test</p>", "invalid recipient")
                        smtp.assert_not_called()
                        self.assertFalse(Path("work/smtp-accepted.json").exists())
            finally:
                os.chdir(original)

    def test_missing_recipient_secret_has_no_hardcoded_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            original = os.getcwd()
            try:
                os.chdir(directory)
                with patch.dict(os.environ, {"GMAIL_USER": "sender@example.test",
                                             "GMAIL_APP_PASSWORD": "private-password"}), \
                        patch("src.main.smtplib.SMTP_SSL") as smtp:
                    os.environ.pop("RECIPIENT_EMAIL", None)
                    with self.assertRaisesRegex(RuntimeError, "one valid email address"):
                        send_email("<p>test</p>", "missing recipient")
                    smtp.assert_not_called()
            finally:
                os.chdir(original)

    def test_main_sends_all_218_us_and_17_kr_in_one_message(self):
        data = sample_data()
        data["us"].extend(make_stock(f"EXTRA{i}", number=i) for i in range(5))
        info = dict(data["info"], us_last=date(2026,10,7), kr_last=date(2026,10,7))
        with (
            patch("src.main.get_trading_info", return_value=info),
            patch("src.main.get_usd_krw", return_value=1342),
            patch("src.main.get_market_indices", return_value=data["indices"]),
            patch("src.main.get_us_ath", return_value=data["us"]),
            patch("src.main.get_kr_ath", return_value=data["kr"]),
            patch("src.main.load_snapshots", return_value={}),
            patch("src.main.save_snapshots"),
            patch("src.main.send_email") as send,
        ):
            main()
        send.assert_called_once()
        self.assertEqual(len(send.call_args.args), 2)
        html = send.call_args.args[0]
        actual = inventory(html)
        keys = ["KR:" + x for x in actual["kr"]] + ["US:" + x for x in actual["us"]]
        self.assertCountEqual(keys, ["KR:" + row["ticker"] for row in data["kr"]] +
                                   ["US:" + row["ticker"] for row in data["us"]])
        for country in ("kr", "us"):
            gaps = {row["ticker"]: row["gap"] for row in data[country]}
            self.assertEqual([gaps[ticker] for ticker in actual[country]], sorted(gaps.values()))
        self.assertEqual(sum(key.startswith("US:") for key in keys), 218)
        self.assertEqual(sum(key.startswith("KR:") for key in keys), 17)
        self.assertNotIn("첨부", html)

    def test_prepared_delivery_requires_complete_matching_browser_proof(self):
        import hashlib, json
        data = sample_data()
        info = dict(data["info"], us_last=date(2026,10,8), kr_last=date(2026,10,7))
        us = [next(row for row in data["us"] if row.get("asset_type") == "ETF")]
        # The ATH quote is current while this fixture's adjusted return history
        # deliberately retains the previous available observation.
        us[0]["ath_end_date"] = "2026-10-08"
        tqqq = dict(next(row for row in data["us"] if row.get("ticker") == "TQQQ"), gap=-28.6)
        comparison_etfs = [us[0], tqqq]
        etf_info = build_etf_info(us, [], comparison_etfs=comparison_etfs)
        html = render_email(us, [], info, 1342, etf_info=etf_info)
        manifest = inventory(html)
        self.assertNotIn("TQQQ", manifest["us"])
        self.assertIn("TQQQ", manifest["etf"])
        self.assertEqual(set(manifest), {"us", "kr", "new", "etf"})
        market_proof = bind_market_date_proof(html, manifest, validate_etf_market_dates(us, [], info, comparison_etfs=comparison_etfs))
        self.assertEqual(market_proof["etfs"][0]["date_status"], "latest_available")
        comparison_only = next(row for row in market_proof["etfs"] if row["ticker"] == "TQQQ")
        self.assertFalse(comparison_only["in_ath_report"])
        self.assertTrue(comparison_only["in_comparison_universe"])
        self.assertIn("26-10-07", html)
        market_bytes = json.dumps(market_proof, ensure_ascii=False, indent=2).encode("utf-8")
        proof = {"sha256":hashlib.sha256(html.encode("utf-8")).hexdigest(),
                 "all_passed":True, "layout_unchanged":True, "html_bytes":len(html.encode("utf-8")),
                 "counts":{key:len(values) for key,values in manifest.items()},
                 "hosts":["standalone","gmail"], "viewports":[900,1024,1280,1600,1920],
                 "market_dates_checked":True,"period_returns_checked":True,"management_styles_checked":True,
                 "market_dates_sha256":hashlib.sha256(market_bytes).hexdigest()}
        with tempfile.TemporaryDirectory() as directory:
            original = os.getcwd()
            try:
                os.chdir(directory)
                Path("work").mkdir()
                Path("work/email-body.html").write_text(html, encoding="utf-8")
                old_manifest = dict(manifest, etf_low=["TQQQ"])
                Path("work/report-manifest.json").write_text(json.dumps(old_manifest), encoding="utf-8")
                with patch("src.main.send_email") as send:
                    with self.assertRaisesRegex(RuntimeError, "requires the single complete ETF ranking"):
                        send_prepared()
                    send.assert_not_called()
                Path("work/report-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
                Path("work/market-date-proof.json").write_bytes(market_bytes)
                Path("work/email-subject.txt").write_text("test", encoding="utf-8")
                Path("work/pending-snapshots.json").write_text("{}", encoding="utf-8")
                delivery,package=native_email.prepare(html,manifest,Path("work"))
                proof.update(delivery_sha256=hashlib.sha256(delivery.encode("utf-8")).hexdigest(),
                             native_package_sha256=hashlib.sha256(Path("work/native-report.json").read_bytes()).hexdigest(),
                             delivery_checked=True,delivery_viewports=[900,1024,1280,1600,1920],
                             native_checked=True,us_font_matches_kr=True,high_font_matches_kr=True,
                             us_link_clicks=1,numbering_checked=True)
                for change in ({"market_dates_checked":False}, {"period_returns_checked":False}, {"management_styles_checked":False}, {"market_dates_sha256":"bad"},
                               {"native_checked":False}, {"high_font_matches_kr":False}, {"us_font_matches_kr":False}, {"delivery_viewports":[1600,1920]}, {"numbering_checked":False}, {"us_link_clicks":2}, {"delivery_checked":False}, {"delivery_sha256":"bad"}, {"native_package_sha256":"bad"}, {"delivery_viewports":[]}, {"all_passed":False}, {"layout_unchanged":False}, {"html_bytes":1}, {"hosts":["standalone"]},
                               {"viewports":[1024]}, {"counts":{}}, {"sha256":"bad"}):
                    with self.subTest(change=change):
                        Path("work/preview-passed.json").write_text(json.dumps(dict(proof, **change)), encoding="utf-8")
                        with patch("src.main.send_email") as send:
                            with self.assertRaises(RuntimeError):
                                send_prepared()
                            send.assert_not_called()
                import copy
                annualized_record = copy.deepcopy(market_proof["etfs"][0])
                two_year = annualized_record["period_returns"]["2y"]
                two_year["return_pct"] = ((two_year["end_price"] / two_year["start_price"]) ** (1 / 2) - 1) * 100
                annualized_record["return2y"] = round(two_year["return_pct"], 1)
                old_period_record = copy.deepcopy(market_proof["etfs"][0])
                old_period_record["period_returns"]["5y"] = old_period_record["period_returns"].pop("2y")
                old_period_record["return5y"] = old_period_record.pop("return2y")
                wrong_ytd_record = copy.deepcopy(market_proof["etfs"][0])
                wrong_ytd_record["period_returns"]["ytd"]["target_date"] = "2026-01-01"
                wrong_strategy_record = copy.deepcopy(market_proof["etfs"][0])
                wrong_strategy_record["management_style"] = "Active" if wrong_strategy_record["management_style"] != "Active" else "Passive"
                unproven_strategy_record = copy.deepcopy(market_proof["etfs"][0])
                unproven_strategy_record["management_style_url"] = None
                def changed_first(record):
                    return [record] + copy.deepcopy(market_proof["etfs"][1:])
                forged_ath_records = copy.deepcopy(market_proof["etfs"])
                next(row for row in forged_ath_records if row["ticker"] == "TQQQ")["in_ath_report"] = True
                for change in ({"body_sha256":"bad"}, {"manifest_sha256":"bad"},
                               {"counts":{"US":0,"KR":0}},
                               {"market_dates":{"US":"2026-10-06","KR":"2026-10-07"}},
                               {"etfs":changed_first(dict(market_proof["etfs"][0], date_status="market_close"))},
                               {"etfs":changed_first(dict(market_proof["etfs"][0], return_as_of="2026-10-08"))},
                               {"etfs":changed_first(annualized_record)}, {"etfs":changed_first(old_period_record)},
                               {"etfs":changed_first(wrong_ytd_record)},
                               {"etfs":changed_first(wrong_strategy_record)}, {"etfs":changed_first(unproven_strategy_record)},
                               {"etfs":forged_ath_records}, {"comparison_universe":["US:" + us[0]["ticker"]]}):
                    with self.subTest(market_audit=change):
                        altered_bytes = json.dumps(dict(market_proof, **change), ensure_ascii=False, indent=2).encode("utf-8")
                        Path("work/market-date-proof.json").write_bytes(altered_bytes)
                        # A matching file hash must not hide a false date, audit count,
                        # or a proof bound to a different source/manifest.
                        altered_proof = dict(proof, market_dates_sha256=hashlib.sha256(altered_bytes).hexdigest())
                        Path("work/preview-passed.json").write_text(json.dumps(altered_proof), encoding="utf-8")
                        with patch("src.main.send_email") as send, patch("src.main.smtplib.SMTP_SSL") as smtp:
                            with self.assertRaises(RuntimeError):
                                send_prepared()
                            send.assert_not_called()
                            smtp.assert_not_called()
                Path("work/market-date-proof.json").write_bytes(market_bytes)
                Path("work/preview-passed.json").write_text(json.dumps(proof), encoding="utf-8")
                with patch("src.main.send_email") as send, patch("src.main.save_snapshots"):
                    send_prepared()
                    send.assert_called_once_with(delivery, "test",inline_images={},source_html=html)
            finally:
                os.chdir(original)

    def test_subject_uses_country_names_instead_of_flag_letter_glyphs(self):
        subject = build_subject({"us_holiday": False, "kr_holiday": False,
                                 "us_last_str": "10/07", "kr_last_str": "10/08"})
        self.assertIn("미국", subject)
        self.assertIn("한국", subject)
        self.assertNotIn("🇺🇸", subject)
        self.assertNotIn("🇰🇷", subject)

    def test_send_uses_related_images_and_saves_actual_preview(self):
        html = '<img src="cid:u">ETF'
        with tempfile.TemporaryDirectory() as directory:
            original = os.getcwd()
            try:
                os.chdir(directory)
                with patch.dict(os.environ, {"GMAIL_USER": "a@example.test",
                                             "GMAIL_APP_PASSWORD": "test-password",
                                             "RECIPIENT_EMAIL": "b@example.test"}):
                    with patch("src.main.smtplib.SMTP_SSL") as smtp:
                        smtp.return_value.__enter__.return_value.sendmail.return_value = {}
                        send_email(html, "test")
                        sent = smtp.return_value.__enter__.return_value.sendmail.call_args.args[2]
                        message = message_from_bytes(sent)
                        self.assertEqual(sum(p.get_content_type() == "image/png" for p in message.walk()), 2)
                        body = next(p for p in message.walk() if p.get_content_type()=="text/html")
                        self.assertEqual(body["Content-Transfer-Encoding"],"8bit")
                        self.assertEqual(body.get_payload(decode=True).decode("utf-8"),html)
                        self.assertEqual(smtp.return_value.__enter__.return_value.sendmail.call_args.kwargs["mail_options"],("BODY=8BITMIME",))
                        self.assertLessEqual(len(sent),95000)
                        self.assertLessEqual(max(map(len,sent.split(b"\r\n"))),998)
                        smtp.return_value.__enter__.return_value.sendmail.assert_called_once()
                        self.assertFalse(any(p.get_content_disposition() == "attachment" for p in message.walk()))
                        self.assertFalse(Path("work/email-full-report.html").exists())
                        preview = Path("work/email-preview.html").read_text(encoding="utf-8")
                        self.assertIn("data:image/png;base64,", preview)
                        self.assertNotIn("cid:", preview)
            finally:
                os.chdir(original)


if __name__ == "__main__":
    unittest.main()
