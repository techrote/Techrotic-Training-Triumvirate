"""Observation-only scripted controls for the experimental World Lab.

These controls are deliberately inspectable. They are not the admitted model,
not model-generated decisions and not qualification evidence for any model.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass

from techrotic_training_triumvirate.schemas import JsonObject, JsonValue

from .cognition import (
    CognitionError,
    CommanderDecision,
    CommanderMemory,
    ObjectiveView,
    ObservationView,
    UnitView,
    make_decision,
    source_identity,
)
from .model import ACTION_PROTOCOL

type Position = tuple[int, int]


@dataclass(frozen=True, slots=True)
class Doctrine:
    style: str
    name: str
    description: str
    unknown_cost: int
    hazard_penalty: int
    energy_reserve: int
    rest_target: int
    scout_threshold: int


DOCTRINES = {
    "steward": Doctrine(
        "steward",
        "Juniper / the Steward",
        "Protect the crew, service deadlines, verify uncertain ground.",
        6,
        8,
        4,
        40,
        3,
    ),
    "pathfinder": Doctrine(
        "pathfinder",
        "Kestrel / the Pathfinder",
        "Explore early, take shorter uncertain routes, preserve momentum.",
        2,
        2,
        2,
        10,
        1,
    ),
    "quartermaster": Doctrine(
        "quartermaster",
        "Brass / the Quartermaster",
        "Consolidate cargo, unlock dependencies, avoid redundant hauling.",
        4,
        5,
        3,
        16,
        5,
    ),
}


def policy_catalog() -> list[JsonObject]:
    return [
        {
            "id": key,
            "name": doctrine.name,
            "description": doctrine.description,
            "kind": "scripted-control",
            "model_execution": False,
            "unknown_tile_cost": doctrine.unknown_cost,
            "hazard_penalty": doctrine.hazard_penalty,
            "energy_reserve": doctrine.energy_reserve,
        }
        for key, doctrine in DOCTRINES.items()
    ]


def _distance(left: Position, right: Position) -> int:
    return abs(left[0] - right[0]) + abs(left[1] - right[1])


def _neighbors(point: Position, view: ObservationView) -> tuple[Position, ...]:
    x, y = point
    return tuple(
        (nx, ny)
        for nx, ny in ((x, y - 1), (x - 1, y), (x + 1, y), (x, y + 1))
        if 0 <= nx < view.width and 0 <= ny < view.height
    )


@dataclass(frozen=True, slots=True)
class _Task:
    phase: str
    objective_id: str | None = None
    target: Position | None = None
    resource: str | None = None
    amount: int = 0


class ScriptedCommander:
    """Bounded deterministic planning from the admitted observation only.

    Plans allocate carried resources once, account for site inventory, stage
    sufficient workers and a specialist, and route over current/remembered
    terrain. Unknown terrain has an explicit cost rather than hidden access.
    """

    def __init__(self, style: str = "steward") -> None:
        if style not in DOCTRINES:
            raise CognitionError(f"unknown scripted-control style: {style}")
        self.doctrine = DOCTRINES[style]
        self.memory = CommanderMemory()
        self._focus_id: str | None = None
        self._cache_hash: str | None = None
        self._cache_decision: CommanderDecision | None = None
        self._resting: set[str] = set()
        self._scouted: dict[Position, int] = {}

    @property
    def identity(self) -> JsonObject:
        return source_identity(
            "scripted-control", f"worldlab-{self.doctrine.style}", "1"
        )

    def reset(self) -> None:
        self.memory = CommanderMemory()
        self._focus_id = None
        self._cache_hash = None
        self._cache_decision = None
        self._resting.clear()
        self._scouted.clear()

    def decide(self, observation: object) -> CommanderDecision:
        view = self.memory.observe(observation)
        digest = view.content_hash()
        if self._cache_hash == digest and self._cache_decision is not None:
            return self._cache_decision
        actions: list[JsonObject] = []
        focus = self._focus(view) if view.status == "running" else None
        tasks = self._allocate(view, focus) if focus is not None else {}
        if focus is not None:
            for unit in sorted(view.units, key=lambda item: item.id):
                task = tasks.get(unit.id, _Task("explore"))
                self.memory.set_plan(
                    unit.id,
                    objective_id=task.objective_id,
                    phase=task.phase,
                    resource=task.resource,
                    target=task.target,
                )
                action = self._perform(view, unit, task)
                if action is not None:
                    actions.append(action)
        communications = self._communicate(view, focus, actions)
        decision = make_decision(
            actions,
            generation=view.generation,
            decision_id=f"{self.doctrine.style}-{view.generation}",
            source=self.identity,
            communications=communications,
        )
        self.memory.record_decision(decision)
        self._cache_hash = digest
        self._cache_decision = decision
        return decision

    def _focus(self, view: ObservationView) -> ObjectiveView | None:
        status = {obj.id: obj.status for obj in view.objectives}
        available = [
            obj
            for obj in view.objectives
            if obj.status not in {"complete", "failed"}
            and all(
                status.get(required) == "complete" for required in obj.prerequisites
            )
        ]
        if not available:
            self._focus_id = None
            return None
        current = next((obj for obj in available if obj.id == self._focus_id), None)
        # Once crews are committed, avoid oscillating objectives every tick.
        # An actually observed new urgent deadline can preempt an unworked site.
        urgent = [
            obj
            for obj in available
            if obj.deadline is not None and obj.deadline - view.tick <= 20
        ]
        if current is not None and (
            current.status == "active" or not urgent or current in urgent
        ):
            return current

        def rank(obj: ObjectiveView) -> tuple[int, int, int, str]:
            deadline = obj.deadline if obj.deadline is not None else view.max_ticks + 40
            distance = min(
                _distance(unit.position, obj.position) for unit in view.units
            )
            unlocks = sum(obj.id in other.prerequisites for other in view.objectives)
            stock = sum(obj.requires.values())
            if self.doctrine.style == "steward":
                return (deadline, -unlocks, distance + stock, obj.id)
            if self.doctrine.style == "pathfinder":
                return (
                    0 if obj in urgent else 1,
                    distance + stock - (5 if obj.kind == "survey" else 0),
                    deadline,
                    obj.id,
                )
            return (
                0 if obj in urgent else 1,
                stock + obj.work_required + distance - 12 * unlocks,
                deadline,
                obj.id,
            )

        selected = min(available, key=rank)
        self._focus_id = selected.id
        return selected

    def _allocate(
        self, view: ObservationView, focus: ObjectiveView
    ) -> dict[str, _Task]:
        """Reserve each resource/cargo amount once before issuing proposals."""
        tasks: dict[str, _Task] = {}
        missing = (
            {
                resource: max(0, required - (focus.inventory or {}).get(resource, 0))
                for resource, required in focus.requires.items()
            }
            if not focus.supplied
            else {}
        )
        units = list(view.units)
        # A declared mission is not knowledge of its stock/progress. Inspect the
        # site while other units may transport the publicly declared materials.
        if focus.observed_tick is None:
            inspector = min(
                units,
                key=lambda unit: (
                    0 if unit.role == "scout" else 1,
                    _distance(unit.position, focus.position),
                    unit.id,
                ),
            )
            tasks[inspector.id] = _Task("verify-site", focus.id, focus.position)
        carrying = sorted(
            units,
            key=lambda unit: (
                -sum(min(missing.get(r, 0), n) for r, n in unit.cargo.items()),
                _distance(unit.position, focus.position),
                unit.id,
            ),
        )
        # Existing cargo outranks fresh extraction, including units in transit.
        for unit in carrying:
            resources = [
                resource
                for resource, amount in unit.cargo.items()
                if amount > 0 and missing.get(resource, 0) > 0
            ]
            if not resources:
                continue
            resource = min(
                resources, key=lambda key: (-min(unit.cargo[key], missing[key]), key)
            )
            committed = min(unit.cargo[resource], missing[resource])
            amount = min(committed, 8)
            tasks[unit.id] = _Task(
                "deliver", focus.id, focus.position, resource, amount
            )
            missing[resource] -= committed
        caches = {
            (point, resource): count
            for point, cell in view.cells.items()
            for resource, count in cell.resources.items()
            if count > 0 and cell.passable
        }
        # Prefer large carriers, preserving the scarce specialist when possible.
        suppliers = sorted(
            (unit for unit in units if unit.id not in tasks),
            key=lambda unit: (
                1 if focus.required_capability in unit.capabilities else 0,
                -unit.capacity if self.doctrine.style == "quartermaster" else 0,
                sum(unit.cargo.values()),
                unit.id,
            ),
        )
        no_source = False
        for unit in suppliers:
            capacity = unit.capacity - sum(unit.cargo.values())
            if capacity <= 0:
                continue
            choice: tuple[int, str, Position, int] | None = None
            old = self.memory.plans.get(unit.id, {})
            for (point, resource), count in sorted(caches.items()):
                amount = min(count, missing.get(resource, 0), capacity, 8)
                if amount <= 0:
                    continue
                route = self._route(view, unit.position, {point})
                if route is None:
                    continue
                cost, _ = route
                if (
                    old.get("phase") == "gather"
                    and old.get("resource") == resource
                    and old.get("target") == list(point)
                ):
                    cost -= 3
                candidate = (cost, resource, point, amount)
                if choice is None or candidate[:3] < choice[:3]:
                    choice = candidate
            if choice is not None:
                _, resource, point, amount = choice
                tasks[unit.id] = _Task("gather", focus.id, point, resource, amount)
                missing[resource] -= amount
                caches[(point, resource)] -= amount
            elif any(amount > 0 for amount in missing.values()):
                no_source = True
        # All cargo/material reservations are plans, not additions to inventory.
        # Workers may stage and wait, but cannot produce until authority allows it.
        candidates = [unit for unit in units if unit.id not in tasks]
        candidates.sort(
            key=lambda unit: (
                0 if focus.required_capability in unit.capabilities else 1,
                _distance(unit.position, focus.position),
                unit.id,
            )
        )
        staged = 0
        for unit in candidates:
            if no_source and unit.role == "scout":
                tasks[unit.id] = _Task("explore", focus.id)
            elif staged < focus.required_workers:
                tasks[unit.id] = _Task("work", focus.id, focus.position)
                staged += 1
            elif any(amount > 0 for amount in missing.values()) or (
                self.doctrine.style == "pathfinder" and unit.role == "scout"
            ):
                tasks[unit.id] = _Task("explore", focus.id)
            else:
                tasks[unit.id] = _Task("work", focus.id, focus.position)
        return tasks

    def _action(
        self,
        view: ObservationView,
        unit: UnitView,
        op: str,
        **values: JsonValue,
    ) -> JsonObject:
        return {
            "protocol": ACTION_PROTOCOL,
            "id": (
                f"{self.doctrine.style}-{view.generation}-"
                f"{sorted(item.id for item in view.units).index(unit.id)}"
            ),
            "generation": view.generation,
            "unit_id": unit.id,
            "op": op,
            **values,
        }

    def _perform(
        self, view: ObservationView, unit: UnitView, task: _Task
    ) -> JsonObject | None:
        existing = unit.order
        if existing is not None:
            if existing["op"] == "move":
                return None
            if existing["op"] == "work" and (
                task.phase != "work" or existing.get("target_id") != task.objective_id
            ):
                return self._action(view, unit, "cancel")
        if unit.energy <= self.doctrine.energy_reserve:
            self._resting.add(unit.id)
        if unit.id in self._resting:
            target = min(unit.max_energy, self.doctrine.rest_target)
            if unit.energy < target:
                if existing is not None:
                    return self._action(view, unit, "cancel")
                return self._action(view, unit, "rest")
            self._resting.remove(unit.id)
        if existing is not None:
            return None
        if task.phase == "explore":
            return self._explore(view, unit)
        if task.target is None:
            return self._action(view, unit, "wait")
        if task.phase in {"work", "deliver", "verify-site"}:
            close = _distance(unit.position, task.target) <= 1
        else:
            close = unit.position == task.target
        if not close:
            adjacent = task.phase in {"work", "deliver", "verify-site"}
            return self._travel(view, unit, task.target, adjacent=adjacent)
        if task.phase == "gather" and task.resource is not None:
            cell = view.cells.get(unit.position)
            available = 0 if cell is None else cell.resources.get(task.resource, 0)
            amount = min(
                task.amount, available, unit.capacity - sum(unit.cargo.values()), 8
            )
            if amount > 0:
                return self._action(
                    view, unit, "gather", resource=task.resource, amount=amount
                )
            return self._explore(view, unit)
        if task.phase == "deliver" and task.resource is not None:
            focus = next(
                (obj for obj in view.objectives if obj.id == task.objective_id), None
            )
            if (
                focus is None
                or focus.supplied
                or focus.status in {"complete", "failed"}
            ):
                return self._action(view, unit, "wait")
            if focus.inventory is None:
                return (
                    self._action(view, unit, "scout")
                    if "scout" in unit.capabilities
                    else self._action(view, unit, "wait")
                )
            outstanding = focus.requires.get(task.resource, 0) - focus.inventory.get(
                task.resource, 0
            )
            amount = min(task.amount, unit.cargo.get(task.resource, 0), outstanding, 8)
            if amount <= 0:
                return self._action(view, unit, "wait")
            return self._action(
                view,
                unit,
                "deposit",
                target_id=focus.id,
                resource=task.resource,
                amount=amount,
            )
        if task.phase == "work" and task.objective_id is not None:
            return self._action(view, unit, "work", target_id=task.objective_id)
        if task.phase == "verify-site":
            if "scout" in unit.capabilities:
                return self._action(view, unit, "scout")
            return self._action(view, unit, "wait")
        return self._action(view, unit, "wait")

    def _tile_cost(self, view: ObservationView, point: Position) -> int | None:
        cell = view.cells.get(point)
        if cell is None:
            return self.doctrine.unknown_cost
        if not cell.passable:
            return None
        hazard_cost = 0 if cell.hazard == "clear" else self.doctrine.hazard_penalty
        # Remembered ground remains usable but has an explicit uncertainty cost.
        age_cost = 1 if view.tick - cell.observed_tick > 8 else 0
        return cell.move_cost + hazard_cost + age_cost

    def _route(
        self, view: ObservationView, origin: Position, goals: set[Position]
    ) -> tuple[int, tuple[Position, ...]] | None:
        """Dijkstra over at most 480 observed/unknown coordinates."""
        if origin in goals:
            return (0, ())
        frontier: list[tuple[int, Position]] = [(0, origin)]
        costs = {origin: 0}
        parents: dict[Position, Position] = {}
        while frontier:
            cost, point = heapq.heappop(frontier)
            if cost != costs[point]:
                continue
            if point in goals:
                path: list[Position] = []
                cursor = point
                while cursor != origin:
                    path.append(cursor)
                    cursor = parents[cursor]
                return (cost, tuple(reversed(path)))
            for neighbor in _neighbors(point, view):
                step_cost = self._tile_cost(view, neighbor)
                if step_cost is None:
                    continue
                following_cost = cost + step_cost
                if following_cost >= costs.get(neighbor, 1_000_000):
                    continue
                costs[neighbor] = following_cost
                parents[neighbor] = point
                heapq.heappush(frontier, (following_cost, neighbor))
        return None

    def _unknown_near(self, view: ObservationView, point: Position) -> int:
        return sum(
            1
            for x in range(max(0, point[0] - 5), min(view.width, point[0] + 6))
            for y in range(max(0, point[1] - 5), min(view.height, point[1] + 6))
            if abs(x - point[0]) + abs(y - point[1]) <= 5 and (x, y) not in view.cells
        )

    def _scout(self, view: ObservationView, unit: UnitView) -> JsonObject | None:
        if "scout" not in unit.capabilities:
            return None
        last = self._scouted.get(unit.position, -100)
        unknown = self._unknown_near(view, unit.position)
        if view.tick - last > 8 and unknown >= self.doctrine.scout_threshold:
            self._scouted[unit.position] = view.tick
            return self._action(view, unit, "scout")
        return None

    def _travel(
        self,
        view: ObservationView,
        unit: UnitView,
        target: Position,
        *,
        adjacent: bool = False,
    ) -> JsonObject:
        goals = {target}
        if adjacent:
            goals.update(_neighbors(target, view))
        goals = {
            point
            for point in goals
            if self._tile_cost(view, point) is not None or point == unit.position
        }
        route = self._route(view, unit.position, goals)
        if route is None:
            recheck = self._recheck_obstacle(view, unit, target)
            return recheck if recheck is not None else self._explore(view, unit)
        if not route[1]:
            return self._action(view, unit, "wait")
        _, path = route
        next_point = path[0]
        if self.doctrine.style == "pathfinder" or next_point not in view.cells:
            scout = self._scout(view, unit)
            if scout is not None:
                return scout
        cell = view.cells.get(next_point)
        energy_cost = (
            4 if cell is None else cell.move_cost + (2 if cell.hazard != "clear" else 0)
        )
        if unit.energy < energy_cost:
            self._resting.add(unit.id)
            return self._action(view, unit, "rest")
        return self._action(view, unit, "move", target=list(next_point))

    def _recheck_obstacle(
        self, view: ObservationView, unit: UnitView, target: Position
    ) -> JsonObject | None:
        """A remembered blockage is a belief, not a permanent map edit."""
        options: list[tuple[int, Position, tuple[Position, ...]]] = []
        for point, cell in view.cells.items():
            if cell.passable or view.tick - cell.observed_tick < 5:
                continue
            approaches = {
                neighbor
                for neighbor in _neighbors(point, view)
                if self._tile_cost(view, neighbor) is not None
            }
            route = self._route(view, unit.position, approaches)
            if route is not None and route[1]:
                score = route[0] + _distance(point, target)
                options.append((score, point, route[1]))
        if not options:
            return None
        _, _, path = min(options)
        return self._action(view, unit, "move", target=list(path[0]))

    def _explore(self, view: ObservationView, unit: UnitView) -> JsonObject:
        scout = self._scout(view, unit)
        if scout is not None:
            return scout
        candidates: list[tuple[int, Position, tuple[Position, ...]]] = []
        for point, cell in view.cells.items():
            if not cell.passable or point == unit.position:
                continue
            unknown = sum(
                neighbor not in view.cells for neighbor in _neighbors(point, view)
            )
            if not unknown:
                continue
            route = self._route(view, unit.position, {point})
            if route is not None and route[1]:
                candidates.append((route[0] - 2 * unknown, point, route[1]))
        if candidates:
            _, _, path = min(candidates)
            return self._action(view, unit, "move", target=list(path[0]))
        # Standing on a frontier may require one bounded probe into unknown ground.
        unknown_neighbors = [
            point
            for point in _neighbors(unit.position, view)
            if point not in view.cells
        ]
        if unknown_neighbors:
            return self._action(view, unit, "move", target=list(min(unknown_neighbors)))
        return self._action(
            view, unit, "rest" if unit.energy < unit.max_energy else "wait"
        )

    def _communicate(
        self,
        view: ObservationView,
        focus: ObjectiveView | None,
        actions: list[JsonObject],
    ) -> list[JsonObject]:
        style = self.doctrine.style
        failures = [item for item in self.memory.failures if item["tick"] == view.tick]
        if failures:
            latest = failures[-1]
            text = {
                "steward": "The receipt is our map, not our pride.",
                "pathfinder": "A wall is useful news. Find the next opening.",
                "quartermaster": (
                    "Correction entered. We do not spend twice on a guess."
                ),
            }[style]
            text += f" Observed {latest['code']}; replanning."
            intent = "recovery"
        elif view.status != "running":
            text = f"Authority reports {view.status} at tick {view.tick}."
            intent = "report"
        elif focus is not None:
            prefix = {
                "steward": "Crew first. I propose we tend",
                "pathfinder": "New ground, clear purpose. Heading for",
                "quartermaster": "Ledger open. Allocate only what is needed for",
            }[style]
            text = f"{prefix} {focus.name}."
            if focus.inventory is None:
                text += (
                    " Site inventory is still unknown; verify before claiming progress."
                )
            elif focus.required_workers > 1:
                text += f" Stage {focus.required_workers} workers together."
            intent = "plan"
        else:
            text = "No currently actionable objective is visible. Awaiting authority."
            intent = "request"
        unit_ids: list[JsonValue] = [
            unit_id
            for unit_id in sorted({str(action["unit_id"]) for action in actions})
        ]
        return [
            {
                "channel": "team",
                "intent": intent,
                "text": text[:512],
                "objective_id": None if focus is None else focus.id,
                "unit_ids": unit_ids,
            }
        ]


class WaitCommander:
    """No-action control; useful for separating world changes from planning."""

    def __init__(self) -> None:
        self.memory = CommanderMemory()

    @property
    def identity(self) -> JsonObject:
        return source_identity("scripted-control", "worldlab-wait")

    def decide(self, observation: object) -> CommanderDecision:
        view = self.memory.observe(observation)
        decision = make_decision(
            [],
            generation=view.generation,
            decision_id=f"wait-{view.generation}",
            source=self.identity,
        )
        self.memory.record_decision(decision)
        return decision
