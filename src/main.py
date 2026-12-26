#!/usr/bin/env python3
import os, smtplib, logging, time, io, re, json, bisect, math
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from email.mime.application import MIMEApplication
from email.policy import SMTP
from email.utils import formatdate, make_msgid, getaddresses
from pathlib import Path

if __package__:
    from . import (email_layout, email_flags, report_inline, native_email, us_naver_links, etf_strategy, etf_history,
                   etf_labels, us_etf_market, us_etf_metadata)
else:
    import email_layout, email_flags, report_inline, native_email, us_naver_links, etf_strategy, etf_history
    import etf_labels, us_etf_market, us_etf_metadata
from datetime import datetime, timedelta, date, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed

# ── 한국 업종 정적 매핑표 ────────────────────────────────────────────
# 네이버의 실제 공개 API에는 종목→업종명을 직접 주는 창구가 없음이 확인됨
# (2026-09-22 확정: 5가지 API 방식 전부 실패 - 마지막 시도는 다른 개발자의
#  자체 백엔드 주소를 잘못 참조한 것으로 404 확정). 그래서 ATH 후보에 자주
# 등장하는 시가총액 상위권 종목 위주로 직접 정리한 정적 표를 사용함.
# 표에 없는 일반주는 Yahoo 업종 메타데이터를 보강하고, 실패하면 미확인으로 표시함.
KR_INDUSTRY_STATIC = {
    "005930":"반도체", "000660":"반도체", "042700":"반도체장비",
    "403870":"반도체장비", "112040":"반도체장비", "039030":"반도체장비",
    "373220":"이차전지", "006400":"전자부품", "247540":"이차전지소재",
    "086520":"이차전지소재", "066970":"반도체장비",
    "207940":"바이오", "068270":"바이오", "196170":"바이오",
    "128940":"제약", "185750":"제약", "145020":"제약", "096530":"제약",
    "091990":"바이오", "298380":"바이오", "141080":"바이오",
    "214150":"의료기기",
    "005380":"자동차", "000270":"자동차", "012330":"자동차부품",
    "204320":"자동차부품", "018880":"자동차부품",
    "035420":"인터넷", "035720":"인터넷", "036570":"게임",
    "251270":"게임", "293490":"게임", "263750":"게임",
    "105560":"금융", "055550":"금융", "086790":"금융", "316140":"금융",
    "032830":"보험", "000810":"보험",
    "003550":"지주회사", "034730":"지주회사", "028050":"건설",
    "005490":"철강", "051910":"화학", "011170":"화학", "004020":"철강",
    "010130":"비철금속", "003670":"이차전지소재",
    "009540":"조선", "042660":"조선", "010140":"조선",
    "066570":"전자", "009150":"전자부품",
    "096770":"정유화학", "010950":"정유", "015760":"전력",
    "267250":"조선기자재",
    "017670":"통신", "030200":"통신", "032640":"통신",
    "352820":"엔터", "041510":"엔터", "122870":"엔터", "035900":"엔터",
    "090430":"화장품", "051900":"생활용품", "097950":"식품", "271560":"식품",
    "011200":"해운", "047050":"무역", "023530":"유통",
    "018260":"IT서비스", "058470":"반도체장비",
}

INDUSTRY_KR = {
    # GICS 11개 섹터
    "Technology":"기술","Healthcare":"헬스케어","Financial Services":"금융",
    "Consumer Cyclical":"경기소비재","Consumer Defensive":"필수소비재",
    "Industrials":"산업재","Energy":"에너지","Utilities":"유틸리티",
    "Real Estate":"부동산","Basic Materials":"소재","Communication Services":"커뮤니케이션서비스",
    # 세부 업종 (자주 등장하는 항목)
    "Semiconductors":"반도체","Semiconductor Equipment & Materials":"반도체 장비·소재",
    "Software—Infrastructure":"소프트웨어(인프라)","Software—Application":"소프트웨어(응용)",
    "Internet Content & Information":"인터넷 콘텐츠·정보","Internet Retail":"인터넷 소매",
    "Banks—Regional":"지역은행","Banks—Diversified":"종합은행",
    "Insurance—Diversified":"복합보험","Insurance—Property & Casualty":"손해보험",
    "Insurance—Life":"생명보험","Insurance—Specialty":"전문보험","Insurance Brokers":"보험중개",
    "Asset Management":"자산운용","Capital Markets":"자본시장",
    "Drug Manufacturers—General":"제약","Drug Manufacturers—Specialty & Generic":"특수·제네릭 제약",
    "Biotechnology":"바이오기술","Medical Devices":"의료기기","Medical Instruments & Supplies":"의료기기·용품",
    "Healthcare Plans":"건강보험","Diagnostics & Research":"진단·연구","Medical Care Facilities":"의료시설",
    "Specialty Retail":"전문소매","Discount Stores":"할인점","Restaurants":"외식업",
    "Auto Manufacturers":"자동차 제조","Auto Parts":"자동차 부품",
    "Aerospace & Defense":"항공우주·방위","Airlines":"항공",
    "Oil & Gas Integrated":"석유·가스(종합)","Oil & Gas E&P":"석유·가스 탐사생산",
    "Oil & Gas Midstream":"석유·가스 미드스트림","Oil & Gas Refining & Marketing":"정유·마케팅",
    "Oil & Gas Equipment & Services":"석유·가스 장비·서비스",
    "Utilities—Regulated Electric":"전력유틸리티","Utilities—Diversified":"종합유틸리티",
    "REIT—Diversified":"복합리츠","REIT—Retail":"리테일리츠","REIT—Residential":"주거리츠",
    "REIT—Office":"오피스리츠","REIT—Industrial":"산업용리츠","REIT—Healthcare Facilities":"헬스케어리츠",
    "Telecom Services":"통신서비스","Entertainment":"엔터테인먼트",
    "Electronic Gaming & Multimedia":"게임·멀티미디어","Consumer Electronics":"가전",
    "Specialty Chemicals":"특수화학","Chemicals":"화학","Building Materials":"건축자재",
    "Packaging & Containers":"포장재","Beverages—Non-Alcoholic":"음료(무알코올)",
    "Beverages—Wineries & Distilleries":"주류","Beverages—Brewers":"맥주",
    "Packaged Foods":"가공식품","Farm Products":"농산물",
    "Household & Personal Products":"생활용품","Apparel Manufacturing":"의류제조",
    "Apparel Retail":"의류소매","Footwear & Accessories":"신발·액세서리",
    "Credit Services":"신용서비스","Information Technology Services":"IT서비스",
    "Communication Equipment":"통신장비","Electronic Components":"전자부품",
    "Computer Hardware":"컴퓨터하드웨어","Scientific & Technical Instruments":"과학기술기기",
    "Industrial Distribution":"산업유통","Specialty Industrial Machinery":"특수산업기계",
    "Farm & Heavy Construction Machinery":"농기계·중장비","Metal Fabrication":"금속가공",
    "Railroads":"철도","Trucking":"화물운송","Integrated Freight & Logistics":"물류",
    "Marine Shipping":"해운","Waste Management":"폐기물관리",
    "Engineering & Construction":"엔지니어링·건설","Conglomerates":"복합기업",
    "Staffing & Employment Services":"인력파견","Security & Protection Services":"보안서비스",
    "Specialty Business Services":"전문비즈니스서비스","Consulting Services":"컨설팅서비스",
    "Gold":"금","Silver":"은","Copper":"구리","Steel":"철강","Aluminum":"알루미늄",
    "Lodging":"숙박","Resorts & Casinos":"리조트·카지노","Travel Services":"여행서비스",
    "Personal Services":"개인서비스","Education & Training Services":"교육·훈련서비스",
    "Tobacco":"담배","Confectioners":"제과","Grocery Stores":"식료품점",
    "Home Improvement Retail":"홈인테리어 소매","Department Stores":"백화점",
}

def get_us_industry(ticker: str):
    """yfinance sector/industry 정보를 한글로 매핑해서 반환 (사전에 없으면 영문 그대로)"""
    try:
        info = yf.Ticker(ticker).info
        ind = info.get("industry") or info.get("sector")
        if not ind: return None
        return INDUSTRY_KR.get(ind, ind)
    except Exception:
        return None
import pytz, yfinance as yf, requests
import pandas as pd
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)
KST = pytz.timezone("Asia/Seoul")
UA  = {"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0",
       "Accept-Language":"ko-KR,ko;q=0.9"}

SNAPSHOT_FILE = "data/daily_snapshots.json"

def load_snapshots() -> dict:
    """거래일별 스냅샷 로드. 구조: {"US":{"2026-06-26":["AAPL",...]}, "KR":{...}}"""
    try:
        if os.path.exists(SNAPSHOT_FILE):
            with open(SNAPSHOT_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        log.warning(f"스냅샷 로드 실패: {e}")
    return {"US": {}, "KR": {}}

def save_snapshots(snapshots: dict) -> None:
    try:
        os.makedirs("data", exist_ok=True)
        with open(SNAPSHOT_FILE, "w", encoding="utf-8") as f:
            json.dump(snapshots, f, ensure_ascii=False, indent=2)
        log.info("스냅샷 저장 완료")
    except Exception as e:
        log.error(f"스냅샷 저장 실패: {e}")

def compute_new_tickers(stocks: list, snapshots: dict, market_key: str, date_key: str):
    """
    같은 거래일(date_key)을 몇 번 재실행해도 항상 동일한 결과가 나오도록,
    '바로 직전 거래일' 스냅샷과만 비교한다 (누적 이력 전체와 비교하지 않음).
    """
    bucket = snapshots.setdefault(market_key, {})

    # date_key보다 엄격히 이전인 날짜들 중 최신 날짜 = 직전 거래일
    prior_dates = sorted(d for d in bucket if d < date_key)
    prev_set = set(bucket[prior_dates[-1]]) if prior_dates else None

    today_set = {s["ticker"] for s in stocks}

    if prev_set is None:
        # 최초 실행 → 오늘을 baseline으로만 저장, 신규 없음 (전부 신규 처리 안 함)
        new_set = set()
    else:
        new_set = today_set - prev_set

    # 오늘 거래일 스냅샷은 항상 "전체 후보 목록"으로 덮어쓴다 (재실행해도 동일 결과 보장)
    bucket[date_key] = sorted(today_set)

    new_stocks = [s for s in stocks if s["ticker"] in new_set]
    return new_stocks

def compute_streak_counts(snapshots: dict, market_key: str) -> dict:
    """
    별도 DB 없이 daily_snapshots.json만 재활용.
    각 티커가 저장된 거래일 스냅샷에 총 며칠 등장했는지 세기만 하면 됨 (오늘 포함).
    """
    counts = {}
    for date_key, tickers in snapshots.get(market_key, {}).items():
        for tk in tickers:
            counts[tk] = counts.get(tk, 0) + 1
    return counts

def new_tickers_html(new_us: list, new_kr: list) -> str:
    return email_layout.new_summary(new_us, new_kr)

DOW30={"AAPL","MSFT","UNH","GS","HD","AMGN","CAT","CRM","CVX","BA",
       "MCD","HON","V","JPM","AXP","MRK","IBM","MMM","NKE","JNJ",
       "TRV","WMT","PG","VZ","DIS","KO","DOW","CSCO","WBA","NVDA"}

# ── 공통 ──────────────────────────────────────────────
def get_usd_krw():
    try:
        h=yf.Ticker("USDKRW=X").history(period="5d",auto_adjust=True)
        r=float(h["Close"].iloc[-1]); log.info(f"USD/KRW:{r:,.1f}"); return r
    except: return 1380.0

def get_market_indices():
    """S&P500, KOSPI 지수 + 전일대비 등락률 조회 (실패시 None)"""
    import math
    result = {"sp500": None, "kospi": None, "sp500_chg": None, "kospi_chg": None}
    try:
        h = yf.Ticker("^GSPC").history(period="5d", auto_adjust=True)["Close"].dropna()
        last = float(h.iloc[-1]); prev = float(h.iloc[-2])
        if not math.isnan(last) and not math.isnan(prev):
            result["sp500"] = last
            result["sp500_chg"] = round((last - prev) / prev * 100, 2)
    except Exception as e:
        log.warning(f"S&P500 조회 실패: {e}")
    try:
        h = yf.Ticker("^KS11").history(period="5d", auto_adjust=True)["Close"].dropna()
        last = float(h.iloc[-1]); prev = float(h.iloc[-2])
        if not math.isnan(last) and not math.isnan(prev):
            result["kospi"] = last
            result["kospi_chg"] = round((last - prev) / prev * 100, 2)
    except Exception as e:
        log.warning(f"KOSPI 조회 실패: {e}")
    log.info(f"S&P500:{result['sp500']}({result['sp500_chg']}%) KOSPI:{result['kospi']}({result['kospi_chg']}%)")
    return result

def date_str(d):
    if d is None: return "확인불가"
    return d.strftime(f"%Y년 %m월 %d일({'월화수목금토일'[d.weekday()]})")

def prev_weekday(d):
    p=d-timedelta(days=1)
    while p.weekday()>=5: p-=timedelta(days=1)
    return p

def get_trading_info():
    today=datetime.now(KST).date(); expected=prev_weekday(today)
    def lt(sym):
        try:
            h=yf.Ticker(sym).history(period="10d",auto_adjust=True)
            if h.empty: return None
            # 수동 재발송이 장중이어도 직전 평일을 넘는 미완성 거래일은 기준일로 쓰지 않음.
            dates=[d.date() if hasattr(d,"date") else d for d in h.index]
            past=[d for d in dates if d<=expected]
            return max(past) if past else None
        except: return None
    us_last=lt("SPY"); kr_last=lt("005930.KS")
    us_hol=(us_last!=expected) if us_last else False
    kr_hol=(kr_last!=expected) if kr_last else False
    def hm(exp,act,mkt):
        if not act: return ""
        return f"직전 영업일({date_str(exp)})이 {mkt} 휴장이므로 직직전 영업일 기준: {date_str(act)}"
    log.info(f"오늘:{today} 직전평일:{expected} US:{us_last}(휴:{us_hol}) KR:{kr_last}(휴:{kr_hol})")
    return {"expected":expected,"us_last":us_last,"kr_last":kr_last,
            "us_last_str":date_str(us_last),"kr_last_str":date_str(kr_last),
            "us_holiday":us_hol,"kr_holiday":kr_hol,
            "us_holiday_msg":hm(expected,us_last,"미국") if us_hol else "",
            "kr_holiday_msg":hm(expected,kr_last,"한국") if kr_hol else ""}

# ── 미국: 2단계 yfinance ──────────────────────────────
# ══ ETF 전용 섹션용 헬퍼 ══════════════════════════════════════════════════
# 한국 ETF 상세(ETFBase) 응답 필드명은 공개 문서에 없어서, 후보 키를 여러 개 시도하고
# 첫 응답 구조를 로그([진단ETF])로 남김. 못 찾으면 "-" 또는 대체값(브랜드→운용사,
# 최초 거래일→설립일)으로 채움.

ETF_PERIOD_FIELDS = {"ytd": "return_ytd", "1y": "return1y", "2y": "return2y",
                     "3y": "return3y", "10y": "return10y"}


def _etf_period_targets(end):
    """Use each ETF's actual last observation, including honest stale-date fallback."""
    targets = {"ytd": date(end.year - 1, 12, 31)}
    for years in (1, 2, 3, 10):
        try:
            targets[f"{years}y"] = end.replace(year=end.year - years)
        except ValueError:  # February 29 has no counterpart in a non-leap year.
            targets[f"{years}y"] = end.replace(year=end.year - years, day=28)
    return targets


def _etf_period_returns(dates, closes):
    """Exact cumulative-return evidence; holidays use the last preceding close."""
    result = {key: None for key in ETF_PERIOD_FIELDS}
    if not dates or len(dates) != len(closes) or len(dates) < 2:
        return result
    end = dates[-1]
    for key, target in _etf_period_targets(end).items():
        index = bisect.bisect_right(dates, target) - 1
        if index < 0:
            continue  # An inception-year return must never be relabelled as YTD.
        try:
            start_price, end_price = float(closes[index]), float(closes[-1])
            if (isinstance(closes[index], bool) or isinstance(closes[-1], bool)
                    or not math.isfinite(start_price) or not math.isfinite(end_price)
                    or start_price <= 0 or end_price <= 0):
                continue
            value = (end_price / start_price - 1) * 100
            if not math.isfinite(value):
                continue
        except (TypeError, ValueError, OverflowError):
            continue
        result[key] = {"target_date": target.isoformat(), "start_date": dates[index].isoformat(),
                       "end_date": end.isoformat(), "start_price": start_price,
                       "end_price": end_price, "return_pct": value}
    return result


def _calc_perf(dates, closes):
    """(1/2/3/10-year cumulative %, full cumulative %, first observation)."""
    if not dates or len(dates) != len(closes) or len(closes) < 2:
        return None, None, None, None, None, None
    periods = _etf_period_returns(dates, closes)
    recent = [round(periods[key]["return_pct"], 1) if periods[key] is not None else None
              for key in ("1y", "2y", "3y", "10y")]
    cumulative = None
    try:
        first_p, last_p = float(closes[0]), float(closes[-1])
        if (not isinstance(closes[0], bool) and not isinstance(closes[-1], bool)
                and math.isfinite(first_p) and math.isfinite(last_p) and first_p > 0 and last_p > 0):
            cumulative = round((last_p / first_p - 1) * 100, 1)
    except (TypeError, ValueError, OverflowError):
        pass
    return (*recent, cumulative, dates[0])


US_ETF_VERIFIED_LAUNCH = {
    "TQQQ": {"inception": "2010-02-09", "inception_label": "ETF 설립일",
             "inception_source": "ProShares 상품 공시 설립일",
             "inception_url": "https://www.proshares.com/our-etfs/leveraged-and-inverse/tqqq"},
    # The legal trust began in 2013 and its shares were quoted OTC in 2015.
    # Grayscale's current ETP performance explicitly starts at the 2024 uplisting;
    # do not combine the former OTC premium/discount history with ETF returns.
    "GBTC": {"inception": "2024-01-11", "inception_label": "ETF 전환·상장일",
             "trust_inception": "2013-09-25", "public_quotation_date": "2015-05-04",
             "etf_listing_date": "2024-01-11",
             "inception_source": "Grayscale ETF 전환·상장일(신탁 설립 2013-09-25·OTC 공개호가 2015-05-04)",
             "inception_url": "https://etfs.grayscale.com/gbtc"},
    # DFAC's 2026-10-02 date is a share-class reorganization. Its original ETF
    # launch was 2021-06-14; the predecessor mutual fund began on 2007-10-04.
    # Price returns below start with exchange-traded ETF history, not its
    # predecessor's NAV history or the latest share-class creation date.
    "DFAC": {"inception": "2021-06-14", "inception_label": "ETF 최초상장일",
             "predecessor_inception": "2007-10-04", "current_portfolio_inception": "2005-09-15",
             "share_class_reorganization": "2026-10-02",
             "inception_source": "Dimensional·SEC 원래 ETF 상장일",
             "inception_url": "https://www.dimensional.com/us-en/newsroom/dimensional-lists-four-new-etfs-following-the-industrys-largest-mutual-fund-to-etf-conversion"},
}


def _etf_price_performance(dates, closes, *, price_basis=None, price_currency=None,
                           not_before=None):
    """Retain the exact prices and dates used for independently verifiable returns."""
    if len(dates) != len(closes):
        dates, closes = [], []
    if not_before is not None:
        cutoff = _performance_date(not_before)
        pairs = [(d, p) for d, p in zip(dates, closes)
                 if cutoff is not None and _performance_date(d) is not None
                 and _performance_date(d) >= cutoff]
        dates, closes = ([d for d, _ in pairs], [p for _, p in pairs])
    r1, r2, r3, r10, cumulative, first = _calc_perf(dates, closes)
    periods = _etf_period_returns(dates, closes)
    growth = first_p = last_p = None
    if first is not None:
        try:
            start_p, end_p = float(closes[0]), float(closes[-1])
            if (math.isfinite(start_p) and math.isfinite(end_p)
                    and start_p > 0 and end_p > 0):
                first_p, last_p, growth = start_p, end_p, end_p / start_p
        except (TypeError, ValueError, OverflowError):
            pass
    first_date = first.isoformat() if first is not None else None
    last_date = dates[-1].isoformat() if first is not None else None
    return {"return_ytd": round(periods["ytd"]["return_pct"], 1) if periods["ytd"] else None,
            "return1y": r1, "return2y": r2, "return3y": r3, "return10y": r10,
            "period_returns": periods,
            "cumulative_return": cumulative, "cumulative_growth": growth,
            "first_date": first_date, "last_date": last_date,
            "initial_adjusted_price": first_p, "latest_adjusted_price": last_p,
            "price_start_date": first_date, "price_end_date": last_date,
            "price_basis": price_basis, "price_currency": price_currency}


def _performance_date(value):
    """Reject malformed calendar dates instead of annualizing guessed periods."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


ATH_PRICE_FIELDS = ("ath_price", "ath_date", "ath_price_basis", "ath_start_date", "ath_end_date")
PRICE_REFERENCE_FIELDS = ("reference_price", "reference_date", "reference_source",
                          "reference_raw_price", "reference_split_factor",
                          "price_reference_status", "price_reference_error")


def _ath_price_metrics(dates, prices, *, price_basis, anchor=None, not_before=None):
    """Keep both sides of the ATH ratio on one exact dated closing-price series."""
    anchor = _performance_date(anchor) if anchor is not None else None
    cutoff = _performance_date(not_before) if not_before is not None else None
    if len(dates) != len(prices):
        raise ValueError("ATH price dates and values have different lengths")
    pairs = []
    for day, value in zip(dates, prices):
        day = _performance_date(day)
        if day is None or isinstance(value, bool):
            raise ValueError("ATH price history has an invalid date or value")
        price = float(value)
        if not math.isfinite(price) or price <= 0:
            raise ValueError("ATH price history must contain positive finite prices")
        if (anchor is None or day <= anchor) and (cutoff is None or day >= cutoff):
            pairs.append((day, price))
    if len(pairs) < 2 or any(a[0] >= b[0] for a, b in zip(pairs, pairs[1:])):
        raise ValueError("ATH price history must contain two ordered dated observations")
    latest, previous = pairs[-1][1], pairs[-2][1]
    peak_day, peak = max(pairs, key=lambda pair: pair[1])
    return {"price": latest, "ath_price": peak,
            "gap": round((latest / peak - 1) * 100, 2),
            "change": round((latest / previous - 1) * 100, 2),
            "ath_date": peak_day.isoformat(), "ath_start_date": pairs[0][0].isoformat(),
            "ath_end_date": pairs[-1][0].isoformat(), "ath_price_basis": price_basis}


def _ath_is_current(item, anchor=None):
    """Only a verified closing-price ratio may qualify as a current ATH candidate."""
    try:
        latest, peak = item["price"], item["ath_price"]
        if item.get("price_reference_status") == "mismatch":
            return False
        if any(isinstance(value, bool) or not isinstance(value, (int, float))
               or not math.isfinite(value) or value <= 0 for value in (latest, peak)):
            return False
        start, peak_day, end = (_performance_date(item.get(key))
                                for key in ("ath_start_date", "ath_date", "ath_end_date"))
        if start is None or peak_day is None or end is None or not start <= peak_day <= end:
            return False
        if not isinstance(item.get("ath_price_basis"), str) or not item["ath_price_basis"].strip():
            return False
        if anchor is not None and end != _performance_date(anchor):
            return False
        gap = item.get("gap")
        return (isinstance(gap, (int, float)) and not isinstance(gap, bool)
                and math.isfinite(gap) and math.isclose(gap, round((latest / peak - 1) * 100, 2), abs_tol=1e-9)
                and latest >= peak * .90)
    except (KeyError, TypeError, ValueError):
        return False


def _current_ath_rows(rows, comparison_etfs, country, anchor):
    """Rebuild ETF membership after refresh without pruning the comparison corpus."""
    candidates = [row for row in rows if row.get("asset_type") != "ETF"]
    candidates += [row for row in comparison_etfs
                   if ("US" if row.get("market") == "US" else "KR") == country and not row.get("comparison_only")]
    result, seen = [], set()
    for row in candidates:
        identity = str(row.get("ticker") or "")
        if identity not in seen and _ath_is_current(row, anchor):
            seen.add(identity)
            result.append(row)
    return sorted(result, key=lambda row: row["gap"])


def _history_prices(history, anchor=None):
    """Read raw and adjusted closes from the same response before trimming dates."""
    if "Adj Close" not in history:
        raise RuntimeError("Adjusted closing prices are missing from the provider response")
    adjusted = history["Adj Close"]
    adjusted = adjusted.dropna()
    if getattr(adjusted, "ndim", 1) > 1:
        adjusted = adjusted.squeeze("columns")
    raw = history["Close"].reindex(adjusted.index)
    if getattr(raw, "ndim", 1) > 1:
        raw = raw.squeeze("columns")
    ratios = adjusted / raw
    if any(not math.isfinite(float(value)) or not 0 < float(value) <= 1.0001 for value in ratios):
        raise RuntimeError("Adjusted prices exceed their matching raw closing prices")
    for index in range(1, len(ratios)):
        previous, current = float(ratios.iloc[index - 1]), float(ratios.iloc[index])
        if not (math.isfinite(previous) and math.isfinite(current) and previous > 0 and current > 0):
            raise RuntimeError("Price history contains invalid adjustment ratios")
        change = current / previous
        day = ratios.index[index]
        corporate_action = any(field in history and float(history[field].loc[day]) > 0
                               for field in ("Dividends", "Stock Splits"))
        if not corporate_action and not .8 <= change <= 1.2:
            raise RuntimeError("Price history mixes incompatible raw and adjusted price scales")
    anchor = _performance_date(anchor) if anchor is not None else None
    values = [(_performance_date(stamp), float(value), float(raw_value))
              for stamp, value, raw_value in zip(adjusted.index, adjusted.tolist(), raw.tolist())]
    values = [row for row in values if row[0] is not None and (anchor is None or row[0] <= anchor)]
    return ([row[0] for row in values], [row[1] for row in values], [row[2] for row in values])


def _history_splits(history):
    if "Stock Splits" not in history:
        return []
    return [(_performance_date(stamp), float(value))
            for stamp, value in history["Stock Splits"].items()
            if math.isfinite(float(value)) and float(value) > 0]


def _split_factor_after(events, day):
    factor = 1.0
    observed = _performance_date(day)
    for event_day, ratio in events:
        if event_day is not None and event_day > observed:
            factor *= ratio
    return factor


def _us_reference_metadata(item, raw_price, day, *, adjusted_price=None, split_factor=1.0):
    """Ground a provider's unadjusted endpoint against an independently identified quote."""
    result = {"reference_price": None, "reference_date": None, "reference_source": None,
              "price_reference_status": "unverified", "price_reference_error": None}
    if not item.get("url") or day is None:
        return result
    try:
        reference = us_naver_links.verified_close(item["ticker"], item["url"], _performance_date(day).isoformat())
    except Exception as error:
        log.warning("미국 시세 교차검증 조회 실패 %s: %s", item.get("ticker"), type(error).__name__)
        return result
    if reference is None or _performance_date(reference.get("date")) != _performance_date(day):
        return result
    expected = reference.get("price")
    if (isinstance(expected, bool) or not isinstance(expected, (int, float))
            or not math.isfinite(expected) or expected <= 0):
        return result
    alternatives = [(expected, 1.0), (expected / split_factor, split_factor)]
    normalized, applied_factor = min(alternatives, key=lambda pair: abs(raw_price - pair[0]))
    result.update(reference_price=normalized, reference_date=_performance_date(day).isoformat(),
                  reference_raw_price=expected, reference_split_factor=applied_factor,
                  reference_source=reference.get("source_url"))
    # The reference is rounded to cents; compare RAW closes, before the provider's
    # dividend adjustment, so a legitimate adjusted return cannot trigger a mismatch.
    raw_matches = (math.isfinite(raw_price) and raw_price > 0
                   and any(abs(raw_price - value) <= max(.02, value * .0002)
                           for value in (expected, normalized)))
    adjusted_matches = (applied_factor == 1 or adjusted_price is None
                        or abs(adjusted_price - normalized) <= max(.02, normalized * .02))
    if not raw_matches or not adjusted_matches:
        result.update(price_reference_status="mismatch",
                      price_reference_error="same-day raw close differs from the independent reference")
        log.warning("미국 시세 교차검증 불일치 %s %s: 원가격 %s · 독립 종가 %s",
                    item.get("ticker"), day, raw_price, expected)
    else:
        result["price_reference_status"] = "matched"
    return result


def _validated_etf_metadata(item):
    """Reject inception metadata contradicted by actual earlier price history."""
    result = dict(item)
    result.pop("price_history_inception_mismatch", None)
    if item.get("market") == "US" and item.get("ticker") in US_ETF_VERIFIED_LAUNCH:
        result.update(US_ETF_VERIFIED_LAUNCH[item["ticker"]])
        result["inception_verified"] = True
    first = _performance_date(result.get("price_start_date") or result.get("first_date"))
    last = _performance_date(result.get("price_end_date") or result.get("last_date"))
    inception = _performance_date(result.get("inception"))
    if result.get("inception_verified") and first is not None and inception is not None and first < inception:
        result["price_history_inception_mismatch"] = True
        return result
    if inception is None or (last is not None and inception > last) or (
            first is not None and inception > first):
        if result.get("inception"):
            log.warning("ETF 설립일 메타데이터 불일치 %s: 제공 설립일=%s, 최초 가격일=%s, 최신 가격일=%s",
                        result.get("ticker"), result.get("inception"), first, last)
            result["rejected_inception"] = result.get("inception")
        result["inception"] = first.isoformat() if first is not None else None
        result["inception_source"] = "최초 제공 가격일(설립일 미확인)"
        result["inception_verified"] = False
    elif first is not None and last is not None and first <= last:
        # A coherent dated provider record is cross-checked, whereas an inferred
        # first-price fallback remains explicitly unverified.
        source = result.get("inception_source") or ""
        if source.startswith(("Yahoo ", "네이버 ETF 공시", "Dimensional")) and "미확인" not in source:
            result["inception_verified"] = True
    return result


def _etf_lifetime_metrics(item):
    """Annualize the same observed price interval that supplies cumulative return."""
    item = _validated_etf_metadata(item)
    last = _performance_date(item.get("price_end_date") or item.get("last_date"))
    first = _performance_date(item.get("price_start_date") or item.get("first_date"))
    if last is None or first is None or first >= last or item.get("price_history_inception_mismatch"):
        return None
    # Verified ETF launch dates must never annualize predecessor NAV observations.
    if item.get("inception_verified") and _performance_date(item.get("inception")) > first:
        return None
    years = (last - first).days / 365.25
    raw_growth = item.get("cumulative_growth")
    cumulative = item.get("cumulative_return")
    if isinstance(raw_growth, bool) or (raw_growth is None and isinstance(cumulative, bool)):
        return None
    try:
        initial_price, latest_price = item.get("initial_adjusted_price"), item.get("latest_adjusted_price")
        if initial_price is not None or latest_price is not None:
            if isinstance(initial_price, bool) or isinstance(latest_price, bool):
                return None
            initial_price, latest_price = float(initial_price), float(latest_price)
            if not math.isfinite(initial_price) or not math.isfinite(latest_price) or initial_price <= 0 or latest_price <= 0:
                return None
            growth = latest_price / initial_price
        else:
            growth = float(raw_growth) if raw_growth is not None else 1 + float(cumulative) / 100
        if not math.isfinite(growth) or growth < 0:
            return None
        annualized = math.expm1(math.log(growth) / years) * 100 if growth else -100.0
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(annualized):
        return None
    return {"lifetime_cagr": annualized, "lifetime_years": years,
            "cumulative_return": round((growth - 1) * 100, 1),
            "cumulative_growth": growth, "return_as_of": last.isoformat(),
            "price_start_date": first.isoformat(), "price_end_date": last.isoformat(),
            "inception": item.get("inception"),
            "inception_source": item.get("inception_source"),
            "inception_verified": item.get("inception_verified", False)}


ETF_CALCULATION_FIELDS = (
    "return_ytd", "return1y", "return2y", "return3y", "return10y", "cumulative_return", "cumulative_growth",
    "lifetime_cagr", "lifetime_years", "first_date", "last_date", "price_start_date", "price_end_date",
    "return_as_of", "initial_adjusted_price", "latest_adjusted_price", "price", "change", "gap",
    *ATH_PRICE_FIELDS)


def _etf_period_return_error(item, start, end):
    """Reject annualized/mismatched period values before preparing or sending mail."""
    periods = item.get("period_returns")
    if not isinstance(periods, dict) or set(periods) != set(ETF_PERIOD_FIELDS):
        return "cumulative period-return evidence is missing or incomplete"
    if item.get("date_status") == "unavailable":
        return ("unavailable ETF contains a claimed period return" if
                any(value is not None for value in periods.values()) else None)
    for key, target in _etf_period_targets(end).items():
        field, evidence = ETF_PERIOD_FIELDS[key], periods[key]
        if target < start:
            if evidence is not None or item.get(field) is not None:
                return f"{field} claims a period before the first available observation"
            continue
        if not isinstance(evidence, dict) or set(evidence) != {
                "target_date", "start_date", "end_date", "start_price", "end_price", "return_pct"}:
            return f"{field} cumulative-return price evidence is incomplete"
        baseline = _performance_date(evidence.get("start_date"))
        if (evidence.get("target_date") != target.isoformat()
                or baseline is None or not start <= baseline <= target
                or evidence.get("end_date") != end.isoformat()):
            return f"{field} price dates contradict its actual return period"
        try:
            values = [evidence.get("start_price"), evidence.get("end_price"), evidence.get("return_pct")]
            if any(isinstance(value, bool) or not math.isfinite(float(value)) for value in values):
                return f"{field} evidence prices or return are invalid"
            initial, latest, claimed = map(float, values)
            if initial <= 0 or latest <= 0 or latest != float(item["latest_adjusted_price"]):
                return f"{field} evidence prices contradict the actual latest price"
            if baseline == start and initial != float(item["initial_adjusted_price"]):
                return f"{field} evidence contradicts the actual initial price"
            actual = (latest / initial - 1) * 100
            if not math.isclose(claimed, actual, rel_tol=1e-12, abs_tol=1e-10):
                return f"{field} must be a cumulative return, without annualization"
            if isinstance(item.get(field), bool) or item.get(field) != round(actual, 1):
                return f"{field} displayed cumulative return contradicts its exact prices"
        except (TypeError, ValueError, OverflowError):
            return f"{field} cumulative-return price evidence is invalid"
    return None


def _etf_market_date_error(item, anchor, country):
    if anchor is None:
        return "market reference date is missing or invalid"
    requested = item.get("requested_market_date")
    if requested is not None and _performance_date(requested) != anchor:
        return "requested market date contradicts the market reference"
    if item.get("date_status") == "unavailable":
        if any(item.get(key) is not None for key in ETF_CALCULATION_FIELDS):
            return "unavailable ETF contains a claimed price, calculation, or observation date"
        return _etf_period_return_error(item, None, None)
    if item.get("price_reference_status") == "mismatch":
        return item.get("price_reference_error") or "independent raw-close reference mismatch"
    end = _performance_date(item.get("price_end_date"))
    start = _performance_date(item.get("price_start_date"))
    if end is None or end > anchor:
        return f"price_end_date={item.get('price_end_date')} must not exceed {anchor.isoformat()}"
    status = "market_close" if end == anchor else "latest_available"
    if item.get("date_status") is not None and item["date_status"] != status:
        return "ETF date status contradicts its actual observation date"
    if item.get("return_as_of") is not None and _performance_date(item["return_as_of"]) != end:
        return "return_as_of contradicts its actual observation date"
    if start is None or start >= end:
        return "initial price date is missing, invalid, or not before the market date"
    for key, actual in (("first_date", start), ("last_date", end)):
        if item.get(key) is not None and _performance_date(item[key]) != actual:
            return f"{key} contradicts the observed price date"
    try:
        prices = [item.get("initial_adjusted_price"), item.get("latest_adjusted_price")]
        if any(isinstance(value, bool) or not math.isfinite(float(value)) or float(value) <= 0 for value in prices):
            return "initial/latest prices must be finite and positive"
    except (TypeError, ValueError, OverflowError):
        return "initial/latest prices are missing or invalid"
    if not isinstance(item.get("price_basis"), str) or not item["price_basis"].strip():
        return "price provider/basis is missing"
    if item.get("price_currency") != ("USD" if country == "US" else "KRW"):
        return "price currency does not match its market"
    if _etf_lifetime_metrics(item) is None:
        return "the complete observed price interval cannot be annualized"
    return _etf_period_return_error(item, start, end)


def _etf_audit_universes(us, kr, comparison_etfs=None):
    """Keep ATH membership separate from the independent ETF comparison corpus."""
    ath, comparison, all_rows = set(), set(), {}
    for country, rows in (("US", us), ("KR", kr)):
        for row in rows:
            if row.get("asset_type") != "ETF":
                continue
            key = (country, str(row.get("ticker") or ""))
            if not key[1] or key in ath:
                raise RuntimeError("ETF market-date validation failed: missing or duplicate ETF identity")
            ath.add(key)
            all_rows[key] = row
    corpus = list(all_rows.values()) if comparison_etfs is None else comparison_etfs
    for row in corpus:
        if not isinstance(row, dict) or row.get("asset_type") != "ETF":
            raise RuntimeError("ETF comparison universe contains a non-ETF candidate")
        country = row.get("country")
        if country not in ("US", "KR"):
            market = row.get("market")
            country = "US" if market == "US" else "KR" if market in ("KR", "KOSPI", "KOSDAQ") else None
        if country is None:
            matches = [key[0] for key, item in all_rows.items() if item is row]
            country = matches[0] if len(matches) == 1 else None
        key = (country, str(row.get("ticker") or ""))
        if country not in ("US", "KR") or not key[1] or key in comparison:
            raise RuntimeError("ETF comparison universe contains a missing or duplicate ETF identity")
        comparison.add(key)
        if key in all_rows and all_rows[key] is not row:
            raise RuntimeError("ATH and comparison must share the same ETF candidate object")
        all_rows.setdefault(key, row)
    grouped = tuple((country, [row for key, row in all_rows.items() if key[0] == country])
                    for country in ("US", "KR"))
    return grouped, ath, comparison


def validate_etf_market_dates(us, kr, info, comparison_etfs=None):
    """Audit every collected ETF, including those outside the displayed ranking."""
    anchors = {"US": _performance_date(info.get("us_last")),
               "KR": _performance_date(info.get("kr_last"))}
    audit, errors, seen = [], [], set()
    groups, ath_members, comparison_members = _etf_audit_universes(us, kr, comparison_etfs)
    keys = ("inception", "inception_source", "inception_verified", "inception_label", "inception_url",
            "trust_inception", "public_quotation_date", "etf_listing_date",
            "return_ytd", "return1y", "return2y", "return3y", "return10y", "period_returns", "cumulative_return",
            "cumulative_growth", "lifetime_cagr", "lifetime_years", "return_as_of",
            "initial_adjusted_price", "latest_adjusted_price", "price_basis", "price_currency",
            "price", "change", "gap", *ATH_PRICE_FIELDS, *PRICE_REFERENCE_FIELDS, "bond_etf",
            *etf_strategy.STYLE_FIELDS)
    counts = {"US": 0, "KR": 0}
    status_counts = {"market_close": 0, "latest_available": 0, "unavailable": 0}
    for country, rows in groups:
        for item in rows:
            if item.get("asset_type") != "ETF":
                continue
            ticker = str(item.get("ticker") or "")
            identity = (country, ticker)
            reason = _etf_market_date_error(item, anchors[country], country)
            try:
                style = etf_strategy.management_style_metadata(dict(item, country=country))
            except ValueError as error:
                reason = str(error)
                style = None
            if not ticker or identity in seen:
                reason = "missing or duplicate ETF identity"
            seen.add(identity)
            if reason:
                errors.append(f"{country}:{ticker}: {reason}")
                continue
            unavailable = item.get("date_status") == "unavailable"
            if unavailable:
                complete, start, end = dict(item), None, None
                status = "unavailable"
            else:
                complete = {**_validated_etf_metadata(item), **_etf_lifetime_metrics(item)}
                start, end = complete["price_start_date"], complete["price_end_date"]
                status = "market_close" if end == anchors[country].isoformat() else "latest_available"
            complete.update(style)
            audit.append({"country": country, "ticker": ticker, "asset_type": "ETF",
                          "in_ath_report": identity in ath_members,
                          "in_comparison_universe": identity in comparison_members,
                          "market": item.get("market") or country,
                          "first_date": start, "last_date": end,
                          "price_start_date": start, "price_end_date": end,
                          "requested_market_date": anchors[country].isoformat(), "date_status": status,
                          **{key: complete.get(key) for key in keys}})
            counts[country] += 1
            status_counts[status] += 1
    if errors:
        raise RuntimeError("ETF market-date validation failed: " + "; ".join(errors))
    return {"version": 3,
            "market_dates": {country: value.isoformat() if value else None for country, value in anchors.items()},
            "comparison_universe": sorted(country + ":" + ticker for country, ticker in comparison_members),
            "etfs": audit, "counts": counts, "status_counts": status_counts}


def _is_bulk_us_etf(item):
    """US funds outside the major list, collected together by get_us_etf_comparison."""
    return bool(item.get("comparison_only")) and item.get("market") == "US"


def _refresh_etf_market_history(item, country, anchor):
    """Fetch one complete same-provider series and discard observations after the anchor."""
    ticker = str(item["ticker"])
    yahoo = country == "US" or str(item.get("price_basis") or "").startswith("Yahoo")
    if yahoo:
        symbol = ticker if country == "US" else ticker + (".KQ" if item.get("market") == "KOSDAQ" else ".KS")
        # Fetch through the provider's latest action before trimming. An action
        # after a historical anchor can change the scale of every earlier quote.
        history = yf.Ticker(symbol).history(period="max", auto_adjust=False, actions=True, timeout=12)
        dates, prices, raw_prices = _history_prices(history, anchor)
        split_events = _history_splits(history)
        basis = "Yahoo 제공 수정주가(auto_adjust)"
    else:
        dates, prices = _kr_price_history_dated(ticker, count=8000)
        dates = [_performance_date(value) for value in dates]
        prices = [float(value) for value in prices]
        raw_prices = list(prices)
        basis = "네이버 차트 종가·배당조정 미확인"
    if len(dates) != len(prices):
        raise RuntimeError("refetched price dates and values have different lengths")
    cutoff = _performance_date(US_ETF_VERIFIED_LAUNCH.get(ticker, {}).get("inception")) if country == "US" else None
    pairs = [(day, price, raw_price) for day, price, raw_price in zip(dates, prices, raw_prices)
             if day is not None and day <= anchor and (cutoff is None or day >= cutoff)]
    if len(pairs) < 2:
        raise RuntimeError("complete price history has fewer than two observations on or before the market date")
    if any(not math.isfinite(price) or price <= 0 for _, price, _ in pairs):
        raise RuntimeError("refetched price history contains an invalid price")
    if any(pairs[index][0] >= pairs[index + 1][0] for index in range(len(pairs) - 1)):
        raise RuntimeError("refetched price dates are not strictly increasing")
    original_first = _performance_date(item.get("price_start_date") or item.get("first_date"))
    if cutoff is not None and original_first is not None and original_first < cutoff:
        original_first = cutoff  # Excluded predecessor NAV/OTC observations are not ETF price history.
    if original_first is not None and pairs[0][0] > original_first:
        raise RuntimeError("refetched history would discard previously available initial prices")
    dates, prices = [row[0] for row in pairs], [row[1] for row in pairs]
    perf = _etf_price_performance(dates, prices, price_basis=basis,
                                  price_currency="USD" if country == "US" else "KRW")
    perf.update(_ath_price_metrics(dates, prices, price_basis=basis, anchor=anchor))
    if country == "US":
        perf.update(_us_reference_metadata(item, pairs[-1][2], dates[-1], adjusted_price=prices[-1],
                                           split_factor=_split_factor_after(split_events, dates[-1])))
        if (item.get("price_reference_status") == "mismatch"
                and perf["price_reference_status"] != "matched"):
            raise RuntimeError("A previously inconsistent raw close requires a matching independent reference")
        if perf["price_reference_status"] == "mismatch":
            raise RuntimeError(perf["price_reference_error"])
    return perf


def synchronize_etf_market_dates(us, kr, info, attempts=2, *, comparison_etfs=None):
    """Prefer the market close, retaining the latest honest past observations on failure."""
    if not isinstance(attempts, int) or isinstance(attempts, bool) or not 1 <= attempts <= 2:
        raise ValueError("ETF market-date retries must be 1 or 2")
    anchors = {"US": _performance_date(info.get("us_last")),
               "KR": _performance_date(info.get("kr_last"))}
    groups, _, _ = _etf_audit_universes(us, kr, comparison_etfs)
    if any(anchors[country] is None and any(item.get("asset_type") == "ETF" for item in rows)
           for country, rows in groups):
        return validate_etf_market_dates(us, kr, info, comparison_etfs)
    # Transient status belongs to this requested market date. Preserve price data;
    # the actual observation dates, never a renamed reference date, determine it.
    for country, rows in groups:
        for item in rows:
            if item.get("asset_type") != "ETF":
                continue
            item.pop("requested_market_date", None)
            if item.get("date_status") != "unavailable":
                item.pop("date_status", None)
    for attempt in range(1, attempts + 1):
        # The thousands of comparison-only US histories were retried by their own bounded
        # collector; when the provider is a day late for all of them, asking again is useless.
        pending = [(country, item) for country, rows in groups for item in rows
                   if item.get("asset_type") == "ETF" and not _is_bulk_us_etf(item) and (
                       _etf_market_date_error(item, anchors[country], country)
                       or _performance_date(item.get("price_end_date")) != anchors[country])]
        if not pending:
            break
        log.info("ETF 기준일 재조회: 시도 %s/%s · %s종목", attempt, attempts, len(pending))
        with ThreadPoolExecutor(max_workers=min(8, len(pending))) as executor:
            futures = {executor.submit(_refresh_etf_market_history, item, country, anchors[country]): (country, item)
                       for country, item in pending}
            for future in as_completed(futures):
                country, item = futures[future]
                before = item.get("price_end_date")
                try:
                    refreshed = future.result()
                    updated = _validated_etf_metadata({**item, **refreshed})
                    updated.pop("date_status", None)
                    updated.pop("requested_market_date", None)
                    updated["return_as_of"] = updated.get("price_end_date")
                    error = _etf_market_date_error(updated, anchors[country], country)
                    if error:
                        raise RuntimeError(error)
                    if (item.get("date_status") != "unavailable"
                            and _etf_market_date_error(item, anchors[country], country) is None
                            and _performance_date(updated["price_end_date"]) < _performance_date(item["price_end_date"])):
                        log.info("ETF 기준일 기존 자료 유지: %s:%s · 기존 %s · 재조회 %s",
                                 country, item["ticker"], item["price_end_date"], updated["price_end_date"])
                        continue
                    if (_ath_is_current(item, anchors[country])
                            and _performance_date(updated.get("ath_end_date")) < anchors[country]):
                        # Return histories may fall back to an older valid date while
                        # a separate, current ATH closing-price series remains valid.
                        for key in ("price", "change", "gap", *ATH_PRICE_FIELDS):
                            updated[key] = item.get(key)
                    item.pop("price_history_inception_mismatch", None)
                    item.pop("date_status", None)
                    item.update(updated)
                    log.info("ETF 기준일 재조회 성공: %s:%s %s → %s · 최초 %s · %s",
                             country, item["ticker"], before, item["price_end_date"], item["price_start_date"], item["price_basis"])
                except Exception as error:
                    log.warning("ETF 기준일 재조회 실패: %s:%s · 기대 %s · %s", country, item.get("ticker"), anchors[country], error)
        if attempt < attempts:
            time.sleep(1)
    bulk = {"unavailable": [], "latest_available": []}
    for country, rows in groups:
        for item in rows:
            if item.get("asset_type") != "ETF":
                continue
            error = _etf_market_date_error(item, anchors[country], country)
            if error:
                for key in ETF_CALCULATION_FIELDS:
                    item[key] = None
                item["period_returns"] = {key: None for key in ETF_PERIOD_FIELDS}
                item.pop("price_history_inception_mismatch", None)
                item["date_status"] = "unavailable"
                if _is_bulk_us_etf(item):
                    bulk["unavailable"].append(f"{item.get('ticker')}({item.get('history_error') or error})")
                else:
                    log.warning("ETF 수익률 계산불가: %s:%s · 후보 유지 · %s", country, item.get("ticker"), error)
            else:
                end = _performance_date(item.get("price_end_date"))
                item["date_status"] = ("unavailable" if end is None else
                                       "market_close" if end == anchors[country] else "latest_available")
                item["return_as_of"] = end.isoformat() if end else None
                if item["date_status"] == "latest_available" and _is_bulk_us_etf(item):
                    bulk["latest_available"].append(f"{item.get('ticker')}({item['price_end_date']})")
                elif item["date_status"] == "latest_available":
                    log.warning("ETF 과거 가용일 사용: %s:%s · 시장 기준 %s · 실제 수익률 기준 %s",
                                country, item.get("ticker"), anchors[country], item["price_end_date"])
            item["requested_market_date"] = anchors[country].isoformat()
    for label, status in (("ETF 수익률 계산불가", "unavailable"), ("ETF 과거 가용일 사용", "latest_available")):
        if bulk[status]:
            log.warning("%s: 미국 전체 목록 %s종목 · 후보 유지 · 예: %s", label, len(bulk[status]), ", ".join(bulk[status][:12]))
    proof = validate_etf_market_dates(us, kr, info, comparison_etfs)
    actual_dates = {}
    for country in ("US", "KR"):
        values = [row["price_end_date"] for row in proof["etfs"]
                  if row["country"] == country and row["price_end_date"] is not None]
        actual_dates[country] = {"oldest": min(values) if values else None, "latest": max(values) if values else None}
    log.info("ETF_MARKET_DATES_VERIFIED: %s", json.dumps({"market_dates": proof["market_dates"], "counts": proof["counts"],
             "date_status_counts": proof["status_counts"], "actual_dates": actual_dates}, ensure_ascii=False))
    return proof


def bind_market_date_proof(html, manifest, date_proof):
    """Bind the full ETF date audit to the exact prepared body and inventory."""
    import hashlib
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {**date_proof, "body_sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest()}


def verify_prepared_market_dates(html, manifest, directory, preview_proof):
    """Recheck every collected ETF and the browser's exact market-proof file before SMTP."""
    import hashlib
    proof_bytes = (Path(directory) / "market-date-proof.json").read_bytes()
    date_proof = json.loads(proof_bytes)
    if (preview_proof.get("market_dates_checked") is not True
            or preview_proof.get("management_styles_checked") is not True
            or preview_proof.get("period_returns_checked") is not True
            or preview_proof.get("market_dates_sha256") != hashlib.sha256(proof_bytes).hexdigest()):
        raise RuntimeError("ETF market-date browser proof is missing or changed")
    records = date_proof.get("etfs")
    anchors = date_proof.get("market_dates")
    if not isinstance(records, list) or not isinstance(anchors, dict):
        raise RuntimeError("ETF market-date audit is incomplete")
    if any(not isinstance(item, dict) or item.get("country") not in ("US", "KR") for item in records):
        raise RuntimeError("ETF market-date audit contains an invalid market")
    if any(type(item.get(key)) is not bool for item in records
           for key in ("in_ath_report", "in_comparison_universe")):
        raise RuntimeError("ETF market-date audit is missing explicit universe memberships")
    checked = validate_etf_market_dates([item for item in records if item["country"] == "US" and item["in_ath_report"]],
                                        [item for item in records if item["country"] == "KR" and item["in_ath_report"]],
                                        {"us_last": anchors.get("US"), "kr_last": anchors.get("KR")},
                                        [item for item in records if item["in_comparison_universe"]])
    bound = bind_market_date_proof(html, manifest, checked)
    if date_proof != bound:
        raise RuntimeError("ETF market-date audit, prepared body or inventory changed")
    email_layout.validate_etf_date_proof(html, manifest, date_proof)
    return date_proof


def _flatten(d, prefix="", depth=0):
    flat = {}
    if not isinstance(d, dict):
        return flat
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict) and depth < 2:
            flat.update(_flatten(v, key + ".", depth + 1))
        else:
            flat[key] = v
    return flat

def _find_val(flat, rules):
    """rules: [(must_all, must_any, exclude), ...] 순서대로 첫 매칭 값 반환 (str/int만)."""
    for must_all, must_any, exclude in rules:
        for k, v in flat.items():
            if not isinstance(v, (str, int)) or isinstance(v, bool):
                continue
            if isinstance(v, str) and not v.strip():
                continue
            kl = k.lower()
            if all(m in kl for m in must_all) \
               and (not must_any or any(m in kl for m in must_any)) \
               and not any(e in kl for e in exclude):
                return v.strip() if isinstance(v, str) else v
    return None

def _norm_date(v):
    s = re.sub(r"[^0-9]", "", str(v or ""))
    if len(s) >= 8:
        y, m, d = s[:4], s[4:6], s[6:8]
        if 1980 <= int(y) <= 2100 and 1 <= int(m) <= 12 and 1 <= int(d) <= 31:
            return f"{y}-{m}-{d}"
    return None

def _extract_rows(data):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("items", "list", "etfs", "contents", "data", "content", "stocks", "result"):
            v = data.get(key)
            if isinstance(v, list):
                return v
            if isinstance(v, dict):
                inner = _extract_rows(v)
                if inner:
                    return inner
    return []

def _won_to_jo(v):
    """AUM 숫자를 조원으로. 단위가 문서화돼 있지 않아 크기로 판별:
    1e8 이상이면 원, 미만이면 억원 (ETF 순자산이 1만조 이상일 수는 없으므로 안전)."""
    try:
        x = float(str(v).replace(",", ""))
    except Exception:
        return None
    if x <= 0:
        return None
    return round(x / 1e12, 4) if x >= 1e8 else round(x / 1e4, 4)

# ── 한국 ETF 이름 기반 판별/분류 ────────────────────────────────────────────
KR_BOND_ETF_KEYWORDS = ("채권","국채","국고채","회사채","통안채","크레딧","단기자금","종합채권",
                        "CD금리","MMF","머니마켓","KOFR","SOFR","금리","하이일드","미국채")
KR_ETF_ISSUER_BRANDS = (
    ("KODEX","삼성자산운용"),("TIGER","미래에셋자산운용"),("ACE","한국투자신탁운용"),
    ("KBSTAR","KB자산운용"),("RISE","KB자산운용"),("SOL","신한자산운용"),
    ("HANARO","NH-Amundi자산운용"),("ARIRANG","한화자산운용"),("PLUS","한화자산운용"),
    ("KOSEF","키움투자자산운용"),("KIWOOM","키움투자자산운용"),("히어로즈","키움투자자산운용"),
    ("KINDEX","한국투자신탁운용"),("1Q","하나자산운용"),("TIMEFOLIO","타임폴리오자산운용"),
    ("TIME ","타임폴리오자산운용"),("WOORI","우리자산운용"),("WON ","우리자산운용"),
    ("FOCUS","브이아이자산운용"),("마이다스","마이다스에셋자산운용"),("TREX","유리자산운용"),
    ("HK ","흥국자산운용"),("BNK","BNK자산운용"),("UNICORN","현대자산운용"),
    ("마이티","DB자산운용"),("파워","교보악사자산운용"),("에셋플러스","에셋플러스자산운용"),
    ("KOACT","삼성액티브자산운용"),("TRUSTON","트러스톤자산운용"),
)

def kr_is_bond_etf(name: str) -> bool:
    """The names that keep a bond fund out of the ATH and new-security tables; all join the comparison."""
    return any(kw in name for kw in KR_BOND_ETF_KEYWORDS)

def kr_issuer_from_brand(name: str):
    up = name.upper()
    for b, issuer in KR_ETF_ISSUER_BRANDS:
        if up.startswith(b):
            return issuer
    return None

def classify_kr_etf(name: str) -> str:
    """ETF 이름 키워드로 자산군/테마 분류 (예: '주식 · 미국 반도체', '원자재 · 금')."""
    n = name.upper()
    tag = " (인버스)" if "인버스" in name else (" (레버리지)" if ("레버리지" in name or "2X" in n) else "")
    if re.search(r"골드|금현물|KRX ?금|금선물|(?<![가-힣])금(?![가-힣융])", name):
        return "원자재 · 금" + tag
    if re.search(r"은선물|실버|(?<![가-힣])은(?![가-힣행])\b", name) and "은행" not in name:
        return "원자재 · 은" + tag
    for kw, label in (("구리","구리"),("원유","원유"),("WTI","원유"),("천연가스","천연가스"),
                      ("농산물","농산물"),("콩","농산물"),("원자재","원자재"),("팔라듐","귀금속"),
                      ("탄소배출권","탄소배출권")):
        if kw in name or kw in n:
            return f"원자재 · {label}" + tag
    if re.search(r"비트코인|이더리움|BTC|ETH", n):
        return "가상자산" + tag
    if re.search(r"리츠|부동산", name):
        return "부동산(리츠)" + tag
    if re.search(r"달러선물|엔선물|위안|엔화|달러(?!채)", name):
        return "통화" + tag
    region = None
    for pat, label in ((r"미국|나스닥|S&P|다우|NASDAQ|(?<![A-Z])US(?![A-Z])", "미국"), (r"중국|차이나|항셍|CSI|홍콩", "중국"),
                       (r"인도(?!네시아)", "인도"), (r"일본|닛케이|TOPIX", "일본"), (r"베트남", "베트남"),
                       (r"유럽|독일|영국|프랑스", "유럽"), (r"신흥국|글로벌|선진국|MSCI|해외|아시아", "해외")):
        if re.search(pat, n):
            region = label
            break
    theme = None
    for pat, label in ((r"반도체", "반도체"), (r"2차전지|배터리", "2차전지"),
                       (r"바이오|헬스케어|제약", "바이오/헬스케어"), (r"(?<![A-Z])AI(?![A-Z])|인공지능", "AI"),
                       (r"로봇", "로봇"), (r"방산|우주", "방산/우주"), (r"조선|해운", "조선/해운"),
                       (r"자동차|전기차", "자동차"), (r"은행|증권|보험|금융", "금융"),
                       (r"건설|인프라", "건설/인프라"), (r"원자력|원전|전력|에너지|태양광|수소", "에너지"),
                       (r"게임|미디어|콘텐츠|엔터", "미디어/게임"),
                       (r"소프트웨어|클라우드|인터넷|플랫폼|테크|빅테크", "IT/플랫폼"),
                       (r"배당|커버드콜|프리미엄|인컴", "배당/인컴"),
                       (r"ESG|밸류|퀄리티|모멘텀|저변동|팩터", "스타일/팩터"),
                       (r"코스피|KOSPI|200|코스닥|KRX300|TOP ?10|지수", "시장지수")):
        if re.search(pat, n):
            theme = label
            break
    label = " ".join(x for x in (region, theme or ("시장지수" if region else None)) if x) or "시장지수"
    return "주식 · " + (label or "기타") + tag

# ── 한국 ETF 목록/상세 수집 ────────────────────────────────────────────────
_KR_ETF_DIAG = {"base_logged": False}
_KR_ETF_CATALOG_URL = "https://finance.naver.com/api/sise/etfItemList.nhn"
# The official, unpaginated list contained 1,188 ETFs on 2026-11-17.  Reject
# implausibly small responses (including a truncated 100/300-row page), rather
# than publishing a report that silently omits most of the Korean universe.
_KR_ETF_CATALOG_MINIMUM = 1000


def _parse_kr_etf_catalog(data) -> dict:
    if not isinstance(data, dict) or data.get("resultCode") != "success":
        raise ValueError("ETF full-list resultCode is not success")
    result = data.get("result")
    rows = result.get("etfItemList") if isinstance(result, dict) else None
    if not isinstance(rows, list) or len(rows) < _KR_ETF_CATALOG_MINIMUM:
        raise ValueError(f"ETF full-list inventory is incomplete: "
                         f"{len(rows) if isinstance(rows, list) else 'missing'}"
                         f" < {_KR_ETF_CATALOG_MINIMUM}")
    out = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("ETF full-list contains a non-object row")
        code, name = row.get("itemcode"), row.get("itemname")
        if (not isinstance(code, str) or not re.fullmatch(r"[0-9A-Z]{6}", code)
                or not isinstance(name, str) or not name.strip() or code in out):
            raise ValueError("ETF full-list contains an invalid or duplicate security")
        # This legacy list reports marketSum in KRW 100 million, unlike the
        # detail API's totalNetAssets in raw KRW. Market cap is not fund AUM.
        mcap = None
        try:
            raw_mcap = float(str(row.get("marketSum")).replace(",", ""))
            if math.isfinite(raw_mcap) and raw_mcap > 0:
                mcap = round(raw_mcap / 10000, 4)
        except (TypeError, ValueError):
            pass
        out[code] = {"name": name.strip(), "mcap": mcap, "aum": None,
                     "market": "KOSPI", "is_etf": True,
                     "investment_area": None, "investment_area_source": None}
    if len(out) != len(rows):
        raise ValueError("ETF full-list row/unique count differs")
    return out

def get_kr_etf_universe() -> dict:
    """Read Naver's whole ETF inventory; never substitute an empty/partial page."""
    last_error = None
    for attempt in range(3):
        try:
            r = requests.get(_KR_ETF_CATALOG_URL, headers=UA, timeout=20)
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            # The live endpoint is CP949 JSON. Decode explicitly instead of
            # requests' ISO-8859-1 text default; also accept a future UTF-8 move.
            data = None
            for codec in ("utf-8-sig", "cp949"):
                try:
                    data = json.loads(r.content.decode(codec))
                    break
                except (UnicodeDecodeError, json.JSONDecodeError):
                    continue
            if data is None:
                raise ValueError("ETF full-list is not valid UTF-8/CP949 JSON")
            out = _parse_kr_etf_catalog(data)
            log.info("한국 ETF 전체 유니버스: 원본 %s행 / 고유 %s종목, "
                     "full-list=%s, 최소검사=%s, encoding=%s (전체 행 검증)",
                     len(data["result"]["etfItemList"]), len(out),
                     _KR_ETF_CATALOG_URL, _KR_ETF_CATALOG_MINIMUM, codec)
            return out
        except Exception as error:
            last_error = error
            log.warning("한국 ETF 전체 목록 재시도 %s/3: %s", attempt + 1, error)
            if attempt < 2:
                time.sleep(.5 * (attempt + 1))
    raise RuntimeError(f"한국 ETF 전체 목록 수집 실패: {last_error}") from last_error

def fetch_kr_etf_base(code: str):
    try:
        r = requests.get(f"https://stock.naver.com/api/domestic/detail/{code}/ETFBase",
                         headers=UA, timeout=10)
        if r.status_code != 200:
            return None
        data = r.json()
        if isinstance(data, dict):
            if not _KR_ETF_DIAG["base_logged"]:
                _KR_ETF_DIAG["base_logged"] = True
                log.info(f"  [진단ETF] ETFBase {code} 키: {json.dumps(_flatten(data), ensure_ascii=False)[:900]}")
            return data
    except Exception:
        pass
    return None

def parse_kr_etf_base(data):
    flat = _flatten(data)
    index_nm = _find_val(flat, [(["index"], ["name", "nm"], ["rate", "price", "value", "code", "type"]),
                                (["benchmark"], [], ["rate"]), (["underlying"], [], ["rate", "code"]),
                                (["trackingindex"], [], [])])
    issuer = _find_val(flat, [(["issuer"], [], ["code"]), (["manage"], ["company", "corp", "name", "nm"], []),
                              (["amc"], [], []), (["company"], ["name", "nm"], []), (["운용"], [], [])])
    raw_date = _find_val(flat, [(["list"], ["date", "dt", "day"], ["type"]), (["setup"], [], []),
                                (["inception"], [], []), (["establish"], [], []),
                                (["found"], ["date", "dt"], [])])
    def exact(key):
        return next((v for k, v in flat.items() if k.split(".")[-1].lower() == key.lower()), None)
    # Confirmed ETFBase fields: totalNetAssets is raw KRW, not 억원.
    net_assets = None
    try:
        raw = float(str(exact("totalNetAssets")).replace(",", ""))
        if math.isfinite(raw) and raw > 0:
            net_assets = round(raw / 1e12, 4)
    except (TypeError, ValueError):
        pass
    area = exact("etfType")
    return {"etf_index": exact("etfBaseIdx") or (index_nm if isinstance(index_nm, str) else None),
            "issuer": exact("issueName") or (issuer if isinstance(issuer, str) else None),
            "inception": _norm_date(exact("listedDate") or raw_date),
            "aum": net_assets,
            "investment_area": area if isinstance(area, str) and area.strip() else None,
            "investment_area_source": "Naver ETF 공시 분류" if isinstance(area, str) and area.strip() else None}

# ── 미국 ETF 분류/보강 ───────────────────────────────────────────────────
US_CATEGORY_KO = etf_labels.US_CATEGORIES

def classify_us_etf(name: str, category) -> str:
    n = (name or "").upper()
    cat = (category or "")
    cl = cat.lower()
    miners = ("MINER" in n or "MINING" in n)
    if not miners and (("commodit" in cl) or re.search(r"\bGOLD\b|\bSILVER\b|PLATINUM|PALLADIUM|\bOIL\b|CRUDE|NATURAL GAS|COPPER|URANIUM|AGRICULT|COMMODITY", n)):
        sub = "금" if "GOLD" in n else "은" if "SILVER" in n else "원유" if re.search(r"\bOIL\b|CRUDE", n) else \
              "구리" if "COPPER" in n else "천연가스" if "NATURAL GAS" in n else "원자재"
        return f"원자재 · {sub}"
    if "digital asset" in cl or re.search(r"BITCOIN|ETHER(?!NET)|CRYPTO", n):
        return "가상자산"
    if "real estate" in cl or "REIT" in n:
        return "부동산(리츠)"
    if "currency" in cl:
        return "통화"
    return "주식 · " + (US_CATEGORY_KO.get(cat, cat) if cat else "기타")

def _extract_us_index(summary: str):
    if not summary:
        return None
    m = re.search(r"(?:track|tracks|tracking|replicate|replicates|seeks to track|designed to track|benchmark)"
                  r"[^.]{0,140}?\b(?:the\s+)?([A-Z][A-Za-z0-9&\.\-\u00C0-\u017F ]{2,80}?\bIndex)\b", summary)
    return m.group(1).strip() if m else None

def enrich_us_etf(tk: str, name: str, usd_krw: float) -> dict:
    """yfinance info로 운용사·분류·AUM·설립일·추종지수 보강. None 값은 제외해서 반환."""
    res = {}
    try:
        info = yf.Ticker(tk).info or {}
    except Exception:
        info = {}
    res["issuer"] = info.get("fundFamily")
    res["etf_kind"] = classify_us_etf(name, info.get("category"))
    sector, category = info.get("sector"), info.get("category")
    res["investment_area"] = (INDUSTRY_KR.get(sector, sector) if sector else
                              US_CATEGORY_KO.get(category, category) if category else None)
    res["investment_area_source"] = "Yahoo 펀드 분류" if res["investment_area"] else None
    ta = info.get("totalAssets")
    if isinstance(ta, (int, float)) and math.isfinite(ta) and ta > 0:
        res["aum"] = round(ta * usd_krw / 1e12, 4)
    inc = info.get("fundInceptionDate")
    if isinstance(inc, (int, float)) and inc > 0:
        try:
            res["inception"] = datetime.fromtimestamp(inc, tz=timezone.utc).date().isoformat()
            res["inception_source"] = "Yahoo fundInceptionDate(가격이력 교차검증)"
            res["inception_verified"] = False
        except Exception:
            pass
    if tk in US_ETF_VERIFIED_LAUNCH:
        res.update(US_ETF_VERIFIED_LAUNCH[tk])
        res["inception_verified"] = True
    res["etf_index"] = _extract_us_index(info.get("longBusinessSummary") or "")
    res.update(etf_strategy.management_style_metadata({"ticker": tk, "name": name, "market": "US"}, info))
    return {k: v for k, v in res.items() if v is not None or k in etf_strategy.STYLE_FIELDS}


# ── ETF 전용 섹션 HTML ─────────────────────────────────────────────────────
def _etf_pct(v):
    if v is None:
        return "<span style='color:#aaa'>-</span>"
    color = "#c0392b" if v > 0 else "#2980b9" if v < 0 else "#555"
    return f"<span style='color:{color};font-weight:bold'>{v:+.1f}%</span>"

def _etf_aum(v):
    if not v:
        return "-"
    if v < 0.1:
        return f"{v * 1e4:,.0f}억"
    return f"{v:,.2f}조" if v < 10 else f"{v:,.1f}조"

def build_etf_info(us, kr, comparison_etfs=None):
    """List every ETF: ranked by CAGR, then funds under one year, then funds without a price."""
    pool = ([s for s in kr + us if s.get("asset_type") == "ETF"] if comparison_etfs is None
            else list(comparison_etfs))
    ranked, short, unavailable = [], [], []
    for item in pool:
        metrics = _etf_lifetime_metrics(item)
        row = {**item, **(metrics or {}), **etf_strategy.management_style_metadata(item)}
        # Eligibility uses the original price interval, never its rounded
        # display text or an earlier official fund inception date.
        (unavailable if metrics is None else
         short if metrics["lifetime_years"] < email_layout.ETF_MINIMUM_YEARS else ranked).append(row)
    ranked.sort(key=lambda item: item["lifetime_cagr"], reverse=True)
    # An annualized figure from a few weeks is meaningless, so these compare by actual growth.
    short.sort(key=lambda item: (-item["cumulative_growth"], str(item["ticker"])))
    unavailable.sort(key=lambda item: str(item["ticker"]))
    return {"rows": ranked + short + unavailable, "pool": len(pool), "with_ret": len(ranked) + len(short),
            "eligible_count": len(ranked), "below_minimum_years": len(short)}


def etf_section_html(etf_info):
    return email_layout.etf_section_html(etf_info)

def dl(tickers, period, chunk=80, sleep=1.2):
    out={}; n=len(tickers); collected=0
    if not n: return out
    for i in range(0,n,chunk):
        grp=tickers[i:i+chunk]; bn=i//chunk+1
        log.info(f"  US[{bn}/{(n+chunk-1)//chunk}] {i+1}~{min(i+chunk,n)}/{n} ({period})")
        try:
            raw=yf.download(grp,period=period,progress=False,auto_adjust=False,actions=True,group_by="ticker")
            if raw.empty:
                log.warning("  US[%s] 가격 응답이 비어 있습니다 (%s)", bn, period)
                time.sleep(sleep); continue
            for tk in grp:
                try:
                    if isinstance(raw.columns, pd.MultiIndex):
                        frame = raw[tk]
                    elif len(grp) == 1:
                        frame = raw
                    else:
                        raise RuntimeError("여러 종목 응답에 티커 구분이 없습니다")
                    dates, prices, raw_prices = _history_prices(frame)
                    if not dates:
                        raise RuntimeError("수정종가 데이터가 비어 있습니다")
                    s = pd.Series(prices, index=pd.to_datetime(dates))
                    s.attrs["raw_close_by_date"] = dict(zip(dates, raw_prices))
                    s.attrs["split_events"] = _history_splits(frame)
                    collected += 1
                    if len(s)>=10: out[tk]=s
                except Exception as e:
                    log.warning("  US 가격 처리 실패: %s (%s): %s: %s", tk, period, type(e).__name__, e)
        except Exception as e: log.error(f"  US[{bn}] {e}")
        time.sleep(sleep)
    if not collected:
        log.error("미국 가격 수집 실패: %s, %s개 종목 모두 유효한 시세 없음", period, n)
    log.info(f"  US완료:{len(out)}/{n}"); return out

# 미국 본토 주요 ETF (시가총액·거래량 상위 위주, 채권형 제외). NASDAQ 심볼 파일이 막혀도
# 항상 포함되도록 정적 목록으로 관리함. 빠진 ETF가 있으면 "티커": "이름" 한 줄만 추가하면 됨.
US_MAJOR_ETFS = {
    # 미국 시장 전체/대형주
    "SPY":"SPDR S&P 500 ETF Trust","VOO":"Vanguard S&P 500 ETF","IVV":"iShares Core S&P 500 ETF",
    "VTI":"Vanguard Total Stock Market ETF","QQQ":"Invesco QQQ Trust, Series 1","QQQM":"Invesco NASDAQ 100 ETF",
    # Issuer/SEC notice: SPLG changed to SPYM on 2025-10-31; preserve its fund history.
    # https://www.sec.gov/Archives/edgar/data/1064642/000119312525245731/d852395d497k.htm
    "DIA":"SPDR Dow Jones Industrial Average ETF Trust","SPYM":"State Street SPDR Portfolio S&P 500 ETF",
    "RSP":"Invesco S&P 500 Equal Weight ETF","VV":"Vanguard Large-Cap ETF","SCHX":"Schwab U.S. Large-Cap ETF",
    "SCHB":"Schwab U.S. Broad Market ETF","ITOT":"iShares Core S&P Total U.S. Stock Market ETF",
    "IWB":"iShares Russell 1000 ETF","OEF":"iShares S&P 100 ETF","XLG":"Invesco S&P 500 Top 50 ETF",
    "DFAC":"Dimensional U.S. Core Equity 2 ETF","MAGS":"Roundhill Magnificent Seven ETF",
    # 중소형주
    "IWM":"iShares Russell 2000 ETF","IJH":"iShares Core S&P Mid-Cap ETF","IJR":"iShares Core S&P Small-Cap ETF",
    "MDY":"SPDR S&P MidCap 400 ETF Trust","VB":"Vanguard Small-Cap ETF","VO":"Vanguard Mid-Cap ETF",
    "SCHA":"Schwab U.S. Small-Cap ETF","IWR":"iShares Russell Mid-Cap ETF","AVUV":"Avantis U.S. Small Cap Value ETF",
    "VBR":"Vanguard Small-Cap Value ETF","VBK":"Vanguard Small-Cap Growth ETF","VOT":"Vanguard Mid-Cap Growth ETF",
    "IWO":"iShares Russell 2000 Growth ETF","IWN":"iShares Russell 2000 Value ETF","IWP":"iShares Russell Mid-Cap Growth ETF",
    # 성장/가치/팩터
    "VUG":"Vanguard Growth ETF","VTV":"Vanguard Value ETF","IWF":"iShares Russell 1000 Growth ETF",
    "IWD":"iShares Russell 1000 Value ETF","SCHG":"Schwab U.S. Large-Cap Growth ETF","SPYG":"SPDR Portfolio S&P 500 Growth ETF",
    "SPYV":"SPDR Portfolio S&P 500 Value ETF","IVW":"iShares S&P 500 Growth ETF","IVE":"iShares S&P 500 Value ETF",
    "IUSG":"iShares Core S&P U.S. Growth ETF","IUSV":"iShares Core S&P U.S. Value ETF","MTUM":"iShares MSCI USA Momentum Factor ETF",
    "QUAL":"iShares MSCI USA Quality Factor ETF","USMV":"iShares MSCI USA Min Vol Factor ETF","SPMO":"Invesco S&P 500 Momentum ETF",
    "SPHQ":"Invesco S&P 500 Quality ETF","SPLV":"Invesco S&P 500 Low Volatility ETF","COWZ":"Pacer US Cash Cows 100 ETF",
    "MOAT":"VanEck Morningstar Wide Moat ETF",
    # 배당/인컴
    "SCHD":"Schwab U.S. Dividend Equity ETF","VIG":"Vanguard Dividend Appreciation ETF","VYM":"Vanguard High Dividend Yield ETF",
    "DGRO":"iShares Core Dividend Growth ETF","DVY":"iShares Select Dividend ETF","HDV":"iShares Core High Dividend ETF",
    "SDY":"SPDR S&P Dividend ETF","NOBL":"ProShares S&P 500 Dividend Aristocrats ETF","JEPI":"JPMorgan Equity Premium Income ETF",
    "JEPQ":"JPMorgan Nasdaq Equity Premium Income ETF",
    # 섹터
    "XLK":"Technology Select Sector SPDR Fund","XLF":"Financial Select Sector SPDR Fund","XLV":"Health Care Select Sector SPDR Fund",
    "XLE":"Energy Select Sector SPDR Fund","XLY":"Consumer Discretionary Select Sector SPDR Fund",
    "XLP":"Consumer Staples Select Sector SPDR Fund","XLI":"Industrial Select Sector SPDR Fund","XLU":"Utilities Select Sector SPDR Fund",
    "XLB":"Materials Select Sector SPDR Fund","XLRE":"Real Estate Select Sector SPDR Fund","XLC":"Communication Services Select Sector SPDR Fund",
    "VGT":"Vanguard Information Technology ETF","VHT":"Vanguard Health Care ETF","VFH":"Vanguard Financials ETF",
    "VDE":"Vanguard Energy ETF","VIS":"Vanguard Industrials ETF","VPU":"Vanguard Utilities ETF","VOX":"Vanguard Communication Services ETF",
    "FTEC":"Fidelity MSCI Information Technology Index ETF","IYW":"iShares U.S. Technology ETF","IXN":"iShares Global Tech ETF",
    "QTEC":"First Trust NASDAQ-100-Technology Sector Index Fund","FDN":"First Trust Dow Jones Internet Index Fund",
    # 테마/산업
    "SMH":"VanEck Semiconductor ETF","SOXX":"iShares Semiconductor ETF","SOXQ":"Invesco PHLX Semiconductor ETF",
    "XSD":"SPDR S&P Semiconductor ETF","IGV":"iShares Expanded Tech-Software Sector ETF","XBI":"SPDR S&P Biotech ETF",
    "IBB":"iShares Biotechnology ETF","XHB":"SPDR S&P Homebuilders ETF","ITB":"iShares U.S. Home Construction ETF",
    "KRE":"SPDR S&P Regional Banking ETF","KBE":"SPDR S&P Bank ETF","XOP":"SPDR S&P Oil & Gas Exploration & Production ETF",
    "OIH":"VanEck Oil Services ETF","ITA":"iShares U.S. Aerospace & Defense ETF","XAR":"SPDR S&P Aerospace & Defense ETF",
    "ARKK":"ARK Innovation ETF","ARKQ":"ARK Autonomous Technology & Robotics ETF","ARKG":"ARK Genomic Revolution ETF",
    "ARKW":"ARK Next Generation Internet ETF","BOTZ":"Global X Robotics & Artificial Intelligence ETF",
    "ROBO":"ROBO Global Robotics and Automation Index ETF","AIQ":"Global X Artificial Intelligence & Technology ETF",
    "CIBR":"First Trust NASDAQ Cybersecurity ETF","HACK":"Amplify Cybersecurity ETF","SKYY":"First Trust Cloud Computing ETF",
    "CLOU":"Global X Cloud Computing ETF","URA":"Global X Uranium ETF","LIT":"Global X Lithium & Battery Tech ETF",
    "TAN":"Invesco Solar ETF","ICLN":"iShares Global Clean Energy ETF","PAVE":"Global X U.S. Infrastructure Development ETF",
    # 레버리지(서학개미 인기)
    "TQQQ":"ProShares UltraPro QQQ","SOXL":"Direxion Daily Semiconductor Bull 3X Shares","UPRO":"ProShares UltraPro S&P500",
    "SPXL":"Direxion Daily S&P 500 Bull 3X Shares","QLD":"ProShares Ultra QQQ","SSO":"ProShares Ultra S&P500",
    "TECL":"Direxion Daily Technology Bull 3X Shares",
    # 해외/신흥국
    "VEA":"Vanguard FTSE Developed Markets ETF","VWO":"Vanguard FTSE Emerging Markets ETF","IEFA":"iShares Core MSCI EAFE ETF",
    "IEMG":"iShares Core MSCI Emerging Markets ETF","EFA":"iShares MSCI EAFE ETF","EEM":"iShares MSCI Emerging Markets ETF",
    "VXUS":"Vanguard Total International Stock ETF","IXUS":"iShares Core MSCI Total International Stock ETF",
    "ACWI":"iShares MSCI ACWI ETF","VT":"Vanguard Total World Stock ETF","VEU":"Vanguard FTSE All-World ex-US ETF",
    "SCHF":"Schwab International Equity ETF","SCHE":"Schwab Emerging Markets Equity ETF","FXI":"iShares China Large-Cap ETF",
    "MCHI":"iShares MSCI China ETF","KWEB":"KraneShares CSI China Internet ETF","EWJ":"iShares MSCI Japan ETF",
    "EWY":"iShares MSCI South Korea ETF","EWT":"iShares MSCI Taiwan ETF","INDA":"iShares MSCI India ETF",
    "EWZ":"iShares MSCI Brazil ETF","EWG":"iShares MSCI Germany ETF","VGK":"Vanguard FTSE Europe ETF",
    "EZU":"iShares MSCI Eurozone ETF","EWU":"iShares MSCI United Kingdom ETF","EWC":"iShares MSCI Canada ETF",
    "EWA":"iShares MSCI Australia ETF","VNM":"VanEck Vietnam ETF","DXJ":"WisdomTree Japan Hedged Equity Fund",
    # 원자재/귀금속/광산
    "GLD":"SPDR Gold Shares","IAU":"iShares Gold Trust","GLDM":"SPDR Gold MiniShares Trust","SLV":"iShares Silver Trust",
    "PPLT":"abrdn Physical Platinum Shares ETF","PALL":"abrdn Physical Palladium Shares ETF","CPER":"United States Copper Index Fund",
    "USO":"United States Oil Fund LP","UNG":"United States Natural Gas Fund LP","DBC":"Invesco DB Commodity Index Tracking Fund",
    "GSG":"iShares S&P GSCI Commodity-Indexed Trust","DBA":"Invesco DB Agriculture Fund","COPX":"Global X Copper Miners ETF",
    "GDX":"VanEck Gold Miners ETF","GDXJ":"VanEck Junior Gold Miners ETF","SIL":"Global X Silver Miners ETF",
    "URNM":"Sprott Uranium Miners ETF","REMX":"VanEck Rare Earth and Strategic Metals ETF","XME":"SPDR S&P Metals & Mining ETF",
    # 리츠/가상자산/통화
    "VNQ":"Vanguard Real Estate ETF","IYR":"iShares U.S. Real Estate ETF","SCHH":"Schwab U.S. REIT ETF","REET":"iShares Global REIT ETF",
    "IBIT":"iShares Bitcoin Trust ETF","FBTC":"Fidelity Wise Origin Bitcoin Fund","GBTC":"Grayscale Bitcoin Trust ETF",
    "ETHA":"iShares Ethereum Trust ETF","BITO":"ProShares Bitcoin ETF","UUP":"Invesco DB US Dollar Index Bullish Fund",
}

def _load_nasdaq_symbol_file(fname, ec, tc, exch_name, tickers, exchange_map, security_names, etf_flags):
    """NASDAQ 심볼 파일 로드. www 호스트 → ftp 호스트 순으로 시도, 호스트당 10초 타임아웃.
    (2026-09 중순부터 ftp 호스트가 GitHub Actions에서 매번 타임아웃 → 로그로 확인됨)
    ETF는 US_MAJOR_ETFS 소속만 통과시킴 (전체 ETF는 수천 개라 잡음·지연이 큼)."""
    for base in ("https://www.nasdaqtrader.com/dynamic/SymbolDirectory/",
                 "https://ftp.nasdaqtrader.com/dynamic/SymbolDirectory/"):
        try:
            r = requests.get(base + fname, headers=UA, timeout=10)
            if r.status_code != 200 or "|" not in r.text:
                log.warning(f"  NASDAQ 심볼 {fname} status={r.status_code} ({base})")
                continue
            added = 0
            for line in r.text.strip().split("\n")[1:-1]:
                p = line.split("|")
                if len(p) <= max(ec, tc, 1): continue
                sym = p[0].strip()
                is_test = len(p) > tc and p[tc].strip() == "Y"
                is_etf  = len(p) > ec and p[ec].strip() == "Y"
                if not sym or is_test or not sym.replace("-", "").isalpha(): continue
                if is_etf and sym not in US_MAJOR_ETFS: continue
                tickers.add(sym); exchange_map[sym] = exch_name
                security_names[sym] = p[1].strip() if len(p) > 1 else sym
                etf_flags[sym] = is_etf
                added += 1
            log.info(f"  NASDAQ 심볼 {fname}: {added}개 ({base})")
            return True
        except Exception as e:
            log.warning(f"  NASDAQ 심볼 {fname} 실패 ({base}): {e}")
    return False

def get_us_tickers():
    tickers=set(); exchange_map={}; sp500_set=set()
    security_names={}; etf_flags={}
    # 컬럼 인덱스: nasdaqlisted.txt = Symbol|Security Name|Market Category|Test Issue|
    #   Financial Status|Round Lot Size|ETF|NextShares (ETF=6, Test=3)
    # otherlisted.txt = ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|
    #   Test Issue|NASDAQ Symbol (ETF=4, Test=6)
    _load_nasdaq_symbol_file("nasdaqlisted.txt", 6, 3, "NASDAQ", tickers, exchange_map, security_names, etf_flags)
    _load_nasdaq_symbol_file("otherlisted.txt",  4, 6, "NYSE",   tickers, exchange_map, security_names, etf_flags)
    try:
        import pandas as pd
        r=requests.get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",headers=UA,timeout=20)
        df=pd.read_html(io.StringIO(r.text))[0]
        for s in df["Symbol"].tolist():
            sym=str(s).replace(".","-"); tickers.add(sym); sp500_set.add(sym)
            etf_flags.setdefault(sym, False)   # S&P500 구성종목은 전부 일반주
    except: pass
    # 미국 본토 주요 ETF: 심볼 파일 성공 여부와 무관하게 항상 포함 (QQQ 등)
    for sym, nm in US_MAJOR_ETFS.items():
        tickers.add(sym); security_names[sym] = nm
        etf_flags[sym] = True; exchange_map[sym] = "ETF"
    log.info(f"미국 {len(tickers)}종목 (주요 ETF {len(US_MAJOR_ETFS)}개 포함)")
    return sorted(tickers),exchange_map,sp500_set,security_names,etf_flags

US_BOND_ETF_KEYWORDS = ("BOND","TREASURY","MUNICIPAL","MUNI ","T-BILL","TIPS",
                        "HIGH YIELD BOND","CORPORATE BOND","AGGREGATE BOND",
                        "DURATION BOND","FIXED INCOME")

def get_us_ath(usd_krw, comparison_etfs=None, us_last=None):
    tickers,exchange_map,sp500_set,security_names,etf_flags=get_us_tickers()
    if not tickers: return []
    compare = comparison_etfs is not None
    etf_targets = [ticker for ticker in tickers if etf_flags.get(ticker, False)
                   and not any(word in security_names.get(ticker, ticker).upper() for word in US_BOND_ETF_KEYWORDS)]
    d1=dl(tickers,"1y",chunk=100,sleep=1.0)
    anchor = _performance_date(us_last) if us_last is not None else None
    for ticker, series in list(d1.items()):
        if anchor is not None:
            d1[ticker] = series[series.index.date <= anchor]
    stock_targets = {ticker for ticker in tickers if not etf_flags.get(ticker, False)}
    if stock_targets and not any(ticker in stock_targets and len(series) >= 2
                                 for ticker, series in d1.items()):
        raise RuntimeError("미국 일반주 1년 가격 수집 실패: 모든 일반주 시세가 누락됨")
    cands=[tk for tk,s in d1.items() if len(s)>=2 and float(s.iloc[-1])>=float(s.max())*0.90]
    log.info(f"미국 1단계후보:{len(cands)}")
    full_targets = list(dict.fromkeys(cands + (etf_targets if compare else [])))
    if not full_targets: return []
    d2=dl(full_targets,"max",chunk=25,sleep=2.0)
    stock_candidates = stock_targets.intersection(cands)
    if stock_candidates and not any(ticker in stock_candidates and len(series) >= 2
                                    for ticker, series in d2.items()):
        raise RuntimeError("미국 일반주 전체기간 가격 수집 실패: 모든 일반주 후보 시세가 누락됨")
    out=[]
    for tk,s in d2.items():
        try:
            raw_by_date = s.attrs.get("raw_close_by_date", {})
            split_events = s.attrs.get("split_events", [])
            if anchor is not None:
                s = s[s.index.date <= anchor]
            dates = [_performance_date(stamp) for stamp in s.index]
            prices = [float(value) for value in s.tolist()]
            metrics = _ath_price_metrics(dates, prices, price_basis="Yahoo 제공 수정주가(auto_adjust)", anchor=anchor)
            last, ath = metrics["price"], metrics["ath_price"]
            is_etf = etf_flags.get(tk, False)
            if last>=ath*0.90 or (compare and is_etf):
                sec_name = security_names.get(tk, tk)
                if is_etf and any(kw in sec_name.upper() for kw in US_BOND_ETF_KEYWORDS):
                    continue   # 채권형 ETF만 제외, 주식형 ETF는 통과
                mcap=None
                try:
                    m=getattr(yf.Ticker(tk).fast_info,"market_cap",None) or 0
                    if m>0: mcap=round(m*usd_krw/1e12,4)
                except: pass
                # 지수 레이블
                idx=[]
                if tk in DOW30: idx.append("Dow")
                if tk in sp500_set: idx.append("S&P500")
                idx.append(exchange_map.get(tk,"NYSE"))
                url=None  # Filled from Naver official security identity before rendering.
                perf={}
                if is_etf:
                    try:
                        perf=_etf_price_performance(
                            dates, prices,
                            price_basis="Yahoo 제공 수정주가(auto_adjust)", price_currency="USD",
                            not_before=US_ETF_VERIFIED_LAUNCH.get(tk, {}).get("inception"))
                    except Exception:
                        perf={}
                out.append({"ticker":tk,"name":sec_name if is_etf else tk,
                            "asset_type":"ETF" if is_etf else "주식",
                            "mcap":mcap,
                            "index":idx,"industry":None,
                            "market":"US","url":url, **perf, **metrics,
                            "raw_close_price": raw_by_date.get(dates[-1], last),
                            "raw_close_split_factor": _split_factor_after(split_events, dates[-1])})
        except: pass
    if compare:
        found = {row["ticker"] for row in out if row["asset_type"] == "ETF"}
        for ticker in etf_targets:
            if ticker not in found:
                # Missing batch data must remain visible to the bounded date
                # refetch stage, rather than silently disappearing from ranking.
                out.append({"ticker": ticker, "name": security_names.get(ticker, ticker),
                            "asset_type": "ETF", "market": "US", "index": [exchange_map.get(ticker, "ETF")],
                            "price": None, "change": None, "gap": None, "mcap": None,
                            "industry": None, "url": None,
                            "price_basis": "Yahoo 제공 수정주가(auto_adjust)", "price_currency": "USD"})
    if out:
        general = [s for s in out if s["asset_type"] != "ETF"]
        log.info(f"미국 일반주 업종 조회 중 ({len(general)}종목)...")
        with ThreadPoolExecutor(max_workers=10) as ex:
            futs={ex.submit(get_us_industry,s["ticker"]):s for s in general}
            for fut in as_completed(futs):
                s=futs[fut]
                try: s["industry"]=fut.result()
                except: s["industry"]=None
    etf_items=[s for s in out if s["asset_type"]=="ETF"]
    if etf_items:
        log.info(f"미국 ETF 상세 조회 중 ({len(etf_items)}종목)...")
        with ThreadPoolExecutor(max_workers=8) as ex:
            futs={ex.submit(enrich_us_etf,s["ticker"],s["name"],usd_krw):s for s in etf_items}
            for fut in as_completed(futs):
                s=futs[fut]
                try: s.update(fut.result())
                except Exception: pass
        for s in etf_items:
            s.setdefault("etf_kind", classify_us_etf(s["name"], None))
            s.setdefault("aum", s.get("mcap"))
            s.update(bond_etf=False, exposure=etf_labels.us_exposure(s["name"]))
            s.update(_validated_etf_metadata(s))
        log.info(f"미국 ETF 상세 결과: 운용사 {sum(1 for s in etf_items if s.get('issuer'))}/{len(etf_items)}, "
                 f"추종지수 {sum(1 for s in etf_items if s.get('etf_index'))}/{len(etf_items)}, "
                 f"원화 AUM {sum(1 for s in etf_items if s.get('aum'))}/{len(etf_items)}, "
                 f"투자분야 {sum(1 for s in etf_items if s.get('investment_area'))}/{len(etf_items)}")
    us_naver_links.resolve_us_links(out)
    for item in out:
        if item.get("raw_close_price") is not None:
            item.update(_us_reference_metadata(item, item["raw_close_price"], item.get("ath_end_date"),
                                               adjusted_price=item.get("price"),
                                               split_factor=item.get("raw_close_split_factor", 1.0)))
    if compare:
        comparison_etfs.extend(etf_items)
        out = [item for item in out if _ath_is_current(item, anchor)]
    else:
        out = [item for item in out if _ath_is_current(item, anchor)]
    out.sort(key=lambda x:x["gap"])
    log.info(f"미국 최종:{len(out)}"); return out

def _listed_close_check(raw_price, day, quote):
    """Compare a raw endpoint with the same-day close in the independent ETF list.

    Thinly traded funds close at slightly different prints, so a small difference stays
    unverified; a large one means that the two sources disagree about the security.
    """
    result = {"reference_price": None, "reference_date": None, "reference_source": None,
              "price_reference_status": "unverified", "price_reference_error": None}
    close = (quote or {}).get("close")
    if close is None or quote.get("close_date") != day.isoformat():
        return result
    result.update(reference_price=close, reference_date=day.isoformat(), reference_source=quote["url"])
    difference = abs(raw_price - close)
    if difference <= max(.02, close * .0002):
        result["price_reference_status"] = "matched"
    else:
        result["price_reference_error"] = f"same-day raw close differs by {difference / close * 100:.2f}%"
        if difference > close * .05:
            result["price_reference_status"] = "mismatch"
    return result


def get_us_etf_comparison(usd_krw, us_last=None, known=()):
    """Every other listed US ETF, for the return comparison only.

    Returns (rows, coverage). A fund without a usable history stays in the rows, so the
    report shows what could not be priced; the ATH and new-security tables never use them.
    """
    names, quotes, source = us_etf_market.us_etf_universe()
    records = us_etf_metadata.load()
    anchor, known = _performance_date(us_last) if us_last is not None else None, set(known)
    targets = [ticker for ticker in names if ticker not in known]
    log.info("미국 ETF 전체 목록: %s %s종목 · 추가 조회 %s종목 · 기본정보 %s종목",
             source, len(names), len(targets), sum(ticker in records for ticker in targets))
    reference = us_etf_market.NaverCloses()

    def summarize(ticker, dates, adjusted, raw):
        end = bisect.bisect_right(dates, anchor) if anchor is not None else len(dates)
        quote = quotes.get(ticker)
        dates, adjusted, raw, notes, basis = us_etf_market.usable_history(
            dates[:end], adjusted[:end], raw[:end],
            lambda start, stop: reference(quote["url"], start, stop) if quote else None, anchor or date.today())
        second_source = quote if basis == us_etf_market.PRICE_BASIS else None  # Naver cannot confirm its own close.
        return {**_etf_price_performance(dates, adjusted, price_basis=basis, price_currency="USD"),
                **_listed_close_check(raw[-1], dates[-1], second_source), "history_notes": notes}
    prices, failures = us_etf_market.collect_histories(targets, summarize)
    rows = []
    for ticker in targets:
        quote, record = quotes.get(ticker) or {}, records.get(ticker) or {}
        name = us_etf_market.display_name(ticker, names[ticker], record.get("name"), quote.get("name"))
        value = quote.get("market_value_usd")
        mcap = round(value * usd_krw / 1e12, 4) if value else None
        area = etf_labels.us_area(name, record.get("category"))
        row = {"ticker": ticker, "name": name, "asset_type": "ETF", "market": "US", "index": ["ETF"],
               "comparison_only": True, "price": None, "change": None, "gap": None, "mcap": mcap, "aum": mcap,
               "industry": None, "url": quote.get("url") or us_etf_market.quote_page(ticker),
               "issuer": record.get("family"), "etf_index": None, **area,
               "area_text": area["investment_area"] if area["bond_etf"] else None,
               "price_basis": us_etf_market.PRICE_BASIS, "price_currency": "USD",
               "history_error": failures.get(ticker), **prices.get(ticker, {}),
               **etf_strategy.recorded_us_style(ticker, record.get("style"))}
        if record.get("inception"):
            row.update(inception=record["inception"], inception_verified=False,
                       inception_source="Yahoo fundInceptionDate(가격이력 교차검증)")
        rows.append(_validated_etf_metadata(row))
    reviewed = [f"{row['ticker']}({'; '.join(row['history_notes'])})" for row in rows if row.get("history_notes")]
    if reviewed:
        log.warning("미국 ETF 시세 검토 후 오류 제외·대체: %s종목 · %s", len(reviewed), ", ".join(reviewed[:60]))
    if failures:
        log.warning("미국 ETF 가격이력 미확보: %s종목 · %s", len(failures),
                    ", ".join(f"{ticker}({reason})" for ticker, reason in list(failures.items())[:40]))
    log.info("미국 ETF 전체 수집: 가격 %s/%s · 시총 %s · 독립 시세 요청 %s회(무응답 %s)", len(prices), len(targets),
             sum(row["mcap"] is not None for row in rows), reference.requests, reference.unanswered)
    return rows, {"source": source, "listed": len(names)}


# ── 한국: 가격·시총 Naver Finance, 미확인 일반주 업종만 Yahoo 메타데이터 보강 ──
# 근거: finance.naver.com은 이미 업종 조회로 접속 성공이 확인됐고,
#       yfinance .KS/.KQ 배치·FDR·data.krx.co.kr 은 GitHub Actions에서 반복적으로 0건 반환됨.
def _kr_market_stock_page(market_type: str, start_idx: int, page_size: int = 100):
    """
    새 stock.naver.com JSON API 페이지 조회.
    (구 finance.naver.com/sise/sise_market_sum.naver HTML 페이지는 SPA로 전면 개편되어
     <table> 태그가 응답에 아예 없어짐 — 2026-09-15 진단 로그로 확인됨.
     신버전은 stock.naver.com/api/domestic/market/stock/default JSON을 사용.)
    반환: (rows: list[dict], raw_top_level_keys: list|None — 파싱 실패시 진단용)
    """
    url = "https://stock.naver.com/api/domestic/market/stock/default"
    params = {
        "tradeType": "KRX",
        "marketType": market_type,      # "KOSPI" 또는 "KOSDAQ"
        "orderType": "marketSum",       # 시가총액 순
        "startIdx": start_idx,
        "pageSize": page_size,
    }
    r = requests.get(url, headers=UA, params=params, timeout=15)

    log.info(f"  [진단p] {market_type} startIdx={start_idx} status={r.status_code} 응답길이={len(r.text)}")

    if r.status_code != 200:
        return [], None

    try:
        data = r.json()
    except Exception as e:
        log.warning(f"  [진단p] {market_type} startIdx={start_idx} JSON파싱실패: {e} body일부={r.text[:200]}")
        return [], None

    # 응답 최상위 구조 후보 탐색 (list 직접 반환 또는 흔한 wrapper 키들)
    rows = None
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        for key in ("stockList","list","items","data","content","stocks","result"):
            v = data.get(key)
            if isinstance(v, list):
                rows = v
                break
        if rows is None:
            log.info(f"  [진단p] {market_type} startIdx={start_idx} 응답 최상위 키: {list(data.keys())[:15]}")

    log.info(f"  [진단p] {market_type} startIdx={start_idx} rows개수={len(rows) if rows else 0}")
    return (rows or []), None


def _parse_kr_stock_row(row: dict):
    """itemcode/itemname/marketSum 등 문서화된 필드명 기준 파싱. 실패시 None."""
    try:
        code = str(row.get("itemcode") or row.get("code") or row.get("itemCode") or "").strip()
        name = str(row.get("itemname") or row.get("name") or row.get("itemName") or "").strip()
        if not code or not name:
            return None

        mcap = None
        raw_mcap = row.get("marketSum")
        if raw_mcap is not None:
            try:
                v = float(str(raw_mcap).replace(",", ""))
                if v > 0:
                    mcap = round(v / 1e12, 4)   # 원(raw) -> 조원. 기존 '억원' 가정이 틀려서
                                                 # 시가총액이 비정상적으로 크게 나왔던 원인이었음
            except Exception:
                pass

        return {"code": code, "name": name, "mcap": mcap, "_raw_mcap": raw_mcap}
    except Exception:
        return None


def get_kr_universe() -> dict:
    """{code: {"name":..., "mcap":..., "market":"KOSPI"|"KOSDAQ"}} — stock.naver.com JSON API 전량 순회"""
    universe = {}
    page_size = 100

    for market_type in ("KOSPI", "KOSDAQ"):
        start_idx = 0
        collected = 0
        for _ in range(60):   # 안전판: 최대 60페이지(=6000종목)까지만
            try:
                rows, _ = _kr_market_stock_page(market_type, start_idx, page_size)
            except Exception as e:
                log.error(f"{market_type} startIdx={start_idx} 요청 실패: {e}")
                rows = []

            if not rows:
                break

            for i, row in enumerate(rows):
                parsed = _parse_kr_stock_row(row)
                if parsed:
                    if start_idx == 0 and i == 0:
                        log.info(f"  [진단mcap] {market_type} 1위 {parsed['name']}({parsed['code']}) "
                                 f"raw_marketSum={parsed.get('_raw_mcap')} -> 변환후={parsed['mcap']}조")
                    universe[parsed["code"]] = {
                        "name": parsed["name"],
                        "mcap": parsed["mcap"],
                        "market": market_type,
                    }
                    collected += 1

            if len(rows) < page_size:
                break   # 마지막 페이지

            start_idx += page_size
            time.sleep(0.2)

        log.info(f"{market_type}: {collected}종목 (stock.naver.com JSON)")

    log.info(f"한국 전체 유니버스: {len(universe)}종목")
    return universe

def _kr_price_history(code: str, count: int = 3000) -> list:
    """네이버 fchart에서 일별 종가 리스트(오래된->최신 순) 반환"""
    try:
        url = f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count={count}&requestType=0"
        r = requests.get(url, headers=UA, timeout=15)
        items = re.findall(r"""data=['"]([^'"]+)['"]""", r.text)
        closes = []
        for it in items:
            parts = it.split("|")
            if len(parts) >= 5:
                try:
                    c = float(parts[4])
                    if c > 0: closes.append(c)
                except: pass
        return closes
    except Exception:
        return []

def _kr_price_history_dated(code: str, count: int = 8000):
    """네이버 fchart에서 (날짜 리스트, 종가 리스트) 반환 — ETF 1년·2년·3년·10년 및 누적수익률·설립일 계산용"""
    try:
        url = f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count={count}&requestType=0"
        r = requests.get(url, headers=UA, timeout=20)
        items = re.findall(r"""data=['"]([^'"]+)['"]""", r.text)
        dates, closes = [], []
        for it in items:
            parts = it.split("|")
            if len(parts) >= 5:
                try:
                    c = float(parts[4])
                    d = datetime.strptime(parts[0], "%Y%m%d").date()
                    if c > 0:
                        dates.append(d); closes.append(c)
                except Exception:
                    pass
        return dates, closes
    except Exception:
        return [], []


def _kr_etf_adjusted_performance(code, market, fallback):
    """Use verified fresh Yahoo adjusted history, or retain explicitly raw Naver closes."""
    expected_last = _performance_date(fallback.get("price_end_date") or fallback.get("last_date"))
    if expected_last is None:
        return None
    suffix = ".KQ" if market == "KOSDAQ" else ".KS"
    try:
        history = yf.Ticker(code + suffix).history(period="max", end=(expected_last + timedelta(days=1)).isoformat(),
                                                  auto_adjust=True, timeout=12)
        closes = history["Close"].dropna()
        dates = [stamp.date() for stamp in closes.index]
        prices = [float(value) for value in closes.tolist()]
        pairs = [(day, price) for day, price in zip(dates, prices) if day <= expected_last]
        dates, prices = [day for day, _ in pairs], [price for _, price in pairs]
        if (len(dates) < 2 or dates[-1] != expected_last
                or any(not math.isfinite(value) or value <= 0 for value in prices)):
            return None
        # A shorter Yahoo series would silently discard known inception-era prices.
        expected_first = _performance_date(fallback.get("price_start_date") or fallback.get("first_date"))
        if expected_first is not None and dates[0] > expected_first + timedelta(days=7):
            return None
        return _etf_price_performance(dates, prices,
                                      price_basis="Yahoo 제공 수정주가(auto_adjust)", price_currency="KRW")
    except Exception:
        return None


def get_kr_ath(usd_krw, kr_last=None, comparison_etfs=None):
    compare = comparison_etfs is not None
    universe = get_kr_universe() or {}
    if not universe:
        log.warning("한국 종목 유니버스 1차 수집 실패 — 일시적 네트워크 문제일 수 있어 30초 후 재시도")
        time.sleep(30)
        universe = get_kr_universe() or {}
    if not universe and not compare:
        log.error("한국 종목 유니버스 재시도까지 실패 — 0종목 반환 (네트워크 문제 지속 중일 가능성)")
        return []

    etf_universe = get_kr_etf_universe()
    for _code, _meta in etf_universe.items():
        if _code in universe:
            universe[_code]["is_etf"] = True
            universe[_code]["aum"] = _meta.get("aum")
            universe[_code]["investment_area"] = _meta.get("investment_area")
            universe[_code]["investment_area_source"] = _meta.get("investment_area_source")
            if not universe[_code].get("mcap") and _meta.get("mcap"):
                universe[_code]["mcap"] = _meta["mcap"]
        else:
            universe[_code] = _meta
    if not universe:
        log.warning("한국 주식·ETF 유니버스를 확보하지 못했습니다")
        return []
    etf_targets = {code: meta for code, meta in universe.items() if meta.get("is_etf")}
    log.info(f"한국 {len(universe)}종목 fchart 가격이력 조회 시작 (ETF {len(etf_universe)}종목 포함, 15 workers)...")

    def fetch_one(code, meta):
        name = meta["name"]
        if "스팩" in name:
            return None
        etf_flag = bool(meta.get("is_etf"))
        if etf_flag and not compare and kr_is_bond_etf(name):
            return None
        dates, closes = _kr_price_history_dated(code, count=8000 if etf_flag else 3000)
        anchor = _performance_date(kr_last) if kr_last is not None else None
        if anchor is not None and dates and len(dates) == len(closes):
            pairs = [(day, price) for day, price in zip(dates, closes)
                     if _performance_date(day) is not None and _performance_date(day) <= anchor]
            dates, closes = [day for day, _ in pairs], [price for _, price in pairs]
        if len(closes) < (2 if compare and etf_flag else 30):
            return None
        try:
            metrics = _ath_price_metrics(dates, closes, price_basis="네이버 차트 종가·배당조정 미확인", anchor=anchor)
        except (TypeError, ValueError):
            return None
        last, ath = metrics["price"], metrics["ath_price"]
        if last >= ath * 0.90 or (compare and etf_flag):
            res = {"ticker":code, "name":name, **metrics,
                   "mcap":meta.get("mcap"), "aum":meta.get("aum"),
                   "index":[meta.get("market","KR")], "industry":None,
                   "market":meta.get("market","KR"),
                   "is_etf":etf_flag,
                   "investment_area":meta.get("investment_area"),
                   "investment_area_source":meta.get("investment_area_source"),
                   "url":f"https://m.stock.naver.com/domestic/stock/{code}/total"}
            if etf_flag and dates and len(dates) == len(closes):
                res.update(_etf_price_performance(
                    dates, closes, price_basis="네이버 차트 종가·배당조정 미확인", price_currency="KRW"))
            return res
        return None

    out = []
    with ThreadPoolExecutor(max_workers=15) as ex:
        futs = {ex.submit(fetch_one, code, meta): code for code, meta in universe.items()}
        for fut in as_completed(futs):
            try:
                r = fut.result()
            except Exception as error:
                log.warning("한국 가격이력 조회 실패 %s: %s", futs[fut], type(error).__name__)
                continue
            if r: out.append(r)
    if compare:
        found = {row["ticker"] for row in out if row.get("is_etf")}
        for code, meta in etf_targets.items():
            if code not in found:
                out.append({"ticker": code, "name": meta["name"], "asset_type": "ETF", "is_etf": True,
                            "market": meta.get("market", "KOSPI"), "index": [meta.get("market", "KOSPI")],
                            "price": None, "change": None, "gap": None, "mcap": meta.get("mcap"),
                            "aum": meta.get("aum"), "industry": None,
                            "investment_area": meta.get("investment_area"),
                            "investment_area_source": meta.get("investment_area_source"),
                            "price_basis": "네이버 차트 종가·배당조정 미확인", "price_currency": "KRW",
                            "url": f"https://m.stock.naver.com/domestic/stock/{code}/total"})

    log.info(f"한국 ATH 후보: {len(out)}종목")

    general = [s for s in out if not s.get("is_etf")]
    for item in general:
        item["industry"] = KR_INDUSTRY_STATIC.get(item["ticker"])
    missing = [item for item in general if not item.get("industry")]
    # Price history remains Naver-only. Query Yahoo metadata only for unmatched equities.
    if missing:
        with ThreadPoolExecutor(max_workers=4) as ex:
            futures = {ex.submit(get_us_industry, item["ticker"] +
                       (".KQ" if item.get("market") == "KOSDAQ" else ".KS")): item for item in missing}
            for future in as_completed(futures):
                try:
                    futures[future]["industry"] = future.result()
                except Exception:
                    pass
    log.info(f"한국 일반주 업종: {sum(bool(item.get('industry')) for item in general)}/{len(general)} "
             f"(Yahoo 추가 조회 {len(missing)}개)")

    # ETF 판별은 국내 ETF 전체 목록 소속 여부로만 합니다(예: BNK금융지주는 주식).
    # 채권 ETF는 수익률 비교에만 넣고 ATH·신규 표에는 넣지 않습니다.
    for s in out:
        s["asset_type"] = "ETF" if s.get("is_etf") else "주식"
        if s.get("is_etf"):
            fixed, bond = etf_labels.kr_bond_area(s["name"]) or (None, False)
            s.update(comparison_only=kr_is_bond_etf(s["name"]), bond_etf=bond, area_text=fixed,
                     exposure=etf_labels.kr_exposure(s["name"]))

    etf_items = [s for s in out if s["asset_type"] == "ETF"]
    if etf_items:
        log.info(f"한국 ETF 상세 조회 중 ({len(etf_items)}종목)...")
        def enrich_kr(s):
            base = None
            try:
                base = fetch_kr_etf_base(s["ticker"])
                parsed = parse_kr_etf_base(base) if base else {}
            except Exception:
                parsed = {}
            s["etf_index"] = parsed.get("etf_index")
            s["issuer"] = parsed.get("issuer") or kr_issuer_from_brand(s["name"])
            s["inception"] = parsed.get("inception")
            if parsed.get("inception"):
                s["inception_source"] = "네이버 ETF 공시 상장일(가격이력 교차검증)"
                s["inception_verified"] = False
            s["aum"] = parsed.get("aum") or s.get("aum") or s.get("mcap")
            if parsed.get("investment_area"):
                s["investment_area"] = parsed["investment_area"]
                s["investment_area_source"] = parsed["investment_area_source"]
            s["etf_kind"] = classify_kr_etf(s["name"])
            s.update(etf_strategy.management_style_metadata(s, base))
            adjusted = _kr_etf_adjusted_performance(s["ticker"], s.get("market"), s)
            if adjusted is not None:
                s.update(adjusted)
            s.update(_validated_etf_metadata(s))
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(enrich_kr, etf_items))
        log.info(f"한국 ETF 상세 결과: 추종지수 {sum(1 for s in etf_items if s.get('etf_index'))}/{len(etf_items)}, "
                 f"운용사 {sum(1 for s in etf_items if s.get('issuer'))}/{len(etf_items)}, "
                 f"원화 AUM {sum(1 for s in etf_items if s.get('aum'))}/{len(etf_items)}, "
                 f"투자분야 {sum(1 for s in etf_items if s.get('investment_area'))}/{len(etf_items)}")

    if compare:
        comparison_etfs.extend(etf_items)
        out = [item for item in out if item.get("asset_type") != "ETF" or
               (not item["comparison_only"] and isinstance(item.get("gap"), (int, float)) and item["gap"] >= -10)]
    out.sort(key=lambda x:x["gap"])
    log.info(f"한국 최종:{len(out)}")
    return out

# ── 이메일 ────────────────────────────────────────────
BADGE_COLOR={"Dow":"#e74c3c","S&P500":"#2980b9","NASDAQ":"#27ae60",
              "NYSE":"#7f8c8d","KOSPI":"#1a1a2e","KOSDAQ":"#8e44ad"}
def _badges(labels):
    if not labels: return ""
    return f"<div style='margin-top:2px;font-size:11px;color:#888'>{' · '.join(labels)}</div>"

def tbl_html(stocks,title,currency,holiday,date_s,hmsg="",flag=""):
    return email_layout.stocks_table(stocks, title, currency, holiday, date_s, hmsg)


def build_email(us,kr,info,usd_krw,new_us=None,new_kr=None,diag=None,indices=None,
                etf_info=None):
    return email_layout.render_email(us, kr, info, usd_krw, new_us, new_kr,
                                     diag, indices, etf_info)

def build_subject(info):
    ut=" [휴장]" if info["us_holiday"] else ""; kt=" [휴장]" if info["kr_holiday"] else ""
    return f"ATH & ETF | 미국 {info['us_last_str']}{ut} / 한국 {info['kr_last_str']}{kt}"


def compose_email_message(html, subject, user, to, inline_images=None, plain_text=None,
                          attach_full_report=False):
    """Keep every row inline; add an HTML backup only when explicitly requested."""
    native_email.validate_delivery_size(html)
    inline_images=inline_images or {}
    msg = MIMEMultipart("related", policy=SMTP)
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    message_domain = user.rsplit("@", 1)[-1] if "@" in user else "gmail.com"
    msg["Date"], msg["Message-ID"] = formatdate(localtime=True), make_msgid(domain=message_domain)
    alternative = MIMEMultipart("alternative")
    alternative.attach(MIMEText(plain_text or "오늘의 ATH & ETF 전체 리포트입니다. HTML 보기에서 모든 후보와 ETF 수익률을 확인하세요.", "plain", "utf-8"))
    body = MIMEText("", "html", "utf-8")
    del body["Content-Transfer-Encoding"]
    body.set_payload(html.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"))
    body["Content-Transfer-Encoding"] = "8bit"
    alternative.attach(body)
    msg.attach(alternative)
    for country, png in email_flags.flag_images().items():
        asset = MIMEImage(png, _subtype="png")
        asset.add_header("Content-ID", "<u>" if country == "us" else "<k>")
        asset.add_header("Content-Disposition", "inline")
        msg.attach(asset)
    for cid,png in inline_images.items():
        if not re.fullmatch(r"us-report-\d{3}",cid) or "cid:"+cid not in html:
            raise RuntimeError("Invalid or unreferenced inline report image")
        asset=MIMEImage(png,_subtype="png")
        asset.add_header("Content-ID","<"+cid+">")
        asset.add_header("Content-Disposition","inline")
        msg.attach(asset)
    # Gmail clipping is a display concern, not a reason to skip the daily email.
    # HTML attachments can be filtered downstream; the complete body is the default.
    if attach_full_report and (native_email.clipping_risk(html)
                               or (not inline_images and len(msg.as_bytes()) > 95000)):
        full_report = email_flags.inline_flag_sources(report_inline.inline_sources(html, inline_images))
        attachment = MIMEApplication(full_report.encode("utf-8"), _subtype="octet-stream")
        attachment.add_header("Content-Disposition", "attachment", filename="ath-full-report.html")
        outer = MIMEMultipart("mixed", policy=SMTP)
        for header in ("Subject", "From", "To", "Date", "Message-ID"):
            outer[header] = msg[header]
            del msg[header]
        outer.attach(msg)
        outer.attach(attachment)
        msg = outer
    # Bound actual SMTP resources, independently of the mail client's clipping threshold.
    decoded_bytes = sum(len(part.get_payload(decode=True) or b"") for part in msg.walk() if not part.is_multipart())
    if decoded_bytes > 12000000:
        raise RuntimeError(f"Decoded email {decoded_bytes:,} bytes exceeds the inline image budget")
    wire = msg.as_bytes()
    if len(wire) > 20000000:
        raise RuntimeError("Serialized inline report exceeds the SMTP delivery budget")
    if max((len(line) for line in wire.split(b"\r\n")), default=0) > 998:
        raise RuntimeError("Serialized email exceeds the SMTP line limit")
    return msg


def send_email(html, subject, inline_images=None):
    import hashlib
    user=os.environ["GMAIL_USER"]; pwd=os.environ["GMAIL_APP_PASSWORD"]
    # 수신 주소는 GitHub Secrets(RECIPIENT_EMAIL)로만 받습니다. 공개 저장소에 주소를 남기지 않습니다.
    raw_to=os.environ.get("RECIPIENT_EMAIL","")
    preview_dir = Path("work")
    preview_dir.mkdir(exist_ok=True)
    receipt_path = preview_dir / "smtp-accepted.json"
    receipt_path.unlink(missing_ok=True)
    recipients = getaddresses([raw_to])
    if (re.search(r"[\r\n]", raw_to) or len(recipients) != 1
            or not re.fullmatch(r"[^\s<>@,;]+@[^\s<>@,;]+", recipients[0][1])):
        raise RuntimeError("RECIPIENT_EMAIL must contain one valid email address")
    to = recipients[0][1]
    msg = compose_email_message(html, subject, user, to, inline_images,
                                attach_full_report=os.environ.get("ATTACH_FULL_REPORT_HTML", "0") == "1")
    wire = msg.as_bytes()
    (preview_dir / "email-preview.html").write_text(report_inline.inline_sources(html, inline_images or {}), encoding="utf-8")
    tables = email_layout.inventory(html)
    us_rows, kr_rows = len(tables["us"]), len(tables["kr"])
    attachment_count = sum(part.get_content_disposition() == "attachment" for part in msg.walk())
    log.info(f"메일 전체 본문: 미국 {us_rows}종목 / 한국 {kr_rows}종목 / "
             f"{len(html.encode('utf-8')):,}바이트 / 전송 {len(wire):,}바이트 / 첨부 {attachment_count}개 / 추가 본문 이미지 {len(inline_images or {})}개")
    bodies = [part for part in msg.walk() if part.get_content_type() == "text/html"]
    if len(bodies) != 1 or bodies[0].get_payload(decode=True).decode("utf-8").replace("\r\n", "\n") != html.replace("\r\n", "\n"):
        raise RuntimeError("MIME body failed delivery validation")
    attachments = [part for part in msg.walk() if part.get_content_disposition() == "attachment"]
    if attachments:
        expected_report = email_flags.inline_flag_sources(report_inline.inline_sources(html, inline_images or {}))
        if (len(attachments) != 1 or attachments[0].get_filename() != "ath-full-report.html"
                or attachments[0].get_payload(decode=True) != expected_report.encode("utf-8")):
            raise RuntimeError("Complete report attachment failed delivery validation")
    with smtplib.SMTP_SSL("smtp.gmail.com",465) as smtp:
        smtp.ehlo()
        if not smtp.has_extn("8bitmime"):
            raise RuntimeError("SMTP server does not advertise 8BITMIME")
        smtp.login(user,pwd)
        refused = smtp.sendmail(user,to,wire,mail_options=("BODY=8BITMIME",))
        if not isinstance(refused, dict) or refused:
            raise RuntimeError("SMTP did not accept every recipient; no complete acceptance receipt")
    receipt = {"status": "smtp_accepted", "message_id": str(msg["Message-ID"]),
               "accepted_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
               "recipient_count": len(recipients),
               "refused_recipient_count": 0, "attachment_count": attachment_count,
               "body_sha256": hashlib.sha256(html.encode("utf-8")).hexdigest(),
               "body_bytes": len(html.encode("utf-8")),
               "wire_sha256": hashlib.sha256(wire).hexdigest(), "wire_bytes": len(wire),
               "inbox_delivery_verified": False}
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("SMTP_ACCEPTED: %s", json.dumps(receipt, ensure_ascii=False))
    log.info("✅ SMTP 접수 성공 · 수신함 도착 여부는 별도 확인")

CODE_VERSION = "2026-12-26-every-listed-us-and-korean-etf"

def main(prepare_only=False):
    log.info(f"=== ATH 리포트 시작 (코드버전: {CODE_VERSION}) ===")
    info=get_trading_info(); usd_krw=get_usd_krw(); indices=get_market_indices()
    comparison_etfs = []
    us=get_us_ath(usd_krw, comparison_etfs, us_last=info.get("us_last"))
    kr=get_kr_ath(usd_krw, info.get("kr_last"), comparison_etfs)
    # Backwards-compatible mocked collectors may return country rows without
    # populating their output list. Real collectors retain every ETF candidate.
    if not comparison_etfs:
        comparison_etfs = [row for row in kr + us if row.get("asset_type") == "ETF"]
    # 나머지 미국 ETF 전체는 수익률 비교에만 추가합니다. ATH·신규 표의 대상은 그대로입니다.
    try:
        other_us_etfs, us_listing = get_us_etf_comparison(
            usd_krw, info.get("us_last"), {row["ticker"] for row in comparison_etfs if row.get("market") == "US"})
    except Exception:
        # 추가 목록의 장애로 매일 보내는 리포트 전체를 멈추지 않으며, 빠진 사실은 메일에 그대로 표시합니다.
        log.exception("미국 ETF 전체 목록 수집 실패 · 주요 미국 ETF만 비교")
        other_us_etfs, us_listing = [], {"source": None, "listed": None}
    comparison_etfs.extend(other_us_etfs)
    synchronize_etf_market_dates(us, kr, info, comparison_etfs=comparison_etfs)
    # Updated ETF quotes can change ATH membership; they must never change
    # membership of the independent cumulative-return comparison corpus.
    us = _current_ath_rows(us, comparison_etfs, "US", info.get("us_last"))
    kr = _current_ath_rows(kr, comparison_etfs, "KR", info.get("kr_last"))
    market_dates = validate_etf_market_dates(us, kr, info, comparison_etfs)

    # 거래일 기준 스냅샷 비교 (같은 거래일 재실행해도 항상 동일 결과)
    us_date_key = info["us_last"].isoformat() if info.get("us_last") else datetime.now(KST).strftime("%Y-%m-%d")
    kr_date_key = info["kr_last"].isoformat() if info.get("kr_last") else datetime.now(KST).strftime("%Y-%m-%d")

    snapshots = load_snapshots()
    us_days_before = len(snapshots.get('US',{}))
    kr_days_before = len(snapshots.get('KR',{}))
    log.info(f"불러온 스냅샷 누적 일수 — US: {us_days_before}일치, KR: {kr_days_before}일치 "
             f"(이 숫자가 매번 실행 후에도 늘지 않고 그대로면 캐시 저장이 실패하고 있다는 뜻)")
    new_us = compute_new_tickers(us, snapshots, "US", us_date_key)
    new_kr = compute_new_tickers(kr, snapshots, "KR", kr_date_key)
    log.info(f"신규 티커: US {len(new_us)}개, KR {len(new_kr)}개 (US기준일:{us_date_key} KR기준일:{kr_date_key})")

    # 누적 등장 횟수 (오늘 스냅샷이 이미 반영된 상태이므로 오늘 포함해서 카운트됨)
    us_streak = compute_streak_counts(snapshots, "US")
    kr_streak = compute_streak_counts(snapshots, "KR")
    for s in us: s["streak"] = us_streak.get(s["ticker"], 1)
    for s in kr: s["streak"] = kr_streak.get(s["ticker"], 1)

    # ATH와 독립된 한국·미국 ETF 전체입니다. 1년 이상은 연평균 수익률, 1년 미만은 누적수익률로 정렬합니다.
    for item in comparison_etfs:
        item["area_label"] = email_layout.brief_investment_text(item)
    etf_info = build_etf_info(us, kr, comparison_etfs)
    etf_info["us_listing"] = us_listing
    log.info(f"ETF 섹션: 풀 {etf_info['pool']}개 / 연평균 누적수익률 산출 {etf_info['with_ret']}개 / "
             f"누적연수 {email_layout.ETF_MINIMUM_YEARS}년 이상 {etf_info['eligible_count']}개 / "
             f"{email_layout.ETF_MINIMUM_YEARS}년 미만 {etf_info['below_minimum_years']}개 / "
             f"메일 수록 전체 {len(etf_info['rows'])}개")
    for item in comparison_etfs:
        if item.get("ticker") == "TQQQ" and item.get("market") == "US":
            metrics = _etf_lifetime_metrics(item) or {}
            keys = ("ticker", "inception", "price_start_date", "price_end_date", "initial_adjusted_price",
                    "latest_adjusted_price", "cumulative_return", "lifetime_cagr", "lifetime_years", "gap", "date_status")
            audited = {**item, **metrics}
            detail = {key: audited.get(key) for key in keys}
            detail.update(in_ath_report=any(row["ticker"] == "TQQQ" for row in us),
                          in_comparison_universe=True,
                          displayed_rank=next((index for index, row in enumerate(etf_info["rows"], 1)
                                               if row.get("market") == "US" and row["ticker"] == "TQQQ"), None))
            log.info("ETF_TQQQ_VERIFIED: %s", json.dumps(detail, ensure_ascii=False))
        if item.get("ticker") == "DFAC" and item.get("asset_type") == "ETF":
            audited = {**item, **(_etf_lifetime_metrics(item) or {})}
            keys = ("inception", "inception_label", "inception_source", "inception_verified",
                    "requested_market_date", "date_status", "return_as_of",
                    "price_start_date", "price_end_date", "initial_adjusted_price", "latest_adjusted_price",
                    "return_ytd", "return2y", "return10y", "period_returns", "cumulative_return", "lifetime_years", "lifetime_cagr",
                    "price_basis", "price_currency")
            log.info("ETF 가격 검증 DFAC: %s", json.dumps({key: audited.get(key) for key in keys}, ensure_ascii=False))

    diag = {"us_days_before": us_days_before, "kr_days_before": kr_days_before}
    email_html = build_email(us, kr, info, usd_krw, new_us, new_kr, diag, indices, etf_info)
    expected = {"us": [s["ticker"] for s in us], "kr": [s["ticker"] for s in kr],
                "new": ["KR:" + s["ticker"] for s in new_kr] + ["US:" + s["ticker"] for s in new_us],
                "etf": [s["ticker"] for s in etf_info["rows"]]}
    email_layout.validate_inventory(email_html, expected)
    market_dates = bind_market_date_proof(email_html, expected, market_dates)
    email_layout.validate_etf_date_proof(email_html, expected, market_dates)
    log.info(f"기본 표 검증: 미국 {len(expected['us'])} · 한국 {len(kr)} · "
             f"신규 {len(new_us) + len(new_kr)}개 / 단일 메일")
    subject = build_subject(info) + " · ETF 전체종목 " + datetime.now(KST).strftime("%H:%M:%S")
    if prepare_only:
        size, _ = native_email.validate_delivery_size(email_html)
        directory = Path("work")
        directory.mkdir(exist_ok=True)
        (directory / "email-body.html").write_text(email_html, encoding="utf-8")
        (directory / "email-preview.html").write_text(email_flags.inline_flag_sources(email_html), encoding="utf-8")
        (directory / "report-manifest.json").write_text(json.dumps(expected), encoding="utf-8")
        (directory / "market-date-proof.json").write_text(
            json.dumps(market_dates, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        etf_history.write_json(directory / "etf-tracker-snapshot.json",
                               etf_history.make_snapshot(market_dates, comparison_etfs))
        (directory / "email-subject.txt").write_text(subject, encoding="utf-8")
        (directory / "pending-snapshots.json").write_text(json.dumps(snapshots, default=str), encoding="utf-8")
        log.info(f"발송 전 본문 준비 완료: {size:,}바이트 · 아직 발송하지 않음")
        return
    send_email(email_html, subject)

    # 스냅샷 저장 (Actions Cache로 다음 실행에 전달됨)
    save_snapshots(snapshots)
    log.info(f"=== 완료: US{len(us)} KR{len(kr)} / 신규 US{len(new_us)} KR{len(new_kr)} ===")

def send_prepared():
    directory = Path("work")
    html = (directory / "email-body.html").read_text(encoding="utf-8")
    manifest = json.loads((directory / "report-manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or set(manifest) != {"us", "kr", "new", "etf"}:
        raise RuntimeError("Prepared report requires the single complete ETF ranking")
    email_layout.validate_inventory(html, manifest)
    html_bytes, _ = native_email.validate_delivery_size(html)
    proof = json.loads((directory / "preview-passed.json").read_text(encoding="utf-8"))
    verify_prepared_market_dates(html, manifest, directory, proof)
    import hashlib
    if (
        proof.get("sha256") != hashlib.sha256(html.encode("utf-8")).hexdigest()
        or proof.get("all_passed") is not True
        or proof.get("html_bytes") != html_bytes
        or proof.get("counts") != {key: len(values) for key, values in manifest.items()}
        or proof.get("numbering_checked") is not True
        or proof.get("us_link_clicks") != len(manifest["us"])
        or proof.get("us_font_matches_kr") is not True
        or proof.get("high_font_matches_kr") is not True
        or set(proof.get("hosts", [])) != {"standalone", "gmail"}
        or set(proof.get("viewports", [])) != {900, 1024, 1280, 1600, 1920}
    ):
        raise RuntimeError("Email changed or browser validation proof is incomplete")
    # The browser checked this exact body, so nothing may be converted between the check and delivery.
    send_email(html, (directory / "email-subject.txt").read_text(encoding="utf-8"))
    save_snapshots(json.loads((directory / "pending-snapshots.json").read_text(encoding="utf-8")))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--send-prepared", action="store_true")
    args = parser.parse_args()
    if args.send_prepared:
        send_prepared()
    else:
        main(prepare_only=args.prepare_only)
