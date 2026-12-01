"""Scoring engine v3: a CISS-style composite on free data.

Method (Hollo, Kremer & Lo Duca 2012, ECB WP 1426, adapted):

1. Each indicator is turned into one or two raw stress measures: the level of a spread or
   implied volatility; for prices, the drawdown from the 2-year high (CMAX) and realised
   volatility; for yields and major FX pairs, the size of the 20-day move and realised volatility.
2. Each measure is ranked against its own history up to that date (expanding empirical CDF,
   so no look-ahead). Indicator stress = mean of its measure ranks, 0-100.
3. Indicators average (by weight) into six core segments: funding, bonds, credit, equities,
   FX, commodities.
4. Segments aggregate as CISS_t = (w∘s_t)' C_t (w∘s_t), equal weights, where C_t is the EWMA
   correlation matrix of (s - 0.5) with λ = 0.93 per week (0.9856 per business day). When
   segments move together the index rises more than their average: that is the systemic part.
5. The headline is CISS_t's expanding percentile mapped to 0-100 so the weather bands mark
   calibrated percentiles: Clear < 50th, Cloudy 50-75th, Rain 75-90th, Storm Watch 90-95th,
   Severe Storm 95-99th, Hurricane > 99th.

P (level percentile), M (momentum z through the normal CDF) and V (volatility percentile) are
still computed for each indicator, for display and alerts; they no longer enter the score.
"""
from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd

from .common import clamp, weather_label
from .registry import ASSET_CLASSES, CORE_CLASSES, INDICATORS, SOURCE_RELIABILITY, Indicator

LAMBDA_DAILY = 0.93 ** (1 / 5)          # CISS λ = 0.93 on weekly data, same half-life on business days
PCT_KNOTS = [0, 50, 75, 90, 95, 99, 100]   # CISS percentile ...
SCORE_KNOTS = [0, 20, 40, 60, 75, 90, 100]  # ... mapped onto the weather-band scale
HYSTERESIS = 2.0                          # points past a band edge before the band changes
CMAX_WINDOW = {"d": 504, "w": 104}
_erf = np.vectorize(math.erf)


def norm_cdf(z):
    return 0.5 * (1.0 + _erf(np.asarray(z, dtype=float) / math.sqrt(2.0)))


def windows(ind: Indicator) -> dict:
    if ind.win:
        k, vol, W, mn = ind.win
        return {"k": k, "vol": vol, "W": W, "min": mn}
    if ind.freq == "w":
        return {"k": 4, "vol": 8, "W": 156, "min": 26}
    return {"k": 20, "vol": 20, "W": 756, "min": 120}


def rolling_pct(x: pd.Series, W: int, min_periods: int) -> pd.Series:
    return x.rolling(W, min_periods=min_periods).rank(pct=True) * 100.0


def expanding_pct(x: pd.Series, min_periods: int) -> pd.Series:
    return x.expanding(min_periods=min_periods).rank(pct=True) * 100.0


def changes(s: pd.Series, ind: Indicator, k: int) -> pd.Series:
    if ind.transform == "pct":
        return s.pct_change(k, fill_method=None) * 100.0
    return s.diff(k)


def measures(s: pd.Series, ind: Indicator) -> pd.DataFrame:
    """Raw stress measures for one indicator (higher = more stress), on its native frequency."""
    s = s.dropna()
    w = windows(ind)
    chg = changes(s, ind, w["k"])
    rvol = changes(s, ind, 1).rolling(w["vol"], min_periods=max(5, w["vol"] // 2)).std()
    if ind.transform == "diff":
        if ind.direction == "up":
            return pd.DataFrame({"level": s})
        if ind.direction == "down":
            return pd.DataFrame({"level": -s})
        return pd.DataFrame({"move": chg.abs(), "rvol": rvol})
    if ind.direction == "down":
        peak = s.rolling(CMAX_WINDOW[ind.freq], min_periods=20).max()
        return pd.DataFrame({"cmax": 1 - s / peak, "rvol": rvol})
    if ind.direction == "up":
        return pd.DataFrame({"rise": chg, "rvol": rvol})
    return pd.DataFrame({"move": chg.abs(), "rvol": rvol})


def indicator_stress(s: pd.Series, ind: Indicator) -> pd.Series:
    m = measures(s, ind)
    ranks = pd.DataFrame({c: expanding_pct(m[c], windows(ind)["min"]) for c in m})
    return ranks.mean(axis=1, skipna=True).where(ranks.notna().any(axis=1))


def components(s: pd.Series, ind: Indicator) -> pd.DataFrame:
    """Display fields: P, M, V, z and the level percentile (3-year rolling)."""
    s = s.dropna()
    w = windows(ind)
    chg = changes(s, ind, w["k"])
    daily = changes(s, ind, 1)
    if ind.direction == "abs":
        P = rolling_pct(chg.abs(), w["W"], w["min"])
    elif ind.direction == "up":
        P = rolling_pct(s, w["W"], w["min"])
    else:
        P = 100.0 - rolling_pct(s, w["W"], w["min"])
    mu = chg.rolling(w["W"], min_periods=w["min"]).mean()
    sd = chg.rolling(w["W"], min_periods=w["min"]).std()
    z = (chg - mu) / sd.replace(0, np.nan)
    if ind.direction == "up":
        M = norm_cdf(z) * 100
    elif ind.direction == "down":
        M = norm_cdf(-z) * 100
    else:
        M = (2 * norm_cdf(z.abs()) - 1) * 100
    M = pd.Series(M, index=s.index).where(z.notna())
    vol = daily.rolling(w["vol"], min_periods=max(5, w["vol"] // 2)).std()
    V = rolling_pct(vol, w["W"], w["min"])
    return pd.DataFrame({"value": s, "chg": chg, "daily": daily, "z": z, "P": P, "M": M, "V": V,
                         "level_pct": rolling_pct(s, w["W"], w["min"])})


SCORE_START = "2000-07-03"   # ranks need ~6 months of history before they mean anything
BURN_IN = 750                # business days of CISS before percentiles go fully recursive


def business_index(series: dict[str, pd.Series], start: str = SCORE_START) -> pd.DatetimeIndex:
    return pd.bdate_range(pd.Timestamp(start), pd.Timestamp(date.today()))


def align(x, idx: pd.DatetimeIndex, freq: str):
    limit = 8 if freq == "w" else 10
    return x.reindex(x.index.union(idx)).ffill(limit=limit).reindex(idx)


def class_scores(stress: pd.DataFrame, classes=None) -> pd.DataFrame:
    """Weighted mean of member indicators. Benchmark and outlook indicators are excluded."""
    out = {}
    for cls in (classes or ASSET_CLASSES):
        members = [i for i in INDICATORS if i.asset_class == cls and i.key in stress and i.role in ("core", "side")]
        if not members:
            continue
        w = pd.Series({i.key: i.weight for i in members})
        sub = stress[[i.key for i in members]]
        num = (sub * w).sum(axis=1, min_count=1)
        den = (sub.notna() * w).sum(axis=1).replace(0, np.nan)
        out[cls] = num / den
    return pd.DataFrame(out)


def ewma_correlations(seg: pd.DataFrame, lam: float = LAMBDA_DAILY) -> np.ndarray:
    """Recursive EWMA correlation of (s - 0.5), as in the CISS. Returns array (T, n, n)."""
    z = (seg / 100.0 - 0.5).to_numpy()
    T, n = z.shape
    filled = np.nan_to_num(z, nan=0.0)
    start = filled[: min(60, T)]
    cov = start.T @ start / max(1, len(start)) + np.eye(n) * 1e-4
    out = np.empty((T, n, n))
    for t in range(T):
        x = filled[t][:, None]
        cov = lam * cov + (1 - lam) * (x @ x.T)
        d = np.sqrt(np.clip(np.diag(cov), 1e-12, None))
        out[t] = np.clip(cov / np.outer(d, d), -1, 1)
    return out


def ciss(seg: pd.DataFrame, corr: np.ndarray | None = None) -> pd.DataFrame:
    """CISS_t = (w∘s)' C_t (w∘s) over the segments available at t, plus each segment's share."""
    corr = ewma_correlations(seg) if corr is None else corr
    S = (seg / 100.0).to_numpy()
    T, n = S.shape
    vals, avg_corr, contrib = np.full(T, np.nan), np.full(T, np.nan), np.full((T, n), np.nan)
    for t in range(T):
        ok = ~np.isnan(S[t])
        if ok.sum() < 3:
            continue
        w = np.where(ok, 1.0 / ok.sum(), 0.0)
        v = np.where(ok, w * np.nan_to_num(S[t]), 0.0)
        Cv = corr[t] @ v
        vals[t] = float(v @ Cv)
        contrib[t] = np.where(ok, v * Cv, np.nan)
        sub = corr[t][np.ix_(ok, ok)]
        avg_corr[t] = (sub.sum() - ok.sum()) / max(1, ok.sum() * (ok.sum() - 1))
    out = pd.DataFrame({"ciss": vals, "avg_corr": avg_corr}, index=seg.index)
    for j, c in enumerate(seg.columns):
        out[f"contrib_{c}"] = contrib[:, j]
    return out


def to_score(pct: pd.Series | np.ndarray) -> np.ndarray:
    return np.interp(np.asarray(pct, dtype=float), PCT_KNOTS, SCORE_KNOTS)


def from_score(score: float) -> float:
    return float(np.interp(score, SCORE_KNOTS, PCT_KNOTS))


BAND_EDGES = [20, 40, 60, 75, 90]


def band_index(x: float) -> int:
    return int(np.searchsorted(BAND_EDGES, x, side="right"))


def hysteresis_bands(score: pd.Series, margin: float = HYSTERESIS) -> pd.Series:
    """Weather label that only changes once the score is `margin` points past a band edge."""
    labels, cur = [], None
    names = ["Clear", "Cloudy", "Rain", "Storm Watch", "Severe Storm", "Hurricane"]
    for x in score.to_numpy():
        if np.isnan(x):
            labels.append(None)
            continue
        b = band_index(x)
        if cur is None or b == cur:
            cur = b
        elif b > cur and x >= BAND_EDGES[b - 1] + margin - 1e-9 or b > cur + 1:
            cur = b
        elif b < cur and x <= BAND_EDGES[b] - margin + 1e-9 or b < cur - 1:
            cur = b
        labels.append(names[cur])
    return pd.Series(labels, index=score.index)


def global_score(cls: pd.DataFrame, corr: np.ndarray | None = None, ref: pd.Series | None = None) -> pd.DataFrame:
    """Composite. `ref` is the CISS history used for percentiles (defaults to its own expanding history)."""
    seg = cls.reindex(columns=CORE_CLASSES)
    c = ciss(seg, corr)
    if ref is None:
        # Recursive percentile once BURN_IN days exist; before that, rank within the burn-in window.
        x = c["ciss"]
        pct = expanding_pct(x, BURN_IN)
        first = x.dropna().index[:BURN_IN]
        if len(first):
            burn = x.loc[first]
            pct.loc[first] = burn.rank(pct=True) * 100
    else:
        hist = ref.dropna().to_numpy()
        pct = pd.Series([(hist <= v).mean() * 100 if not np.isnan(v) else np.nan for v in c["ciss"]], index=c.index)
    c["ciss_pct"] = pct
    c["global"] = to_score(pct)
    c["breadth"] = (seg >= 61).sum(axis=1) / seg.notna().sum(axis=1).replace(0, np.nan)
    ind_only = ciss(seg, np.repeat(np.eye(len(CORE_CLASSES))[None], len(seg), axis=0))["ciss"]
    c["systemic_share"] = (1 - ind_only / c["ciss"]).clip(-1, 1)
    return c


def freshness_score(last_obs: pd.Timestamp | None, freq: str) -> tuple[float, int | None]:
    if last_obs is None or pd.isna(last_obs):
        return 0.0, None
    age = (pd.Timestamp(date.today()) - pd.Timestamp(last_obs).normalize()).days
    ok, dead = (10, 35) if freq == "w" else (4, 21)
    if age <= ok:
        return 100.0, age
    return float(max(0.0, 100.0 * (1 - (age - ok) / (dead - ok)))), age


def indicator_confidence(ind: Indicator, s: pd.Series, fetch_state: str) -> dict:
    s = s.dropna()
    fresh, age = freshness_score(s.index.max() if not s.empty else None, ind.freq)
    reliability = SOURCE_RELIABILITY.get(ind.source, 70)
    need = windows(ind)["W"]
    completeness = min(1.0, len(s) / need) * 100 if len(s) else 0.0
    stability = {"live": 100.0, "cached": 50.0}.get(fetch_state, 0.0)
    conf = 0.40 * fresh + 0.25 * reliability + 0.20 * completeness + 0.15 * stability
    return {"confidence": round(conf), "freshness": round(fresh), "age_days": age,
            "reliability": reliability, "completeness": round(completeness), "fetch": fetch_state}


def run(series: dict[str, pd.Series], fetch_state: dict[str, str]) -> dict:
    """Score everything. Returns frames and per-indicator detail."""
    idx = business_index(series)
    stress_cols, comps = {}, {}
    for ind in INDICATORS:
        s = series.get(ind.key)
        if s is None or s.dropna().empty:
            continue
        stress_cols[ind.key] = align(indicator_stress(s, ind), idx, ind.freq)
        comps[ind.key] = components(s, ind)
    stress = pd.DataFrame(stress_cols, index=idx)
    cls = class_scores(stress)
    glob = global_score(cls)
    glob["band"] = hysteresis_bands(glob["global"])
    corr = pd.DataFrame({"avg_abs_corr": glob["avg_corr"], "C": expanding_pct(glob["avg_corr"], 250)})

    detail = {}
    for ind in INDICATORS:
        if ind.key not in comps:
            detail[ind.key] = {"key": ind.key, "available": False}
            continue
        raw = series[ind.key].dropna()
        c = comps[ind.key].iloc[-1]
        conf = indicator_confidence(ind, raw, fetch_state.get(ind.key, "failed"))
        row = stress[ind.key]
        detail[ind.key] = {
            "key": ind.key, "available": True, "role": ind.role, "date": raw.index.max().strftime("%Y-%m-%d"),
            "value": float(raw.iloc[-1]),
            "change_1d": _f(c["daily"]), "change_20d": _f(c["chg"]), "z": _f(c["z"]),
            "P": _f(c["P"]), "M": _f(c["M"]), "V": _f(c["V"]), "C": _f(corr["C"].iloc[-1]), "N": None,
            "level_percentile": _f(c["level_pct"]),
            "stress": _f(row.dropna().iloc[-1]) if row.notna().any() else None,
            "stress_5d_ago": _f(row.iloc[-6]) if len(row) > 6 else None,
            **conf,
        }
    return {"index": idx, "components": comps, "stress": stress, "classes": cls, "global": glob,
            "correlation": corr, "news_context": None, "detail": detail}


def class_confidence(detail: dict) -> dict:
    out = {}
    for cls in ASSET_CLASSES:
        members = [i for i in INDICATORS if i.asset_class == cls and i.role in ("core", "side")
                   and detail.get(i.key, {}).get("available")]
        if not members:
            continue
        tw = sum(i.weight for i in members)
        out[cls] = round(sum(detail[i.key]["confidence"] * i.weight for i in members) / tw)
    return out


def stress_with_values(series: dict[str, pd.Series], new_values: dict[str, float]) -> dict[str, float]:
    """Indicator stress today if each key's latest value were replaced by new_values[key]."""
    out = {}
    for key, value in new_values.items():
        ind = next((i for i in INDICATORS if i.key == key), None)
        s = series.get(key)
        if ind is None or s is None or s.dropna().empty:
            continue
        s = s.dropna().copy()
        s = pd.concat([s, pd.Series([value], index=[s.index[-1] + pd.Timedelta(days=1)])])
        m = measures(s, ind)
        ranks = [(m[c].iloc[:-1].dropna() <= m[c].iloc[-1]).mean() * 100 for c in m if not pd.isna(m[c].iloc[-1])]
        if ranks:
            out[key] = float(np.mean(ranks))
    return out


EPISODES = {  # peak-stress windows widely recorded in market data; used only to report the backtest
    "Lehman, 2008": ("2008-09-15", "2008-11-28"), "Euro crisis, 2011": ("2011-08-01", "2011-10-14"),
    "China devaluation, 2015": ("2015-08-17", "2015-09-30"), "Oil and credit, early 2016": ("2016-01-04", "2016-02-29"),
    "Covid, 2020": ("2020-02-24", "2020-04-30"), "Rate shock, 2022": ("2022-06-01", "2022-10-31"),
    "US regional banks, 2023": ("2023-03-08", "2023-03-31"), "Yen carry unwind, 2024": ("2024-08-01", "2024-08-16"),
    "Tariff shock, 2025": ("2025-04-02", "2025-04-30"),
}


def validate(glob: pd.DataFrame, series: dict[str, pd.Series]) -> dict:
    """Agreement with the published STLFSI4 and NFCI (not inputs) and peak scores in known episodes."""
    wk = glob["global"].resample("W-FRI").last()
    out = {"benchmarks": {}, "episodes": []}
    for key, name in (("stlfsi", "St. Louis Fed STLFSI4"), ("nfci", "Chicago Fed NFCI")):
        b = series.get(key)
        if b is None or b.dropna().empty:
            continue
        j = pd.concat([wk, b.dropna().resample("W-FRI").last()], axis=1, sort=True).dropna()
        j = j[j.index >= "2003-01-01"]
        if len(j) > 100:
            out["benchmarks"][key] = {"name": name, "weeks": len(j), "since": j.index[0].strftime("%Y-%m-%d"),
                                      "pearson": round(float(j.corr().iloc[0, 1]), 3),
                                      "spearman": round(float(j.corr("spearman").iloc[0, 1]), 3)}
    for label, (a, b) in EPISODES.items():
        w = glob["global"].loc[a:b].dropna()
        if not w.empty:
            out["episodes"].append({"label": label, "start": a, "end": b, "peak": round(float(w.max()), 1),
                                    "peak_date": w.idxmax().strftime("%Y-%m-%d"),
                                    "band": glob["band"].loc[w.idxmax()]})
    calm = glob["global"].dropna()
    out["share_of_days"] = {k: round(float(v) * 100, 1) for k, v in glob["band"].value_counts(normalize=True).items()}
    out["median_score"] = round(float(calm.median()), 1)
    return out


def _f(x):
    try:
        x = float(x)
        return None if math.isnan(x) else round(x, 3)
    except (TypeError, ValueError):
        return None


__all__ = ["run", "class_confidence", "stress_with_values", "weather_label", "clamp"]
