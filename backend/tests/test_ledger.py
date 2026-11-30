"""Clauses 6-8: late reports, racing accepts and idempotent retries."""
import pytest

from src.dispatch.ledger import (
    DispatchLedger,
    InfeasiblePlanError,
    NoDispatchError,
    UnknownWindowError,
    WindowLockedError,
    replay_with_late_report,
)
from src.dispatch.types import ActionKind


def test_late_report_recomputes_remaining_windows_and_queues(north_heavy):
    ledger = DispatchLedger(north_heavy)
    report = ledger.late_report(1, (80, 40), timestamp=10)
    assert report.window == 1
    assert report.arrivals == (80, 40)
    assert report.plan_version_before == 1
    assert ledger.state.plan_version == 2
    # The corrected window-1 arrivals are stored and replayed into the plan.
    assert ledger.state.arrivals[0] == (80, 40)
    assert ledger.state.plan.results[0].arrivals.north == 80
    # Recompute changed the dispatch sequence versus the original plan.
    original = DispatchLedger(north_heavy).state.plan
    changed = [
        window for window in range(6)
        if original.results[window].action.kind != ledger.state.plan.results[window].action.kind
    ]
    assert changed


def test_unsolvable_late_report_freezes_new_orders(north_heavy):
    ledger = DispatchLedger(north_heavy)
    report = ledger.late_report(4, (300, 300), timestamp=10)
    assert report.feasible is False
    assert ledger.state.frozen is True
    assert ledger.state.freeze_reason is not None
    with pytest.raises(InfeasiblePlanError):
        ledger.driver_accept("new-key", 2, timestamp=11)


def test_accept_first_then_late_report_trip_keeps_running(north_heavy):
    ledger = DispatchLedger(north_heavy)
    ticket, status = ledger.driver_accept("k-1", 2, timestamp=10)
    assert status == "accepted"
    # A feasible late report arrives after the accept: recompute, do not revoke.
    ledger.late_report(1, (73, 41), timestamp=11)
    assert 2 in ledger.state.locked_windows
    assert ledger.state.accepted["k-1"] == ticket
    assert ticket.kind == ActionKind.SERVE


def test_locked_trip_survives_even_when_replan_would_change_it(north_heavy):
    ledger = DispatchLedger(north_heavy)
    ticket, _ = ledger.driver_accept("k-1", 2, timestamp=10)
    report = ledger.late_report(1, (300, 300), timestamp=11)
    # Replan is infeasible and would no longer reproduce the locked window...
    assert report.feasible is False
    # ...but the accepted trip's stored basis remains readable and unchanged.
    stored = ledger.state.accepted["k-1"]
    assert stored == ticket
    assert stored.window == 2 and stored.kind == ActionKind.SERVE


def test_report_confirmed_first_then_accept_follows_new_plan():
    # South-heavy demand so the first move is a deadhead toward the south.
    initial = [(40, 72)] * 6
    ledger = DispatchLedger(initial)
    first_orders = [(order["window"], order["action"], order["origin"])
                    for order in ledger.open_orders()]
    assert first_orders[0][1:] == ("deadhead", "north")

    # The late report flips the pressure onto the north shore.
    ledger.late_report(1, (90, 40), timestamp=10)
    orders = ledger.open_orders()
    assert orders and orders[0]["origin"] == "north"
    ticket, status = ledger.driver_accept("k-2", orders[0]["window"], timestamp=11)
    assert status == "accepted"
    assert ticket.plan_version == 2
    assert ticket.origin == "north"


def test_retry_with_same_key_replays_ticket_without_second_dispatch(north_heavy):
    ledger = DispatchLedger(north_heavy)
    first, status_one = ledger.driver_accept("retry-key", 2, timestamp=10)
    second, status_two = ledger.driver_accept("retry-key", 2, timestamp=12)
    assert status_one == "accepted"
    assert status_two == "duplicate_replay"
    assert first is second or first == second
    assert len(ledger.state.accepted) == 1
    assert ledger.state.locked_windows == {2}


def test_different_key_cannot_double_book_locked_window(north_heavy):
    ledger = DispatchLedger(north_heavy)
    ledger.driver_accept("k-a", 2, timestamp=10)
    with pytest.raises(WindowLockedError):
        ledger.driver_accept("k-b", 2, timestamp=11)


def test_accepting_a_hold_window_is_rejected(moderate_demand):
    ledger = DispatchLedger(moderate_demand)
    with pytest.raises(NoDispatchError):
        ledger.driver_accept("k-hold", 1, timestamp=10)


def test_window_outside_six_window_handoff_is_rejected(north_heavy):
    ledger = DispatchLedger(north_heavy)
    with pytest.raises(UnknownWindowError):
        ledger.driver_accept("k-x", 7, timestamp=10)
    with pytest.raises(UnknownWindowError):
        ledger.late_report(0, (10, 10), timestamp=10)


def test_apply_in_order_arbitrates_by_confirmation_timestamp(north_heavy):
    accept_event = {"type": "driver_accept", "accept_key": "race", "window": 2}
    # A mild, still-feasible correction so both orderings can complete.
    report_event = {"type": "late_report", "window": 1, "arrivals": (70, 40)}

    accept_first = DispatchLedger(north_heavy)
    out = accept_first.apply_in_order([(report_event, 11), (accept_event, 10)])
    assert out[0][0].accept_key == "race"  # accept applied first despite list order

    report_first = DispatchLedger(north_heavy)
    out_b = report_first.apply_in_order([(accept_event, 11), (report_event, 10)])
    # Events are applied by timestamp, so the report (t=10) lands first and
    # bumps the plan version before the accept (t=11) is evaluated.
    report, (ticket, _status) = out_b
    assert report.plan_version_before == 1
    assert ticket.plan_version == 2


def test_replay_helper_flags_locked_window_that_changes_to_hold():
    arrivals = [(72, 40)] * 6
    feasible, reason, plan = replay_with_late_report(
        arrivals, ledger_initial_state(), 62, 20, locked_windows={2})
    assert feasible is True
    # A corrected sequence where window 2 no longer needs a dispatch breaks
    # the locked trip, so new orders must stop.
    corrected = [(40, 40)] * 6
    feasible_b, reason_b, plan_b = replay_with_late_report(
        corrected, ledger_initial_state(), 62, 20, locked_windows={2})
    assert feasible_b is False
    assert "window 2" in reason_b


def ledger_initial_state():
    from src.dispatch.types import SpareState
    return SpareState.NORTH


def test_negative_late_report_is_rejected(north_heavy):
    ledger = DispatchLedger(north_heavy)
    with pytest.raises(ValueError):
        ledger.late_report(1, (-5, 10), timestamp=10)
