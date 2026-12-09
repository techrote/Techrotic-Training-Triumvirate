"""Independent readback, corruption, bounds and authority tests."""

from __future__ import annotations

import copy
import json
from typing import Any

import pytest

from techrotic_training_triumvirate.schemas import content_hash
from techrotic_training_triumvirate.worldlab import replay as replay_module
from techrotic_training_triumvirate.worldlab.replay import (
    ReplayError,
    ReplayRecorder,
    authority_at,
    bounded_json,
    verify_replay,
)
from techrotic_training_triumvirate.worldlab.scenarios import make_scenario


def recorder() -> ReplayRecorder:
    return ReplayRecorder(
        make_scenario("floodplain-relief", seed=7319),
        source_revision="working-tree",
    )


def rehash(archive: dict[str, Any]) -> None:
    """Forge consistent digests deliberately; replay must still reject lies."""
    tail_keys = {
        "steps",
        "final_state_hash",
        "final_observation_hash",
        "recording_hash",
    }
    previous = content_hash(
        {key: value for key, value in archive.items() if key not in tail_keys}
    )
    for frame in archive["steps"]:
        frame["previous_hash"] = previous
        frame["result_hash"] = content_hash(frame["result"])
        frame["step_hash"] = content_hash(
            {key: item for key, item in frame.items() if key != "step_hash"}
        )
        previous = frame["step_hash"]
    archive["recording_hash"] = content_hash(
        {key: item for key, item in archive.items() if key != "recording_hash"}
    )


@pytest.mark.parametrize("turns", [0, 1, 7])
def test_verified_prefix_is_not_an_admission_or_model_run(turns: int) -> None:
    run = recorder()
    for _ in range(turns):
        run.step([])
    archive = run.export()
    verification = verify_replay(json.dumps(archive)).to_dict()
    assert verification["verified"] is True
    assert verification["steps"] == turns
    assert verification["model_execution"] is False
    assert verification["admission_evidence"] is False
    assert verification["final_state_hash"] == content_hash(
        run.authority.private_snapshot()
    )
    assert verify_replay(archive).recorder.export() == archive


def test_rejected_action_and_exact_failure_survive_replay() -> None:
    run = recorder()
    observation = run.authority.commander_observation()
    action = {
        "protocol": "ttt-worldlab-action-v1",
        "id": "bad-proposal",
        "generation": observation["generation"],
        "unit_id": "imaginary-unit",
        "op": "wait",
    }
    result = run.step([action])
    assert result["results"][0]["accepted"] is False
    verified = verify_replay(run.export())
    assert verified.to_dict()["rejected_actions"] == 1
    assert verified.recorder.steps[0]["submission"]["actions"] == [action]


@pytest.mark.parametrize(
    "field", ["recording_hash", "final_state_hash", "scenario_hash"]
)
def test_unrecomputed_digest_tampering_is_rejected(field: str) -> None:
    run = recorder()
    run.step([])
    archive = run.export()
    archive[field] = "a" * 64
    with pytest.raises(ReplayError):
        verify_replay(archive)


def test_fabricated_success_is_rejected_even_with_recomputed_hashes() -> None:
    run = recorder()
    run.step([])
    archive = run.export()
    archive["steps"][0]["result"]["success"] = True
    archive["steps"][0]["result"]["done"] = True
    rehash(archive)
    with pytest.raises(ReplayError, match="authoritative replay diverged"):
        verify_replay(archive)


def test_changed_action_is_not_accepted_as_unchanged_outcome() -> None:
    run = recorder()
    run.step([])
    archive = run.export()
    archive["steps"][0]["submission"]["actions"] = [
        {
            "protocol": "ttt-worldlab-action-v1",
            "id": "forged-proposal",
            "generation": 0,
            "unit_id": "does-not-exist",
            "op": "wait",
        }
    ]
    rehash(archive)
    with pytest.raises(ReplayError, match="authoritative replay diverged"):
        verify_replay(archive)


def test_boolean_sequence_and_unsupported_protocol_refuse() -> None:
    run = recorder()
    run.step([])
    for field, value in (("schema_version", True), ("authority_protocol", "future")):
        archive = run.export()
        archive[field] = value
        rehash(archive)
        with pytest.raises(ReplayError):
            verify_replay(archive)
    archive = run.export()
    archive["steps"][0]["index"] = True
    rehash(archive)
    with pytest.raises(ReplayError, match="integer"):
        verify_replay(archive)


def test_unknown_fields_are_not_silently_discarded() -> None:
    archive = recorder().export()
    archive["optimizer"] = "launch"
    rehash(archive)
    with pytest.raises(ReplayError, match="exactly"):
        verify_replay(archive)


@pytest.mark.parametrize(
    "value",
    [
        '{"x":1,"x":2}',
        '{"x":NaN}',
        '{"x":Infinity}',
        b'{"x":"\xff"}',
        {"x": float("nan")},
        {"x": 2**63},
        {"x": {1: "bad-key"}},
        {"x": object()},
    ],
)
def test_transport_refuses_ambiguous_or_non_json_values(value: object) -> None:
    with pytest.raises(ReplayError):
        bounded_json(value)


def test_depth_cycles_and_size_are_bounded() -> None:
    deep: dict[str, Any] = {}
    for _ in range(30):
        deep = {"child": deep}
    with pytest.raises(ReplayError, match="nesting"):
        bounded_json(deep)
    cycle: dict[str, Any] = {}
    cycle["child"] = cycle
    with pytest.raises(ReplayError, match="nesting"):
        bounded_json(cycle)
    with pytest.raises(ReplayError, match="byte limit"):
        bounded_json({"text": "large" * 20}, max_bytes=64)


def test_recording_budget_refusal_does_not_advance_authority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = recorder()
    before = content_hash(run.authority.private_snapshot())
    monkeypatch.setattr(replay_module, "MAX_REPLAY_BYTES", 1)
    with pytest.raises(ReplayError, match="budget"):
        run.step([])
    assert run.step_count == 0
    assert content_hash(run.authority.private_snapshot()) == before


def test_caller_mutations_cannot_rewrite_the_recording() -> None:
    run = recorder()
    run.step([])
    archive = run.export()
    initial_hash = archive["recording_hash"]
    archive["steps"].clear()
    copied_steps = run.steps
    copied_steps[0]["result"]["tick"] = 999
    assert run.export()["recording_hash"] == initial_hash
    assert verify_replay(run.export()).to_dict()["steps"] == 1


def test_no_model_execution_attribution_is_silently_accepted() -> None:
    run = recorder()
    for kind in ("model", "admitted-model", ["scripted-control"]):
        with pytest.raises(ReplayError):
            run.step(
                [],
                source={"kind": kind, "policy_id": "fake", "policy_version": "1"},
            )
    assert run.step_count == 0


def test_empty_explicit_source_refuses_without_mutation() -> None:
    run = recorder()
    before = run.export()
    with pytest.raises(ReplayError):
        run.step([], source={})
    assert run.export() == before
    assert run.authority.tick == 0
    run.step([])
    run.step([], source=None)
    assert all(
        frame["submission"]["source"] == replay_module.MANUAL_SOURCE
        for frame in run.steps
    )
    assert verify_replay(run.export()).to_dict()["steps"] == 2


def test_verified_cursor_matches_recorded_state_without_policy() -> None:
    run = recorder()
    run.step([])
    expected = copy.deepcopy(run.authority.private_snapshot())
    run.step([])
    assert authority_at(run, 1).private_snapshot() == expected
    assert authority_at(run, 0).tick == 0
    assert run.authority.tick == 2
    with pytest.raises(ReplayError, match="integer"):
        authority_at(run, True)


def test_actual_recorded_commander_identity_integrates() -> None:
    from techrotic_training_triumvirate.worldlab.cognition import (
        RecordedCommander,
        read_observation,
    )
    from techrotic_training_triumvirate.worldlab.policies import ScriptedCommander

    run = recorder()
    observation = run.authority.commander_observation()
    original = ScriptedCommander().decide(observation)
    recorded = RecordedCommander(
        [
            {
                "observation_hash": read_observation(observation).content_hash(),
                "decision": original.to_dict(),
            }
        ]
    )
    proposal = recorded.decide(observation)
    run.step(
        proposal.actions,
        source=recorded.identity,
        communications=proposal.communications,
    )
    assert verify_replay(run.export()).to_dict()["model_execution"] is False
    assert run.steps[0]["submission"]["source"]["kind"] == "recorded-decision"


def test_display_projection_is_detached_without_old_map_copies() -> None:
    run = recorder()
    for _ in range(4):
        run.step([])
    before = run.export()["recording_hash"]
    summary = run.history_summary(3)
    assert len(summary["timeline"]) == 4
    assert summary["last_frame"]["index"] == 3
    assert "observation" not in summary["timeline"][0]
    summary["last_frame"]["result"]["tick"] = 999
    summary["timeline"].clear()
    assert run.export()["recording_hash"] == before


def test_verified_handle_refuses_changed_recorder() -> None:
    run = recorder()
    run.step([])
    verified = verify_replay(run.export())
    assert verified.to_dict()["verified"] is True
    verified.recorder.step([])
    with pytest.raises(ReplayError, match="verified recording changed"):
        verified.to_dict()
    fresh = verify_replay(verified.recorder.export())
    assert fresh.to_dict()["verified"] is True
    assert fresh.to_dict()["steps"] == 2


def test_valid_multiline_decision_communications_roundtrip() -> None:
    from techrotic_training_triumvirate.worldlab.cognition import (
        DECISION_PROTOCOL,
        parse_decision,
    )

    run = recorder()
    decision = parse_decision(
        {
            "protocol": DECISION_PROTOCOL,
            "id": "multiline",
            "generation": 0,
            "actions": [],
            "source": {
                "kind": "manual",
                "policy_id": "human-operator",
                "policy_version": "worldlab-manual-v1",
            },
            "communications": [
                {
                    "channel": "team",
                    "intent": "report",
                    "text": "First line\nSecond line\twith an inert tab.",
                    "objective_id": None,
                    "unit_ids": [],
                }
            ],
        }
    )
    run.step(
        decision.actions,
        source=decision.source,
        communications=decision.communications,
    )
    assert verify_replay(run.export()).to_dict()["steps"] == 1
    assert run.steps[0]["submission"]["communications"] == decision.communications


@pytest.mark.parametrize("invalid", ["intent", "count", "length", "missing"])
def test_replay_uses_the_decision_communication_contract(invalid: str) -> None:
    message = {
        "channel": "team",
        "intent": "report",
        "text": "A bounded report.",
        "objective_id": None,
        "unit_ids": [],
    }
    messages = [message]
    if invalid == "intent":
        message["intent"] = "world-success-created"
    elif invalid == "count":
        messages = [dict(message) for _ in range(5)]
    elif invalid == "length":
        message["text"] = "x" * 513
    else:
        del message["objective_id"]
    run = recorder()
    before = run.authority.state_hash()
    with pytest.raises(ReplayError):
        run.step([], communications=messages)
    assert run.step_count == 0
    assert run.authority.state_hash() == before
