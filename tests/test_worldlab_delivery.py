"""Independent delivery checks: archived bytes, exact inventory and source drift."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

from techrotic_training_triumvirate.worldlab import qualification


def _packager() -> ModuleType:
    path = Path(__file__).resolve().parents[1] / "scripts/package_worldlab.py"
    spec = importlib.util.spec_from_file_location("worldlab_packager", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_package_is_reproducible_and_manifest_binds_all_payload_bytes(
    tmp_path: Path,
) -> None:
    packager = _packager()
    first = tmp_path / "first.zip"
    second = tmp_path / "second.zip"
    report = packager.build(first, "a" * 40)
    repeated = packager.build(second, "a" * 40)
    assert report["sha256"] == repeated["sha256"]
    assert first.read_bytes() == second.read_bytes()
    with zipfile.ZipFile(first) as archive:
        names = archive.namelist()
        assert "000PLAY-WORLDLAB.bat" in names
        assert "scripts/worldlab-play.sh" in names
        assert "docs/WORLDLAB.md" in names
        assert not any("/training/" in name or "/evaluation/" in name for name in names)
        manifest = json.loads(archive.read("SOURCE.json"))
        assert manifest["model_included"] is False
        assert manifest["admission_eligible"] is False
        inventory = manifest["artifact_files"]
        assert {item["path"] for item in inventory} == set(names) - {"SOURCE.json"}
        for item in inventory:
            data = archive.read(item["path"])
            assert len(data) == item["bytes"]
            assert hashlib.sha256(data).hexdigest() == item["sha256"]
        for item in manifest["source_identity"]["files"]:
            data = archive.read("src/techrotic_training_triumvirate/" + item["path"])
            assert hashlib.sha256(data).hexdigest() == item["sha256"]
    with pytest.raises(ValueError, match="exists"):
        packager.build(first, "a" * 40)
    assert first.read_bytes() == second.read_bytes()


def test_extracted_evaluator_runs_without_checkout_or_editable_install(
    tmp_path: Path,
) -> None:
    package_path = tmp_path / "evaluator.zip"
    _packager().build(package_path, "a" * 40)
    extracted = tmp_path / "extracted"
    with zipfile.ZipFile(package_path) as archive:
        archive.extractall(extracted)
    trace_path = tmp_path / "trace.json"
    script = """
import json
import sys
from pathlib import Path
root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root / "src"))
import techrotic_training_triumvirate.worldlab as worldlab
assert Path(worldlab.__file__).resolve().is_relative_to(root)
from techrotic_training_triumvirate.worldlab.cli import main
from techrotic_training_triumvirate.worldlab.replay import verify_replay
main(["run", "--turns", "2", "--output", sys.argv[2]])
result = verify_replay(Path(sys.argv[2]).read_bytes()).to_dict()
assert result["verified"] is True
assert result["steps"] == 2
assert result["model_execution"] is False
print(json.dumps({"isolated_package_verified": True}))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", script, str(extracted), str(trace_path)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert '"isolated_package_verified": true' in result.stdout


def test_packager_refuses_source_drift_before_publishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    packager = _packager()
    calls = 0

    def drifting_source(revision: str) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"code_revision": revision, "source_sha256": str(calls), "files": []}

    monkeypatch.setattr(packager, "runtime_source_identity", drifting_source)
    output = tmp_path / "refused.zip"
    with pytest.raises(ValueError, match="source changed"):
        packager.build(output, "a" * 40)
    assert not output.exists()


def test_qualification_refuses_source_drift_and_keeps_partial_traces(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0

    def drifting_source(revision: str) -> dict[str, object]:
        nonlocal calls
        calls += 1
        return {"code_revision": revision, "source_sha256": str(calls)}

    monkeypatch.setattr(qualification, "runtime_source_identity", drifting_source)
    monkeypatch.setattr(qualification, "SCENARIOS", ("floodplain-relief",))
    monkeypatch.setattr(qualification, "STYLES", ("steward",))
    output = tmp_path / "drifted"
    with pytest.raises(ValueError, match="source changed"):
        qualification.qualify_worldlab(
            seeds=[24301], turns=1, code_revision="a" * 40, output=output
        )
    assert not (output / "qualification.json").exists()
    assert (output / "floodplain-relief-steward-24301.json").exists()
