"""Deterministic spare-bus dispatch for the two-shore island shuttle.

The package is deliberately self-contained: it consumes the forecasts and
backtest errors produced by :mod:`src.domain.algorithm` but never touches the
database, Redis or FastAPI, so the whole dispatch state machine can be
exercised with plain unit tests.
"""

from src.dispatch.envelope import error_bands, planning_envelope, scenarios
from src.dispatch.ledger import (
    DispatchLedger,
    InfeasiblePlanError,
    NoDispatchError,
    UnknownWindowError,
    WindowLockedError,
    replay_with_late_report,
)
from src.dispatch.planner import (
    DEFAULT_REGULAR_SEATS,
    DEFAULT_SPARE_SEATS,
    HORIZON,
    SpareState,
    WindowArrivals,
    plan_scenario,
    plan_scenarios,
)
from src.dispatch.types import OPPOSITE, ActionKind, Shore

__all__ = [
    "DEFAULT_REGULAR_SEATS",
    "DEFAULT_SPARE_SEATS",
    "HORIZON",
    "OPPOSITE",
    "ActionKind",
    "DispatchLedger",
    "InfeasiblePlanError",
    "NoDispatchError",
    "Shore",
    "SpareState",
    "UnknownWindowError",
    "WindowArrivals",
    "WindowLockedError",
    "error_bands",
    "plan_scenario",
    "plan_scenarios",
    "planning_envelope",
    "replay_with_late_report",
    "scenarios",
]
