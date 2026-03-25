#!/bin/bash

# Usage: start_single.sh -c /path/to/log/to/be/rerun

if [ $# -ne 2 ]; then
  echo "Usage: $0 <log> <out_dir>"
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/config.sh"

LOG_PATH="$1"
OUT_PATH="$2"

LOG_DIR="$(dirname "$LOG_PATH")"
LOG_BASE="$(basename "$LOG_PATH" .txt)"
${SCRIPT_DIR}/log_to_config.sh "$LOG_PATH" "$LOG_DIR/${LOG_BASE}_config.json"

SCRIPT_ARGS="-c $LOG_DIR/${LOG_BASE}_config.json --out $OUT_PATH"

python3 ${EXECUTION_SCRIPT} single ${SCRIPT_ARGS}