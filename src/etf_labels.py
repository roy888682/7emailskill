"""Short Korean labels for what each ETF invests in.

A label repeats only what the provider's category or the fund's own name states.
Bond funds and daily leveraged or inverse funds are always marked, because the
complete market is compared in one table.
"""
import re

CATEGORY_SOURCE = "Yahoo 펀드 분류"
NAME_SOURCE = "종목명 기준"
UNKNOWN_AREA = "분류 미확인"

US_CATEGORIES = {
    "Large Blend": "미국 대형 혼합", "Large Growth": "미국 대형 성장", "Large Value": "미국 대형 가치",
    "Mid-Cap Blend": "미국 중형", "Mid-Cap Growth": "미국 중형 성장", "Mid-Cap Value": "미국 중형 가치",
    "Small Blend": "미국 소형", "Small Growth": "미국 소형 성장", "Small Value": "미국 소형 가치",
    "Technology": "기술", "Health": "헬스케어", "Financial": "금융", "Industrials": "산업재",
    "Utilities": "유틸리티", "Communications": "커뮤니케이션", "Consumer Cyclical": "경기소비재",
    "Consumer Defensive": "필수소비재", "Equity Energy": "에너지", "Natural Resources": "천연자원",
    "Equity Precious Metals": "귀금속 광산", "Miscellaneous Sector": "기타 섹터",
    "Infrastructure": "인프라", "Energy Limited Partnership": "에너지 인프라(MLP)",
    "Real Estate": "리츠", "Global Real Estate": "글로벌 리츠", "Preferred Stock": "우선주",
    "World Large Stock": "글로벌 대형", "Global Large-Stock Blend": "글로벌 대형",
    "Global Large-Stock Growth": "글로벌 대형 성장", "Global Large-Stock Value": "글로벌 대형 가치",
    "Global Small/Mid Stock": "글로벌 중소형", "Foreign Large Blend": "선진국 대형",
    "Foreign Large Growth": "선진국 성장", "Foreign Large Value": "선진국 가치",
    "Foreign Small/Mid Blend": "해외 중소형", "Foreign Small/Mid Growth": "해외 중소형 성장",
    "Foreign Small/Mid Value": "해외 중소형 가치", "Diversified Emerging Mkts": "신흥국",
    "Europe Stock": "유럽", "Japan Stock": "일본", "China Region": "중국", "Greater China Region": "중화권",
    "India Equity": "인도", "Latin America Stock": "중남미", "Pacific/Asia ex-Japan Stk": "아시아(일본 제외)",
    "Focused Region": "특정 국가·지역", "Miscellaneous Region": "특정 국가·지역",
    "Digital Assets": "가상자산", "Equity Digital Assets": "가상자산 관련주",
    "Commodities Focused": "원자재", "Commodities Broad Basket": "원자재 종합",
    "Single Currency": "통화", "Multicurrency": "통화",
    "Defined Outcome": "버퍼형", "Derivative Income": "옵션 인컴", "Equity Hedged": "주식 헤지",
    "Long-Short Equity": "주식 롱숏", "Equity Market Neutral": "시장중립", "Event Driven": "이벤트 드리븐",
    "Macro Trading": "매크로 전략", "Multistrategy": "멀티전략", "Systematic Trend": "추세추종",
    "Relative Value Arbitrage": "차익거래", "Volatility": "변동성",
    "Trading--Leveraged Equity": "레버리지", "Trading--Inverse Equity": "인버스",
    "Trading--Leveraged Commodities": "원자재", "Trading--Inverse Commodities": "원자재",
    "Trading--Miscellaneous": "단기매매형", "Allocation--50% to 70% Equity": "자산배분",
}
US_BOND_CATEGORIES = {
    "Target Maturity": "만기형", "Muni Target Maturity": "지방채 만기형", "High Yield Bond": "하이일드",
    "Intermediate Core Bond": "종합 중기", "Intermediate Core-Plus Bond": "종합 플러스",
    "Multisector Bond": "멀티섹터", "Securitized Bond - Focused": "유동화", "Securitized Bond - Diversified": "유동화",
    "Global Bond": "글로벌", "Global Bond-USD Hedged": "글로벌(환헤지)", "High Yield Muni": "지방채 하이일드",
    "Short-Term Bond": "단기", "Ultrashort Bond": "초단기", "Long-Term Bond": "장기", "Corporate Bond": "회사채",
    "Nontraditional Bond": "비전통", "Emerging Markets Bond": "신흥국",
    "Emerging-Markets Local-Currency Bond": "신흥국 현지통화", "Short Government": "국채 단기",
    "Intermediate Government": "국채 중기", "Long Government": "국채 장기",
    "Government Mortgage-Backed Bond": "모기지", "Bank Loan": "뱅크론", "Convertibles": "전환사채",
    "Inflation-Protected Bond": "물가연동", "Short-Term Inflation-Protected Bond": "물가연동 단기",
    "Miscellaneous Fixed Income": "기타", "Trading--Leveraged Debt": "국채", "Trading--Inverse Debt": "국채",
}
_BOND_WORDS = re.compile(
    r"\bBONDS?\b|TREASUR|MUNICIPAL|\bMUNIS?\b|\bT-?BILLS?\b|\bTIPS\b|FIXED[- ]INCOME|\bCLOS?\b|\bMBS\b|MORTGAGE[- ]BACKED"
    r"|SENIOR LOAN|FLOATING RATE|CORPORATE (?:DEBT|CREDIT|INCOME)|PRIVATE CREDIT|\bCREDIT (?:INCOME|OPPORTUNIT|STRATEG)"
    r"|HIGH[- ]YIELD(?! (?:EQUITY|DIVIDEND|STOCK|INTERNATIONAL DIVIDEND))|ULTRA[- ]?SHORT[- ](?:TERM|DURATION|INCOME|MATURITY|OBLIGATION)"
    r"|(?:SHORT|LOW|LONG|INTERMEDIATE|CORE)[- ]DURATION|AGGREGATE|\bDEBT\b|MONEY MARKET|\bCASH MANAGEMENT\b", re.I)
_NOT_BOND_WORDS = re.compile(r"HIGH DIVIDEND|CARBON CREDIT", re.I)
_NOT_TERM = r"(?![- ]*(?:TERM|DURATION|INCOME|MATURIT|OBLIG|BOND|MUNI|GOV|TREAS|T-BILL|FIXED|CORP|INVEST|TAX))"
_INVERSE_MULTIPLE = re.compile(
    r"(?<![\w.])-\s?\d(?:\.\d+)?[X×]|\b\d(?:\.\d+)?[X×] (?:DAILY )?(?:SHORT|INVERSE|BEAR)\b|\b(?:SHORT|INVERSE|BEAR) \d(?:\.\d+)?[X×]"
    r"|\bPROSHARES (?:TRUST )?(?:SHORT|ULTRA(?:PRO)? ?SHORT)\b" + _NOT_TERM, re.I)
_INVERSE_WORDS = re.compile(r"\bINVERSE\b|\bBEAR\b|\bULTRA(?:PRO)? ?SHORT\b" + _NOT_TERM
                            + r"|\bSHORT\b.*\bDAILY\b|\bDAILY\b.*\bSHORT\b" + _NOT_TERM, re.I)
_LEVERAGED_MULTIPLE = re.compile(r"\b(?!1X)\d(?:\.\d+)?[X×](?=\W|$)|\bPROSHARES (?:TRUST (?:II )?)?ULTRA(?:PRO)?\b(?! ?SHORT)", re.I)
_LEVERAGED_WORDS = re.compile(r"\bLEVERAGED\b|\bBULL\b|\bULTRAPRO\b|\bDAILY TARGET\b", re.I)
_NAME_AREAS = (
    (r"BITCOIN|\bBTC\b|ETHER(?:EUM)?\b|\bETH\b|CRYPTO|SOLANA|\bXRP\b|DOGE|LITECOIN|CHAINLINK|HEDERA|CARDANO|ZCASH|POLKADOT|AVALANCHE|\bSUI\b"
     r"|STABLECOIN|DIGITAL ASSET|\bBLOCKCHAIN\b|HYPERLIQUID|\bCOINS?\b", "가상자산"),
    (r"BUFFER|DEFINED OUTCOME|STRUCTURED OUTCOME|ACCELERATED|DUAL DIRECTIONAL|BARRIER|\bFLOOR\b|UNCAPPED|\bCAPPED\b|LADDERED ALLOCATION", "버퍼형"),
    (r"COVERED CALL|BUY-?WRITE|OPTION INCOME|YIELDMAX|YIELDBOOST|INCOME BOOST|WEEKLYPAY|PREMIUM (?:INCOME|YIELD)|YIELD PREMIUM|AUTOCALLABLE"
     r"|GROWTH & INCOME|ENHANCED INCOME|OPTIONS? .*INCOME|HIGH INCOME ETF|0DTE|DERIVATIVE INCOME|TARGET INCOME", "옵션 인컴"),
    (r"\bVIX\b|VOLATILITY FUTURES", "변동성"),
    (r"(?:GOLD|SILVER|COPPER|URANIUM|LITHIUM|METALS?|PLATINUM) .*MINER|MINERS|MINING", "광산"),
    (r"\bGOLD\b(?!MAN)", "금"), (r"\bSILVER\b", "은"), (r"PLATINUM|PALLADIUM", "귀금속"), (r"COPPER", "구리"),
    (r"\bCRUDE\b|\bOIL\b(?! & GAS)|\bBRENT\b", "원유"), (r"NATURAL GAS", "천연가스"),
    (r"COMMODIT|AGRICULT|\bCORN\b|WHEAT|SOYBEAN|\bSUGAR\b", "원자재"),
    (r"PREFERRED", "우선주"), (r"\bREITS?\b|REAL ESTATE|REAL ASSETS", "리츠"),
    (r"(?<!EX[- ])CHINA|HONG KONG", "중국"), (r"\bINDIA\b", "인도"), (r"\bJAPAN\b", "일본"), (r"KOREA", "한국"),
    (r"VIETNAM", "베트남"), (r"EUROPE|EUROZONE|GERMANY|FRANCE|UNITED KINGDOM", "유럽"),
    (r"SEMICONDUCTOR", "반도체"), (r"ARTIFICIAL INTELLIGENCE|\bA\.?I\.?\b", "AI"),
    (r"ROBOT|HUMANOID|AUTOMATION", "로봇"), (r"CYBER", "사이버보안"), (r"QUANTUM", "양자컴퓨팅"),
    (r"SOFTWARE|CLOUD|INTERNET|TECHNOLOG|\bTECH\b|INNOVATION|NEXT GEN", "기술"),
    (r"DEFENSE|AEROSPACE|SPACE\b|DRONE", "방산·우주"), (r"NUCLEAR|URANIUM", "원자력"),
    (r"BIOTECH|GENOMIC|HEALTH|PHARMA|MEDICAL|ONCOLOGY", "헬스케어"), (r"BANK|FINANCIAL|INSURANCE|FINTECH", "금융"),
    (r"RARE EARTH|CRITICAL MATERIAL|STRATEGIC METAL", "희토류·광물"),
    (r"CLEAN ENERGY|SOLAR|WIND ENERGY|HYDROGEN|BATTERY|ELECTRIFICATION|GRID|\bPOWER\b", "전력·친환경"),
    (r"ENERGY|\bMLP\b|MIDSTREAM|OIL & GAS", "에너지"), (r"INFRASTRUCTURE|UTILIT", "인프라"),
    (r"EMERGING", "신흥국"),
    (r"INTERNATIONAL|\bINTL\b|EX[- ]?U\.?S|DEVELOPED|\bEAFE\b|\bWORLD\b|\bGLOBAL\b(?! X)", "해외"),
    (r"MULTI-?ASSET|ALLOCATION|BALANCED|\b60/40\b|TARGET[- ]DATE|RETIREMENT", "자산배분"),
    (r"MANAGED FUTURES|LONG[-/ ]SHORT|HEDGED? (?:FUND|EQUITY)|TAIL RISK|MARKET NEUTRAL", "대체전략"),
    (r"DIVIDEND", "배당주"), (r"SMALL[- ]?(?:MID)?[- ]?CAP|\bSMID\b|RUSSELL 2000", "소형주"), (r"MID[- ]?CAP", "중형주"),
    (r"\bGROWTH\b", "성장주"), (r"\bVALUE\b", "가치주"),
    (r"LARGE[- ]?CAP|U\.?S\.? (?:EQUITY|STOCK|CORE|TOTAL|MARKET|QUALITY)|\bCORE EQUITY\b|S&P 500|TOTAL MARKET|MEGA[- ]?CAP", "대형주"),
    (r"ADRHEDGED|ADR HEDGED", "개별종목(환헤지)"),
)


def us_exposure(name, category=None):
    """'레버리지' or '인버스' when the name states a daily multiple or the category says so."""
    name, category = name or "", category or ""
    if _INVERSE_MULTIPLE.search(name):
        return "인버스"
    if _LEVERAGED_MULTIPLE.search(name):
        return "레버리지"
    if category.startswith("Trading--Inverse"):
        return "인버스"
    if category.startswith("Trading--Leveraged"):
        return "레버리지"
    if category and not category.startswith("Trading--"):
        return None  # The provider files it as an ordinary fund and the name gives no multiple.
    if _INVERSE_WORDS.search(name):
        return "인버스"
    return "레버리지" if _LEVERAGED_WORDS.search(name) else None


def _category_label(category):
    """(label, is bond) for one provider category, falling back to its own wording."""
    if category in US_BOND_CATEGORIES:
        return "채권·" + US_BOND_CATEGORIES[category], True
    if category in US_CATEGORIES:
        return US_CATEGORIES[category], False
    if category.startswith("Muni"):
        term = next((label for word, label in (("Short", " 단기"), ("Interm", " 중기"), ("Long", " 장기"))
                     if word in category), "")
        return "채권·지방채" + ("" if "National" in category else "(주)") + term, True
    if category.startswith("Target-Date"):
        return "은퇴시점형(TDF)", False
    if category.startswith("Global") and category.endswith("Allocation"):
        return "글로벌 자산배분", False
    if category.endswith("Allocation") or category == "Multi-Asset Overlay":
        return "자산배분", False
    if "Money Market" in category:
        return "채권·머니마켓", True
    if re.search(r"Bond|Government|Debt|Fixed Income|Credit", category):
        return "채권·" + category, True
    return category, False


def us_area(name, category=None):
    """Investment-area fields for one US fund from its category, else from its name."""
    name, exposure = name or "", us_exposure(name, category)
    if category:
        area, bond = _category_label(category)
        source = CATEGORY_SOURCE
    else:
        bond = bool(_BOND_WORDS.search(name)) and not _NOT_BOND_WORDS.search(name)
        area = "채권" if bond else next((label for pattern, label in _NAME_AREAS if re.search(pattern, name, re.I)),
                                      exposure or UNKNOWN_AREA)
        source = NAME_SOURCE if area != UNKNOWN_AREA else None
    return {"investment_area": area, "investment_area_source": source, "bond_etf": bond, "exposure": exposure}


_KR_BONDS = (
    (r"KOFR|SOFR|CD금리|CD1년|CD91일|머니마켓|MMF|단기자금|단기통안|초단기", "초단기"), (r"전단채", "전단채"),
    (r"하이일드", "하이일드"), (r"물가", "물가연동"), (r"\d{2}-\d{2}|만기매칭|만기자동연장|\d+월자동연장", "만기형"),
    (r"미국(?:채|국채|.*국채)|미국달러.*채권", "미국채"), (r"일본.*국채", "일본국채"), (r"신흥국|브라질|인도|멕시코", "신흥국"),
    (r"국고채|국채|국공채", "국채"), (r"통안채", "통안채"), (r"회사채|크레딧", "회사채"),
    (r"금융채|은행채|특수채|공사채", "금융·특수채"), (r"단기", "단기"),
)
_KR_BOND_NAMES = re.compile(r"채권|국채|국고채|국공채|회사채|통안채|금융채|은행채|특수채|공사채|물가채|전단채|미국채|크레딧|"
                            r"단기자금|CD금리|CD1년|CD91일|MMF|머니마켓|KOFR|SOFR|하이일드|전환사채")


def kr_exposure(name):
    name = str(name or "")
    if "인버스" in name or "곱버스" in name:
        return "인버스"
    return "레버리지" if "레버리지" in name or re.search(r"(?<!\d)2X", name, re.I) else None


def kr_bond_area(name):
    """(label, is bond) for a Korean bond, mixed or retirement-date fund, else None.

    The provider files several equity funds as bond funds and the reverse, so only the
    fund's own name decides.
    """
    name = str(name or "")
    if "TDF" in name:
        return "은퇴시점형(TDF)", False
    bond = bool(_KR_BOND_NAMES.search(name))
    if re.search(r"혼합|TRF|자산배분|멀티에셋", name):
        return ("채권혼합", True) if bond else ("자산배분", False)
    if not bond:
        return None
    return "채권·" + next((label for pattern, label in _KR_BONDS if re.search(pattern, name)), "종합"), True
