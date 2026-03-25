#!/bin/bash

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

P=3

OTHER_ARGS=()

while [[ "$#" -gt 0 ]]; do
  case $1 in
    -p)
      P="$2"
      shift 2
      ;;
    *)
      OTHER_ARGS+=("$1")
      shift
      ;;
  esac
done

echo "building babelfuzz base image with P=$P"
docker build --build-arg BUILD_P="$P" -f "$SCRIPT_DIR/../docker/Dockerfile.base" -t babelfuzz-base $SCRIPT_DIR/..

# Now process OTHER_ARGS as before
for arg in "${OTHER_ARGS[@]}"; do
  case $arg in
    --mpspdz)
      echo "building image for MP-SPDZ..."
      docker build --build-arg BUILD_P="$P" -f "$SCRIPT_DIR/../docker/Dockerfile.base-boost" -t babelfuzz-base-boost $SCRIPT_DIR/..
      docker build --build-arg BUILD_P="$P" -f "$SCRIPT_DIR/../docker/Dockerfile.mpspdz" -t babelfuzz-mpspdz $SCRIPT_DIR/..
      ;;
    --emp)
      echo "Building image for EMP..."
      docker build --build-arg BUILD_P="$P" -f "$SCRIPT_DIR/../docker/Dockerfile.emp" -t babelfuzz-emp $SCRIPT_DIR/..
      ;;
    --ezpc)
      echo "Building image for EzPC..."
      docker build --build-arg BUILD_P="$P" -f "$SCRIPT_DIR/../docker/Dockerfile.ezpc" -t babelfuzz-ezpc $SCRIPT_DIR/..
      ;;
    --silph)
      echo "Building image for Silph..."
      docker build --build-arg BUILD_P="$P" -f "$SCRIPT_DIR/../docker/Dockerfile.silph" -t babelfuzz-silph $SCRIPT_DIR/..
      ;;
    --all)
      echo "Building all images..."
      docker build --build-arg BUILD_P="$P" -f "$SCRIPT_DIR/../docker/Dockerfile.base-boost" -t babelfuzz-base-boost $SCRIPT_DIR/..
      docker build --build-arg BUILD_P="$P" -f "$SCRIPT_DIR/../docker/Dockerfile.mpspdz" -t babelfuzz-mpspdz $SCRIPT_DIR/..
      docker build --build-arg BUILD_P="$P" -f "$SCRIPT_DIR/../docker/Dockerfile.emp" -t babelfuzz-emp $SCRIPT_DIR/..
      docker build --build-arg BUILD_P="$P" -f "$SCRIPT_DIR/../docker/Dockerfile.ezpc" -t babelfuzz-ezpc $SCRIPT_DIR/..
      docker build --build-arg BUILD_P="$P" -f "$SCRIPT_DIR/../docker/Dockerfile.silph" -t babelfuzz-silph $SCRIPT_DIR/..
      ;;
    *)
      echo "invalid input: $arg" >&2
      exit 1
      ;;
  esac
done