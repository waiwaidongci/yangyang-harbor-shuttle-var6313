"""Clause 1: one shared spare bus — position, seats and single-bus invariant."""
from src.dispatch.planner import plan_scenario
from src.dispatch.types import ActionKind, SpareState


def test_position_report_names_shore_and_seat_count(north_heavy, start_north):
    plan = plan_scenario(north_heavy, start_north)
    report = plan.position_report()
    assert len(report) == 6
    assert all(item["shore"] in ("north", "south") for item in report)
    assert all(item["spare_seats_available"] == 20 for item in report)
    # The bus starts at the north shore before window one.
    assert report[0]["shore"] == "north"


def test_only_one_spare_bus_can_act_each_window(north_heavy, start_north):
    plan = plan_scenario(north_heavy, start_north)
    for result in plan.results:
        # Regular shuttles run both shores, but the single spare's extra seats
        # can be offered at one shore at most.
        if result.action.kind == ActionKind.SERVE:
            north_extra = max(0, result.served_north - result.regular_capacity)
            south_extra = max(0, result.served_south - result.regular_capacity)
            assert north_extra == 0 or south_extra == 0
            assert max(north_extra, south_extra) <= result.spare_capacity
        else:
            assert result.spare_capacity == 0
        # Between windows the bus is always at a concrete shore, never mid-crossing.
        assert result.spare_state_before != SpareState.IN_TRANSIT


def test_serve_trip_carries_no_more_than_spare_capacity(north_heavy, start_north):
    plan = plan_scenario(north_heavy, start_north)
    for result in plan.results:
        if result.action.kind == ActionKind.SERVE:
            shore = result.action.origin
            if shore.value == "north":
                extra = result.served_north - result.regular_capacity
            else:
                extra = result.served_south - result.regular_capacity
            assert max(0, extra) <= result.spare_capacity


def test_hold_keeps_bus_at_same_shore(moderate_demand, start_north):
    plan = plan_scenario(moderate_demand, start_north)
    for result in plan.results:
        if result.action.kind == ActionKind.HOLD:
            assert result.spare_state_before == result.spare_state_after
            assert result.spare_capacity == 0
