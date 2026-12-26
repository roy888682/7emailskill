#!/usr/bin/env python3
"""Verify all email rows in both standalone and Gmail-style desktop hosts."""
import argparse
import hashlib
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.email_layout import ETF_MINIMUM_YEARS

def make_stock(ticker, market="US", number=0, asset_type="주식"):
    korean = market != "US"
    name = ("한국차세대반도체인공지능산업솔루션장기성장기업 " + ticker if korean else
            "International Artificial Intelligence Semiconductor Infrastructure Holdings " + ticker)
    price = 178950 if korean else 238.71
    gap = round(-9.9 + (number % 100) * .099, 2)
    return {"ticker": ticker, "name": name, "market": "KOSPI" if korean else "US",
            "asset_type": asset_type, "price": price,
            "ath_price": price / (1 + gap / 100),
            "ath_date": "2026-09-23",
            "ath_start_date": "2010-01-04", "ath_end_date": "2026-10-07",
            "ath_price_basis": "합성 검증용 동일 가격 기준",
            "change": round((number % 13 - 6) * .43, 2),
            "gap": gap,
            "mcap": round(1.2 + (number % 80) * .6, 1),
            "industry": "반도체 장비·소재 및 인공지능 인프라",
            "index": ["KOSPI"] if korean else ["S&P500", "NASDAQ"],
            "streak": 1 + number % 67,
            "url": ("https://m.stock.naver.com/domestic/stock/" + ticker + "/total" if korean else
                    "https://m.stock.naver.com/worldstock/stock/" + ticker + "/total")}


def set_sample_period_returns(row):
    """Build internally coherent observed-price evidence for synthetic fixtures."""
    from src.main import _etf_period_returns
    start = date.fromisoformat(row["price_start_date"])
    end = date.fromisoformat(row["price_end_date"])
    targets = [date(end.year - 1, 12, 31)]
    for years in (1, 2, 3, 10):
        try:
            targets.append(end.replace(year=end.year - years))
        except ValueError:
            targets.append(end.replace(year=end.year - years, day=28))
    observations = sorted({start, end, *(target for target in targets if start <= target <= end)})
    initial, latest = row["initial_adjusted_price"], row["latest_adjusted_price"]
    span = (end - start).days
    prices = [initial * (latest / initial) ** ((observed - start).days / span)
              for observed in observations]
    # Preserve the exact endpoints rather than introducing a synthetic round trip.
    prices[0], prices[-1] = initial, latest
    evidence = _etf_period_returns(observations, prices)
    row["period_returns"] = evidence
    for key, field in (("ytd", "return_ytd"), ("1y", "return1y"), ("2y", "return2y"),
                       ("3y", "return3y"), ("10y", "return10y")):
        row[field] = round(evidence[key]["return_pct"], 1) if evidence[key] is not None else None
    return row


def set_sample_management_style(row, variant):
    """Explicit synthetic provenance exercises known and unknown display states."""
    style = ("Active", "Passive", "미확인")[variant % 3]
    row.update(management_style=style,
               management_style_source="운용방식 근거 미확인" if style == "미확인" else "합성 검증용 운용방식",
               management_style_url=None if style == "미확인" else "https://example.test/etf-strategy/" + style.lower(),
               management_style_verified=False,
               management_style_evidence=None if style == "미확인" else "합성 fixture · " + style)
    return row


def sample_data():
    import math
    from src.main import _validated_etf_metadata
    us = [make_stock("US%04d" % i, number=i) for i in range(203)]
    kr = [make_stock("KR%04d" % i, market="KOSPI", number=i) for i in range(7)]
    us_etfs = [("SOXL", "Direxion Daily Semiconductor Bull 3X Shares"),
               ("SMH", "VanEck Semiconductor ETF"), ("SOXX", "iShares Semiconductor ETF"),
               ("TQQQ", "ProShares UltraPro QQQ"), ("QQQ", "Invesco QQQ Trust, Series 1"),
               ("VGT", "Vanguard Information Technology ETF"), ("SPY", "SPDR S&P 500 ETF Trust"),
               ("VOO", "Vanguard S&P 500 ETF"), ("GLD", "SPDR Gold Shares"),
               ("SCHD", "Schwab US Dividend Equity ETF")]
    kr_etfs = [("455850", "SOL AI반도체소부장"), ("381180", "TIGER 미국필라델피아반도체나스닥"),
               ("133690", "TIGER 미국나스닥100"), ("379810", "KODEX 미국나스닥100"),
               ("360750", "TIGER 미국S&P500"), ("379800", "KODEX 미국S&P500"),
               ("161510", "PLUS 고배당주"), ("069500", "KODEX 200"),
               ("102110", "TIGER 200"), ("411060", "ACE KRX금현물")]
    etfs = []
    lifetime_years = (date(2026, 10, 7) - date(2016, 5, 19)).days / 365.25
    for index in range(10):
        for korean, pair in ((True, kr_etfs[index]), (False, us_etfs[index])):
            ticker, name = pair
            rank = len(etfs)
            cumulative = (-99.7 if rank == 0 else -42.3 if rank == 1 else
                          103383.7 if rank == 19 else round((rank - 2) * 80.43, 2))
            initial_price = .123456789 if rank == 0 else 100.123456789 + rank
            latest_price = initial_price * (1 + cumulative / 100)
            growth = latest_price / initial_price
            item = make_stock(ticker, market="KOSPI" if korean else "US", number=rank, asset_type="ETF")
            item.update({"name": name, "aum": round(2.5 + rank * 1.35, 1),
                         "cumulative_return": round((growth - 1) * 100, 1),
                         "cumulative_growth": growth,
                         "initial_adjusted_price": initial_price,
                         "latest_adjusted_price": latest_price,
                         "price_start_date": "2016-05-19", "price_end_date": "2026-10-07",
                         "price_currency": "KRW" if korean else "USD",
                         "price_basis": "네이버 차트 종가·배당조정 미확인" if korean else "Yahoo 제공 수정주가(auto_adjust)",
                         "lifetime_cagr": math.expm1(math.log(growth) / lifetime_years) * 100,
                         "lifetime_years": lifetime_years,
                         "etf_index": "FnGuide 차세대 인공지능 반도체 소부장 산업 지수" if korean else
                                      "Philadelphia Semiconductor Sector Total Return Index",
                         "issuer": "신한자산운용 주식회사" if korean else "Vanguard Group, Inc.",
                         "etf_kind": "레버리지·성장주" if rank < 4 else "주식형·대표지수",
                         "investment_area": "한국반도체" if korean else "미국반도체",
                         "inception": "2016-05-19", "first_date": "2016-05-19",
                         "inception_verified": True, "inception_source": "합성 검증용 상장일",
                         "last_date": "2026-10-07", "return_as_of": "2026-10-07"})
            item = _validated_etf_metadata(item)  # Checked issuer dates replace a synthetic one, as in a real run.
            set_sample_period_returns(item)
            set_sample_management_style(item, rank)
            etfs.append(item)
            (kr if korean else us).append(item)
    etfs.sort(key=lambda item: item["lifetime_cagr"], reverse=True)
    info = {"us_last": date(2026, 10, 7), "kr_last": date(2026, 10, 7),
            "us_last_str": "2026년 10월 07일(수)", "kr_last_str": "2026년 10월 07일(수)",
            "us_holiday": False, "kr_holiday": False, "us_holiday_msg": "", "kr_holiday_msg": ""}
    return {"us": us, "kr": kr, "info": info, "usd_krw": 1343.4, "new_us": us[:119], "new_kr": kr[:1],
            "diag": {"us_days_before": 66, "kr_days_before": 59},
            "indices": {"sp500": 7801.77, "kospi": 6625.93, "sp500_chg": -.22, "kospi_chg": -2.62},
            "etf_info": {"rows": etfs, "pool": 126, "with_ret": 124}}


def preview_data():
    """The sample report plus funds under one year old and one without a price."""
    from src.main import build_etf_info, ETF_CALCULATION_FIELDS, ETF_PERIOD_FIELDS
    data = sample_data()
    data["new_us"] = data["new_us"][:10]
    rows, others = data["etf_info"]["rows"], []
    for number, (source, ticker, name, growth) in enumerate((
            (rows[0], "YOUNG", "Recently Listed Semiconductor Equity ETF", 1.5),
            (rows[1], "0193W0", "합성 단기금융채 액티브", .97))):
        item = dict(source, ticker=ticker, name=name, comparison_only=True, bond_etf=number == 1,
                    area_text="채권·금융·특수채" if number else None,
                    price_start_date="2026-08-03", first_date="2026-08-03", inception="2026-08-03",
                    latest_adjusted_price=source["initial_adjusted_price"] * growth)
        others.append(set_sample_period_returns(item))
    others.append(dict(rows[0], ticker="NOPRICE", name="Listed Today Without A Closing Price ETF", comparison_only=True,
                       **{key: None for key in ETF_CALCULATION_FIELDS}, date_status="unavailable",
                       period_returns={key: None for key in ETF_PERIOD_FIELDS}))
    data["comparison_etfs"] = rows + others
    data["etf_info"] = build_etf_info(data["us"], data["kr"], comparison_etfs=rows + others)
    return data


def large_data(ranked=5800, young=1650, unpriced=50, us_stocks=520):
    """A synthetic report somewhat larger than every ETF listed in the US and Korea."""
    from src.main import build_etf_info, ETF_CALCULATION_FIELDS, ETF_PERIOD_FIELDS
    data = sample_data()
    base = data["etf_info"]["rows"]
    recent = [set_sample_period_returns(dict(row, price_start_date="2026-03-02", first_date="2026-03-02", inception="2026-03-02"))
              for row in base]
    absent = [dict(row, **{key: None for key in ETF_CALCULATION_FIELDS}, date_status="unavailable",
                   period_returns={key: None for key in ETF_PERIOD_FIELDS}) for row in base]
    comparison = [dict(rows[index % len(rows)], ticker="E%04d" % (offset + index), comparison_only=True,
                       name="Global Semiconductor and Artificial Intelligence Infrastructure %04d ETF" % (offset + index))
                  for rows, count, offset in ((base, ranked, 0), (recent, young, ranked), (absent, unpriced, ranked + young))
                  for index in range(count)]
    data["us"] = [make_stock("US%04d" % number, number=number) for number in range(us_stocks)]
    data["kr"] = [row for row in data["kr"] if row["asset_type"] != "ETF"]
    data["new_us"], data["new_kr"] = data["us"][:29], data["kr"][:4]
    data["comparison_etfs"] = comparison
    data["etf_info"] = build_etf_info(data["us"], data["kr"], comparison_etfs=comparison)
    return data


def render_sample(data):
    from src.email_layout import render_email
    return render_email(**{key: value for key, value in data.items() if key != "comparison_etfs"})


def build_preview_html():
    return render_sample(preview_data())

def manifest_for(data):
    return {
        "us": [str(row["ticker"]) for row in data["us"]],
        "kr": [str(row["ticker"]) for row in data["kr"]],
        "new": [
            country + ":" + str(row["ticker"])
            for country, rows in (("KR", data["new_kr"]), ("US", data["new_us"]))
            for row in rows
        ],
        "etf": [str(row["ticker"]) for row in data["etf_info"]["rows"]],
    }

def normalize_manifest(raw):
    result = {}
    for key in ("us", "kr", "new", "etf"):
        items = raw.get(key)
        if items is None:
            raise ValueError("Manifest is missing %r" % key)
        if key == "new" and isinstance(items, dict):
            items = [
                country + ":" + str(item["ticker"] if isinstance(item, dict) else item)
                for country, values in (("KR", items.get("kr", [])), ("US", items.get("us", [])))
                for item in values
            ]
        if not isinstance(items, list):
            raise ValueError("Manifest %r must be a list" % key)
        result[key] = [
            str(item["ticker"]) if isinstance(item, dict) else str(item)
            for item in items
        ]
    return result

def gmail_host_html(html_source):
    """Keep message CSS but remove its body rule to model Gmail's 16px host."""
    html_source = re.sub(
        r"(?<![\w.#-])body\s*\{[^}]*\}", "", html_source,
        flags=re.IGNORECASE,
    )
    return re.sub(
        r"<body\b[^>]*>",
        '<body style="margin:0;font:16px Arial,sans-serif;line-height:normal;'
        'background:white;color:black">',
        html_source, count=1, flags=re.IGNORECASE,
    )


VIEWPORTS = (900, 1024, 1280, 1600, 1920)
HOSTS = ("standalone", "gmail")
# A systematic mistake would repeat in more than 100,000 cells; report the first ones and the total.
PROBLEM_LIST = r"""
 const problems=[];let problemCount=0;
 const report=text=>{problemCount++;if(problems.length<40)problems.push(text);};
"""

LAYOUT_CHECK = r"""expected => {
 __PROBLEM_LIST__
 const viewport=window.innerWidth,tolerance=1.5;
 const stock=["No.","국가","티커","종목명","업종·투자분야","구분","시총·AUM(원화)","최근가격","ATH가격",
   "ATH 괴리율","전일 등락률","누적일수","지수"];
 const wantedHeadings={returns:["No","국가","티커","종목명","연환산","연초","1년","2년","3년","10년","누적",
   "누적년수","시총","설립일","수익률기준일","최초가","최근가","업종,투자","운용방식"],
   "new-kr":stock.slice(0,-1),"new-us":stock.slice(0,-1),kr:stock,us:stock};
 const newOf=country=>expected.new.filter(value=>value.startsWith(country+":")).map(value=>value.slice(3));
 const wantedRows={returns:expected.etf,"new-kr":newOf("KR"),"new-us":newOf("US"),kr:expected.kr,us:expected.us};
 const present=id=>id.startsWith("new-")?expected.new.length>0:wantedRows[id].length>0;
 const order=["returns","new-kr","new-us","kr","us"].filter(present);
 const actualOrder=Array.from(document.querySelectorAll("table.data-table")).map(table=>table.id);
 if(JSON.stringify(actualOrder)!==JSON.stringify(order))
   report("Report tables must be complete and ordered ETF, Korean new, US new, Korean ATH, US ATH: "+actualOrder.join(","));
 if(document.documentElement.scrollWidth>viewport+tolerance)
   report("Document overflow: "+document.documentElement.scrollWidth+" > "+viewport);
 const section=document.getElementById("etf");
 const etfTitles=Array.from(document.querySelectorAll(".section > h2")).filter(node=>node.textContent.trim().startsWith("ETF"));
 if(etfTitles.length!==1||etfTitles[0]!==section?.querySelector("h2")||
    etfTitles[0].textContent.trim()!=="ETF 연평균수익률 비교 <높은순>")
   report("The report must have one ETF section with the exact high-return ranking title");
 if(present("returns")&&document.getElementById("returns")?.parentElement!==section)
   report("The ETF ranking table must be inside its section");
 if(document.body.textContent.includes("첨부"))report("Attachment-related copy remains");
 // Exact prices on hover carry no thousands separators.
 const clippedWithoutTitle=cell=>cell.scrollWidth>cell.clientWidth&&
   ![cell.textContent.trim(),cell.textContent.trim().replace(/,/g,"")].some(text=>(cell.title||"").includes(text));
 const separated=style=>Math.abs(parseFloat(style.borderRightWidth)-1)<=.01&&style.borderRightStyle==="solid"&&
   style.borderRightColor==="rgb(0, 0, 0)";
 const oneLine=style=>style.whiteSpace==="nowrap"&&style.overflowX==="hidden"&&style.textOverflow==="ellipsis";
 const etfRight=new Set([0,4,5,6,7,8,9,10,11,12,15,16]),etfCenter=new Set([1,13,14,18]);
 const stockRight=new Set([0,6,7,8,9,10,11]),stockCenter=new Set([1]);
 const counts={},numbering={};let cells=0,shortened=0;
 for(const id of order){
   const table=document.getElementById(id);
   if(!table)continue;
   const isEtf=id==="returns",wanted=wantedRows[id],size=wantedHeadings[id].length;
   if(getComputedStyle(table).tableLayout!=="fixed")report(id+" must use fixed column widths for bounded ellipses");
   const headings=Array.from(table.querySelectorAll("thead th"));
   if(JSON.stringify(headings.map(cell=>cell.textContent))!==JSON.stringify(wantedHeadings[id]))
     report(id+" headings differ from the requested order and compact wording");
   headings.forEach((cell,column)=>{
     const style=getComputedStyle(cell);
     if(style.textAlign!=="center"||!oneLine(style)||Math.abs(parseFloat(style.fontSize)-11.05)>.01||
        !cell.title.startsWith(cell.textContent)||clippedWithoutTitle(cell))
       report(id+" heading must be centered, on one line and keep its text and font: "+cell.textContent);
     if(column<size-1&&!separated(style))report(id+" heading requires a black vertical separator: "+cell.textContent);
     if(isEtf&&column===4&&(style.backgroundColor!=="rgb(118, 85, 27)"||style.color!=="rgb(255, 255, 255)"))
       report("The annualized return heading must use the highlighted background");
   });
   const width=table.getBoundingClientRect().width;
   const rows=Array.from(table.tBodies).flatMap(body=>Array.from(body.rows));
   const tickers=rows.map(row=>row.cells[2]?.querySelector("a")?.textContent.trim()||"");
   if(JSON.stringify(tickers)!==JSON.stringify(wanted)){
     const shown=new Set(tickers),needed=new Set(wanted);
     report(id+" ticker/order mismatch; missing="+wanted.filter(value=>!shown.has(value)).slice(0,20).join(",")+
       " extra="+tickers.filter(value=>!needed.has(value)).slice(0,20).join(","));
   }
   counts[id]={expected:wanted.length,visible:rows.length};
   numbering[id]={count:rows.length,first:rows[0]?.cells[0].textContent||null,
     last:rows[rows.length-1]?.cells[0].textContent||null,sequence_valid:true};
   const flagNames=isEtf?["성조기","태극기"]:[id.endsWith("us")?"성조기":"태극기"],seen=new Set();
   rows.forEach((row,index)=>{
     const label=id+" row "+(index+1);
     if(row.cells.length!==size){report(label+" has "+row.cells.length+" cells, expected "+size);return;}
     if(row.cells[0].textContent!==String(index+1)){numbering[id].sequence_valid=false;report(label+" has a missing or incorrect No.");}
     const flag=row.cells[1].querySelector("img");
     if(!flag||!flag.complete||!flag.naturalWidth||!flagNames.includes(flag.alt))report(label+" has a missing, broken or wrong country flag");
     const identity=(flag?.alt||"")+tickers[index];
     if(seen.has(identity))report(label+" repeats a security: "+tickers[index]);
     seen.add(identity);
     const box=row.getBoundingClientRect();
     if(box.left< -tolerance||box.right>viewport+tolerance)report(label+" exceeds the viewport");
     if(box.height>42||box.height<8)report(label+" is not one line high: "+box.height);
     for(let column=0;column<size;column++){
       const cell=row.cells[column],style=getComputedStyle(cell),bounds=cell.getBoundingClientRect(),where=label+" column "+column;
       cells++;
       if(!oneLine(style))report(where+" must stay on one line with an ellipsis");
       if(clippedWithoutTitle(cell))report(where+" is shortened without its full text on hover: "+cell.textContent);
       if(cell.scrollWidth>cell.clientWidth)shortened++;
       const font=isEtf&&column!==13&&column!==14?11.05:10.4975;
       if(Math.abs(parseFloat(style.fontSize)-font)>.01)report(where+" font differs from the requested 85% size: "+style.fontSize);
       const right=isEtf?etfRight:stockRight,center=isEtf?etfCenter:stockCenter;
       const align=right.has(column)?"right":center.has(column)?"center":"left";
       if(style.textAlign!==align)report(where+" must be aligned "+align);
       if(style.fontWeight!==(column===2||(isEtf&&column===4)?"700":"400"))
         report(where+" has the wrong weight: only tickers and the annualized return are bold");
       if(column<size-1&&!separated(style))report(where+" requires a black vertical separator");
       if(isEtf){
         if(column===4&&style.backgroundColor!=="rgb(255, 242, 204)")report(where+" must have the pale yellow background");
         if((column===10||column===11)&&Math.abs(bounds.width-width*.051)>tolerance)report(where+" must be 5.1% wide");
         const maximum={4:.045,13:.075,14:.07}[column];
         if(maximum&&bounds.width>width*maximum+tolerance)report(where+" is wider than its shortened heading allows");
         if(column===12&&Math.abs(bounds.width-96)>tolerance)report(where+" must keep the 96px AUM width");
       }else{
         if(column===4&&Math.abs(bounds.width-126)>tolerance)report(where+" must keep the 126px industry width");
         if(column===6&&Math.abs(bounds.width-84)>tolerance)report(where+" must keep the 84px AUM width");
         if((column===9||column===10)&&style.color!=="rgb(194, 57, 50)")report(where+" ATH/day-change values must be red");
         if(column===3&&id.startsWith("new-")&&Math.abs(bounds.width-width*.19)>tolerance)report(where+" must use 19% of the table width");
       }
       const range=document.createRange();range.selectNodeContents(cell);
       const text=range.getBoundingClientRect();
       if(text.height&&(text.top<bounds.top-tolerance||text.bottom>bounds.bottom+tolerance))report(where+" wraps or clips its text vertically");
     }
     if(isEtf&&new Set([6,7,8,9].map(column=>getComputedStyle(row.cells[column]).color)).size!==4)
       report(label+" must use a distinct color for each 1, 2, 3 and 10-year return");
   });
 }
 const badge=selector=>{const node=document.querySelector(selector);return node&&getComputedStyle(node);};
 const stockBadge=badge(".c td b"),etfBadge=badge(".c td i");
 if(stockBadge&&etfBadge&&stockBadge.color+stockBadge.backgroundColor===etfBadge.color+etfBadge.backgroundColor)
   report("Stock and ETF badges have identical colors");
 const broken=Array.from(document.images).filter(image=>!image.complete||!image.naturalWidth);
 if(broken.length)report("Broken images: "+broken.length);
 return {viewport,counts,cells_checked:cells,shortened_cells:shortened,problemCount,problems,
   new_country_numbering:{kr:numbering["new-kr"]||null,us:numbering["new-us"]||null}};
}"""

# Recalculate every displayed value in the browser from the audited prices, dates and evidence.
DATA_CHECK = r"""payload => {
 __PROBLEM_LIST__
 const proof=JSON.parse(payload),records=new Map(),universe=new Set(proof.comparison_universe);
 const red="rgb(194, 57, 50)",ink="rgb(23, 38, 61)",up="rgb(192, 72, 64)",down="rgb(40, 98, 166)",flat="rgb(82, 103, 125)";
 const statuses={market_close:0,latest_available:0,unavailable:0},styles={Active:0,Passive:0,"미확인":0};
 const day=text=>Date.parse(text+"T00:00:00Z"),isDate=text=>/^\d{4}-\d{2}-\d{2}$/.test(text||"")&&Number.isFinite(day(text));
 const finite=value=>typeof value==="number"&&Number.isFinite(value);
 const shownNumber=text=>/^-?\d[\d,]*(?:\.\d+)?$/.test(text)?Number(text.replace(/,/g,"")):NaN;
 const same=(actual,exact)=>Math.abs(actual-exact)<=Math.max(1e-300,Math.abs(exact)*5.1e-12);
 const oneDecimal=(text,exact)=>/^-?\d+\.\d$/.test(text)&&Math.abs(Number(text)-exact)<=.05+Math.max(1e-9,Math.abs(exact)*1e-11);
 const yearsOf=record=>(day(record.price_end_date)-day(record.price_start_date))/(86400000*365.25);
 const targetFor=(end,key)=>{
   const [year,month,date]=end.split("-").map(Number);
   if(key==="ytd")return (year-1)+"-12-31";
   const target=year-Number(key.slice(0,-1)),last=new Date(Date.UTC(target,month,0)).getUTCDate();
   return new Date(Date.UTC(target,month-1,Math.min(date,last))).toISOString().slice(0,10);
 };
 if(proof.version!==3)report("ETF evidence must use version 3");
 for(const record of proof.etfs){
   const identity=record.country+":"+record.ticker,style=record.management_style;
   if(records.has(identity))report("Duplicate ETF audit: "+identity);
   records.set(identity,record);
   if(typeof record.in_ath_report!=="boolean"||record.in_comparison_universe!==universe.has(identity)||
      (!record.in_ath_report&&!record.in_comparison_universe))report("ETF audit membership is inconsistent: "+identity);
   if(!(style in styles)||!record.management_style_source||typeof record.management_style_verified!=="boolean")
     report("ETF lacks explicit management-style provenance: "+identity);
   else if(style==="미확인"?record.management_style_url!=null||record.management_style_evidence!=null||record.management_style_verified:
           !record.management_style_evidence||!/^https:\/\/[^\s/]+(?:\/|$)/.test(record.management_style_url||""))
     report("ETF management style and its evidence disagree: "+identity);
 }
 for(const [country,label] of [["KR","한국"],["US","미국"]]){
   const node=document.querySelector('#etf-market-dates [aria-label="'+country+' market date"]'),date=proof.market_dates[country];
   if(!node||!isDate(date)||node.title!==date||node.textContent!==label+" 시장 기준일 "+date||
      !node.getClientRects().length||getComputedStyle(node).visibility!=="visible")
     report(country+" market date must be visibly labeled and match its audit");
 }
 const displayed=[],groups=[[],[],[]];let periods=0,missing=0,subunit=0;
 const checkPrice=(cell,record,initial,name)=>{
   const exact=initial?record.initial_adjusted_price:record.latest_adjusted_price;
   const title=/^(\S+) (USD|KRW) · (\d{4}-\d{2}-\d{2}) · (.+)$/.exec(cell.title)||[],shown=shownNumber(cell.textContent);
   if(!same(Number(title[1]),exact)||title[2]!==(record.country==="US"?"USD":"KRW")||
      title[3]!==(initial?record.price_start_date:record.price_end_date)||
      !(record.price_basis.startsWith("네이버")?/^네이버 /:/^Yahoo /).test(title[4]||""))
     report(name+" must keep its exact price, currency, date and basis on hover");
   const small=initial&&exact<1,format=small?{minimumFractionDigits:2,maximumFractionDigits:2}:{maximumFractionDigits:0};
   if(cell.textContent!==shown.toLocaleString("en-US",format)||(small?Math.abs(shown-exact)>.005+1e-9:shown!==Math.trunc(exact)))
     report(name+" shows "+cell.textContent+" for "+exact);
   if(getComputedStyle(cell).color!==(small?red:ink))report(name+" only an initial price below 1 may be red");
   if(small)subunit++;
 };
 const checkColor=(cell,name)=>{
   const value=shownNumber(cell.textContent),color=getComputedStyle(cell).color;
   if(color!==(value>0?up:value<0?down:flat))report(name+" has the wrong direction color");
 };
 for(const row of document.querySelectorAll("#returns tbody tr")){
   const country={"성조기":"US","태극기":"KR"}[row.cells[1].querySelector("img")?.alt],link=row.cells[2].querySelector("a");
   const identity=country+":"+link?.textContent.trim(),record=records.get(identity),text=column=>row.cells[column].textContent;
   if(!record||!universe.has(identity)){report("Displayed ETF is outside the audited comparison: "+identity);continue;}
   displayed.push(identity);statuses[record.date_status]++;styles[record.management_style]++;
   if(!/^https:\/\/(?:m\.stock\.naver\.com\/(?:domestic|worldstock)\/(?:stock|etf)\/[A-Za-z0-9._-]+(?:\/total)?|finance\.yahoo\.com\/quote\/[A-Za-z0-9.%-]+\/?)$/.test(link.href))
     report(identity+" does not open its own quote page: "+link.href);
   if(text(18)!==record.management_style||(record.management_style!=="미확인"&&
      [record.management_style_source,record.management_style_evidence,record.management_style_url,
       record.management_style_verified?"공식자료 확인":"공식자료 미확인"].some(part=>!row.cells[18].title.includes(part))))
     report(identity+" management style or its evidence differs from the audit");
   if(!isDate(text(13))&&!["미확인","-"].includes(text(13)))report(identity+" inception is not a date: "+text(13));
   if(record.date_status==="unavailable"){
     groups[2].push(0);
     if([4,5,6,7,8,9,10,11,15,16].some(column=>text(column)!=="-"||row.cells[column].title)||text(14)!=="미확인")
       report(identity+" has no verified price but shows a value");
     continue;
   }
   const start=record.price_start_date,end=record.price_end_date,anchor=proof.market_dates[country],years=yearsOf(record);
   const initial=record.initial_adjusted_price,latest=record.latest_adjusted_price;
   if(!isDate(start)||!isDate(end)||start>=end||end>anchor||record.date_status!==(end===anchor?"market_close":"latest_available")||
      !(initial>0)||!(latest>0)||!finite(record.lifetime_years)||Math.abs(record.lifetime_years-years)>1e-12){
     report(identity+" has invalid audited prices or dates");continue;
   }
   if(text(14)!==end.slice(2)||row.cells[14].title!==end+(end===anchor?"":" · 이전 가능 시세일"))
     report(identity+" must show its actual price date");
   if(isDate(text(13))&&text(13)>start)report(identity+" lists prices from before its inception");
   checkPrice(row.cells[15],record,true,identity+" initial price");
   checkPrice(row.cells[16],record,false,identity+" latest price");
   const cumulative=(latest/initial-1)*100,annualized=(Math.pow(latest/initial,1/years)-1)*100,group=years>=__ETF_MINIMUM_YEARS__?0:1;
   if(!oneDecimal(text(10),cumulative))report(identity+" cumulative return does not follow from its prices");
   if(!/^\d+\.\d\d년$/.test(text(11))||Math.abs(parseFloat(text(11))-years)>.00501)report(identity+" elapsed years do not follow from its dates");
   if(group===0?!oneDecimal(text(4),annualized)||Math.abs(record.lifetime_cagr-annualized)>Math.max(1e-7,Math.abs(annualized)*1e-9):text(4)!=="-")
     report(identity+" annualized return does not follow from its prices and dates");
   for(const column of [4,5,10])checkColor(row.cells[column],identity+" column "+column);
   groups[group].push(group===0?record.lifetime_cagr:record.cumulative_growth);
   for(const [key,column,field] of [["ytd",5,"return_ytd"],["1y",6,"return1y"],["2y",7,"return2y"],["3y",8,"return3y"],["10y",9,"return10y"]]){
     const value=record.period_returns[key],target=targetFor(end,key),cell=row.cells[column],name=identity+" "+key;
     if(value==null){
       missing++;
       if(start<=target||record[field]!=null||cell.textContent!=="-"||cell.title)report(name+" is missing available cumulative-return evidence");
       continue;
     }
     periods++;
     const exact=(value.end_price/value.start_price-1)*100,title=/(\d{4}-\d{2}-\d{2}) · (\S+)$/.exec(cell.title)||[];
     if(start>target||value.target_date!==target||value.start_date>target||value.start_date<start||value.end_date!==end||
        !(value.start_price>0)||value.end_price!==latest||!oneDecimal(cell.textContent,exact)||
        title[1]!==value.start_date||!same(Number(title[2]),value.start_price))
       report(name+" must show the simple price-ratio return and its actual starting price");
   }
 }
 if(new Set(displayed).size!==displayed.length||displayed.length!==universe.size)
   report("The ETF table must show every audited ETF exactly once: "+displayed.length+" of "+universe.size);
 const kind=identity=>{const record=records.get(identity);return record.date_status==="unavailable"?2:yearsOf(record)>=__ETF_MINIMUM_YEARS__?0:1;};
 if(displayed.some((identity,index)=>index&&kind(displayed[index-1])>kind(identity)))
   report("Ranked ETFs must come before younger ETFs, and those before ETFs without a price");
 if(groups.some(values=>values.some((value,index)=>index&&values[index-1]<value)))
   report("ETFs must be in descending annualized order, and younger ETFs in descending cumulative order");
 const intro=Array.from(document.querySelectorAll("#etf > p")).slice(0,2).map(node=>node.textContent),count=value=>value.toLocaleString("en-US")+"개";
 const koreans=displayed.filter(identity=>identity.startsWith("KR:")).length;
 if(displayed.length&&(!intro[0].includes("전체 "+count(displayed.length))||
    !intro[0].includes("한국 "+count(koreans)+" / 미국 "+count(displayed.length-koreans))))
   report("The ETF introduction must state the displayed counts: "+intro[0]);
 let first=1;
 for(const values of groups)if(values.length){
   const last=first+values.length-1,range="No "+first.toLocaleString("en-US")+(last>first?"~"+last.toLocaleString("en-US"):"")+":";
   if(!intro[1].includes(range)||!intro[1].includes(count(values.length)))report("The ETF introduction must state the group "+range+" "+intro[1]);
   first=last+1;
 }
 const athShown=[];
 for(const [id,country] of [["us","US"],["kr","KR"],["new-us","US"],["new-kr","KR"]])
   for(const row of document.querySelectorAll("#"+id+" tbody tr")){
     const ticker=row.cells[2].querySelector("a").textContent.trim(),identity=country+":"+ticker,record=records.get(identity);
     const exact=[7,8].map(column=>Number((/^정확값 (\S+) ·/.exec(row.cells[column].title)||[])[1]));
     const gap=parseFloat(row.cells[9].textContent),currency=country==="US"?"USD":"KRW";
     if(!(exact[0]>0)||!(exact[1]>0)||exact[0]>exact[1]*(1+1e-11)||exact[0]<exact[1]*(.90-1e-10)||
        Math.abs((exact[0]/exact[1]-1)*100-gap)>.05500001)
       report(id+" ATH prices, gap and the ten-percent limit disagree: "+ticker);
     for(const [index,column] of [[0,7],[1,8]]){
       const cell=row.cells[column],shown=shownNumber(cell.textContent);
       const valid=country==="US"?/^\d{1,3}(?:,\d{3})*\.\d\d$/.test(cell.textContent)&&Math.abs(shown-exact[index])<=.005+Math.abs(exact[index])*5e-12:
         cell.textContent===Math.trunc(exact[index]).toLocaleString("en-US");
       if(!valid||!cell.title.includes(" · "+currency+" · "))report(id+" price must keep its currency, exact value and precision: "+ticker);
     }
     if(row.cells[5].textContent==="ETF"){
       if(!id.startsWith("new-"))athShown.push(identity);
       if(!record?.in_ath_report||!same(exact[0],record.price)||!same(exact[1],record.ath_price))report(id+" ETF price differs from its audit: "+identity);
     }
   }
 const athWanted=proof.etfs.filter(record=>record.in_ath_report).map(record=>record.country+":"+record.ticker);
 if(JSON.stringify(athShown.sort())!==JSON.stringify(athWanted.sort()))report("The ATH tables must contain exactly the audited ATH ETFs");
 return {etfs_checked:displayed.length,ranked:groups[0].length,under_minimum_years:groups[1].length,without_price:groups[2].length,
   periods_checked:periods,unavailable_periods:missing,subunit_initial_prices_checked:subunit,date_status_counts:statuses,
   management_style_counts:styles,problemCount,problems};
}"""

FONT_CHECK = r"""() => {
 const us=document.querySelector("#us tbody tr"),kr=document.querySelector("#kr tbody tr");
 if(!us||!kr)return {compared:false,all_match:true,measurements:[]};
 const properties=["fontFamily","fontSize","fontWeight","fontStyle","lineHeight","letterSpacing"];
 const measure=element=>{
  const style=getComputedStyle(element),span=document.createElement("span");
  for(const key of [...properties,"fontVariantNumeric"])span.style[key]=style[key];
  Object.assign(span.style,{position:"absolute",visibility:"hidden",whiteSpace:"nowrap",padding:"0",border:"0",margin:"0"});
  span.textContent="Ag0123456789한국";
  document.body.appendChild(span);
  const bounds=span.getBoundingClientRect();
  const result={style:Object.fromEntries(properties.map(key=>[key,style[key]])),
                width:bounds.width,height:bounds.height};
  span.remove();
  return result;
 };
 const pairs=Array.from(us.cells).map((cell,index)=>[cell,kr.cells[index],index]);
 pairs.push([us.cells[2].querySelector("a"),kr.cells[2].querySelector("a"),"ticker"]);
 const measurements=pairs.map(([first,second,column])=>{
  const american=measure(first),korean=measure(second);
  const match=JSON.stringify(american.style)===JSON.stringify(korean.style)&&
    Math.abs(american.width-korean.width)<.01&&Math.abs(american.height-korean.height)<.01;
  return {column,us:american,kr:korean,match};
 });
 return {compared:true,all_match:measurements.every(value=>value.match),measurements};
}"""

# Every ticker must be the topmost element at its own visible center.
LINK_CHECK = r"""() => {
 __PROBLEM_LIST__
 let checked=0;
 for(const link of document.querySelectorAll(".data-table tbody td:nth-child(3) a")){
   if(checked%25===0)link.scrollIntoView({block:"start"});
   let box=link.getBoundingClientRect();
   if(box.top<0||box.bottom>window.innerHeight){link.scrollIntoView({block:"center"});box=link.getBoundingClientRect();}
   const cell=link.closest("td").getBoundingClientRect(),right=Math.min(box.right,cell.right);
   const target=document.elementFromPoint((box.left+right)/2,(box.top+box.bottom)/2);
   if(right<=box.left||target?.closest("a")!==link)report("A ticker link has no visible clickable text: "+link.textContent);
   checked++;
 }
 window.scrollTo(0,0);
 return {checked,problemCount,problems};
}"""

for _check_name in ("LAYOUT_CHECK", "DATA_CHECK", "LINK_CHECK"):
    globals()[_check_name] = (globals()[_check_name].replace("__PROBLEM_LIST__", PROBLEM_LIST)
                              .replace("__ETF_MINIMUM_YEARS__", str(ETF_MINIMUM_YEARS)))


def slim_proof(proof):
    """The audited fields that the browser recalculates; one JSON string crosses quickly."""
    keys = ("country", "ticker", "in_ath_report", "in_comparison_universe", "date_status", "price_start_date", "price_end_date",
            "initial_adjusted_price", "latest_adjusted_price", "price_basis", "lifetime_years", "lifetime_cagr", "cumulative_growth",
            "return_ytd", "return1y", "return2y", "return3y", "return10y", "period_returns", "price", "ath_price",
            "management_style", "management_style_source", "management_style_url", "management_style_verified", "management_style_evidence")
    return json.dumps({**{key: proof[key] for key in ("version", "market_dates", "comparison_universe")},
                       "etfs": [{key: record.get(key) for key in keys} for record in proof["etfs"]]}, ensure_ascii=False)


def require(result, label):
    if result["problems"]:
        raise AssertionError(f"{label}: {result['problemCount']} problems: " + "; ".join(result["problems"]))
    return result


def click_us_links(page, expected):
    """Physically click every US ATH ticker and compare the page that each one opens."""
    links = page.locator("#us tbody td:nth-child(3) a")
    urls = links.evaluate_all("links=>links.map(link=>link.getAttribute('href'))")
    if len(urls) != len(expected["us"]) or any(
            not re.fullmatch(r"https://m\.stock\.naver\.com/worldstock/(?:stock|etf)/[A-Za-z0-9._-]+(?:/total)?", url) for url in urls):
        raise AssertionError("Every US row must have its own Naver ticker link")
    page.evaluate("""()=>{
        window.verifiedClicks=[];
        document.addEventListener("click",event=>{
            const link=event.target.closest("a");
            if(link){event.preventDefault();window.verifiedClicks.push(link.getAttribute("href"));}
        },true);
    }""")
    for index in range(len(urls)):
        x, y = page.evaluate("""index=>{
            const link=document.querySelectorAll("#us tbody td:nth-child(3) a")[index];
            link.scrollIntoView({block:"center"});
            const box=link.getBoundingClientRect(),cell=link.closest("td").getBoundingClientRect();
            return [(box.left+Math.min(box.right,cell.right))/2,(box.top+box.bottom)/2];
        }""", index)
        page.mouse.click(x, y)
    if page.evaluate("window.verifiedClicks") != urls:
        raise AssertionError("A US ticker does not open its own Naver URL")
    return len(urls)


def save_images(page, output):
    """Crops for a person to look at: the start of every table and of each ETF group."""
    names = {"returns": "etf", "new-kr": "new-kr", "new-us": "new-us", "kr": "kr", "us": "us"}
    targets = [(f"#{table_id}", name) for table_id, name in names.items()]
    ranked, short = page.evaluate(r"""()=>{
        const rows=Array.from(document.querySelectorAll("#returns tbody tr"));
        const find=test=>{const index=rows.findIndex(test);return index<1?null:index-2;};
        return [find(row=>row.cells[4].textContent==="-"),find(row=>row.cells[16].textContent==="-")];
    }""")
    targets += [(f"#returns tbody tr:nth-child({max(1, index + 1)})", name)
                for index, name in ((ranked, "etf-under-one-year"), (short, "etf-without-price")) if index is not None]
    for selector, name in targets:
        if not page.locator(selector).count():
            continue
        page.evaluate("selector=>document.querySelector(selector).scrollIntoView({block:'start'})", selector)
        box, viewport = page.locator(selector).bounding_box(), page.viewport_size
        top = max(0, box["y"])
        page.screenshot(path=str(output / f"email-desktop-{name}.png"),
                        clip={"x": max(0, box["x"]), "y": top, "width": min(box["width"], viewport["width"]),
                              "height": min(480, viewport["height"] - top, box["height"] if selector.count(" ") == 0 else 480)})


def check_display(host, width, document, expected, proof, output):
    """Check the exact message body in one host and one window width."""
    from playwright.sync_api import sync_playwright
    from src.email_flags import flag_images
    flags = flag_images()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": width, "height": 1200}, device_scale_factor=1)
            # Mail clients load each Content-ID picture once, whatever the number of rows.
            page.route("https://flags.test/*", lambda route: route.fulfill(
                body=flags["us" if route.request.url.endswith("u.png") else "kr"], content_type="image/png"))
            page.set_default_timeout(120000)
            page.set_content(document, wait_until="load")
            page.evaluate("document.fonts.ready")
            result = {"host": host, **require(page.evaluate(LAYOUT_CHECK, expected), "Layout")}
            result["links"] = require(page.evaluate(LINK_CHECK), "Links")["checked"]
            fonts = page.evaluate(FONT_CHECK)
            if not fonts["all_match"]:
                raise AssertionError("US and Korean fonts or identical sample glyphs differ")
            result["fonts_compared"] = fonts["compared"]
            # The values do not depend on the window width, so one width per host covers them.
            if width == 1600:
                result["data"] = require(page.evaluate(DATA_CHECK, proof), "Data")
                result["us_link_clicks"] = click_us_links(page, expected)
                if host == "gmail":
                    save_images(page, output)
            # Model a browser minimum-font expansion on every table.
            page.add_style_tag(content=".data-table td,.data-table th,.data-table td a,.data-table td b,"
                                       ".data-table td i{font-size:18px!important}")
            expanded = page.evaluate(FONT_CHECK)
            if not expanded["all_match"] or any(
                    abs(float(pair[country]["style"]["fontSize"].removesuffix("px")) - 18) > .001
                    for pair in expanded["measurements"] for country in ("us", "kr")):
                raise AssertionError("US/Korean fonts differ when the browser enlarges small text")
            if page.evaluate("document.documentElement.scrollWidth>window.innerWidth+1.5||"
                             "Array.from(document.querySelectorAll('.data-table tbody tr')).some(row=>row.getBoundingClientRect().height>60)"):
                raise AssertionError("Enlarged text no longer stays on one line inside the window")
            return result
        except AssertionError as error:
            raise AssertionError(f"{host} {width}px: {error}") from error
        finally:
            browser.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--html", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "work")
    args = parser.parse_args()
    if args.html and not args.manifest:
        parser.error("--manifest is required with --html to verify every candidate")
    from src.email_flags import inline_flag_sources
    from src.main import compose_email_message, validate_etf_market_dates, bind_market_date_proof
    from src import native_email, email_layout
    args.output.mkdir(parents=True, exist_ok=True)
    proof_path = args.output / "preview-passed.json"
    proof_path.unlink(missing_ok=True)
    if args.html:
        source = args.html.read_text(encoding="utf-8")
        expected = normalize_manifest(json.loads(args.manifest.read_text(encoding="utf-8")))
        market_proof_bytes = (args.html.parent / "market-date-proof.json").read_bytes()
        market_proof = json.loads(market_proof_bytes.decode("utf-8"))
    else:
        data = preview_data()
        comparison_etfs = data.pop("comparison_etfs")
        source = email_layout.render_email(**data)
        expected = manifest_for(data)
        market_proof = bind_market_date_proof(source, expected, validate_etf_market_dates(
            data["us"], data["kr"], data["info"], comparison_etfs=comparison_etfs))
        market_proof_bytes = json.dumps(market_proof,ensure_ascii=False,sort_keys=True).encode("utf-8")
        (args.output / "market-date-proof.json").write_bytes(market_proof_bytes)
    bound_market_proof = bind_market_date_proof(source,expected,market_proof)
    if any(market_proof.get(key) != bound_market_proof.get(key)
           for key in ("body_sha256", "manifest_sha256")):
        raise RuntimeError("ETF market-date proof is not bound to this report body and manifest")
    market_dates = email_layout.validate_etf_date_proof(source,expected,market_proof)
    size, canonical = native_email.validate_delivery_size(source)
    wire = compose_email_message(source, "ATH 기본표", "sender@example.test", "reader@example.test")
    print(f"EMAIL_BYTES: html {size:,} / canonical {canonical:,} / wire {len(wire.as_bytes()):,}", flush=True)
    standalone = inline_flag_sources(source)
    (args.output / "email-preview.html").write_text(standalone, encoding="utf-8")
    (args.output / "email-preview-gmail.html").write_text(gmail_host_html(standalone), encoding="utf-8")
    shown = re.sub(r"""\bsrc=(["']?)cid:([uk])\1""", r"src=https://flags.test/\2.png", source)
    documents = {"standalone": shown, "gmail": gmail_host_html(shown)}
    slim = slim_proof(market_proof)
    # Each display gets its own browser process; the longest checks start first.
    displays = sorted(((host, width) for host in HOSTS for width in VIEWPORTS), key=lambda item: item[1] != 1600)
    results = []
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as executor:
        futures = [executor.submit(check_display, host, width, documents[host], expected, slim, args.output)
                   for host, width in displays]
        for future in futures:
            results.append(future.result())
            print("DISPLAY_QA:" + json.dumps(results[-1], ensure_ascii=False), flush=True)
    if any(result["new_country_numbering"] != results[0]["new_country_numbering"] for result in results):
        raise AssertionError("New-security numbering differs between displays")
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    proof = {
        "sha256": digest, "html_bytes": size,
        "counts": {key: len(values) for key, values in expected.items()},
        "viewports": list(VIEWPORTS), "hosts": list(HOSTS), "all_passed": True,
        "numbering_checked": True, "new_country_numbering": results[0]["new_country_numbering"],
        "us_link_clicks": min(result["us_link_clicks"] for result in results if "us_link_clicks" in result),
        "us_font_matches_kr": True, "high_font_matches_kr": True, "exact_price_titles_checked": True,
        "market_dates_checked": True, "market_dates": market_dates,
        "period_returns_checked": True, "management_styles_checked": True,
        "market_dates_sha256": hashlib.sha256(market_proof_bytes).hexdigest(),
    }
    proof_path.write_text(json.dumps(proof, ensure_ascii=False, indent=2), encoding="utf-8")
    print("PREVIEW_PASSED:%s" % json.dumps(proof, ensure_ascii=False), flush=True)

if __name__ == "__main__":
    main()
