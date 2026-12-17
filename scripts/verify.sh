#!/usr/bin/env bash
# Runs every step the guide shows against fresh flagd and Collector containers
# and asserts each outcome. Exits non-zero on the first mismatch.
set -uo pipefail
cd "$(dirname "$0")/.."
CLI=${CONTAINER_CLI:-$(command -v docker || command -v podman || true)}
[[ -n "$CLI" ]] || { echo "Neither docker nor podman is on the PATH" >&2; exit 1; }
cp flags/payments.flagd.json .flags.bak
cleanup() { mv -f .flags.bak flags/payments.flagd.json; scripts/stop.sh; }
trap cleanup EXIT
fail() { echo "FAIL: $*"; exit 1; }
step() { echo; echo "== $1"; }
run() { uv run --quiet hitl.py "$@"; }
check() { sleep 2; uv run --quiet python scripts/check_traces.py "$@" || exit 1; }  # 2 s: let the Collector flush
id_of() { [[ "$1" =~ ^([0-9a-f]{8}): ]] && echo "${BASH_REMATCH[1]}"; }

rm -f held_actions.db
scripts/start.sh || fail "flagd and the Collector did not start"
unset OTEL_TRACES_SAMPLER OTEL_EXPORTER_OTLP_ENDPOINT OTEL_EXPORTER_OTLP_HEADERS

step "Within the limit"
out=$(run propose 1450); echo "$out"
[[ "$out" == *": EUR 1450 is within the limit of 6000, paid without review" ]] || fail "unexpected propose output"
check auto "$(id_of "$out")"

step "Over the limit: held, approved, executed"
out=$(run propose 9200); echo "$out"
[[ "$out" == *": EUR 9200 is over the limit of 6000, held for review" ]] || fail "unexpected propose output"
ID=$(id_of "$out")
out=$(run approve "$ID" alice@example.com); echo "$out"
[[ "$out" == "$ID: approved by alice@example.com" ]] || fail "unexpected approve output"
out=$(run execute "$ID"); echo "$out"
[[ "$out" == "$ID: executed" ]] || fail "unexpected execute output"
check flow "$ID"

step "The platform lowers the limit"
scripts/set-limit.sh review-all
for _ in $(seq 15); do
  out=$(run propose 1450)
  [[ "$out" == *held* ]] && break
  sleep 1
done
echo "$out"
[[ "$out" == *": EUR 1450 is over the limit of 0, held for review" ]] || fail "the lowered limit never reached the agent"
check lowered "$(id_of "$out")"
scripts/set-limit.sh standard

step "flagd is down"
"$CLI" stop human-approval-flagd >/dev/null
out=$(run propose 1450); echo "$out"
[[ "$out" == *": no approval limit from flagd, EUR 1450 held for review" ]] || fail "the agent did not fail closed"
check unavailable "$(id_of "$out")"
"$CLI" start human-approval-flagd >/dev/null

step "Dangling link: the proposal is not sampled"
sleep 2
out=$(OTEL_TRACES_SAMPLER=always_off run propose 12000); echo "$out"
[[ "$out" == *": EUR 12000 is over the limit of 6000, held for review" ]] || fail "unexpected propose output"
ID2=$(id_of "$out")
out=$(run approve "$ID2" bob@example.com); echo "$out"
check dangling "$ID2" held_actions.db

step "LinkAwareSampler"
expected="links= at start, proposal flags 3: sampled=True
links= at start, proposal flags 2: sampled=False
add_link() after start, proposal flags 3: sampled=False"
actual=$(uv run --quiet python check_sampler.py); echo "$actual"
[[ "$actual" == "$expected" ]] || fail "sampler output differs from the guide"

echo
echo "All checks passed."
