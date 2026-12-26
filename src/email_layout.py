"""Dense desktop email tables that keep every collected security in one message."""
import math
import re
from datetime import datetime
from decimal import Decimal
from html import escape
import lxml.html
import pytz
if __package__:
    from .email_flags import flag_html
else:
    from email_flags import flag_html

MAX_BODY_BYTES = 85000
ETF_MINIMUM_YEARS = 1
_ETF_PERIOD_COLUMNS = (
    ("ytd", "연초", "return_ytd"),
    ("1y", "1년", "return1y"),
    ("2y", "2년", "return2y"),
    ("3y", "3년", "return3y"),
    ("10y", "10년", "return10y"),
)
_ETF_METRICS = (*_ETF_PERIOD_COLUMNS, ("cumulative", "누적", "cumulative_return"))
_ETF_PERIOD_CAPTION = "1·2·3·10년: 각 기간 누적수익률"
RETURN_HEADINGS = ("No", "국가", "티커", "종목명", "연환산", *(label for _, label, _ in _ETF_METRICS), "누적년수",
                   "시총", "설립일", "수익률기준일", "최초가", "최근가", "업종,투자", "운용방식")
STOCK_HEADINGS = ("No.", "국가", "티커", "종목명", "업종·투자분야", "구분", "시총·AUM(원화)", "최근가격", "ATH가격",
                  "ATH 괴리율", "전일 등락률", "누적일수", "지수")


def _column_css(table, rules):
    # Gmail supports adjacent-sibling selectors, but not nth-child. A rule also matches
    # every later cell, so the next rule states each property that has to change back.
    return "".join(f'.{table} {"+".join(["td"] * column)}{{{declarations}}}\n' for column, declarations in rules)


_NUMBERS = "text-align:right;font-variant-numeric:tabular-nums"
_WORDS = "text-align:left;font-variant-numeric:normal"
# Table c lists securities near their high or newly appearing; table v compares ETF returns.
# Styling whole columns here keeps thousands of rows free of repeated markup.
CSS = """
body{margin:0;background:#f2f5f8}
table{border-collapse:collapse}a{color:#1260ad;text-decoration:none}
.shell{max-width:1360px;margin:0 auto;padding:12px;color:#17263d;background:#f2f5f8;font-family:Arial,'Malgun Gothic','Apple SD Gothic Neo',sans-serif;font-size:13.26px;line-height:1.4}.layout{width:100%;table-layout:fixed}
.hero{background:#11243c;color:#fff;border-radius:9px;padding:12px 16px}
.hero h1{font-size:20.995px;line-height:1.2;margin:0 0 5px}.date{font-size:12.155px;color:#c5d5e4}
.hero .foot{font-size:11.05px;color:#9eb5cc;border-top:1px solid #30465f;padding-top:6px;margin-top:7px}
.summary{margin-top:8px;background:#fff;border:1px solid #dfe7ef;border-radius:8px;padding:8px 10px}
.summary td{width:50%;padding:0 3px;vertical-align:top}.count{font-size:18.785px;font-weight:bold}
.market{font-weight:bold;font-size:12.155px;margin-bottom:2px}.muted{font-size:11.05px;color:#667a90}
.section{margin-top:14px}.section h2{margin:0;font-size:17.68px;line-height:1.25}
.intro,.etf-caption{font-size:11.05px;color:#64778b;margin:4px 0 7px}
.up{color:#c04840}.down{color:#2862a6}.flat{color:#52677d}
.data-table{width:100%;table-layout:fixed;background:#fff;border:1px solid #dce5ee;font-size:10.4975px;line-height:1.25}
.data-table th,.data-table td{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;padding:3px 1px;text-align:left;vertical-align:middle;border-right:1px solid #000}
.data-table th:last-child,.data-table td:last-child{border-right:0}
.data-table th{background:#163b68;color:#fff;font-weight:bold;font-size:11.05px;text-align:center!important}
.data-table td{border-bottom:1px solid #e7edf3}.data-table .z{background:#f6f8fb}
.data-table img{width:20px;height:auto;vertical-align:middle}
.c th{background:#ee990b}
.c b,.c i{display:inline-block;border-radius:3px;padding:1px 3px;font-size:9.945px;font-weight:bold;font-style:normal}
.c b{background:#dff3ee;color:#087569}.c i{background:#eee5fa;color:#753caf}
.v{font-size:11.05px}.v .y{background:#2b4665}.v .g{background:#76551b}
""" + _column_css("c", (
    (1, _NUMBERS),
    (2, "text-align:center;font-variant-numeric:normal"),
    (3, "text-align:left;font-weight:bold"),
    (4, "font-weight:normal"),
    (7, _NUMBERS),
    (10, "color:#c23932"),
    (12, "color:#17263d"),
    (13, _WORDS),
)) + _column_css("v", (
    (1, _NUMBERS),
    (2, "text-align:center;font-variant-numeric:normal"),
    (3, "text-align:left;font-weight:bold"),
    (4, "font-weight:normal"),
    (5, _NUMBERS + ";font-weight:bold;background:#fff2cc;color:#c04840"),
    (6, "font-weight:normal;background:transparent"),
    (7, "background:#eaf1fb;color:#c23932"),
    (8, "background:transparent;color:#245ba6"),
    (9, "color:#087d67"),
    (10, "color:#7944b0"),
    (11, "color:#c04840"),
    (12, "color:#17263d"),
    (14, "text-align:center;font-variant-numeric:normal;font-size:10.4975px"),
    (16, _NUMBERS + ";font-size:11.05px"),
    (18, _WORDS),
    (19, "text-align:center"),
)) + """
.data-table .r{color:#c23932}.v .down{color:#2862a6}.v .flat{color:#52677d}
.new-section{border-top:3px solid #ee990b;padding-top:8px}
.new{background:#e6f3ed;color:#237353;border-radius:3px;padding:0 3px;margin-left:3px;font-size:8.84px;font-weight:bold}
.notice{background:#fff4dc;color:#796438;border-radius:6px;padding:8px 10px;font-size:11.05px;margin:8px 0}
.notes{font-size:9.945px;line-height:1.5;color:#75869a;margin:8px 0}.footer{text-align:center;color:#8a9aab;font-size:9.945px;padding:16px 0 8px}
"""

def h(value):
    return escape(str(value if value is not None else "-"), quote=True)

def safe_url(value):
    value = str(value or "#")
    return value if value.startswith(("https://", "http://")) else "#"

def _finite(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)

def pct(value):
    if not _finite(value):
        return '<span class="flat">-</span>'
    state = "up" if value > 0 else "down" if value < 0 else "flat"
    return f'<span class="{state}">{value:+.1f}%</span>'

def aum(value):
    """Input is already KRW trillions; never apply FX in the renderer."""
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return "-"
    if value < 1:
        return f"{int(Decimal(str(value)) * 10000):,}억원"
    return f"{int(value):,}조원"

def row_size_value(row):
    value = row.get("aum") if row.get("asset_type") == "ETF" else None
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        value = row.get("mcap")
    return value

def row_size(row):
    return aum(row_size_value(row))

def industry_text(row):
    if row.get("asset_type") == "ETF":
        area = row.get("investment_area")
        if area:
            return str(area)
        kind = row.get("etf_kind")
        return f"{kind} (명칭 기준)" if kind else "투자분야 미확인"
    return row.get("industry") or "미확인"


def _index_label(row):
    """Prefer the actual index, then a concise provider/category label."""
    text = " ".join(str(row.get(key) or "") for key in
                    ("etf_index", "investment_area", "name"))
    if re.search(r"NASDAQ[\s-]*100|나스닥\s*100", text, re.I):
        return "나스닥100"
    if re.search(r"S\s*&\s*P\s*500", text, re.I):
        return "S&P500"
    if re.search(r"반도체|semiconductor|philadelphia", text, re.I):
        geographic_text = re.sub(r"Global\s+X", "", text, flags=re.I)
        if re.search(r"글로벌|global|world", geographic_text, re.I):
            return "글로벌반도체"
        overseas = re.search(r"미국|US |U\.S\.|NASDAQ|PHILADELPHIA", text, re.I)
        region = "미국" if row.get("market") == "US" or overseas else "한국"
        return region + "반도체"
    if re.search(r"KOSPI\s*200|코스피\s*200|KODEX\s*200|TIGER\s*200", text, re.I):
        return "코스피200"
    if re.search(r"\bgold\b|금현물|골드(?!만)", text, re.I):
        return "금"
    return str(row.get("etf_index") or row.get("investment_area") or row.get("etf_kind") or "미확인")


def brief_investment_text(row):
    """A short area label; bond, mixed and leveraged funds always say so."""
    if row.get("asset_type") != "ETF":
        return industry_text(row)
    ticker = str(row.get("ticker") or "").upper()
    fixed = {"QQQ": "나스닥100", "TQQQ": "나스닥100·일일3배", "DFAC": "미국주식·액티브"}.get(ticker)
    if fixed:
        return fixed
    label, exposure = row.get("area_text") or _index_label(row), row.get("exposure")
    return f"{label}·{exposure}" if exposure and exposure not in label else label


def price_text(value, *, initial=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return "-"
    if initial and value < 1:
        return f"{value:.2f}"
    return f"{int(value):,}"


def is_subunit_initial_price(value):
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value) and 0 < value < 1)


def price_exact_text(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return "-"
    # Preserve the original precision for independent return verification.
    return format(value, ".12g")


def ath_price_text(value, country):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return "-"
    return f"{value:,.2f}" if country == "US" else f"{int(value):,}"


def ath_price_title(row, country, *, peak=False):
    value = row.get("ath_price" if peak else "price")
    observed = row.get("ath_date") if peak else (row.get("ath_end_date") or row.get("price_end_date") or row.get("last_date"))
    basis = row.get("ath_price_basis") or "ATH 가격 기준 미확인"
    currency = "USD" if country == "US" else "KRW"
    title = f'정확값 {price_exact_text(value)} · 기준일 {observed or "날짜 미확인"} · {currency} · {basis}'
    if peak and row.get("ath_start_date") and row.get("ath_end_date"):
        title += f' · 조회기간 {row["ath_start_date"]} → {row["ath_end_date"]}'
    return title


def table_columns(kind):
    if kind == "returns":
        # Keep each field's width with it when moving the annualized return
        # beside the name and the investment/management fields to the end.
        # Four-digit ranks need 3.3% to stay readable in a 900px window.
        widths = ("3.3%", "3%", "6%", None, "4%", "4%", "4%", "4%", "4%", "4%",
                  "5.1%", "5.1%", "96px", "7%", "6.5%", "5%", "5%", "8%", "6%")
    elif kind == "new":
        # Before this change the auto name width was 54% of the table minus
        # 168px. A fixed 19% is 46–55% of that width across 900–1920px hosts.
        # The three final metric columns share the remaining width; Gmail
        # only needs stable percentage/px col widths, without CSS calc().
        widths = ("3%", "3%", "9%", "19%", "126px", "5%", "84px",
                  "6.5%", "6.5%", None, None, None)
    else:
        widths = ("3%", "3%", "9%", None, "126px", "5%", "84px",
                  "6.5%", "6.5%", "6%", "6%", "5%", "8%")
    return '<colgroup>' + ''.join(f'<col style="width:{width}">' if width else '<col>' for width in widths) + '</colgroup>'


def inception_text(row):
    if row.get("inception_verified") is False:
        return "미확인"
    value = row.get("inception") or row.get("first_date")
    if not value:
        return "-"
    text = str(value)
    if re.fullmatch(r"\d{8}", text):
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return text[:10] if re.match(r"\d{4}-\d{2}-\d{2}", text) else text

def elapsed_years_text(value):
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return "-"
    return f"{value:.2f}년"


def market_date_text(value):
    text = value.isoformat() if hasattr(value, "isoformat") else str(value or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return "미확인"
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return "미확인"
    return text


def market_date_caption(info):
    labels = []
    for country, label in (("KR", "한국"), ("US", "미국")):
        value = market_date_text(info.get(country.lower() + "_last"))
        labels.append(f'<span aria-label="{country} market date" title="{h(value)}">'
                      f'{label} 시장 기준일 {h(value)}</span>')
    return '<p class="etf-caption" id="etf-market-dates">' + " · ".join(labels) + '</p>'


def management_style_text(row):
    value = row.get("management_style")
    return value if value in ("Active", "Passive") else "미확인"


def management_style_title(row):
    """Source, evidence, official status and URL; the notes explain an unknown style."""
    if management_style_text(row) == "미확인":
        return None
    status = "공식자료 확인" if row.get("management_style_verified") is True else "공식자료 미확인"
    return " · ".join(str(value) for value in (row.get("management_style_source"), row.get("management_style_evidence"),
                                               status, row.get("management_style_url")) if value)


def validate_management_style_evidence(row):
    """Unknown stays explicit; named styles must retain their stated evidence."""
    style = row.get("management_style")
    source = row.get("management_style_source")
    url = row.get("management_style_url")
    verified = row.get("management_style_verified")
    evidence = row.get("management_style_evidence")
    if (style not in ("Active", "Passive", "미확인") or not isinstance(source, str)
            or not source.strip() or type(verified) is not bool
            or (url is not None and (not isinstance(url, str) or not url.startswith("https://")))):
        raise RuntimeError("ETF management style or source metadata is invalid")
    if style == "미확인":
        if verified or url is not None or evidence is not None:
            raise RuntimeError("Unknown ETF management style must not claim verified evidence")
    elif (not isinstance(evidence, str) or not evidence.strip() or not url):
        raise RuntimeError("Known ETF management style requires source URL and classification evidence")


def _attributes(**values):
    # Attributes start on a new line, which is invisible and keeps every SMTP line short.
    result = ""
    for name, value in values.items():
        if value:
            text = h(value)
            quoted = text if re.fullmatch(r"[A-Za-z0-9_:/.,?&;%#+~-]+", text) else f'"{text}"'
            result += f"\n{name}={quoted}"
    return result


def _table(table_id, headings, rows):
    """A fixed-width table of (html, title, class) cells.

    HTML5 allows cell and row end tags to be omitted; leaving them out saves about a
    third of a megabyte in a report that lists every ETF.
    """
    kind = {"returns": "v"}.get(table_id, "c")
    marks = {"1년": "y", "연환산": "g"} if kind == "v" else {}
    hints = {"최근가격": "미국 USD · 한국 KRW", "ATH가격": "미국 USD · 한국 KRW"}
    head = "".join(f'<th{_attributes(title=" · ".join(filter(None, (label, hints.get(label)))), **{"class": marks.get(label)})}>{h(label)}'
                   for label in headings)
    body = "".join("<tr" + ("\nclass=z>" if number % 2 else ">")
                   + "".join(f'<td{_attributes(title=title, **{"class": name})}>{text}' for text, title, name in cells)
                   for number, cells in enumerate(rows))
    columns = "returns" if kind == "v" else "new" if table_id.startswith("new-") else "stocks"
    return (f'\n<table class="data-table {kind}" id={table_id}>{table_columns(columns)}\n'
            f'<thead><tr>{head}</tr></thead>\n<tbody>{body}</tbody></table>\n')


_FLAGS = {"US": "<img src=cid:u alt=성조기>", "KR": "<img src=cid:k alt=태극기>"}


def _row_country(row):
    return "US" if row.get("market") == "US" else "KR"


def _name_cells(row, country, number):
    ticker, name = str(row.get("ticker")), str(row.get("name") or "-")
    # Six characters always fit; a longer identifier may be shortened in a narrow window.
    return [(str(number), None, None), (_FLAGS[country], None, None),
            (f'<a{_attributes(href=safe_url(row.get("url")))}>{h(ticker)}</a>', ticker if len(ticker) > 6 else None, None),
            (h(name), name, None)]


def _area_cell(row, detail=None):
    """The brief label; its full wording is on hover whenever the column may shorten it."""
    label = brief_investment_text(row)
    title = " · ".join(dict.fromkeys(str(value) for value in (label, detail) if value))
    return (h(label), title if title != label or len(label) > 5 else None, None)


def _size_cell(row):
    value = row_size_value(row)
    text = aum(value)
    return (text, None, "r" if text != "-" and value < 1 else None)


def comparison_group(row):
    """0: ranked by annualized return, 1: under the minimum history, 2: no usable price."""
    if (row.get("date_status") == "unavailable" or not _finite(row.get("lifetime_cagr"))
            or not _finite(row.get("lifetime_years"))):
        return 2
    return 0 if row["lifetime_years"] >= ETF_MINIMUM_YEARS else 1


def _metric_cell(value, detail=None, *, signed=True):
    """One-decimal return; the column supplies the usual color, a class marks the exception."""
    # Adding zero turns a rounded -0.0 into 0.0, so the color always follows the displayed number.
    shown = round(value, 1) + 0.0 if _finite(value) else 0.0
    text = f"{shown:.1f}" if _finite(value) else "-"
    title = " · ".join(part for part in (text if len(text) > 5 else None, detail) if part)
    return (text, title or None, None if shown > 0 or not signed else "down" if shown < 0 else "flat")


_PRICE_BASIS_LABELS = {"Yahoo 제공 수정주가(auto_adjust)": "Yahoo 수정주가",
                       "네이버 차트 종가·배당조정 미확인": "네이버 종가(배당조정 미확인)"}


def price_title(row, *, initial=False):
    """Exact price, currency, observation date and adjustment basis."""
    value = row.get("initial_adjusted_price" if initial else "latest_adjusted_price")
    if price_exact_text(value) == "-":
        return None
    observed = row.get("price_start_date") if initial else row.get("price_end_date")
    currency = row.get("price_currency") or ("USD" if _row_country(row) == "US" else "KRW")
    basis = row.get("price_basis") or "가격 기준 미확인"
    return f'{price_exact_text(value)} {currency} · {observed or "날짜 미확인"} · {_PRICE_BASIS_LABELS.get(basis, basis)}'


def audited_cells(row):
    """The comparison cells that follow only from audited prices, dates and style evidence."""
    group = comparison_group(row)
    cells = {4: _metric_cell(row.get("lifetime_cagr") if group == 0 else None)}
    evidence = row.get("period_returns") or {}
    for column, (period, _, key) in enumerate(_ETF_METRICS, 5):
        detail = evidence.get(period)
        cells[column] = _metric_cell(row.get(key) if group < 2 else None,
                                     f'{detail["start_date"]} · {price_exact_text(detail["start_price"])}' if detail else None,
                                     signed=period in ("ytd", "cumulative"))
    cells[11] = (elapsed_years_text(row.get("lifetime_years")), None, None)
    # General provider dates are described once in the notes; a checked issuer date keeps its source.
    source = str(row.get("inception_source") or "")
    general = source.startswith(("Yahoo ", "네이버 ", "최초 제공 가격일"))
    cells[13] = (h(inception_text(row)), None if general or not source else source, None)
    end = market_date_text(row.get("price_end_date"))
    late = row.get("date_status") == "latest_available"
    cells[14] = ((end[2:], end + (" · 이전 가능 시세일" if late else ""), None) if end != "미확인" else ("미확인", None, None))
    initial = row.get("initial_adjusted_price")
    cells[15] = (price_text(initial, initial=True), price_title(row, initial=True), "r" if is_subunit_initial_price(initial) else None)
    cells[16] = (price_text(row.get("latest_adjusted_price")), price_title(row), None)
    cells[18] = (management_style_text(row), management_style_title(row), None)
    return cells


def _return_cells(row, number):
    row = dict(row, asset_type="ETF")
    cells = dict(enumerate(_name_cells(row, _row_country(row), number)))
    cells.update(audited_cells(row))
    cells[12] = _size_cell(row)
    cells[17] = _area_cell(row, row.get("etf_index") or industry_text(row))
    return [cells[column] for column in range(len(RETURN_HEADINGS))]


def comparison_caption(rows):
    """Say which numbers are ranked, too young to annualize, or without a price."""
    groups, first, parts = [comparison_group(row) for row in rows], 1, []
    for group, label in enumerate((f"상장 {ETF_MINIMUM_YEARS}년 이상, 연환산 높은순",
                                   f"상장 {ETF_MINIMUM_YEARS}년 미만, 누적 높은순(연환산은 -)", "시세 미확보")):
        count = groups.count(group)
        if count:
            last = first + count - 1
            parts.append(f"No {first:,}{f'~{last:,}' if last > first else ''}: {label} {count:,}개")
            first = last + 1
    return " · ".join(parts)


def etf_section_html(etf_info, info=None):
    rows, listing = etf_info.get("rows", []), etf_info.get("us_listing") or {}
    countries = [_row_country(row) for row in rows]
    coverage = (f'한국·미국 상장 ETF 전체 {len(rows):,}개 · 한국 {countries.count("KR"):,}개 / 미국 {countries.count("US"):,}개'
                f' · 채권 ETF {sum(bool(row.get("bond_etf")) for row in rows):,}개 포함')
    if listing and not listing.get("source"):
        coverage += " · 오늘은 미국 전체 목록을 받지 못해 주요 미국 ETF만 표시합니다"
    head = ('<div class="section" id="etf"><h2>ETF 연평균수익률 비교 &lt;높은순&gt;</h2>'
            f'<p class="intro">{coverage}</p>\n'
            + (f'<p class="etf-caption">{comparison_caption(rows)}</p>\n' if rows else "") +
            f'<p class="etf-caption">연초: 전년 마지막 시세 대비 · {_ETF_PERIOD_CAPTION} · 누적: 정확한 최초·최근주가의 수익률 · 연환산: 같은 가격 기간을 복리 환산 · 수익률 단위: %</p>\n')
    if info is not None:
        head += market_date_caption(info)
    if not rows:
        return head + '<p class="muted">해당 ETF 없음</p></div>'
    table = _table("returns", RETURN_HEADINGS, (_return_cells(row, number) for number, row in enumerate(rows, 1)))
    notes = "<br>\n".join((
        "ETF 비교는 ATH 괴리율과 무관하게 한국·미국에 상장된 ETF 전체를 표시합니다. 미국은 거래소 공식 상장목록, 한국은 네이버 ETF 전체 목록 기준이며 채권 ETF도 포함합니다. 신규 등장·ATH 표의 대상 기준은 별도입니다.",
        f"순서는 누적연수 {ETF_MINIMUM_YEARS}년 이상 ETF의 연환산 내림차순, {ETF_MINIMUM_YEARS}년 미만 ETF의 누적수익률 내림차순, 시세를 확보하지 못한 ETF입니다. 짧은 기간을 1년으로 환산하면 값이 크게 과장되므로 {ETF_MINIMUM_YEARS}년 미만은 연환산을 -로 표시합니다.",
        "연초는 실제 수익률 기준일의 전년도 마지막 확보 시세부터, 1·2·3·10년은 실제 수익률 기준일에서 해당 연수 전 같은 날짜(휴장일이면 그 이전 최근 시세)부터의 누적수익률이며 연환산하지 않습니다. 마우스를 올리면 기간 시작일과 시작 가격을 볼 수 있고, 종료일과 종료 가격은 수익률기준일·최근가와 같습니다. 기간 이력이 부족하면 -로 표시합니다.",
        "누적수익률 = (최근주가 ÷ 최초주가 - 1) × 100, 연환산 = [(1 + 누적수익률/100)^(1/누적연수) - 1] × 100입니다. 연환산은 누적수익률을 연수로 나눈 값이 아니라 복리 연환산(CAGR)이며, 원금과 수익이 매년 함께 재투자된다고 가정합니다.",
        "누적연수는 최초·최근 가격의 실제 날짜 차이 ÷ 365.25입니다. 판정과 계산에는 반올림 전 값과 정확한 원값을 사용합니다.",
        "최초가·최근가에 마우스를 올리면 정확한 원값·통화·실제 가격일·가격 기준을 볼 수 있습니다. 최초가가 1 미만이면 소수점 둘째 자리까지 빨간색으로, 그 외에는 소수점 이하를 버리고 표시합니다.",
        "가격은 Yahoo 제공 수정주가(auto_adjust) 기준이고, 쓸 수 있는 수정주가 이력이 없는 ETF는 네이버 차트 종가이며 배당조정 미확인으로 구분합니다. 미국 ETF의 급격한 시세 변화는 네이버 시세와 대조해 상장 전 시세와 오류 시세를 제외하고, 두 자료로도 확인할 수 없는 이력은 시세 미확보로 표시합니다.",
        "국가 시장 기준일의 시세가 없으면 이전 가능 시세일로 계산하며, ETF별 실제 날짜는 수익률기준일에 표시합니다. 제공업체의 가격 이력이 설립일보다 늦게 시작하면 확보한 첫 시세부터 계산하므로 실제 상장 이후 수익률과 다를 수 있으며, 그 날짜는 최초가에 마우스를 올리면 볼 수 있습니다.",
        "설립일은 제공업체의 상장일을 가격 이력과 대조한 값이며, 맞지 않거나 출처가 없으면 미확인으로 표시합니다. 시총은 AUM 우선, 없으면 시가총액을 원화로 표시합니다.",
        "운용방식은 운용사나 제공업체가 밝힌 근거가 있을 때만 Active·Passive로 표시하고, 마우스를 올리면 출처·근거·공식자료 확인 여부를 볼 수 있습니다. 근거가 없으면 미확인이며, 레버리지 사용만으로 Active로 분류하지 않습니다.",
        "DFAC: ETF 최초상장 2021-06-14, 전신 펀드 2007-10-04, 재편 후 존속 펀드 2005-09-15, 지분종류 재편 기준일 2026-10-02. ETF 최초상장 이후 가격으로 계산하며 재편일을 최초상장일로 사용하지 않습니다.",
        "GBTC: 신탁 설립 2013-09-25, 공개 호가 시작 2015-05-04, ETF 전환·상장 2024-01-11. ETF 비교 수익률은 2024-01-11 이후 시세로 계산하며 전환 이전 OTC 시세는 제외합니다.",
    ))
    return f'{head}{table}<p class="notes">{notes}</p></div>'


def _signal_text(value):
    return re.sub(r"<[^>]+>", "", pct(value))


def _stock_cells(row, country, number, *, new=False, compact=False):
    asset = row.get("asset_type", "주식")
    cells = _name_cells(row, country, number)
    if new and not compact:
        link, title, _ = cells[2]
        cells[2] = (link + '<span class="new">신규</span>', title, None)
    mark = "i" if asset == "ETF" else "b"
    cells += [_area_cell(row, row.get("investment_area_source") or "업종 데이터"),
              (f"<{mark}>{h(asset)}</{mark}>", None, None),
              _size_cell(row),
              (ath_price_text(row.get("price"), country), ath_price_title(row, country), None),
              (ath_price_text(row.get("ath_price"), country), ath_price_title(row, country, peak=True), None),
              (_signal_text(row.get("gap")), None, None),
              (_signal_text(row.get("change")), None, None),
              (f'{h(row.get("streak", 1))}일째', None, None)]
    if not compact:
        badges = " · ".join(str(x) for x in row.get("index", []) if x not in ("US", "KR")) or "-"
        cells.append((h(badges), badges, None))
    return cells


def asset_breakdown(rows):
    """Use the same asset classification as the security rows."""
    etfs = sum(row.get("asset_type") == "ETF" for row in rows)
    return f"( {len(rows) - etfs}종목 주식, {etfs}종목 ETF )"


def security_count(rows):
    return f"{len(rows)}종목{asset_breakdown(rows)}"


def new_summary(new_us, new_kr):
    """All new securities are a dedicated visible list, never count-only badges."""
    head = ('<div class="section new-section" id="new-stocks">'
            f'<h2>오늘의 신규 등장 · 한국 {security_count(new_kr)} · 미국 {security_count(new_us)}</h2>'
            '<p class="intro">직전 거래일에 없던 종목 · 누적일수는 과거 재등장을 포함합니다. '
            '최근가격·ATH가격은 미국 USD, 한국 KRW이며 ATH가격은 해당 가격 기준의 최고 종가입니다.</p>')
    if not new_us and not new_kr:
        return head + '<p class="muted">오늘의 신규 등장 종목이 없습니다.</p></div>'
    tables = []
    for country, label, items in (("KR", "한국", new_kr), ("US", "미국", new_us)):
        rows = (_stock_cells(row, country, number, compact=True) for number, row in enumerate(items, 1))
        tables.append(f'<p class="intro">{label} 신규 등장 · {security_count(items)}</p>'
                      + _table("new-" + country.lower(), STOCK_HEADINGS[:-1], rows))
    return head + "".join(tables) + '</div>'

def stocks_table(stocks, title, currency, holiday, date_s, hmsg="", new_tickers=None):
    country = "US" if currency == "USD" else "KR"
    new_tickers = set(new_tickers or [])
    head = (f'<div class="section stock-section"><h2>{flag_html(country)}{h(title)}</h2>\n'
            f'<p class="intro">{security_count(stocks)} · 기준일 {h(date_s)} · ATH 괴리율 -10%에 가까운 순<br>'
            f'최근가격·ATH가격은 {currency}이며 ATH가격은 해당 가격 기준의 최고 종가입니다.</p>')
    banner = f'<div class="notice">{h(hmsg)}</div>' if holiday and hmsg else ""
    if not stocks:
        return head + banner + '<p class="muted">해당 종목 없음</p></div>'
    rows = (_stock_cells(row, country, number, new=row.get("ticker") in new_tickers)
            for number, row in enumerate(stocks, 1))
    return head + banner + _table(country.lower(), STOCK_HEADINGS, rows) + '</div>'

def _summary(us, kr, info, indices):
    def value(key):
        v = indices.get(key)
        return f"{v:,.1f}" if v else "-"
    return ('<div class="summary"><table role="presentation" class="layout"><tr><td>'
            f'<div class="market">{flag_html("KR")}한국 <span class="count">{len(kr)}<span style="font-size:13.26px">종목</span></span><span style="font-size:13.26px">{asset_breakdown(kr)}</span></div>'
            f'<div class="muted">KOSPI {value("kospi")} {pct(indices.get("kospi_chg"))}<br>{h(info.get("kr_last_str"))}</div>'
            '</td>\n<td>'
            f'<div class="market">{flag_html("US")}미국 <span class="count">{len(us)}<span style="font-size:13.26px">종목</span></span><span style="font-size:13.26px">{asset_breakdown(us)}</span></div>'
            f'<div class="muted">S&amp;P 500 {value("sp500")} {pct(indices.get("sp500_chg"))}<br>{h(info.get("us_last_str"))}</div>'
            '</td></tr></table></div>')

def render_email(us, kr, info, usd_krw, new_us=None, new_kr=None, diag=None,
                 indices=None, etf_info=None):
    """Render every candidate; the result is the exact body that is checked and sent."""
    new_us, new_kr = new_us or [], new_kr or []
    indices, etf_info = indices or {}, etf_info or {}
    date_label = datetime.now(pytz.timezone("Asia/Seoul")).strftime("%Y.%m.%d")
    sections = (
        '<!DOCTYPE html><html lang="ko"><head><meta charset="UTF-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<style>{CSS}</style></head><body>'
        '<div class="shell"><div class="hero">'
        f'<h1>오늘의 ATH &amp; ETF</h1><div class="date">{date_label} · 일일 시장 리포트</div>'
        f'<div class="foot">ATH 후보 · ETF 연환산 순위 · 원/달러 {usd_krw:,.0f}원</div></div>',
        _summary(us, kr, info, indices),
        etf_section_html(etf_info, info=info),
        new_summary(new_us, new_kr),
        '<p class="notes">업종·투자분야: 주식은 기업 업종, ETF는 제공업체 분류를 표시합니다. 분류가 없으면 명칭 기준으로 표시합니다.</p>',
        stocks_table(kr, "한국 ATH 후보", "KRW", info.get("kr_holiday", False),
                     info.get("kr_last_str", "-"), info.get("kr_holiday_msg", ""),
                     [s.get("ticker") for s in new_kr]),
        stocks_table(us, "미국 ATH 후보", "USD", info.get("us_holiday", False),
                     info.get("us_last_str", "-"), info.get("us_holiday_msg", ""),
                     [s.get("ticker") for s in new_us]),
        '<div class="footer">일일 ATH 리포트 · 가격 이력 기준 · 투자 권유 아님</div></div></body></html>',
    )
    result = "\n".join(sections)
    # 8BITMIME preserves UTF-8 without Base64 expansion, within SMTP's 998-octet lines.
    if max(len(line.encode("utf-8")) for line in result.splitlines()) > 998:
        raise RuntimeError("HTML exceeds the SMTP line limit; break the markup without removing candidates")
    return result


def parse_report(source):
    """libxml2 reads thousands of rows in about a second. The browser check separately
    confirms the same inventory and values with a real HTML5 parser."""
    return lxml.html.document_fromstring(source, parser=lxml.html.HTMLParser(huge_tree=True))


def _table_rows(doc, table_id):
    return [row.findall("td") for table in doc.xpath(f"//table[@id='{table_id}']") for row in table.iterfind("tbody/tr")]


def _row_ticker(cells):
    anchor = cells[2].find("a") if len(cells) > 2 else None
    if anchor is None or not (anchor.text or "").strip():
        raise RuntimeError("A report row is malformed or missing its ticker link")
    return anchor.text.strip()


def _flag_country(cell):
    flag = cell.find("img")
    return {"성조기": "US", "태극기": "KR"}.get(flag.get("alt")) if flag is not None else None


def inventory(source):
    """Read real table contents rather than debug attributes."""
    doc = parse_report(source) if isinstance(source, str) else source
    if doc.xpath("//*[@id='etf-low' or @id='returns-low']"):
        raise RuntimeError("Email contains an obsolete lower-return ETF section")
    result = {key: [_row_ticker(cells) for cells in _table_rows(doc, table_id)]
              for key, table_id in (("us", "us"), ("kr", "kr"), ("etf", "returns"))}
    # Read country tables in document order so the manifest still protects
    # the complete Korean-then-US list after their numbering is separated.
    result["new"] = [f"{_flag_country(cells[1])}:{_row_ticker(cells)}"
                     for table in doc.xpath("//table[@id='new-kr' or @id='new-us']")
                     for cells in _table_rows(doc, table.get("id"))]
    return result


def validate_inventory(source, expected):
    actual = inventory(source)
    if actual != expected:
        raise RuntimeError("Email tables do not exactly match collected candidates")
    return actual



def validate_period_return_evidence(record):
    """Independently check cumulative period math against exact price evidence."""
    fields = {period: field for period, _, field in _ETF_PERIOD_COLUMNS}
    evidence = record.get("period_returns")
    label = f'{record.get("country")}:{record.get("ticker")}'
    if not isinstance(evidence, dict) or set(evidence) != set(fields):
        raise RuntimeError(f"ETF {label} is missing its complete period-return evidence")
    if record.get("date_status") == "unavailable":
        if any(item is not None for item in evidence.values()):
            raise RuntimeError(f"Unavailable ETF {label} contains period-return evidence")
        return
    end = record.get("price_end_date")
    first = record.get("price_start_date")
    if (market_date_text(end) != end or market_date_text(first) != first or first > end):
        raise RuntimeError(f"ETF {label} has invalid period price dates")
    end_date = datetime.strptime(end, "%Y-%m-%d").date()
    for period, field in fields.items():
        if period == "ytd":
            target = end_date.replace(year=end_date.year - 1, month=12, day=31)
        else:
            try:
                target = end_date.replace(year=end_date.year - int(period[:-1]))
            except ValueError:
                target = end_date.replace(year=end_date.year - int(period[:-1]), day=28)
        target = target.isoformat()
        detail, displayed = evidence[period], record.get(field)
        if detail is None:
            if displayed is not None or first <= target:
                raise RuntimeError(f"ETF {label} {period} is missing a calculable cumulative return")
            continue
        if not isinstance(detail, dict):
            raise RuntimeError(f"ETF {label} {period} has malformed period-return evidence")
        start = detail.get("start_date")
        if (detail.get("target_date") != target or market_date_text(start) != start
                or not first <= start <= target < end or detail.get("end_date") != end):
            raise RuntimeError(f"ETF {label} {period} has inconsistent period dates")
        start_price, end_price, result = (detail.get(key) for key in ("start_price", "end_price", "return_pct"))
        if (any(isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) for value in (start_price, end_price, result, displayed))
                or start_price <= 0 or end_price <= 0
                or end_price != record.get("latest_adjusted_price")
                or (start == first and start_price != record.get("initial_adjusted_price"))):
            raise RuntimeError(f"ETF {label} {period} has inconsistent period prices")
        expected = (end_price / start_price - 1) * 100
        if not math.isclose(result, expected, rel_tol=1e-12, abs_tol=1e-9) or displayed != round(expected, 1):
            raise RuntimeError(f"ETF {label} {period} is not the cumulative return from its prices")


def _matches(cell, expected):
    text, title, name = expected
    return cell.text_content() == text and cell.get("title") == title and cell.get("class") == name


def validate_etf_date_proof(source, manifest, proof):
    """Bind the full ETF inventory and rendered prices to their audited market dates."""
    doc = parse_report(source)
    validate_inventory(doc, manifest)
    if not isinstance(proof, dict) or type(proof.get("version")) is not int or proof["version"] != 3:
        raise RuntimeError("ETF market-date proof has an unsupported version")
    market_dates = proof.get("market_dates", {})
    if (not isinstance(market_dates, dict) or set(market_dates) != {"US", "KR"}
            or any(not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)
                   or market_date_text(value) != value for value in market_dates.values())):
        raise RuntimeError("ETF market-date proof is missing valid country dates")
    records = proof.get("etfs")
    if not isinstance(records, list):
        raise RuntimeError("ETF market-date proof has no complete ETF audit list")
    comparison_ids = proof.get("comparison_universe")
    if (not isinstance(comparison_ids, list) or any(not isinstance(value, str) for value in comparison_ids)
            or comparison_ids != sorted(set(comparison_ids))
            or any(not re.fullmatch(r"(?:US|KR):[^:\s]+", value) for value in comparison_ids)):
        raise RuntimeError("ETF comparison universe is missing, duplicated or malformed")
    comparison_members = {tuple(value.split(":", 1)) for value in comparison_ids}
    audits = {}
    counts = {"US": 0, "KR": 0}
    status_counts = {"market_close": 0, "latest_available": 0, "unavailable": 0}
    calculation_fields = ("return_ytd", "return1y", "return2y", "return3y", "return10y", "cumulative_return",
                          "cumulative_growth", "lifetime_cagr", "lifetime_years", "first_date", "last_date",
                          "price_start_date", "price_end_date", "return_as_of", "initial_adjusted_price",
                          "latest_adjusted_price", "price", "change", "gap")
    for record in records:
        if not isinstance(record, dict):
            raise RuntimeError("ETF market-date proof contains a malformed audit row")
        country, ticker = record.get("country"), str(record.get("ticker") or "")
        key = (country, ticker)
        if country not in counts or not ticker or key in audits or record.get("asset_type") != "ETF":
            raise RuntimeError("ETF market-date proof has invalid or duplicate securities")
        if (type(record.get("in_ath_report")) is not bool
                or type(record.get("in_comparison_universe")) is not bool
                or not (record["in_ath_report"] or record["in_comparison_universe"])):
            raise RuntimeError("ETF audit is missing explicit ATH and comparison membership")
        anchor, end, status = market_dates[country], record.get("price_end_date"), record.get("date_status")
        if record.get("requested_market_date") != anchor or status not in status_counts:
            raise RuntimeError(f"ETF {country}:{ticker} is missing its requested market date or explicit date status")
        if status == "unavailable":
            if any(record.get(key) is not None for key in calculation_fields):
                raise RuntimeError(f"Unavailable ETF {country}:{ticker} contains a claimed price or return")
        elif (not isinstance(end, str) or market_date_text(end) != end or end > anchor
              or record.get("return_as_of") != end
              or status != ("market_close" if end == anchor else "latest_available")):
            raise RuntimeError(f"ETF {country}:{ticker} actual price date or fallback status is inconsistent")
        validate_period_return_evidence(record)
        validate_management_style_evidence(record)
        audits[key] = record
        counts[country] += 1
        status_counts[status] += 1
    if proof.get("counts") != counts:
        raise RuntimeError("ETF market-date proof country counts do not match its full audit list")
    if proof.get("status_counts") != status_counts:
        raise RuntimeError("ETF market-date proof statuses do not match its full audit list")

    def validate_ath_prices(cells, record, country):
        for column, key, peak in ((7, "price", False), (8, "ath_price", True)):
            expected = (ath_price_text(record.get(key), country), ath_price_title(record, country, peak=peak), None)
            if not _matches(cells[column], expected):
                raise RuntimeError(f"Displayed ETF {country}:{record['ticker']} ATH price differs from its audit")
        if cells[9].text_content() != _signal_text(record.get("gap")):
            raise RuntimeError(f"Displayed ETF {country}:{record['ticker']} ATH gap differs from its audit")
        price, peak = record.get("price"), record.get("ath_price")
        if ath_price_text(price, country) != "-" and ath_price_text(peak, country) != "-":
            gap = record.get("gap")
            if (isinstance(gap, bool) or not isinstance(gap, (int, float)) or not math.isfinite(gap)
                    or not math.isclose(gap, round((price / peak - 1) * 100, 2), rel_tol=0, abs_tol=1e-9)):
                raise RuntimeError(f"Displayed ETF {country}:{record['ticker']} ATH gap differs from its exact prices")

    def headings(table_id):
        return [cell.text_content() for cell in doc.xpath(f"//table[@id='{table_id}']/thead/tr/th")]

    observed = {}
    for prefix, wanted in (("", list(STOCK_HEADINGS)), ("new-", list(STOCK_HEADINGS[:-1]))):
        for country in ("US", "KR"):
            table_id = prefix + country.lower()
            rows = _table_rows(doc, table_id)
            if rows and headings(table_id) != wanted:
                raise RuntimeError("An ATH or new-security table is missing its recent and peak price columns")
            for cells in rows:
                if len(cells) != len(wanted):
                    raise RuntimeError("An ATH or new-security table contains a malformed row")
                if cells[5].text_content() == "ETF":
                    observed.setdefault(prefix, []).append(((country, _row_ticker(cells)), cells))
    ath_members = {key for key, _ in observed.get("", [])}
    if ath_members != {key for key, record in audits.items() if record["in_ath_report"]}:
        raise RuntimeError("ETF market-date proof does not cover every ETF in the country tables")
    if (comparison_members != {key for key, record in audits.items() if record["in_comparison_universe"]}
            or set(audits) != ath_members | comparison_members):
        raise RuntimeError("ETF market-date proof does not cover every ETF in the ATH/comparison union")
    for rows in observed.values():
        for key, cells in rows:
            if key not in ath_members:
                raise RuntimeError("A newly appearing ETF is missing from the market-date audit")
            validate_ath_prices(cells, audits[key], key[0])

    # Three groups, each complete and in order: ranked, under the minimum history, without a price.
    ranked, short, unavailable = [], [], []
    for key in comparison_members:
        record = audits[key]
        if record["date_status"] == "unavailable":
            unavailable.append(key)
            continue
        try:
            first = datetime.strptime(record["price_start_date"], "%Y-%m-%d").date()
            last = datetime.strptime(record["price_end_date"], "%Y-%m-%d").date()
            years = (last - first).days / 365.25
            if (not _finite(record["lifetime_cagr"]) or not _finite(record["cumulative_growth"])
                    or not _finite(record["lifetime_years"])
                    or not math.isclose(record["lifetime_years"], years, rel_tol=0, abs_tol=1e-12)):
                raise ValueError("elapsed years differ from actual price dates")
        except (KeyError, TypeError, ValueError) as error:
            raise RuntimeError(f"ETF {key[0]}:{key[1]} has invalid ranking price dates or elapsed years") from error
        (ranked if years >= ETF_MINIMUM_YEARS else short).append(key)
    sections = doc.xpath("//*[@id='etf']")
    title = sections[0].find("h2") if len(sections) == 1 else None
    if title is None or title.text_content() != "ETF 연평균수익률 비교 <높은순>":
        raise RuntimeError("The ETF comparison section is missing its ranking title")
    section = sections[0]
    if not any(_ETF_PERIOD_CAPTION in node.text_content() for node in section.iterfind("p")):
        raise RuntimeError("The ETF comparison is missing its current return periods")
    tables = doc.xpath("//table[@id='returns']")
    if len(tables) != bool(comparison_members) or (tables and tables[0].getparent() is not section):
        raise RuntimeError("The ETF return table is missing, duplicated or outside its ranking section")
    if tables and headings("returns") != list(RETURN_HEADINGS):
        raise RuntimeError("The ETF comparison columns do not match the current return periods and layout")
    captions = {node.get("aria-label"): node for node in section.xpath("p[@id='etf-market-dates']/span")}
    for country, label in (("KR", "한국"), ("US", "미국")):
        node, value = captions.get(country + " market date"), market_dates[country]
        if (node is None or node.get("title") != value
                or node.text_content() != f"{label} 시장 기준일 {value}"):
            raise RuntimeError(f"ETF {country} report caption differs from its audited market date")
    displayed = []
    for rank, cells in enumerate(_table_rows(doc, "returns"), 1):
        if len(cells) != len(RETURN_HEADINGS) or cells[0].text_content() != str(rank):
            raise RuntimeError("The ETF return table contains a malformed or misnumbered row")
        key = (_flag_country(cells[1]), _row_ticker(cells))
        if key not in comparison_members:
            raise RuntimeError(f"Displayed ETF {key[0]}:{key[1]} is outside the audited comparison universe")
        for column, expected in audited_cells(audits[key]).items():
            if not _matches(cells[column], expected):
                raise RuntimeError(f"Displayed ETF {key[0]}:{key[1]} {RETURN_HEADINGS[column]} differs from its audited evidence")
        displayed.append(key)
    if len(displayed) != len(set(displayed)):
        raise RuntimeError("The ETF comparison contains duplicate securities")
    start = 0
    for expected, value in ((ranked, "lifetime_cagr"), (short, "cumulative_growth"), (unavailable, None)):
        shown = displayed[start:start + len(expected)]
        start += len(expected)
        if set(shown) != set(expected):
            raise RuntimeError(f"ETF comparison must rank every ETF with at least {ETF_MINIMUM_YEARS} years first, "
                               "then list every younger ETF and every ETF without a price")
        # Compare raw values so equal ties may appear in either identity order.
        order = [audits[key][value] for key in shown] if value else []
        if order != sorted(order, reverse=True):
            raise RuntimeError(f"ETF comparison is not in descending {value} order")
    if len(displayed) != start:
        raise RuntimeError("The ETF comparison contains extra securities")
    return dict(market_dates)


MAX_EMAIL_BYTES = MAX_BODY_BYTES

def validate_size(source):
    size = len(source.encode("utf-8"))
    if size > MAX_EMAIL_BYTES:
        raise RuntimeError(f"Email HTML {size:,} bytes exceeds {MAX_EMAIL_BYTES:,}; compact markup before sending, never remove candidates")
    return size
