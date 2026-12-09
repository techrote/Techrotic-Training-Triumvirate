"""Observable controls use fresh authored worlds, never protected evaluation data."""

from __future__ import annotations

import copy

import pytest

from techrotic_training_triumvirate.worldlab.authority import WorldLabAuthority
from techrotic_training_triumvirate.worldlab.cognition import (
    CognitionError,
    read_observation,
)
from techrotic_training_triumvirate.worldlab.model import SCENARIO_VERSION, Scenario
from techrotic_training_triumvirate.worldlab.policies import (
    ScriptedCommander,
    WaitCommander,
    policy_catalog,
)
from techrotic_training_triumvirate.worldlab.scenarios import make_scenario


def fixture() -> dict:
    return {
        "schema": "ttt.worldlab.scenario",
        "version": 1,
        "generator_version": SCENARIO_VERSION,
        "id": "fresh-policy-fixture",
        "title": "Glass Garden",
        "description": "Fresh cooperation fixture.",
        "seed": 3712,
        "width": 7,
        "height": 5,
        "max_ticks": 100,
        "cells": [
            {
                "position": [x, y],
                "terrain": "plains",
                "resources": {},
                "hazard": "clear",
            }
            for y in range(5)
            for x in range(7)
        ],
        "units": [
            {
                "id": "engineer",
                "name": "Wren",
                "role": "engineer",
                "position": [0, 1],
                "max_energy": 18,
                "capacity": 8,
                "energy": 18,
                "cargo": {},
            },
            {
                "id": "porter",
                "name": "Crate",
                "role": "hauler",
                "position": [0, 2],
                "max_energy": 20,
                "capacity": 12,
                "energy": 20,
                "cargo": {},
            },
        ],
        "objectives": [
            {
                "id": "garden",
                "name": "Glass Garden relay",
                "position": [1, 1],
                "kind": "relay",
                "requires": {},
                "work_required": 4,
                "required_workers": 2,
                "required_capability": "engineer",
                "prerequisites": [],
                "deadline": 90,
            }
        ],
        "events": [],
    }


def run(scenario: Scenario, style: str, cap: int = 512) -> tuple[dict, list[dict]]:
    authority = WorldLabAuthority(scenario)
    commander = ScriptedCommander(style)
    trace = []
    result = {}
    for _ in range(cap):
        observed = authority.commander_observation()
        decision = commander.decide(observed)
        result = authority.step(decision.actions)
        trace.append(
            {
                "generation": decision.generation,
                "actions": decision.actions,
                "results": result["results"],
                "status": result["observation"]["status"],
            }
        )
        if result["done"]:
            break
    return result, trace


@pytest.mark.parametrize("style", ["steward", "pathfinder", "quartermaster"])
def test_cooperative_workers_and_specialist_complete_real_authoritative_work(
    style: str,
) -> None:
    result, trace = run(Scenario.from_dict(fixture()), style, 30)
    assert result["success"], trace
    assert any(
        sum(action["op"] == "work" for action in step["actions"]) >= 1 for step in trace
    )
    assert result["observation"]["objectives"][0]["status"] == "complete"


@pytest.mark.parametrize("style", ["steward", "pathfinder", "quartermaster"])
@pytest.mark.parametrize(
    "scenario_id",
    ["floodplain-relief", "island-expedition", "winter-relay", "ashfall-salvage"],
)
def test_scripted_reference_can_finish_authored_scenarios(
    scenario_id: str, style: str
) -> None:
    result, trace = run(make_scenario(scenario_id, seed=24301), style)
    assert result["success"], {
        "scenario": scenario_id,
        "style": style,
        "last_turns": trace[-8:],
        "objectives": result["observation"]["objectives"],
    }


def test_hidden_terrain_and_resources_cannot_change_same_observed_decision() -> None:
    original = make_scenario("floodplain-relief", seed=73001)
    authority = WorldLabAuthority(original)
    observed = authority.commander_observation()
    discovered = {(cell["x"], cell["y"]) for cell in observed["cells"]}
    modified = original.to_dict()
    hidden = next(
        cell for cell in modified["cells"] if tuple(cell["position"]) not in discovered
    )
    hidden["resources"] = {"lumen": 63}
    shadow = WorldLabAuthority(Scenario.from_dict(modified))
    assert shadow.commander_observation() == observed
    for style in ("steward", "pathfinder", "quartermaster"):
        left, right = ScriptedCommander(style), ScriptedCommander(style)
        assert left.decide(observed) == right.decide(shadow.commander_observation())
        assert left.memory.to_dict() == right.memory.to_dict()


def test_styles_change_priorities_not_just_speech() -> None:
    value = fixture()
    value["units"] = value["units"][:1]
    value["units"][0]["position"] = [0, 2]
    distant = value["objectives"][0]
    distant.update(
        {
            "position": [6, 2],
            "required_workers": 1,
            "work_required": 2,
        }
    )
    near = copy.deepcopy(distant)
    near.update(
        {
            "id": "near-survey",
            "name": "Nearby glass survey",
            "kind": "survey",
            "position": [1, 2],
            "required_capability": "work",
            "deadline": None,
        }
    )
    value["objectives"].append(near)
    authority = WorldLabAuthority(Scenario.from_dict(value))
    observed = authority.commander_observation()
    steward = ScriptedCommander("steward").decide(observed)
    pathfinder = ScriptedCommander("pathfinder").decide(observed)
    assert steward.actions != pathfinder.actions
    assert steward.communications != pathfinder.communications
    assert steward.source["kind"] == "scripted-control"
    assert pathfinder.source["policy_id"] == "worldlab-pathfinder"


def test_cargo_reservation_does_not_duplicate_site_demand() -> None:
    value = fixture()
    for unit in value["units"]:
        unit["position"] = [0, 1]
        unit["cargo"] = {"timber": 4}
    value["objectives"][0]["requires"] = {"timber": 4}
    authority = WorldLabAuthority(Scenario.from_dict(value))
    commander = ScriptedCommander("quartermaster")
    decision = commander.decide(authority.commander_observation())
    deposits = [action for action in decision.actions if action["op"] == "deposit"]
    assert sum(action["amount"] for action in deposits) == 4
    assert all(action["op"] != "gather" for action in decision.actions)
    assert len({action["unit_id"] for action in decision.actions}) == len(
        decision.actions
    )


def test_energy_recovery_is_observable_and_still_finishes() -> None:
    value = fixture()
    for unit in value["units"]:
        unit["energy"] = 1
    result, trace = run(Scenario.from_dict(value), "steward", 60)
    assert result["success"], trace[-8:]
    assert any(action["op"] == "rest" for item in trace for action in item["actions"])
    assert all(
        not any(not receipt["accepted"] for receipt in item["results"])
        for item in trace
    )


def test_decision_is_idempotent_and_caller_mutation_cannot_change_memory() -> None:
    authority = WorldLabAuthority(Scenario.from_dict(fixture()))
    commander = ScriptedCommander()
    observed = authority.commander_observation()
    first = commander.decide(observed)
    memory_hash = commander.memory.content_hash()
    assert commander.decide(copy.deepcopy(observed)) == first
    assert commander.memory.content_hash() == memory_hash
    detached = first.actions
    detached.clear()
    assert first.actions
    observed["units"][0]["energy"] = 1
    with pytest.raises(CognitionError, match="conflicting"):
        commander.decide(observed)


def test_bound_control_identity_and_reset_have_no_model_fallback() -> None:
    authority = WorldLabAuthority(Scenario.from_dict(fixture()))
    commander = ScriptedCommander()
    original = commander.decide(authority.commander_observation())
    result = authority.step(original.actions)
    commander.decide(result["observation"])
    with pytest.raises(CognitionError, match="time reversal"):
        commander.decide(
            WorldLabAuthority(Scenario.from_dict(fixture())).commander_observation()
        )
    commander.reset()
    assert (
        commander.decide(
            WorldLabAuthority(Scenario.from_dict(fixture())).commander_observation()
        )
        == original
    )
    with pytest.raises(CognitionError, match="unknown"):
        ScriptedCommander("admitted-model")
    assert all(item["model_execution"] is False for item in policy_catalog())


def test_passive_control_is_real_no_action_baseline() -> None:
    authority = WorldLabAuthority(Scenario.from_dict(fixture()))
    commander = WaitCommander()
    observed = authority.commander_observation()
    result = authority.step(commander.decide(observed).actions)
    assert result["observation"]["objectives"][0]["status"] == "pending"
    assert not result["success"]
    assert read_observation(result["observation"]).generation == 1


def test_environmental_execution_failure_is_followed_by_observed_rerouting() -> None:
    value = fixture()
    value["units"] = value["units"][:1]
    value["units"][0]["position"] = [0, 2]
    value["objectives"][0].update(
        {"position": [3, 2], "required_workers": 1, "work_required": 2}
    )
    value["events"] = [
        {
            "id": "unexpected-flood",
            "tick": 1,
            "kind": "hazard",
            "positions": [[1, 2]],
            "value": "flood",
            "announcement": None,
        }
    ]
    authority = WorldLabAuthority(Scenario.from_dict(value))
    commander = ScriptedCommander("steward")
    first = commander.decide(authority.commander_observation())
    assert first.actions[0]["target"] == [1, 2]
    failed = authority.step(first.actions)
    assert any(event["code"] == "BLOCKED" for event in failed["events"])
    second = commander.decide(failed["observation"])
    assert second.actions[0].get("target") != [1, 2]
    assert commander.memory.to_dict()["failures"][0]["recovery"] == "pending"
    result = authority.step(second.actions)
    for _ in range(20):
        if result["done"]:
            break
        result = authority.step(commander.decide(result["observation"]).actions)
    assert result["success"]
    commander.decide(result["observation"])
    failure = commander.memory.to_dict()["failures"][0]
    assert failure["objective_association"] == "commander-intention"
    assert failure["recovery"] == "objective-completed"
    assert failure["recovery_event_id"] is not None
