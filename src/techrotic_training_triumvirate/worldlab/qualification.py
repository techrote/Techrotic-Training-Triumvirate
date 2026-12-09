"""Fresh public scenario experiments, separate from frozen model qualification."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from ..schemas import JsonObject, JsonValue, canonical_json, content_hash
from .model import integer, object_value
from .policies import ScriptedCommander
from .provenance import runtime_source_identity, validate_revision
from .replay import ReplayRecorder, verify_replay
from .scenarios import make_scenario

SCENARIOS = (
    "floodplain-relief",
    "island-expedition",
    "winter-relay",
    "ashfall-salvage",
)
STYLES = ("steward", "pathfinder", "quartermaster")


def _objects(value: object) -> list[JsonObject]:
    if not isinstance(value, list):
        raise ValueError("expected an array of authoritative records")
    return [object_value(item, "record") for item in value]


def run_control(
    scenario_id: str, *, seed: int, style: str, turns: int, code_revision: str
) -> tuple[JsonObject, JsonObject]:
    """Evaluate only observation-fed scripts and preserve authority receipts."""
    integer(turns, "turns", 1, 512)
    scenario = make_scenario(scenario_id, seed=seed)
    recorder = ReplayRecorder(scenario, source_revision=code_revision)
    controller = ScriptedCommander(style=style)
    rejected: Counter[str] = Counter()
    failures: Counter[str] = Counter()
    operations: Counter[str] = Counter()
    event_kinds: Counter[str] = Counter()
    accepted = 0
    all_events: list[JsonObject] = []
    for _ in range(min(turns, scenario.max_ticks)):
        observation = recorder.authority.commander_observation()
        decision = controller.decide(observation)
        for action in decision.actions:
            operations[str(action["op"])] += 1
        frame = recorder.step(
            decision.actions,
            source=controller.identity,
            communications=decision.communications,
        )
        for receipt in _objects(frame.get("results")):
            if receipt.get("accepted") is True:
                accepted += 1
            else:
                rejected[str(receipt.get("code", "UNKNOWN"))] += 1
        for event in _objects(frame.get("events")):
            all_events.append(event)
            kind = str(event.get("kind", "UNKNOWN"))
            event_kinds[kind] += 1
            if kind == "execution-failed":
                failures[str(event.get("code", "UNKNOWN"))] += 1
        if frame.get("done") is True:
            break
    trace = recorder.export()
    verified = verify_replay(trace)
    ledger = recorder.authority.resource_ledger()
    if (
        ledger["balanced"] is not True
        or ledger != verified.recorder.authority.resource_ledger()
    ):
        raise ValueError("final resource ledger failed independent replay")
    final = recorder.authority.commander_observation()
    objectives = _objects(final.get("objectives"))
    completed = sum(item.get("status") == "complete" for item in objectives)
    # Authoritative objective state is the final source of completion metrics.
    if len(objectives) != len(scenario.objectives):
        raise ValueError("final objective count differs from the scenario")
    total = len(objectives)
    pending: dict[str, list[int]] = {}
    recovered = 0
    failures_with_unit = 0
    # Recovery diagnostic is deliberately narrow: later actual work/movement
    # progress for the SAME UNIT after an execution failure, never mere acceptance.
    for event in all_events:
        unit_id = event.get("unit_id")
        kind = str(event.get("kind", "UNKNOWN"))
        data = object_value(event.get("data", {}), "event data")
        if kind == "execution-failed" and isinstance(unit_id, str):
            pending.setdefault(unit_id, []).append(len(pending.get(unit_id, [])))
            failures_with_unit += 1
        elif (
            kind == "execution-completed"
            and data.get("op") in {"move", "work"}
            and isinstance(unit_id, str)
        ):
            recovered += len(pending.pop(unit_id, []))
        elif kind == "work-progress" and isinstance(data.get("workers"), list):
            for worker_id in cast(list[JsonValue], data["workers"]):
                recovered += len(pending.pop(str(worker_id), []))
    summary: JsonObject = {
        "scenario_id": scenario_id,
        "scenario_sha256": scenario.content_hash(),
        "seed": seed,
        "style": style,
        "source": cast(JsonValue, controller.identity),
        "ticks": final.get("tick", recorder.step_count),
        "completed": completed,
        "objectives": total,
        "success": final.get("status") == "success",
        "done": final.get("status") != "running",
        "execution_turn_budget": turns,
        "termination": (
            final.get("status")
            if final.get("status") != "running"
            else "budget-exhausted"
        ),
        "accepted_commands": accepted,
        "rejections": dict(sorted(rejected.items())),
        "execution_failures": dict(sorted(failures.items())),
        "operations": dict(sorted(operations.items())),
        "event_kinds": dict(sorted(event_kinds.items())),
        "failure_progress_diagnostic": {
            "failed_commands_with_unit": failures_with_unit,
            "followed_by_actual_progress_for_same_unit": recovered,
            "fraction": recovered / failures_with_unit if failures_with_unit else None,
            "definition": "later authority movement/work progress, not task recovery",
        },
        "replay_verified": True,
        "replay_verification": verified.to_dict(),
        "final_resource_ledger": ledger,
        "final_observation_sha256": content_hash(final),
        "trace_sha256": content_hash(trace),
        "model_executed": False,
        "admission_eligible": False,
    }
    return summary, trace


def qualify_worldlab(
    *,
    seeds: Sequence[int],
    turns: int,
    code_revision: str,
    output: Path,
) -> JsonObject:
    """Execute a bounded reproducible scenario/style/seed matrix into a fresh folder."""
    validate_revision(code_revision, allow_working_tree=False)
    integer(turns, "turns", 1, 512)
    if not 1 <= len(seeds) <= 8 or len(set(seeds)) != len(seeds):
        raise ValueError("provide 1..8 distinct seeds")
    for seed in seeds:
        integer(seed, "seed", 0, 2**31 - 1)
    source_before = runtime_source_identity(code_revision)
    output.mkdir(parents=True, exist_ok=False)
    summaries: list[JsonValue] = []
    for scenario_id in SCENARIOS:
        for style in STYLES:
            for seed in seeds:
                summary, trace = run_control(
                    scenario_id,
                    seed=seed,
                    style=style,
                    turns=turns,
                    code_revision=code_revision,
                )
                name = f"{scenario_id}-{style}-{seed}.json"
                (output / name).write_text(
                    canonical_json(trace) + "\n", encoding="utf-8", newline="\n"
                )
                summary["replay_file"] = name
                summaries.append(summary)
    source_after = runtime_source_identity(code_revision)
    if source_before != source_after:
        raise ValueError("executing source changed during the matrix; report refused")
    report: JsonObject = {
        "schema": "ttt.worldlab.software_qualification",
        "version": 1,
        "disposition": "EXPERIMENTAL-DRAFT-HOLD",
        "source_identity": source_before,
        "source_unchanged_during_run": True,
        "config": {"seeds": list(seeds), "turns": turns, "styles": list(STYLES)},
        "cases": summaries,
        "cases_executed": len(summaries),
        "successful_cases": sum(
            case.get("success") is True for case in _objects(summaries)
        ),
        "model_executed": False,
        "admission_eligible": False,
        "scope": "fresh public authored worlds and deterministic scripted controls",
        "limitations": [
            "No model competence or new model admission is measured.",
            "No protected evaluation inputs, training or GPU resources are used.",
            "Failure progress is not proof of objective-specific recovery.",
            "Character quality requires independent human review.",
        ],
    }
    report["report_sha256"] = content_hash(report)
    (output / "qualification.json").write_text(
        canonical_json(report) + "\n", encoding="utf-8", newline="\n"
    )
    return report
