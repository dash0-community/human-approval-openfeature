#!/usr/bin/env bash
# Runs every step the guide shows against a fresh Compose stack and asserts
# each outcome on the exported spans. Exits non-zero on the first mismatch.
# Needs ANTHROPIC_API_KEY in .env: both agents run on claude-haiku-5-5.
set -uo pipefail
cd "$(dirname "$0")/.."
cp flags/payments.flagd.json .flags.bak
cleanup() { mv -f .flags.bak flags/payments.flagd.json; docker compose down -v >/dev/null 2>&1; }
trap cleanup EXIT
fail() { echo "FAIL: $*"; exit 1; }
step() { echo; echo "== $1"; }
run() { docker compose run --rm -q --no-deps "$@" 2>&1 | grep -v "context_cache_config"; }
claim() { run claims-agent "Settle claim $1: pay EUR $2 to the policyholder."; }
check() { sleep 3; run check "$@" || exit 1; }  # 3 s: let the services and the Collector flush
# Strip ANSI escapes first: some runtimes (Podman's compose wrapper) prefix stdout with a reset code.
task_for() { run review-ui pending | sed $'s/\x1b\\[[0-9;]*m//g' | awk -v c="claim $1 " 'index($0, c) {print $1}'; }

docker compose down -v >/dev/null 2>&1
docker compose build -q || fail "the image did not build"
docker compose up -d --wait >/dev/null 2>&1 || fail "the stack did not start"

step "Within the limit"
claim C-1001 1450
check auto C-1001

step "Over the limit: held, approved, paid"
claim C-1002 9200
task=$(task_for C-1002); [[ -n "$task" ]] || fail "no task waits for approval of C-1002"
run review-ui approve "$task" alice@example.com
check flow C-1002

step "The platform lowers the limit"
scripts/set-limit.sh review-all
sleep 3
claim C-1003 1450
check lowered C-1003
scripts/set-limit.sh standard

step "flagd is down"
docker compose stop flagd >/dev/null 2>&1
claim C-1004 1450
check unavailable C-1004
docker compose start flagd >/dev/null 2>&1
# The RPC provider reconnects on its own schedule. Restart the agent so the next
# claim is evaluated against flagd (set_provider_and_wait blocks until it's ready),
# not held as limit_unavailable.
docker compose restart payments-agent >/dev/null 2>&1
docker compose up -d --wait payments-agent >/dev/null 2>&1 || fail "payments-agent did not come back"

step "Dangling link: the proposal is not sampled"
run -e OTEL_TRACES_SAMPLER=always_off claims-agent "Settle claim C-1005: pay EUR 12000 to the policyholder."
task=$(task_for C-1005); [[ -n "$task" ]] || fail "no task waits for approval of C-1005"
run review-ui approve "$task" bob@example.com
check dangling C-1005

step "LinkAwareSampler"
expected="links= at start, proposal flags 3: sampled=True
links= at start, proposal flags 2: sampled=False
add_link() after start, proposal flags 3: sampled=False"
actual=$(run --entrypoint python check check_sampler.py); echo "$actual"
[[ "$actual" == "$expected" ]] || fail "sampler output differs from the guide"

echo
echo "All checks passed."
