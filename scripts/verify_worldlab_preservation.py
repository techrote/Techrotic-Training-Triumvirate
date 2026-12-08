"""Verify original programme Git identities without opening protected evidence."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANCHORS = {
    "docs/evidence/ttt-013-execution": "2de638b901f664205fafe9854a8ea2f2d321d04b",
    "docs/evidence/ttt-016": "aacb7248bb0060a3e0547e7f90d2df843d34645e",
    "docs/evidence/ttt-017": "091bdbc6817723aef7b94dcbea8a9dd5ba6e7af9",
}
PACKAGE_ANCHORS = {
    "admission.py": "fc5cccf073f6f72b140cb3fffd88ff3d1b55500d",
    "commands": "78283da01f1c57e4c7c003dc9296cdf17a6f60cb",
    "evaluation": "f0fd8a6038a3c0156193a46a2951063d867d4b90",
    "experiments": "79ce77a000edd433951390520bff37dcb171ad2d",
    "runtime": "645039fc91d721fdb0a04f1945438cc9943f5098",
    "model_admission.py": "277078dadcd2f985ef1cc34cef947d016d12a502",
    "model_cast_v1.json": "f20e62b94978b88d2a8448ced329e849bba04ba6",
    "schemas": "467250acb14ea78e17ca16e22b3f349ef18335ab",
    "training": "a05f501db74b117d48fe947937654b5daedd4010",
    "world": "2d549b7106767bbb1fd5f148dbcab2f0ee7294de",
}
ANCHORS.update(
    {
        f"src/techrotic_training_triumvirate/{name}": sha
        for name, sha in PACKAGE_ANCHORS.items()
    }
)


def main() -> None:
    actual = {}
    for path, expected in ANCHORS.items():
        value = subprocess.check_output(
            ["git", "rev-parse", f"HEAD:{path}"], cwd=ROOT, text=True
        ).strip()
        if value != expected:
            raise SystemExit(f"original programme identity changed: {path}")
        actual[path] = value
    print(json.dumps({"preserved": True, "trees": actual}, sort_keys=True))


if __name__ == "__main__":
    main()
