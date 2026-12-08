#!/usr/bin/env bash
set -euo pipefail

# Usage: bash tests/DevOps/Lab9/test.sh SUBMISSION TOTAL_MARKS [GITHUB_USERNAME]
# Grade submitted evidence only. Never run student code, Docker, or Compose.
lab_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec python3 "$lab_dir/../evidence_grader.py" "$lab_dir/criteria.json" "$@"
