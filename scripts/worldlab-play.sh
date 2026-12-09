#!/usr/bin/env sh
set -eu
TTT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export PYTHONPATH="$TTT_ROOT/src"
for TTT_PYTHON in python3.13 python3.12 python3 python; do
    if command -v "$TTT_PYTHON" >/dev/null 2>&1 &&
       "$TTT_PYTHON" -c 'import sys; assert sys.version_info[:2] in ((3,12),(3,13))' 2>/dev/null; then
        exec "$TTT_PYTHON" -m techrotic_training_triumvirate.worldlab serve --open "$@"
    fi
done
echo "Python 3.12 or 3.13 is required; no third-party packages are needed." >&2
exit 1
