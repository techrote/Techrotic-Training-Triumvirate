"""Fresh experimental inputs only; no frozen/model-admission cases are read."""

from __future__ import annotations

import copy
import json

import pytest

from techrotic_training_triumvirate.schemas.base import content_hash
from techrotic_training_triumvirate.worldlab.cognition import (
    ACTION_PROTOCOL,
    CognitionError,
    CommanderMemory,
    RecordedCommander,
    commander_input,
    make_decision,
    manual_decision,
    parse_decision,
    read_observation,
    source_identity,
    validate_action,
)


def observation() -> dict:
    return {
        "schema": "ttt.worldlab.observation",
        "version": 1,
        "scenario_id": "fresh-cognition-fixture",
        "title": "The Listening Garden",
        "tick": 0,
        "generation": 0,
        "width": 4,
        "height": 4,
        "max_ticks": 100,
        "status": "running",
        "units": [
            {
                "id": "rook",
                "name": "Rook",
                "role": "engineer",
                "position": [0, 0],
                "capabilities": ["move", "gather", "carry", "work", "engineer"],
                "energy": 10,
                "max_energy": 18,
                "capacity": 8,
                "cargo": {},
                "status": "idle",
                "order": None,
            }
        ],
        "cells": [
            {
                "x": 0,
                "y": 0,
                "terrain": "plains",
                "move_cost": 1,
                "passable": True,
                "resources": {"timber": 3},
                "hazard": "clear",
                "observed_tick": 0,
                "current": True,
            }
        ],
        "objectives": [
            {
                "id": "relay",
                "name": "Garden relay",
                "position": [3, 3],
                "kind": "relay",
                "requires": {"timber": 2},
                "inventory": None,
                "supplied": None,
                "work_required": 4,
                "work_done": None,
                "required_workers": 1,
                "required_capability": "engineer",
                "prerequisites": [],
                "status": "pending",
                "deadline": 80,
                "observed_tick": None,
                "current": False,
            }
        ],
        "feedback": [],
        "events": [],
    }


def action(**changes: object) -> dict:
    value = {
        "protocol": ACTION_PROTOCOL,
        "id": "order-0",
        "generation": 0,
        "unit_id": "rook",
        "op": "work",
        "target_id": "relay",
    }
    value.update(changes)
    return value


def decision() -> dict:
    return make_decision(
        [action()],
        generation=0,
        decision_id="proposal-0",
        source=source_identity("scripted-control", "fixture"),
    ).to_dict()


def advance(value: dict, tick: int = 1) -> dict:
    result = copy.deepcopy(value)
    result["tick"] = tick
    result["generation"] = tick
    for cell in result["cells"]:
        cell["current"] = False
    for obj in result["objectives"]:
        obj["current"] = False
    return result


@pytest.mark.parametrize(
    "change",
    [
        {"generation": True},
        {"generation": 0.0},
        {"generation": -1},
        {"generation": 513},
        {"op": "run_shell"},
        {"shell": "touch SHOULD_NEVER_EXIST"},
        {"protocol": "ttt-command-v1"},
        {"target_id": "../outside"},
    ],
)
def test_action_refuses_unsafe_or_incompatible_wire(change: dict) -> None:
    with pytest.raises(CognitionError):
        validate_action(action(**change))


def test_tactical_values_are_never_silently_repaired() -> None:
    proposal = action(target_id="unknown-but-syntactically-valid")
    assert validate_action(proposal) == proposal
    with pytest.raises(CognitionError, match="stale"):
        validate_action(proposal, generation=1)
    assert proposal["generation"] == 0


def test_duplicate_keys_invalid_sources_and_nested_limits() -> None:
    raw = json.dumps(decision())
    with pytest.raises(CognitionError):
        parse_decision(
            raw.replace('"generation": 0', '"generation": 0, "generation": 1')
        )
    value = decision()
    value["source"]["kind"] = "admitted-model"
    with pytest.raises(CognitionError, match="authorize"):
        parse_decision(value)
    value = decision()
    value["source"]["path"] = "/home/weights.bin"
    with pytest.raises(CognitionError):
        parse_decision(value)
    value = decision()
    value["communications"] = [{"extra": [[[[[["x"]]]]]]}] * 300
    with pytest.raises(CognitionError):
        parse_decision(value)
    with pytest.raises(CognitionError):
        parse_decision('{"anything": NaN}')


def test_decision_source_and_generation_are_bound_and_detached() -> None:
    parsed = parse_decision(decision(), generation=0)
    source = source_identity("scripted-control", "fixture")
    assert parse_decision(parsed, expected_source=source) == parsed
    with pytest.raises(CognitionError, match="source"):
        parse_decision(parsed, expected_source=source_identity("manual", "operator"))
    with pytest.raises(CognitionError, match="stale"):
        parse_decision(parsed, generation=1)
    detached = parsed.actions
    detached[0]["target_id"] = "mutated"
    assert parsed.actions[0]["target_id"] == "relay"
    assert parsed.to_json() == parse_decision(parsed.to_json()).to_json()


def test_batch_limits_and_identity_uniqueness() -> None:
    value = decision()
    value["actions"] = [action(), action(id="order-1")]
    with pytest.raises(CognitionError, match="one action"):
        parse_decision(value)
    value["actions"] = [action(), action(unit_id="another")]
    with pytest.raises(CognitionError, match="duplicate"):
        parse_decision(value)
    value["actions"] = [action(id=f"order-{i}", unit_id=f"unit-{i}") for i in range(9)]
    with pytest.raises(CognitionError):
        parse_decision(value)


def test_communications_are_inert_proposals_not_outcomes() -> None:
    value = decision()
    value["communications"] = [
        {
            "channel": "team",
            "intent": "plan",
            "text": (
                "I propose <script>alert('not executed')</script>; never a receipt."
            ),
            "objective_id": "relay",
            "unit_ids": ["rook"],
        }
    ]
    parsed = parse_decision(value)
    assert parsed.communications[0]["intent"] == "plan"
    assert "script" in parsed.communications[0]["text"]
    assert manual_decision([], generation=0).source["kind"] == "manual"


@pytest.mark.parametrize("surface", ["root", "unit", "cell", "objective", "event"])
def test_private_fields_cannot_be_added_to_admitted_projection(surface: str) -> None:
    value = observation()
    if surface == "root":
        value["private_snapshot"] = "PRIVATE_SENTINEL"
    elif surface == "unit":
        value["units"][0]["hidden_orders"] = "PRIVATE_SENTINEL"
    elif surface == "cell":
        value["cells"][0]["future_hazard"] = "PRIVATE_SENTINEL"
    elif surface == "objective":
        value["objectives"][0]["evaluation_answer"] = "PRIVATE_SENTINEL"
    else:
        value["events"] = [
            {
                "id": "event-0",
                "tick": 0,
                "kind": "change",
                "unit_id": None,
                "action_id": None,
                "position": None,
                "code": "NOTICE",
                "message": "Notice",
                "data": {"secret": "PRIVATE_SENTINEL"},
                "visibility": "commander",
            }
        ]
    with pytest.raises(CognitionError):
        commander_input(value)


def test_observer_event_and_unobserved_progress_are_rejected() -> None:
    value = observation()
    value["events"] = [
        {
            "id": "event-0",
            "tick": 0,
            "kind": "change",
            "unit_id": None,
            "action_id": None,
            "position": None,
            "code": "NOTICE",
            "message": "Private",
            "data": {},
            "visibility": "observer",
        }
    ]
    with pytest.raises(CognitionError, match="observer-only"):
        read_observation(value)
    value = observation()
    value["objectives"][0]["inventory"] = {"timber": 2}
    with pytest.raises(CognitionError, match="private progress"):
        read_observation(value)
    with pytest.raises(CognitionError):
        commander_input({"observation": observation(), "private": "PRIVATE_SENTINEL"})


def test_memory_is_observation_derived_idempotent_and_temporally_honest() -> None:
    memory = CommanderMemory()
    first = observation()
    memory.observe(first)
    initial = memory.content_hash()
    memory.observe(copy.deepcopy(first))
    assert memory.content_hash() == initial
    second = advance(first, 4)
    memory.observe(second)
    snapshot = memory.to_dict()
    assert snapshot["authority"] is False
    assert snapshot["observations_seen"] == 2
    assert snapshot["knowledge"][0]["age_ticks"] == 4
    assert snapshot["knowledge"][0]["certainty"] == "last-observed"
    assert snapshot["objectives"][0]["certainty"] == "mission-declaration"
    assert snapshot["knowledge"][0]["source_observation_hash"] == content_hash(first)
    snapshot["knowledge"][0]["terrain"] = "forged"
    assert memory.to_dict()["knowledge"][0]["terrain"] == "plains"
    with pytest.raises(CognitionError, match="time reversal"):
        memory.observe(first)
    conflict = copy.deepcopy(second)
    conflict["units"][0]["energy"] = 9
    with pytest.raises(CognitionError, match="conflicting"):
        memory.observe(conflict)


def test_memory_does_not_turn_acceptance_or_new_plans_into_success() -> None:
    first = observation()
    memory = CommanderMemory()
    memory.observe(first)
    proposed = parse_decision(decision())
    memory.record_decision(proposed)
    memory.set_plan("rook", objective_id="relay", phase="work")
    second = advance(first)
    second["feedback"] = [
        {
            "id": "order-0",
            "unit_id": "rook",
            "op": "work",
            "accepted": True,
            "code": "ACCEPTED",
            "message": "Admitted only",
            "tick": 0,
            "generation": 0,
        }
    ]
    memory.observe(second)
    assert memory.to_dict()["objectives"][0]["status"] == "pending"
    assert memory.to_dict()["intentions"]["rook"]["status"] == "intention-only"
    third = advance(second, 2)
    third["feedback"] = []
    third["events"] = [
        {
            "id": "event-failed",
            "tick": 2,
            "kind": "execution-failed",
            "unit_id": "rook",
            "action_id": "order-0",
            "position": [3, 3],
            "code": "ENERGY_DEPLETED",
            "message": "Execution failed",
            "data": {"objective_id": "relay"},
            "visibility": "commander",
        }
    ]
    memory.observe(third)
    failure = memory.to_dict()["failures"][0]
    assert failure["recovery"] == "pending"
    assert failure["objective_id"] == "relay"
    fourth = advance(third, 3)
    fourth["events"] = [
        {
            "id": "event-completed",
            "tick": 3,
            "kind": "objective-completed",
            "unit_id": "rook",
            "action_id": None,
            "position": [3, 3],
            "code": "COMPLETED",
            "message": "Authority completed relay",
            "data": {"objective_id": "relay"},
            "visibility": "commander",
        }
    ]
    fourth["objectives"][0]["status"] = "complete"
    memory.observe(fourth)
    assert memory.to_dict()["failures"][0]["recovery"] == "objective-completed"


def test_recorded_commander_keeps_exact_actions_and_refuses_new_context() -> None:
    first = observation()
    original = parse_decision(decision())
    records = [
        {"observation_hash": content_hash(first), "decision": original.to_dict()}
    ]
    replay = RecordedCommander(records)
    assert replay.decide(first) == original
    assert replay.decide(first) == original
    with pytest.raises(CognitionError, match="no decision"):
        replay.decide(advance(first))
    different = copy.deepcopy(first)
    different["units"][0]["energy"] = 8
    refused = RecordedCommander(records)
    with pytest.raises(CognitionError, match="another observation"):
        refused.decide(different)
    assert refused.memory.observations_seen == 0
    with pytest.raises(CognitionError, match="duplicate"):
        RecordedCommander(records + records)


def test_cognition_input_contains_only_validated_admitted_surfaces() -> None:
    first = observation()
    payload = commander_input(first)
    assert payload["observation"] == first
    assert payload["observation_hash"] == content_hash(first)
    assert payload["memory"]["authority"] is False
    assert "no model execution" in payload["notice"]
    first["units"][0]["energy"] = 0
    assert payload["observation"]["units"][0]["energy"] == 10


def test_immutable_record_hashes_match_canonical_repository_bytes() -> None:
    observed = read_observation(observation())
    proposed = parse_decision(decision())
    assert observed.content_hash() == content_hash(observed.to_dict())
    assert proposed.content_hash() == content_hash(proposed.to_dict())


def test_nested_event_values_cannot_smuggle_non_public_fields() -> None:
    value = observation()
    value["events"] = [
        {
            "id": "event-0",
            "tick": 0,
            "kind": "change",
            "unit_id": None,
            "action_id": None,
            "position": None,
            "code": "NOTICE",
            "message": "The event label is public.",
            "data": {"status": {"private_plan": "PRIVATE_SENTINEL"}},
            "visibility": "commander",
        }
    ]
    with pytest.raises(CognitionError):
        commander_input(value)


@pytest.mark.parametrize(
    "surface,key,value",
    [
        ("root", "status", "magically-complete"),
        ("unit", "role", "unbounded-executor"),
        ("unit", "capabilities", ["move", "run_shell"]),
        ("cell", "terrain", "teleporter"),
        ("cell", "hazard", "model-decides"),
        ("objective", "status", "probably-complete"),
        ("objective", "required_capability", "run_shell"),
    ],
)
def test_observation_contract_refuses_undefined_semantics(
    surface: str, key: str, value: object
) -> None:
    observed = observation()
    target = observed if surface == "root" else observed[f"{surface}s"][0]
    target[key] = value
    with pytest.raises(CognitionError):
        read_observation(observed)


def test_failure_memory_is_bounded_without_inventing_recovery() -> None:
    memory = CommanderMemory()
    initial = observation()
    memory.observe(initial)
    for tick in range(1, 42):
        value = advance(initial, tick)
        value["feedback"] = [
            {
                "id": f"bad-{tick}",
                "unit_id": "rook",
                "op": "work",
                "accepted": False,
                "code": "ENERGY_DEPLETED",
                "message": "Rest before exertion.",
                "tick": tick - 1,
                "generation": tick - 1,
            }
        ]
        memory.observe(value)
    failures = memory.to_dict()["failures"]
    assert len(failures) == 32
    assert all(item["recovery"] == "pending" for item in failures)
    assert memory.observations_seen == 42
