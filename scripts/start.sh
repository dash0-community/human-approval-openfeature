#!/usr/bin/env bash
# Starts flagd (port 8013) with flags/payments.flagd.json and an OpenTelemetry
# Collector (port 4318) that writes every span to outputs/traces.jsonl.
# With DASH0_AUTH_TOKEN in .env, the Collector also sends the spans to Dash0.
set -euo pipefail
cd "$(dirname "$0")/.."
# Docker, or Podman when there is no docker on the PATH. CONTAINER_CLI overrides.
CLI=${CONTAINER_CLI:-$(command -v docker || command -v podman || true)}
[[ -n "$CLI" ]] || { echo "Neither docker nor podman is on the PATH" >&2; exit 1; }
if [[ -f .env ]]; then set -a; source .env; set +a; fi

FLAGD_IMAGE=ghcr.io/open-feature/flagd:v0.19.0
COLLECTOR_IMAGE=docker.io/otel/opentelemetry-collector-contrib:0.167.0
CONFIG=collector.yaml
COLLECTOR_ENV=()
if [[ -n "${DASH0_AUTH_TOKEN:-}" ]]; then
  CONFIG=collector-dash0.yaml
  COLLECTOR_ENV=(-e DASH0_AUTH_TOKEN -e DASH0_DATASET -e DASH0_ENDPOINT_OTLP_GRPC)
fi

scripts/stop.sh
mkdir -p outputs
: > outputs/traces.jsonl

"$CLI" run -d --name human-approval-flagd -p 8013:8013 \
  -v "$PWD/flags:/flags:ro" "$FLAGD_IMAGE" start --uri file:/flags/payments.flagd.json >/dev/null
"$CLI" run -d --name human-approval-collector -p 4318:4318 -u "$(id -u):$(id -g)" \
  ${COLLECTOR_ENV[@]+"${COLLECTOR_ENV[@]}"} \
  -v "$PWD/$CONFIG:/etc/otelcol-contrib/config.yaml:ro" -v "$PWD/outputs:/outputs" \
  "$COLLECTOR_IMAGE" >/dev/null

for _ in $(seq 30); do
  "$CLI" logs human-approval-collector 2>&1 | grep -F "Everything is ready" >/dev/null &&
    "$CLI" logs human-approval-flagd 2>&1 | grep -F "Flag IResolver listening" >/dev/null && break
  sleep 1
done
echo "flagd on localhost:8013, Collector on localhost:4318 (config: $CONFIG)"
