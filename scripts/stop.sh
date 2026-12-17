#!/usr/bin/env bash
# Stops and removes the flagd and Collector containers.
set -uo pipefail
CLI=${CONTAINER_CLI:-$(command -v docker || command -v podman || true)}
[[ -n "$CLI" ]] || { echo "Neither docker nor podman is on the PATH" >&2; exit 1; }
"$CLI" rm -f human-approval-flagd human-approval-collector >/dev/null 2>&1 || true
