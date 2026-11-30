"""Clause 4 & 5: deterministic identical scenarios and final-window clearance."""
from src.dispatch.planner import plan_scenario, plan_scenarios
from src.dispatch.types import ActionKind, SpareState


def test_identical_inputs_produce_identical_plans(north_heavy, start_north):
    first = plan_scenario(north_heavy, start_north)
    second = plan_scenario([pair for pair in north_heavy], SpareState.NORTH)
    for left, right in zip(first.results, second.results):
        assert left.action.kind == right.action.kind
        assert left.action.origin == right.action.origin
        assert left.action.destination == right.action.destination
        assert left.spare_capacity == right.spare_capacity
        assert left.leftover_north == right.leftover_north
        assert left.leftover_south == right.leftover_south


def test_plan_scenarios_maps_equal_arrivals_to_equal_actions(moderate_demand, start_north):
    plans = plan_scenarios({"a": moderate_demand, "b": list(moderate_demand)}, start_north)
    assert plans["a"].position_report() == plans["b"].position_report()


def test_every_accepted_scenario_clears_both_queues_in_final_window(moderate_demand, north_heavy,
                                                                    south_heavy, start_north):
    for arrivals in (moderate_demand, north_heavy, south_heavy):
        plan = plan_scenario(arrivals, start_north)
        assert plan.feasible is True
        assert plan.cleared_final_window is True
        assert plan.results[-1].leftover_north == 0
        assert plan.results[-1].leftover_south == 0
        assert plan.failure_reason is None


def test_infeasible_scenario_refuses_handoff(overload, start_north):
    plan = plan_scenario(overload, start_north)
    assert plan.feasible is False
    assert plan.cleared_final_window is False
    assert plan.failure_reason is not None
    assert plan.results[-1].leftover_total > 0


def test_south_heavy_requires_deadhead_pre_positioning(south_heavy, start_north):
    plan = plan_scenario(south_heavy, start_north)
    # Bus starts north; the first move must be an empty crossing to the south.
    assert plan.results[0].action.kind == ActionKind.DEADHEAD
    assert plan.results[0].action.origin.value == "north"
    assert plan.results[0].action.destination.value == "south"
    assert plan.results[0].spare_capacity == 0
    assert plan.results[1].action.kind == ActionKind.SERVE
    assert plan.results[1].action.origin.value == "south"


def test_horizon_and_capacity_validation(start_north):
    import pytest

    with pytest.raises(ValueError):
        plan_scenario([(10, 10)] * 5, start_north)
    with pytest.raises(ValueError):
        plan_scenario([(10, 10)] * 6, start_north, regular_seats=0)
    with pytest.raises(ValueError):
        plan_scenario([(10, 10)] * 6, start_north, initial_leftover=(-1, 0))
    with pytest.raises(ValueError):
        plan_scenario([(-1, 10)] * 6, start_north)
    with pytest.raises(ValueError):
        plan_scenario([(10, 10)] * 6, SpareState.IN_TRANSIT)
