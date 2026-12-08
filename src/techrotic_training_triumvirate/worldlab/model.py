"""Strict, bounded contracts for the separate experimental world laboratory."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import cast

from techrotic_training_triumvirate.schemas import (
    JsonObject,
    JsonValue,
    canonical_json,
)

SCENARIO_VERSION = "worldlab-scenarios-v1"
ACTION_PROTOCOL = "ttt-worldlab-action-v1"
MAX_ACTIONS = 8
MAX_TICKS = 512
MAX_WIDTH = 24
MAX_HEIGHT = 20
MAX_SCENARIO_BYTES = 256 * 1024
RESOURCES = ("timber", "alloy", "rations", "medicine", "lumen")
TERRAINS = ("plains", "forest", "marsh", "ridge", "water", "ruins", "bridge")
HAZARDS = ("clear", "flood", "fire", "storm")
ROLES = ("scout", "engineer", "hauler", "medic")
KINDS = ("bridge", "relay", "rescue", "delivery", "survey", "firebreak", "beacon")
CAPABILITIES: dict[str, tuple[str, ...]] = {
    "scout": ("move", "gather", "carry", "work", "scout", "survey"),
    "engineer": ("move", "gather", "carry", "work", "engineer"),
    "hauler": ("move", "gather", "carry", "work"),
    "medic": ("move", "gather", "carry", "work", "medic"),
}
MOVE_COST = {
    "plains": 1,
    "forest": 2,
    "marsh": 3,
    "ridge": 2,
    "water": 1,
    "ruins": 2,
    "bridge": 1,
}
type Position = tuple[int, int]
type Stock = tuple[tuple[str, int], ...]


class WorldLabError(ValueError):
    """An untrusted laboratory document violates its explicit contract."""


def json_hash(value: JsonValue) -> str:
    """Hash validated inert JSON using the canonical TTT byte encoding.

    World laboratory records contain ordinary JSON only. Skipping generic
    SchemaRecord/Mapping normalization avoids a recursive second walk of every
    map cell on each tick. This is not an untrusted-object validator; strict
    scenario/action parsing must happen first.
    """
    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def object_value(value: object, name: str) -> JsonObject:
    if not isinstance(value, dict) or len(value) > 32:
        raise WorldLabError(f"{name} must be an object with at most 32 fields")
    if any(not isinstance(key, str) or len(key) > 64 for key in value):
        raise WorldLabError(
            f"{name} requires string field names of at most 64 characters"
        )
    return cast(JsonObject, value)


def fields(value: JsonObject, names: set[str], name: str) -> None:
    if len(value) != len(names) or set(value) != names:
        # Do not reflect arbitrary attacker-supplied field names into an error.
        raise WorldLabError(f"{name} has missing or unknown fields")


def integer(value: object, name: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise WorldLabError(f"{name} must be an integer in [{low}, {high}]")
    return value


def text_value(value: object, name: str, limit: int = 160) -> str:
    if not isinstance(value, str) or not 1 <= len(value) <= limit:
        raise WorldLabError(f"{name} must contain 1..{limit} characters")
    if any(ord(ch) < 32 for ch in value):
        raise WorldLabError(f"{name} must not contain control characters")
    return value


def identifier(value: object, name: str) -> str:
    result = text_value(value, name, 64)
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", result):
        raise WorldLabError(f"{name} is not a bounded identifier")
    return result


def choice(value: object, name: str, options: tuple[str, ...]) -> str:
    result = text_value(value, name)
    if result not in options:
        raise WorldLabError(f"unsupported {name}: {result}")
    return result


def array(value: object, name: str, limit: int, minimum: int = 0) -> list[JsonValue]:
    if not isinstance(value, list) or not minimum <= len(value) <= limit:
        raise WorldLabError(f"{name} must contain {minimum}..{limit} entries")
    return cast(list[JsonValue], value)


def position(value: object, name: str, width: int, height: int) -> Position:
    raw = array(value, name, 2, 2)
    return (
        integer(raw[0], f"{name}.x", 0, width - 1),
        integer(raw[1], f"{name}.y", 0, height - 1),
    )


def stock(value: object, name: str) -> Stock:
    raw = object_value(value, name)
    if set(raw) - set(RESOURCES):
        raise WorldLabError(f"{name} contains an unsupported resource")
    checked = {
        key: integer(amount, f"{name}.{key}", 0, 64) for key, amount in raw.items()
    }
    return tuple(sorted((key, amount) for key, amount in checked.items() if amount))


def stock_json(value: Stock | dict[str, int]) -> JsonObject:
    return {key: amount for key, amount in sorted(dict(value).items())}


def pos_json(value: Position) -> list[JsonValue]:
    return [value[0], value[1]]


@dataclass(frozen=True, slots=True)
class CellSpec:
    position: Position
    terrain: str
    resources: Stock = ()
    hazard: str = "clear"

    def to_dict(self) -> JsonObject:
        return {
            "position": pos_json(self.position),
            "terrain": self.terrain,
            "resources": stock_json(self.resources),
            "hazard": self.hazard,
        }


@dataclass(frozen=True, slots=True)
class UnitSpec:
    id: str
    name: str
    role: str
    position: Position
    max_energy: int
    capacity: int
    energy: int
    cargo: Stock = ()

    def to_dict(self) -> JsonObject:
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role,
            "position": pos_json(self.position),
            "max_energy": self.max_energy,
            "capacity": self.capacity,
            "energy": self.energy,
            "cargo": stock_json(self.cargo),
        }


@dataclass(frozen=True, slots=True)
class ObjectiveSpec:
    id: str
    name: str
    position: Position
    kind: str
    requires: Stock
    work_required: int
    required_workers: int = 1
    required_capability: str = "work"
    prerequisites: tuple[str, ...] = ()
    deadline: int | None = None

    def to_dict(self) -> JsonObject:
        return {
            "id": self.id,
            "name": self.name,
            "position": pos_json(self.position),
            "kind": self.kind,
            "requires": stock_json(self.requires),
            "work_required": self.work_required,
            "required_workers": self.required_workers,
            "required_capability": self.required_capability,
            "prerequisites": list(self.prerequisites),
            "deadline": self.deadline,
        }


@dataclass(frozen=True, slots=True)
class EnvironmentEvent:
    id: str
    tick: int
    kind: str
    positions: tuple[Position, ...]
    value: str
    announcement: str | None = None

    def to_dict(self) -> JsonObject:
        return {
            "id": self.id,
            "tick": self.tick,
            "kind": self.kind,
            "positions": [pos_json(p) for p in self.positions],
            "value": self.value,
            "announcement": self.announcement,
        }


@dataclass(frozen=True, slots=True)
class Scenario:
    """Small explicit observer-owned scenario, never a commander observation."""

    id: str
    title: str
    description: str
    seed: int
    width: int
    height: int
    max_ticks: int
    cells: tuple[CellSpec, ...]
    units: tuple[UnitSpec, ...]
    objectives: tuple[ObjectiveSpec, ...]
    events: tuple[EnvironmentEvent, ...] = ()
    generator_version: str = SCENARIO_VERSION

    def to_dict(self) -> JsonObject:
        return {
            "schema": "ttt.worldlab.scenario",
            "version": 1,
            "generator_version": self.generator_version,
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "seed": self.seed,
            "width": self.width,
            "height": self.height,
            "max_ticks": self.max_ticks,
            "cells": [cell.to_dict() for cell in self.cells],
            "units": [unit.to_dict() for unit in self.units],
            "objectives": [objective.to_dict() for objective in self.objectives],
            "events": [event.to_dict() for event in self.events],
        }

    def content_hash(self) -> str:
        return json_hash(self.to_dict())

    @classmethod
    def from_dict(cls, value: object) -> Scenario:
        raw = object_value(value, "scenario")
        fields(
            raw,
            {
                "schema",
                "version",
                "generator_version",
                "id",
                "title",
                "description",
                "seed",
                "width",
                "height",
                "max_ticks",
                "cells",
                "units",
                "objectives",
                "events",
            },
            "scenario",
        )
        if (
            raw["schema"] != "ttt.worldlab.scenario"
            or type(raw["version"]) is not int
            or raw["version"] != 1
        ):
            raise WorldLabError("unsupported world laboratory scenario version")
        if raw["generator_version"] != SCENARIO_VERSION:
            raise WorldLabError("unsupported scenario generator version")
        width = integer(raw["width"], "width", 4, MAX_WIDTH)
        height = integer(raw["height"], "height", 4, MAX_HEIGHT)
        max_ticks = integer(raw["max_ticks"], "max_ticks", 20, MAX_TICKS)
        cells: list[CellSpec] = []
        for item in array(raw["cells"], "cells", width * height, width * height):
            cell = object_value(item, "cell")
            fields(cell, {"position", "terrain", "resources", "hazard"}, "cell")
            cells.append(
                CellSpec(
                    position(cell["position"], "cell.position", width, height),
                    choice(cell["terrain"], "terrain", TERRAINS),
                    stock(cell["resources"], "resources"),
                    choice(cell["hazard"], "hazard", HAZARDS),
                )
            )
        if len({cell.position for cell in cells}) != width * height:
            raise WorldLabError("cell coordinates must cover the map exactly once")
        units: list[UnitSpec] = []
        for item in array(raw["units"], "units", 8, 1):
            unit = object_value(item, "unit")
            fields(
                unit,
                {
                    "id",
                    "name",
                    "role",
                    "position",
                    "max_energy",
                    "capacity",
                    "energy",
                    "cargo",
                },
                "unit",
            )
            max_energy = integer(unit["max_energy"], "unit.max_energy", 4, 40)
            cargo = stock(unit["cargo"], "unit.cargo")
            capacity = integer(unit["capacity"], "unit.capacity", 1, 24)
            if sum(dict(cargo).values()) > capacity:
                raise WorldLabError("initial unit cargo exceeds capacity")
            units.append(
                UnitSpec(
                    identifier(unit["id"], "unit.id"),
                    text_value(unit["name"], "unit.name", 64),
                    choice(unit["role"], "unit.role", ROLES),
                    position(unit["position"], "unit.position", width, height),
                    max_energy,
                    capacity,
                    integer(unit["energy"], "unit.energy", 0, max_energy),
                    cargo,
                )
            )
        if len({unit.id for unit in units}) != len(units):
            raise WorldLabError("unit IDs must be unique")
        objectives: list[ObjectiveSpec] = []
        all_capabilities = tuple(
            sorted({cap for caps in CAPABILITIES.values() for cap in caps})
        )
        for item in array(raw["objectives"], "objectives", 12, 1):
            obj = object_value(item, "objective")
            fields(
                obj,
                {
                    "id",
                    "name",
                    "position",
                    "kind",
                    "requires",
                    "work_required",
                    "required_workers",
                    "required_capability",
                    "prerequisites",
                    "deadline",
                },
                "objective",
            )
            prerequisites = tuple(
                identifier(p, "prerequisite")
                for p in array(obj["prerequisites"], "prerequisites", 11)
            )
            if len(set(prerequisites)) != len(prerequisites):
                raise WorldLabError("duplicate objective prerequisites")
            objectives.append(
                ObjectiveSpec(
                    identifier(obj["id"], "objective.id"),
                    text_value(obj["name"], "name", 80),
                    position(obj["position"], "objective.position", width, height),
                    choice(obj["kind"], "objective.kind", KINDS),
                    stock(obj["requires"], "objective.requires"),
                    integer(obj["work_required"], "work_required", 0, 64),
                    integer(obj["required_workers"], "required_workers", 1, len(units)),
                    choice(
                        obj["required_capability"],
                        "required_capability",
                        all_capabilities,
                    ),
                    prerequisites,
                    None
                    if obj["deadline"] is None
                    else integer(obj["deadline"], "deadline", 1, max_ticks),
                )
            )
        ids = {obj.id for obj in objectives}
        if len(ids) != len(objectives) or ids & {unit.id for unit in units}:
            raise WorldLabError("objective IDs must be unique and distinct from units")
        for objective in objectives:
            if (
                set(objective.prerequisites) - ids
                or objective.id in objective.prerequisites
            ):
                raise WorldLabError("unknown or self-referencing prerequisite")
        reached: set[str] = set()
        while len(reached) < len(objectives):
            ready = {obj.id for obj in objectives if set(obj.prerequisites) <= reached}
            if ready <= reached:
                raise WorldLabError("objective dependency graph must be acyclic")
            reached |= ready
        events: list[EnvironmentEvent] = []
        for item in array(raw["events"], "events", 32):
            event = object_value(item, "environment event")
            fields(
                event,
                {"id", "tick", "kind", "positions", "value", "announcement"},
                "environment event",
            )
            kind = choice(event["kind"], "event.kind", ("hazard", "terrain"))
            positions = tuple(
                position(p, "event.position", width, height)
                for p in array(event["positions"], "event.positions", 64, 1)
            )
            if len(set(positions)) != len(positions):
                raise WorldLabError("event positions must be unique")
            events.append(
                EnvironmentEvent(
                    identifier(event["id"], "event.id"),
                    integer(event["tick"], "event.tick", 1, max_ticks),
                    kind,
                    positions,
                    choice(
                        event["value"],
                        "event.value",
                        HAZARDS if kind == "hazard" else TERRAINS,
                    ),
                    None
                    if event["announcement"] is None
                    else text_value(event["announcement"], "event.announcement", 200),
                )
            )
        if len({event.id for event in events}) != len(events):
            raise WorldLabError("environment event IDs must be unique")
        result = cls(
            identifier(raw["id"], "scenario.id"),
            text_value(raw["title"], "title", 100),
            text_value(raw["description"], "description", 1200),
            integer(raw["seed"], "seed", 0, 2**31 - 1),
            width,
            height,
            max_ticks,
            tuple(sorted(cells, key=lambda c: (c.position[1], c.position[0]))),
            tuple(sorted(units, key=lambda u: u.id)),
            tuple(sorted(objectives, key=lambda o: o.id)),
            tuple(sorted(events, key=lambda e: (e.tick, e.id))),
        )
        if len(canonical_json(result.to_dict()).encode("utf-8")) > MAX_SCENARIO_BYTES:
            raise WorldLabError("scenario exceeds the bounded document size")
        return result


@dataclass(frozen=True, slots=True)
class Action:
    id: str
    generation: int
    unit_id: str
    op: str
    target: Position | None = None
    target_id: str | None = None
    resource: str | None = None
    amount: int | None = None

    @classmethod
    def from_dict(cls, value: object, width: int, height: int) -> Action:
        raw = object_value(value, "action")
        common = {"protocol", "id", "generation", "unit_id", "op"}
        op = choice(
            raw.get("op"),
            "op",
            (
                "move",
                "gather",
                "deposit",
                "transfer",
                "work",
                "scout",
                "rest",
                "wait",
                "cancel",
            ),
        )
        extra: dict[str, set[str]] = {
            "move": {"target"},
            "gather": {"resource", "amount"},
            "deposit": {"target_id", "resource", "amount"},
            "transfer": {"target_id", "resource", "amount"},
            "work": {"target_id"},
        }
        fields(raw, common | extra.get(op, set()), "action")
        if raw["protocol"] != ACTION_PROTOCOL:
            raise WorldLabError("unsupported world laboratory action protocol")
        return cls(
            identifier(raw["id"], "action.id"),
            integer(raw["generation"], "generation", 0, MAX_TICKS),
            identifier(raw["unit_id"], "unit_id"),
            op,
            position(raw["target"], "target", width, height) if op == "move" else None,
            identifier(raw["target_id"], "target_id") if "target_id" in raw else None,
            choice(raw["resource"], "resource", RESOURCES)
            if "resource" in raw
            else None,
            integer(raw["amount"], "amount", 1, 8) if "amount" in raw else None,
        )

    def to_dict(self) -> JsonObject:
        result: JsonObject = {
            "protocol": ACTION_PROTOCOL,
            "id": self.id,
            "generation": self.generation,
            "unit_id": self.unit_id,
            "op": self.op,
        }
        if self.target is not None:
            result["target"] = pos_json(self.target)
        if self.target_id is not None:
            result["target_id"] = self.target_id
        if self.resource is not None:
            result["resource"] = self.resource
        if self.amount is not None:
            result["amount"] = self.amount
        return result
