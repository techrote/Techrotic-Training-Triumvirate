"""New scenario identity, conservation and independent construction witnesses."""

from __future__ import annotations

from collections import deque

import pytest

from techrotic_training_triumvirate.worldlab.authority import WorldLabAuthority
from techrotic_training_triumvirate.worldlab.model import (
    ACTION_PROTOCOL,
    RESOURCES,
    Scenario,
    WorldLabError,
)
from techrotic_training_triumvirate.worldlab.scenarios import (
    DEFAULT_SCENARIO,
    make_scenario,
    scenario_catalog,
)


def test_catalogue_roundtrips_all_families_and_seeded_variation() -> None:
    entries = scenario_catalog()
    assert len(entries) == 4
    assert entries[0]["id"] == DEFAULT_SCENARIO
    hashes = set()
    for entry in entries:
        id = entry["id"]
        first = make_scenario(id, seed=24301)
        second = make_scenario(id, seed=24301)
        assert first.to_dict() == second.to_dict()
        assert first.content_hash() == second.content_hash()
        assert Scenario.from_dict(first.to_dict()) == first
        assert make_scenario(id, seed=24302).content_hash() != first.content_hash()
        assert len(first.objectives) >= 3
        assert any(o.required_workers >= 2 for o in first.objectives)
        assert len(first.events) >= 3
        assert len({u.role for u in first.units}) == 4
        hashes.add(first.content_hash())
    assert len(hashes) == 4


@pytest.mark.parametrize("seed", [-1, 2**31, True, 1.25, "24301"])
def test_invalid_seed_cannot_silently_change_rng_identity(seed: object) -> None:
    with pytest.raises(WorldLabError):
        make_scenario(seed=seed)


def test_unknown_scenario_refuses_instead_of_defaulting() -> None:
    with pytest.raises(WorldLabError):
        make_scenario("nonexistent")
    with pytest.raises(WorldLabError):
        make_scenario("../../protected-evaluation")


def test_finite_scenarios_have_supply_for_declared_material_demand() -> None:
    for entry in scenario_catalog():
        scenario = make_scenario(entry["id"], seed=24301)
        available = dict.fromkeys(RESOURCES, 0)
        required = dict.fromkeys(RESOURCES, 0)
        for cell in scenario.cells:
            for resource, amount in cell.resources:
                available[resource] += amount
        for obj in scenario.objectives:
            for resource, amount in obj.requires:
                required[resource] += amount
        assert all(available[r] >= required[r] for r in RESOURCES)


def _unit(world: WorldLabAuthority, id: str) -> dict:
    return next(u for u in world.private_snapshot()["units"] if u["id"] == id)


def _command(world: WorldLabAuthority, id: str, op: str, **extra: object) -> None:
    action = {
        "protocol": ACTION_PROTOCOL,
        "id": f"witness-{world.tick}-{id}-{op}",
        "generation": world.generation,
        "unit_id": id,
        "op": op,
    }
    action.update(extra)
    result = world.step([action])
    assert result["results"][0]["accepted"], result["results"]
    assert world.resource_ledger()["balanced"] is True


def _path(world: WorldLabAuthority, start: tuple, targets: set) -> list | None:
    snapshot = world.private_snapshot()
    allowed = {(cell["x"], cell["y"]) for cell in snapshot["cells"] if cell["passable"]}
    queue = deque([(start, [])])
    visited = {start}
    while queue:
        point, route = queue.popleft()
        if point in targets:
            return route
        for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            next_point = point[0] + dx, point[1] + dy
            if next_point in allowed and next_point not in visited:
                visited.add(next_point)
                queue.append((next_point, [*route, next_point]))
    return None


def _travel(world: WorldLabAuthority, id: str, targets: set) -> None:
    while True:
        assert not world.done, world.private_snapshot()["status"]
        unit = _unit(world, id)
        point = tuple(unit["position"])
        if point in targets:
            return
        if unit["status"] != "idle":
            world.step()
            continue
        if unit["energy"] < 4:
            _command(world, id, "rest")
            continue
        path = _path(world, point, targets)
        if path is None:
            # A tide can temporarily sever a completed bridge.
            world.step()
            continue
        _command(world, id, "move", target=list(path[0]))


def _adjacent(world: WorldLabAuthority, position: list) -> set:
    x, y = position
    width, height = world.scenario.width, world.scenario.height
    return {
        (x + dx, y + dy)
        for dx, dy in ((0, 0), (1, 0), (0, 1), (-1, 0), (0, -1))
        if 0 <= x + dx < width and 0 <= y + dy < height
    }


def _construct(world: WorldLabAuthority, id: str) -> None:
    """Observer-only reachability witness, deliberately not a commander policy.

    It proves a scenario is constructible without asserting model competence or
    using private state in the shipped scripted commander.
    """
    objective = next(o for o in world.private_snapshot()["objectives"] if o["id"] == id)
    gatherer = "unit-3"
    for resource, required in objective["requires"].items():
        remaining = required
        while remaining:
            carried = _unit(world, gatherer)["cargo"].get(resource, 0)
            if not carried:
                candidates = []
                for cell in world.private_snapshot()["cells"]:
                    if cell["resources"].get(resource, 0) <= 0:
                        continue
                    point = (cell["x"], cell["y"])
                    route = _path(
                        world, tuple(_unit(world, gatherer)["position"]), {point}
                    )
                    if route is not None:
                        candidates.append((len(route), point))
                if not candidates:
                    world.step()
                    assert not world.done
                    continue
                destination = min(candidates)[1]
                _travel(world, gatherer, {destination})
                if _unit(world, gatherer)["energy"] < 1:
                    _command(world, gatherer, "rest")
                cell = next(
                    c
                    for c in world.private_snapshot()["cells"]
                    if (c["x"], c["y"]) == destination
                )
                amount = min(8, remaining, cell["resources"].get(resource, 0))
                if amount == 0:
                    continue
                _command(world, gatherer, "gather", resource=resource, amount=amount)
                carried = _unit(world, gatherer)["cargo"].get(resource, 0)
                if not carried:
                    continue
            _travel(world, gatherer, _adjacent(world, objective["position"]))
            amount = min(8, remaining, carried)
            _command(
                world,
                gatherer,
                "deposit",
                target_id=id,
                resource=resource,
                amount=amount,
            )
            remaining -= amount
    objective = next(o for o in world.private_snapshot()["objectives"] if o["id"] == id)
    if objective["status"] == "complete":
        return
    capability = objective["required_capability"]
    units = world.private_snapshot()["units"]
    specialist = next(u["id"] for u in units if capability in u["capabilities"])
    selected = [specialist]
    for unit in units:
        if len(selected) >= objective["required_workers"]:
            break
        if unit["id"] not in selected:
            selected.append(unit["id"])
    for worker in selected:
        _travel(world, worker, _adjacent(world, objective["position"]))
        while _unit(world, worker)["energy"] < min(
            _unit(world, worker)["max_energy"], objective["work_required"] + 2
        ):
            _command(world, worker, "rest")
        _command(world, worker, "work", target_id=id)
    while True:
        objective = next(
            o for o in world.private_snapshot()["objectives"] if o["id"] == id
        )
        if objective["status"] == "complete":
            break
        assert not world.done, objective
        for worker in selected:
            unit = _unit(world, worker)
            if unit["status"] == "idle":
                if unit["energy"] < 4:
                    _command(world, worker, "rest")
                else:
                    _command(world, worker, "work", target_id=id)
                break
        else:
            world.step()


@pytest.mark.parametrize("id", [entry["id"] for entry in scenario_catalog()])
def test_independent_observer_construction_witness_completes(id: str) -> None:
    world = WorldLabAuthority(make_scenario(id, seed=24301))
    finished = set()
    while not world.done:
        snapshot = world.private_snapshot()
        ready = [
            obj
            for obj in snapshot["objectives"]
            if obj["id"] not in finished and set(obj["prerequisites"]) <= finished
        ]
        assert ready
        current = min(ready, key=lambda item: item["id"])
        _construct(world, current["id"])
        finished.add(current["id"])
    assert world.success, (id, world.tick, world.private_snapshot()["objectives"])
    assert world.resource_ledger()["balanced"] is True
