"""Slow-changing US ETF facts, kept in the repository and refreshed a little per run.

Yahoo answers one fund per request and throttles after several hundred, so the
complete market cannot be described from scratch every morning. Category, issuer,
inception and the management-style finding are recorded with the day they were
checked; prices and returns are never stored here.
"""
import json
import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

if __package__:
    from . import etf_strategy
else:
    import etf_strategy

log = logging.getLogger(__name__)

SCHEMA = 1
PATH = Path("data/us-etf-metadata.json")
FIELDS = ("name", "category", "family", "inception", "style", "checked")
# A complete record is stable for months; a new fund's record fills in within days.
COMPLETE_DAYS, INCOMPLETE_DAYS = 120, 7


def load(path=PATH):
    """Return {ticker: record}; an absent or damaged file means nothing is known yet."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data["schema_version"] != SCHEMA or tuple(data["fields"]) != FIELDS:
            raise ValueError("unsupported ETF metadata schema")
        return {ticker: dict(zip(FIELDS, values)) for ticker, values in data["funds"].items()}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        log.warning("미국 ETF 기본정보 파일을 쓰지 못합니다: %s", error)
        return {}


def save(records, path=PATH):
    """Write one fund per line, so a daily change stays a small readable diff."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(ticker) + ":" + json.dumps([records[ticker].get(field) for field in FIELDS],
                                                    ensure_ascii=False, separators=(",", ":"))
             for ticker in sorted(records)]
    text = ('{"schema_version":%d,"fields":%s,"funds":{\n' % (SCHEMA, json.dumps(FIELDS, separators=(",", ":")))
            + ",\n".join(lines) + "\n}}\n")
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(text.encode("utf-8"))
    temporary.replace(path)
    return True


def _text(value):
    text = re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""
    return text or None


def record_from_info(ticker, info, today):
    """Reduce one provider answer to the recorded facts, without its descriptive prose."""
    inception = info.get("fundInceptionDate")
    if isinstance(inception, bool) or not isinstance(inception, (int, float)) or not math.isfinite(inception) or inception <= 0:
        inception = None
    else:
        inception = datetime.fromtimestamp(inception, tz=timezone.utc).date().isoformat()
    style = etf_strategy.management_style_metadata({"ticker": ticker, "market": "US"}, info)
    return {"name": _text(info.get("longName")), "category": _text(info.get("category")),
            "family": _text(info.get("fundFamily")), "inception": inception,
            "style": etf_strategy.recorded_style_code(style), "checked": today}


def _due(record, today):
    if record is None:
        return True
    try:
        age = (date.fromisoformat(today) - date.fromisoformat(record["checked"])).days
    except (TypeError, ValueError, KeyError):
        return True
    return age >= (COMPLETE_DAYS if record.get("category") and record.get("inception") else INCOMPLETE_DAYS)


def refresh(records, tickers, *, limit=300, budget_seconds=120, workers=4, today=None, fetch=None, progress=None):
    """Describe unknown funds first, then the oldest records, inside fixed limits.

    A throttled or failed lookup leaves the previous record untouched and stops
    nothing else: this information never decides whether a fund is reported.
    """
    today = today or (datetime.now(timezone.utc) + timedelta(hours=9)).date().isoformat()
    if fetch is None:
        import yfinance

        def fetch(ticker):
            return yfinance.Ticker(ticker).info
    due = [ticker for ticker in dict.fromkeys(tickers) if _due(records.get(ticker), today)]
    due.sort(key=lambda ticker: (records.get(ticker) or {}).get("checked") or "")
    selected, deadline = due[:limit], time.monotonic() + budget_seconds
    throttled, counts, lock = threading.Event(), {"updated": 0, "failed": 0, "skipped": 0}, threading.Lock()

    def one(ticker):
        if throttled.is_set() or time.monotonic() > deadline:
            result = "skipped"
        else:
            try:
                info = fetch(ticker)
                if not isinstance(info, dict) or not info.get("quoteType"):
                    raise ValueError("answer without a fund")  # Yahoo's reply while it is refusing requests.
                record = record_from_info(ticker, info, today)
                result = "updated"
            except Exception as error:
                if "RateLimit" in type(error).__name__ or "429" in str(error):
                    throttled.set()
                result = "failed"
        with lock:
            if result == "updated":
                previous = records.get(ticker) or {}
                # A temporarily missing field never erases a fact already recorded.
                records[ticker] = {key: record[key] if record[key] is not None else previous.get(key)
                                   for key in FIELDS}
            counts[result] += 1
            if progress is not None and counts["updated"] and counts["updated"] % 250 == 0:
                progress(records, counts)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        list(executor.map(one, selected))
    counts.update(due=len(due), throttled=throttled.is_set())
    log.info("미국 ETF 기본정보 갱신: %s", json.dumps(counts, ensure_ascii=False))
    return counts
