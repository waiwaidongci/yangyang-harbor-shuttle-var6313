"""Clause 3: reuse the bidirectional six-window backtest error gate."""
import math

import pytest

from src.dispatch.envelope import (
    DIRECTIONS,
    ERROR_QUANTILE,
    error_bands,
    planning_envelope,
    scenarios,
)
from src.dispatch.planner import HORIZON


def test_bands_keep_positive_and_negative_errors(signed_error_blocks):
    bands = error_bands(signed_error_blocks)
    assert len(bands) == HORIZON
    # Window 1 outbound signed errors are 2, -6, 1 -> absolute 6, 2, 1.
    # The 0.8 quantile with numpy-style linear interpolation is 4.4.
    assert bands[0]["outbound_count"] == pytest.approx(4.4)
    # Inbound signed -1, 2, -3 -> absolute 3, 2, 1 -> 2.6.
    assert bands[0]["inbound_count"] == pytest.approx(2.6)


def test_quantile_matches_algorithm_gate(signed_error_blocks):
    # The production algorithm uses np.quantile(..., 0.8); the dispatch
    # envelope must apply the same gate without a numpy dependency.
    import numpy as np

    for horizon in range(HORIZON):
        for column, direction in enumerate(DIRECTIONS):
            values = [abs(block[horizon][direction]) for block in signed_error_blocks]
            expected = float(np.quantile(np.array(values), ERROR_QUANTILE))
            assert bands_value(signed_error_blocks, horizon, direction) == pytest.approx(expected)


def bands_value(blocks, horizon, direction):
    return error_bands(blocks)[horizon][direction]


def test_envelope_applies_whole_margin_to_each_forecast_window(forecast_rows, signed_error_blocks):
    envelope = planning_envelope(forecast_rows, signed_error_blocks)
    for row in envelope:
        for direction in DIRECTIONS:
            point = row["point"][direction]
            margin = row["margin"][direction]
            assert row["high"][direction] == point + margin
            assert row["low"][direction] == max(0.0, point - margin)


def test_low_band_is_never_negative(forecast_rows, signed_error_blocks):
    forecast_rows[0]["outbound_count"] = 1.0  # smaller than its margin (4.4)
    envelope = planning_envelope(forecast_rows, signed_error_blocks)
    assert envelope[0]["low"]["outbound_count"] == 0.0


def test_scenarios_are_integer_arrivals_for_six_windows(forecast_rows, signed_error_blocks):
    envelope = planning_envelope(forecast_rows, signed_error_blocks)
    built = scenarios(envelope)
    assert set(built) == {"point", "high", "low"}
    for sequence in built.values():
        assert len(sequence) == HORIZON
        for arrival in sequence:
            assert isinstance(arrival.north, int) and isinstance(arrival.south, int)
            # Ceil of the high band so planning never under-provisions seats.
            assert arrival.north >= 0 and arrival.south >= 0


def test_high_band_dominates_point_and_low(forecast_rows, signed_error_blocks):
    envelope = planning_envelope(forecast_rows, signed_error_blocks)
    built = scenarios(envelope)
    for point, high, low in zip(built["point"], built["high"], built["low"]):
        assert high.north >= point.north >= low.north
        assert high.south >= point.south >= low.south


def test_envelope_rejects_wrong_horizon(forecast_rows, signed_error_blocks):
    with pytest.raises(ValueError):
        planning_envelope(forecast_rows[:5], signed_error_blocks)
    broken_blocks = [block[:5] for block in signed_error_blocks]
    with pytest.raises(ValueError):
        error_bands(broken_blocks)


def test_non_finite_errors_are_rejected():
    bad = [[{"outbound_count": math.nan, "inbound_count": 1.0}] * HORIZON]
    with pytest.raises(ValueError):
        error_bands(bad)
