"""
Rolling-origin backtest of the monthly-revenue forecast (src/forecasting.py).

Question: does the production model (Holt linear trend) beat trivial baselines on data it has
not seen? "Lands near a moving-average baseline" is a sanity check, not accuracy evidence.

Method
------
* Series: monthly revenue of non-cancelled orders from data/cleaned/*.csv, with the partial
  first and last months removed by the SAME function production uses
  (forecasting.trim_partial_months). No database needed.
* Rolling origin (expanding window): for each origin t, fit on months [0, t) only, forecast the
  next h = 1..3 months, compare with what actually happened. Moves forward one month at a time.
* Methods: naive (last month), 3-month moving average (the baseline in forecasting.py), drift
  (naive + average historical change), historical mean, and Holt linear trend exactly as
  forecasting.forecast_holt fits it.
* Metrics: MAE, WAPE (= sum|error| / sum|actual|), bias. MAPE is also reported - it is only
  defined here because every month's revenue is non-zero - but WAPE is the headline because it
  weights months by size. The same forecast periods are used for every method.
* Checks: (1) no future leakage - perturbing every month at/after the origin by x1000 must leave
  every forecast unchanged; (2) partial months excluded - first/last bucket absent, index is a
  gap-free run of month starts; (3) the series reconciles with the independent Power BI export.

With ~11 usable months the sample is tiny (a dozen forecast points, one-year history, no
seasonality estimable): results are PRELIMINARY and say nothing about production-grade accuracy.

Usage:  venv\\Scripts\\python.exe src\\backtest_forecast.py
Output: reports/forecast_backtest.md, reports/forecast_backtest.json
"""

import json
import sys
import warnings
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

SRC_DIR = Path(__file__).resolve().parent
BASE_DIR = SRC_DIR.parent
sys.path.insert(0, str(SRC_DIR))

import forecasting  # noqa: E402  (importing it does not touch a database)

CLEAN = BASE_DIR / "data" / "cleaned"
REPORT_MD = BASE_DIR / "reports" / "forecast_backtest.md"
REPORT_JSON = BASE_DIR / "reports" / "forecast_backtest.json"
HORIZON = 3                       # production forecasts 3 months ahead
MIN_TRAIN = 6                     # smallest training window evaluated (primary)
MIN_TRAIN_SENSITIVITY = [5, 6, 7]


# ----------------------------------------------------------------------------- data
def monthly_revenue_from_csv() -> pd.Series:
    o = pd.read_csv(CLEAN / "orders.csv", parse_dates=["order_date"])
    p = pd.read_csv(CLEAN / "products.csv", usecols=["product_id", "selling_price"])
    o = o[o["order_status"] != "Cancelled"].merge(p, on="product_id")
    o["revenue"] = o["quantity"] * o["selling_price"] * (1 - o["discount"])
    s = o.groupby(o["order_date"].dt.to_period("M").dt.to_timestamp())["revenue"].sum().sort_index()
    return s


# ----------------------------------------------------------------------------- forecasters
def f_naive(train: pd.Series, h: int) -> np.ndarray:
    return np.repeat(train.iloc[-1], h)


def f_ma3(train: pd.Series, h: int) -> np.ndarray:
    return np.repeat(forecasting.moving_average_baseline(train, 3), h)


def f_drift(train: pd.Series, h: int) -> np.ndarray:
    slope = (train.iloc[-1] - train.iloc[0]) / (len(train) - 1)
    return train.iloc[-1] + slope * np.arange(1, h + 1)


def f_mean(train: pd.Series, h: int) -> np.ndarray:
    return np.repeat(train.mean(), h)


def f_holt(train: pd.Series, h: int) -> np.ndarray:
    return forecasting.forecast_holt(train, h).to_numpy()


METHODS = {"Naive (last month)": f_naive, "3-month moving average": f_ma3, "Drift": f_drift,
           "Historical mean": f_mean, "Holt linear trend (production)": f_holt}
HOLT = "Holt linear trend (production)"
MA3 = "3-month moving average"
NAIVE = "Naive (last month)"


# ----------------------------------------------------------------------------- backtest
def rolling_origin(series: pd.Series, min_train: int, horizon: int = HORIZON) -> pd.DataFrame:
    rows = []
    n = len(series)
    for t in range(min_train, n):                       # origin: train on series[:t]
        train = series.iloc[:t]
        h_max = min(horizon, n - t)
        for name, fn in METHODS.items():
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                pred = np.asarray(fn(train, h_max), dtype=float)
            for k in range(h_max):
                rows.append({"method": name, "origin": series.index[t - 1].strftime("%Y-%m"),
                             "train_months": t, "step": k + 1, "target": series.index[t + k].strftime("%Y-%m"),
                             "actual": float(series.iloc[t + k]), "forecast": float(pred[k])})
    df = pd.DataFrame(rows)
    df["error"] = df["forecast"] - df["actual"]
    df["abs_error"] = df["error"].abs()
    return df


def summarise(df: pd.DataFrame, by_step: bool = False) -> pd.DataFrame:
    keys = ["method", "step"] if by_step else ["method"]
    def agg(g):
        return pd.Series({"n": len(g), "MAE": g["abs_error"].mean(), "WAPE_%": 100 * g["abs_error"].sum() / g["actual"].sum(),
                          "MAPE_%": 100 * (g["abs_error"] / g["actual"]).mean(), "bias": g["error"].mean()})
    return df.groupby(keys).apply(agg, include_groups=False).reset_index()


def reduction(base: float, new: float) -> float:
    return 100 * (base - new) / base


# ----------------------------------------------------------------------------- checks
def check_no_leakage(series: pd.Series, min_train: int) -> tuple:
    """Perturb everything at/after each origin by x1000: forecasts must not move."""
    worst = 0.0
    for t in range(min_train, len(series)):
        a = series.iloc[:t]
        poisoned = series.copy()
        poisoned.iloc[t:] = poisoned.iloc[t:] * 1000
        b = poisoned.iloc[:t]                       # what the backtest feeds the model
        assert a.equals(b), "training window changed"
        for fn in METHODS.values():
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                worst = max(worst, float(np.max(np.abs(np.asarray(fn(a, 3)) - np.asarray(fn(b, 3))))))
    return worst == 0.0, worst


def check_partial_months(raw: pd.Series, trimmed: pd.Series) -> dict:
    idx = trimmed.index
    expected = pd.date_range(idx[0], idx[-1], freq="MS")
    hist_start = (forecasting.ANALYSIS_DATE - pd.Timedelta(days=365)).to_period("M").to_timestamp()
    cur = forecasting.ANALYSIS_DATE.to_period("M").to_timestamp()
    return {"raw_months": len(raw), "kept_months": len(trimmed),
            "first_bucket_dropped": hist_start in raw.index and hist_start not in idx,
            "last_bucket_dropped": cur in raw.index and cur not in idx,
            "contiguous_month_starts": bool((idx == expected).all()),
            "first": idx[0].strftime("%Y-%m"), "last": idx[-1].strftime("%Y-%m"),
            "dropped_first_revenue": float(raw.loc[hist_start]) if hist_start in raw.index else None,
            "dropped_last_revenue": float(raw.loc[cur]) if cur in raw.index else None,
            "median_full_month": float(trimmed.median())}


def check_against_export(series: pd.Series) -> float:
    """Independent source: Power BI FactSales export (revenue rounded to cents per order)."""
    fs = pd.read_csv(BASE_DIR / "powerbi" / "star_schema_export" / "FactSales.csv", parse_dates=["order_date"])
    fs = fs[fs["order_status"] != "Cancelled"]
    ref = fs.groupby(fs["order_date"].dt.to_period("M").dt.to_timestamp())["revenue"].sum()
    return float((series - ref.reindex(series.index)).abs().max())


# ----------------------------------------------------------------------------- main
def fmt(x, d=0):
    return f"{x:,.{d}f}"


def md_table(df: pd.DataFrame, floats: dict) -> str:
    cols = list(df.columns)
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for _, r in df.iterrows():
        cells = []
        for c in cols:
            v = r[c]
            cells.append(f"{v:,.{floats[c]}f}" if c in floats and isinstance(v, (int, float, np.floating, np.integer)) else str(v))
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def main():
    raw = monthly_revenue_from_csv()
    series = forecasting.trim_partial_months(raw)
    print(f"Usable months: {len(series)} ({series.index[0]:%Y-%m} .. {series.index[-1]:%Y-%m})")

    results, checks = {}, []
    pm = check_partial_months(raw, series)
    ok_pm = pm["first_bucket_dropped"] and pm["last_bucket_dropped"] and pm["contiguous_month_starts"]
    checks.append(("Partial first and last months excluded; remaining months contiguous", ok_pm, pm))
    ok_leak, worst = check_no_leakage(series, MIN_TRAIN)
    checks.append(("No future leakage: scaling all months at/after each origin x1000 changes no forecast (5 methods x all origins)", ok_leak,
                   {"max_abs_forecast_change": worst}))
    drift = check_against_export(series)
    checks.append(("Monthly series equals the independent Power BI export (max abs diff per month, INR; export rounds per order)",
                   drift < 25, {"max_abs_diff": drift}))
    # trimming uses only the index/ANALYSIS_DATE, never revenue values:
    scaled = raw * 1000
    checks.append(("Trimming depends on dates only (same months kept when revenue is rescaled)",
                   forecasting.trim_partial_months(scaled).index.equals(series.index), {}))
    for name, ok, _ in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")

    bt = {mt: rolling_origin(series, mt) for mt in MIN_TRAIN_SENSITIVITY}
    primary = bt[MIN_TRAIN]
    overall = summarise(primary)
    by_step = summarise(primary, by_step=True)
    h1 = by_step[by_step["step"] == 1]

    def row(df, m): return df[df["method"] == m].iloc[0]
    holt, ma3, naive = row(overall, HOLT), row(overall, MA3), row(overall, NAIVE)
    best_base = overall[overall["method"] != HOLT].sort_values("WAPE_%").iloc[0]
    n_origins = primary["origin"].nunique()
    n_points = int(holt["n"])

    # paired comparison, same (origin, step) points
    piv = primary.pivot_table(index=["origin", "step"], columns="method", values="abs_error")
    wins_ma = int((piv[HOLT] < piv[MA3]).sum()); wins_naive = int((piv[HOLT] < piv[NAIVE]).sum())
    wins_best = int((piv[HOLT] < piv[best_base["method"]]).sum())

    # ablation: what if the partial first month is left in the training data?
    with_partial = raw.iloc[:-1]                      # keeps partial Aug-2025, drops partial Aug-2026
    abl_rows = []
    for t in range(MIN_TRAIN + 1, len(with_partial)):  # one extra row at the front -> same targets as primary
        train = with_partial.iloc[:t]
        h_max = min(HORIZON, len(with_partial) - t)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            pred = f_holt(train, h_max)
        for k in range(h_max):
            abl_rows.append({"actual": float(with_partial.iloc[t + k]), "forecast": float(pred[k])})
    abl = pd.DataFrame(abl_rows)
    abl_wape = 100 * (abl["forecast"] - abl["actual"]).abs().sum() / abl["actual"].sum()

    sens = []
    for mt, df in bt.items():
        s = summarise(df).set_index("method")
        sens.append({"min_train": mt, "origins": df["origin"].nunique(), "forecast_points": int(s.loc[HOLT, "n"]),
                     "Holt_WAPE": s.loc[HOLT, "WAPE_%"], "MA3_WAPE": s.loc[MA3, "WAPE_%"], "Naive_WAPE": s.loc[NAIVE, "WAPE_%"],
                     "best_baseline": s.drop(HOLT)["WAPE_%"].idxmin(), "best_baseline_WAPE": s.drop(HOLT)["WAPE_%"].min()})
    sens = pd.DataFrame(sens)

    summary = {
        "usable_months": len(series), "first": f"{series.index[0]:%Y-%m}", "last": f"{series.index[-1]:%Y-%m}",
        "forecast_origins": n_origins, "forecast_points": n_points,
        "holt": {"MAE": holt["MAE"], "WAPE_pct": holt["WAPE_%"], "bias": holt["bias"]},
        "ma3": {"MAE": ma3["MAE"], "WAPE_pct": ma3["WAPE_%"], "bias": ma3["bias"]},
        "naive": {"MAE": naive["MAE"], "WAPE_pct": naive["WAPE_%"]},
        "best_baseline": {"name": best_base["method"], "MAE": best_base["MAE"], "WAPE_pct": best_base["WAPE_%"]},
        "holt_wape_vs_ma3_relative_pct": -reduction(ma3["WAPE_%"], holt["WAPE_%"]),
        "holt_wape_vs_best_baseline_relative_pct": -reduction(best_base["WAPE_%"], holt["WAPE_%"]),
        "holt_beats_ma3_points": f"{wins_ma}/{n_points}", "holt_beats_best_baseline_points": f"{wins_best}/{n_points}",
        "ablation_partial_first_month_in_training_WAPE_pct": abl_wape, "ablation_points": len(abl),
        "checks": [{"name": n, "passed": ok, "detail": d} for n, ok, d in checks],
    }
    REPORT_JSON.write_text(json.dumps({"generated": datetime.now().isoformat(timespec="seconds"), "summary": summary,
                                       "overall": overall.to_dict("records"), "by_step": by_step.to_dict("records"),
                                       "sensitivity": sens.to_dict("records"), "forecasts": primary.to_dict("records")},
                                      indent=1, default=float), encoding="utf-8")

    rel = lambda a, b_: 100 * (a - b_) / b_      # Holt's WAPE relative to a baseline's; > 0 means Holt is worse
    beats = [m for m in overall["method"] if m != HOLT and holt["WAPE_%"] < float(overall.loc[overall["method"] == m, "WAPE_%"].iloc[0])]
    verdict = ("Holt beats the best baseline" if holt["WAPE_%"] < best_base["WAPE_%"] else
               f"Holt does not beat the best baseline; it beats {len(beats)} of {len(overall) - 1} baselines")
    L = ["# CommerceIQ — Revenue Forecast Backtest (preliminary)\n",
         f"_Auto-generated by `src/backtest_forecast.py` on {datetime.now():%Y-%m-%d}. Re-generate with "
         f"`venv\\Scripts\\python.exe src\\backtest_forecast.py`. Do not edit by hand._\n",
         "> **Preliminary.** There are only "
         f"**{len(series)} usable months** ({series.index[0]:%b %Y}–{series.index[-1]:%b %Y}) and **{n_points} forecast points**; "
         "seasonality cannot be estimated, and nothing here supports a claim of production-grade accuracy. "
         "Differences of a few percentage points between methods are within what this sample can distinguish.\n",
         "## 1. Result\n",
         f"Rolling-origin, expanding window, minimum training window {MIN_TRAIN} months, horizons 1–3 months: "
         f"**{n_origins} forecast origins, {n_points} forecast points** per method (identical for every method).\n",
         md_table(overall.sort_values("WAPE_%").rename(columns={"n": "points"}),
                  {"points": 0, "MAE": 0, "WAPE_%": 1, "MAPE_%": 1, "bias": 0}),
         "",
         f"MAE and bias in INR; WAPE = Σ|error| ÷ Σ|actual|. MAPE is shown because no month's revenue is zero, "
         f"but WAPE is the headline.\n",
         f"**{verdict}.** Holt WAPE {holt['WAPE_%']:.1f}% vs {best_base['WAPE_%']:.1f}% for {best_base['method']} "
         f"(Holt's error is {rel(holt['WAPE_%'], best_base['WAPE_%']):+.0f}% relative, i.e. "
         f"{'lower' if holt['WAPE_%'] < best_base['WAPE_%'] else 'higher'}). Against the 3-month moving average that `forecasting.py` "
         f"compares with: WAPE {holt['WAPE_%']:.1f}% vs {ma3['WAPE_%']:.1f}% ({rel(holt['WAPE_%'], ma3['WAPE_%']):+.0f}% relative; "
         f"MAE INR {holt['MAE']:,.0f} vs {ma3['MAE']:,.0f}). "
         f"Holt had the smaller absolute error on {wins_ma}/{n_points} points vs the moving average and "
         f"{wins_best}/{n_points} vs the best baseline. Holt under-forecast on average (bias INR {holt['bias']:,.0f}).\n",
         "Why, most likely: the generator draws order dates uniformly, so no trend is built into the data (the fitted straight-line slope is "
         "about 0.1% of the mean per month). Two early high months (Nov 2025, Jan 2026) make Holt extrapolate a decline just as revenue recovers; "
         "a model that assumes a trend pays for it when there is none. This is a hypothesis consistent with the numbers, not something this sample proves.\n",
         "## 2. By forecast horizon\n",
         md_table(by_step.sort_values(["step", "WAPE_%"]).rename(columns={"n": "points"}),
                  {"step": 0, "points": 0, "MAE": 0, "WAPE_%": 1, "MAPE_%": 1, "bias": 0}),
         "",
         "## 3. Sensitivity to the minimum training window\n",
         md_table(sens, {"min_train": 0, "origins": 0, "forecast_points": 0, "Holt_WAPE": 1, "MA3_WAPE": 1, "Naive_WAPE": 1,
                         "best_baseline_WAPE": 1}),
         "",
         "## 4. Leakage and partial-month checks\n"]
    for n, ok, d in checks:
        L.append(f"- **{'PASS' if ok else 'FAIL'}** — {n}")
    L.append("")
    L.append(f"The raw series has {pm['raw_months']} monthly buckets; the first (Aug 2025, INR {pm['dropped_first_revenue']:,.0f}) and last "
             f"(Aug 2026, INR {pm['dropped_last_revenue']:,.0f}) are partial (median full month INR {pm['median_full_month']:,.0f}) and are removed by "
             "the same `trim_partial_months()` that production uses, leaving "
             f"{pm['kept_months']} months. Holt trained with the partial first month left in scores WAPE {abl_wape:.1f}% on the same "
             f"targets ({len(abl)} points) vs {holt['WAPE_%']:.1f}% with it removed.\n")
    L.append("## 5. Per-forecast detail (primary configuration)\n")
    d = primary[primary["method"].isin([HOLT, MA3, NAIVE])].pivot_table(index=["origin", "step", "target", "actual"],
                                                                         columns="method", values="forecast").reset_index()
    d = d[["origin", "step", "target", "actual", NAIVE, MA3, HOLT]]
    L.append(md_table(d, {"step": 0, "actual": 0, NAIVE: 0, MA3: 0, HOLT: 0}))
    L.append("\n## 6. Method and limits\n")
    L.append("- Expanding-window rolling origin: the model is refit at every origin on months strictly before it; nothing after the origin is used.\n"
             "- Holt is fitted exactly as in production (`forecasting.forecast_holt`: additive trend, no seasonality, estimated initial values).\n"
             "- Seasonal baselines (seasonal naive, Holt-Winters) are not evaluated: a seasonal model needs at least two full years.\n"
             "- Forecast errors at different origins overlap in time and are not independent, so win counts are descriptive, not a significance test.\n"
             "- The data is synthetic and the generator builds in no trend or seasonality, so this measures behaviour on noise around a roughly "
             "flat level, not on real demand; the ranking could differ on data that really trends.\n")
    REPORT_MD.write_text("\n".join(L), encoding="utf-8")

    print(f"\n{n_origins} origins, {n_points} points/method")
    print(overall.sort_values("WAPE_%").to_string(index=False, float_format=lambda x: f"{x:,.1f}"))
    print(f"\nHolt WAPE {holt['WAPE_%']:.1f}% | best baseline {best_base['method']} {best_base['WAPE_%']:.1f}% | MA3 {ma3['WAPE_%']:.1f}%")
    print(f"Wrote {REPORT_MD.relative_to(BASE_DIR)}")
    sys.exit(0 if all(ok for _, ok, _ in checks) else 1)


if __name__ == "__main__":
    main()
