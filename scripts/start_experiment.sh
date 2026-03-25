#!/bin/bash

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${SCRIPT_DIR}/config.sh"

SCRIPT_ARGS=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        -p)
            SCRIPT_ARGS="$SCRIPT_ARGS -p $2"
            shift 2
            ;;
        -c)
            SCRIPT_ARGS="$SCRIPT_ARGS -c $2"
            shift 2
            ;;
        --temp_dir)
            SCRIPT_ARGS="$SCRIPT_ARGS --temp_dir $2"
            shift 2
            ;;
        --log_dir)
            SCRIPT_ARGS="$SCRIPT_ARGS --log_dir $2"
            shift 2
            ;;
        --rand)
            SCRIPT_ARGS="$SCRIPT_ARGS --rand $2"
            shift 2
            ;;
        --compilers_dir)
            SCRIPT_ARGS="$SCRIPT_ARGS --compilers_dir $2"
            shift 2
            ;;
        *)
            echo "unknown arg: $1."
            exit 1
            ;;
    esac
done


python3 ${EXECUTION_SCRIPT} experiment ${SCRIPT_ARGS}
