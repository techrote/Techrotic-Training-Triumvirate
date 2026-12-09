"""Deterministic logistics, cooperative work and partial observation.

Proposals are admitted before environmental changes and delayed execution.
Model or scripted policy text never decides whether a command succeeded.
"""

from __future__ import annotations

from collections.abc import Sequence
from copy import copy, deepcopy
from dataclasses import dataclass, field

from techrotic_training_triumvirate.schemas import JsonObject, JsonValue

from .model import (
    CAPABILITIES,
    MAX_ACTIONS,
    MOVE_COST,
    RESOURCES,
    Action,
    CellSpec,
    ObjectiveSpec,
    Position,
    Scenario,
    UnitSpec,
    WorldLabError,
    json_hash,
    pos_json,
    stock_json,
)


def distance(a: Position, b: Position) -> int:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _copy_records(records: Sequence[JsonObject]) -> list[JsonValue]:
    return [deepcopy(record) for record in records]


@dataclass(slots=True)
class CellState:
    terrain: str
    resources: dict[str, int]
    hazard: str

    @classmethod
    def from_spec(cls, spec: CellSpec) -> CellState:
        return cls(spec.terrain, dict(spec.resources), spec.hazard)

    @property
    def passable(self) -> bool:
        return self.terrain != "water" and self.hazard != "flood"


@dataclass(slots=True)
class UnitState:
    spec: UnitSpec
    position: Position
    energy: int
    cargo: dict[str, int]
    order: Action | None = None
    remaining: int = 0


@dataclass(slots=True)
class ObjectiveState:
    spec: ObjectiveSpec
    inventory: dict[str, int] = field(default_factory=dict)
    work_done: int = 0
    supplied: bool = False
    status: str = "pending"


class WorldLabAuthority:
    """Own one finite experimental world without any model execution."""

    def __init__(self, scenario: Scenario | JsonObject) -> None:
        # Python dataclass construction cannot bypass document validation.
        self.scenario = Scenario.from_dict(
            scenario.to_dict() if isinstance(scenario, Scenario) else scenario
        )
        self._scenario_hash = self.scenario.content_hash()
        self.tick = 0
        self.generation = 0
        self.status = "running"
        self._cells = {
            cell.position: CellState.from_spec(cell) for cell in self.scenario.cells
        }
        self._units = {
            s.id: UnitState(s, s.position, s.energy, dict(s.cargo))
            for s in self.scenario.units
        }
        self._objectives = {
            spec.id: ObjectiveState(spec) for spec in self.scenario.objectives
        }
        self._events: list[JsonObject] = []
        self._event_history_hash = json_hash(
            {"schema": "ttt.worldlab.event-chain", "version": 1}
        )
        self._public_event_sequence = 0
        self._private_event_sequence = 0
        self._step_events: list[JsonObject] = []
        self._feedback: list[JsonObject] = []
        self._known_cells: dict[Position, JsonObject] = {}
        self._known_objectives: dict[str, JsonObject] = {}
        self._visible: set[Position] = set()
        self._extra_visible: set[Position] = set()
        self._seen_ids: set[str] = set()
        self._fired_events: set[str] = set()
        self._consumed = dict.fromkeys(RESOURCES, 0)
        self._destroyed = dict.fromkeys(RESOURCES, 0)
        self._initial_resources = self._resources_in_world()
        self._refresh_visibility()

    def _resources_in_world(self) -> dict[str, int]:
        total = dict.fromkeys(RESOURCES, 0)
        for cell in self._cells.values():
            for resource, amount in cell.resources.items():
                total[resource] += amount
        for unit in self._units.values():
            for resource, amount in unit.cargo.items():
                total[resource] += amount
        for obj in self._objectives.values():
            for resource, amount in obj.inventory.items():
                total[resource] += amount
        return total

    def resource_ledger(self) -> JsonObject:
        """Observer-only conserved mass ledger including destruction and work."""
        present = self._resources_in_world()
        return {
            "initial": stock_json(self._initial_resources),
            "present": stock_json(present),
            "consumed": stock_json(self._consumed),
            "destroyed": stock_json(self._destroyed),
            "balanced": all(
                present[r] + self._consumed[r] + self._destroyed[r]
                == self._initial_resources[r]
                for r in RESOURCES
            ),
        }

    @property
    def done(self) -> bool:
        return self.status != "running"

    @property
    def success(self) -> bool:
        return self.status == "success"

    def _emit(
        self,
        kind: str,
        *,
        unit: UnitState | None = None,
        action: Action | None = None,
        position: Position | None = None,
        code: str = "OK",
        message: str = "",
        data: JsonObject | None = None,
        public: bool | None = None,
    ) -> None:
        if public is None:
            public = unit is not None or position in self._visible
        if public:
            self._public_event_sequence += 1
            event_id = f"event-public-{self._public_event_sequence:06d}"
        else:
            self._private_event_sequence += 1
            event_id = f"event-private-{self._private_event_sequence:06d}"
        event: JsonObject = {
            "id": event_id,
            "tick": self.tick,
            "kind": kind,
            "unit_id": None if unit is None else unit.spec.id,
            "action_id": None if action is None else action.id,
            "position": None if position is None else pos_json(position),
            "code": code,
            "message": message,
            "data": data or {},
            "visibility": "commander" if public else "observer",
        }
        self._events.append(event)
        self._step_events.append(event)
        self._event_history_hash = json_hash(
            {"previous": self._event_history_hash, "event": event}
        )

    def _unit_json(self, unit: UnitState) -> JsonObject:
        status = "idle"
        order: JsonObject | None = None
        if unit.order is not None:
            names = {
                "move": "moving",
                "gather": "gathering",
                "deposit": "depositing",
                "transfer": "transferring",
                "work": "working",
                "scout": "scouting",
                "rest": "resting",
            }
            status = names.get(unit.order.op, "idle")
            order = unit.order.to_dict()
            for key in ("protocol", "generation", "unit_id"):
                del order[key]
        return {
            "id": unit.spec.id,
            "name": unit.spec.name,
            "role": unit.spec.role,
            "position": pos_json(unit.position),
            "capabilities": list(CAPABILITIES[unit.spec.role]),
            "energy": unit.energy,
            "max_energy": unit.spec.max_energy,
            "capacity": unit.spec.capacity,
            "cargo": stock_json(unit.cargo),
            "status": status,
            "order": order,
        }

    def _cell_json(self, position: Position) -> JsonObject:
        cell = self._cells[position]
        return {
            "x": position[0],
            "y": position[1],
            "terrain": cell.terrain,
            "move_cost": MOVE_COST[cell.terrain],
            "passable": cell.passable,
            "resources": stock_json(cell.resources),
            "hazard": cell.hazard,
            "observed_tick": self.tick,
            "current": True,
        }

    def _objective_json(self, obj: ObjectiveState, *, visible: bool) -> JsonObject:
        result = obj.spec.to_dict()
        result.update(
            {
                "inventory": stock_json(obj.inventory) if visible else None,
                "work_done": obj.work_done if visible else None,
                "supplied": obj.supplied if visible else None,
                "status": obj.status,
                "observed_tick": self.tick if visible else None,
                "current": visible,
            }
        )
        return result

    def _refresh_visibility(self) -> None:
        visible = set(self._extra_visible)
        for unit in self._units.values():
            radius = 3 if unit.spec.role == "scout" else 2
            visible.update(
                p for p in self._cells if distance(unit.position, p) <= radius
            )
        self._visible = visible
        for point in sorted(visible):
            self._known_cells[point] = self._cell_json(point)
        for id, obj in self._objectives.items():
            if obj.spec.position in visible:
                self._known_objectives[id] = self._objective_json(obj, visible=True)

    def commander_observation(self) -> JsonObject:
        """Current/remembered observations and explicitly public mission facts.

        No scheduled event, seed, complete-state hash or undiscovered tile enters
        this projection. Reading it never changes the world.
        """
        cells: list[JsonValue] = []
        for point in sorted(self._known_cells, key=lambda p: (p[1], p[0])):
            cell = deepcopy(self._known_cells[point])
            cell["current"] = point in self._visible
            cells.append(cell)
        objectives: list[JsonValue] = []
        for id, obj in self._objectives.items():
            remembered = self._known_objectives.get(id)
            projection = (
                deepcopy(remembered)
                if remembered is not None
                else self._objective_json(obj, visible=False)
            )
            projection["current"] = obj.spec.position in self._visible
            # Mission status is broadcast; local quantities remain last-seen.
            projection["status"] = obj.status
            objectives.append(projection)
        return {
            "schema": "ttt.worldlab.observation",
            "version": 1,
            "scenario_id": self.scenario.id,
            "title": self.scenario.title,
            "tick": self.tick,
            "generation": self.generation,
            "width": self.scenario.width,
            "height": self.scenario.height,
            "max_ticks": self.scenario.max_ticks,
            "status": self.status,
            "units": [self._unit_json(u) for u in self._units.values()],
            "cells": cells,
            "objectives": objectives,
            "feedback": _copy_records(self._feedback),
            "events": _copy_records(
                [e for e in self._step_events if e["visibility"] == "commander"]
            ),
        }

    def _snapshot(self, *, history: bool) -> JsonObject:
        return {
            "schema": "ttt.worldlab.state",
            "version": 1,
            "scenario_id": self.scenario.id,
            "scenario_hash": self._scenario_hash,
            "title": self.scenario.title,
            "tick": self.tick,
            "generation": self.generation,
            "width": self.scenario.width,
            "height": self.scenario.height,
            "max_ticks": self.scenario.max_ticks,
            "status": self.status,
            "units": [self._unit_json(u) for u in self._units.values()],
            "cells": [
                self._cell_json(p)
                for p in sorted(self._cells, key=lambda p: (p[1], p[0]))
            ],
            "objectives": [
                self._objective_json(o, visible=True) for o in self._objectives.values()
            ],
            "events": _copy_records(self._events) if history else [],
            "event_count": len(self._events),
            "event_history_hash": self._event_history_hash,
            "scheduled_events": [e.to_dict() for e in self.scenario.events],
            "fired_events": [event_id for event_id in sorted(self._fired_events)],
            "seen_action_ids": [action_id for action_id in sorted(self._seen_ids)],
            "pending": [
                {
                    "unit_id": id,
                    "action": unit.order.to_dict(),
                    "remaining": unit.remaining,
                }
                for id, unit in self._units.items()
                if unit.order is not None
            ],
            "resource_ledger": self.resource_ledger(),
            "commander_observation": self.commander_observation(),
        }

    def private_snapshot(self) -> JsonObject:
        """Full observer/replay snapshot. Never use as commander input."""
        return self._snapshot(history=True)

    def state_hash(self) -> str:
        """Bind current state and the full event hash chain without rehashing logs.

        This versioned identity is distinct from hashing the verbose observer
        snapshot. The latter includes the event text for independent readback;
        this identity commits to the identical history via its chain digest and
        count, avoiding quadratic full-log copying on each tick.
        """
        return json_hash(
            {
                "schema": "ttt.worldlab.state-identity",
                "version": 1,
                "state": self._snapshot(history=False),
            }
        )

    def fork(self) -> WorldLabAuthority:
        """Detach current state while sharing immutable historical event records.

        Event dictionaries are append-only implementation details and never
        escape without a deep copy. Each branch gets its own event list, digest,
        counters, observations and mutable world state; validated Scenario and
        existing event values can therefore be shared safely. This supports
        transactional recording without quadratic history cloning.
        """
        branch = copy(self)
        branch._cells = deepcopy(self._cells)
        branch._units = deepcopy(self._units)
        branch._objectives = deepcopy(self._objectives)
        branch._events = self._events.copy()
        branch._step_events = deepcopy(self._step_events)
        branch._feedback = deepcopy(self._feedback)
        branch._known_cells = deepcopy(self._known_cells)
        branch._known_objectives = deepcopy(self._known_objectives)
        branch._visible = self._visible.copy()
        branch._extra_visible = self._extra_visible.copy()
        branch._seen_ids = self._seen_ids.copy()
        branch._fired_events = self._fired_events.copy()
        branch._consumed = self._consumed.copy()
        branch._destroyed = self._destroyed.copy()
        branch._initial_resources = self._initial_resources.copy()
        return branch

    def _receipt(
        self, action: Action | None, code: str, message: str, index: int = 0
    ) -> JsonObject:
        return {
            "id": action.id if action else f"invalid-{self.tick}-{index}",
            "unit_id": action.unit_id if action else "unknown",
            "op": action.op if action else "invalid",
            "accepted": code == "ACCEPTED",
            "code": code,
            "message": message,
            "tick": self.tick,
            "generation": self.generation,
        }

    def _validate(self, action: Action) -> tuple[str, str] | None:
        if self.done:
            return "WORLD_FINISHED", "The finite scenario has finished."
        if action.generation != self.generation:
            return "STALE_GENERATION", "Read the current observation before acting."
        unit = self._units.get(action.unit_id)
        if unit is None:
            return "UNKNOWN_UNIT", "That friendly unit is not available."
        if unit.order is not None and action.op not in {"cancel", "wait"}:
            return "UNIT_BUSY", "The unit has an active order; cancel it explicitly."
        if action.op == "cancel" and unit.order is None:
            return "NO_ACTIVE_ORDER", "The unit has no order to cancel."
        if action.op in {"move", "gather", "scout", "work"} and unit.energy < 1:
            return "ENERGY_DEPLETED", "The unit needs rest before exertion."
        if action.op == "move":
            assert action.target is not None
            if distance(unit.position, action.target) != 1:
                return "NOT_ADJACENT", "Movement requires an adjacent cardinal tile."
        if action.op == "scout" and "scout" not in CAPABILITIES[unit.spec.role]:
            return "CAPABILITY_MISMATCH", "Wide reconnaissance requires a scout."
        if action.op == "gather":
            assert action.amount is not None and action.resource is not None
            if sum(unit.cargo.values()) + action.amount > unit.spec.capacity:
                return "CARGO_FULL", "Requested collection exceeds cargo capacity."
            available = self._cells[unit.position].resources.get(action.resource, 0)
            if available < action.amount:
                return "RESOURCE_UNAVAILABLE", "Insufficient material at this tile."
        if action.op in {"deposit", "transfer"}:
            assert action.amount is not None and action.resource is not None
            if unit.cargo.get(action.resource, 0) < action.amount:
                return "INSUFFICIENT_CARGO", "The unit does not carry that amount."
        if action.op in {"deposit", "work"}:
            assert action.target_id is not None
            obj = self._objectives.get(action.target_id)
            if obj is None:
                return "UNKNOWN_TARGET", "Unknown declared objective."
            if distance(unit.position, obj.spec.position) > 1:
                return "OUT_OF_RANGE", "Work and delivery require adjacency."
            if obj.status in {"complete", "failed"}:
                return "TARGET_COMPLETE", "That objective no longer accepts work."
            if action.op == "work" and any(
                self._objectives[p].status != "complete" for p in obj.spec.prerequisites
            ):
                return "DEPENDENCY_UNMET", "Complete declared prerequisites first."
            if action.op == "deposit":
                assert action.resource is not None and action.amount is not None
                need = dict(obj.spec.requires).get(action.resource, 0)
                if obj.supplied or need == 0:
                    return "NOT_REQUIRED", "This material is not required."
                if obj.inventory.get(action.resource, 0) + action.amount > need:
                    return "EXCESS_SUPPLY", "Delivery exceeds remaining demand."
        if action.op == "transfer":
            assert action.target_id is not None and action.amount is not None
            other = self._units.get(action.target_id)
            if other is None or other is unit:
                return "UNKNOWN_TARGET", "Transfer needs a different friendly unit."
            if distance(unit.position, other.position) > 1:
                return "OUT_OF_RANGE", "Transfers require adjacent friendly units."
            if sum(other.cargo.values()) + action.amount > other.spec.capacity:
                return "CARGO_FULL", "The receiving unit lacks capacity."
        return None

    def _accept(self, unit: UnitState, action: Action) -> None:
        self._emit(
            "command-dispatched",
            unit=unit,
            action=action,
            position=unit.position,
            message="Validated command dispatched.",
            data={"op": action.op},
        )
        if action.op == "cancel":
            old = unit.order
            unit.order = None
            unit.remaining = 0
            self._emit(
                "order-cancelled",
                unit=unit,
                action=action,
                position=unit.position,
                message="The active order was cancelled; resources are retained.",
                data={"previous_action_id": None if old is None else old.id},
            )
        elif action.op != "wait":
            unit.order = action
            unit.remaining = (
                MOVE_COST[self._cells[action.target].terrain]
                if action.target is not None
                else 1
            )

    def _failed(
        self,
        unit: UnitState,
        code: str,
        message: str,
        *,
        position: Position | None = None,
    ) -> None:
        assert unit.order is not None
        action = unit.order
        self._emit(
            "execution-failed",
            unit=unit,
            action=action,
            position=position or unit.position,
            code=code,
            message=message,
            data={"op": action.op, "target_id": action.target_id},
        )
        unit.order = None
        unit.remaining = 0

    def _complete(self, unit: UnitState, data: JsonObject | None = None) -> None:
        assert unit.order is not None
        self._emit(
            "execution-completed",
            unit=unit,
            action=unit.order,
            position=unit.position,
            message="The authority completed this order.",
            data=data,
        )
        unit.order = None
        unit.remaining = 0

    def _environment(self) -> None:
        for event in self.scenario.events:
            if event.tick != self.tick or event.id in self._fired_events:
                continue
            self._fired_events.add(event.id)
            for point in event.positions:
                cell = self._cells[point]
                if event.kind == "hazard":
                    cell.hazard = event.value
                else:
                    cell.terrain = event.value
                self._emit(
                    "environment-changed",
                    position=point,
                    message="An environmental change occurred at this tile.",
                    data={"change": event.kind, "value": event.value},
                )
            if event.announcement is not None:
                self._emit("announcement", message=event.announcement, public=True)
        for point, cell in self._cells.items():
            if cell.hazard == "fire" and cell.resources.get("timber", 0) > 0:
                cell.resources["timber"] -= 1
                self._destroyed["timber"] += 1
                self._emit(
                    "resource-destroyed",
                    position=point,
                    message="Fire consumed one timber.",
                    data={"resource": "timber", "amount": 1},
                )
        for unit in self._units.values():
            hazard = self._cells[unit.position].hazard
            loss = 2 if hazard == "fire" else 1 if hazard == "storm" else 0
            actual = min(loss, unit.energy)
            if actual:
                unit.energy -= actual
                self._emit(
                    "exposure",
                    unit=unit,
                    position=unit.position,
                    message="Environmental exposure reduced unit energy.",
                    data={"hazard": hazard, "energy_lost": actual},
                )

    def _resolve(self, unit: UnitState) -> None:
        action = unit.order
        if action is None or action.op == "work":
            return
        if action.op == "move":
            assert action.target is not None
            cell = self._cells[action.target]
            self._extra_visible.add(action.target)
            if not cell.passable:
                self._failed(
                    unit,
                    "BLOCKED",
                    "The attempted route is now impassable.",
                    position=action.target,
                )
                return
            if unit.energy < 1:
                self._failed(
                    unit, "ENERGY_DEPLETED", "Movement stopped for lack of energy."
                )
                return
            unit.energy -= 1
            unit.remaining -= 1
            if unit.remaining <= 0:
                unit.position = action.target
                self._complete(unit, {"op": "move", "target": pos_json(unit.position)})
            else:
                self._emit(
                    "movement-progress",
                    unit=unit,
                    action=action,
                    position=unit.position,
                    message="Movement is still in progress.",
                )
        elif action.op == "gather":
            assert action.resource is not None and action.amount is not None
            cell = self._cells[unit.position]
            if unit.energy < 1:
                self._failed(unit, "ENERGY_DEPLETED", "Collection needs energy.")
            elif cell.resources.get(action.resource, 0) < action.amount:
                self._failed(
                    unit,
                    "RESOURCE_DEPLETED",
                    "The material was depleted after dispatch.",
                )
            elif sum(unit.cargo.values()) + action.amount > unit.spec.capacity:
                self._failed(
                    unit, "CARGO_FULL", "Cargo capacity changed after dispatch."
                )
            else:
                cell.resources[action.resource] -= action.amount
                unit.cargo[action.resource] = (
                    unit.cargo.get(action.resource, 0) + action.amount
                )
                unit.energy -= 1
                self._complete(
                    unit,
                    {
                        "op": "gather",
                        "resource": action.resource,
                        "amount": action.amount,
                    },
                )
        elif action.op == "deposit":
            assert action.resource is not None and action.amount is not None
            assert action.target_id is not None
            obj = self._objectives[action.target_id]
            need = dict(obj.spec.requires).get(action.resource, 0)
            if obj.status in {"complete", "failed"} or obj.supplied:
                self._failed(
                    unit,
                    "TARGET_STATE_CHANGED",
                    "The objective no longer accepts cargo.",
                )
            elif obj.inventory.get(action.resource, 0) + action.amount > need:
                self._failed(
                    unit,
                    "TARGET_SATURATED",
                    "Another delivery filled the remaining demand.",
                )
            elif unit.cargo.get(action.resource, 0) < action.amount:
                self._failed(
                    unit, "INSUFFICIENT_CARGO", "Cargo changed after dispatch."
                )
            else:
                unit.cargo[action.resource] -= action.amount
                obj.inventory[action.resource] = (
                    obj.inventory.get(action.resource, 0) + action.amount
                )
                self._complete(
                    unit,
                    {
                        "op": "deposit",
                        "objective_id": action.target_id,
                        "resource": action.resource,
                        "amount": action.amount,
                    },
                )
        elif action.op == "transfer":
            assert action.resource is not None and action.amount is not None
            assert action.target_id is not None
            other = self._units[action.target_id]
            if distance(unit.position, other.position) > 1:
                self._failed(
                    unit,
                    "OUT_OF_RANGE",
                    "The receiving unit moved before transfer.",
                )
            elif sum(other.cargo.values()) + action.amount > other.spec.capacity:
                self._failed(
                    unit, "CARGO_FULL", "Receiving capacity changed after dispatch."
                )
            elif unit.cargo.get(action.resource, 0) < action.amount:
                self._failed(
                    unit, "INSUFFICIENT_CARGO", "Cargo changed after dispatch."
                )
            else:
                unit.cargo[action.resource] -= action.amount
                other.cargo[action.resource] = (
                    other.cargo.get(action.resource, 0) + action.amount
                )
                self._complete(
                    unit,
                    {
                        "op": "transfer",
                        "target_id": action.target_id,
                        "resource": action.resource,
                        "amount": action.amount,
                    },
                )
        elif action.op == "rest":
            regained = min(4, unit.spec.max_energy - unit.energy)
            unit.energy += regained
            self._complete(unit, {"op": "rest", "energy_gained": regained})
        elif action.op == "scout":
            if unit.energy < 1:
                self._failed(unit, "ENERGY_DEPLETED", "Reconnaissance needs energy.")
            else:
                unit.energy -= 1
                self._extra_visible.update(
                    p for p in self._cells if distance(unit.position, p) <= 5
                )
                self._complete(unit, {"op": "scout"})

    def _finish_objective(self, obj: ObjectiveState) -> None:
        obj.status = "complete"
        if obj.spec.kind == "bridge":
            cell = self._cells[obj.spec.position]
            cell.terrain, cell.hazard = "bridge", "clear"
        elif obj.spec.kind == "firebreak":
            for point, cell in self._cells.items():
                if distance(point, obj.spec.position) <= 2 and cell.hazard == "fire":
                    cell.hazard = "clear"
                    self._emit(
                        "environment-changed",
                        position=point,
                        message="The completed firebreak cleared this fire.",
                        data={"change": "hazard", "value": "clear"},
                    )
        self._emit(
            "objective-completed",
            position=obj.spec.position,
            public=True,
            message=f"Mission objective completed: {obj.spec.name}.",
            data={"objective_id": obj.spec.id, "kind": obj.spec.kind},
        )
        for unit in self._units.values():
            if (
                unit.order is not None
                and unit.order.op == "work"
                and unit.order.target_id == obj.spec.id
            ):
                self._complete(unit, {"op": "work", "objective_id": obj.spec.id})

    def _work(self) -> None:
        for obj in self._objectives.values():
            if obj.status in {"complete", "failed"}:
                continue
            if any(
                self._objectives[p].status != "complete" for p in obj.spec.prerequisites
            ):
                continue
            workers = [
                unit
                for unit in self._units.values()
                if unit.order is not None
                and unit.order.op == "work"
                and unit.order.target_id == obj.spec.id
            ]
            for unit in tuple(workers):
                if unit.energy < 1:
                    self._failed(
                        unit,
                        "ENERGY_DEPLETED",
                        "Work stopped; rest and reassign.",
                    )
                    workers.remove(unit)
            resources_ready = obj.supplied or all(
                obj.inventory.get(r, 0) >= amount for r, amount in obj.spec.requires
            )
            labour_ready = obj.spec.work_required == 0 or (
                len(workers) >= obj.spec.required_workers
                and any(
                    obj.spec.required_capability in CAPABILITIES[u.spec.role]
                    for u in workers
                )
            )
            if not resources_ready or not labour_ready:
                reason = "AWAITING_SUPPLIES" if not resources_ready else "AWAITING_TEAM"
                for unit in workers:
                    self._emit(
                        "work-waiting",
                        unit=unit,
                        action=unit.order,
                        position=unit.position,
                        code=reason,
                        message="Work is waiting for declared prerequisites.",
                        data={"objective_id": obj.spec.id},
                    )
                continue
            if not obj.supplied:
                for resource, amount in obj.spec.requires:
                    obj.inventory[resource] -= amount
                    self._consumed[resource] += amount
                obj.supplied = True
                obj.status = "active"
                self._emit(
                    "supplies-committed",
                    position=obj.spec.position,
                    message="The objective committed its delivered supplies.",
                    data={"objective_id": obj.spec.id},
                )
            remaining = obj.spec.work_required - obj.work_done
            contributing = workers[:remaining]
            for unit in contributing:
                unit.energy -= 1
            obj.work_done += len(contributing)
            if contributing:
                self._emit(
                    "work-progress",
                    position=obj.spec.position,
                    public=True,
                    message="Coordinated work advanced the objective.",
                    data={
                        "objective_id": obj.spec.id,
                        "workers": [u.spec.id for u in contributing],
                        "work_done": obj.work_done,
                    },
                )
            if obj.work_done >= obj.spec.work_required:
                self._finish_objective(obj)

    def _finish_tick(self) -> None:
        for obj in self._objectives.values():
            if (
                obj.status not in {"complete", "failed"}
                and obj.spec.deadline is not None
                and self.tick >= obj.spec.deadline
            ):
                obj.status = "failed"
                self._emit(
                    "objective-failed",
                    position=obj.spec.position,
                    public=True,
                    code="DEADLINE_MISSED",
                    message="A declared objective deadline elapsed.",
                    data={"objective_id": obj.spec.id},
                )
                for unit in self._units.values():
                    if unit.order is not None and unit.order.target_id == obj.spec.id:
                        self._failed(
                            unit,
                            "DEADLINE_MISSED",
                            "The objective deadline elapsed.",
                        )
        if all(o.status == "complete" for o in self._objectives.values()):
            self.status = "success"
        elif any(o.status == "failed" for o in self._objectives.values()):
            self.status = "failed"
        elif self.tick >= self.scenario.max_ticks:
            self.status = "timeout"
        if self.resource_ledger()["balanced"] is not True:
            raise AssertionError("world laboratory resource conservation violated")
        self._refresh_visibility()

    def step(self, actions: Sequence[JsonObject] = ()) -> JsonObject:
        """Admit a bounded simultaneous batch, then advance one authority tick.

        Invalid batch size refuses atomically. Individual malformed commands
        become bounded rejection receipts. Multiple commands for one unit reject
        all those commands; distinct units resolve in deterministic ID order.
        A rejected command spends no resources, but the explicit tick still
        advances time and environmental changes. Full result events are observer
        material; use result.observation.events for commander display/input.
        """
        if not isinstance(actions, (list, tuple)) or len(actions) > MAX_ACTIONS:
            raise WorldLabError(f"a step requires at most {MAX_ACTIONS} actions")
        if self.done:
            raise WorldLabError("the finite scenario is finished; reset before a step")
        self._step_events = []
        self._feedback = []
        self._extra_visible = set()
        parsed: list[tuple[int, Action]] = []
        for index, raw in enumerate(actions):
            try:
                parsed.append(
                    (
                        index,
                        Action.from_dict(
                            raw, self.scenario.width, self.scenario.height
                        ),
                    )
                )
            except (WorldLabError, TypeError):
                self._feedback.append(
                    self._receipt(
                        None,
                        "INVALID_ACTION",
                        "Action violates the bounded schema.",
                        index,
                    )
                )
        unit_counts: dict[str, int] = {}
        id_counts: dict[str, int] = {}
        for _, action in parsed:
            unit_counts[action.unit_id] = unit_counts.get(action.unit_id, 0) + 1
            id_counts[action.id] = id_counts.get(action.id, 0) + 1
        accepted: list[Action] = []
        for _, action in sorted(parsed, key=lambda pair: (pair[1].unit_id, pair[1].id)):
            error: tuple[str, str] | None
            if action.id in self._seen_ids or id_counts[action.id] > 1:
                error = "DUPLICATE_ACTION", "Action IDs may be used only once."
            elif unit_counts[action.unit_id] > 1:
                error = "ORDER_CONFLICT", "Only one command per unit per tick."
            else:
                error = self._validate(action)
            self._seen_ids.add(action.id)
            if error is not None:
                self._feedback.append(self._receipt(action, *error))
            else:
                accepted.append(action)
                self._feedback.append(
                    self._receipt(action, "ACCEPTED", "Command admitted for execution.")
                )
        for action in accepted:
            self._accept(self._units[action.unit_id], action)
        self.tick += 1
        self.generation += 1
        self._environment()
        for unit in self._units.values():
            self._resolve(unit)
        self._work()
        self._finish_tick()
        return {
            "tick": self.tick,
            "generation": self.generation,
            "results": _copy_records(self._feedback),
            "events": _copy_records(self._step_events),
            "observation": self.commander_observation(),
            "done": self.done,
            "success": self.success,
            "state_hash": self.state_hash(),
        }
