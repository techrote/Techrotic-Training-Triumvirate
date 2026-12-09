"""Independent integration checks for the additive experimental candidate."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from techrotic_training_triumvirate.worldlab.cli import main
from techrotic_training_triumvirate.worldlab.model import RESOURCES
from techrotic_training_triumvirate.worldlab.provenance import runtime_source_identity
from techrotic_training_triumvirate.worldlab.qualification import SCENARIOS, run_control
from techrotic_training_triumvirate.worldlab.replay import verify_replay


@pytest.mark.parametrize("scenario_id", SCENARIOS)
def test_control_run_has_actual_replay_and_deterministic_outcome(
    scenario_id: str,
) -> None:
    kwargs = {
        "seed": 24301,
        "style": "steward",
        "turns": 32,
        "code_revision": "a" * 40,
    }
    report, trace = run_control(scenario_id, **kwargs)
    repeat, repeated_trace = run_control(scenario_id, **kwargs)
    assert trace == repeated_trace
    assert report == repeat
    assert report["replay_verified"] is True
    assert report["model_executed"] is False
    assert report["admission_eligible"] is False
    verified = verify_replay(trace)
    assert verified.to_dict() == report["replay_verification"]
    ledger = report["final_resource_ledger"]
    assert isinstance(ledger, dict)
    assert ledger == verified.recorder.authority.resource_ledger()
    assert ledger["balanced"] is True
    for resource in RESOURCES:
        amounts = []
        for category in ("initial", "present", "consumed", "destroyed"):
            values = ledger[category]
            assert isinstance(values, dict)
            amount = values[resource]
            assert type(amount) is int and amount >= 0
            amounts.append(amount)
        assert amounts[0] == sum(amounts[1:])
    diagnostic = report["failure_progress_diagnostic"]
    assert isinstance(diagnostic, dict)
    if diagnostic["failed_commands_with_unit"] == 0:
        assert diagnostic["fraction"] is None


def test_source_identity_reads_only_software_and_not_training_inputs() -> None:
    identity = runtime_source_identity("a" * 40)
    assert identity["source_sha256"]
    assert identity["model_executed"] is False
    files = identity["files"]
    assert isinstance(files, list)
    for entry in files:
        assert isinstance(entry, dict)
        path = str(entry["path"])
        assert path == "__init__.py" or path.startswith(("worldlab/", "schemas/"))
        assert "evaluation" not in path and "training" not in path
    assert identity == runtime_source_identity("a" * 40)


def test_worldlab_executes_without_importing_or_reading_paused_programme() -> None:
    source = Path(__file__).resolve().parents[1] / "src"
    script = r"""
import importlib.abc
import json
import pathlib
import sys
sys.path.insert(0, sys.argv[1])
blocked = (
    "techrotic_training_triumvirate.training",
    "techrotic_training_triumvirate.evaluation",
    "techrotic_training_triumvirate.experiments",
)
class Fence(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname.startswith(blocked):
            raise RuntimeError("paused programme import: " + fullname)
        return None
sys.meta_path.insert(0, Fence())
def audit(event, args):
    if event == "open" and isinstance(args[0], (str, bytes)):
        name = str(args[0]).replace("\\", "/")
        if "/docs/evidence/" in name or "/evaluation/" in name or "/training/" in name:
            raise RuntimeError("protected input read: " + name)
sys.addaudithook(audit)
from techrotic_training_triumvirate.worldlab.qualification import run_control
report, trace = run_control(
    "floodplain-relief", seed=24301, style="steward",
    turns=5, code_revision="a" * 40,
)
print(json.dumps({"replay_verified": report["replay_verified"]}))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", script, str(source)],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["replay_verified"] is True


def test_cli_export_run_verify_and_no_overwrite(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    scenario = tmp_path / "scenario.json"
    assert main(["scenario", "--seed", "24301", "--output", str(scenario)]) == 0
    exported = json.loads(scenario.read_text())
    assert exported["schema"] == "ttt.worldlab.scenario"
    capsys.readouterr()
    output = tmp_path / "replay.json"
    assert main(["run", "--turns", "3", "--output", str(output)]) == 0
    capsys.readouterr()
    assert main(["verify", str(output)]) == 0
    original = output.read_bytes()
    with pytest.raises(SystemExit):
        main(["run", "--turns", "3", "--output", str(output)])
    assert output.read_bytes() == original


def test_cli_does_not_offer_training_or_model_execution() -> None:
    with pytest.raises(SystemExit):
        main(["serve", "--model", "admitted"])
    with pytest.raises(SystemExit):
        main(["unpause"])
    with pytest.raises(SystemExit):
        main(["run", "--turns", "513", "--output", "refused.json"])
