"""Core value types for the spare-bus dispatch state machine."""
from dataclasses import dataclass, field
from enum import StrEnum

# Two shores. A bus trip always moves from one shore to the other.
SHORES = ("north", "south")


class Shore(StrEnum):
    NORTH = "north"
    SOUTH = "south"


OPPOSITE = {Shore.NORTH: Shore.SOUTH, Shore.SOUTH: Shore.NORTH}

# The handoff always covers six half-hour windows, matching the VAR horizon.
HORIZON = 6

# Regular (scheduled) shuttle seats per shore per window.
DEFAULT_REGULAR_SEATS = 62
# Seats offered by the single shared spare bus when it runs a trip.
DEFAULT_SPARE_SEATS = 20


class SpareState(StrEnum):
    """Where the single shared spare bus is before a window dispatches."""

    NORTH = "north"
    SOUTH = "south"
    IN_TRANSIT = "in_transit"


class ActionKind(StrEnum):
    HOLD = "hold"            # spare stays at its current shore, no trip
    SERVE = "serve"          # spare carries passengers from its current shore
    DEADHEAD = "deadhead"    # spare crosses empty to pre-position for demand


@dataclass(frozen=True)
class WindowArrivals:
    """Passengers arriving at each shore during one half-hour window."""

    north: int
    south: int

    def __post_init__(self):
        if self.north < 0 or self.south < 0:
            raise ValueError("Passenger arrivals cannot be negative.")

    def get(self, shore):
        return self.north if shore == Shore.NORTH else self.south


@dataclass(frozen=True)
class DispatchAction:
    """What the spare bus does in one window."""

    window: int
    kind: ActionKind
    origin: Shore | None          # shore the bus departs from, if it moves
    destination: Shore | None     # shore it reaches at the next window
    spare_seats: int              # seats offered (0 unless kind == serve)
    basis: str                    # human-readable reason for the decision


@dataclass
class WindowResult:
    """Observed/forecast state after one window resolves."""

    window: int
    arrivals: WindowArrivals
    action: DispatchAction
    spare_state_before: SpareState
    spare_state_after: SpareState
    served_north: int
    served_south: int
    leftover_north: int
    leftover_south: int
    regular_capacity: int
    spare_capacity: int
    spare_seats_held: int

    @property
    def leftover_total(self):
        return self.leftover_north + self.leftover_south


@dataclass
class ScenarioPlan:
    """Full six-window plan for one passenger scenario."""

    name: str
    feasible: bool
    cleared_final_window: bool
    results: list[WindowResult] = field(default_factory=list)
    failure_reason: str | None = None

    @property
    def serve_count(self):
        return sum(r.action.kind == ActionKind.SERVE for r in self.results)

    @property
    def deadhead_count(self):
        return sum(r.action.kind == ActionKind.DEADHEAD for r in self.results)

    def position_report(self):
        """Per-window report of the single shared spare's shore and seats."""
        return [
            {"window": result.window,
             "shore": result.spare_state_before.value,
             "spare_seats_available": result.spare_seats_held,
             "action": result.action.kind.value}
            for result in self.results
        ]
