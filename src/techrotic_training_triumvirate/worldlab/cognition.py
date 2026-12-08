"""Bounded commander proposals and observation-derived, non-authoritative memory.

World Lab is a separate experimental protocol. These records do not migrate or
qualify the admitted abstract-world commander. No model is loaded or invoked.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

from techrotic_training_triumvirate.schemas import JsonObject, JsonValue
from techrotic_training_triumvirate.schemas.base import canonical_json, content_hash

from .model import ACTION_PROTOCOL as ACTION_PROTOCOL
from .model import (
    CAPABILITIES,
    HAZARDS,
    KINDS,
    MAX_HEIGHT,
    MAX_TICKS,
    MAX_WIDTH,
    MOVE_COST,
    ROLES,
    TERRAINS,
    Action,
)

DECISION_PROTOCOL = "ttt-worldlab-decision-v1"
OBSERVATION_SCHEMA = "ttt.worldlab.observation"
MEMORY_SCHEMA = "ttt.worldlab.commander-memory"
INPUT_SCHEMA = "ttt.worldlab.commander-input"
MAX_ACTIONS = 8
MAX_COMMUNICATIONS = 4
MAX_DECISION_BYTES = 32_768
MAX_OBSERVATION_BYTES = 524_288
MAX_FAILURES = 32
RESOURCES = frozenset({"timber", "alloy", "rations", "medicine", "lumen"})
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_HEX = re.compile(r"[0-9a-f]{64}\Z")


class CognitionError(ValueError):
    """Untrusted or incompatible commander data was refused without execution."""


def _canonical_json(value: JsonValue) -> str:
    """Canonical bytes for already validated inert JSON, without renormalizing."""
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _pairs(pairs: list[tuple[str, JsonValue]]) -> JsonObject:
    result: JsonObject = {}
    for key, value in pairs:
        if key in result:
            raise CognitionError("duplicate JSON object field")
        result[key] = value
    return result


def _constant(value: str) -> JsonValue:
    raise CognitionError(f"non-finite JSON number: {value}")


def _bounded_json(value: object, *, max_bytes: int) -> JsonValue:
    """Detach untrusted JSON before semantic checks; never coerce data."""
    if isinstance(value, str):
        try:
            size = len(value.encode("utf-8"))
        except UnicodeError as exc:
            raise CognitionError("invalid Unicode input") from exc
        if size > max_bytes:
            raise CognitionError("JSON input exceeds byte limit")
        try:
            value = json.loads(
                value, object_pairs_hook=_pairs, parse_constant=_constant
            )
        except (ValueError, RecursionError) as exc:
            raise CognitionError("malformed or excessively nested JSON") from exc
    nodes = 0

    def visit(item: object, depth: int) -> JsonValue:
        nonlocal nodes
        nodes += 1
        if nodes > 32_768 or depth > 16:
            raise CognitionError("JSON input exceeds structural limits")
        if item is None or type(item) in {bool, str}:
            return cast(JsonValue, item)
        if type(item) is int:
            number = item
            if abs(number) > 2**53 - 1:
                raise CognitionError("JSON integer exceeds exact transport range")
            return number
        if type(item) is list:
            return [visit(child, depth + 1) for child in cast(list[object], item)]
        if type(item) is dict:
            result: JsonObject = {}
            for key, child in cast(dict[object, object], item).items():
                if type(key) is not str:
                    raise CognitionError("JSON keys must be strings")
                result[key] = visit(child, depth + 1)
            return result
        raise CognitionError("only inert, integer-valued JSON data is supported")

    result = visit(value, 0)
    try:
        size = len(_canonical_json(result).encode("utf-8"))
    except (ValueError, RecursionError, UnicodeError) as exc:
        raise CognitionError("invalid JSON text") from exc
    if size > max_bytes:
        raise CognitionError("JSON input exceeds byte limit")
    return result


def _object(value: object, name: str) -> JsonObject:
    if not isinstance(value, dict) or any(type(key) is not str for key in value):
        raise CognitionError(f"{name} must be an object")
    return cast(JsonObject, value)


def _keys(
    value: Mapping[str, object],
    required: set[str],
    *,
    name: str,
    optional: set[str] | None = None,
) -> None:
    missing = required - value.keys()
    unknown = value.keys() - required - (optional or set())
    if missing or unknown:
        raise CognitionError(
            f"{name} fields differ: missing={sorted(missing)}, "
            f"unknown={sorted(unknown)}"
        )


def _int(value: object, name: str, low: int = 0, high: int = MAX_TICKS) -> int:
    if type(value) is not int or not low <= value <= high:
        raise CognitionError(f"{name} must be an integer in [{low}, {high}]")
    return value


def _bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise CognitionError(f"{name} must be a boolean")
    return value


def _text(value: object, name: str, maximum: int = 512) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise CognitionError(f"{name} must be nonempty bounded text")
    if any(ord(char) < 32 and char not in "\n\t" for char in value):
        raise CognitionError(f"{name} contains a control character")
    return value


def _id(value: object, name: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise CognitionError(f"{name} must be a bounded identifier")
    return value


def _array(value: object, name: str, maximum: int) -> list[JsonValue]:
    if not isinstance(value, list) or len(value) > maximum:
        raise CognitionError(f"{name} must be an array of at most {maximum} entries")
    return cast(list[JsonValue], value)


def _ids(value: object, name: str, maximum: int = 8) -> list[str]:
    items = [_id(item, name) for item in _array(value, name, maximum)]
    if len(set(items)) != len(items):
        raise CognitionError(f"{name} must not contain duplicates")
    return items


def _position(
    value: object, name: str, width: int = MAX_WIDTH, height: int = MAX_HEIGHT
) -> tuple[int, int]:
    items = _array(value, name, 2)
    if len(items) != 2:
        raise CognitionError(f"{name} must contain x and y")
    return (_int(items[0], name, 0, width - 1), _int(items[1], name, 0, height - 1))


def _stock(value: object, name: str) -> dict[str, int]:
    raw = _object(value, name)
    if set(raw) - RESOURCES:
        raise CognitionError(f"{name} contains an unknown resource")
    return {key: _int(amount, f"{name}.{key}", 0, 64) for key, amount in raw.items()}


def validate_action(value: object, *, generation: int | None = None) -> JsonObject:
    """Validate syntax only; authority independently decides admission/outcome."""
    raw = _object(_bounded_json(value, max_bytes=MAX_DECISION_BYTES), "action")
    try:
        action = Action.from_dict(raw, width=MAX_WIDTH, height=MAX_HEIGHT)
    except (TypeError, ValueError, KeyError) as exc:
        raise CognitionError(str(exc)) from exc
    if generation is not None and action.generation != generation:
        raise CognitionError("stale action generation")
    return action.to_dict()


def source_identity(kind: str, policy_id: str, policy_version: str = "1") -> JsonObject:
    """Explicit provenance describes a control, never an admitted-model claim."""
    if kind not in {"scripted-control", "manual", "recorded-decision"}:
        raise CognitionError("World Lab does not authorize model execution")
    return {
        "kind": kind,
        "policy_id": _id(policy_id, "policy_id"),
        "policy_version": _id(policy_version, "policy_version"),
    }


def _source(value: object) -> JsonObject:
    raw = _object(value, "source")
    _keys(raw, {"kind", "policy_id", "policy_version"}, name="source")
    return source_identity(
        _text(raw["kind"], "source.kind", 32),
        _id(raw["policy_id"], "source.policy_id"),
        _id(raw["policy_version"], "source.policy_version"),
    )


def _communication(value: object) -> JsonObject:
    raw = _object(value, "communication")
    _keys(
        raw,
        {"channel", "intent", "text", "objective_id", "unit_ids"},
        name="communication",
    )
    if raw["channel"] != "team" or raw["intent"] not in {
        "plan",
        "report",
        "recovery",
        "request",
    }:
        raise CognitionError("unsupported communication channel or intent")
    _text(raw["text"], "communication.text")
    if raw["objective_id"] is not None:
        _id(raw["objective_id"], "communication.objective_id")
    _ids(raw["unit_ids"], "communication.unit_ids")
    return raw


@dataclass(frozen=True, slots=True)
class CommanderDecision:
    """Immutable canonical proposal; property access returns detached JSON."""

    _canonical: str

    def to_dict(self) -> JsonObject:
        return cast(JsonObject, json.loads(self._canonical))

    def to_json(self) -> str:
        return self._canonical

    def content_hash(self) -> str:
        return hashlib.sha256(self._canonical.encode("utf-8")).hexdigest()

    @property
    def actions(self) -> list[JsonObject]:
        return cast(list[JsonObject], self.to_dict()["actions"])

    @property
    def communications(self) -> list[JsonObject]:
        return cast(list[JsonObject], self.to_dict()["communications"])

    @property
    def generation(self) -> int:
        return cast(int, self.to_dict()["generation"])

    @property
    def decision_id(self) -> str:
        return cast(str, self.to_dict()["id"])

    @property
    def source(self) -> JsonObject:
        return cast(JsonObject, self.to_dict()["source"])


def parse_decision(
    value: object,
    *,
    generation: int | None = None,
    expected_source: JsonObject | None = None,
) -> CommanderDecision:
    """Parse exact proposals without repairing stale/invalid tactical values."""
    if isinstance(value, CommanderDecision):
        value = value.to_dict()
    raw = _object(_bounded_json(value, max_bytes=MAX_DECISION_BYTES), "decision")
    _keys(
        raw,
        {"protocol", "id", "generation", "actions", "communications", "source"},
        name="decision",
    )
    if raw["protocol"] != DECISION_PROTOCOL:
        raise CognitionError("unsupported decision protocol")
    _id(raw["id"], "decision.id")
    actual_generation = _int(raw["generation"], "decision.generation")
    if generation is not None and actual_generation != generation:
        raise CognitionError("stale decision generation")
    actions = [
        validate_action(item, generation=actual_generation)
        for item in _array(raw["actions"], "decision.actions", MAX_ACTIONS)
    ]
    if len({str(item["id"]) for item in actions}) != len(actions):
        raise CognitionError("duplicate action identity")
    if len({str(item["unit_id"]) for item in actions}) != len(actions):
        raise CognitionError("only one action per unit per decision is allowed")
    for item in _array(raw["communications"], "communications", MAX_COMMUNICATIONS):
        _communication(item)
    source = _source(raw["source"])
    if expected_source is not None and source != _source(expected_source):
        raise CognitionError("decision source differs from the expected control")
    return CommanderDecision(_canonical_json(raw))


def make_decision(
    actions: Sequence[JsonObject],
    *,
    generation: int,
    decision_id: str,
    source: JsonObject,
    communications: Sequence[JsonObject] = (),
) -> CommanderDecision:
    return parse_decision(
        {
            "protocol": DECISION_PROTOCOL,
            "id": decision_id,
            "generation": generation,
            "actions": list(actions),
            "communications": list(communications),
            "source": source,
        }
    )


def manual_decision(
    actions: Sequence[JsonObject], *, generation: int
) -> CommanderDecision:
    return make_decision(
        actions,
        generation=generation,
        decision_id=f"manual-{generation}",
        source=source_identity("manual", "human-operator"),
    )


@dataclass(frozen=True, slots=True)
class UnitView:
    id: str
    name: str
    role: str
    position: tuple[int, int]
    capabilities: frozenset[str]
    energy: int
    max_energy: int
    capacity: int
    cargo: dict[str, int]
    status: str
    order: JsonObject | None


@dataclass(frozen=True, slots=True)
class CellView:
    position: tuple[int, int]
    terrain: str
    move_cost: int
    passable: bool
    resources: dict[str, int]
    hazard: str
    observed_tick: int
    current: bool


@dataclass(frozen=True, slots=True)
class ObjectiveView:
    id: str
    name: str
    position: tuple[int, int]
    kind: str
    requires: dict[str, int]
    inventory: dict[str, int] | None
    supplied: bool | None
    work_required: int
    work_done: int | None
    required_workers: int
    required_capability: str
    prerequisites: tuple[str, ...]
    status: str
    deadline: int | None
    observed_tick: int | None
    current: bool


@dataclass(frozen=True, slots=True)
class ObservationView:
    """Detached admitted projection, without a World Authority handle."""

    scenario_id: str
    tick: int
    generation: int
    width: int
    height: int
    max_ticks: int
    status: str
    units: tuple[UnitView, ...]
    cells: dict[tuple[int, int], CellView]
    objectives: tuple[ObjectiveView, ...]
    feedback: tuple[JsonObject, ...]
    events: tuple[JsonObject, ...]
    _canonical: str

    def to_dict(self) -> JsonObject:
        return cast(JsonObject, json.loads(self._canonical))

    def content_hash(self) -> str:
        return hashlib.sha256(self._canonical.encode("utf-8")).hexdigest()


def _observed_tick(value: object, tick: int) -> int | None:
    return None if value is None else _int(value, "observed_tick", 0, tick)


def read_observation(value: object) -> ObservationView:
    """Refuse a private snapshot/whole turn rather than rendering it blindly."""
    if isinstance(value, ObservationView):
        value = value.to_dict()
    raw = _object(_bounded_json(value, max_bytes=MAX_OBSERVATION_BYTES), "observation")
    _keys(
        raw,
        {
            "schema",
            "version",
            "scenario_id",
            "title",
            "tick",
            "generation",
            "width",
            "height",
            "max_ticks",
            "status",
            "units",
            "cells",
            "objectives",
            "feedback",
            "events",
        },
        name="observation",
    )
    if (
        raw["schema"] != OBSERVATION_SCHEMA
        or type(raw["version"]) is not int
        or raw["version"] != 1
    ):
        raise CognitionError("unsupported commander observation schema")
    scenario_id = _id(raw["scenario_id"], "scenario_id")
    _text(raw["title"], "title", 160)
    tick = _int(raw["tick"], "tick")
    generation = _int(raw["generation"], "generation")
    width = _int(raw["width"], "width", 4, MAX_WIDTH)
    height = _int(raw["height"], "height", 4, MAX_HEIGHT)
    max_ticks = _int(raw["max_ticks"], "max_ticks", 20, MAX_TICKS)
    status = _id(raw["status"], "status")
    if status not in {"running", "success", "timeout", "failed"}:
        raise CognitionError("unknown world status")
    units: list[UnitView] = []
    for item in _array(raw["units"], "units", 8):
        unit = _object(item, "unit")
        _keys(
            unit,
            {
                "id",
                "name",
                "role",
                "position",
                "capabilities",
                "energy",
                "max_energy",
                "capacity",
                "cargo",
                "status",
                "order",
            },
            name="unit",
        )
        order = None if unit["order"] is None else _object(unit["order"], "order")
        if order is not None:
            _keys(
                order,
                {"id", "op"},
                name="order",
                optional={"target", "target_id", "resource", "amount"},
            )
            _id(order["id"], "order.id")
            if order["op"] not in {"move", "work"}:
                raise CognitionError("unsupported persistent order")
            validate_action(
                {
                    **order,
                    "protocol": ACTION_PROTOCOL,
                    "generation": generation,
                    "unit_id": unit["id"],
                }
            )
            if "target" in order:
                _position(order["target"], "order.target", width, height)
            if "target_id" in order:
                _id(order["target_id"], "order.target_id")
            if "resource" in order and order["resource"] not in RESOURCES:
                raise CognitionError("unknown order resource")
            if "amount" in order:
                _int(order["amount"], "order.amount", 1, 8)
        max_energy = _int(unit["max_energy"], "unit.max_energy", 4, 40)
        capacity = _int(unit["capacity"], "unit.capacity", 1, 24)
        cargo = _stock(unit["cargo"], "unit.cargo")
        if sum(cargo.values()) > capacity:
            raise CognitionError("observed unit cargo exceeds capacity")
        role = _id(unit["role"], "unit.role")
        if role not in ROLES:
            raise CognitionError("unknown unit role")
        capabilities = frozenset(_ids(unit["capabilities"], "unit.capabilities", 16))
        if capabilities != frozenset(CAPABILITIES[role]):
            raise CognitionError("unit capabilities differ from the declared role")
        expected_status = (
            "idle"
            if order is None
            else "moving"
            if order["op"] == "move"
            else "working"
        )
        if unit["status"] != expected_status:
            raise CognitionError("unit status differs from its persistent order")
        units.append(
            UnitView(
                _id(unit["id"], "unit.id"),
                _text(unit["name"], "unit.name", 64),
                role,
                _position(unit["position"], "unit.position", width, height),
                capabilities,
                _int(unit["energy"], "unit.energy", 0, max_energy),
                max_energy,
                capacity,
                cargo,
                _id(unit["status"], "unit.status"),
                order,
            )
        )
    if not units or len({unit.id for unit in units}) != len(units):
        raise CognitionError("observation must have unique owned units")
    cells: dict[tuple[int, int], CellView] = {}
    for item in _array(raw["cells"], "cells", width * height):
        cell = _object(item, "cell")
        _keys(
            cell,
            {
                "x",
                "y",
                "terrain",
                "move_cost",
                "passable",
                "resources",
                "hazard",
                "observed_tick",
                "current",
            },
            name="cell",
        )
        position = (
            _int(cell["x"], "cell.x", 0, width - 1),
            _int(cell["y"], "cell.y", 0, height - 1),
        )
        observed = _int(cell["observed_tick"], "cell.observed_tick", 0, tick)
        current = _bool(cell["current"], "cell.current")
        if current and observed != tick:
            raise CognitionError("current cell has an inconsistent timestamp")
        if position in cells:
            raise CognitionError("duplicate observed cell")
        terrain = _id(cell["terrain"], "terrain")
        hazard = _id(cell["hazard"], "hazard")
        if terrain not in TERRAINS or hazard not in HAZARDS:
            raise CognitionError("unknown terrain or hazard")
        if cell["move_cost"] != MOVE_COST[terrain]:
            raise CognitionError("terrain travel cost is inconsistent")
        if cell["passable"] != (terrain != "water" and hazard != "flood"):
            raise CognitionError("terrain passability is inconsistent")
        cells[position] = CellView(
            position,
            terrain,
            _int(cell["move_cost"], "move_cost", 1, 8),
            _bool(cell["passable"], "passable"),
            _stock(cell["resources"], "resources"),
            hazard,
            observed,
            current,
        )
    objectives: list[ObjectiveView] = []
    for item in _array(raw["objectives"], "objectives", 12):
        obj = _object(item, "objective")
        _keys(
            obj,
            {
                "id",
                "name",
                "position",
                "kind",
                "requires",
                "inventory",
                "supplied",
                "work_required",
                "work_done",
                "required_workers",
                "required_capability",
                "prerequisites",
                "status",
                "deadline",
                "observed_tick",
                "current",
            },
            name="objective",
        )
        observed_objective = _observed_tick(obj["observed_tick"], tick)
        current = _bool(obj["current"], "objective.current")
        if current and observed_objective != tick:
            raise CognitionError("current objective has an inconsistent timestamp")
        inventory = (
            None if obj["inventory"] is None else _stock(obj["inventory"], "inventory")
        )
        supplied = (
            None if obj["supplied"] is None else _bool(obj["supplied"], "supplied")
        )
        work_required = _int(obj["work_required"], "work_required", 0, 64)
        work_done = (
            None
            if obj["work_done"] is None
            else _int(obj["work_done"], "work_done", 0, work_required)
        )
        if observed_objective is None and (
            inventory is not None or supplied is not None or work_done is not None
        ):
            raise CognitionError("unobserved objective has private progress values")
        if observed_objective is not None and (
            inventory is None or supplied is None or work_done is None
        ):
            raise CognitionError("observed objective is missing progress values")
        if obj["kind"] not in KINDS:
            raise CognitionError("unknown objective kind")
        if obj["status"] not in {"pending", "active", "complete", "failed"}:
            raise CognitionError("unknown objective status")
        if obj["required_capability"] not in {
            cap for capabilities in CAPABILITIES.values() for cap in capabilities
        }:
            raise CognitionError("unknown required capability")
        objectives.append(
            ObjectiveView(
                _id(obj["id"], "objective.id"),
                _text(obj["name"], "objective.name", 160),
                _position(obj["position"], "objective.position", width, height),
                _id(obj["kind"], "kind"),
                _stock(obj["requires"], "requires"),
                inventory,
                supplied,
                work_required,
                work_done,
                _int(obj["required_workers"], "required_workers", 1, 8),
                _id(obj["required_capability"], "required_capability"),
                tuple(_ids(obj["prerequisites"], "prerequisites", 12)),
                _id(obj["status"], "objective.status"),
                None
                if obj["deadline"] is None
                else _int(obj["deadline"], "deadline", 1, MAX_TICKS),
                observed_objective,
                current,
            )
        )
    if not objectives or len({obj.id for obj in objectives}) != len(objectives):
        raise CognitionError("observation must have unique declared objectives")
    feedback: list[JsonObject] = []
    for item in _array(raw["feedback"], "feedback", 32):
        receipt = _object(item, "feedback receipt")
        _keys(
            receipt,
            {
                "id",
                "unit_id",
                "op",
                "accepted",
                "code",
                "message",
                "tick",
                "generation",
            },
            name="feedback receipt",
        )
        _id(receipt["id"], "receipt.id")
        _id(receipt["unit_id"], "receipt.unit_id")
        _text(receipt["op"], "receipt.op", 32)
        _bool(receipt["accepted"], "receipt.accepted")
        _id(receipt["code"], "receipt.code")
        _text(receipt["message"], "receipt.message")
        _int(receipt["tick"], "receipt.tick", 0, tick)
        _int(receipt["generation"], "receipt.generation", 0, generation)
        feedback.append(receipt)
    events: list[JsonObject] = []
    for item in _array(raw["events"], "events", 1024):
        event = _object(item, "event")
        _keys(
            event,
            {
                "id",
                "tick",
                "kind",
                "unit_id",
                "action_id",
                "position",
                "code",
                "message",
                "data",
                "visibility",
            },
            name="event",
        )
        if event["visibility"] != "commander":
            raise CognitionError("observer-only event cannot enter cognition")
        _id(event["id"], "event.id")
        _int(event["tick"], "event.tick", 0, tick)
        _id(event["kind"], "event.kind")
        _id(event["code"], "event.code")
        _text(event["message"], "event.message")
        for key in ("unit_id", "action_id"):
            if event[key] is not None:
                _id(event[key], f"event.{key}")
        if event["position"] is not None:
            _position(event["position"], "event.position", width, height)
        data = _object(event["data"], "event.data")
        _keys(
            data,
            set(),
            name="event.data",
            optional={
                "objective_id",
                "resource",
                "amount",
                "target",
                "status",
                "from",
                "to",
                "terrain",
                "hazard",
                "workers",
                "work_done",
                "required_workers",
                "requires",
                "inventory",
                "target_id",
                "op",
                "previous_action_id",
                "change",
                "value",
                "energy_lost",
                "energy_gained",
                "kind",
            },
        )
        for key, item_value in data.items():
            if key in {"target", "from", "to"}:
                _position(item_value, f"event.data.{key}", width, height)
            elif key == "workers":
                _ids(item_value, "event.data.workers")
            elif key in {"requires", "inventory"}:
                _stock(item_value, f"event.data.{key}")
            elif key in {
                "amount",
                "work_done",
                "required_workers",
                "energy_lost",
                "energy_gained",
            }:
                _int(item_value, f"event.data.{key}", 0, 64)
            elif item_value is None and key in {"target_id", "previous_action_id"}:
                pass
            else:
                _text(item_value, f"event.data.{key}", 160)
        events.append(event)
    return ObservationView(
        scenario_id,
        tick,
        generation,
        width,
        height,
        max_ticks,
        status,
        tuple(units),
        cells,
        tuple(objectives),
        tuple(feedback),
        tuple(events),
        _canonical_json(raw),
    )


class CommanderMemory:
    """Bounded beliefs and plans with actual observation/proposal provenance.

    A memory file is a diagnostic, not an authenticated world snapshot. Restore
    memory by replaying observations and decisions, never by trusting imported
    claims. Stale resource knowledge remains explicitly last-observed.
    """

    def __init__(self) -> None:
        self.scenario_id: str | None = None
        self.generation = -1
        self.tick = -1
        self.observation_hash: str | None = None
        self.chain_hash = "0" * 64
        self.observations_seen = 0
        self.knowledge: dict[str, JsonObject] = {}
        self.goals: dict[str, JsonObject] = {}
        self.plans: dict[str, JsonObject] = {}
        self.failures: list[JsonObject] = []
        self._seen_evidence: set[str] = set()
        self._proposals: dict[str, JsonObject] = {}
        self._proposal_goals: dict[str, str | None] = {}
        self._last_decision_hash: str | None = None

    def observe(self, observation: object) -> ObservationView:
        view = read_observation(observation)
        digest = view.content_hash()
        if self.scenario_id is not None and self.scenario_id != view.scenario_id:
            raise CognitionError("memory belongs to another scenario; reset explicitly")
        if view.generation < self.generation or view.tick < self.tick:
            raise CognitionError("memory refuses time reversal; replay into new memory")
        if view.generation == self.generation:
            if digest != self.observation_hash:
                raise CognitionError("conflicting observation for the same generation")
            return view
        if self.observations_seen >= MAX_TICKS + 1:
            raise CognitionError("memory observation limit reached")
        self.scenario_id = view.scenario_id
        self.generation = view.generation
        self.tick = view.tick
        self.observation_hash = digest
        self.observations_seen += 1
        self.chain_hash = content_hash(
            {
                "previous": self.chain_hash,
                "observation": digest,
                "generation": view.generation,
            }
        )
        self._last_decision_hash = None
        for cell in view.cells.values():
            key = f"cell-{cell.position[0]}-{cell.position[1]}"
            previous = self.knowledge.get(key)
            if (
                previous is not None
                and cast(int, previous["observed_tick"]) >= cell.observed_tick
            ):
                continue
            self.knowledge[key] = {
                "kind": "terrain",
                "position": list(cell.position),
                "observed_tick": cell.observed_tick,
                "source_observation_hash": digest,
                "terrain": cell.terrain,
                "hazard": cell.hazard,
                "passable": cell.passable,
                "resources": dict(cell.resources),
            }
        for obj in view.objectives:
            self.goals[obj.id] = {
                "id": obj.id,
                "name": obj.name,
                "position": list(obj.position),
                "status": obj.status,
                "requires": dict(obj.requires),
                "inventory": None if obj.inventory is None else dict(obj.inventory),
                "supplied": obj.supplied,
                "work_done": obj.work_done,
                "work_required": obj.work_required,
                "required_workers": obj.required_workers,
                "prerequisites": list(obj.prerequisites),
                "deadline": obj.deadline,
                "observed_tick": obj.observed_tick,
                "source_observation_hash": digest,
            }
        for receipt in view.feedback:
            if not receipt["accepted"]:
                self._failure("receipt-" + str(receipt["id"]), receipt, digest)
        for event in view.events:
            kind = str(event["kind"])
            if "fail" in kind or event["code"] in {
                "BLOCKED",
                "ENERGY_DEPLETED",
                "RESOURCE_DEPLETED",
                "TARGET_CHANGED",
                "INSUFFICIENT_WORKERS",
                "CAPABILITY_MISMATCH",
            }:
                self._failure(str(event["id"]), event, digest)
            if kind in {"objective-completed", "objective-complete"}:
                data = cast(JsonObject, event["data"])
                target_id = data.get("target_id", data.get("objective_id"))
                for failure in self.failures:
                    if (
                        target_id is not None
                        and failure.get("objective_id") == target_id
                    ):
                        failure["recovery"] = "objective-completed"
                        failure["recovery_event_id"] = event["id"]
        for unit_id, plan in tuple(self.plans.items()):
            goal = self.goals.get(str(plan.get("objective_id")))
            if goal is not None and goal["status"] in {"complete", "failed"}:
                del self.plans[unit_id]
        if len(self.knowledge) + len(self.goals) > MAX_WIDTH * MAX_HEIGHT + 12:
            raise CognitionError("commander knowledge exceeds bounded map contract")
        if len(self._seen_evidence) > 2048:
            self._seen_evidence = {str(item["evidence_id"]) for item in self.failures}
        if len(self._proposals) > 128:
            retained_ids = {str(item.get("action_id")) for item in self.failures}
            for unit in view.units:
                if unit.order is not None:
                    retained_ids.add(str(unit.order["id"]))
            self._proposals = {
                key: item
                for key, item in self._proposals.items()
                if key in retained_ids
            }
            self._proposal_goals = {
                key: goal
                for key, goal in self._proposal_goals.items()
                if key in retained_ids
            }
        return view

    def _failure(self, evidence_id: str, evidence: JsonObject, digest: str) -> None:
        if evidence_id in self._seen_evidence:
            return
        self._seen_evidence.add(evidence_id)
        action_id = evidence.get("action_id", evidence.get("id"))
        action = self._proposals.get(str(action_id), {})
        self.failures.append(
            {
                "evidence_id": evidence_id,
                "source_observation_hash": digest,
                "tick": evidence["tick"],
                "code": evidence["code"],
                "unit_id": evidence.get("unit_id"),
                "action_id": action_id,
                "op": action.get("op", evidence.get("op")),
                "position": evidence.get("position", action.get("target")),
                "objective_id": action.get("target_id")
                or self._proposal_goals.get(str(action_id)),
                "objective_association": (
                    "action-target"
                    if action.get("target_id") is not None
                    else "commander-intention"
                ),
                "recovery": "pending",
                "recovery_event_id": None,
            }
        )
        del self.failures[:-MAX_FAILURES]

    def record_decision(self, decision: CommanderDecision) -> None:
        parsed = parse_decision(decision, generation=self.generation)
        digest = parsed.content_hash()
        if self._last_decision_hash is not None and self._last_decision_hash != digest:
            raise CognitionError(
                "another decision is already bound to this observation"
            )
        self._last_decision_hash = digest
        for action in parsed.actions:
            self._proposals[str(action["id"])] = action
            plan = self.plans.get(str(action["unit_id"]), {})
            objective = plan.get("objective_id")
            self._proposal_goals[str(action["id"])] = (
                objective if isinstance(objective, str) else None
            )

    def set_plan(
        self,
        unit_id: str,
        *,
        objective_id: str | None,
        phase: str,
        resource: str | None = None,
        target: tuple[int, int] | None = None,
    ) -> None:
        """Store an intention, explicitly distinct from an executed result."""
        if resource is not None and resource not in RESOURCES:
            raise CognitionError("unknown plan resource")
        if len(self.plans) >= 8 and unit_id not in self.plans:
            raise CognitionError("too many unit intentions")
        self.plans[_id(unit_id, "unit_id")] = {
            "objective_id": (
                None if objective_id is None else _id(objective_id, "objective_id")
            ),
            "phase": _id(phase, "phase"),
            "resource": resource,
            "target": None if target is None else list(target),
            "proposed_generation": self.generation,
            "status": "intention-only",
            "source_observation_hash": self.observation_hash,
        }

    def to_dict(self) -> JsonObject:
        knowledge: list[JsonValue] = []
        for key, item in sorted(self.knowledge.items()):
            copy = dict(item)
            age = self.tick - cast(int, item["observed_tick"])
            copy.update(
                {
                    "id": key,
                    "age_ticks": age,
                    "certainty": "observed-now" if age == 0 else "last-observed",
                }
            )
            knowledge.append(copy)
        goals: list[JsonValue] = []
        for _, item in sorted(self.goals.items()):
            copy = dict(item)
            observed = item["observed_tick"]
            objective_age = (
                None if observed is None else self.tick - cast(int, observed)
            )
            copy.update(
                {
                    "age_ticks": objective_age,
                    "certainty": (
                        "mission-declaration"
                        if objective_age is None
                        else "observed-now"
                        if objective_age == 0
                        else "last-observed"
                    ),
                }
            )
            goals.append(copy)
        raw: JsonObject = {
            "schema": MEMORY_SCHEMA,
            "version": 1,
            "scenario_id": self.scenario_id,
            "generation": self.generation,
            "tick": self.tick,
            "observation_hash": self.observation_hash,
            "observation_chain_hash": self.chain_hash,
            "observations_seen": self.observations_seen,
            "knowledge": knowledge,
            "objectives": goals,
            "intentions": {key: dict(item) for key, item in sorted(self.plans.items())},
            "failures": list(self.failures),
            "authority": False,
            "source": "admitted-observations-and-proposals-only",
        }
        return cast(JsonObject, json.loads(canonical_json(raw)))

    def content_hash(self) -> str:
        return content_hash(self.to_dict())


def commander_input(
    observation: object, memory: CommanderMemory | None = None
) -> JsonObject:
    """Future adapter seam without a model/network execution path.

    Plans and communications are inert proposals. This seam does not authorize
    the admitted legacy commander to execute a different protocol.
    """
    view = read_observation(observation)
    admitted_memory = memory or CommanderMemory()
    admitted_memory.observe(view)
    return {
        "schema": INPUT_SCHEMA,
        "version": 1,
        "observation": view.to_dict(),
        "memory": admitted_memory.to_dict(),
        "observation_hash": view.content_hash(),
        "decision_protocol": DECISION_PROTOCOL,
        "notice": (
            "Experimental World Lab input; no model execution or admission authorized."
        ),
    }


class RecordedCommander:
    """Exact offline decisions bound to their original observation hashes.

    Missing/mismatched records fail closed, without generation repair/fallback.
    Imported source labels describe claimed provenance, not authentication.
    """

    def __init__(self, records: Sequence[JsonObject]) -> None:
        if len(records) > MAX_TICKS:
            raise CognitionError("recorded commander exceeds episode limit")
        self._records: dict[int, tuple[str, CommanderDecision]] = {}
        self.memory = CommanderMemory()
        for value in records:
            record = _object(
                _bounded_json(value, max_bytes=MAX_DECISION_BYTES + 512), "record"
            )
            _keys(record, {"observation_hash", "decision"}, name="recorded decision")
            digest = record["observation_hash"]
            if not isinstance(digest, str) or not _HEX.fullmatch(digest):
                raise CognitionError("invalid recorded observation hash")
            decision = parse_decision(record["decision"])
            if decision.generation in self._records:
                raise CognitionError("duplicate recorded generation")
            self._records[decision.generation] = (digest, decision)

    @property
    def identity(self) -> JsonObject:
        return source_identity("recorded-decision", "observation-bound-replay")

    def decide(self, observation: object) -> CommanderDecision:
        view = read_observation(observation)
        record = self._records.get(view.generation)
        if record is None:
            raise CognitionError(
                "recorded commander has no decision for this generation"
            )
        digest, decision = record
        if digest != view.content_hash():
            raise CognitionError("recorded decision belongs to another observation")
        self.memory.observe(view)
        self.memory.record_decision(decision)
        return decision
