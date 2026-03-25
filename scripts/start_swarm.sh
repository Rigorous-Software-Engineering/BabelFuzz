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
        --rand)
            SCRIPT_ARGS="$SCRIPT_ARGS --rand $2"
            shift 2
            ;;
        *)
            echo "unknown arg: $1."
            exit 1
            ;;
    esac
done

python3 ${EXECUTION_SCRIPT} swarm ${SCRIPT_ARGS}