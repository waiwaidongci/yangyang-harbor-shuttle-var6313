"""End-to-end: VAR backtest errors drive the dispatch envelope and planner."""
import numpy as np
import pytest

from src.dispatch.envelope import DIRECTIONS, planning_envelope, scenarios
from src.dispatch.planner import HORIZON, plan_scenarios
from src.dispatch.types import SpareState
from src.domain.algorithm import fit_forecast
from src.domain.contract import Parameters
from src.domain.fixture import sample_rows
from src.domain.algorithm import evaluate


def _backtest_signed_errors(rows, params):
    """Mirror domain.algorithm.evaluate's rolling six-window backtest."""
    from src.domain.algorithm import DIRECTIONS as ALG_DIRECTIONS

    ordered = sorted(rows, key=lambda row: row["slot"])
    counts = np.asarray(
        [[row[field] for field in ALG_DIRECTIONS] for row in ordered], dtype=float)
    blocks = []
    for cut in range(len(ordered) - 3 * HORIZON, len(ordered), HORIZON):
        _, estimate = fit_forecast(counts[:cut], params.lags)
        actual = counts[cut:cut + HORIZON]
        signed = estimate - actual
        blocks.append([
            {field: float(signed[horizon, column]) for column, field in enumerate(ALG_DIRECTIONS)}
            for horizon in range(HORIZON)
        ])
    return blocks


def test_full_pipeline_forecast_to_cleared_handoff():
    params = Parameters()
    result = evaluate(sample_rows(), params)
    assert result["metrics"]["holdout_passenger_mae"] <= 17

    blocks = _backtest_signed_errors(sample_rows(), params)
    envelope = planning_envelope(result["records"], blocks)
    assert len(envelope) == HORIZON

    plans = plan_scenarios(scenarios(envelope), SpareState.NORTH)
    for name, plan in plans.items():
        # Every planning band must hand off with both shores cleared.
        assert plan.feasible is True, name
        assert plan.cleared_final_window is True, name
        assert plan.results[-1].leftover_total == 0, name


def test_envelope_uses_same_quantile_gate_as_algorithm():
    params = Parameters()
    result = evaluate(sample_rows(), params)
    blocks = _backtest_signed_errors(sample_rows(), params)
    planning_envelope(result["records"], blocks)  # accepts the production shape

    algorithm_margin = result["diagnostics"]["planning_margin_passengers"]
    for direction in DIRECTIONS:
        pooled = np.array([abs(block[horizon][direction])
                           for block in blocks for horizon in range(HORIZON)])
        # The algorithm rounds the margin to six decimals via numeric.number.
        assert float(np.quantile(pooled, 0.8)) == pytest.approx(algorithm_margin[direction])
