#!/bin/bash

if [ $# -ne 2 ]; then
  echo "Usage: $0 <input_file> <output_file>"
  exit 1
fi

input_file="$1"
input_dir=$(dirname "$input_file")
output_file="$2"
output_dir=$(dirname "$output_file")

if [ ! -d "$input_dir" ]; then
  echo "Error: '$input_dir' is not a directory."
  exit 1
fi

# create the output directory if it doesn't exist
mkdir -p "$output_dir"

# extract the config
base_name=$(basename "$input_file" .txt)

# take the first match of a block enclosed in {}
awk '/{/,/^}$/ { print; if (/^}$/) exit }' "$input_file" > "$output_file"
echo "Created '$output_file'."
