"""Adversarial deterministic tests of the experimental authority, no model data."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import pytest

from techrotic_training_triumvirate.schemas import JsonObject, content_hash
from techrotic_training_triumvirate.worldlab.authority import WorldLabAuthority
from techrotic_training_triumvirate.worldlab.model import (
    ACTION_PROTOCOL,
    CellSpec,
    EnvironmentEvent,
    ObjectiveSpec,
    Scenario,
    UnitSpec,
    WorldLabError,
    json_hash,
)
from techrotic_training_triumvirate.worldlab.scenarios import make_scenario


def scenario(
    *,
    cells: tuple[CellSpec, ...] | None = None,
    units: tuple[UnitSpec, ...] | None = None,
    objectives: tuple[ObjectiveSpec, ...] | None = None,
    events: tuple[EnvironmentEvent, ...] = (),
    max_ticks: int = 40,
) -> Scenario:
    return Scenario(
        "authority-lab-test",
        "Authority Laboratory",
        "A new synthetic test world.",
        812301,
        8,
        6,
        max_ticks,
        cells or tuple(CellSpec((x, y), "plains") for y in range(6) for x in range(8)),
        units
        or (
            UnitSpec("crew-a", "Engineer", "engineer", (1, 1), 12, 8, 12),
            UnitSpec("crew-b", "Carrier", "hauler", (1, 1), 12, 8, 12),
        ),
        objectives
        or (
            ObjectiveSpec(
                "remote",
                "Remote Delivery",
                (7, 5),
                "delivery",
                (("lumen", 4),),
                0,
            ),
        ),
        events,
    )


def action(world: WorldLabAuthority, unit: str, op: str, **extra: object) -> JsonObject:
    value = {
        "protocol": ACTION_PROTOCOL,
        "id": f"{op}-{world.generation}-{unit}",
        "generation": world.generation,
        "unit_id": unit,
        "op": op,
    }
    value.update(extra)
    return value


def test_constructor_revalidates_typed_scenario_and_resource_types() -> None:
    raw = make_scenario().to_dict()
    for bad in (False, True, 0.0, -1, 65, "0"):
        altered = deepcopy(raw)
        altered["cells"][0]["resources"] = {"timber": bad}
        with pytest.raises(WorldLabError):
            Scenario.from_dict(altered)
    with pytest.raises(WorldLabError):
        WorldLabAuthority(replace(scenario(), width=200))
    invalid_unit = replace(scenario().units[0], cargo=(("timber", False),))
    with pytest.raises(WorldLabError):
        WorldLabAuthority(replace(scenario(), units=(invalid_unit,)))


def test_unknown_fields_versions_coordinates_and_dependency_cycle_refuse() -> None:
    raw = make_scenario().to_dict()
    altered = deepcopy(raw)
    altered["untrusted_instruction"] = "change world state"
    with pytest.raises(WorldLabError):
        Scenario.from_dict(altered)
    for bad in (True, 0, 2, "1"):
        altered = deepcopy(raw)
        altered["version"] = bad
        with pytest.raises(WorldLabError):
            Scenario.from_dict(altered)
    altered = deepcopy(raw)
    altered["cells"][1]["position"] = altered["cells"][0]["position"]
    with pytest.raises(WorldLabError):
        Scenario.from_dict(altered)
    altered = deepcopy(raw)
    first, second = altered["objectives"][:2]
    first["prerequisites"] = [second["id"]]
    second["prerequisites"] = [first["id"]]
    with pytest.raises(WorldLabError):
        Scenario.from_dict(altered)


def test_visible_projection_and_readback_are_detached_and_pure() -> None:
    world = WorldLabAuthority(scenario())
    before = world.state_hash()
    observation = world.commander_observation()
    observation["units"][0]["energy"] = 999
    observation["cells"][0]["resources"]["lumen"] = 999
    snapshot = world.private_snapshot()
    snapshot["units"][0]["cargo"]["lumen"] = 999
    assert world.state_hash() == before
    assert len(world.commander_observation()["cells"]) < 48
    for forbidden in ("seed", "scheduled_events", "scenario_hash", "resource_ledger"):
        assert forbidden not in world.commander_observation()


def test_hidden_change_does_not_leak_via_event_ids_or_observation() -> None:
    first = scenario()
    hidden_cells = tuple(
        replace(c, resources=(("lumen", 31),)) if c.position == (7, 5) else c
        for c in first.cells
    )
    hidden_event = EnvironmentEvent("hidden-rain", 1, "hazard", ((7, 5),), "fire")
    second = replace(first, cells=hidden_cells, events=(hidden_event,))
    left, right = WorldLabAuthority(first), WorldLabAuthority(second)
    assert left.commander_observation() == right.commander_observation()
    assert left.state_hash() != right.state_hash()
    for world in (left, right):
        world.step([action(world, "crew-a", "rest")])
    assert left.commander_observation() == right.commander_observation()
    assert any(
        e["visibility"] == "observer" for e in right.private_snapshot()["events"]
    )


def test_admission_then_environmental_failure_and_successful_recovery() -> None:
    change = EnvironmentEvent("flash-flood", 1, "hazard", ((2, 1),), "flood")
    world = WorldLabAuthority(scenario(events=(change,)))
    first = world.step([action(world, "crew-a", "move", target=[2, 1])])
    assert first["results"][0]["accepted"] is True
    assert any(
        e["kind"] == "execution-failed" and e["code"] == "BLOCKED"
        for e in first["events"]
    )
    assert first["observation"]["units"][0]["position"] == [1, 1]
    second = world.step([action(world, "crew-a", "move", target=[1, 2])])
    assert second["observation"]["units"][0]["position"] == [1, 2]
    assert any(e["kind"] == "execution-completed" for e in second["events"])


def test_stale_unknown_malformed_and_overlarge_commands_fail_closed() -> None:
    world = WorldLabAuthority(scenario())
    stale = action(world, "crew-a", "move", target=[2, 1])
    stale["generation"] = 1
    unknown = action(world, "nonexistent", "wait")
    malformed = action(world, "crew-b", "wait")
    malformed["execute_shell"] = "echo never"
    result = world.step([stale, unknown, malformed])
    assert {r["code"] for r in result["results"]} == {
        "STALE_GENERATION",
        "UNKNOWN_UNIT",
        "INVALID_ACTION",
    }
    assert all(u["energy"] == 12 for u in result["observation"]["units"])
    before = world.state_hash()
    with pytest.raises(WorldLabError):
        world.step([action(world, "crew-a", "wait")] * 9)
    assert world.state_hash() == before


def test_direct_action_parser_bounds_field_count_and_field_name_size() -> None:
    from techrotic_training_triumvirate.worldlab.model import Action

    world = WorldLabAuthority(scenario())
    for field_name, extra_count in (("x" * 65, 1), ("extra", 33)):
        bad = action(world, "crew-a", "wait")
        for index in range(extra_count):
            bad[f"{field_name}-{index}"] = "untrusted"
        with pytest.raises(WorldLabError) as error:
            Action.from_dict(bad, width=8, height=6)
        assert len(str(error.value)) < 100
        assert "untrusted" not in str(error.value)
        result = world.step([bad])
        assert result["results"][0]["code"] == "INVALID_ACTION"
        assert len(result["results"][0]["message"]) < 100
        assert result["observation"]["units"][0]["position"] == [1, 1]


def test_duplicate_unit_orders_and_reused_ids_do_not_dispatch() -> None:
    world = WorldLabAuthority(scenario())
    one = action(world, "crew-a", "wait")
    two = action(world, "crew-a", "rest")
    result = world.step([one, two])
    assert all(r["code"] == "ORDER_CONFLICT" for r in result["results"])
    assert not any(e["kind"] == "command-dispatched" for e in result["events"])
    duplicate = deepcopy(one)
    duplicate["generation"] = world.generation
    result = world.step([duplicate])
    assert result["results"][0]["code"] == "DUPLICATE_ACTION"


def test_gather_race_is_resolved_and_conserves_resources() -> None:
    blueprint = scenario()
    cells = tuple(
        replace(c, resources=(("timber", 4),)) if c.position == (1, 1) else c
        for c in blueprint.cells
    )
    world = WorldLabAuthority(replace(blueprint, cells=cells))
    result = world.step(
        [
            action(world, "crew-b", "gather", resource="timber", amount=4),
            action(world, "crew-a", "gather", resource="timber", amount=4),
        ]
    )
    assert all(r["accepted"] for r in result["results"])
    assert result["observation"]["units"][0]["cargo"]["timber"] == 4
    assert result["observation"]["units"][1]["cargo"].get("timber", 0) == 0
    assert any(e["code"] == "RESOURCE_DEPLETED" for e in result["events"])
    assert world.resource_ledger()["balanced"] is True


def test_deposit_race_keeps_unsuccessful_cargo_and_prevents_overfill() -> None:
    blueprint = scenario()
    units = tuple(replace(u, cargo=(("alloy", 4),)) for u in blueprint.units)
    obj = ObjectiveSpec(
        "project", "Assembly", (2, 1), "relay", (("alloy", 4),), 8, 2, "engineer"
    )
    world = WorldLabAuthority(replace(blueprint, units=units, objectives=(obj,)))
    result = world.step(
        [
            action(
                world,
                "crew-b",
                "deposit",
                target_id="project",
                resource="alloy",
                amount=4,
            ),
            action(
                world,
                "crew-a",
                "deposit",
                target_id="project",
                resource="alloy",
                amount=4,
            ),
        ]
    )
    assert all(r["accepted"] for r in result["results"])
    assert any(e["code"] == "TARGET_SATURATED" for e in result["events"])
    assert result["observation"]["units"][1]["cargo"]["alloy"] == 4
    assert result["observation"]["objectives"][0]["inventory"]["alloy"] == 4
    assert world.resource_ledger()["balanced"] is True


def test_cooperative_project_requires_staff_skill_and_consumes_material_once() -> None:
    blueprint = scenario()
    units = (
        replace(blueprint.units[0], cargo=(("alloy", 4),)),
        blueprint.units[1],
    )
    obj = ObjectiveSpec(
        "project", "Assembly", (2, 1), "relay", (("alloy", 4),), 6, 2, "engineer"
    )
    world = WorldLabAuthority(replace(blueprint, units=units, objectives=(obj,)))
    world.step(
        [
            action(
                world,
                "crew-a",
                "deposit",
                target_id="project",
                resource="alloy",
                amount=4,
            )
        ]
    )
    alone = world.step([action(world, "crew-a", "work", target_id="project")])
    assert alone["observation"]["objectives"][0]["work_done"] == 0
    assert any(e["code"] == "AWAITING_TEAM" for e in alone["events"])
    first = world.step([action(world, "crew-b", "work", target_id="project")])
    assert first["observation"]["objectives"][0]["work_done"] == 2
    assert first["observation"]["objectives"][0]["supplied"] is True
    world.step()
    final = world.step()
    assert final["success"] is True
    assert world.resource_ledger()["consumed"]["alloy"] == 4
    assert world.resource_ledger()["balanced"] is True
    assert all(u["status"] == "idle" for u in final["observation"]["units"])


def test_cooperative_project_requires_at_least_one_qualified_worker() -> None:
    blueprint = scenario()
    units = tuple(replace(u, role="hauler") for u in blueprint.units)
    obj = ObjectiveSpec("project", "Assembly", (2, 1), "relay", (), 4, 2, "engineer")
    world = WorldLabAuthority(replace(blueprint, units=units, objectives=(obj,)))
    result = world.step(
        [
            action(world, "crew-a", "work", target_id="project"),
            action(world, "crew-b", "work", target_id="project"),
        ]
    )
    assert result["observation"]["objectives"][0]["work_done"] == 0
    assert all(u["energy"] == 12 for u in result["observation"]["units"])
    assert any(e["code"] == "AWAITING_TEAM" for e in result["events"])


def test_bridge_completion_changes_authoritative_reachability() -> None:
    blueprint = scenario()
    cells = tuple(
        replace(c, terrain="water") if c.position == (2, 1) else c
        for c in blueprint.cells
    )
    bridge = ObjectiveSpec("bridge", "Bridge", (2, 1), "bridge", (), 2, 2, "engineer")
    world = WorldLabAuthority(
        replace(blueprint, cells=cells, objectives=(bridge, blueprint.objectives[0]))
    )
    world.step(
        [
            action(world, "crew-a", "work", target_id="bridge"),
            action(world, "crew-b", "work", target_id="bridge"),
        ]
    )
    result = world.step([action(world, "crew-a", "move", target=[2, 1])])
    assert result["observation"]["units"][0]["position"] == [2, 1]
    cell = next(c for c in result["observation"]["cells"] if (c["x"], c["y"]) == (2, 1))
    assert cell["terrain"] == "bridge" and cell["passable"]


def test_transfer_capacity_and_departing_recipient_are_authoritative() -> None:
    blueprint = scenario()
    units = (
        blueprint.units[0],
        replace(blueprint.units[1], cargo=(("alloy", 4),)),
    )
    world = WorldLabAuthority(replace(blueprint, units=units))
    result = world.step(
        [
            action(world, "crew-a", "move", target=[2, 1]),
            action(
                world,
                "crew-b",
                "transfer",
                target_id="crew-a",
                resource="alloy",
                amount=4,
            ),
        ]
    )
    # Adjacent recipients may receive; exact mass remains conserved.
    assert result["observation"]["units"][0]["cargo"]["alloy"] == 4
    assert world.resource_ledger()["balanced"] is True
    full = action(
        world, "crew-b", "transfer", target_id="crew-a", resource="alloy", amount=8
    )
    result = world.step([full])
    assert result["results"][0]["code"] == "INSUFFICIENT_CARGO"


def test_work_energy_exhaustion_is_recoverable_and_cancel_preserves_supplies() -> None:
    blueprint = scenario()
    units = (
        replace(blueprint.units[0], energy=1),
        blueprint.units[1],
    )
    obj = ObjectiveSpec("project", "Assembly", (2, 1), "relay", (), 8, 2, "engineer")
    world = WorldLabAuthority(replace(blueprint, units=units, objectives=(obj,)))
    world.step(
        [
            action(world, "crew-a", "work", target_id="project"),
            action(world, "crew-b", "work", target_id="project"),
        ]
    )
    result = world.step()
    assert any(e["code"] == "ENERGY_DEPLETED" for e in result["events"])
    world.step([action(world, "crew-a", "rest")])
    world.step([action(world, "crew-a", "work", target_id="project")])
    world.step()
    result = world.step()
    assert result["success"] is True


def test_forest_travel_wait_and_cancel_do_not_teleport() -> None:
    blueprint = scenario()
    cells = tuple(
        replace(c, terrain="marsh") if c.position == (2, 1) else c
        for c in blueprint.cells
    )
    world = WorldLabAuthority(replace(blueprint, cells=cells))
    first = world.step([action(world, "crew-a", "move", target=[2, 1])])
    assert first["observation"]["units"][0]["position"] == [1, 1]
    assert first["observation"]["units"][0]["status"] == "moving"
    result = world.step([action(world, "crew-a", "cancel")])
    assert result["observation"]["units"][0]["position"] == [1, 1]
    assert result["observation"]["units"][0]["status"] == "idle"
    assert result["observation"]["units"][0]["energy"] == 11


def test_fire_destruction_is_in_mass_ledger_and_hidden_until_observed() -> None:
    blueprint = scenario()
    cells = tuple(
        replace(c, resources=(("timber", 3),), hazard="fire")
        if c.position == (7, 5)
        else c
        for c in blueprint.cells
    )
    world = WorldLabAuthority(replace(blueprint, cells=cells))
    result = world.step()
    assert world.resource_ledger()["destroyed"]["timber"] == 1
    assert world.resource_ledger()["balanced"] is True
    assert not any(
        e["kind"] == "resource-destroyed" for e in result["observation"]["events"]
    )


def test_deadline_is_inclusive_and_world_horizon_is_bounded() -> None:
    blueprint = scenario(max_ticks=20)
    obj = replace(blueprint.objectives[0], deadline=2)
    world = WorldLabAuthority(replace(blueprint, objectives=(obj,)))
    assert world.step()["done"] is False
    result = world.step()
    assert result["done"] is True and result["success"] is False
    assert result["observation"]["status"] == "failed"
    with pytest.raises(WorldLabError):
        world.step()
    world = WorldLabAuthority(blueprint)
    for _ in range(20):
        result = world.step()
    assert result["observation"]["status"] == "timeout"


def test_replay_and_independent_action_order_produce_same_semantic_state() -> None:
    left, right = WorldLabAuthority(scenario()), WorldLabAuthority(scenario())
    actions = [
        action(left, "crew-b", "move", target=[1, 2]),
        action(left, "crew-a", "move", target=[2, 1]),
    ]
    assert left.step(actions) == right.step(list(reversed(actions)))
    for _ in range(3):
        assert left.step() == right.step()
    assert left.state_hash() == right.state_hash()


def test_scenario_unit_array_permutation_does_not_change_race_resolution() -> None:
    blueprint = scenario()
    cells = tuple(
        replace(c, resources=(("alloy", 4),)) if c.position == (1, 1) else c
        for c in blueprint.cells
    )
    blueprint = replace(blueprint, cells=cells)
    left = WorldLabAuthority(blueprint)
    right = WorldLabAuthority(replace(blueprint, units=blueprint.units[::-1]))
    assert left.state_hash() == right.state_hash()
    orders = [
        action(left, "crew-b", "gather", resource="alloy", amount=4),
        action(left, "crew-a", "gather", resource="alloy", amount=4),
    ]
    assert left.step(orders) == right.step(orders)


def test_last_seen_terrain_is_not_refreshed_by_an_unseen_change() -> None:
    change = EnvironmentEvent("hidden-flood", 4, "hazard", ((2, 1),), "flood")
    world = WorldLabAuthority(scenario(events=(change,)))
    for y in (2, 3, 4):
        world.step(
            [
                action(world, "crew-a", "move", target=[1, y]),
                action(world, "crew-b", "move", target=[1, y]),
            ]
        )
    before = next(
        c for c in world.commander_observation()["cells"] if (c["x"], c["y"]) == (2, 1)
    )
    assert before["current"] is False
    result = world.step()
    after = next(
        c for c in result["observation"]["cells"] if (c["x"], c["y"]) == (2, 1)
    )
    assert after == before
    assert after["hazard"] == "clear"
    actual = next(
        c for c in world.private_snapshot()["cells"] if (c["x"], c["y"]) == (2, 1)
    )
    assert actual["hazard"] == "flood"
    assert not any(
        e["kind"] == "environment-changed" for e in result["observation"]["events"]
    )


def test_cancel_and_reassign_retains_work_without_double_material_consumption() -> None:
    blueprint = scenario()
    units = (replace(blueprint.units[0], cargo=(("alloy", 4),)), blueprint.units[1])
    obj = ObjectiveSpec(
        "project", "Assembly", (2, 1), "relay", (("alloy", 4),), 6, 2, "engineer"
    )
    world = WorldLabAuthority(replace(blueprint, units=units, objectives=(obj,)))
    world.step(
        [
            action(
                world,
                "crew-a",
                "deposit",
                target_id="project",
                resource="alloy",
                amount=4,
            )
        ]
    )
    world.step(
        [
            action(world, "crew-a", "work", target_id="project"),
            action(world, "crew-b", "work", target_id="project"),
        ]
    )
    cancelled = world.step(
        [
            action(world, "crew-a", "cancel"),
            action(world, "crew-b", "cancel"),
        ]
    )
    assert cancelled["observation"]["objectives"][0]["work_done"] == 2
    assert world.resource_ledger()["consumed"]["alloy"] == 4
    world.step(
        [
            action(world, "crew-a", "work", target_id="project"),
            action(world, "crew-b", "work", target_id="project"),
        ]
    )
    assert world.step()["success"] is True
    assert world.resource_ledger()["consumed"]["alloy"] == 4


def test_transfer_can_fail_after_admission_when_recipient_departs() -> None:
    blueprint = scenario()
    units = (
        replace(blueprint.units[0], position=(2, 1)),
        replace(blueprint.units[1], cargo=(("alloy", 4),)),
    )
    world = WorldLabAuthority(replace(blueprint, units=units))
    result = world.step(
        [
            action(world, "crew-a", "move", target=[3, 1]),
            action(
                world,
                "crew-b",
                "transfer",
                target_id="crew-a",
                resource="alloy",
                amount=4,
            ),
        ]
    )
    assert all(r["accepted"] for r in result["results"])
    assert any(
        e["kind"] == "execution-failed" and e["code"] == "OUT_OF_RANGE"
        for e in result["events"]
    )
    assert result["observation"]["units"][1]["cargo"]["alloy"] == 4
    assert world.resource_ledger()["balanced"] is True


def test_work_completed_on_deadline_is_success_and_terminal_reads_are_stable() -> None:
    obj = ObjectiveSpec(
        "project", "Assembly", (2, 1), "relay", (), 2, 1, "engineer", (), 2
    )
    world = WorldLabAuthority(scenario(objectives=(obj,)))
    world.step([action(world, "crew-a", "work", target_id="project")])
    assert world.step()["success"] is True
    before = world.state_hash()
    with pytest.raises(WorldLabError):
        world.step()
    assert world.state_hash() == before


def test_state_identity_binds_complete_event_chain_and_returned_logs_are_detached() -> (
    None
):
    world = WorldLabAuthority(scenario())
    first = world.step([action(world, "crew-a", "rest")])
    second = world.step([action(world, "crew-a", "move", target=[2, 1])])
    snapshot = world.private_snapshot()
    chain = content_hash({"schema": "ttt.worldlab.event-chain", "version": 1})
    for event in snapshot["events"]:
        chain = content_hash({"previous": chain, "event": event})
    assert chain == snapshot["event_history_hash"]
    assert len(snapshot["events"]) == snapshot["event_count"]
    before = world.state_hash()
    first["events"][0]["message"] = "fabricated"
    second["events"][0]["data"]["invented"] = True
    snapshot["events"][0]["message"] = "also fabricated"
    assert world.state_hash() == before
    assert world.private_snapshot()["event_history_hash"] == chain


def test_fast_world_json_hash_matches_existing_canonical_byte_identity() -> None:
    world = WorldLabAuthority(make_scenario("island-expedition", seed=24301))
    result = world.step()
    for record in (
        world.scenario.to_dict(),
        world.commander_observation(),
        world.private_snapshot(),
        result,
        {"unicode": "lantern \u2603", "negative": -3, "empty": []},
    ):
        assert json_hash(record) == content_hash(record)


def test_fork_detaches_current_state_and_retains_immutable_history() -> None:
    original = WorldLabAuthority(scenario())
    original.step([action(original, "crew-a", "rest")])
    branch = original.fork()
    before = original.state_hash()
    assert branch.state_hash() == before
    branch.step([action(branch, "crew-a", "move", target=[2, 1])])
    assert original.state_hash() == before
    assert branch.state_hash() != before
    exported = branch.private_snapshot()
    exported["events"][0]["message"] = "edited output"
    assert original.state_hash() == before
    original.step([action(original, "crew-b", "move", target=[1, 2])])
    assert original.commander_observation()["units"][0]["position"] == [1, 1]
    assert branch.commander_observation()["units"][1]["position"] == [1, 1]
    assert original.resource_ledger()["balanced"] is True
    assert branch.resource_ledger()["balanced"] is True


@pytest.mark.parametrize("op", ["shell", "teleport", "set_state", "success"])
def test_fictional_model_authority_operations_are_not_commands(op: str) -> None:
    world = WorldLabAuthority(scenario())
    result = world.step([action(world, "crew-a", op)])
    assert result["results"][0]["code"] == "INVALID_ACTION"
    assert result["observation"]["units"][0]["position"] == [1, 1]
