"""Source identity for laboratory software, never model admission.

Only the executing laboratory and canonical JSON/schema helpers are inspected.
Training data, historical evidence and protected evaluation inputs are not read.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from ..schemas import JsonObject, JsonValue, content_hash

EXPERIMENT_ID = "commander-world-renaissance-001"
BASE_COMMIT = "cc8b3447f35472ecf9a8a0027bbcb5b4d82d2257"


def validate_revision(value: str, *, allow_working_tree: bool = True) -> str:
    """Require an immutable commit label or an honest working-tree label."""
    if allow_working_tree and value == "working-tree":
        return value
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value):
        raise ValueError("code revision must be a full lowercase Git commit identity")
    return value


def runtime_source_identity(code_revision: str = "working-tree") -> JsonObject:
    """Bind executing files independently of a caller-supplied commit label."""
    validate_revision(code_revision)
    package = Path(__file__).resolve().parent.parent
    paths = [package / "__init__.py"]
    for directory in (package / "worldlab", package / "schemas"):
        paths.extend(
            path
            for path in directory.rglob("*")
            if path.is_file() and path.suffix in {".py", ".html", ".css", ".js"}
        )
    inventory: list[JsonValue] = []
    for path in sorted(paths, key=lambda item: item.relative_to(package).as_posix()):
        data = path.read_bytes()
        inventory.append(
            {
                "path": path.relative_to(package).as_posix(),
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    return {
        "schema": "ttt.worldlab.source_identity",
        "version": 1,
        "experiment": EXPERIMENT_ID,
        "base_commit": BASE_COMMIT,
        "code_revision": code_revision,
        "revision_binding": "caller-supplied; compare measured source inventory",
        "source_sha256": content_hash(inventory),
        "files": inventory,
        "model_executed": False,
        "admission_eligible": False,
    }
