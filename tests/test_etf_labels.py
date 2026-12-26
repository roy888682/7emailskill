"""Every bond, leveraged and inverse ETF must say so in its short area label."""
import unittest

from src.email_layout import brief_investment_text
from src.etf_labels import NAME_SOURCE, UNKNOWN_AREA, kr_bond_area, kr_exposure, us_area, us_exposure


class UsLabelTests(unittest.TestCase):
    def test_category_decides_the_area_and_marks_every_bond_fund(self):
        for category, area, bond in (("Large Blend", "미국 대형 혼합", False), ("Ultrashort Bond", "채권·초단기", True),
                                     ("Muni National Interm", "채권·지방채 중기", True), ("Muni California Long", "채권·지방채(주) 장기", True),
                                     ("Target-Date 2045", "은퇴시점형(TDF)", False), ("Moderate Allocation", "자산배분", False),
                                     ("Prime Money Market", "채권·머니마켓", True), ("Some New Bond Type", "채권·Some New Bond Type", True),
                                     ("Unseen Equity Category", "Unseen Equity Category", False)):
            with self.subTest(category=category):
                result = us_area("Example ETF", category)
                self.assertEqual((result["investment_area"], result["bond_etf"]), (area, bond))

    def test_without_a_category_only_the_fund_name_is_used(self):
        for name, area, bond in (("Vanguard Short-Term Treasury ETF", "채권", True), ("AAA CLO ETF", "채권", True),
                                 ("Example High Yield Dividend Equity ETF", "배당주", False), ("KraneShares California Carbon Credit ETF", UNKNOWN_AREA, False),
                                 ("iShares Bitcoin Trust ETF", "가상자산", False), ("SPDR Gold Shares", "금", False),
                                 ("Goldman Sachs Something ETF", UNKNOWN_AREA, False), ("Global X Example ETF", UNKNOWN_AREA, False),
                                 ("Example Global Equity ETF", "해외", False), ("TIME Nasdaq Active ETF", UNKNOWN_AREA, False)):
            with self.subTest(name=name):
                result = us_area(name)
                self.assertEqual((result["investment_area"], result["bond_etf"]), (area, bond))
                self.assertEqual(result["investment_area_source"], None if area == UNKNOWN_AREA else NAME_SOURCE)

    def test_leveraged_and_inverse_funds_are_recognized_without_false_alarms(self):
        for name, category, exposure in (
                ("Direxion Daily Semiconductor Bull 3X Shares", "Trading--Leveraged Equity", "레버리지"),
                ("ProShares UltraPro Short QQQ", "Trading--Inverse Equity", "인버스"), ("Tradr 1.5X Short NVDA Daily ETF", None, "인버스"),
                ("T-Rex 2X Long Tesla Daily Target ETF", None, "레버리지"), ("Direxion Daily 20+ Year Treasury Bear 3X Shares", None, "인버스"),
                ("ProShares UltraShort Bloomberg Crude Oil", "Trading--Inverse Commodities", "인버스"),
                ("JPMorgan Ultra-Short Income ETF", "Ultrashort Bond", None), ("iShares Short Treasury Bond ETF", None, None),
                ("Roundhill Bull Market Fund", "Large Growth", None), ("GraniteShares 1x Something", None, None),
                ("Vanguard S&P 500 ETF", "Large Blend", None)):
            with self.subTest(name=name):
                self.assertEqual(us_exposure(name, category), exposure)

    def test_short_label_always_shows_bonds_and_daily_multiples(self):
        for name, category, label in (("20+ Year Treasury Bull 3X", "Trading--Leveraged Debt", "채권·국채·레버리지"),
                                      ("Example 2X Long Gold Daily ETF", "Trading--Leveraged Commodities", "원자재·레버리지"),
                                      ("Example 3X Bull ETF", "Trading--Leveraged Equity", "레버리지"),
                                      ("Example Core Bond ETF", "Intermediate Core Bond", "채권·종합 중기")):
            with self.subTest(name=name):
                area = us_area(name, category)
                row = {"asset_type": "ETF", "ticker": "ABCD", "market": "US", "name": name, **area,
                       "area_text": area["investment_area"] if area["bond_etf"] else None}
                shown = brief_investment_text(row)
                self.assertTrue(shown.endswith(label.rsplit("·", 1)[-1]), shown)
                if area["bond_etf"]:
                    self.assertEqual(shown, label)


class KoreanLabelTests(unittest.TestCase):
    def test_fund_name_decides_bond_mixed_and_retirement_labels(self):
        for name, expected in (("KODEX 국고채3년", ("채권·국채", True)), ("TIGER 미국채10년선물", ("채권·미국채", True)),
                               ("KODEX CD금리액티브(합성)", ("채권·초단기", True)), ("RISE 단기통안채", ("채권·초단기", True)), ("PLUS 통안채1년", ("채권·통안채", True)),
                               ("ACE 26-12 회사채(AA-이상)액티브", ("채권·만기형", True)), ("KODEX 종합채권(AA-이상)액티브", ("채권·종합", True)),
                               ("TIGER 미국나스닥100채권혼합Fn", ("채권혼합", True)), ("KODEX TDF2050액티브", ("은퇴시점형(TDF)", False)),
                               ("KODEX 멀티에셋하이인컴(H)", ("자산배분", False)), ("KODEX 200", None), ("TIGER 반도체", None),
                               ("BNK금융지주", None)):
            with self.subTest(name=name):
                self.assertEqual(kr_bond_area(name), expected)

    def test_exposure(self):
        for name, expected in (("KODEX 200선물인버스2X", "인버스"), ("KODEX 레버리지", "레버리지"),
                               ("TIGER 미국나스닥100", None), ("ACE 미국반도체2X(합성)", "레버리지"), (None, None)):
            with self.subTest(name=name):
                self.assertEqual(kr_exposure(name), expected)


if __name__ == "__main__":
    unittest.main()
