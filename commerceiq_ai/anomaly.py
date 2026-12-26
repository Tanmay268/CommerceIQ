"""Anomaly watch + autonomous root-cause investigation (statistics decide, the LLM only narrates).

Detection (weekly, partial weeks dropped, trailing-window baseline):
  * counts / revenue : robust z = (x - median) / max(1.4826*MAD, noise_floor*median)
  * rates            : binomial z of the week's rate vs the trailing pooled rate
Investigation: for a flagged (metric, week) every segment of every dimension is scored on its own
deviation from expectation, so a large-but-normal segment (Electronics is ~75% of revenue) is not blamed
just for being big. All series come through the governed metric layer, so the numbers match the dashboard.
"""

import json
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .guardrails import GuardrailViolation, execute_readonly, safe_label
from .semantic_layer import compile_metric_query, run_metric_query

LOOKBACK = 12
SERIES_MAX_ROWS = 200_000
Z_THRESHOLD = 3.5            # whole-business series
SEG_Z_THRESHOLD = 4.25       # segment-level scan: ~40 segment series per metric; first quarter-step with zero alerts on the untouched data
SEG_MIN_EFFECT = 0.30
SEG_STD_WEIGHT = 0.8        # lower-bound a segment's noise scale by 0.8 x the window's standard deviation
SEG_MIN_MATERIALITY = 0.03   # the segment's change must be >= 3% of the metric's baseline (additive) ...
SEG_MIN_DEN = 25             # ... or have >= 25 observations in the week (rates)
MIN_EFFECT = 0.15            # ignore deviations smaller than 15% of baseline, however "significant"
NOISE_FLOOR = {"orders": 0.08, "revenue": 0.15, "sessions": 0.05}


@dataclass(frozen=True)
class Watch:
    metric: str
    base: str
    kind: str                       # "robust" | "rate"
    dims: tuple
    num: str | None = None          # rate: numerator / denominator metric
    den: str | None = None
    label: str = ""
    scan_segments: bool = True      # revenue is heavy-tailed per segment (one laptop order dominates a small state), so total-level only


WATCHES = [
    Watch("orders", "sales", "robust", ("category", "state", "payment_method", "membership_tier"), label="Orders"),
    Watch("revenue", "sales", "robust", ("category", "state", "payment_method", "membership_tier"), label="Revenue", scan_segments=False),
    Watch("return_rate_pct", "sales", "rate", ("category", "state", "payment_method", "membership_tier"),
          num="returned_orders", den="orders", label="Return rate"),
    Watch("sessions", "sessions", "robust", ("channel", "device"), label="Website sessions"),
    Watch("session_conv_rate_pct", "sessions", "rate", ("channel", "device"),
          num="purchased_sessions", den="sessions", label="Session conversion rate"),
]


@dataclass
class Driver:
    dimension: str
    value: str
    z: float
    actual: float
    expected: float
    share_of_change_pct: float | None


@dataclass
class Finding:
    metric: str
    label: str
    week: str
    value: float
    baseline: float
    change_pct: float
    z: float
    direction: str
    drivers: list = field(default_factory=list)
    narrative: str = ""
    scope: str = "total"            # "total": the whole-business series moved; "segment": only one segment's series did

    @property
    def severity(self) -> str:
        a = abs(self.z)
        return "high" if a >= 6 else "medium" if a >= 4.5 else "low"

    def summary(self) -> str:
        d = self.drivers[0] if self.drivers else None
        s = (f"{self.label} in the week of {self.week} was {self.value:,.2f}, {abs(self.change_pct):.0f}% "
             f"{'above' if self.change_pct > 0 else 'below'} its 12-week baseline of {self.baseline:,.2f}"
             + (f" (z={self.z:+.1f})." if self.scope == "total" else
                f". The business total moved within normal range, but one segment moved abnormally (segment z={self.z:+.1f})."))
        if d:
            s += (f" The change is concentrated in {d.dimension} = {d.value} (actual {d.actual:,.1f} vs expected {d.expected:,.1f}, segment z={d.z:+.1f}"
                  + (f", {d.share_of_change_pct:.0f}% of the total change" if d.share_of_change_pct is not None else "") + ").")
        return s

    def as_dict(self):
        return {**{k: v for k, v in self.__dict__.items() if k != "drivers"}, "severity": self.severity,
                "drivers": [d.__dict__ for d in self.drivers]}


# --------------------------------------------------------------------------- data
def _weekly(url: str, metrics: list, dim: str | None = None) -> pd.DataFrame:
    # A series needs EVERY week x segment row: the model-facing row cap would silently drop the latest weeks,
    # which the detector would then read as zeros. Refuse to analyse a cut-off series.
    c = compile_metric_query(metrics, ["week"] + ([dim] if dim else []), limit=SERIES_MAX_ROWS, max_limit=SERIES_MAX_ROWS)
    res = run_metric_query(url, c)
    if res.truncated:
        raise GuardrailViolation(f"More than {SERIES_MAX_ROWS} week x {dim} rows; anomaly scan would be incomplete.")
    df = pd.DataFrame(res.as_dicts())
    df["week"] = pd.to_datetime(df["week"])
    for m in metrics:
        df[m] = df[m].astype(float)
    return df


def _complete_weeks(url: str, base: str) -> pd.DatetimeIndex:
    table, col = ("orders", "order_date") if base == "sales" else ("website_sessions", "session_date")
    lo, hi = execute_readonly(url, f"SELECT MIN({col}), MAX({col}) FROM {table}").rows[0]
    lo, hi = pd.Timestamp(lo), pd.Timestamp(hi)
    weeks = pd.date_range(lo.to_period("W").start_time, hi, freq="W-MON")
    return pd.DatetimeIndex([w for w in weeks if w >= lo and w + pd.Timedelta(days=6) <= hi])


def _series(url, base, metrics, dim=None):
    weeks = _complete_weeks(url, base)
    raw = _weekly(url, metrics, dim)
    raw = raw[raw["week"].isin(weeks)]
    if dim is None:
        return raw.set_index("week").reindex(weeks).fillna(0.0)
    return {m: raw.pivot_table(index="week", columns=dim, values=m, aggfunc="sum").reindex(weeks).fillna(0.0) for m in metrics}


# --------------------------------------------------------------------------- detection
COUNT_METRICS = {"orders", "sessions"}
LONG_HISTORY = 26


def _robust_z(window: np.ndarray, x: float, floor: float, std_weight: float = 0.0,
              history: np.ndarray | None = None, poisson: bool = False):
    """Robust z. Whole-business series use median/MAD with a relative noise floor. Segment series are sparse
    (MAD collapses; a 12-week std is a noisy estimate), so segment scans also lower-bound the scale with
    a share of a longer-history std and, for counts, a Poisson floor (sd >= sqrt(mean))."""
    med = float(np.median(window))
    mad = 1.4826 * float(np.median(np.abs(window - med)))
    scale = max(mad, floor * abs(med), 1e-9)
    if std_weight:
        scale = max(scale, std_weight * float(np.std(history if history is not None else window)))
    if poisson:
        scale = max(scale, np.sqrt(max(med, 1.0)))
    return (x - med) / scale, med


def _binom_z(num_w: np.ndarray, den_w: np.ndarray, num: float, den: float):
    p0 = num_w.sum() / max(den_w.sum(), 1e-9)
    if den <= 0 or p0 <= 0 or p0 >= 1:
        return 0.0, p0
    return (num / den - p0) / np.sqrt(p0 * (1 - p0) / den), p0


def detect(url: str, z_threshold: float = Z_THRESHOLD, lookback: int = LOOKBACK, watches=None,
           seg_threshold: float | None = SEG_Z_THRESHOLD) -> list:
    findings = _detect_total(url, z_threshold, lookback, watches)
    if seg_threshold:
        have = {(f.metric, f.week) for f in findings}
        for f in _detect_segments(url, seg_threshold, lookback, watches):
            if (f.metric, f.week) not in have:          # the total-level finding already covers it
                findings.append(f)
                have.add((f.metric, f.week))
    return sorted(findings, key=lambda f: -abs(f.z))


def _detect_total(url, z_threshold, lookback, watches) -> list:
    findings = []
    for w in (watches or WATCHES):
        if w.kind == "robust":
            s = _series(url, w.base, [w.metric])[w.metric]
            v = s.values
            for t in range(lookback, len(v)):
                z, med = _robust_z(v[t - lookback:t], v[t], NOISE_FLOOR.get(w.metric, 0.1))
                if abs(z) >= z_threshold and med and abs(v[t] - med) / abs(med) >= MIN_EFFECT:
                    findings.append(Finding(w.metric, w.label, s.index[t].strftime("%Y-%m-%d"), float(v[t]), med,
                                            (v[t] - med) / med * 100, float(z), "up" if z > 0 else "down"))
        else:
            s = _series(url, w.base, [w.num, w.den])
            n, d = s[w.num].values, s[w.den].values
            for t in range(lookback, len(n)):
                z, p0 = _binom_z(n[t - lookback:t], d[t - lookback:t], n[t], d[t])
                rate, base = n[t] / d[t] * 100 if d[t] else 0.0, p0 * 100
                if abs(z) >= z_threshold and base and abs(rate - base) / base >= MIN_EFFECT:
                    findings.append(Finding(w.metric, w.label, s.index[t].strftime("%Y-%m-%d"), float(rate), float(base),
                                            (rate - base) / base * 100, float(z), "up" if z > 0 else "down"))
    return findings


def _detect_segments(url, seg_threshold, lookback, watches) -> list:
    """Scan every segment's own weekly series; one finding per (metric, week), keeping the strongest segment."""
    best = {}
    for w in (watches or WATCHES):
        for dim in (w.dims if w.scan_segments else ()):
            if w.kind == "robust":
                piv = _series(url, w.base, [w.metric], dim)[w.metric]
                total_base = piv.sum(axis=1)
                for t in range(lookback, len(piv)):
                    tot_med = float(np.median(total_base.values[t - lookback:t]))
                    for seg in piv.columns:
                        col = piv[seg].values
                        z, med = _robust_z(col[t - lookback:t], col[t], NOISE_FLOOR.get(w.metric, 0.1), SEG_STD_WEIGHT,
                                           col[max(0, t - LONG_HISTORY):t], w.metric in COUNT_METRICS)
                        if (abs(z) >= seg_threshold and med and abs(col[t] - med) / abs(med) >= SEG_MIN_EFFECT
                                and abs(col[t] - med) >= SEG_MIN_MATERIALITY * max(tot_med, 1e-9)):
                            key = (w.metric, piv.index[t])
                            if key not in best or abs(z) > abs(best[key][0]):
                                best[key] = (float(z), w, float(total_base.values[t]), tot_med)
            else:
                piv = _series(url, w.base, [w.num, w.den], dim)
                n, d = piv[w.num], piv[w.den]
                for t in range(lookback, len(n)):
                    nt, dt_ = n.iloc[t], d.iloc[t]
                    for seg in n.columns:
                        if dt_[seg] < SEG_MIN_DEN:
                            continue
                        z, p0 = _binom_z(n[seg].values[t - lookback:t], d[seg].values[t - lookback:t], nt[seg], dt_[seg])
                        rate = nt[seg] / dt_[seg] * 100
                        if abs(z) >= seg_threshold and p0 and abs(rate - p0 * 100) / (p0 * 100) >= SEG_MIN_EFFECT:
                            key = (w.metric, n.index[t])
                            if key not in best or abs(z) > abs(best[key][0]):
                                tot_rate = nt.sum() / max(dt_.sum(), 1e-9) * 100
                                tot_base = n.values[t - lookback:t].sum() / max(d.values[t - lookback:t].sum(), 1e-9) * 100
                                best[key] = (float(z), w, float(tot_rate), float(tot_base))
    out = []
    for (metric, wk), (z, w, val, base) in best.items():
        out.append(Finding(metric, w.label, wk.strftime("%Y-%m-%d"), val, base, (val - base) / base * 100 if base else 0.0,
                           z, "up" if z > 0 else "down", scope="segment"))
    return out


# --------------------------------------------------------------------------- root cause
def investigate(url: str, f: Finding, lookback: int = LOOKBACK, top: int = 3) -> Finding:
    w = next(x for x in WATCHES if x.metric == f.metric)
    week = pd.Timestamp(f.week)
    cands = []
    for dim in w.dims:
        if w.kind == "robust":
            piv = _series(url, w.base, [w.metric], dim)[w.metric]
            if week not in piv.index:
                continue
            i = piv.index.get_loc(week)
            win = piv.iloc[max(0, i - lookback):i]
            actual, expected = piv.iloc[i], win.mean()
            total_delta = actual.sum() - expected.sum()
            overall = total_delta / expected.sum() if expected.sum() else 0.0
            for seg in piv.columns:
                col = win[seg].values
                scale = max(1.4826 * np.median(np.abs(col - np.median(col))), NOISE_FLOOR.get(w.metric, 0.1) * max(np.median(col), 1e-9),
                            SEG_STD_WEIGHT * np.std(piv.iloc[max(0, i - LONG_HISTORY):i][seg].values), np.sqrt(max(np.median(col), 1.0)) if w.metric in COUNT_METRICS else 0.0, 1e-9)
                excess = actual[seg] - expected[seg] * (1 + overall)
                delta = actual[seg] - expected[seg]
                cands.append(Driver(dim, str(seg), float(excess / scale), float(actual[seg]), float(expected[seg]),
                                    float(delta / total_delta * 100) if total_delta else None))
        else:
            piv = _series(url, w.base, [w.num, w.den], dim)
            n, d = piv[w.num], piv[w.den]
            i = n.index.get_loc(week)
            nw, dw = n.iloc[max(0, i - lookback):i], d.iloc[max(0, i - lookback):i]
            total_excess = n.iloc[i].sum() - (nw.sum().sum() / max(dw.sum().sum(), 1e-9)) * d.iloc[i].sum()
            for seg in n.columns:
                p0 = nw[seg].sum() / max(dw[seg].sum(), 1e-9)
                if d.iloc[i][seg] <= 0 or not 0 < p0 < 1:
                    continue
                exp_n = p0 * d.iloc[i][seg]
                z = (n.iloc[i][seg] - exp_n) / np.sqrt(d.iloc[i][seg] * p0 * (1 - p0))
                cands.append(Driver(dim, str(seg), float(z), float(n.iloc[i][seg]), float(exp_n),
                                    float((n.iloc[i][seg] - exp_n) / total_excess * 100) if total_excess else None))
    # a driver must move in the same direction as the headline change and carry a material share of it
    sign = 1 if f.direction == "up" else -1
    # segment-scoped findings are driven by the segment's own deviation, not by its share of a (normal) total change
    good = [c for c in cands if c.z * sign > 0 and (f.scope == "segment" or c.share_of_change_pct is None or c.share_of_change_pct >= 15)]
    f.drivers = sorted(good, key=lambda c: -abs(c.z))[:top]
    return f


def run_watch(url: str, z_threshold: float = Z_THRESHOLD, max_findings: int = 6, llm=None) -> list:
    out = [investigate(url, f) for f in detect(url, z_threshold)[:max_findings]]
    for f in out:
        f.narrative = narrate(f, llm)
    return out


NARRATE_PROMPT = ("You are a retail analyst. Explain this detected anomaly in 2 short sentences for a business manager. "
                  "Use ONLY the numbers in the JSON; do not invent causes beyond what the data shows; say 'cause not determined' "
                  "if no driver is given. Do not add recommendations.\n\n")


def narrate(f: Finding, llm=None) -> str:
    base = f.summary()
    if llm is None:
        return base
    payload = f.as_dict()
    payload["drivers"] = [{**d, "value": safe_label(d["value"])} for d in payload["drivers"]]
    try:
        comp = llm.chat([{"role": "user", "content": NARRATE_PROMPT + json.dumps(payload, default=str)}], max_tokens=160)
        return comp.content or base
    except Exception:
        return base
