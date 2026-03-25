#!/bin/bash

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/config.sh"

SCRIPT_ARGS="$LOCAL_SCRIPT_ARGS"

while [[ $# -gt 0 ]]; do
    case "$1" in
        -p)
            SCRIPT_ARGS="$SCRIPT_ARGS -p $2"
            shift 2
            ;;
        --prepared_configs)
            SCRIPT_ARGS="$SCRIPT_ARGS --prepared_configs $2"
            shift 2
            ;;
        *)
            echo "unknown arg: $1."
            exit 1
            ;;
    esac
done

python3 ${EXECUTION_SCRIPT} rerun ${SCRIPT_ARGS}