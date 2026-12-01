"""Country weather: IMF/Fitch-style vulnerability blocks + fast market and news signals.

Fundamentals (slow): four blocks, as in the IMF Vulnerability Exercise and the rating agencies.
  external  reserves cover, short-term debt / reserves, current account + FDI, debt service / exports,
            external debt / GNI
  fiscal    government debt, fiscal balance, interest / revenue
  credit    BIS credit-to-GDP gap (Basel III buffer guide; ~44 economies)
  macro     inflation, growth
  Each indicator scores 50% on a logistic curve around a published critical value and 50% on its
  rank across countries. Data older than a year counts for less (half-life two years). Blocks
  combine as a quadratic mean, so one acute block is not averaged away. Strong institutions
  (World Bank government effectiveness) and reserve-currency issuers score lower.

Fast: own-currency stress (CISS-style ranks of the FX rate vs USD), market exposure channels,
GDELT country news.

stress = 0.55 fundamentals + 0.30 fast + 0.15 (fundamentals × fast / 100)
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from .common import PUBLIC_DATA, clamp, read_json, weather_label
from .registry import Indicator
from datetime import date

from .scoring import indicator_stress

EURO = {"AUT", "BEL", "HRV", "CYP", "EST", "FIN", "FRA", "DEU", "GRC", "IRL", "ITA", "LVA", "LTU", "LUX", "MLT",
        "NLD", "PRT", "SVK", "SVN", "ESP", "MCO", "SMR", "VAT", "AND", "MNE", "XKX"}
CCY = {"AUS": "AUD", "BGR": "BGN", "BRA": "BRL", "CAN": "CAD", "CHE": "CHF", "LIE": "CHF", "CHN": "CNY",
       "CZE": "CZK", "DNK": "DKK", "GRL": "DKK", "FRO": "DKK", "GBR": "GBP", "HKG": "HKD", "HUN": "HUF",
       "IDN": "IDR", "ISR": "ILS", "IND": "INR", "BTN": "INR", "ISL": "ISK", "JPN": "JPY", "KOR": "KRW",
       "MEX": "MXN", "MYS": "MYR", "NOR": "NOK", "NZL": "NZD", "PHL": "PHP", "POL": "PLN", "ROU": "RON",
       "SWE": "SEK", "SGP": "SGD", "THA": "THB", "TUR": "TRY", "ZAF": "ZAR", "LSO": "ZAR", "NAM": "ZAR",
       **{iso: "EUR" for iso in EURO}}

DM = {"USA", "GBR", "CAN", "AUS", "NZL", "JPN", "CHE", "NOR", "SWE", "DNK", "DEU", "FRA", "NLD", "BEL", "AUT",
      "FIN", "IRL", "ESP", "ITA", "PRT", "SGP", "KOR", "ISR", "LUX", "ISL", "HKG"}
USD_DEBT = {"ARG", "TUR", "EGY", "PAK", "LKA", "GHA", "KEN", "NGA", "ZAF", "IDN", "PHL", "VNM", "BGD", "IND",
            "MEX", "BRA", "COL", "CHL", "PER", "UKR", "ZMB", "ETH", "ECU", "SLV", "TUN", "MNG", "LAO"}
OIL_IMPORT = {"IND", "CHN", "JPN", "KOR", "PAK", "BGD", "LKA", "NPL", "PHL", "THA", "TUR", "MAR", "ZAF", "EGY",
              "JOR", "LBN", "KEN", "ETH", "DEU", "FRA", "ITA", "ESP", "GBR", "TWN", "SGP", "UKR"}
OIL_EXPORT = {"SAU", "ARE", "QAT", "KWT", "IRQ", "IRN", "OMN", "BHR", "RUS", "NOR", "NGA", "AGO", "DZA", "LBY",
              "VEN", "KAZ", "AZE"}
FOOD_IMPORT = {"EGY", "LBN", "JOR", "YEM", "SOM", "ETH", "KEN", "BGD", "PAK", "NPL", "LKA", "TUN", "MAR", "NGA",
               "SDN", "HTI"}
CRYPTO = {"SLV", "NGA", "KEN", "TUR", "ARG", "VEN", "UKR", "PHL", "VNM", "IND"}

FX_IND = Indicator("fx_country", "Currency vs USD", "frankfurter", "", None, "up", "pct", "rate")
EXCLUDE_CCY_SELF = {"USA"}


# label: (block, critical value, logistic scale, higher_is_worse, display)
VULN = {
    "reserves_months": ("external", 3.0, 1.5, False, "Reserves {:.1f} months of imports"),
    "st_debt_reserves": ("external", 100.0, 40.0, True, "Short-term debt {:.0f}% of reserves"),
    "ca_fdi": ("external", -4.0, 3.0, False, "Current account + FDI {:+.1f}% of GDP"),
    "debt_service_exports": ("external", 25.0, 10.0, True, "Debt service {:.0f}% of exports"),
    "external_debt_gni": ("external", 60.0, 25.0, True, "External debt {:.0f}% of GNI"),
    "gov_debt_gdp": ("fiscal", 70.0, 25.0, True, "Government debt {:.0f}% of GDP"),
    "fiscal_balance_gdp": ("fiscal", -5.0, 2.5, False, "Fiscal balance {:+.1f}% of GDP"),
    "interest_revenue": ("fiscal", 15.0, 6.0, True, "Interest {:.0f}% of revenue"),
    "credit_gap": ("credit", 10.0, 5.0, True, "Credit-to-GDP gap {:+.1f}pp"),
    "inflation": ("macro", 10.0, 5.0, True, "Inflation {:.1f}%"),
    "gdp_growth": ("macro", 0.0, 2.0, False, "GDP growth {:.1f}%"),
}
RESERVE_CCY = {"USA", "JPN", "GBR", "CHE"} | EURO


def _val(wb: dict, k: str):
    v = (wb.get(k) or {}).get("value")
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _age_weight(year) -> float:
    try:
        y = int(str(year)[:4])
    except (TypeError, ValueError):
        return 0.5
    age = max(0, date.today().year - y - 1)
    return 0.5 ** (age / 2.0)


def _derived(wb: dict) -> dict:
    wb = dict(wb)
    ca, fdi = _val(wb, "current_account"), _val(wb, "fdi_gdp")
    if ca is not None:
        wb["ca_fdi"] = {"value": ca + (fdi or 0.0), "year": (wb.get("current_account") or {}).get("year")}
    return wb


def vulnerability(all_wb: dict[str, dict]) -> dict[str, dict]:
    """Fundamentals score per country, with block scores and the drivers behind them."""
    data = {iso: _derived(v) for iso, v in all_wb.items()}
    ranks = {}
    for k, (_, _, _, worse, _) in VULN.items():
        vals = pd.Series({iso: _val(v, k) for iso, v in data.items()}).dropna()
        if len(vals) >= 10:
            r = vals.rank(pct=True) * 100
            ranks[k] = r if worse else 100 - r
    out = {}
    for iso, wb in data.items():
        blocks: dict[str, list[tuple[float, float]]] = {}
        drivers = []
        for k, (block, crit, scale, worse, fmt) in VULN.items():
            v = _val(wb, k)
            if v is None:
                continue
            x = (v - crit) / scale if worse else (crit - v) / scale
            logistic = 100 / (1 + math.exp(-x))
            rank = ranks.get(k, pd.Series(dtype=float)).get(iso)
            score = logistic if rank is None or pd.isna(rank) else 0.5 * logistic + 0.5 * float(rank)
            blocks.setdefault(block, []).append((score, _age_weight((wb.get(k) or {}).get("year"))))
            yr = (wb.get(k) or {}).get("year")
            drivers.append((score, fmt.format(v) + (f" ({yr})" if yr else "")))
        bscores = {b: sum(s * w for s, w in xs) / sum(w for _, w in xs) for b, xs in blocks.items() if sum(w for _, w in xs) > 0}
        if not bscores:
            continue
        fund = math.sqrt(sum(v ** 2 for v in bscores.values()) / len(bscores))
        adj = 0.0
        ge = _val(wb, "governance")
        if ge is not None:
            adj -= clamp(ge * 5, -10, 10)
        if iso in RESERVE_CCY:
            adj -= 10
        out[iso] = {"score": clamp(fund + adj), "blocks": {b: round(v, 1) for b, v in bscores.items()},
                    "n": sum(len(x) for x in blocks.values()), "governance": ge,
                    "drivers": [t for _, t in sorted(drivers, key=lambda d: -d[0])]}
    return out


def currency_stress(fx_all: dict[str, pd.Series]) -> dict[str, float]:
    out = {}
    for ccy, s in fx_all.items():
        if s is None or s.dropna().shape[0] < 200:
            continue
        v = indicator_stress(s, FX_IND).dropna()
        if not v.empty:
            out[ccy] = float(v.iloc[-1])
    return out


def news_stress(g: pd.DataFrame) -> dict[str, dict]:
    out = {}
    if g.empty:
        return out
    g = g.copy()
    g["date"] = pd.to_datetime(g["date"])
    last = g["date"].max()
    for iso, grp in g.groupby("iso3"):
        grp = grp.sort_values("date")
        if len(grp) < 30:
            continue
        recent = grp[grp["date"] > last - pd.Timedelta(days=7)]
        if len(recent) < 4:
            continue
        hist = grp[grp["date"] <= last - pd.Timedelta(days=7)]
        tz = (recent["tone"].mean() - hist["tone"].mean()) / (hist["tone"].std() or 1)
        cz = (recent["conflict"].mean() - hist["conflict"].mean()) / (hist["conflict"].std() or 1)
        score = clamp(50 + 15 * (-tz + cz))
        out[iso] = {"score": round(score, 1), "tone_7d": round(recent["tone"].mean(), 2),
                    "conflict_7d": round(recent["conflict"].mean(), 1), "events_7d": int(recent["events"].sum())}
    return out


def exposure(iso: str, cls: dict) -> tuple[float, list[str]]:
    picks, why = [], []
    def add(k, text):
        if cls.get(k) is not None:
            picks.append(cls[k]); why.append(text)
    if iso in OIL_IMPORT:
        add("commodities", "oil importer")
    if iso in FOOD_IMPORT:
        add("commodities", "food importer")
    if iso in USD_DEBT:
        add("liquidity", "USD debt"); add("fx", "USD debt")
    if iso in CRYPTO:
        add("crypto", "crypto adoption")
    if iso in OIL_EXPORT:
        add("liquidity", "oil exporter")
    if iso in DM:
        add("bonds", "DM rates"); add("equities", "DM equities")
    elif not picks:
        add("fx", "EM FX")
    if not picks:
        return cls.get("global", 50.0), ["global"]
    return float(np.mean(picks)), sorted(set(why))


def build(wb_values: dict, cls_latest: dict, fx_all: dict, gdelt_countries: pd.DataFrame, generated_at: str) -> dict:
    coords = read_json(PUBLIC_DATA / "country_coordinates.json", {}).get("countries", [])
    fx_scores = currency_stress(fx_all)
    news = news_stress(gdelt_countries)
    vuln = vulnerability(wb_values)
    region_fx: dict[str, list[float]] = {}
    for c in coords:
        ccy = CCY.get(c["iso3"])
        if ccy in fx_scores and c["iso3"] not in DM:
            region_fx.setdefault(c.get("subregion") or c.get("region"), []).append(fx_scores[ccy])

    out = []
    g_now = cls_latest.get("global", 50.0)
    for c in coords:
        iso = c["iso3"]
        wb = wb_values.get(iso, {})
        v = vuln.get(iso)
        s_fund = v["score"] if v and v["n"] >= 4 else None
        s_exp, exp_why = exposure(iso, cls_latest)
        ccy = CCY.get(iso)
        if ccy in fx_scores:
            s_fx, fx_note = fx_scores[ccy], f"{ccy}"
        elif region_fx.get(c.get("subregion") or c.get("region")):
            s_fx, fx_note = float(np.mean(region_fx[c.get("subregion") or c.get("region")])), "regional avg"
        elif iso in EXCLUDE_CCY_SELF:
            s_fx, fx_note = None, None
        else:
            s_fx, fx_note = cls_latest.get("fx"), "global FX"
        s_news = news.get(iso, {}).get("score")
        fast_parts = {"currency": (s_fx, 0.45), "exposure": (s_exp, 0.35), "news": (s_news, 0.20)}
        fh = {k: x for k, x in fast_parts.items() if x[0] is not None}
        fast = sum(a * w for a, w in fh.values()) / sum(w for _, w in fh.values()) if fh else g_now
        thin = s_fund is None
        if thin:
            # Without fundamentals the score is mostly the global backdrop: pull it toward the
            # global reading and flag it, rather than ranking a data gap as a storm.
            stress = 0.5 * fast + 0.5 * g_now
        else:
            stress = 0.55 * s_fund + 0.30 * fast + 0.15 * s_fund * fast / 100
        n = v["n"] if v else 0
        conf = round(0.6 * (30 + 65 * min(n, 9) / 9) + 0.4 * (100 * len(fh) / 3))
        if thin:
            conf = min(conf, 45)
        drivers = []
        if v:
            drivers += v["drivers"][:4]
        if s_fx is not None:
            drivers.append(f"Currency {s_fx:.0f} ({fx_note})")
        drivers.append(f"Exposure {s_exp:.0f} ({', '.join(exp_why)})")
        if s_news is not None:
            nn = news[iso]
            drivers.append(f"News {s_news:.0f} (7d tone {nn['tone_7d']}, conflict {nn['conflict_7d']}%)")
        out.append({
            **{k: c.get(k) for k in ("iso2", "iso3", "name", "capital", "lat", "lng", "region", "subregion", "population", "flag")},
            "stress": round(clamp(stress), 1), "weather": weather_label(stress), "confidence": conf,
            "confidence_label": "High" if conf >= 75 else "Medium" if conf >= 55 else "Low",
            "components": {"fundamentals": round(s_fund, 1) if s_fund is not None else None, "fast": round(fast, 1),
                           "currency": round(s_fx, 1) if s_fx is not None else None, "exposure": round(s_exp, 1),
                           "news": s_news, **({f"block_{b}": x for b, x in v["blocks"].items()} if v else {})},
            "data_quality": "thin" if thin else "ok",
            "currency": ccy, "news": news.get(iso), "drivers": drivers[:9],
            "source": "IMF WEO + World Bank + BIS + Frankfurter + GDELT",
            "status": "fundamentals + market + news",
            "indicators": wb,
        })
    return {
        "generated_at": generated_at,
        "source": "IMF WEO (DataMapper), World Bank WDI/IDS/WGI, BIS credit gap, Frankfurter (ECB), GDELT 1.0",
        "count": len(out),
        "note": "0.55 fundamentals + 0.30 fast signals + 0.15 interaction",
        "weights": {"fundamentals": 0.55, "fast": 0.30, "interaction": 0.15},
        "countries": out,
    }
