#!/usr/bin/env bash
set -euo pipefail

# Usage: bash tests/DevOps/Lab8/test.sh SUBMISSION TOTAL_MARKS [GITHUB_USERNAME]
# Only inspect submitted evidence; never run student Docker commands or code.
lab_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$lab_dir/../evidence_grader.py" "$lab_dir/criteria.json" "$@"
