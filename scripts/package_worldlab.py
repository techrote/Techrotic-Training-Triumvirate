"""Build a deterministic source evaluator ZIP without model or evaluation data."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from techrotic_training_triumvirate.worldlab.provenance import (  # noqa: E402
    runtime_source_identity,
    validate_revision,
)


def build(output: Path, revision: str) -> dict[str, object]:
    validate_revision(revision, allow_working_tree=False)
    package = ROOT / "src" / "techrotic_training_triumvirate"
    paths = [package / "__init__.py", ROOT / "000PLAY-WORLDLAB.bat"]
    for directory in ("worldlab", "schemas"):
        paths.extend(
            path for path in (package / directory).rglob("*")
            if path.is_file() and path.suffix in {".py", ".html", ".css", ".js"}
        )
    paths.extend([ROOT / "scripts/worldlab-play.sh", ROOT / "docs/WORLDLAB.md"])
    manifest = runtime_source_identity(revision)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise ValueError("package output exists; choose a fresh path")
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(paths):
            name = path.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if name.endswith(".sh") else 0o644) << 16
            archive.writestr(info, path.read_bytes())
        info = zipfile.ZipInfo("SOURCE.json", date_time=(1980, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        archive.writestr(info, json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    return {
        "file": str(output),
        "bytes": output.stat().st_size,
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "code_revision": revision,
        "requires": "Python 3.12 or 3.13; no third-party runtime dependencies",
        "model_included": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--code-revision", required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.code_revision), sort_keys=True))


if __name__ == "__main__":
    main()
