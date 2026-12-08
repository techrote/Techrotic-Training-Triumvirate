"""Bounded recordings and independent authority replay for the experimental world.

This format is separate from admitted commander episodes and evaluation data.
Replay executes recorded action proposals, never models or embedded programs.
Content hashes detect corruption; they do not authenticate an archive's author.
"""

from __future__ import annotations

import copy
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from ..schemas import canonical_json, content_hash
from .authority import WorldLabAuthority
from .model import Scenario

REPLAY_SCHEMA = "ttt.worldlab.replay"
REPLAY_VERSION = 1
AUTHORITY_PROTOCOL = "ttt-worldlab-action-v1"
MAX_REPLAY_BYTES = 16 * 1024 * 1024
MAX_REPLAY_STEPS = 1024
MAX_JSON_DEPTH = 24
MAX_JSON_NODES = 1_000_000
MAX_ACTIONS = 8
_HASH = re.compile(r"[0-9a-f]{64}\Z")
_SOURCES = frozenset({"manual", "scripted-control", "recorded-decision"})
MANUAL_SOURCE = {
    "kind": "manual",
    "policy_id": "human-operator",
    "policy_version": "worldlab-manual-v1",
}


class ReplayError(ValueError):
    """A malformed, unsupported, over-budget, or divergent recording."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ReplayError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _constant(value: str) -> None:
    raise ReplayError(f"non-finite JSON constant: {value}")


def bounded_json(
    value: object, *, max_bytes: int = MAX_REPLAY_BYTES
) -> dict[str, Any]:
    """Decode and detach bounded JSON, including for in-process callers."""
    decoded: object
    if isinstance(value, (str, bytes)):
        try:
            raw = value.encode("utf-8") if isinstance(value, str) else value
            if len(raw) > max_bytes:
                raise ReplayError(f"JSON exceeds {max_bytes} byte limit")
            decoded = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_unique_object,
                parse_constant=_constant,
            )
        except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
            raise ReplayError("invalid UTF-8 JSON object") from exc
    else:
        decoded = value
    if not isinstance(decoded, dict):
        raise ReplayError("JSON root must be an object")
    stack: list[tuple[object, int]] = [(decoded, 0)]
    nodes = 0
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if nodes > MAX_JSON_NODES:
            raise ReplayError("JSON node budget exceeded")
        if depth > MAX_JSON_DEPTH:
            raise ReplayError("JSON nesting limit exceeded")
        if item is None or isinstance(item, bool):
            continue
        if isinstance(item, str):
            if len(item) > 262_144:
                raise ReplayError("JSON string length limit exceeded")
        elif isinstance(item, int):
            if not -(2**63) <= item < 2**63:
                raise ReplayError("JSON integer outside signed 64-bit range")
        elif isinstance(item, float):
            if not math.isfinite(item):
                raise ReplayError("non-finite JSON number")
        elif isinstance(item, dict):
            if len(item) > 16_384:
                raise ReplayError("JSON object entry budget exceeded")
            for key, child in item.items():
                if not isinstance(key, str):
                    raise ReplayError("JSON object keys must be strings")
                stack.append((key, depth + 1))
                stack.append((child, depth + 1))
        elif isinstance(item, list):
            if len(item) > 65_536:
                raise ReplayError("JSON array entry budget exceeded")
            stack.extend((child, depth + 1) for child in item)
        else:
            raise ReplayError(f"unsupported JSON value: {type(item).__name__}")
    try:
        encoded = canonical_json(decoded).encode("utf-8")
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ReplayError("invalid canonical JSON") from exc
    if len(encoded) > max_bytes:
        raise ReplayError(f"JSON exceeds {max_bytes} byte limit")
    return cast(dict[str, Any], copy.deepcopy(decoded))


def _keys(value: object, keys: set[str], where: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != keys:
        raise ReplayError(f"{where} must have exactly {sorted(keys)}")
    return cast(dict[str, Any], value)


def _integer(value: object, low: int, high: int, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReplayError(f"{where} must be an integer")
    if not low <= value <= high:
        raise ReplayError(f"{where} outside {low}..{high}")
    return value


def _string(value: object, where: str, *, maximum: int = 128) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= maximum:
        raise ReplayError(f"{where} must be a nonempty string <= {maximum} characters")
    if any(ord(char) < 32 for char in value):
        raise ReplayError(f"{where} contains control characters")
    return value


def _submission(
    actions: Sequence[Mapping[str, Any]],
    source: Mapping[str, Any],
    communications: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    # Malformed action proposals are not repaired. The authority records its
    # actual rejection; this layer bounds transport and source attribution.
    if len(actions) > MAX_ACTIONS:
        raise ReplayError(f"at most {MAX_ACTIONS} actions are allowed per tick")
    if any(not isinstance(action, dict) for action in actions):
        raise ReplayError("actions must be JSON objects")
    source_value = _keys(
        dict(source), {"kind", "policy_id", "policy_version"}, "decision source"
    )
    if _string(source_value["kind"], "source.kind") not in _SOURCES:
        raise ReplayError("source must identify a model-free experimental proposal")
    _string(source_value["policy_id"], "source.policy_id")
    _string(source_value["policy_version"], "source.policy_version")
    if len(communications) > 8:
        raise ReplayError("at most eight communications are allowed per tick")
    for communication in communications:
        if not isinstance(communication, dict):
            raise ReplayError("communications must be JSON objects")
        required = {"channel", "text", "intent", "unit_ids"}
        if not required <= set(communication) <= required | {"objective_id"}:
            raise ReplayError("communication has missing or unknown fields")
        if communication["channel"] != "team":
            raise ReplayError("only the inert team communication channel is supported")
        _string(communication["text"], "communication.text", maximum=1024)
        _string(communication["intent"], "communication.intent", maximum=64)
        units = communication["unit_ids"]
        if not isinstance(units, list) or len(units) > 8:
            raise ReplayError("communication.unit_ids must be an array of <= 8 ids")
        for unit in units:
            _string(unit, "communication.unit_id")
        if communication.get("objective_id") is not None:
            _string(communication["objective_id"], "communication.objective_id")
    return bounded_json(
        {
            "actions": list(actions),
            "source": source_value,
            "communications": list(communications),
        },
        max_bytes=128 * 1024,
    )


class ReplayRecorder:
    """Transactional recording around a fresh deterministic authority."""

    def __init__(
        self,
        scenario: Scenario | dict[str, Any],
        *,
        source_revision: str = "working-tree",
    ) -> None:
        raw = scenario.to_dict() if isinstance(scenario, Scenario) else scenario
        self.scenario = Scenario.from_dict(bounded_json(raw))
        self.source_revision = _string(source_revision, "source_revision")
        self.authority = WorldLabAuthority(self.scenario)
        self._steps: list[dict[str, Any]] = []
        self._header: dict[str, Any] = {
            "schema": REPLAY_SCHEMA,
            "schema_version": REPLAY_VERSION,
            "authority_protocol": AUTHORITY_PROTOCOL,
            "scenario": self.scenario.to_dict(),
            "scenario_hash": content_hash(self.scenario.to_dict()),
            "source_revision": self.source_revision,
            "initial_state_hash": content_hash(self.authority.private_snapshot()),
            "initial_observation_hash": content_hash(
                self.authority.commander_observation()
            ),
        }
        self._chain_hash = content_hash(self._header)
        self._encoded_bytes = len(canonical_json(self._header).encode("utf-8")) + 1024

    @property
    def step_count(self) -> int:
        return len(self._steps)

    @property
    def steps(self) -> list[dict[str, Any]]:
        """Detached history; consumers cannot mutate the recording."""
        return copy.deepcopy(self._steps)

    def history_summary(
        self, cursor: int, *, observer: bool = False
    ) -> dict[str, Any]:
        """Project display history without recopying every prior map.

        Full observations remain archived. A live display needs only the latest
        frame, bounded event/speech windows and small timeline counters.
        """
        _integer(cursor, 0, self.step_count, "history cursor")
        displayed = self._steps[:cursor]
        events: dict[str, Any] = {}
        communications: list[dict[str, Any]] = []
        for frame in displayed[-32:]:
            surface = (
                frame["result"] if observer else frame["result"]["observation"]
            )
            for event in surface.get("events", []):
                events[str(event.get("id") or content_hash(event))] = event
            for speech in frame["submission"]["communications"]:
                communications.append(
                    {
                        **speech,
                        "tick": frame["result"]["tick"],
                        "source": frame["submission"]["source"],
                    }
                )
        timeline = [
            {
                "index": frame["index"],
                "tick": frame["result"]["tick"],
                "accepted": sum(
                    item.get("accepted") is True
                    for item in frame["result"].get("results", [])
                ),
                "rejected": sum(
                    item.get("accepted") is False
                    for item in frame["result"].get("results", [])
                ),
                "events": len(
                    (
                        frame["result"]
                        if observer
                        else frame["result"]["observation"]
                    ).get("events", [])
                ),
                "source": frame["submission"]["source"]["kind"],
            }
            for frame in self._steps
        ]
        return copy.deepcopy(
            {
                "last_frame": displayed[-1] if displayed else None,
                "events": list(events.values())[-96:],
                "communications": communications[-24:],
                "timeline": timeline,
                "accepted": sum(frame["accepted"] for frame in timeline[:cursor]),
                "rejected": sum(frame["rejected"] for frame in timeline[:cursor]),
            }
        )

    def step(
        self,
        actions: Sequence[Mapping[str, Any]] = (),
        *,
        source: Mapping[str, Any] | None = None,
        communications: Sequence[Mapping[str, Any]] = (),
    ) -> dict[str, Any]:
        if self.step_count >= MAX_REPLAY_STEPS:
            raise ReplayError(f"recording reached its {MAX_REPLAY_STEPS}-tick limit")
        submission = _submission(actions, source or MANUAL_SOURCE, communications)
        before_hash = content_hash(self.authority.commander_observation())
        # Publish only after the complete frame fits. Limits cannot leave a
        # simulation tick advanced without a corresponding durable record.
        candidate = self.authority.fork()
        result = candidate.step(submission["actions"])
        frame: dict[str, Any] = {
            "index": self.step_count + 1,
            "submission": submission,
            "before_observation_hash": before_hash,
            "result": result,
            "result_hash": content_hash(result),
            "authoritative_state_hash": candidate.state_hash(),
            "observation_hash": content_hash(result["observation"]),
            "previous_hash": self._chain_hash,
        }
        frame["step_hash"] = content_hash(frame)
        frame_bytes = len(canonical_json(frame).encode("utf-8")) + 1
        if self._encoded_bytes + frame_bytes > MAX_REPLAY_BYTES:
            raise ReplayError("recording byte budget exhausted; export and reset")
        self.authority = candidate
        self._steps.append(copy.deepcopy(frame))
        self._chain_hash = frame["step_hash"]
        self._encoded_bytes += frame_bytes
        return cast(dict[str, Any], copy.deepcopy(result))

    def export(self) -> dict[str, Any]:
        result = {
            **self._header,
            "steps": self._steps,
            "final_state_hash": content_hash(self.authority.private_snapshot()),
            "final_observation_hash": content_hash(
                self.authority.commander_observation()
            ),
        }
        result["recording_hash"] = content_hash(result)
        return copy.deepcopy(result)


@dataclass(frozen=True)
class VerifiedReplay:
    """Verified authority reconstruction and a small portable verification result."""

    recorder: ReplayRecorder
    recording_hash: str

    def to_dict(self) -> dict[str, Any]:
        archive = self.recorder.export()
        failures = sum(
            1
            for step in archive["steps"]
            for result in step["result"].get("results", [])
            if result.get("accepted") is False
        )
        return {
            "verified": True,
            "schema": REPLAY_SCHEMA,
            "schema_version": REPLAY_VERSION,
            "steps": self.recorder.step_count,
            "recording_hash": self.recording_hash,
            "scenario_hash": archive["scenario_hash"],
            "final_state_hash": archive["final_state_hash"],
            "final_observation_hash": archive["final_observation_hash"],
            "source_revision": archive["source_revision"],
            "rejected_actions": failures,
            "execution": "recorded actions replayed by deterministic authority",
            "model_execution": False,
            "admission_evidence": False,
        }


def verify_replay(value: object) -> VerifiedReplay:
    """Verify all fields, observations and outcomes by actual re-execution.

    Recomputing outer digests cannot turn a fabricated result into a valid
    transition. Source revision and controller attribution are declarations,
    not signatures or attestations of model execution.
    """
    archive = bounded_json(value)
    _keys(
        archive,
        {
            "schema",
            "schema_version",
            "authority_protocol",
            "scenario",
            "scenario_hash",
            "source_revision",
            "initial_state_hash",
            "initial_observation_hash",
            "steps",
            "final_state_hash",
            "final_observation_hash",
            "recording_hash",
        },
        "replay",
    )
    if archive["schema"] != REPLAY_SCHEMA:
        raise ReplayError("unsupported replay schema")
    _integer(
        archive["schema_version"], REPLAY_VERSION, REPLAY_VERSION, "schema_version"
    )
    if archive["authority_protocol"] != AUTHORITY_PROTOCOL:
        raise ReplayError("unsupported authority protocol")
    for field in (
        "scenario_hash",
        "initial_state_hash",
        "initial_observation_hash",
        "final_state_hash",
        "final_observation_hash",
        "recording_hash",
    ):
        if not isinstance(archive[field], str) or not _HASH.fullmatch(archive[field]):
            raise ReplayError(f"{field} must be a lowercase SHA-256 digest")
    declared_hash = archive["recording_hash"]
    unsigned = {key: item for key, item in archive.items() if key != "recording_hash"}
    if content_hash(unsigned) != declared_hash:
        raise ReplayError("recording hash mismatch")
    steps = archive["steps"]
    if not isinstance(steps, list) or len(steps) > MAX_REPLAY_STEPS:
        raise ReplayError("replay steps must be a bounded array")
    recorder = ReplayRecorder(
        archive["scenario"], source_revision=archive["source_revision"]
    )
    for key, item in recorder._header.items():
        if archive[key] != item:
            raise ReplayError(f"replay initial {key} mismatch")
    for index, step in enumerate(steps, 1):
        _keys(
            step,
            {
                "index",
                "submission",
                "before_observation_hash",
                "result",
                "result_hash",
                "authoritative_state_hash",
                "observation_hash",
                "previous_hash",
                "step_hash",
            },
            f"step {index}",
        )
        _integer(step["index"], index, index, "step.index")
        submission = _keys(
            step["submission"], {"actions", "source", "communications"}, "submission"
        )
        if not isinstance(submission["actions"], list):
            raise ReplayError("submission.actions must be an array")
        if not isinstance(submission["source"], dict):
            raise ReplayError("submission.source must be an object")
        if not isinstance(submission["communications"], list):
            raise ReplayError("submission.communications must be an array")
        recorder.step(
            submission["actions"],
            source=submission["source"],
            communications=submission["communications"],
        )
        if recorder._steps[-1] != step:
            differing = [
                key for key in step if recorder._steps[-1].get(key) != step[key]
            ]
            raise ReplayError(
                f"authoritative replay diverged at step {index}: {', '.join(differing)}"
            )
    if recorder.export() != archive:
        raise ReplayError("final replay state, observation, or recording hash mismatch")
    return VerifiedReplay(recorder=recorder, recording_hash=declared_hash)


def authority_at(recorder: ReplayRecorder, cursor: int) -> WorldLabAuthority:
    """Reconstruct a verified prefix for human inspection, without a controller."""
    _integer(cursor, 0, recorder.step_count, "replay cursor")
    if cursor == recorder.step_count:
        return recorder.authority.fork()
    authority = WorldLabAuthority(recorder.scenario)
    for frame in recorder._steps[:cursor]:
        authority.step(copy.deepcopy(frame["submission"]["actions"]))
    return authority
