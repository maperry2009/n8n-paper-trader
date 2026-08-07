#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Defaults mirror https://wfbk-dr-gofarrewards.epsilon.com/#/tnc
REQUESTS="${REQUESTS:-100}"
CONCURRENCY="${CONCURRENCY:-5}"
MODE="${MODE:-tnc}"
DELAY_MS="${DELAY_MS:-0}"

exec python3 "${SCRIPT_DIR}/load_test.py" \
  --url "https://wfbk-dr-gofarrewards.epsilon.com/" \
  --api-url "https://wfbk-dr-gofarrewards.epsilon.com/Terms/GetTnC" \
  --mode "${MODE}" \
  --requests "${REQUESTS}" \
  --concurrency "${CONCURRENCY}" \
  --delay-ms "${DELAY_MS}" \
  "$@"
