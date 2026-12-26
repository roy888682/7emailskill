"""Durable observations of the report's lifetime CAGR, without price backfilling.

This module intentionally uses only the standard library. Historical observations
are what was collected on that date, not today's recalculation of old prices.

A day is stored as columns (schema 2): one array per field in `id` order, or
{"values": [...], "codes": [...]} where few distinct values repeat. Only observed facts
are stored; returns, elapsed years, status and one-year eligibility always follow from
the exact dated prices. Days saved earlier as rows (schema 1) are kept as they are.
"""
import hashlib
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

KST = timezone(timedelta(hours=9))
SCHEMA = 2
SITE_SCHEMA = 2
METRIC = "lifetime_cagr_365.25"
SOURCE_REPOSITORY = "https://github.com/roy888682/7emailskill"
CURRENCIES = {"KR": "KRW", "US": "USD"}
UNKNOWN_STYLE = "미확인"
IDENTITY = re.compile(r"(?:KR|US):\S+")
PLAIN_COLUMNS = ("id", "name", "bond", "price_start_date", "initial_price", "latest_price")
CODED_COLUMNS = ("investment_area", "management_style", "price_end_date", "price_basis")
# One letter per collection day in a fund's chart file.
STATES = {"market_close": "c", "latest_available": "l", "unavailable": "u"}
NOT_COLLECTED = "-"
# BNK금융지주 is a stock. Its name begins like an ETF brand, so reports until 2026-12-26 recorded it as a fund.
NOT_FUNDS = frozenset({"KR:138930"})


@lru_cache(maxsize=None)
def _day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError(f"Invalid ISO date: {value!r}")
    return date.fromisoformat(value).toordinal()


def _number(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _timestamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Collection time must include a time zone")
    return result.astimezone(KST)


def _returns(identity, anchor, first, last, initial, latest):
    """Derive every published figure from the exact dated prices, or reject them."""
    if all(value is None for value in (first, last, initial, latest)):
        return {"cagr": None, "cumulative_return": None, "lifetime_years": None,
                "status": "unavailable", "eligible": False}
    start, end = _day(first), _day(last)
    if not start < end <= _day(anchor):
        raise ValueError(f"Invalid price interval: {identity}")
    if not (_number(initial) and _number(latest)) or min(initial, latest) <= 0:
        raise ValueError(f"Invalid price or CAGR: {identity}")
    years, growth = (end - start) / 365.25, latest / initial
    try:
        cagr = math.expm1(math.log(growth) / years) * 100
    except OverflowError:
        cagr = math.inf
    if not math.isfinite(cagr):
        raise ValueError(f"Invalid price or CAGR: {identity}")
    return {"cagr": cagr, "cumulative_return": (growth - 1) * 100, "lifetime_years": years,
            "status": "market_close" if last == anchor else "latest_available", "eligible": years >= 1}


def _coded(values):
    distinct = list(dict.fromkeys(values))
    codes = {value: code for code, value in enumerate(distinct)}
    return {"values": distinct, "codes": [codes[value] for value in values]}


def _expanded(column, size):
    if isinstance(column, dict):
        values, codes = column["values"], column["codes"]
        if any(type(code) is not int or not 0 <= code < len(values) for code in codes):
            raise ValueError("Snapshot column has an unknown code")
        column = [values[code] for code in codes]
    if not isinstance(column, list) or len(column) != size:
        raise ValueError("Snapshot columns have different lengths")
    return column


def make_snapshot(proof, candidates=(), collected_at=None, source=None):
    """Copy and independently verify every comparison candidate from a v3 audit."""
    if proof.get("version") != 3:
        raise ValueError("A version-3 market-date proof is required")
    collected = _timestamp(collected_at) if collected_at else datetime.now(KST)
    anchors = {country: proof["market_dates"][country] for country in ("US", "KR")}
    if any(_day(value) > collected.date().toordinal() for value in anchors.values()):
        raise ValueError("Market date is later than collection date")
    described = {}
    for row in candidates:
        country = row.get("country") or ("US" if row.get("market") == "US" else "KR")
        described[(country, str(row.get("ticker")))] = row
    counts = {country: 0 for country in anchors}
    seen, rows = set(), []
    for row in proof["etfs"]:
        country, ticker = row["country"], str(row["ticker"])
        identity = country + ":" + ticker
        if country not in anchors or not IDENTITY.fullmatch(identity) or identity in seen:
            raise ValueError("Missing or duplicate ETF identity")
        seen.add(identity)
        counts[country] += 1
        if type(row.get("in_comparison_universe")) is not bool:
            raise ValueError("Missing comparison membership")
        if not row["in_comparison_universe"]:
            continue
        if row.get("requested_market_date") != anchors[country]:
            raise ValueError(f"Market date mismatch: {identity}")
        observed = {"price_start_date": row.get("price_start_date"), "price_end_date": row.get("price_end_date"),
                    "initial_price": row.get("initial_adjusted_price"), "latest_price": row.get("latest_adjusted_price")}
        claimed = {"cagr": row.get("lifetime_cagr"), "lifetime_years": row.get("lifetime_years")}
        if row.get("date_status") == "unavailable":
            if any(value is not None for value in (*observed.values(), *claimed.values())):
                raise ValueError(f"Unavailable ETF contains prices/returns: {identity}")
        else:
            exact = _returns(identity, anchors[country], *observed.values())
            if exact["status"] == "unavailable" or not all(_number(value) for value in claimed.values()):
                raise ValueError(f"Invalid price or CAGR: {identity}")
            if not math.isclose(claimed["lifetime_years"], exact["lifetime_years"], rel_tol=1e-12, abs_tol=1e-12):
                raise ValueError(f"Incorrect elapsed years: {identity}")
            if not math.isclose(claimed["cagr"], exact["cagr"], rel_tol=1e-10, abs_tol=1e-8):
                raise ValueError(f"CAGR differs from exact dated prices: {identity}")
            if row.get("date_status") != exact["status"]:
                raise ValueError(f"Incorrect fallback status: {identity}")
            if not row.get("price_basis") or row.get("price_currency") != CURRENCIES[country]:
                raise ValueError(f"Missing price basis/currency: {identity}")
        info = described.get((country, ticker), row)
        bond = row.get("bond_etf") if row.get("bond_etf") is not None else info.get("bond_etf")
        if bond not in (True, False, None):
            raise ValueError(f"Invalid bond classification: {identity}")
        style = row.get("management_style")
        rows.append({"id": identity, "name": str(info.get("name") or ticker), "bond": None if bond is None else int(bond),
                     "investment_area": str(info.get("area_label") or info.get("investment_area")
                                            or info.get("industry") or ""),
                     "management_style": None if style in (None, "", UNKNOWN_STYLE) else style,
                     "price_basis": row.get("price_basis"), **observed})
    if counts != proof.get("counts"):
        raise ValueError("ETF inventory counts do not match the proof")
    rows.sort(key=lambda row: row["id"])
    if [row["id"] for row in rows] != sorted(proof.get("comparison_universe", [])) or not rows:
        raise ValueError("ETF comparison inventory is incomplete or empty")
    columns = {key: [row[key] for row in rows] for key in PLAIN_COLUMNS}
    columns.update({key: _coded([row[key] for row in rows]) for key in CODED_COLUMNS})
    return {"schema_version": SCHEMA, "metric": METRIC,
            "date": collected.date().isoformat(), "collected_at": collected.isoformat(),
            "market_dates": anchors, "source": source or {"kind": "prepared_report"},
            "body_sha256": proof.get("body_sha256"),
            "counts": {country: sum(row["id"].startswith(country) for row in rows) for country in CURRENCIES},
            "columns": columns}


def _column_rows(snapshot):
    columns = snapshot["columns"]
    size = len(columns["id"])
    if set(columns) != {*PLAIN_COLUMNS, *CODED_COLUMNS}:
        raise ValueError("Snapshot columns are missing or unknown")
    names = list(columns)
    for values in zip(*(_expanded(columns[name], size) for name in names)):
        yield dict(zip(names, values))


def validate_snapshot(snapshot):
    """Verify a stored day of either schema and return it with complete rows.

    The stored form is what gets saved; the returned `rows` additionally carry every
    figure derived from the exact prices, so readers never depend on the file layout.
    """
    schema = snapshot.get("schema_version")
    if schema not in (1, SCHEMA) or snapshot.get("metric") != METRIC:
        raise ValueError("Unsupported snapshot schema/metric")
    if snapshot["date"] != _timestamp(snapshot["collected_at"]).date().isoformat():
        raise ValueError("Snapshot date must be the Korean collection date")
    anchors = snapshot["market_dates"]
    if set(anchors) != set(CURRENCIES) or any(_day(value) > _day(snapshot["date"]) for value in anchors.values()):
        raise ValueError("Market date is later than collection date")
    rows, previous = [], ""
    stored = sorted(snapshot["rows"], key=lambda row: row["id"]) if schema == 1 else _column_rows(snapshot)
    for row in stored:
        identity = row["id"]
        if not isinstance(identity, str) or not IDENTITY.fullmatch(identity) or identity <= previous:
            raise ValueError("Snapshot identity mismatch")
        previous = identity
        country, ticker = identity.split(":", 1)
        exact = _returns(identity, anchors[country], row["price_start_date"], row["price_end_date"],
                         row["initial_price"], row["latest_price"])
        if schema == 1:
            if (row["country"], row["ticker"], row["market_date"]) != (country, ticker, anchors[country]):
                raise ValueError("Snapshot identity mismatch")
            if row["status"] != exact["status"] or row.get("eligible") is not exact["eligible"]:
                raise ValueError("Snapshot eligibility does not match exact years")
            if exact["status"] != "unavailable" and row["currency"] != CURRENCIES[country]:
                raise ValueError(f"Missing price basis/currency: {identity}")
            for key, tolerance in (("lifetime_years", 1e-12), ("cagr", 1e-10)):
                if (row[key] is None) != (exact[key] is None) or exact[key] is not None and not (
                        _number(row[key]) and math.isclose(row[key], exact[key], rel_tol=tolerance, abs_tol=tolerance * 100)):
                    raise ValueError(f"CAGR differs from exact dated prices: {identity}")
                exact[key] = row[key]  # What that day's report published, to the last digit.
        elif row["bond"] not in (None, 0, 1):
            raise ValueError(f"Invalid bond classification: {identity}")
        if not isinstance(row["name"], str) or not row["name"]:
            raise ValueError(f"Missing ETF name: {identity}")
        if exact["status"] != "unavailable" and not row["price_basis"]:
            raise ValueError(f"Missing price basis/currency: {identity}")
        bond = row.get("bond")
        rows.append({"id": identity, "country": country, "ticker": ticker, "name": row["name"],
                     "investment_area": row["investment_area"] or "",
                     "management_style": row["management_style"] or UNKNOWN_STYLE,
                     "bond": None if bond is None else bool(bond), "market_date": anchors[country],
                     "price_start_date": row["price_start_date"], "price_end_date": row["price_end_date"],
                     "initial_price": row["initial_price"], "latest_price": row["latest_price"],
                     "price_basis": row["price_basis"], "currency": CURRENCIES[country], **exact})
    if not rows:
        raise ValueError("ETF comparison inventory is incomplete or empty")
    if schema != 1 and snapshot["counts"] != {
            country: sum(row["country"] == country for row in rows) for country in CURRENCIES}:
        raise ValueError("ETF inventory counts do not match the snapshot")
    return {**{key: value for key, value in snapshot.items() if key != "columns"}, "rows": rows}


def snapshot_from_audit(proof_bytes, html_bytes, manifest_bytes, collected_at, source):
    """Recover only real report audits bound to their exact HTML and inventory."""
    proof, manifest = json.loads(proof_bytes), json.loads(manifest_bytes)
    canonical = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if proof.get("body_sha256") != hashlib.sha256(html_bytes).hexdigest():
        raise ValueError("Recovered report body hash mismatch")
    if proof.get("manifest_sha256") != hashlib.sha256(canonical).hexdigest():
        raise ValueError("Recovered report inventory hash mismatch")
    snapshot = make_snapshot(proof, collected_at=collected_at, source=source)
    rows = validate_snapshot(snapshot)["rows"]
    # Reports list every fund since 2026-12; earlier ones listed only funds with one year of prices.
    accepted = (sorted(row["ticker"] for row in rows), sorted(row["ticker"] for row in rows if row["eligible"]))
    if sorted(manifest.get("etf", [])) not in accepted:
        raise ValueError("Recovered ranking differs from comparison inventory")
    return snapshot


def _json_text(payload):
    """Compact JSON; a stored day keeps one column per line, so Git compares it cheaply."""
    def compact(value):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if not isinstance(payload, dict) or not isinstance(payload.get("columns"), dict):
        return compact(payload) + "\n"
    lines = [compact(key) + ":" + compact(value) for key, value in payload.items() if key != "columns"]
    columns = [compact(key) + ":" + compact(value) for key, value in payload["columns"].items()]
    return "{" + ",\n".join(lines) + ',\n"columns":{\n' + ",\n".join(columns) + "\n}}\n"


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _json_text(payload).encode("utf-8")
    if path.exists() and path.read_bytes() == data:
        return False
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)
    return True


def save_snapshot(snapshot, directory):
    """Keep one observation per day: the newest, unless it lost much of an earlier one."""
    def priced(checked):
        return sum(row["status"] != "unavailable" for row in checked["rows"])
    checked = validate_snapshot(snapshot)
    path = Path(directory) / (snapshot["date"] + ".json")
    if path.exists():
        existing = validate_snapshot(json.loads(path.read_text(encoding="utf-8")))
        if _timestamp(existing["collected_at"]) >= _timestamp(snapshot["collected_at"]):
            return False
        if priced(checked) < priced(existing) * .9:
            print(f"Kept the fuller {snapshot['date']} observation: {priced(existing)} priced ETFs, not {priced(checked)}")
            return False
    return write_json(path, snapshot)


def fund_file(identity):
    """US:PRN -> US-PRN.json; the page derives the same name (model.mjs, fundFile)."""
    return re.sub(r"[^0-9A-Za-z.-]", "-", identity) + ".json"


def build_site_data(history_directory, output_directory):
    """Write what the page loads: a light index of all funds and one small file per fund.

    Everything here is regenerated from the stored days, so it is published but not kept in Git.
    """
    directory = Path(output_directory)
    dates, funds, latest = [], {}, None
    for path in sorted(Path(history_directory).glob("????-??-??.json")):
        latest = validate_snapshot(json.loads(path.read_text(encoding="utf-8")))
        collected = _day(latest["date"])
        for row in latest.pop("rows"):
            if row["id"] in NOT_FUNDS:
                continue
            fund = funds.setdefault(row["id"], {"first": len(dates), "cagr": [], "cumulative": [], "lag": [], "state": []})
            missing = len(dates) - fund["first"] - len(fund["state"])
            for key in ("cagr", "cumulative", "lag"):
                fund[key].extend([None] * missing)
            fund["state"].extend(NOT_COLLECTED * missing)
            # A shorter history than one year has a cumulative return but no annualized one.
            fund["cagr"].append(row["cagr"] if row["eligible"] else None)
            fund["cumulative"].append(row["cumulative_return"])
            fund["lag"].append(None if row["price_end_date"] is None else collected - _day(row["price_end_date"]))
            fund["state"].append(STATES[row["status"]])
            known = fund.get("row")
            if known:  # A recovered audit describes its funds less completely than a report export.
                if row["name"] == row["ticker"]:
                    row["name"] = known["name"]
                row["investment_area"] = row["investment_area"] or known["investment_area"]
                row["bond"] = known["bond"] if row["bond"] is None else row["bond"]
            fund["row"], fund["observed"] = row, latest["date"]
        dates.append(latest["date"])
    written = set()
    for identity, fund in sorted(funds.items()):
        name = fund_file(identity)
        written.add(name)
        write_json(directory / "history" / name, {
            "schema_version": SITE_SCHEMA, "id": identity, "first": dates[fund["first"]], "last": fund["observed"],
            "cagr": fund["cagr"], "cumulative": fund["cumulative"], "lag": fund["lag"], "state": "".join(fund["state"])})
    if (directory / "history").is_dir():
        for path in (directory / "history").glob("*.json"):
            if path.name not in written:
                path.unlink()  # Left over from an earlier build of this generated folder.
    rows = [(identity, funds[identity]) for identity in sorted(funds)]
    columns = {
        "id": [identity for identity, _ in rows],
        "name": [fund["row"]["name"] for _, fund in rows],
        "area": _coded([fund["row"]["investment_area"] for _, fund in rows]),
        "style": _coded([fund["row"]["management_style"] for _, fund in rows]),
        "bond": [None if fund["row"]["bond"] is None else int(fund["row"]["bond"]) for _, fund in rows],
        "start": [fund["row"]["price_start_date"] for _, fund in rows],
        "end": _coded([fund["row"]["price_end_date"] for _, fund in rows]),
        "cagr": [fund["cagr"][-1] for _, fund in rows],
        "cumulative": [fund["cumulative"][-1] for _, fund in rows],
        "status": _coded([fund["row"]["status"] for _, fund in rows]),
        "observed": _coded([fund["observed"] for _, fund in rows])}
    index = {"schema_version": SITE_SCHEMA, "metric": METRIC, "timezone": "Asia/Seoul",
             "source_repository": SOURCE_REPOSITORY, "updated_at": latest["collected_at"] if latest else None,
             "market_dates": latest["market_dates"] if latest else {}, "dates": dates, "columns": columns}
    write_json(directory / "index.json", index)
    return index
