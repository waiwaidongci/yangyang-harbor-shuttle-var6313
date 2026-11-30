"""Clause 2: one-window transit and leftover rollover."""
from src.dispatch.planner import plan_scenario
from src.dispatch.types import ActionKind, OPPOSITE


def test_trip_reaches_opposite_shore_only_at_next_window(north_heavy, start_north):
    plan = plan_scenario(north_heavy, start_north)
    for earlier, later in zip(plan.results, plan.results[1:]):
        if earlier.action.kind in (ActionKind.SERVE, ActionKind.DEADHEAD):
            expected_shore = OPPOSITE[earlier.action.origin]
            assert later.spare_state_before == expected_shore


def test_bus_cannot_serve_two_shores_in_one_window(north_heavy, start_north):
    plan = plan_scenario(north_heavy, start_north)
    for result in plan.results:
        if result.action.kind == ActionKind.SERVE:
            north_extra = max(0, result.served_north - result.regular_capacity)
            south_extra = max(0, result.served_south - result.regular_capacity)
            assert north_extra == 0 or south_extra == 0


def test_unserved_passengers_roll_into_next_window(start_north):
    # Window 1: 70 arrive at north, regular takes 62, eight roll over.
    arrivals = [(70, 0), (0, 0), (0, 0), (0, 0), (0, 0), (0, 0)]
    plan = plan_scenario(arrivals, start_north)
    first = plan.results[0]
    assert first.leftover_north == 8
    # Window 2 queue is the rolled-over eight; regular service clears it.
    second = plan.results[1]
    assert second.arrivals.north == 0
    assert second.served_north == 8
    assert second.leftover_north == 0


def test_rollover_accumulates_until_cleared(start_north):
    arrivals = [(70, 0), (70, 0), (0, 0), (0, 0), (0, 0), (0, 0)]
    plan = plan_scenario(arrivals, start_north)
    assert plan.results[0].leftover_north == 8
    assert plan.results[1].leftover_north == 16
    assert plan.cleared_final_window
    assert plan.results[-1].leftover_north == 0
    assert plan.results[-1].leftover_south == 0


def test_queue_accounting_identity(moderate_demand, start_north):
    plan = plan_scenario(moderate_demand, start_north)
    cumulative_arrivals = 0
    cumulative_served = 0
    for result in plan.results:
        cumulative_arrivals += result.arrivals.north + result.arrivals.south
        cumulative_served += result.served_north + result.served_south
        outstanding = result.leftover_north + result.leftover_south
        assert cumulative_arrivals - cumulative_served == outstanding
    assert plan.results[-1].leftover_total == 0
