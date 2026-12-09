"""Read-only static artifact inspection; imports no project code or simulator."""

from __future__ import annotations

import argparse
import hashlib
import io
import itertools
import json
import subprocess
import sys
import zipfile
from collections import Counter
from pathlib import Path, PurePosixPath

RESOURCES = ("timber", "alloy", "rations", "medicine", "lumen")
SCENARIOS = (
    "floodplain-relief", "island-expedition", "winter-relay", "ashfall-salvage"
)
STYLES = ("steward", "pathfinder", "quartermaster")
SEEDS = (24301, 24302, 24303)
TURNS = 256
BASE = "cc8b3447f35472ecf9a8a0027bbcb5b4d82d2257"


def need(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def canonical_hash(value: object) -> str:
    raw = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        need(key not in result, "duplicate JSON field")
        result[key] = value
    return result


def decode(data: bytes) -> dict:
    def invalid_constant(value: str) -> None:
        raise ValueError("non-finite JSON constant: " + value)

    value = json.loads(
        data, object_pairs_hook=unique_object, parse_constant=invalid_constant
    )
    need(isinstance(value, dict), "JSON record must be an object")
    return value


def file_sha(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            result.update(block)
    return result.hexdigest()


def members(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    result = {}
    total = 0
    for item in archive.infolist():
        parts = PurePosixPath(item.filename)
        need(
            not parts.is_absolute() and ".." not in parts.parts
            and "\\" not in item.filename,
            "unsafe ZIP member path",
        )
        need(item.filename not in result, "duplicate ZIP member")
        need(((item.external_attr >> 16) & 0o170000) != 0o120000,
             "symbolic link in evaluator artifact")
        if item.is_dir():
            continue
        total += item.file_size
        need(item.file_size <= 64 * 1024 * 1024, "oversized ZIP member")
        need(total <= 768 * 1024 * 1024, "oversized outer ZIP payload")
        result[item.filename] = item
    return result


def git_inventory(repo: Path, revision: str, expected_tree: str) -> dict[str, str]:
    actual_tree = subprocess.check_output(
        ["git", "rev-parse", revision + "^{tree}"], cwd=repo, text=True,
        timeout=30,
    ).strip()
    need(actual_tree == expected_tree, "candidate Git tree mismatch")
    names = subprocess.check_output(
        ["git", "ls-tree", "-r", "--format=%(objectname) %(path)", revision,
         "--", "src/techrotic_training_triumvirate/worldlab",
         "src/techrotic_training_triumvirate/schemas",
         "src/techrotic_training_triumvirate/__init__.py",
         "000PLAY-WORLDLAB.bat", "scripts/worldlab-play.sh", "docs/WORLDLAB.md"],
        cwd=repo, text=True, timeout=30,
    )
    return {line.split(" ", 1)[1]: line.split(" ", 1)[0]
            for line in names.splitlines()}


def check_case(case: dict, trace: dict, revision: str) -> dict:
    key = (case["scenario_id"], case["style"], case["seed"])
    prefix = "/".join(map(str, key)) + ": "
    need(case["execution_turn_budget"] == TURNS, prefix + "execution horizon")
    need(trace["schema"] == "ttt.worldlab.replay", prefix + "replay schema")
    need(trace["schema_version"] == 1
         and trace["authority_protocol"] == "ttt-worldlab-action-v1",
         prefix + "replay contract version")
    need(trace["source_revision"] == revision, prefix + "replay source revision")
    need(trace["recording_hash"] == canonical_hash(
        {k: v for k, v in trace.items() if k != "recording_hash"}
    ), prefix + "recording hash")
    need(case["trace_sha256"] == canonical_hash(trace), prefix + "case trace hash")
    need(trace["scenario_hash"] == canonical_hash(trace["scenario"])
         == case["scenario_sha256"], prefix + "scenario identity")
    need(trace["scenario"]["id"] == key[0] and trace["scenario"]["seed"] == key[2],
         prefix + "scenario/seed identity")
    verification = case["replay_verification"]
    need(case["replay_verified"] is True and verification["verified"] is True,
         prefix + "missing executed replay verification")
    for field in ("recording_hash", "scenario_hash", "final_state_hash",
                  "final_observation_hash", "source_revision"):
        need(verification[field] == trace[field], prefix + "verification " + field)
    need(case["model_executed"] is False and case["admission_eligible"] is False,
         prefix + "incorrect model/admission claim")
    need(case["source"]["kind"] == "scripted-control", prefix + "control attribution")
    need(verification["model_execution"] is False
         and verification["admission_evidence"] is False,
         prefix + "incorrect replay qualification claim")
    header = {k: v for k, v in trace.items() if k not in {
        "steps", "final_state_hash", "final_observation_hash", "recording_hash"
    }}
    previous = canonical_hash(header)
    before_observation = trace["initial_observation_hash"]
    accepted = 0
    rejections, failures, operations, event_kinds = (Counter() for _ in range(4))
    consumed = dict.fromkeys(RESOURCES, 0)
    destroyed = dict.fromkeys(RESOURCES, 0)
    objective_specs = {obj["id"]: obj for obj in trace["scenario"]["objectives"]}
    committed: set[str] = set()
    events_seen: set[str] = set()
    pending: Counter[str] = Counter()
    recovered = failed_with_unit = 0
    steps = trace["steps"]
    need(isinstance(steps, list) and len(steps) > 0, prefix + "empty trace")
    for index, frame in enumerate(steps, 1):
        need(frame["index"] == index, prefix + "step continuity")
        need(frame["previous_hash"] == previous, prefix + "frame chain")
        need(frame["before_observation_hash"] == before_observation,
             prefix + "observation continuity")
        need(frame["step_hash"] == canonical_hash(
            {k: v for k, v in frame.items() if k != "step_hash"}
        ), prefix + "step hash")
        result = frame["result"]
        need(frame["submission"]["source"] == case["source"],
             prefix + "decision source attribution")
        need(frame["result_hash"] == canonical_hash(result), prefix + "result hash")
        observation = result["observation"]
        need(frame["observation_hash"] == canonical_hash(observation),
             prefix + "observation hash")
        need(frame["authoritative_state_hash"] == result["state_hash"],
             prefix + "authoritative state identity")
        need(result["tick"] == observation["tick"] == index,
             prefix + "authority tick continuity")
        if index < len(steps):
            need(result["done"] is False, prefix + "steps after termination")
        for action in frame["submission"]["actions"]:
            operations[action["op"]] += 1
        for receipt in result["results"]:
            if receipt["accepted"] is True:
                accepted += 1
            else:
                rejections[receipt["code"]] += 1
        for event in result["events"]:
            need(event["id"] not in events_seen, prefix + "duplicate event identity")
            events_seen.add(event["id"])
            kind, data, unit = event["kind"], event["data"], event["unit_id"]
            event_kinds[kind] += 1
            if kind == "execution-failed":
                failures[event["code"]] += 1
                if isinstance(unit, str):
                    pending[unit] += 1
                    failed_with_unit += 1
            elif kind == "execution-completed" and data.get("op") in {"move", "work"}:
                if isinstance(unit, str):
                    recovered += pending.pop(unit, 0)
            elif kind == "work-progress":
                for worker in data["workers"]:
                    recovered += pending.pop(worker, 0)
            if kind == "resource-destroyed":
                destroyed[data["resource"]] += data["amount"]
            elif kind == "supplies-committed":
                objective_id = data["objective_id"]
                need(objective_id not in committed, prefix + "duplicate supply consumption")
                committed.add(objective_id)
                for resource, amount in objective_specs[objective_id]["requires"].items():
                    consumed[resource] += amount
        previous, before_observation = frame["step_hash"], frame["observation_hash"]
    final = steps[-1]["result"]["observation"]
    need(trace["final_observation_hash"] == before_observation
         == case["final_observation_sha256"], prefix + "final observation identity")
    need(case["ticks"] == len(steps) == verification["steps"], prefix + "tick count")
    need(case["accepted_commands"] == accepted, prefix + "acceptance accounting")
    need(verification["rejected_actions"] == sum(rejections.values()),
         prefix + "replay rejection accounting")
    for field, counted in (("rejections", rejections), ("execution_failures", failures),
                           ("operations", operations), ("event_kinds", event_kinds)):
        need(case[field] == dict(counted), prefix + field + " accounting")
    completed = sum(obj["status"] == "complete" for obj in final["objectives"])
    need(case["completed"] == completed, prefix + "objective completion accounting")
    need(case["objectives"] == len(objective_specs) == len(final["objectives"]),
         prefix + "objective population")
    need(case["success"] == (final["status"] == "success"), prefix + "success flag")
    need(case["done"] == (final["status"] != "running"), prefix + "done flag")
    need(case["done"] == steps[-1]["result"]["done"]
         and case["success"] == steps[-1]["result"]["success"],
         prefix + "final authority flags")
    termination = final["status"] if final["status"] != "running" else "budget-exhausted"
    need(case["termination"] == termination, prefix + "termination classification")
    if case["success"]:
        need(completed == len(objective_specs), prefix + "vacuous success")
    if termination == "budget-exhausted":
        need(case["ticks"] == min(case["execution_turn_budget"], trace["scenario"]["max_ticks"]),
             prefix + "premature budget termination")
    diagnostic = case["failure_progress_diagnostic"]
    need(diagnostic["failed_commands_with_unit"] == failed_with_unit
         and diagnostic["followed_by_actual_progress_for_same_unit"] == recovered,
         prefix + "failure-progress accounting")
    need(diagnostic["fraction"] == (recovered / failed_with_unit if failed_with_unit else None),
         prefix + "failure-progress denominator")
    initial = dict.fromkeys(RESOURCES, 0)
    for cell in trace["scenario"]["cells"]:
        for resource, amount in cell["resources"].items():
            initial[resource] += amount
    for unit in trace["scenario"]["units"]:
        for resource, amount in unit["cargo"].items():
            initial[resource] += amount
    ledger = case["final_resource_ledger"]
    need(ledger["balanced"] is True, prefix + "ledger balance flag")
    need(all(set(ledger[field]) == set(RESOURCES)
             for field in ("initial", "present", "consumed", "destroyed")),
         prefix + "ledger resource vocabulary")
    need(ledger["initial"] == initial, prefix + "initial inventory accounting")
    need(ledger["consumed"] == consumed, prefix + "consumption event accounting")
    need(ledger["destroyed"] == destroyed, prefix + "destruction event accounting")
    for resource in RESOURCES:
        values = [ledger[key][resource] for key in ("initial", "present", "consumed", "destroyed")]
        need(all(type(value) is int and value >= 0 for value in values),
             prefix + "invalid resource quantity")
        need(values[0] == sum(values[1:]), prefix + "resource imbalance")
    return {
        "case": list(key), "ticks": case["ticks"], "termination": termination,
        "completed": completed, "objectives": case["objectives"],
        "accepted_commands": accepted, "rejections": dict(rejections),
        "execution_failures": dict(failures), "ledger_balanced": True,
        "recording_hash": trace["recording_hash"], "trace_sha256": case["trace_sha256"],
        "progress_after_failures": recovered, "failures_with_unit": failed_with_unit,
    }


def check_artifact(path: Path, revision: str, git_files: dict[str, str]) -> dict:
    with zipfile.ZipFile(path) as outer:
        index = members(outer)
        reports = [name for name in index if name.endswith("worldlab-matrix/qualification.json")]
        need(len(reports) == 1, "expected one qualification report in " + str(path))
        report = decode(outer.read(reports[0]))
        need(report["schema"] == "ttt.worldlab.software_qualification", "report schema")
        need(report["report_sha256"] == canonical_hash(
            {k: v for k, v in report.items() if k != "report_sha256"}
        ), "report hash")
        need(report["model_executed"] is False and report["admission_eligible"] is False,
             "report must not claim model admission")
        need(report["disposition"] == "EXPERIMENTAL-DRAFT-HOLD", "report disposition")
        need(report["source_unchanged_during_run"] is True, "source stability gate")
        source = report["source_identity"]
        need(source["code_revision"] == revision and source["base_commit"] == BASE,
             "source revision/base identity")
        need(source["source_sha256"] == canonical_hash(source["files"]),
             "source inventory identity")
        need(report["config"]["seeds"] == list(SEEDS)
             and report["config"]["styles"] == list(STYLES)
             and report["config"]["turns"] == TURNS, "matrix configuration")
        cases = report["cases"]
        keys = [(c["scenario_id"], c["style"], c["seed"]) for c in cases]
        need(len(cases) == report["cases_executed"] == 36, "matrix case count")
        need(len(set(keys)) == 36 and set(keys) == set(itertools.product(SCENARIOS, STYLES, SEEDS)),
             "missing/duplicate scenario-style-seed case")
        directory = str(PurePosixPath(reports[0]).parent)
        reviewed = []
        expected_trace_names = set()
        for case in cases:
            expected_name = f"{case['scenario_id']}-{case['style']}-{case['seed']}.json"
            need(case["replay_file"] == expected_name, "unexpected replay filename")
            name = directory + "/" + expected_name
            expected_trace_names.add(name)
            need(name in index, "missing replay " + name)
            reviewed.append(check_case(case, decode(outer.read(name)), revision))
        actual_trace_names = {
            name for name in index if name.startswith(directory + "/")
            and name.endswith(".json") and name != reports[0]
        }
        need(actual_trace_names == expected_trace_names, "extra/missing replay files")
        need(report["successful_cases"] == sum(c["success"] is True for c in cases),
             "successful-case total")
        packages = [name for name in index if name.endswith("worldlab-evaluator.zip")]
        need(len(packages) == 1, "expected one evaluator package")
        package_bytes = outer.read(packages[0])
        with zipfile.ZipFile(io.BytesIO(package_bytes)) as package:
            package_index = members(package)
            manifest = decode(package.read("SOURCE.json"))
            need(manifest["schema"] == "ttt.worldlab.evaluator_manifest", "package manifest schema")
            need(manifest["code_revision"] == revision
                 and manifest["source_identity"] == source, "package/report source equality")
            need(manifest["model_included"] is False and manifest["admission_eligible"] is False,
                 "incorrect package model claim")
            entries = manifest["artifact_files"]
            names = [entry["path"] for entry in entries]
            need(len(set(names)) == len(names), "duplicate package inventory path")
            need(set(package_index) == set(names) | {"SOURCE.json"}, "package inventory coverage")
            need({"000PLAY-WORLDLAB.bat", "scripts/worldlab-play.sh", "docs/WORLDLAB.md"} <= set(names),
                 "missing launcher/document")
            for entry in entries:
                name, data = entry["path"], package.read(entry["path"])
                need(name in git_files, "unexpected/untracked packaged file " + name)
                need(len(data) == entry["bytes"] and hashlib.sha256(data).hexdigest() == entry["sha256"],
                     "package payload identity " + name)
                header = b"blob " + str(len(data)).encode("ascii") + b"\0"
                need(hashlib.sha1(header + data).hexdigest() == git_files[name],
                     "packaged bytes differ from exact Git commit: " + name)
            for entry in source["files"]:
                name = "src/techrotic_training_triumvirate/" + entry["path"]
                data = package.read(name)
                need(len(data) == entry["bytes"] and hashlib.sha256(data).hexdigest() == entry["sha256"],
                     "source inventory payload mismatch " + name)
        return {
            "artifact": path.name, "artifact_sha256": file_sha(path),
            "report_sha256": report["report_sha256"], "source_sha256": source["source_sha256"],
            "cases_executed": 36, "successful_cases": report["successful_cases"],
            "terminations": dict(Counter(case["termination"] for case in reviewed)),
            "accepted_commands": sum(case["accepted_commands"] for case in reviewed),
            "execution_failures": dict(sum((Counter(case["execution_failures"]) for case in reviewed), Counter())),
            "rejections": dict(sum((Counter(case["rejections"]) for case in reviewed), Counter())),
            "all_ledgers_balanced": True,
            "package_sha256": hashlib.sha256(package_bytes).hexdigest(),
            "package_payload_inventory_sha256": canonical_hash(entries),
            "package_files": len(entries), "exact_git_payloads_verified": True,
            "cases": reviewed,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--tree", required=True)
    parser.add_argument("artifacts", nargs="+", type=Path)
    args = parser.parse_args()
    result = {
        "schema": "ttt.worldlab.independent_static_readback", "version": 1,
        "code_revision": args.revision, "tree": args.tree,
        "simulation_rerun": False, "model_executed": False, "admission_eligible": False,
        "limits": "Static hashes/accounting inspected; causal replay execution is the recorded CI verification.",
    }
    try:
        git_files = git_inventory(args.repo, args.revision, args.tree)
        artifacts = [check_artifact(path, args.revision, git_files) for path in args.artifacts]
        result["artifacts"] = artifacts
        if len(artifacts) >= 2:
            first = artifacts[0]
            for other in artifacts[1:]:
                need(other["source_sha256"] == first["source_sha256"], "cross-platform source mismatch")
                need(other["package_payload_inventory_sha256"] == first["package_payload_inventory_sha256"],
                     "cross-platform packaged payload mismatch")
                need(other["cases"] == first["cases"], "cross-platform replay/accounting mismatch")
            result["cross_platform_payload_and_replay_identity"] = True
            result["cross_platform_zip_byte_identity"] = all(
                artifact["package_sha256"] == first["package_sha256"] for artifact in artifacts[1:]
            )
        result["passed"] = True
    except Exception as exc:
        result["passed"] = False
        result["error"] = f"{type(exc).__name__}: {exc}"
    print(json.dumps(result, sort_keys=True, indent=2, allow_nan=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
