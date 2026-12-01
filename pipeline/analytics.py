"""Forecasts, regimes, alerts and scenarios on top of the CISS-style index.

Forecast   Direct h-step quantile ensemble on the logit of the score (no change + OLS + quantile
           regression), bands corrected by conformalised quantile regression (Romano et al. 2019)
           on a rolling-origin backtest. Scored with pinball loss, band coverage and a
           Diebold-Mariano test against no change.
Regime     3-state Markov-switching model of the weekly CISS level (Hamilton 1989; as in Hollo,
           Kremer & Lo Duca 2012): switching mean and variance, persistence through the transition
           matrix. Only filtered probabilities are used, so a past label never uses later data.
           Rule labels describe what is driving it.
Alerts     Hysteresis bands, persistence (3 of the last 5 days) and a probability-of-storm alert.
Scenarios  A shock to one market moves the others by their estimated co-movement
           (E[x_u | x_s] = mu_u + S_us S_ss^-1 (x_s - mu_s)), under normal and stressed covariance;
           historical episodes replayed on today's levels.
"""
from __future__ import annotations

import json
import math
import warnings

import numpy as np
import pandas as pd

from .common import CACHE_DIR, weather_label
from .registry import ASSET_CLASSES, BY_KEY, CORE_CLASSES, INDICATORS
from .scoring import (class_scores, ewma_correlations, global_score, hysteresis_bands,
                      stress_with_values)

HORIZONS = {"1w": 5, "2w": 10, "1m": 20}
QUANTILES = [0.1, 0.25, 0.5, 0.75, 0.9]
BAND = (0.1, 0.9)          # the 80% band shown
BACKTEST_START = "2018-01-01"
STORM = 61                 # Storm Watch threshold on the score scale


def ordinal(n: float) -> str:
    n = int(round(n))
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


# ── Forecast ──────────────────────────────────────────────────────────────────

def _logit(x):
    p = np.clip(np.asarray(x, dtype=float) / 100.0, 0.005, 0.995)
    return np.log(p / (1 - p))


def _inv(z):
    return 100.0 / (1.0 + np.exp(-np.asarray(z, dtype=float)))


def _design(L: np.ndarray) -> np.ndarray:
    n = len(L)
    d5 = np.full(n, np.nan)
    d20 = np.full(n, np.nan)
    d5[5:] = L[5:] - L[:-5]
    d20[20:] = L[20:] - L[:-20]
    return np.column_stack([np.ones(n), L, d5, d20])


class _Model:
    """Fitted on data up to an origin; predicts quantiles of the h-step change in logit."""

    def __init__(self, L: np.ndarray, h: int, window: int = 2500):
        from statsmodels.regression.quantile_regression import QuantReg
        X = _design(L)
        y = np.full(len(L), np.nan)
        y[:-h] = L[h:] - L[:-h]
        ok = ~np.isnan(X).any(axis=1) & ~np.isnan(y)
        X, y = X[ok][-window:], y[ok][-window:]
        self.ok = len(y) >= 250
        if not self.ok:
            return
        self.naive_q = np.quantile(y[-1500:], QUANTILES)
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        self.ols_beta = beta
        self.ols_resid_q = np.quantile(y - X @ beta, QUANTILES)
        self.qr = []
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for q in QUANTILES:
                try:
                    self.qr.append(QuantReg(y, X).fit(q=q, max_iter=2000).params)
                except Exception:
                    self.qr.append(None)

    def predict(self, x: np.ndarray) -> np.ndarray:
        naive = self.naive_q
        ols = x @ self.ols_beta + self.ols_resid_q
        qr = np.array([x @ b if b is not None else o for b, o in zip(self.qr, ols)])
        ens = np.sort((naive + ols + qr) / 3.0)
        return ens


def _pinball(y: float, qs: np.ndarray) -> float:
    return float(np.mean([max(q * (y - v), (q - 1) * (y - v)) for q, v in zip(QUANTILES, qs)]))


def _dm(d: np.ndarray, h: int) -> tuple[float, float]:
    """Diebold-Mariano on loss differential d (model - naive), HAC variance with h-1 lags."""
    d = d[~np.isnan(d)]
    n = len(d)
    if n < 30:
        return float("nan"), float("nan")
    mean = d.mean()
    gamma = [np.mean((d[k:] - mean) * (d[:n - k] - mean)) for k in range(h)]
    var = (gamma[0] + 2 * sum((1 - k / h) * gamma[k] for k in range(1, h))) / n
    if var <= 0:
        return float("nan"), float("nan")
    stat = mean / math.sqrt(var)
    p = math.erfc(abs(stat) / math.sqrt(2))
    return stat, p


def forecast_series(s: pd.Series, backtest: bool = True, refit_every: int = 60) -> dict:
    s = s.dropna()
    if len(s) < 400:
        return {"available": False}
    L = _logit(s.to_numpy())
    X = _design(L)
    cur = float(s.iloc[-1])
    out = {"available": True, "current": round(cur, 1),
           "method": "Quantile ensemble (no change, OLS, quantile regression) on the logit score, conformal bands"}
    pos_bt = np.searchsorted(s.index.values, np.datetime64(BACKTEST_START))
    for name, h in HORIZONS.items():
        model = _Model(L, h)
        if not model.ok:
            continue
        q = L[-1] + model.predict(X[-1])
        correction = 0.0
        bt = None
        if backtest:
            rows, fitted, last_fit = [], None, -10 ** 9
            for t in range(max(pos_bt, 300), len(L) - h, 5):
                if t - last_fit >= refit_every or fitted is None:
                    fitted, last_fit = _Model(L[: t - h + 1], h), t   # trained only on outcomes known at t
                if not fitted.ok or np.isnan(X[t]).any():
                    continue
                qt = L[t] + fitted.predict(X[t])
                rows.append((s.index[t], L[t], L[t + h], qt, fitted.naive_q + L[t]))
            if rows:
                lo_i, hi_i = QUANTILES.index(BAND[0]), QUANTILES.index(BAND[1])
                y = np.array([r[2] for r in rows])
                qm = np.array([r[3] for r in rows])
                qn = np.array([r[4] for r in rows])
                # Conformalised quantile regression: widen (or narrow) the band by the 80th
                # percentile of recent band misses, measured in logit units.
                miss = np.maximum(qm[:, lo_i] - y, y - qm[:, hi_i])
                recent = miss[-150:]
                correction = float(np.quantile(recent, 0.8)) if len(recent) >= 30 else 0.0
                lo, hi = qm[:, lo_i] - correction, qm[:, hi_i] + correction
                sc = lambda z: _inv(z)  # noqa: E731
                ys, med, nav = sc(y), sc(qm[:, 2]), sc(np.array([r[1] for r in rows]))
                pin_m = np.array([_pinball(a, b) for a, b in zip(sc(y), sc(qm))])
                pin_n = np.array([_pinball(a, b) for a, b in zip(sc(y), sc(qn))])
                stat, p = _dm(np.abs(med - ys) - np.abs(nav - ys), h)
                bt = {"days": int(len(rows)), "since": rows[0][0].strftime("%Y-%m-%d"),
                      "mae_model": round(float(np.mean(np.abs(med - ys))), 2),
                      "mae_no_change": round(float(np.mean(np.abs(nav - ys))), 2),
                      "pinball_model": round(float(pin_m.mean()), 2), "pinball_no_change_band": round(float(pin_n.mean()), 2),
                      "coverage_80_raw": round(float(np.mean((y >= qm[:, lo_i]) & (y <= qm[:, hi_i]))) * 100, 1),
                      "coverage_80": round(float(np.mean((y[-150:] >= lo[-150:]) & (y[-150:] <= hi[-150:]))) * 100, 1),
                      "dm_stat": None if math.isnan(stat) else round(stat, 2),
                      "dm_p": None if math.isnan(p) else round(p, 3)}
        lo = q[QUANTILES.index(BAND[0])] - correction
        hi = q[QUANTILES.index(BAND[1])] + correction
        vals = _inv(q)
        out[name] = {"mean": round(float(vals[2]), 1), "low": round(float(_inv(lo)), 1), "high": round(float(_inv(hi)), 1),
                     "quantiles": {str(k): round(float(v), 1) for k, v in zip(QUANTILES, vals)},
                     "weather": weather_label(float(vals[2])), "horizon_days": h}
        if bt:
            out[name]["backtest"] = bt
        # Probability the score ends the horizon at Storm Watch or above (CDF from the quantiles).
        grid_q = np.concatenate([[0.0], QUANTILES, [1.0]])
        grid_v = np.concatenate([[_inv(lo - 2.0)], vals, [_inv(hi + 2.0)]])
        out[name]["p_storm"] = round(float(1 - np.interp(STORM, np.maximum.accumulate(grid_v), grid_q)) * 100, 1)
    if "1w" not in out:
        return {"available": False}
    d = out["1w"]["mean"] - out["current"]
    out["direction"] = "worsening" if d > 2 else "easing" if d < -2 else "steady"
    if "backtest" in out["1w"]:
        out["backtest"] = out["1w"]["backtest"]
    return out


# ── Regime: Markov switching on the weekly score ──────────────────────────────

STATE_NAMES = ["Calm", "Elevated", "High stress"]
REGIME_CACHE = CACHE_DIR / "regime_params.json"


def _rule_label(row: pd.Series) -> tuple[str, str]:
    g = lambda k: float(row.get(k)) if k in row and not pd.isna(row.get(k)) else 0.0  # noqa: E731
    if g("liquidity") >= 70 and g("credit") >= 65:
        return "Liquidity squeeze", "Funding ≥ 70 and credit ≥ 65"
    if g("bonds") >= 70 and g("commodities") >= 60:
        return "Inflation / rates shock", "Bonds ≥ 70 and commodities ≥ 60"
    if g("equities") >= 70 and g("credit") >= 60:
        return "Risk-off", "Equities ≥ 70 and credit ≥ 60"
    if g("fx") >= 70:
        return "Dollar squeeze", "FX pressure ≥ 70"
    if g("equities") >= 70:
        return "Equity drawdown", "Equities ≥ 70"
    return "Broad-based", "No single segment dominates"


def regime_model(ciss: pd.Series) -> dict:
    """Filtered 3-state probabilities on the weekly CISS. Falls back to bands if the fit fails."""
    from statsmodels.tsa.regime_switching.markov_regression import MarkovRegression
    wk = ciss.dropna().resample("W-FRI").last().dropna()
    y = wk.to_numpy()
    model = MarkovRegression(y, k_regimes=3, switching_variance=True)
    old = json.loads(REGIME_CACHE.read_text()) if REGIME_CACHE.exists() else None
    res, note = None, ""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            np.random.seed(7)
            kw = {"start_params": np.array(old["params"])} if old and len(old["params"]) == len(model.start_params) else {"search_reps": 20}
            res = model.fit(disp=False, **kw)
            if old and res.llf < old.get("llf", -np.inf) - 5 and len(old["params"]) == len(model.start_params):
                res = model.filter(np.array(old["params"]))
                note = "kept previous parameters"
        except Exception as exc:
            if old and len(old["params"]) == len(model.start_params):
                res = model.filter(np.array(old["params"]))
                note = f"refit failed ({type(exc).__name__}); previous parameters"
    if res is None:
        return {"available": False}
    names = list(model.param_names)
    params = np.asarray(res.params)
    means = [params[names.index(f"const[{i}]")] for i in range(3)]
    sig = [params[names.index(f"sigma2[{i}]")] for i in range(3)]
    order = list(np.argsort(means))       # 0 = lowest mean = Calm
    probs = np.asarray(res.filtered_marginal_probabilities)
    if probs.shape[0] != len(y):          # drop the AR(1) burn-in row(s)
        pad = np.full((len(y) - probs.shape[0], 3), np.nan)
        probs = np.vstack([pad, probs])
    P = pd.DataFrame(probs[:, order], index=wk.index, columns=STATE_NAMES)
    REGIME_CACHE.parent.mkdir(parents=True, exist_ok=True)
    REGIME_CACHE.write_text(json.dumps({"params": [float(x) for x in params], "llf": float(res.llf)}))

    # Hysteresis on the label: enter High stress at p ≥ 0.6 two weeks running, leave at p ≤ 0.4;
    # other switches need p ≥ 0.6.
    hi = STATE_NAMES[2]
    labels, cur, streak = [], None, 0
    for _, row in P.iterrows():
        if row.isna().any():
            labels.append(None)
            continue
        top = row.idxmax()
        if cur is None:
            cur = top
        elif cur == hi:
            if row[hi] <= 0.4:
                cur = top if top != hi else STATE_NAMES[1]
        else:
            streak = streak + 1 if row[hi] >= 0.6 else 0
            if streak >= 2:
                cur = hi
            elif top != hi and row[top] >= 0.6:
                cur = top
        labels.append(cur)
    lab = pd.Series(labels, index=P.index)
    pct_of = lambda v: float((ciss.dropna() <= v).mean() * 100)  # noqa: E731
    return {"available": True, "probs": P, "labels": lab, "note": note,
            "states": {STATE_NAMES[i]: {"mean_ciss": round(float(means[order[i]]), 3),
                                        "mean_percentile": round(pct_of(means[order[i]]), 1),
                                        "sd": round(float(math.sqrt(max(sig[order[i]], 0))), 3),
                                        "share_of_weeks": round(float((lab == STATE_NAMES[i]).mean()) * 100, 1)}
                       for i in range(3)}}


def regime(cls_row: pd.Series, reg: dict, glob_now: float) -> dict:
    sub, why = _rule_label(cls_row)
    if not reg.get("available"):
        name = STATE_NAMES[2] if glob_now >= 60 else "Elevated" if glob_now >= 40 else "Calm"
        return {"name": name, "why": "Band-based (regime model unavailable)", "driver": sub, "driver_why": why}
    p = reg["probs"].iloc[-1]
    name = reg["labels"].dropna().iloc[-1]
    since = reg["labels"][reg["labels"] != name].index
    start = reg["labels"].index[0] if not len(since) else reg["labels"].index[reg["labels"].index > since[-1]][0]
    return {"name": name, "why": f"P = {p[name]:.2f} · 3-state Markov switching on the weekly CISS",
            "probabilities": {k: round(float(v), 3) for k, v in p.items()},
            "since": start.strftime("%Y-%m-%d"), "driver": sub, "driver_why": why,
            "states": reg["states"], "note": reg.get("note", "")}


def regime_history(reg: dict, idx: pd.DatetimeIndex, days: int = 260) -> list[dict]:
    if not reg.get("available"):
        return []
    lab = reg["labels"].reindex(reg["labels"].index.union(idx)).ffill().reindex(idx[-days:])
    return [{"date": d.strftime("%Y-%m-%d"), "regime": v} for d, v in lab.items() if v]


# ── Alerts ────────────────────────────────────────────────────────────────────

def build_alerts(detail: dict, cls: pd.DataFrame, glob: pd.DataFrame, corr_pct: pd.Series, forecast: dict,
                 events: list[dict], health_sources: list[dict]) -> list[dict]:
    alerts = []

    def add(sev, cat, date, text, key=None):
        alerts.append({"severity": sev, "category": cat, "date": date, "text": text, "key": key})

    g, band = glob["global"], glob["band"]
    last = g.index[-1].strftime("%Y-%m-%d")
    # Band changes only count after the hysteresis margin and only if they held 3 of the last 5 days.
    recent = band.iloc[-5:]
    if band.iloc[-1] != band.iloc[-6] and (recent == band.iloc[-1]).sum() >= 3:
        worse = g.iloc[-1] > g.iloc[-6]
        add("high" if worse else "low", "global", last,
            f"Global: {band.iloc[-6]} → {band.iloc[-1]}, {g.iloc[-6]:.0f} → {g.iloc[-1]:.0f} in 5d")
    for k in cls.columns:
        cb = hysteresis_bands(cls[k].dropna(), 3.0)
        if len(cb) < 10:
            continue
        rec = cb.iloc[-5:]
        now, before = cls[k].dropna().iloc[-1], cls[k].dropna().iloc[-6]
        if cb.iloc[-1] != cb.iloc[-6] and (rec == cb.iloc[-1]).sum() >= 3 and abs(now - before) >= 5:
            title = ASSET_CLASSES[k]["title"]
            add("high" if now > before and now >= STORM else "medium" if now > before else "low", k, last,
                f"{title}: {cb.iloc[-6]} → {cb.iloc[-1]}, {before:.0f} → {now:.0f} in 5d", k)
    for key, d in detail.items():
        if not d.get("available") or d.get("role") == "benchmark":
            continue
        ind = BY_KEY[key]
        if d.get("stress") is not None and d["stress"] >= 95:
            add("high", ind.asset_class, d["date"],
                f"{ind.label}: stress {d['stress']:.0f}, top 5% of its history since {ind_start(ind)}", key)
        z = d.get("z")
        if z is not None and abs(z) >= 2.5:
            unit = "%" if ind.transform == "pct" else "pp" if ind.unit == "%" else f" {ind.unit}"
            add("medium" if abs(z) < 3.5 else "high", ind.asset_class, d["date"],
                f"{ind.label} {d['change_20d']:+.2f}{unit} in 20d ({abs(z):.1f}σ)", key)
    if not corr_pct.dropna().empty and (corr_pct.iloc[-5:] >= 90).sum() >= 3:
        add("high", "contagion", last, f"Cross-segment correlation: {ordinal(corr_pct.iloc[-1])} percentile")
    p = (forecast.get("1m") or {}).get("p_storm")
    if p is not None and g.iloc[-1] < STORM and p >= 25:
        add("medium" if p < 50 else "high", "outlook", last, f"{p:.0f}% chance of Storm Watch or worse in 4 weeks")
    for e in events:
        if 0 <= e["days_until"] <= 3:
            add("medium", "event", e["date"], f"{e['event']} in {e['days_until']}d")
    for s in health_sources:
        if s["status"] in ("failed", "stale"):
            add("medium", "data", s.get("latest_observation") or "", f"{s['label']}: {s['health'].lower()}")
    order = {"high": 0, "medium": 1, "low": 2}
    alerts.sort(key=lambda a: order[a["severity"]])
    return alerts[:25]


def ind_start(ind) -> str:
    from . import history
    from .sources import stored_key
    s = history.load(stored_key(ind))
    return str(s.index.min().year) if not s.empty else "start"


# ── Scenarios ─────────────────────────────────────────────────────────────────

SCENARIOS = [
    {"id": "oil", "label": "Oil price", "unit": "%", "driver": "wti", "steps": [-40, -20, -10, 0, 10, 20, 30, 50]},
    {"id": "us10y", "label": "US 10Y yield", "unit": "bp", "driver": "us10y", "scale": 0.01, "steps": [-100, -50, -25, 0, 25, 50, 100, 150]},
    {"id": "usd", "label": "US dollar (broad)", "unit": "%", "driver": "usd_broad", "steps": [-6, -3, 0, 2, 4, 6, 10]},
    {"id": "vix", "label": "VIX", "unit": "pts", "driver": "vix", "steps": [-10, -5, 0, 5, 10, 20, 30]},
    {"id": "credit", "label": "Baa credit spread", "unit": "bp", "driver": "baa10y", "scale": 0.01, "steps": [-50, -25, 0, 25, 50, 100, 200]},
    {"id": "equity", "label": "Nasdaq", "unit": "%", "driver": "nasdaq", "steps": [-30, -20, -10, -5, 0, 5, 10]},
    {"id": "crypto", "label": "Bitcoin", "unit": "%", "driver": "btc", "steps": [-50, -30, -15, 0, 15, 30]},
]

EPISODES = [
    {"id": "gfc", "label": "Lehman, 2008", "start": "2008-09-12", "end": "2008-10-27"},
    {"id": "euro", "label": "Euro debt crisis, 2011", "start": "2011-07-22", "end": "2011-08-19"},
    {"id": "china", "label": "China devaluation, 2015", "start": "2015-08-10", "end": "2015-08-24"},
    {"id": "covid", "label": "Covid crash, 2020", "start": "2020-02-19", "end": "2020-03-23"},
    {"id": "rates22", "label": "Rate shock, 2022", "start": "2022-08-15", "end": "2022-10-12"},
    {"id": "svb", "label": "US regional banks, 2023", "start": "2023-03-08", "end": "2023-03-17"},
    {"id": "carry24", "label": "Yen carry unwind, 2024", "start": "2024-07-31", "end": "2024-08-05"},
    {"id": "tariff25", "label": "Tariff shock, 2025", "start": "2025-04-02", "end": "2025-04-08"},
]


def _moves(series: dict, idx: pd.DatetimeIndex, k: int = 20) -> pd.DataFrame:
    cols = {}
    for ind in INDICATORS:
        s = series.get(ind.key)
        if s is None or s.dropna().empty or ind.role == "benchmark":
            continue
        a = s.dropna()
        a = a.reindex(a.index.union(idx)).ffill(limit=5).reindex(idx)
        cols[ind.key] = a.pct_change(k, fill_method=None) * 100 if ind.transform == "pct" else a.diff(k)
    return pd.DataFrame(cols)


def _apply(series: dict, moves: dict) -> dict:
    vals = {}
    for key, mv in moves.items():
        ind = BY_KEY[key]
        s = series.get(key)
        if s is None or s.dropna().empty or pd.isna(mv):
            continue
        last = float(s.dropna().iloc[-1])
        vals[key] = last * (1 + mv / 100.0) if ind.transform == "pct" else last + mv
    return vals


def _score(series, base_stress: dict, moves: dict, corr_now: np.ndarray, ref: pd.Series) -> tuple[float, dict]:
    new = dict(base_stress)
    new.update(stress_with_values(series, _apply(series, moves)))
    cls = class_scores(pd.DataFrame([new]))
    g = global_score(cls, corr_now[None], ref)
    return float(g["global"].iloc[0]), {k: round(float(v), 1) for k, v in cls.iloc[0].dropna().items()}


def scenario_grids(series: dict, result: dict) -> dict:
    stress = result["stress"]
    glob = result["global"]
    base = {k: float(v) for k, v in stress.ffill(limit=10).iloc[-1].dropna().items()}
    seg = result["classes"].reindex(columns=CORE_CLASSES)
    corr_all = ewma_correlations(seg)
    corr_now = corr_all[-1]
    stressed_days = (glob["global"] >= 75).to_numpy()
    corr_stress = corr_all[stressed_days].mean(axis=0) if stressed_days.sum() > 20 else corr_now
    ref = glob["ciss"]

    idx = result["index"][result["index"] >= "2005-01-01"]
    mv = _moves(series, idx)
    normal_cov = mv.cov(min_periods=250)
    calm_mask = glob["global"].reindex(idx) >= 60
    stress_cov = mv[calm_mask.to_numpy()].cov(min_periods=60)
    mean = mv.mean()

    grids = []
    for sc in SCENARIOS:
        drv = sc["driver"]
        if drv not in mv or mv[drv].dropna().empty:
            continue
        scale = sc.get("scale", 1.0)
        steps = []
        for step in sc["steps"]:
            shock = step * scale
            res = {"shock": step}
            for tag, cov, cm in (("normal", normal_cov, corr_now), ("stressed", stress_cov, None)):
                if cm is None:   # correlation rises toward stress levels in proportion to the shock's effect
                    kappa = min(1.0, abs(res["normal"] - glob["global"].iloc[-1]) / 25.0)
                    cm = corr_now + kappa * (corr_stress - corr_now)
                if drv not in cov or pd.isna(cov.loc[drv, drv]) or cov.loc[drv, drv] <= 0:
                    beta = pd.Series({drv: 1.0})
                else:
                    beta = (cov[drv] / cov.loc[drv, drv]).dropna()
                beta[drv] = 1.0
                moves = {k: (mean.get(k, 0) + b * (shock - mean.get(drv, 0))) if k != drv else shock
                         for k, b in beta.items()} if step else {}
                gl, cls = _score(series, base, moves, cm, ref) if step else _score(series, base, {}, corr_now, ref)
                res[tag] = gl
                if tag == "normal":
                    res["classes"] = cls
            res["global"] = round(res.pop("normal"), 1)
            res["global_stressed"] = round(res.pop("stressed"), 1)
            steps.append(res)
        top = mv.corr(min_periods=250)[drv].drop(drv).dropna().abs()
        top = top[[k for k in top.index if BY_KEY[k].asset_class != BY_KEY[drv].asset_class]]
        linked = [BY_KEY[k].label for k in top.sort_values(ascending=False).index[:3]]
        side = BY_KEY[drv].role != "core" or not ASSET_CLASSES[BY_KEY[drv].asset_class].get("core")
        note = (f"Most linked: {', '.join(linked)}" if linked else "") + (" · side gauge, outside the index" if side else "")
        grids.append({"id": sc["id"], "label": sc["label"], "unit": sc["unit"], "driver": drv, "note": note,
                      "base_global": round(float(glob["global"].iloc[-1]), 1), "steps": steps})

    replays = []
    for ep in EPISODES:
        a, b = pd.Timestamp(ep["start"]), pd.Timestamp(ep["end"])
        moves = {}
        for ind in INDICATORS:
            s = series.get(ind.key)
            if s is None or ind.role == "benchmark":
                continue
            s = s.dropna()
            if s.empty or s.index.min() > a:
                continue
            va, vb = s.asof(a), s.asof(b)
            if pd.isna(va) or pd.isna(vb):
                continue
            moves[ind.key] = (vb / va - 1) * 100 if ind.transform == "pct" else vb - va
        if not moves:
            continue
        pos = min(int(np.searchsorted(glob.index.values, np.datetime64(b))), len(corr_all) - 1)
        gl, cls = _score(series, base, moves, corr_all[pos], ref)   # correlation as it was at the episode's end
        then = glob["global"].asof(b)
        replays.append({"id": ep["id"], "label": ep["label"], "start": ep["start"], "end": ep["end"],
                        "global_then": None if pd.isna(then) else round(float(then), 1),
                        "global_if_today": round(gl, 1), "classes": cls,
                        "markets": len(moves)})
    return {"grids": grids, "replays": replays,
            "method": "Conditional expectation through the covariance of 20-day moves (normal and stressed periods); episodes replay each market's move between the dates on today's levels"}
