#!/bin/sh --
set -eu

test_dir=$(dirname -- "$0")
exec "${PYTHON:-python3}" -B -- "$test_dir/../test_replay.py"
