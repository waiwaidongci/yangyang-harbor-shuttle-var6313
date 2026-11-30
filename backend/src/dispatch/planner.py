"""Deterministic spare-bus planner.

Rules implemented here (from the shift handoff brief):

* One spare bus is shared by the two shores. A trip taken in window *t* only
  reaches the opposite shore at the start of window *t+1*; between windows it
  is crossing and cannot dispatch from either shore.
* Every window the regular shuttle departs each shore with a fixed seat count.
* Passengers not carried in a window roll into the next window's queue.
* The spare is only dispatched when it is needed: hold by default, serve the
  queue at its current shore when that queue exceeds regular capacity, and
  deadhead (cross empty) only when holding would make the final-window
  clearance impossible.
* A scenario is acceptable only if both queues are empty after the last
  window ("末窗清队才交班"). Plans are a pure function of the arrival
  sequence, so identical passenger scenarios always get identical plans.

Feasibility is decided by an exact depth-first search over legal action
sequences (at most three choices per six-window horizon), memoized on the
remaining window index, spare position and both queue lengths, so the greedy
"cheapest action that still guarantees clearance" policy is provably valid.
"""
from functools import lru_cache

from dataclasses import replace

from src.dispatch.types import (
    DEFAULT_REGULAR_SEATS,
    DEFAULT_SPARE_SEATS,
    HORIZON,
    ActionKind,
    DispatchAction,
    ScenarioPlan,
    Shore,
    SpareState,
    WindowArrivals,
    WindowResult,
)
from src.dispatch.types import OPPOSITE


def _shore_of_state(state):
    if state == SpareState.IN_TRANSIT:
        return None
    return Shore.NORTH if state == SpareState.NORTH else Shore.SOUTH


def _next_state(action_kind, origin):
    if action_kind == ActionKind.HOLD:
        return SpareState(origin.value)
    # serve and deadhead both cross to the opposite shore, arriving next window
    return SpareState(OPPOSITE[origin].value)


def _board(arrival, action_spare_on_shore, spare_seats,
           regular_seats, leftover_north, leftover_south):
    """Resolve one window: board passengers, roll the rest into the queue."""
    queue_north = leftover_north + arrival.north
    queue_south = leftover_south + arrival.south
    spare_north = spare_seats if action_spare_on_shore == Shore.NORTH else 0
    spare_south = spare_seats if action_spare_on_shore == Shore.SOUTH else 0
    served_north = min(queue_north, regular_seats + spare_north)
    served_south = min(queue_south, regular_seats + spare_south)
    return (served_north, served_south,
            queue_north - served_north, queue_south - served_south)


class _Feasibility:
    """Exact memoized clearance search for a fixed arrival sequence."""

    def __init__(self, arrivals, regular_seats, spare_seats):
        self.arrivals = arrivals
        self.regular = regular_seats
        self.spare = spare_seats

    def can_clear(self, index, state_code, q_north, q_south):
        return self._search(index, state_code, q_north, q_south)

    @lru_cache(maxsize=None)
    def _search(self, index, state_code, q_north, q_south):
        if index == len(self.arrivals):
            return q_north == 0 and q_south == 0
        arrival = self.arrivals[index]
        # Quick reject: even every remaining regular seat plus a spare trip
        # every window cannot carry the queued plus arriving passengers.
        windows_left = len(self.arrivals) - index
        total_demand = q_north + q_south + sum(
            a.north + a.south for a in self.arrivals[index:])
        total_capacity = (self.regular * 2 + self.spare) * windows_left
        if total_demand > total_capacity:
            return False

        # Between windows the spare is always at a concrete shore: a trip taken
        # in the previous window has already arrived by this window's start.
        shore = Shore.NORTH if state_code == SpareState.NORTH.value else Shore.SOUTH
        for kind, offered in (
            (ActionKind.HOLD, 0),
            (ActionKind.SERVE, self.spare),
            (ActionKind.DEADHEAD, 0),
        ):
            _, _, rn, rs = _board(
                arrival, shore if kind == ActionKind.SERVE else None,
                offered, self.regular, q_north, q_south,
            )
            next_state = _next_state(kind, shore)
            if self._search(index + 1, next_state.value, rn, rs):
                return True
        return False


def _candidate_actions(window, state_before):
    """Legal actions from the current spare state, cheapest first."""
    shore = _shore_of_state(state_before)
    if shore is None:
        return []
    hold = DispatchAction(window, ActionKind.HOLD, shore, shore, 0, "default-hold")
    serve = DispatchAction(window, ActionKind.SERVE, shore, OPPOSITE[shore], 0, "pending")
    deadhead = DispatchAction(window, ActionKind.DEADHEAD, shore, OPPOSITE[shore], 0, "pending")
    return hold, serve, deadhead


def plan_scenario(arrival_sequence, initial_state=SpareState.NORTH,
                  regular_seats=DEFAULT_REGULAR_SEATS, spare_seats=DEFAULT_SPARE_SEATS,
                  initial_leftover=(0, 0)):
    """Produce the deterministic six-window plan for one arrival scenario.

    ``arrival_sequence`` must contain exactly :data:`HORIZON` windows. At each
    window the cheapest legal action (hold, then serve, then deadhead) whose
    continuation still clears both queues by the final window is selected.
    """
    arrivals = [
        item if isinstance(item, WindowArrivals) else WindowArrivals(int(item[0]), int(item[1]))
        for item in arrival_sequence
    ]
    if len(arrivals) != HORIZON:
        raise ValueError(f"A handoff plan must cover exactly {HORIZON} windows.")
    if regular_seats <= 0 or spare_seats <= 0:
        raise ValueError("Seat capacities must be positive.")
    if any(v < 0 for v in initial_leftover):
        raise ValueError("Initial leftover queues cannot be negative.")

    search = _Feasibility(arrivals, regular_seats, spare_seats)
    state = initial_state
    if state == SpareState.IN_TRANSIT:
        raise ValueError("The spare must start at a known shore, not in transit.")
    q_n, q_s = initial_leftover
    results = []
    feasible = True
    failure_reason = None

    for index, arrival in enumerate(arrivals):
        window = index + 1
        hold, serve, deadhead = _candidate_actions(window, state)
        shore = _shore_of_state(state)
        queue_here = (q_n + arrival.north) if shore == Shore.NORTH else (q_s + arrival.south)
        needs_seats = queue_here > regular_seats

        def continuation_works(action):
            offered = spare_seats if action.kind == ActionKind.SERVE else 0
            _, _, rn, rs = _board(
                arrival, shore if action.kind == ActionKind.SERVE else None,
                offered, regular_seats, q_n, q_s,
            )
            next_state = _next_state(action.kind, shore)
            return search.can_clear(index + 1, next_state.value, rn, rs)

        if continuation_works(hold):
            chosen = replace(hold, basis="queue-clearable-with-regular-service")
        elif needs_seats and continuation_works(serve):
            chosen = replace(serve, spare_seats=spare_seats,
                             basis="local-queue-exceeds-regular-capacity")
        elif continuation_works(deadhead):
            chosen = replace(deadhead, basis="pre-position-to-clear-opposite-shore-queue")
        else:
            # No continuation clears the queues: keep serving the local
            # queue when useful, otherwise hold, and flag the scenario.
            feasible = False
            failure_reason = "Spare bus cannot clear both shores by the final window."
            if needs_seats:
                chosen = replace(serve, spare_seats=spare_seats,
                                 basis="serve-local-queue-clearance-infeasible")
            else:
                chosen = replace(hold, basis="hold-clearance-infeasible")

        offered = chosen.spare_seats
        serving_shore = shore if chosen.kind == ActionKind.SERVE else None
        served_n, served_s, rn, rs = _board(
            arrival, serving_shore, offered, regular_seats, q_n, q_s,
        )
        q_n, q_s = rn, rs
        next_state = _next_state(chosen.kind, shore)
        results.append(WindowResult(
            window=window, arrivals=arrival, action=chosen,
            spare_state_before=state, spare_state_after=next_state,
            served_north=served_n, served_south=served_s,
            leftover_north=q_n, leftover_south=q_s,
            regular_capacity=regular_seats, spare_capacity=offered,
            spare_seats_held=spare_seats,
        ))
        state = next_state

    cleared = q_n == 0 and q_s == 0
    if not cleared and failure_reason is None:
        feasible = False
        failure_reason = "Queues remain after the final window; shift cannot hand off."
    return ScenarioPlan(
        name="scenario", feasible=feasible and cleared,
        cleared_final_window=cleared, results=results,
        failure_reason=None if cleared else failure_reason,
    )


def plan_scenarios(scenario_map, initial_state=SpareState.NORTH,
                   regular_seats=DEFAULT_REGULAR_SEATS, spare_seats=DEFAULT_SPARE_SEATS,
                   initial_leftover=(0, 0)):
    """Plan every named scenario with the same deterministic policy.

    Because :func:`plan_scenario` is a pure function of the arrival sequence
    and the starting state, two scenarios with identical arrivals and the same
    spare position receive byte-for-byte identical actions.
    """
    return {
        name: plan_scenario(arrivals, initial_state, regular_seats, spare_seats, initial_leftover)
        for name, arrivals in scenario_map.items()
    }
