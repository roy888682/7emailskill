import copy
import hashlib
import io
import json
import math
import os
import sys
import tempfile
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from src.etf_history import (build_site_data, fund_file, make_snapshot, save_snapshot,
                             snapshot_from_audit, validate_snapshot, write_json)
from tools import sync_etf_history

SAVED_DAYS = Path(__file__).resolve().parents[1] / "data" / "etf-history"


def example_proof():
    def row(country, ticker, first="2020-01-02", last="2026-11-11", growth=2.3456789012345):
        years = (date.fromisoformat(last) - date.fromisoformat(first)).days / 365.25
        return {"country": country, "ticker": ticker, "name": "Fixture " + ticker,
                "in_comparison_universe": True, "requested_market_date": "2026-11-11",
                "price_start_date": first, "price_end_date": last,
                "initial_adjusted_price": .2051851749420166,
                "latest_adjusted_price": .2051851749420166 * growth,
                "lifetime_cagr": math.expm1(math.log(growth) / years) * 100, "lifetime_years": years,
                "date_status": "market_close" if last == "2026-11-11" else "latest_available",
                "price_basis": "Fixture same-basis prices", "price_currency": "USD" if country == "US" else "KRW"}
    rows = [row("US", "ETF"), row("KR", "000001", last="2026-11-10"),
            row("KR", "YOUNG", first="2026-01-01")]
    unavailable = row("US", "MISSING")
    for key in ("price_start_date", "price_end_date", "initial_adjusted_price", "latest_adjusted_price", "lifetime_cagr", "lifetime_years"):
        unavailable[key] = None
    unavailable["date_status"] = "unavailable"
    rows.append(unavailable)
    return {"version": 3, "market_dates": {"US": "2026-11-11", "KR": "2026-11-11"},
            "etfs": rows, "counts": {"US": 2, "KR": 2},
            "comparison_universe": [r["country"] + ":" + r["ticker"] for r in rows]}


def rows_by_id(snapshot):
    return {row["id"]: row for row in validate_snapshot(snapshot)["rows"]}


def first_schema(snapshot):
    """The same day in the row layout that was saved until 2026-12."""
    keys = ("id", "country", "ticker", "name", "investment_area", "management_style", "market_date", "price_start_date",
            "price_end_date", "initial_price", "latest_price", "cagr", "lifetime_years", "status", "eligible",
            "price_basis", "currency")
    day = {key: value for key, value in snapshot.items() if key not in ("columns", "counts")}
    return {**day, "schema_version": 1, "rows": [{key: row[key] for key in keys} for row in validate_snapshot(snapshot)["rows"]]}


class ETFHistoryTests(unittest.TestCase):
    def snapshot(self, **kwargs):
        return make_snapshot(example_proof(), collected_at="2026-11-12T00:20:00Z", **kwargs)

    def test_preserves_exact_report_values_and_korean_collection_day(self):
        snapshot = self.snapshot()
        self.assertEqual(snapshot["date"], "2026-11-12")
        self.assertEqual(snapshot["collected_at"], "2026-11-12T09:20:00+09:00")
        original = example_proof()["etfs"][0]
        row = rows_by_id(snapshot)["US:ETF"]
        self.assertEqual(row["cagr"], original["lifetime_cagr"])
        self.assertEqual(row["lifetime_years"], original["lifetime_years"])
        self.assertEqual(row["initial_price"], original["initial_adjusted_price"])
        self.assertEqual(row["latest_price"], original["latest_adjusted_price"])
        self.assertNotEqual(row["cagr"], round(row["cagr"], 1))
        self.assertEqual(validate_snapshot(json.loads(json.dumps(snapshot))), validate_snapshot(snapshot))

    def test_full_inventory_keeps_young_unavailable_and_non_ath_candidates(self):
        rows = {row["ticker"]: row for row in rows_by_id(self.snapshot()).values()}
        self.assertFalse(rows["YOUNG"]["eligible"])
        self.assertIsNotNone(rows["YOUNG"]["cagr"])
        self.assertFalse(rows["MISSING"]["eligible"])
        self.assertIsNone(rows["MISSING"]["cagr"])
        self.assertEqual(rows["MISSING"]["status"], "unavailable")
        self.assertTrue(rows["ETF"]["eligible"])
        self.assertEqual(rows["000001"]["status"], "latest_available")
        self.assertEqual(rows["000001"]["price_end_date"], "2026-11-10")

    def test_incorrect_returns_prices_dates_and_inventory_fail_closed(self):
        changes = [lambda p: p["etfs"][0].update(lifetime_cagr=99),
                   lambda p: p["etfs"][0].update(lifetime_years=7),
                   lambda p: p["etfs"][0].update(initial_adjusted_price=True),
                   lambda p: p["etfs"][0].update(latest_adjusted_price=float("nan")),
                   lambda p: p["etfs"][0].update(price_end_date="2026-11-13"),
                   lambda p: p["etfs"][0].update(date_status="latest_available"),
                   lambda p: p["etfs"][-1].update(lifetime_cagr=0),
                   lambda p: p["counts"].update(US=3),
                   lambda p: p["comparison_universe"].pop(),
                   lambda p: p["etfs"].append(copy.deepcopy(p["etfs"][0]))]
        for change in changes:
            with self.subTest(change=change):
                proof = example_proof()
                change(proof)
                with self.assertRaises((ValueError, KeyError)):
                    make_snapshot(proof, collected_at="2026-11-12T09:30:00+09:00")

    def test_labels_and_bond_flags_come_from_the_report_rows(self):
        proof = example_proof()
        proof["etfs"][0]["bond_etf"] = True
        candidates = [{"market": "US", "ticker": "ETF", "name": "Example Bond ETF", "area_label": "채권·국채 장기",
                       "investment_area": "Long Government", "bond_etf": True},
                      {"market": "KOSPI", "ticker": "000001", "name": "예시 ETF", "investment_area": "기술", "bond_etf": False}]
        rows = rows_by_id(make_snapshot(proof, candidates, collected_at="2026-11-12T09:30:00+09:00"))
        self.assertEqual([rows["US:ETF"][key] for key in ("name", "investment_area", "bond")],
                         ["Example Bond ETF", "채권·국채 장기", True])
        self.assertEqual([rows["KR:000001"][key] for key in ("name", "investment_area", "bond")], ["예시 ETF", "기술", False])
        self.assertIsNone(rows["KR:YOUNG"]["bond"])
        proof["etfs"][0]["bond_etf"] = "yes"
        with self.assertRaises(ValueError):
            make_snapshot(proof, candidates, collected_at="2026-11-12T09:30:00+09:00")

    def test_exact_one_year_rule_uses_days_over_365_point_25(self):
        proof = example_proof()
        row = proof["etfs"][0]
        for first, expected in (("2025-11-11", False), ("2025-11-10", True)):
            row["price_start_date"] = first
            row["lifetime_years"] = (date(2026, 11, 11) - date.fromisoformat(first)).days / 365.25
            row["lifetime_cagr"] = math.expm1(math.log(row["latest_adjusted_price"] / row["initial_adjusted_price"]) / row["lifetime_years"]) * 100
            snap = make_snapshot(proof, collected_at="2026-11-12T09:00:00+09:00")
            self.assertEqual(rows_by_id(snap)["US:ETF"]["eligible"], expected)

    def test_same_day_updates_are_idempotent_and_older_runs_cannot_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = self.snapshot()
            self.assertTrue(save_snapshot(snapshot, directory))
            self.assertFalse(save_snapshot(snapshot, directory))
            earlier = copy.deepcopy(snapshot)
            earlier["collected_at"] = "2026-11-12T08:00:00+09:00"
            self.assertFalse(save_snapshot(earlier, directory))
            newer = copy.deepcopy(snapshot)
            newer["collected_at"] = "2026-11-12T10:00:00+09:00"
            self.assertTrue(save_snapshot(newer, directory))
            self.assertEqual(len(list(Path(directory).glob("*.json"))), 1)
            self.assertEqual(json.loads((Path(directory) / "2026-11-12.json").read_text(encoding="utf-8")), newer)

    def test_a_mostly_failed_collection_cannot_erase_a_complete_one_of_the_same_day(self):
        def day(collected_at, lost=()):
            proof = example_proof()
            for row in proof["etfs"]:
                if row["ticker"] in lost:
                    row.update(dict.fromkeys(("price_start_date", "price_end_date", "initial_adjusted_price",
                                              "latest_adjusted_price", "lifetime_cagr", "lifetime_years")), date_status="unavailable")
            return make_snapshot(proof, collected_at=collected_at)
        with tempfile.TemporaryDirectory() as directory, patch("builtins.print"):
            self.assertTrue(save_snapshot(day("2026-11-12T08:00:00+09:00", ["ETF"]), directory))
            self.assertTrue(save_snapshot(day("2026-11-12T09:00:00+09:00"), directory))
            self.assertFalse(save_snapshot(day("2026-11-12T10:00:00+09:00", ["ETF"]), directory))
            saved = json.loads((Path(directory) / "2026-11-12.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["collected_at"], "2026-11-12T09:00:00+09:00")
            self.assertTrue(save_snapshot(day("2026-11-12T11:00:00+09:00"), directory))
            self.assertTrue(save_snapshot(day("2026-11-13T09:00:00+09:00", ["ETF"]), directory))  # Another day is new.

    def test_stored_columns_identity_and_collection_date_cannot_be_forged(self):
        def edit(name, position, value):
            def change(snapshot):
                snapshot["columns"][name][position] = value
            return change
        # Stored order: KR:000001, KR:YOUNG, US:ETF, US:MISSING.
        changes = [edit("id", 0, "KR:YOUNG"), edit("id", 0, "KR:ZZZ"), edit("id", 0, "JP:000001"), edit("id", 0, "KR:0 1"),
                   edit("name", 0, ""), edit("bond", 0, 2), edit("latest_price", 2, None), edit("latest_price", 2, -1),
                   edit("latest_price", 2, True), edit("latest_price", 2, math.inf), edit("price_start_date", 2, "2026-11-12"),
                   edit("price_start_date", 2, "2020-1-2"), edit("price_start_date", 3, "2020-01-02"),
                   lambda s: s["columns"]["name"].pop(), lambda s: s["columns"].pop("bond"),
                   lambda s: s["columns"].update(eligible=[True] * 4),
                   lambda s: s["columns"]["price_end_date"]["codes"].__setitem__(0, 9),
                   lambda s: s["columns"]["price_end_date"]["codes"].__setitem__(0, -1),
                   lambda s: s["columns"]["price_basis"]["values"].__setitem__(0, None),
                   lambda s: s["counts"].update(US=1), lambda s: s["market_dates"].update(US="2026-11-13"),
                   lambda s: s.update(date="2026-11-11"), lambda s: s.update(schema_version=3), lambda s: s.update(metric="other")]
        for number, change in enumerate(changes):
            with self.subTest(change=number):
                snapshot = self.snapshot()
                validate_snapshot(snapshot)
                change(snapshot)
                with self.assertRaises((ValueError, KeyError)):
                    validate_snapshot(snapshot)

    def test_days_saved_as_rows_stay_valid_but_cannot_be_forged(self):
        day = first_schema(self.snapshot())
        self.assertEqual([{**row, "bond": None} for row in validate_snapshot(self.snapshot())["rows"]],
                         validate_snapshot(day)["rows"])
        changes = [("MISSING", "eligible", True), ("MISSING", "id", "KR:FORGED"), ("MISSING", "cagr", 0), ("ETF", "cagr", 11),
                   ("ETF", "cagr", None), ("ETF", "lifetime_years", 7), ("ETF", "status", "latest_available"),
                   ("ETF", "market_date", "2026-11-10"), ("ETF", "currency", "KRW"), ("ETF", "price_basis", None)]
        for ticker, key, value in changes:
            with self.subTest(key=key, value=value):
                forged = copy.deepcopy(day)
                next(row for row in forged["rows"] if row["ticker"] == ticker)[key] = value
                with self.assertRaises(ValueError):
                    validate_snapshot(forged)

    def test_really_saved_days_are_read_unchanged(self):
        paths = sorted(SAVED_DAYS.glob("????-??-??.json"))
        self.assertTrue(paths)
        for path in {paths[0], paths[-1]}:
            with self.subTest(day=path.name), tempfile.TemporaryDirectory() as directory:
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(validate_snapshot(saved)["date"], path.stem)
                write_json(Path(directory) / path.name, saved)
                self.assertEqual((Path(directory) / path.name).read_bytes(), path.read_bytes())

    def test_recovery_requires_matching_body_inventory_hashes_and_ranking(self):
        proof = example_proof()
        body = b"<html>actual test report body</html>"
        proof["body_sha256"] = hashlib.sha256(body).hexdigest()

        def recover(etf, html=body):
            manifest = {"us": [], "kr": [], "new": [], "etf": etf}
            canonical = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
            audit = {**proof, "manifest_sha256": hashlib.sha256(canonical).hexdigest()}
            return snapshot_from_audit(json.dumps(audit).encode(), html, json.dumps(manifest).encode(),
                                       "2026-11-12T09:00:00+09:00", {"kind": "test"})
        # Reports used to list only funds with one year of prices and now list every fund.
        for listed in (["ETF", "000001"], ["ETF", "000001", "YOUNG", "MISSING"]):
            self.assertEqual(len(rows_by_id(recover(listed))), 4)
        with self.assertRaises(ValueError):
            recover(["ETF", "000001"], html=b"changed")
        for listed in (["ETF", "000001", "YOUNG"], ["ETF"], ["ETF", "000001", "YOUNG", "MISSING", "MISSING"], []):
            with self.assertRaises(ValueError):
                recover(listed)

    def test_site_has_one_file_per_fund_with_exact_values_and_honest_gaps(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            save_snapshot(first_schema(self.snapshot()), root / "days")  # An old row-layout day and new days mix.
            for day, missing in (("2026-11-13", "YOUNG"), ("2026-11-14", "ETF"), ("2026-12-01", "YOUNG")):
                proof = example_proof()
                proof["etfs"] = [row for row in proof["etfs"] if row["ticker"] != missing]
                proof["counts"] = {country: sum(row["country"] == country for row in proof["etfs"]) for country in ("US", "KR")}
                proof["comparison_universe"] = [row["country"] + ":" + row["ticker"] for row in proof["etfs"]]
                save_snapshot(make_snapshot(proof, collected_at=day + "T09:00:00+09:00"), root / "days")
            stale = root / "site" / "history" / "2026-11.json"
            stale.parent.mkdir(parents=True)
            stale.write_text("{}", encoding="utf-8")
            index = build_site_data(root / "days", root / "site")
            self.assertEqual(json.loads((root / "site/index.json").read_text(encoding="utf-8")), index)
            self.assertEqual(index["dates"], ["2026-11-12", "2026-11-13", "2026-11-14", "2026-12-01"])
            self.assertEqual({path.name for path in (root / "site/history").iterdir()},
                             {"US-ETF.json", "US-MISSING.json", "KR-000001.json", "KR-YOUNG.json"})

            def fund(name):
                return json.loads((root / "site/history" / (name + ".json")).read_text(encoding="utf-8"))
            original = example_proof()["etfs"][0]
            exact, growth = original["lifetime_cagr"], original["latest_adjusted_price"] / original["initial_adjusted_price"]
            etf = fund("US-ETF")
            self.assertEqual((etf["id"], etf["first"], etf["last"], etf["state"]), ("US:ETF", "2026-11-12", "2026-12-01", "cc-c"))
            self.assertEqual(etf["cagr"], [exact, exact, None, exact])
            self.assertEqual(etf["cumulative"], [(growth - 1) * 100] * 2 + [None, (growth - 1) * 100])
            self.assertAlmostEqual(etf["cumulative"][0], 134.56789012345, places=9)
            self.assertEqual(etf["lag"], [1, 2, None, 20])
            self.assertEqual(fund("KR-000001")["lag"], [2, 3, 4, 21])
            self.assertEqual(fund("KR-000001")["state"], "llll")
            # One year of prices is required for an annualized value, not for a cumulative one.
            young = fund("KR-YOUNG")
            self.assertEqual((young["last"], young["state"], young["cagr"]), ("2026-11-14", "c-c", [None] * 3))
            self.assertAlmostEqual(young["cumulative"][0], 134.56789012345, places=9)
            missing = fund("US-MISSING")
            self.assertEqual((missing["state"], missing["cagr"], missing["cumulative"]), ("uuuu", [None] * 4, [None] * 4))

            columns = index["columns"]
            def value(name, identity):
                column, position = columns[name], columns["id"].index(identity)
                return column["values"][column["codes"][position]] if isinstance(column, dict) else column[position]
            self.assertEqual(columns["id"], ["KR:000001", "KR:YOUNG", "US:ETF", "US:MISSING"])
            self.assertEqual((value("cagr", "US:ETF"), value("cagr", "KR:YOUNG")), (exact, None))
            self.assertEqual((value("observed", "KR:YOUNG"), value("observed", "US:ETF")), ("2026-11-14", "2026-12-01"))
            self.assertEqual((value("status", "US:MISSING"), value("status", "KR:000001")), ("unavailable", "latest_available"))

    def test_recovered_audits_do_not_erase_known_names_and_labels(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            known = [{"market": "US", "ticker": "ETF", "name": "Example ETF", "area_label": "기술", "bond_etf": False}]
            save_snapshot(make_snapshot(example_proof(), known, collected_at="2026-11-12T09:00:00+09:00"), root / "days")
            proof = example_proof()
            for row in proof["etfs"]:
                del row["name"]
            save_snapshot(make_snapshot(proof, collected_at="2026-11-13T09:00:00+09:00"), root / "days")
            columns = build_site_data(root / "days", root / "site")["columns"]
            position = columns["id"].index("US:ETF")
            self.assertEqual(columns["name"][position], "Example ETF")
            self.assertEqual(columns["area"]["values"][columns["area"]["codes"][position]], "기술")
            self.assertEqual(columns["bond"][position], 0)

    def test_a_stock_recorded_as_a_fund_stays_in_the_original_day_but_not_on_the_page(self):
        with tempfile.TemporaryDirectory() as directory:
            root, proof = Path(directory), example_proof()
            proof["etfs"][1]["ticker"], proof["comparison_universe"][1] = "138930", "KR:138930"
            save_snapshot(make_snapshot(proof, collected_at="2026-11-12T09:00:00+09:00"), root / "days")
            stored = json.loads((root / "days/2026-11-12.json").read_text(encoding="utf-8"))
            self.assertIn("KR:138930", stored["columns"]["id"])
            index = build_site_data(root / "days", root / "site")
            self.assertEqual(index["columns"]["id"], ["KR:YOUNG", "US:ETF", "US:MISSING"])
            self.assertFalse((root / "site/history/KR-138930.json").exists())

    def test_file_names_are_safe_on_every_system(self):
        self.assertEqual([fund_file(identity) for identity in ("US:PRN", "KR:0005G0", "US:BRK.B", "US:../A$B")],
                         ["US-PRN.json", "KR-0005G0.json", "US-BRK.B.json", "US-..-A-B.json"])

    def test_empty_history_builds_an_honest_empty_state(self):
        with tempfile.TemporaryDirectory() as directory:
            index = build_site_data(Path(directory) / "history", Path(directory) / "site")
            self.assertEqual(index["columns"]["id"], [])
            self.assertEqual(index["dates"], [])
            self.assertIsNone(index["updated_at"])


class GitHubImportTests(unittest.TestCase):
    """Which finished mail runs are read, using recorded API shapes instead of the network."""

    def run_record(self, number, started, finished, **changes):
        return {"id": number, "head_branch": "main", "status": "completed", "path": ".github/workflows/daily_ath_email.yml",
                "head_sha": "abc", "html_url": f"https://example.invalid/{number}", "run_started_at": started,
                "updated_at": finished, **changes}

    def import_runs(self, history, runs, artifacts):
        """artifacts: {run id: {artifact name: {file name: bytes}}}; returns the requested URLs."""
        requested, archives = [], {}

        def get(url, binary=False):
            requested.append(url)
            if binary:
                return archives[url]
            if "/workflows/" in url:
                return {"workflow_runs": runs}
            number = int(url.split("/runs/")[1].split("/")[0])
            listed = []
            for name, files in artifacts.get(number, {}).items():
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, "w") as archive:
                    for file, data in files.items():
                        archive.writestr(file, data)
                address = f"https://api.github.com/{number}/{name}"
                archives[address] = buffer.getvalue()
                listed.append({"name": name, "expired": False, "archive_download_url": address})
            return {"artifacts": listed}
        with patch.object(sync_etf_history, "github_get", get), patch("builtins.print"):
            sync_etf_history.import_github(history)
        return requested

    def export(self, collected_at):
        snapshot = make_snapshot(example_proof(), collected_at=collected_at)
        return {"etf-tracker-snapshot.json": json.dumps(snapshot).encode()}

    def test_reads_the_small_export_once_and_never_the_audit_beside_it(self):
        with tempfile.TemporaryDirectory() as directory:
            run = self.run_record(7, "2026-11-11T22:00:00Z", "2026-11-11T22:40:00Z")
            files = {7: {"email-delivery-diagnostics-7": {"market-date-proof.json": b"broken"},
                         "etf-observation-7-1": self.export("2026-11-12T07:30:00+09:00")}}
            requested = self.import_runs(directory, [run], files)
            self.assertFalse([url for url in requested if "diagnostics" in url])
            saved = json.loads((Path(directory) / "2026-11-12.json").read_text(encoding="utf-8"))
            self.assertEqual((saved["source"]["kind"], saved["source"]["run_id"]), ("report_export", 7))
            self.assertEqual(len(self.import_runs(directory, [run], files)), 1)  # Only the list of runs.
            # A repeated attempt keeps the run id but may have collected again.
            again = self.run_record(7, "2026-11-12T01:00:00Z", "2026-11-12T01:40:00Z")
            files[7]["etf-observation-7-2"] = self.export("2026-11-12T10:30:00+09:00")
            self.import_runs(directory, [again], files)
            saved = json.loads((Path(directory) / "2026-11-12.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["collected_at"], "2026-11-12T10:30:00+09:00")

    def test_skips_only_runs_that_cannot_change_the_saved_day(self):
        with tempfile.TemporaryDirectory() as directory:
            save_snapshot(make_snapshot(example_proof(), collected_at="2026-11-12T09:40:00+09:00"), directory)
            earlier = self.run_record(1, "2026-11-11T22:00:00Z", "2026-11-11T22:40:00Z")
            later = self.run_record(2, "2026-11-12T00:30:00Z", "2026-11-12T01:10:00Z")
            files = {2: {"etf-observation-2-1": self.export("2026-11-12T10:05:00+09:00")}}
            requested = self.import_runs(directory, [later, earlier], files)
            self.assertFalse([url for url in requested if "/runs/1/" in url])
            saved = json.loads((Path(directory) / "2026-11-12.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["source"]["run_id"], 2)

    def test_does_not_collect_beside_a_mail_run_that_is_still_collecting(self):
        now = datetime.fromisoformat("2026-11-12T09:35:00+09:00")
        active = self.run_record(5, "2026-11-11T23:50:00Z", "2026-11-12T00:30:00Z", status="in_progress")
        done = self.run_record(4, "2026-11-10T22:00:00Z", "2026-11-10T22:40:00Z")
        self.assertTrue(sync_etf_history.report_running([active, done], now))
        self.assertFalse(sync_etf_history.report_running([done], now))
        self.assertFalse(sync_etf_history.report_running([{**active, "head_branch": "test"}], now))
        self.assertFalse(sync_etf_history.report_running([{**active, "run_started_at": "2026-11-11T18:00:00Z"}], now))
        for running, need in ((True, "false"), (False, "true")):
            with (tempfile.TemporaryDirectory() as directory, patch("builtins.print"),
                  patch.object(sync_etf_history, "import_github", return_value=running),
                  patch.object(sys, "argv", ["sync", "--github", "--root", directory]),
                  patch.dict(os.environ, {"GITHUB_OUTPUT": str(Path(directory) / "output")})):
                sync_etf_history.main()
                self.assertEqual((Path(directory) / "output").read_text(encoding="utf-8"), f"need_collection={need}\n")

    def test_a_run_without_an_export_is_recovered_from_its_audit(self):
        body, manifest = b"<html>report</html>", {"us": [], "kr": [], "new": [], "etf": ["ETF", "000001", "YOUNG", "MISSING"]}
        canonical = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        proof = {**example_proof(), "body_sha256": hashlib.sha256(body).hexdigest(),
                 "manifest_sha256": hashlib.sha256(canonical).hexdigest()}
        audit = {"market-date-proof.json": json.dumps(proof).encode(), "email-body.html": body,
                 "report-manifest.json": json.dumps(manifest).encode()}
        with tempfile.TemporaryDirectory() as directory:
            started, finished = "2026-11-11T22:00:00Z", "2026-11-11T22:40:00Z"
            runs = [self.run_record(3, started, finished), self.run_record(4, started, finished, head_branch="test")]
            self.import_runs(directory, runs, {3: {"email-delivery-diagnostics-3": audit}, 4: {"etf-observation-4-1": {}}})
            saved = json.loads((Path(directory) / "2026-11-12.json").read_text(encoding="utf-8"))
            self.assertEqual((saved["source"]["kind"], saved["source"]["run_id"]), ("recovered_report_audit", 3))


if __name__ == "__main__":
    unittest.main()
