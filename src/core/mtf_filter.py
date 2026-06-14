"""
Multi-Timeframe Curvature & Inflection Filter.

For every signal generated on a fast timeframe (M15/M30) this filter
computes the second derivative of price on all configured timeframes
(M15, M30, H1, H4) and scores how many of them show the same inflection
(concave→convex for BUY, convex→concave for SELL) simultaneously.

Background
----------
Let P(t) be the EMA of closing prices.

  First derivative  v[i] = P[i] - P[i-1]       (velocity / momentum)
  Second derivative a[i] = v[i] - v[i-1]        (acceleration / curvature)

When a[i] crosses zero:
  negative → positive  (concave → convex)  →  price is decelerating downward
                                               and starting to accelerate upward.
                                               Classic bottom / reversal zone → BUY.
  positive → negative  (convex → concave)  →  deceleration of uptrend turning
                                               into downward acceleration → SELL.

If this inflection appears on M15, M30, H1 AND H4 at roughly the same moment,
the market structure is genuinely turning — not just noise on one timeframe.

Scoring
-------
Each timeframe is scored 0–2:
  2  →  inflection in the expected direction (sign change in last SIGN_WINDOW bars)
  1  →  curvature already in the expected direction (no fresh inflection but aligned)
  0  →  curvature in the wrong direction or insufficient data

A signal is accepted when total score / max_possible_score >= SCORE_THRESHOLD.
"""

from typing import Dict, List, Optional, Tuple

from src.logger import get_logger

logger = get_logger("mtf_filter")

# Timeframes checked, ordered from fastest to slowest.
# Entry TF is always included so its own curvature is part of the score.
ALL_TIMEFRAMES: List[str] = ["M15", "M30", "H1", "H4"]

# EMA period for derivative computation — shorter than the trend EMA (21 is a
# good compromise: responsive enough to catch turns, smooth enough to avoid noise)
EMA_PERIOD: int = 21

# Number of bars used to smooth the second derivative before sign-change detection
SMOOTH_BARS: int = 3

# Look this many bars back to detect a sign change (inflection)
SIGN_WINDOW: int = 6

# Fraction of maximum score required to accept the signal
# 0.5 = at least half the timeframes agree (permissive)
# 0.75 = three quarters must agree (strict)
SCORE_THRESHOLD: float = 0.5


# ---------------------------------------------------------------------------
# Pure numerical helpers
# ---------------------------------------------------------------------------

def _ema_series(closes: List[float], period: int) -> List[float]:
    """Return the full EMA series (same length as closes, NaN-padded at start)."""
    if len(closes) < period:
        return []
    k = 2.0 / (period + 1)
    seed = sum(closes[:period]) / period
    result = [float("nan")] * (period - 1) + [seed]
    for price in closes[period:]:
        seed = price * k + seed * (1 - k)
        result.append(seed)
    return result


def _smooth(series: List[float], n: int) -> List[float]:
    """Simple rolling average of length n."""
    out = []
    for i in range(len(series)):
        window = series[max(0, i - n + 1): i + 1]
        out.append(sum(window) / len(window))
    return out


def _curvature_state(closes: List[float]) -> Dict:
    """
    Compute the second derivative state of the EMA series.

    Returns a dict with:
      velocity    – smoothed first derivative (last value)
      acceleration – smoothed second derivative (last value)
      curvature   – 'convex' | 'concave' | 'flat'
      inflection  – 'up' (concave→convex) | 'down' (convex→concave) | None
      score_buy   – 0/1/2  (how much this TF supports a BUY)
      score_sell  – 0/1/2  (how much this TF supports a SELL)
    """
    result: Dict = {
        "velocity": None,
        "acceleration": None,
        "curvature": "flat",
        "inflection": None,
        "score_buy": 0,
        "score_sell": 0,
    }

    min_bars = EMA_PERIOD + SIGN_WINDOW + SMOOTH_BARS + 5
    if len(closes) < min_bars:
        return result

    ema = _ema_series(closes, EMA_PERIOD)
    valid = [v for v in ema if not (isinstance(v, float) and v != v)]  # drop NaN

    if len(valid) < SIGN_WINDOW + SMOOTH_BARS + 3:
        return result

    # First derivative
    v = [valid[i] - valid[i - 1] for i in range(1, len(valid))]

    # Second derivative (acceleration)
    a = [v[i] - v[i - 1] for i in range(1, len(v))]

    if len(a) < SIGN_WINDOW + SMOOTH_BARS:
        return result

    # Smooth the acceleration to reduce high-frequency noise
    a_smooth = _smooth(a, SMOOTH_BARS)

    # Current state
    current_accel = a_smooth[-1]
    result["velocity"] = round(v[-1], 8)
    result["acceleration"] = round(current_accel, 8)

    if abs(current_accel) < 1e-10:
        result["curvature"] = "flat"
    elif current_accel > 0:
        result["curvature"] = "convex"
    else:
        result["curvature"] = "concave"

    # Inflection detection: compare the average acceleration in the "past" half vs
    # the "recent" half of a 2×SIGN_WINDOW look-back window.
    # Using window averages instead of individual zero-crossings makes this robust
    # against transient EMA spikes that occur when a long trend suddenly reverses.
    #
    # Layout: |<-- past_window (SIGN_WINDOW bars) -->|<-- recent_window (SIGN_WINDOW bars) -->| now
    if len(a_smooth) >= SIGN_WINDOW * 2 + 1:
        recent_window = a_smooth[-SIGN_WINDOW:]
        past_window = a_smooth[-(SIGN_WINDOW * 2):-SIGN_WINDOW]

        past_avg = sum(past_window) / len(past_window)
        recent_avg = sum(recent_window) / len(recent_window)

        # Require a meaningful magnitude difference to avoid noise near zero
        magnitude = max(abs(past_avg), abs(recent_avg))
        min_magnitude = 1e-9  # near-zero series → no inflection claim

        if magnitude > min_magnitude:
            if past_avg < 0 and recent_avg > 0:
                # Concave → convex transition: only accept if velocity is now upward.
                # Guards against EMA transients mid-downtrend.
                if v and v[-1] > 0:
                    result["inflection"] = "up"
            elif past_avg > 0 and recent_avg < 0:
                # Convex → concave transition: only accept if velocity is now downward.
                if v and v[-1] < 0:
                    result["inflection"] = "down"

        result["_past_avg_accel"] = round(past_avg, 8)
        result["_recent_avg_accel"] = round(recent_avg, 8)

    # Track velocity direction (sign of first derivative)
    velocity_positive = (v[-1] > 0) if v else None
    result["velocity_positive"] = velocity_positive

    # --- Score for BUY ---
    # 2: fresh concave→convex inflection (within SIGN_WINDOW bars)
    # 1: curvature convex (positive accel) OR flat with positive velocity (steady uptrend)
    # 0: curvature concave with negative velocity (falling and accelerating down)
    if result["inflection"] == "up":
        result["score_buy"] = 2
    elif result["curvature"] == "convex":
        result["score_buy"] = 1
    elif result["curvature"] == "flat" and velocity_positive:
        result["score_buy"] = 1  # linear uptrend — no curvature but moving right direction
    elif result["curvature"] == "concave" and velocity_positive:
        result["score_buy"] = 1  # decelerating but still rising — caution but not a veto

    # --- Score for SELL ---
    # 2: fresh convex→concave inflection
    # 1: curvature concave (negative accel) OR flat with negative velocity
    # 0: curvature convex with positive velocity (rising and accelerating)
    if result["inflection"] == "down":
        result["score_sell"] = 2
    elif result["curvature"] == "concave":
        result["score_sell"] = 1
    elif result["curvature"] == "flat" and velocity_positive is False:
        result["score_sell"] = 1
    elif result["curvature"] == "convex" and velocity_positive is False:
        result["score_sell"] = 1  # decelerating downward — still falling

    return result


# ---------------------------------------------------------------------------
# Multi-timeframe filter
# ---------------------------------------------------------------------------

class MultiTimeframeFilter:
    """
    Scores curvature/inflection alignment across M15, M30, H1, H4.

    Each timeframe contributes 0–2 points.  Total ≥ SCORE_THRESHOLD × max
    is required for the signal to be accepted.

    Usage:
        mtf = MultiTimeframeFilter(mt5_service)
        aligned, report = await mtf.check("EURUSD", "buy", entry_timeframe="M15")
    """

    def __init__(self, mt5_service):
        self._mt5 = mt5_service

    async def check(
        self,
        symbol: str,
        direction: str,
        entry_timeframe: str = "M15",
    ) -> Tuple[bool, Dict]:
        """
        Returns (aligned: bool, report: dict).

        aligned=True  →  curvature/inflection alignment is strong enough to trade.
        report        →  per-TF breakdown with velocity, acceleration, inflection state.
        """
        is_buy = direction == "buy"
        report: Dict = {
            "symbol": symbol,
            "direction": direction,
            "entry_tf": entry_timeframe,
            "tfs": {},
            "total_score": 0,
            "max_score": 0,
            "threshold": SCORE_THRESHOLD,
        }

        for tf in ALL_TIMEFRAMES:
            candles = await self._mt5.get_historical_data(symbol, tf, 200)
            if not candles:
                report["tfs"][tf] = {"error": "no data", "score": 0}
                report["max_score"] += 2
                continue

            closes = [float(c["close"]) for c in candles]
            state = _curvature_state(closes)

            score = state["score_buy"] if is_buy else state["score_sell"]
            report["tfs"][tf] = {
                "curvature": state["curvature"],
                "inflection": state["inflection"],
                "velocity": state["velocity"],
                "acceleration": state["acceleration"],
                "score": score,
                "is_entry_tf": tf == entry_timeframe,
            }
            report["total_score"] += score
            report["max_score"] += 2

            _infl = state["inflection"] or "none"
            logger.debug(
                f"MTF {symbol}/{tf}: curv={state['curvature']} "
                f"infl={_infl} score={score}"
            )

        if report["max_score"] == 0:
            report["result"] = "no_data"
            return False, report

        ratio = report["total_score"] / report["max_score"]
        report["score_ratio"] = round(ratio, 3)
        is_aligned = ratio >= SCORE_THRESHOLD
        report["result"] = "aligned" if is_aligned else "rejected"

        # Highlight which TFs show actual inflection (not just curvature)
        inflection_tfs = [
            tf for tf, d in report["tfs"].items()
            if d.get("inflection") in ("up" if is_buy else "down",)
        ]
        report["inflection_tfs"] = inflection_tfs

        logger.info(
            f"MTF {symbol} {direction}: score={report['total_score']}/{report['max_score']} "
            f"({ratio:.0%}) inflections={inflection_tfs} → {'PASS' if is_aligned else 'SKIP'}"
        )
        return is_aligned, report
