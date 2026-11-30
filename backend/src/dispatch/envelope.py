"""Forecast error envelope.

The VAR backtest in :mod:`src.domain.algorithm` rolls six-window origins in
both directions.  The handoff brief requires reusing the *same* error gate on
the live forecast: every signed backtest error (positive and negative) is
pooled, its 80th percentile taken per direction and forecast horizon, and the
margin is applied whole to each of the six forecast windows to build high and
low planning scenarios.
"""
import math

from src.dispatch.planner import HORIZON
from src.dispatch.types import WindowArrivals
from src.domain.numeric import number

DIRECTIONS = ("outbound_count", "inbound_count")
# Algorithm forecast records expose the same flows under *_passengers keys.
FORECAST_ALIASES = {
    "outbound_count": ("outbound_count", "outbound_passengers"),
    "inbound_count": ("inbound_count", "inbound_passengers"),
}
# Same quantile gate as domain.algorithm.evaluate's planning margin.
ERROR_QUANTILE = 0.8
SCENARIO_POINT = "point"
SCENARIO_HIGH = "high"
SCENARIO_LOW = "low"


def _pick(row, aliases):
    for key in aliases:
        if key in row:
            return float(row[key])
    raise KeyError(f"Forecast row is missing one of the fields: {', '.join(aliases)}")


def _as_matrix(rows, fields):
    matrix = [[float(row[field]) for field in fields] for row in rows]
    if any(not math.isfinite(v) for row in matrix for v in row):
        raise ValueError("Backtest errors must be finite numbers.")
    return matrix


def error_bands(backtest_errors, quantile=ERROR_QUANTILE):
    """Per-horizon, per-direction absolute error margin.

    ``backtest_errors`` is a sequence of origin blocks, each a list of six
    window rows whose fields are the two directions; rows hold the *signed*
    forecast-minus-actual errors so both signs stay in the pool.  Returns a list
    of six ``{direction: margin}`` mappings.
    """
    blocks = [_as_matrix(block, DIRECTIONS) for block in backtest_errors]
    if not blocks or any(len(block) != HORIZON for block in blocks):
        raise ValueError(f"Backtest must provide {HORIZON}-window error blocks for both directions.")
    bands = []
    for horizon in range(HORIZON):
        pooled = list(zip(*(block[horizon] for block in blocks)))
        row = {}
        for direction, errors in zip(DIRECTIONS, pooled):
            ordered = sorted(abs(error) for error in errors)
            rank = quantile * (len(ordered) - 1)
            low = math.floor(rank)
            high = math.ceil(rank)
            if low == high:
                margin = ordered[low]
            else:
                margin = ordered[low] + (rank - low) * (ordered[high] - ordered[low])
            row[direction] = number(margin)
        bands.append(row)
    return bands


def planning_envelope(forecast_rows, backtest_errors, quantile=ERROR_QUANTILE):
    """Attach the error margin to a six-window forecast and derive scenarios.

    Each forecast row needs the two directional passenger fields.  Low-band
    passengers are clamped at zero because counts cannot be negative.
    """
    if len(forecast_rows) != HORIZON:
        raise ValueError(f"The forecast must cover exactly {HORIZON} windows.")
    bands = error_bands(backtest_errors, quantile)
    windows = []
    for horizon, (forecast, band) in enumerate(zip(forecast_rows, bands), start=1):
        point = {direction: _pick(forecast, FORECAST_ALIASES[direction])
                 for direction in DIRECTIONS}
        if any(not math.isfinite(v) for v in point.values()):
            raise ValueError("Forecast passenger counts must be finite numbers.")
        windows.append({
            "window": horizon,
            "forecast_slot": forecast.get("forecast_slot"),
            "point": {direction: number(value) for direction, value in point.items()},
            "margin": band,
            "high": {direction: number(point[direction] + band[direction]) for direction in DIRECTIONS},
            "low": {direction: number(max(0.0, point[direction] - band[direction])) for direction in DIRECTIONS},
        })
    return windows


def _to_arrivals(window_rows, band):
    sequence = []
    for row in window_rows:
        values = row[band]
        sequence.append(WindowArrivals(
            north=int(math.ceil(values[DIRECTIONS[0]])),
            south=int(math.ceil(values[DIRECTIONS[1]])),
        ))
    return sequence


def scenarios(envelope):
    """Build the point/high/low integer arrival scenarios for the planner."""
    return {
        SCENARIO_POINT: _to_arrivals(envelope, "point"),
        SCENARIO_HIGH: _to_arrivals(envelope, "high"),
        SCENARIO_LOW: _to_arrivals(envelope, "low"),
    }
