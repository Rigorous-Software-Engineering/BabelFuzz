#!/bin/bash

# Usage: start_single.sh /path/to/config/to/be/rerun

if [ $# -ne 2 ]; then
  echo "Usage: $0 <config> <out_dir>"
  exit 1
fi


SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/config.sh"

SCRIPT_ARGS="-c $1 --out $2"

python3 ${EXECUTION_SCRIPT} single ${SCRIPT_ARGS}