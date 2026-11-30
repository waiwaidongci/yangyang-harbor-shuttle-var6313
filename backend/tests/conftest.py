"""Pytest configuration and shared fixtures for the dispatch tests."""
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from src.dispatch.planner import HORIZON  # noqa: E402
from src.dispatch.types import SpareState  # noqa: E402


@pytest.fixture()
def start_north():
    return SpareState.NORTH


@pytest.fixture()
def moderate_demand():
    return [(60, 55), (65, 70), (58, 60), (70, 50), (58, 60), (55, 58)]


@pytest.fixture()
def north_heavy():
    # Regular capacity is 62; 72/window forces alternating serve/deadhead.
    return [(72, 40)] * HORIZON


@pytest.fixture()
def south_heavy():
    return [(40, 72)] * HORIZON


@pytest.fixture()
def overload():
    return [(300, 300)] * HORIZON


@pytest.fixture()
def signed_error_blocks():
    """Three backtest origins, six windows each, both directions (signed)."""
    return [
        [{"outbound_count": 2.0, "inbound_count": -1.0},
         {"outbound_count": -4.0, "inbound_count": 3.0},
         {"outbound_count": 1.0, "inbound_count": 2.0},
         {"outbound_count": 5.0, "inbound_count": -2.0},
         {"outbound_count": -3.0, "inbound_count": 1.0},
         {"outbound_count": 2.0, "inbound_count": 4.0}],
        [{"outbound_count": -6.0, "inbound_count": 2.0},
         {"outbound_count": 3.0, "inbound_count": -5.0},
         {"outbound_count": 2.0, "inbound_count": 1.0},
         {"outbound_count": -1.0, "inbound_count": 3.0},
         {"outbound_count": 4.0, "inbound_count": -2.0},
         {"outbound_count": -2.0, "inbound_count": 1.0}],
        [{"outbound_count": 1.0, "inbound_count": -3.0},
         {"outbound_count": 2.0, "inbound_count": 1.0},
         {"outbound_count": -3.0, "inbound_count": 4.0},
         {"outbound_count": 2.0, "inbound_count": 1.0},
         {"outbound_count": -1.0, "inbound_count": 2.0},
         {"outbound_count": 3.0, "inbound_count": -1.0}],
    ]


@pytest.fixture()
def forecast_rows():
    return [
        {"forecast_slot": 1380 + index,
         "outbound_count": 60.0 + index,
         "inbound_count": 55.0 + 0.5 * index}
        for index in range(HORIZON)
    ]
