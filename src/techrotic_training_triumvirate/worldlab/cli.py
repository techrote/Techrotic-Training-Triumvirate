"""Dependency-free experimental world observatory and replay commands."""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from pathlib import Path

from ..schemas import canonical_json
from .provenance import validate_revision

DEFAULT_SCENARIO = "floodplain-relief"


def _scenario_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--scenario", default=DEFAULT_SCENARIO)
    parser.add_argument("--seed", type=int, default=24301)
    parser.add_argument(
        "--style",
        choices=("steward", "pathfinder", "quartermaster"),
        default="steward",
    )
    parser.add_argument("--code-revision", default="working-tree")


def _configure(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="worldlab_command", required=True)
    catalog = commands.add_parser("scenarios", help="list fresh experimental scenarios")
    catalog.add_argument("--pretty", action="store_true")
    export = commands.add_parser("scenario", help="export an editable scenario JSON")
    export.add_argument("id", nargs="?", default=DEFAULT_SCENARIO)
    export.add_argument("--seed", type=int, default=24301)
    export.add_argument("--output", type=Path)

    serve_parser = commands.add_parser("serve", help="open the local world observatory")
    _scenario_arguments(serve_parser)
    serve_parser.add_argument("--port", type=int, default=8765)
    serve_parser.add_argument("--open", dest="open_browser", action="store_true")

    run = commands.add_parser("run", help="record a bounded model-free scenario run")
    _scenario_arguments(run)
    run.add_argument("--turns", type=int, default=160)
    run.add_argument("--output", type=Path, required=True)

    verify = commands.add_parser("verify", help="independently replay a saved trace")
    verify.add_argument("replay", type=Path)

    qualify = commands.add_parser(
        "qualify", help="run a fresh public scenario matrix; never model admission"
    )
    qualify.add_argument("--seeds", type=int, nargs="+", default=[24301, 24302, 24303])
    qualify.add_argument("--turns", type=int, default=256)
    qualify.add_argument("--code-revision", required=True)
    qualify.add_argument("--output", type=Path, required=True)


def add_worldlab_parser(
    subparsers: argparse._SubParsersAction[argparse.ArgumentParser],
) -> None:
    parser = subparsers.add_parser(
        "worldlab", help="experimental model-free commander worlds and observatory"
    )
    _configure(parser)


def _write(path: Path, value: object) -> None:
    """Never silently overwrite a prior run or its negative evidence."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(canonical_json(value) + "\n")


def run_worldlab(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    try:
        return _run(args)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"world laboratory refused: {exc}\n")


def _run(args: argparse.Namespace) -> int:
    from .scenarios import make_scenario, scenario_catalog

    command: str = args.worldlab_command
    if command == "scenarios":
        print(
            json.dumps(
                scenario_catalog(), sort_keys=True, indent=2 if args.pretty else None
            )
        )
        return 0
    if command == "scenario":
        scenario = make_scenario(args.id, seed=args.seed).to_dict()
        if args.output:
            _write(args.output, scenario)
        print(json.dumps(scenario, sort_keys=True, indent=2))
        return 0
    if command == "verify":
        from .replay import verify_replay

        if args.replay.stat().st_size > 16 * 1024 * 1024:
            raise ValueError("replay file exceeds 16 MiB")
        verified = verify_replay(args.replay.read_bytes())
        print(canonical_json(verified.to_dict()))
        return 0
    if command == "qualify":
        from .qualification import qualify_worldlab

        validate_revision(args.code_revision, allow_working_tree=False)
        report = qualify_worldlab(
            seeds=args.seeds,
            turns=args.turns,
            code_revision=args.code_revision,
            output=args.output,
        )
        print(canonical_json(report))
        return 0

    from .observatory import ObservatorySession, serve

    validate_revision(args.code_revision)
    session = ObservatorySession(
        scenario_id=args.scenario,
        seed=args.seed,
        style=args.style,
        source_revision=args.code_revision,
    )
    if command == "serve":
        if not 0 <= args.port <= 65535:
            raise ValueError("port must be in 0..65535")
        serve(session, port=args.port, open_browser=args.open_browser)
        return 0
    if command == "run":
        if not 1 <= args.turns <= 512:
            raise ValueError("turns must be in 1..512")
        if args.output.exists():
            raise ValueError("output already exists; choose a fresh run path")
        for _ in range(args.turns):
            snapshot = session.step()
            if snapshot.get("done"):
                break
        _write(args.output, session.export_replay())
        print(
            canonical_json(
                {
                    "replay": str(args.output),
                    "model_executed": False,
                    "admission_eligible": False,
                    "source": "deterministic scripted control",
                }
            )
        )
        return 0
    raise ValueError(f"unknown world laboratory command: {command}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ttt worldlab",
        description="Experimental commander worlds. Model-free; training stays paused.",
    )
    _configure(parser)
    return run_worldlab(parser.parse_args(argv), parser)
