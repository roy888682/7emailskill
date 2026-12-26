"""Complete US ETF inventory, links and dated price histories.

The exchange's own symbol directory defines the universe. Naver's worldwide ETF
list supplies links, market value and an independent close, and Yahoo supplies
one complete daily history per fund. Funds collected here join only the return
comparison; the separate ATH and new-security tables keep their own universe.
"""
import json
import logging
import math
import random
import re
import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import requests

log = logging.getLogger(__name__)

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0",
      "Accept-Language": "ko-KR,ko;q=0.9"}
DIRECTORY_URL = "https://www.nasdaqtrader.com/dynamic/SymDir/"
DIRECTORY_FILES = (("nasdaqlisted.txt", "Symbol"), ("otherlisted.txt", "ACT Symbol"))
NAVER_LIST_URL = "https://api.stock.naver.com/etf/marketValue?page={page}&pageSize={size}"
NAVER_PAGE_SIZE = 60
# 5,885 funds were listed on 2026-12-26. A much smaller answer is a truncated
# or changed source, never a real shrinkage of the market.
MINIMUM_UNIVERSE = 4000
CHART_HOSTS = ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")
PRICE_BASIS = "Yahoo 제공 수정주가(auto_adjust)"
CLOSE_BASIS = "네이버 차트 종가·배당조정 미확인"
_EPOCH_ORDINAL = date(1970, 1, 1).toordinal()
_GENERIC_NAME = re.compile(r"(?:Common (?:Shares|Units|Stock)|Medium-Term|Units|Shares)\b", re.I)


# ── Universe ─────────────────────────────────────────────────────────────
def parse_symbol_directory(text, symbol_column):
    """Read one directory file by column name; an HTML error page has no such header."""
    lines = [line.strip("\r\n ") for line in text.splitlines() if line.strip()]
    header = lines[0].split("|") if lines else []
    if any(name not in header for name in (symbol_column, "Security Name", "ETF", "Test Issue")):
        raise ValueError("symbol directory has no recognizable header")
    if not lines[-1].startswith("File Creation Time"):
        raise ValueError("symbol directory is truncated")
    symbol, name, etf, test = (header.index(key) for key in
                               (symbol_column, "Security Name", "ETF", "Test Issue"))
    found = {}
    for line in lines[1:-1]:
        cells = line.split("|")
        if len(cells) != len(header):
            raise ValueError("symbol directory contains a malformed row")
        if cells[etf].strip() == "Y" and cells[test].strip() != "Y" and cells[symbol].strip():
            found[cells[symbol].strip()] = cells[name].strip() or cells[symbol].strip()
    return found


def official_us_etfs(attempts=3):
    """{ticker: name} for every ETF listed on NASDAQ, NYSE, NYSE Arca, Cboe and IEX."""
    funds = {}
    for filename, column in DIRECTORY_FILES:
        for attempt in range(1, attempts + 1):
            try:
                response = requests.get(DIRECTORY_URL + filename, headers=UA, timeout=20)
                if response.status_code != 200:
                    raise RuntimeError(f"HTTP {response.status_code}")
                funds.update(parse_symbol_directory(response.text, column))
                break
            except Exception as error:
                log.warning("미국 공식 상장목록 %s 재시도 %s/%s: %s", filename, attempt, attempts, error)
                if attempt == attempts:
                    raise RuntimeError(f"미국 공식 상장목록 {filename} 수집 실패: {error}") from error
                time.sleep(attempt)
    if len(funds) < MINIMUM_UNIVERSE:
        raise RuntimeError(f"US ETF directory is incomplete: {len(funds)} < {MINIMUM_UNIVERSE}")
    return funds


def _positive(value):
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def parse_naver_etf(row):
    """One Naver worldwide-ETF row as link, USD market value and dated close."""
    symbol, url = row.get("symbolCode"), row.get("endUrl")
    if (row.get("nationType") != "USA" or not isinstance(symbol, str) or not symbol
            or not isinstance(url, str) or not url.startswith("https://m.stock.naver.com/worldstock/")):
        return None
    return symbol, {"name": row.get("stockNameEng") or row.get("stockName") or symbol, "url": url,
                    "market_value_usd": _positive(row.get("marketValueRaw")),
                    "close": _positive(row.get("closePrice")),
                    "close_date": str(row.get("localTradedAt") or "")[:10] or None}


def naver_us_etfs(workers=6):
    """{ticker: {...}} for Naver's complete US ETF list, ordered by market value."""
    def page(number):
        error = None
        for attempt in range(3):
            try:
                response = requests.get(NAVER_LIST_URL.format(page=number, size=NAVER_PAGE_SIZE),
                                        headers=UA, timeout=15)
                if response.status_code != 200:
                    raise RuntimeError(f"HTTP {response.status_code}")
                data = response.json()
                if not isinstance(data.get("etfs"), list):
                    raise ValueError("ETF rows are missing")
                return data
            except Exception as caught:
                error = caught
                time.sleep(.5 * (attempt + 1))
        raise RuntimeError(f"네이버 미국 ETF 목록 {number}쪽 수집 실패: {error}")
    first = page(1)
    pages = -(-int(first.get("totalCount") or 0) // NAVER_PAGE_SIZE)
    with ThreadPoolExecutor(max_workers=workers) as executor:
        rest = list(executor.map(page, range(2, pages + 1)))
    funds = dict(filter(None, (parse_naver_etf(row) for data in (first, *rest) for row in data["etfs"])))
    if len(funds) < MINIMUM_UNIVERSE:
        raise RuntimeError(f"Naver US ETF list is incomplete: {len(funds)} < {MINIMUM_UNIVERSE}")
    return funds


def quote_page(ticker):
    """A working quote page for the few funds that Naver does not list."""
    return "https://finance.yahoo.com/quote/" + quote(ticker) + "/"


def display_name(ticker, official, recorded=None, listed=None):
    """The exchange's name, unless it only describes the share class or lost characters."""
    official = " ".join(str(official or "").split())
    if official and official != ticker and "?" not in official and not _GENERIC_NAME.match(official):
        return official
    for name in (recorded, listed):
        name = " ".join(str(name or "").split())
        if name and name != ticker and "?" not in name:
            return name
    return official or ticker


def last_saved_us_etfs(path="data/us-etf-metadata.json"):
    """Names from the committed metadata, used only when both live lists fail."""
    try:
        funds = json.loads(Path(path).read_text(encoding="utf-8"))["funds"]
        names = {ticker: values[0] or ticker for ticker, values in funds.items()}
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return {}
    return names if len(names) >= MINIMUM_UNIVERSE else {}


def us_etf_universe():
    """Return ({ticker: name}, {ticker: Naver row}, source label) or fail visibly."""
    try:
        quotes = naver_us_etfs()
    except Exception as error:
        log.warning("네이버 미국 ETF 목록을 쓰지 못합니다: %s", error)
        quotes = {}
    try:
        return official_us_etfs(), quotes, "거래소 공식 상장목록"
    except Exception as error:
        log.error("미국 공식 상장목록을 쓰지 못합니다: %s", error)
    if quotes:
        return {ticker: row["name"] for ticker, row in quotes.items()}, quotes, "네이버 미국 ETF 목록"
    saved = last_saved_us_etfs()
    if saved:
        return saved, quotes, "직전 저장 목록"
    raise RuntimeError("미국 ETF 전체 목록 수집 실패: 공식·네이버·직전 저장 목록을 모두 확보하지 못했습니다")


# ── Price histories ──────────────────────────────────────────────────────
class NoHistory(RuntimeError):
    """The provider answered definitively that it has no series for this symbol."""


def parse_chart(payload):
    """Return ordered dates with matching adjusted and raw closes from one response.

    The checks mirror the batch collector: an adjusted price never exceeds its raw
    close, and the adjustment ratio moves sharply only on a recorded corporate action.
    """
    chart = payload.get("chart") if isinstance(payload, dict) else None
    if not isinstance(chart, dict):
        raise ValueError("chart response is malformed")
    if chart.get("error"):
        raise NoHistory(str(chart["error"].get("description") or chart["error"])[:120])
    result = (chart.get("result") or [None])[0]
    if not isinstance(result, dict):
        raise NoHistory("chart response has no result")
    stamps = result.get("timestamp")
    if not stamps:
        raise NoHistory("chart response has no observations")
    offset = int(result["meta"].get("gmtoffset") or 0)
    raw = result["indicators"]["quote"][0].get("close") or []
    adjusted = ((result["indicators"].get("adjclose") or [{}])[0]).get("adjclose") or []
    if not len(stamps) == len(raw) == len(adjusted):
        raise ValueError("chart prices and dates have different lengths")
    if result["meta"].get("currency") not in (None, "USD"):
        raise ValueError("chart currency is not USD")

    def day(stamp):
        return _EPOCH_ORDINAL + (int(stamp) + offset) // 86400
    events = result.get("events") or {}
    actions = {day(event.get("date") or stamp) for kind in ("dividends", "splits", "capitalGains")
               for stamp, event in (events.get(kind) or {}).items()}
    observations = {}
    for stamp, close, price in zip(stamps, raw, adjusted):
        if close is None or price is None:
            continue
        close, price = float(close), float(price)
        if close == 0:
            continue  # A zero close is an untraded day, not a price.
        if not (math.isfinite(close) and math.isfinite(price)) or close <= 0 or not 0 < price <= close * 1.0001:
            raise ValueError("adjusted price is invalid or exceeds its raw close")
        observations[day(stamp)] = (price, close)  # A live bar replaces the same day's earlier one.
    if len(observations) < 2:
        raise NoHistory("fewer than two dated closes")
    days = sorted(observations)
    previous = None
    for current in days:
        price, close = observations[current]
        ratio = price / close
        if previous is not None and current not in actions and not .8 <= ratio / previous <= 1.2:
            raise ValueError("raw and adjusted price scales are mixed")
        previous = ratio
    return ([date.fromordinal(value) for value in days],
            [observations[value][0] for value in days], [observations[value][1] for value in days])


class ContradictedHistory(RuntimeError):
    """An independent series shows that this one mixes price scales or securities."""


# Naver publishes daily closes of US funds from July 2010 onward. Every older fund begins there.
REFERENCE_START, REFERENCE_FIRST_DAY = date(2010, 7, 1), date(2010, 7, 9)
REFERENCE_WINDOWS = ((15, 15, 5), (30, 400, 90))  # days before, days after, closes that may be wrong
UNCONFIRMED_MOVE_LIMIT = math.log(3)
OPENING_CLOSES = 10  # The first closes decide the lifetime return and carry most listing errors.


def unusual_moves(adjusted):
    """Positions whose next close lies far outside this fund's own daily range."""
    changes = [abs(math.log(after / before)) for before, after in zip(adjusted, adjusted[1:])]
    if not changes:
        return []
    typical = statistics.median(changes)
    early, later = min(.5, max(.08, 8 * typical)), min(.5, max(.18, 12 * typical))
    return [index for index, change in enumerate(changes) if change >= (early if index < OPENING_CLOSES else later)]


def review_history(dates, adjusted, raw, reference):
    """Check implausible one-day moves against an independent daily series.

    `reference(start, end)` returns {date: close}, or None when it cannot answer.
    Nothing is repaired: closes the reference contradicts for a while are treated as
    missing observations, prices from before the reference's first listed day belong to
    another security, and a lasting difference in scale makes the series unusable.
    Returns the usable (dates, adjusted, raw) and the reason for every exclusion.
    """
    first, excluded, notes = 0, set(), []
    position = {day: index for index, day in enumerate(dates)}
    for index in unusual_moves(adjusted):
        before, after = dates[index], dates[index + 1]
        if before < REFERENCE_START or index < first or {index, index + 1} & excluded:
            continue
        for days_before, days_after, tolerated in REFERENCE_WINDOWS:
            closes = reference(before - timedelta(days=days_before), after + timedelta(days=days_after)) or {}
            shared = {day: raw[position[day]] / close for day, close in sorted(closes.items()) if day in position}
            if closes and min(closes) == after:
                first = index + 1
                notes.append(f"{after} 상장 전 시세 제외")
                break
            if before not in shared or after not in shared:
                if abs(math.log(adjusted[index + 1] / adjusted[index])) >= UNCONFIRMED_MOVE_LIMIT:
                    first = index + 1
                    notes.append(f"{after} 이전 시세 확인 불가")
                break
            if abs(math.log(shared[after] / shared[before])) <= .1:
                break  # Both sources recorded the same move.
            scale = statistics.median(shared.values())
            wrong = [day for day, ratio in shared.items() if abs(math.log(ratio / scale)) > .05]
            right = [day for day in shared if day not in wrong]
            if len(shared) < 8 or not wrong or len(wrong) > tolerated or not right or right[-1] < wrong[-1]:
                continue  # Look further ahead before calling the difference lasting.
            if right[0] > before:
                if index >= OPENING_CLOSES:
                    continue
                first = position[right[0]]
            excluded.update(position[day] for day in wrong)
            notes.append(f"{wrong[0]}~{wrong[-1]} 오류 시세 {len(wrong)}일 제외")
            break
        else:
            raise ContradictedHistory(f"{after} 시세 급변이 독립 시세와 불일치")
    keep = [index for index in range(first, len(dates)) if index not in excluded]
    if len(keep) < 2:
        raise NoHistory("fewer than two closes remain after the independent check")
    return ([dates[index] for index in keep], [adjusted[index] for index in keep],
            [raw[index] for index in keep], notes)


def independent_history(closes, provider):
    """The independent closes as a fund's own history.

    They carry no distributions and sometimes miss a split, so every unusual move must
    also appear in the provider's raw closes. Without those, no such move is accepted.
    """
    dates = sorted(closes or ())
    prices = [closes[day] for day in dates]
    if len(dates) < 2:
        raise NoHistory("fewer than two independent closes")
    if dates[0] <= REFERENCE_FIRST_DAY:
        raise NoHistory("the fund is older than the independent closes")
    for index in unusual_moves(prices):
        before, after = dates[index], dates[index + 1]
        if before not in provider or after not in provider or abs(math.log(
                prices[index + 1] / prices[index] * provider[before] / provider[after])) > .1:
            raise ContradictedHistory(f"{after} 네이버 종가 급변도 확인 불가")
    return dates, prices


def usable_history(dates, adjusted, raw, reference, last):
    """Return (dates, adjusted, raw, notes, price basis) from the series that can be trusted.

    Yahoo knows some new listings by their last quote only, or keeps a wrong split. The
    independent closes then supply the whole history; two sources are never joined.
    """
    try:
        return *review_history(dates, adjusted, raw, reference), PRICE_BASIS
    except (NoHistory, ContradictedHistory) as error:
        try:
            days, closes = independent_history(reference(REFERENCE_START, last), dict(zip(dates, raw)))
        except (NoHistory, ContradictedHistory):
            raise error from None
        reason = error if dates else "Yahoo 일별 이력 없음"
        return days, closes, closes, [f"네이버 종가로 계산 · {reason}"], CLOSE_BASIS


class NaverCloses:
    """Independent daily closes for one bounded window of a fund's history."""

    def __init__(self, timeout=10):
        self.timeout, self.local, self.requests, self.unanswered = timeout, threading.local(), 0, 0

    def __call__(self, url, start, end):
        session = getattr(self.local, "session", None)
        if session is None:
            session = self.local.session = requests.Session()
            session.headers.update(UA)
        endpoint = "https://api.stock.naver.com/chart/foreign/item/" + quote(url.rstrip("/").rsplit("/", 1)[-1]) + "/day"
        self.requests += 1
        for attempt in range(2):
            try:
                response = session.get(endpoint, timeout=self.timeout, params={
                    "startDateTime": f"{start:%Y%m%d}0000", "endDateTime": f"{end:%Y%m%d}0000"})
                if response.status_code != 200:
                    raise RuntimeError(f"HTTP {response.status_code}")
                closes = {}
                for row in response.json():
                    price, stamp = _positive(row.get("closePrice")), str(row.get("localDate") or "")
                    if price is not None and len(stamp) == 8:
                        closes[date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:]))] = price
                return {day: price for day, price in closes.items() if start <= day <= end}
            except Exception as error:
                log.debug("네이버 일별 시세 조회 실패 %s: %s", endpoint, error)
                time.sleep(.5 * (attempt + 1))
        self.unanswered += 1
        return None


class ChartClient:
    """One keep-alive session per worker, with a shared pause after a rate limit."""

    def __init__(self, timeout=20):
        self.timeout, self.local, self.lock, self.resume_at = timeout, threading.local(), threading.Lock(), 0.0
        self.throttled = 0

    def _session(self):
        session = getattr(self.local, "session", None)
        if session is None:
            try:
                from curl_cffi import requests as browser_requests
                session = browser_requests.Session(impersonate="chrome")
            except Exception:
                session = requests.Session()
                session.headers.update(UA)
            self.local.session = session
        return session

    def __call__(self, symbol, attempt):
        pause = self.resume_at - time.monotonic()
        if pause > 0:
            time.sleep(pause + random.random())
        url = f"{CHART_HOSTS[attempt % len(CHART_HOSTS)]}/v8/finance/chart/{quote(symbol)}"
        response = self._session().get(url, timeout=self.timeout, params={
            "period1": 0, "period2": int(time.time()) + 86400, "interval": "1d",
            "events": "div,splits,capitalGains", "includeAdjustedClose": "true"})
        if response.status_code in (401, 403, 429, 999):
            with self.lock:
                self.throttled += 1
                self.resume_at = max(self.resume_at, time.monotonic() + min(60, 5 * 2 ** attempt))
            raise RuntimeError(f"rate limited: HTTP {response.status_code}")
        if response.status_code not in (200, 404):
            raise RuntimeError(f"HTTP {response.status_code}")
        return parse_chart(response.json())


def collect_histories(symbols, summarize, *, workers=16, attempts=4, budget_seconds=1500, client=None):
    """Summarize one complete history per symbol inside a bounded time budget.

    `summarize(symbol, dates, adjusted, raw)` runs in the worker, so only its small
    result is retained. It gets an empty history when the provider has none. Every
    unanswered symbol is returned with its reason; nothing is dropped silently and no
    price is carried over from another day.
    """
    client = client or ChartClient()
    deadline = time.monotonic() + budget_seconds
    results, failures, pending = {}, {}, list(dict.fromkeys(symbols))

    def one(symbol, attempt):
        if time.monotonic() > deadline:
            raise TimeoutError("collection time budget is exhausted")
        try:
            history = client(symbol, attempt)
        except NoHistory as error:
            try:
                return summarize(symbol, [], [], [])  # Another source may still know the fund.
            except NoHistory:
                raise error from None
        return summarize(symbol, *history)
    for attempt in range(attempts):
        if not pending or time.monotonic() > deadline:
            break
        if attempt:
            time.sleep(min(20, 3 * attempt))
        started, retry = time.monotonic(), []
        with ThreadPoolExecutor(max_workers=max(1, workers // (attempt + 1))) as executor:
            futures = {executor.submit(one, symbol, attempt): symbol for symbol in pending}
            for future in as_completed(futures):
                symbol = futures[future]
                try:
                    results[symbol] = future.result()
                    failures.pop(symbol, None)
                except (NoHistory, ContradictedHistory) as error:
                    failures[symbol] = f"{type(error).__name__}: {error}"
                except Exception as error:
                    failures[symbol] = f"{type(error).__name__}: {error}"[:160]
                    retry.append(symbol)
        log.info("미국 ETF 가격이력 %s차: 요청 %s · 누적 성공 %s · 재시도 대상 %s · %.0f초",
                 attempt + 1, len(pending), len(results), len(retry), time.monotonic() - started)
        pending = retry
    for symbol in pending:
        failures.setdefault(symbol, "TimeoutError: collection time budget is exhausted")
    return results, failures
