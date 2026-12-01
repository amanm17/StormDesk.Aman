"""Trade weather corridors: exposure × hazard, weighted by real UN Comtrade values.

stress = 0.40 endpoint + 0.60 sqrt(exposure × hazard)

endpoint  mean of origin and destination country scores
exposure  the corridor's share of the importer's total goods imports (Comtrade), log-scaled so a
          25% share scores 100. A corridor nobody depends on cannot score high.
hazard    0.6 channel (the asset-class stress the goods are exposed to: energy -> commodities ...)
          + 0.4 bilateral politics (GDELT: 30-day article-weighted Goldstein score of the country
          pair against its own 180-day baseline, plus sanction/coercion events)
"""
from __future__ import annotations

import math

import pandas as pd

from .common import clamp, weather_label

CORRIDORS = [
    {"id": "ind-gbr-textiles", "from": "IND", "to": "GBR", "commodity": "Textiles and apparel", "commodity_class": "manufactures", "hs": "61,62,63",
     "rationale": "India's apparel and textile exports to the UK; relevant to small exporters."},
    {"id": "chn-usa-electronics", "from": "CHN", "to": "USA", "commodity": "Electronics and machinery", "commodity_class": "manufactures", "hs": "84,85",
     "rationale": "The largest manufactured-goods corridor; tariff and demand sensitive."},
    {"id": "sau-chn-crude", "from": "SAU", "to": "CHN", "commodity": "Crude oil", "commodity_class": "energy", "hs": "2709",
     "rationale": "Energy corridor sensitive to oil and shipping shocks."},
    {"id": "sau-ind-crude", "from": "SAU", "to": "IND", "commodity": "Crude oil", "commodity_class": "energy", "hs": "2709",
     "rationale": "India's oil-import exposure."},
    {"id": "rus-ind-crude", "from": "RUS", "to": "IND", "commodity": "Crude oil", "commodity_class": "energy", "hs": "2709",
     "rationale": "Discounted Russian crude into India; sanction sensitive."},
    {"id": "chl-chn-copper", "from": "CHL", "to": "CHN", "commodity": "Copper", "commodity_class": "metals", "hs": "74,2603",
     "rationale": "Copper corridor tied to China's industrial cycle."},
    {"id": "aus-chn-ironore", "from": "AUS", "to": "CHN", "commodity": "Iron ore", "commodity_class": "metals", "hs": "2601",
     "rationale": "China construction and steel demand."},
    {"id": "zaf-chn-metals", "from": "ZAF", "to": "CHN", "commodity": "Ores and precious metals", "commodity_class": "metals", "hs": "26,71",
     "rationale": "Mining exports with commodity-price sensitivity."},
    {"id": "nga-ind-crude", "from": "NGA", "to": "IND", "commodity": "Crude oil", "commodity_class": "energy", "hs": "2709",
     "rationale": "Oil corridor with FX and shipping sensitivity."},
    {"id": "vnm-usa-apparel", "from": "VNM", "to": "USA", "commodity": "Apparel and electronics", "commodity_class": "manufactures", "hs": "61,62,85",
     "rationale": "Manufacturing exports sensitive to US demand and tariffs."},
    {"id": "jpn-usa-autos", "from": "JPN", "to": "USA", "commodity": "Vehicles", "commodity_class": "manufactures", "hs": "87",
     "rationale": "Japan-US auto corridor."},
    {"id": "deu-usa-machinery", "from": "DEU", "to": "USA", "commodity": "Machinery and vehicles", "commodity_class": "manufactures", "hs": "84,87",
     "rationale": "Europe's largest export market for capital goods."},
    {"id": "are-ind-energy", "from": "ARE", "to": "IND", "commodity": "Oil, gas and gold", "commodity_class": "energy", "hs": "27,71",
     "rationale": "Gulf energy and gold flows into India."},
    {"id": "usa-gbr-financial", "from": "USA", "to": "GBR", "commodity": "Financial and business services", "commodity_class": "services", "hs": None,
     "rationale": "Goods-only data; dependency set to median"},
]

CHANNEL = {
    "energy": ["commodities"],
    "metals": ["commodities", "fx"],
    "manufactures": ["fx", "equities"],
    "services": ["liquidity", "credit"],
}


def comtrade_queries() -> list[dict]:
    return [{"id": c["id"], "reporter": c["to"], "partner": c["from"], "cmd": c["hs"]} for c in CORRIDORS if c["hs"]]


def bilateral(pairs: pd.DataFrame) -> dict[str, dict]:
    """Pair hazard 0-100: worse cooperation than usual and more coercion events score higher."""
    out = {}
    if pairs is None or pairs.empty:
        return out
    p = pairs[pairs["pair"] != "none"].copy()
    p["date"] = pd.to_datetime(p["date"])
    last = p["date"].max()
    for key, g in p.groupby("pair"):
        g = g.sort_values("date")
        recent = g[g["date"] > last - pd.Timedelta(days=30)]
        base = g[g["date"] <= last - pd.Timedelta(days=30)]
        if recent["events"].sum() < 20:
            continue
        gs = (recent["goldstein"] * recent["events"]).sum() / recent["events"].sum()
        coerce = recent["coercion"].sum() / recent["events"].sum() * 100
        if len(base) >= 30 and base["events"].sum() >= 60:
            mu = (base["goldstein"] * base["events"]).sum() / base["events"].sum()
            sd = base["goldstein"].std() or 1.0
            z = (mu - gs) / sd
            bc = base["coercion"].sum() / base["events"].sum() * 100
            score = clamp(50 + 15 * z + 2.0 * (coerce - bc))
            basis = "vs 180-day baseline"
        else:
            # Short history: absolute scale (Goldstein −10…+10; +3 is ordinary cooperation).
            score = clamp(50 + 8 * (1.5 - gs) + 2.0 * coerce)
            basis = "absolute (baseline building)"
        out[key] = {"score": round(score, 1), "goldstein_30d": round(float(gs), 2), "coercion_pct_30d": round(float(coerce), 1),
                    "events_30d": int(recent["events"].sum()), "basis": basis}
    return out


def build(countries: list[dict], cls_latest: dict, comtrade: dict, generated_at: str, pairs: pd.DataFrame | None = None) -> dict:
    by_iso = {c["iso3"]: c for c in countries}
    bil = bilateral(pairs)
    shares = sorted(v["share_of_reporter_imports"] for v in comtrade.values() if v.get("share_of_reporter_imports") is not None)
    median_share = shares[len(shares) // 2] if shares else 3.0
    rows = []
    for cor in CORRIDORS:
        o, d = by_iso.get(cor["from"]), by_iso.get(cor["to"])
        if not o or not d:
            continue
        chans = [cls_latest[k] for k in CHANNEL[cor["commodity_class"]] if cls_latest.get(k) is not None]
        channel = sum(chans) / len(chans) if chans else 50.0
        ct = comtrade.get(cor["id"])
        share = ct.get("share_of_reporter_imports") if ct else None
        exposure = clamp(100 * math.log1p(share if share is not None else median_share) / math.log1p(25))
        pk = "-".join(sorted((cor["from"], cor["to"])))
        b = bil.get(pk)
        hazard = 0.6 * channel + 0.4 * b["score"] if b else channel
        endpoint = 0.5 * o["stress"] + 0.5 * d["stress"]
        stress = 0.40 * endpoint + 0.60 * math.sqrt(exposure * hazard)
        conf = round(min(o["confidence"], d["confidence"]) * 0.5 + (90 if ct else 45) * 0.3 + (90 if b else 40) * 0.2)
        drivers = [f"Endpoints {endpoint:.0f} ({o['stress']:.0f} / {d['stress']:.0f})",
                   f"Channel {channel:.0f} ({', '.join(CHANNEL[cor['commodity_class']])})"]
        if b:
            drivers.append(f"Bilateral {b['score']:.0f} (Goldstein {b['goldstein_30d']:+.1f}, coercion {b['coercion_pct_30d']:.0f}% of {b['events_30d']} events, 30d)")
        if ct:
            drivers.append(f"${ct['value_usd'] / 1e9:,.1f}bn ({ct['year']}) · {share:.1f}% of {d['name']} imports")
        else:
            drivers.append("No goods value; median exposure")
        rows.append({
            **{k: cor[k] for k in ("id", "from", "to", "commodity", "commodity_class", "rationale")},
            "hs_codes": cor["hs"], "ok": True,
            "from_name": o["name"], "to_name": d["name"], "from_lat": o["lat"], "from_lng": o["lng"],
            "to_lat": d["lat"], "to_lng": d["lng"],
            "origin_stress": o["stress"], "destination_stress": d["stress"], "channel_stress": round(channel, 1),
            "bilateral": b, "exposure": round(exposure, 1), "hazard": round(hazard, 1),
            "dependency": round(exposure, 1), "trade_value_usd": ct["value_usd"] if ct else None,
            "trade_year": ct["year"] if ct else None, "share_of_importer_imports": round(share, 2) if share is not None else None,
            "stress": round(clamp(stress), 1), "weather": weather_label(stress), "confidence": conf,
            "drivers": drivers, "model": "0.40 endpoint + 0.60 √(exposure × hazard)",
        })
    rows.sort(key=lambda r: r["stress"], reverse=True)
    weights = [math.log10(1 + (r["trade_value_usd"] or 1e9) / 1e9) + 0.1 for r in rows]
    trade_score = sum(r["stress"] * w for r, w in zip(rows, weights)) / sum(weights) if rows else None
    return {
        "generated_at": generated_at,
        "source": "UN Comtrade public preview, GDELT 1.0 bilateral events, StormDesk country and asset-class scores",
        "note": "0.40 endpoint + 0.60 √(exposure × hazard)",
        "corridor_count": len(rows),
        "trade_score": round(trade_score, 1) if trade_score is not None else None,
        "corridors": rows,
    }
