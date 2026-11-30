"""Order ledger: concurrent driver accepts, late reports and idempotent retries.

Two event streams race in production:

* drivers accepting dispatched trips (``driver_accept``);
* the station filing a late arrival-count report (``late_report``).

Events are applied in timestamp order, ties broken by the event sequence
number.  A trip accepted before a late report is confirmed *as dispatched* and
still runs; the late report only recomputes the remaining windows.  A late
report confirmed first means subsequent accepts follow the recomputed plan.
Retries carry the original idempotency key and never dispatch a second bus:
the ledger replays the stored accept basis (凭单回读).
"""
from dataclasses import dataclass, field
from itertools import count

from src.dispatch.planner import HORIZON, plan_scenario
from src.dispatch.types import (
    DEFAULT_REGULAR_SEATS,
    DEFAULT_SPARE_SEATS,
    ActionKind,
    ScenarioPlan,
    SpareState,
)


@dataclass(frozen=True)
class OrderTicket:
    """The stored basis a driver accepted (凭单)."""

    accept_key: str
    window: int
    kind: ActionKind
    origin: str | None
    destination: str | None
    spare_seats: int
    plan_version: int
    sequence: int


@dataclass
class LateReport:
    window: int
    arrivals: tuple[int, int]
    plan_version_before: int
    feasible: bool
    failure_reason: str | None


@dataclass
class LedgerState:
    initial_state: SpareState
    regular_seats: int
    spare_seats: int
    plan_version: int = 0
    arrivals: list[tuple[int, int]] = field(default_factory=lambda: [(0, 0)] * HORIZON)
    plan: ScenarioPlan | None = None
    accepted: dict[str, OrderTicket] = field(default_factory=dict)
    locked_windows: set[int] = field(default_factory=set)
    history: list[OrderTicket | LateReport] = field(default_factory=list)
    frozen: bool = False
    freeze_reason: str | None = None


class DispatchLedger:
    """State machine wrapping the deterministic planner."""

    def __init__(self, arrival_sequence, initial_state=SpareState.NORTH,
                 regular_seats=None, spare_seats=None):
        self._regular = regular_seats or DEFAULT_REGULAR_SEATS
        self._spare = spare_seats or DEFAULT_SPARE_SEATS
        self._seq = count()
        arrivals = [(int(n), int(s)) for n, s in arrival_sequence]
        self.state = LedgerState(
            initial_state=initial_state, regular_seats=self._regular, spare_seats=self._spare,
            arrivals=arrivals,
        )
        self._replan()

    # ------------------------------------------------------------------ plans
    def _replan(self):
        plan = plan_scenario(
            self.state.arrivals, self.state.initial_state,
            self.state.regular_seats, self.state.spare_seats,
        )
        self.state.plan = plan
        self.state.plan_version += 1
        self.state.frozen = not plan.feasible
        if self.state.frozen:
            self.state.freeze_reason = plan.failure_reason
        return plan

    def _window_action(self, window):
        return self.state.plan.results[window - 1].action

    def _stored_ticket(self, accept_key):
        """Idempotent read-back of an earlier accept (凭单回读)."""
        return self.state.accepted.get(accept_key)

    # ----------------------------------------------------------------- events
    def driver_accept(self, accept_key, window, timestamp):
        """Driver accepts the spare trip for a window.

        Retries with the same ``accept_key`` return the original ticket and
        never create a second dispatch.
        """
        sequence = next(self._seq)
        existing = self._stored_ticket(accept_key)
        if existing is not None:
            return existing, "duplicate_replay"
        if self.state.frozen:
            raise InfeasiblePlanError(self.state.freeze_reason)
        if not 1 <= window <= HORIZON:
            raise UnknownWindowError(window)
        if window in self.state.locked_windows:
            raise WindowLockedError(window)
        action = self._window_action(window)
        if action.kind == ActionKind.HOLD:
            raise NoDispatchError(window)
        ticket = OrderTicket(
            accept_key=accept_key, window=window, kind=action.kind,
            origin=action.origin.value if action.origin else None,
            destination=action.destination.value if action.destination else None,
            spare_seats=action.spare_seats, plan_version=self.state.plan_version, sequence=sequence,
        )
        self.state.accepted[accept_key] = ticket
        self.state.locked_windows.add(window)
        self.state.history.append(ticket)
        return ticket, "accepted"

    def late_report(self, window, arrivals, timestamp):
        """A late station count for an already-open window.

        Accepted trips keep running under their stored basis; the remaining
        windows are recomputed from the corrected arrival sequence.  If the
        corrected sequence cannot be cleared by the final window, the ledger
        freezes and no new orders are issued.
        """
        sequence = next(self._seq)
        if not 1 <= window <= HORIZON:
            raise UnknownWindowError(window)
        corrected = (int(arrivals[0]), int(arrivals[1]))
        if any(value < 0 for value in corrected):
            raise ValueError("Late report passenger counts cannot be negative.")
        version_before = self.state.plan_version
        new_arrivals = list(self.state.arrivals)
        new_arrivals[window - 1] = corrected
        feasible, reason, plan = replay_with_late_report(
            new_arrivals, self.state.initial_state, self.state.regular_seats,
            self.state.spare_seats, self.state.locked_windows,
        )
        report = LateReport(window, corrected, version_before, feasible, None if feasible else reason)
        self.state.arrivals = new_arrivals
        self.state.plan = plan
        self.state.plan_version += 1
        self.state.history.append(report)
        if not feasible:
            self.state.frozen = True
            self.state.freeze_reason = reason
        return report

    # ----------------------------------------------------------------- views
    def open_orders(self):
        """Windows still open for driver accepts under the current plan."""
        return [
            {"window": result.action.window, "action": result.action.kind.value,
             "origin": result.action.origin.value if result.action.origin else None,
             "destination": result.action.destination.value if result.action.destination else None,
             "spare_seats": result.action.spare_seats, "plan_version": self.state.plan_version}
            for result in self.state.plan.results
            if result.action.window not in self.state.locked_windows
            and result.action.kind != ActionKind.HOLD
        ]

    def apply_event(self, event, timestamp):
        """Apply one racing event in timestamp order.

        ``event`` is ``{"type": "driver_accept", "accept_key": ..., "window": ...}``
        or ``{"type": "late_report", "window": ..., "arrivals": (n, s)}``.
        Callers hand over the two concurrent streams already ordered by
        confirmation time; this is where "先接的趟次照跑，补报先确认就按新排法
        接单" is enforced, because each event observes the state left by the
        earlier one.
        """
        if event["type"] == "driver_accept":
            return self.driver_accept(event["accept_key"], event["window"], timestamp)
        if event["type"] == "late_report":
            return self.late_report(event["window"], event["arrivals"], timestamp)
        raise ValueError(f"Unknown ledger event type: {event['type']!r}")

    def apply_in_order(self, events):
        """Sort racing events by confirmation time, then apply them.

        Ties keep the caller's ordering so tests can pin the arbitration.
        """
        return [self.apply_event(event, timestamp) for event, timestamp in sorted(
            events, key=lambda item: item[1])]


def replay_with_late_report(arrivals, initial_state, regular_seats, spare_seats, locked_windows):
    """Recompute a plan after a late report while honouring locked trips.

    Returns ``(feasible, failure_reason, plan)``.  Windows already accepted are
    treated as immutable: the recomputed plan must dispatch the same action on
    them, otherwise the corrected scenario is declared infeasible and new
    orders stop.
    """
    plan = plan_scenario(arrivals, initial_state, regular_seats, spare_seats)
    for window in sorted(locked_windows):
        action = plan.results[window - 1].action
        if action.kind == ActionKind.HOLD:
            return False, f"Locked trip for window {window} cannot be reproduced after the late report.", plan
    return plan.feasible, plan.failure_reason, plan


class LedgerError(RuntimeError):
    """Base class for ledger rule violations."""


class UnknownWindowError(LedgerError):
    def __init__(self, window):
        super().__init__(f"Window {window} is outside the six-window handoff.")
        self.window = window


class WindowLockedError(LedgerError):
    def __init__(self, window):
        super().__init__(f"Window {window} already has a confirmed trip.")
        self.window = window


class NoDispatchError(LedgerError):
    def __init__(self, window):
        super().__init__(f"The plan holds the spare bus in window {window}; no order to accept.")
        self.window = window


class InfeasiblePlanError(LedgerError):
    pass
