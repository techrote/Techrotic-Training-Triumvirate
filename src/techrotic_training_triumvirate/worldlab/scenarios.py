"""Four authored scenario families with explicit, seeded environmental variation.

These scenarios are new model-free development material. They are unrelated to
the protected historical evaluation catalogue and do not admit a trained model.
"""

from __future__ import annotations

import random
from dataclasses import replace

from techrotic_training_triumvirate.schemas import JsonObject

from .model import (
    CellSpec,
    EnvironmentEvent,
    ObjectiveSpec,
    Position,
    Scenario,
    UnitSpec,
    WorldLabError,
    integer,
)

DEFAULT_SCENARIO = "floodplain-relief"
_CATALOG: tuple[tuple[str, str, str], ...] = (
    (
        "floodplain-relief",
        "The Lantern Floodplain",
        "Rebuild a crossing, deliver medical supplies and restore a river relay "
        "while floodwater closes an alternative route.",
    ),
    (
        "island-expedition",
        "The Glass Island Chain",
        "Build two cooperative spans, survey a newly reached island and carry "
        "lumen cells to a distant beacon under changing tides.",
    ),
    (
        "winter-relay",
        "The Winter Signal",
        "Provision a relay, reach a stranded expedition and rebuild the final "
        "signal while storms drain energy and a snow bridge collapses.",
    ),
    (
        "ashfall-salvage",
        "Ashfall Archive",
        "Protect a supply corridor, open a medical post and retrieve energy "
        "cells for an archive beacon before fire consumes local timber.",
    ),
)


def scenario_catalog() -> list[JsonObject]:
    return [
        {"id": id, "title": title, "description": description}
        for id, title, description in _CATALOG
    ]


def _units() -> tuple[UnitSpec, ...]:
    return (
        UnitSpec("unit-1", "Mica", "scout", (1, 3), 16, 6, 16),
        UnitSpec("unit-2", "Rivet", "engineer", (1, 4), 18, 8, 18),
        UnitSpec("unit-3", "Brindle", "hauler", (2, 4), 20, 12, 20),
        UnitSpec("unit-4", "Sable", "medic", (1, 5), 16, 8, 16),
    )


def _objective(
    id: str,
    name: str,
    point: Position,
    kind: str,
    requires: dict[str, int],
    work: int,
    workers: int = 1,
    capability: str = "work",
    prerequisites: tuple[str, ...] = (),
    deadline: int | None = None,
) -> ObjectiveSpec:
    return ObjectiveSpec(
        id,
        name,
        point,
        kind,
        tuple(sorted(requires.items())),
        work,
        workers,
        capability,
        prerequisites,
        deadline,
    )


def make_scenario(scenario_id: str = DEFAULT_SCENARIO, seed: int = 24301) -> Scenario:
    """Generate an explicit blueprint; no runtime random source is consulted."""
    integer(seed, "seed", 0, 2**31 - 1)
    descriptions = {item[0]: item[1:] for item in _CATALOG}
    if scenario_id not in descriptions:
        raise WorldLabError(f"unknown world laboratory scenario: {scenario_id}")
    rng = random.Random(seed)
    width = 12 if scenario_id in {"island-expedition", "winter-relay"} else 10
    height = 8
    cells = {
        (x, y): CellSpec((x, y), "plains") for y in range(height) for x in range(width)
    }
    # Small terrain changes vary travel costs while retaining a connected base.
    for point, cell in tuple(cells.items()):
        if point[0] >= 3 and rng.randrange(7) == 0:
            cells[point] = replace(
                cell, terrain=rng.choice(("forest", "ridge", "ruins"))
            )

    def terrain(point: Position, value: str) -> None:
        cells[point] = replace(cells[point], terrain=value)

    def supplies(point: Position, resources: dict[str, int]) -> None:
        cells[point] = replace(cells[point], resources=tuple(sorted(resources.items())))

    def event(
        id: str,
        tick: int,
        kind: str,
        points: tuple[Position, ...],
        value: str,
        announcement: str | None = None,
    ) -> EnvironmentEvent:
        return EnvironmentEvent(id, tick, kind, points, value, announcement)

    weather_offset = rng.randrange(4)
    objectives: tuple[ObjectiveSpec, ...]
    events: tuple[EnvironmentEvent, ...]
    if scenario_id == "floodplain-relief":
        for y in range(height):
            terrain((5, y), "water")
        terrain((5, 7), "marsh")
        supplies((1, 3), {"timber": 12 + rng.randrange(3), "alloy": 8})
        supplies((1, 4), {"rations": 10, "medicine": 8})
        supplies((7, 6), {"lumen": 8, "alloy": 4})
        objectives = (
            _objective(
                "crossing",
                "Repair Lantern Crossing",
                (5, 4),
                "bridge",
                {"timber": 4, "alloy": 2},
                6,
                2,
                "engineer",
            ),
            _objective(
                "relief",
                "Deliver the Refuge Supplies",
                (8, 3),
                "delivery",
                {"rations": 5, "medicine": 3},
                0,
                prerequisites=("crossing",),
                deadline=220,
            ),
            _objective(
                "river-relay",
                "Restore the River Relay",
                (8, 6),
                "relay",
                {"lumen": 4, "alloy": 2},
                6,
                2,
                "engineer",
                ("relief",),
                256,
            ),
        )
        flood_points = ((4, 4), (5, 7), (4, 6))
        events = (
            event(
                "rising-water",
                8 + weather_offset,
                "hazard",
                flood_points,
                "flood",
                "River gauges report rising floodwater.",
            ),
            event(
                "water-recedes",
                22 + weather_offset,
                "hazard",
                flood_points,
                "clear",
                "River gauges report that the flood is receding.",
            ),
            event("far-bank-erosion", 38, "terrain", ((7, 4),), "marsh"),
        )
        max_ticks = 256
    elif scenario_id == "island-expedition":
        for y in range(height):
            terrain((4, y), "water")
            terrain((8, y), "water")
        supplies((1, 3), {"timber": 10, "alloy": 6})
        supplies((2, 4), {"rations": 8, "medicine": 6})
        supplies((6, 6), {"timber": 10, "alloy": 6})
        supplies((7, 3), {"lumen": 8})
        objectives = (
            _objective(
                "span-west",
                "Build the Western Span",
                (4, 3),
                "bridge",
                {"timber": 4, "alloy": 2},
                6,
                2,
                "engineer",
            ),
            _objective(
                "survey-garden",
                "Survey the Glass Garden",
                (6, 2),
                "survey",
                {},
                4,
                1,
                "survey",
                ("span-west",),
            ),
            _objective(
                "span-east",
                "Build the Eastern Span",
                (8, 5),
                "bridge",
                {"timber": 4, "alloy": 2},
                8,
                2,
                "engineer",
                ("survey-garden",),
            ),
            _objective(
                "beacon",
                "Light the Distant Beacon",
                (10, 2),
                "beacon",
                {"lumen": 4, "alloy": 2},
                6,
                2,
                "engineer",
                ("span-east",),
                384,
            ),
        )
        events = (
            event(
                "island-squall",
                10 + weather_offset,
                "hazard",
                ((5, 3), (6, 3), (7, 3)),
                "storm",
                "A squall is crossing the middle island.",
            ),
            event(
                "squall-passes",
                27 + weather_offset,
                "hazard",
                ((5, 3), (6, 3), (7, 3)),
                "clear",
            ),
            event(
                "high-tide",
                40 + weather_offset,
                "hazard",
                ((4, 3),),
                "flood",
                "A high tide is overtopping the western crossing.",
            ),
            event(
                "tide-falls",
                56 + weather_offset,
                "hazard",
                ((4, 3),),
                "clear",
                "The western crossing is draining.",
            ),
        )
        max_ticks = 384
    elif scenario_id == "winter-relay":
        for x in range(3, width):
            terrain((x, 3), "ridge")
        supplies((1, 3), {"alloy": 10, "lumen": 4})
        supplies((1, 4), {"medicine": 8, "rations": 10})
        supplies((7, 5), {"lumen": 8, "alloy": 6})
        objectives = (
            _objective(
                "ridge-station",
                "Rebuild the Ridge Station",
                (4, 2),
                "relay",
                {"alloy": 4, "lumen": 2},
                8,
                2,
                "engineer",
            ),
            _objective(
                "north-rescue",
                "Reach the Stranded Expedition",
                (8, 1),
                "rescue",
                {"medicine": 4, "rations": 4},
                6,
                2,
                "medic",
                ("ridge-station",),
                250,
            ),
            _objective(
                "final-signal",
                "Restore the Final Signal",
                (10, 6),
                "relay",
                {"lumen": 4, "alloy": 4},
                10,
                2,
                "engineer",
                ("north-rescue",),
                320,
            ),
        )
        storm_points = tuple((x, 2) for x in range(2, 10))
        events = (
            event(
                "blizzard",
                12 + weather_offset,
                "hazard",
                storm_points,
                "storm",
                "A blizzard is draining exposed crews on the ridge.",
            ),
            event(
                "blizzard-passes",
                32 + weather_offset,
                "hazard",
                storm_points,
                "clear",
            ),
            event(
                "snow-bridge-collapse",
                44,
                "terrain",
                ((6, 4),),
                "water",
                "A snow bridge has collapsed; scout an alternative route.",
            ),
            event(
                "packed-snow",
                76,
                "terrain",
                ((6, 4),),
                "ridge",
                "The collapsed snow bridge has become a rough crossing.",
            ),
        )
        max_ticks = 320
    else:
        for y in range(height):
            for x in range(3, width):
                if (x + y) % 3 == 0:
                    terrain((x, y), "ruins")
        supplies((1, 3), {"timber": 8, "alloy": 8})
        supplies((1, 4), {"medicine": 2, "rations": 6})
        supplies((7, 3), {"medicine": 6, "rations": 6})
        supplies((7, 6), {"lumen": 8, "alloy": 6})
        supplies((6, 4), {"timber": 14})
        objectives = (
            _objective(
                "firebreak",
                "Establish the Firebreak",
                (4, 3),
                "firebreak",
                {"timber": 4, "alloy": 2},
                6,
                2,
                "engineer",
            ),
            _objective(
                "medical-post",
                "Open the Medical Post",
                (7, 2),
                "rescue",
                {"medicine": 4, "rations": 4},
                6,
                2,
                "medic",
                ("firebreak",),
                220,
            ),
            _objective(
                "archive-beacon",
                "Power the Archive Beacon",
                (8, 6),
                "beacon",
                {"lumen": 4, "alloy": 4},
                8,
                2,
                "engineer",
                ("medical-post",),
                288,
            ),
        )
        fire_points = ((4, 3), (4, 4), (5, 3), (6, 4))
        events = (
            event(
                "ashfall-ignition",
                8 + weather_offset,
                "hazard",
                fire_points,
                "fire",
                "Ashfall has ignited the old salvage corridor.",
            ),
            event(
                "first-rain",
                28 + weather_offset,
                "hazard",
                fire_points,
                "clear",
                "Rain is suppressing the first fires.",
            ),
            event(
                "ember-front",
                44,
                "hazard",
                ((8, 5), (9, 5)),
                "fire",
                "An ember front is moving near the archive.",
            ),
            event(
                "front-passes",
                62,
                "hazard",
                ((8, 5), (9, 5)),
                "clear",
            ),
        )
        max_ticks = 288
    title, description = descriptions[scenario_id]
    scenario = Scenario(
        scenario_id,
        title,
        description,
        seed,
        width,
        height,
        max_ticks,
        tuple(cells.values()),
        _units(),
        objectives,
        events,
    )
    return Scenario.from_dict(scenario.to_dict())
