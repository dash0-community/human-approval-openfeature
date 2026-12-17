#!/usr/bin/env bash
# Changes the payment-approval-limit variant that payments_agent gets:
# review-all (0), standard (6000) or trusted (10000). flagd picks up the
# change within a few seconds. Nothing in the agent restarts or redeploys.
set -euo pipefail
cd "$(dirname "$0")/.."
variant=${1:?usage: scripts/set-limit.sh review-all|standard|trusted}
python3 - "$variant" <<'PY'
import json, sys
path = "flags/payments.flagd.json"
flags = json.load(open(path))
flag = flags["flags"]["payment-approval-limit"]
if sys.argv[1] not in flag["variants"]:
    sys.exit(f"unknown variant {sys.argv[1]}: choose from {', '.join(flag['variants'])}")
flag["targeting"]["if"][1] = sys.argv[1]
with open(path, "w") as f:
    json.dump(flags, f, indent=2)
    f.write("\n")
print(f"payments_agent now gets {sys.argv[1]} ({flag['variants'][sys.argv[1]]})")
PY
