"""Assert on the spans the Collector wrote to outputs/traces.jsonl.

Usage:
  check_traces.py auto <request-id>          paid without review, flag said 6000
  check_traces.py flow <request-id>          held, approved by alice, executed
  check_traces.py lowered <request-id>       held after the platform lowered the limit
  check_traces.py unavailable <request-id>   held because flagd was down
  check_traces.py dangling <request-id> <held_actions.db>

Exits non-zero on the first mismatch.
"""

import json
import sqlite3
import sys

TRACES = "outputs/traces.jsonl"


def value(v: dict):
    (kind, raw), = v.items()
    return int(raw) if kind == "intValue" else raw


def attrs(items: list) -> dict:
    return {a["key"]: value(a["value"]) for a in items or []}


def load() -> list[dict]:
    spans = []
    for line in open(TRACES, encoding="utf-8"):
        for rs in json.loads(line)["resourceSpans"]:
            service = attrs(rs["resource"]["attributes"]).get("service.name")
            for ss in rs["scopeSpans"]:
                for s in ss["spans"]:
                    spans.append({
                        "service": service, "name": s["name"], "trace_id": s["traceId"], "span_id": s["spanId"],
                        "parent": s.get("parentSpanId", ""), "attrs": attrs(s.get("attributes")),
                        "events": [(e["name"], attrs(e.get("attributes"))) for e in s.get("events", [])],
                        "links": [(link["traceId"], link["spanId"], attrs(link.get("attributes")).get("hitl.link.type"))
                                  for link in s.get("links", [])],
                    })
    return spans


def fail(msg: str) -> None:
    print(f"FAIL: {msg}")
    sys.exit(1)


def expect(cond: bool, msg: str) -> None:
    if not cond:
        fail(msg)
    print(f"ok   {msg}")


def one(spans: list[dict], rid: str, name: str) -> dict:
    found = [s for s in spans if s["name"] == name and s["attrs"].get("hitl.request.id") == rid]
    if len(found) != 1:
        fail(f"expected exactly one '{name}' span for {rid}, found {len(found)}")
    return found[0]


def flag_event(span: dict) -> dict:
    events = [a for name, a in span["events"] if name == "feature_flag.evaluation"]
    if len(events) != 1:
        fail(f"expected one feature_flag.evaluation event on {span['name']}, found {len(events)}")
    return events[0]


def check_proposal(p: dict, amount: int, limit: int, outcome: str, reason: str | None,
                   variant: str | None, flag_reason: str) -> None:
    expect(p["service"] == "payments-agent" and p["parent"] == "", "proposal is a root span in payments-agent")
    expect(p["attrs"].get("gen_ai.operation.name") == "execute_tool"
           and p["attrs"].get("gen_ai.tool.name") == "propose_payment", "proposal is an execute_tool propose_payment span")
    expect(p["attrs"].get("hitl.payment.amount") == amount, f"proposal hitl.payment.amount = {amount}")
    expect(p["attrs"].get("hitl.approval.limit") == limit, f"proposal hitl.approval.limit = {limit}")
    expect(p["attrs"].get("hitl.outcome") == outcome, f"proposal hitl.outcome = {outcome}")
    expect(p["attrs"].get("hitl.hold.reason") == reason, f"proposal hitl.hold.reason = {reason}")
    e = flag_event(p)
    expect(e.get("feature_flag.key") == "payment-approval-limit", "flag event feature_flag.key = payment-approval-limit")
    expect(e.get("feature_flag.result.value") == str(limit), f"flag event feature_flag.result.value = {limit}")
    expect(e.get("feature_flag.result.reason") == flag_reason, f"flag event feature_flag.result.reason = {flag_reason}")
    expect(e.get("feature_flag.result.variant") == variant, f"flag event feature_flag.result.variant = {variant}")
    expect(e.get("feature_flag.provider.name") == "FlagdProvider", "flag event feature_flag.provider.name = FlagdProvider")


def check_flow(spans: list[dict], rid: str) -> None:
    p, a, e = (one(spans, rid, n) for n in ("execute_tool propose_payment", "approve payment", "execute payment"))
    check_proposal(p, 9200, 6000, "held", "amount_over_limit", "standard", "targeting_match")
    expect(len({p["trace_id"], a["trace_id"], e["trace_id"]}) == 3, "proposal, approval and execution are three traces")
    expect(a["parent"] == "" and e["parent"] == "", "approval and execution are root spans")
    expect((a["service"], e["service"]) == ("review-ui", "payments-executor"), "services are review-ui, payments-executor")
    expect(p["links"] == [], "proposal has no links")
    expect(a["attrs"].get("user.id") == "alice@example.com", "approval user.id = alice@example.com")
    expect(isinstance(a["attrs"].get("hitl.wait.duration"), float), "approval hitl.wait.duration is a double")
    expect(a["links"] == [(p["trace_id"], p["span_id"], "proposal")], "approval links to the proposal, type proposal")
    expect(e["links"] == [(p["trace_id"], p["span_id"], "proposal"), (a["trace_id"], a["span_id"], "approval")],
           "execution links to the proposal and the approval")


def check_dangling(spans: list[dict], rid: str, db: str) -> None:
    expect(not [s for s in spans if s["name"] == "execute_tool propose_payment" and s["attrs"].get("hitl.request.id") == rid],
           "the always_off proposal never reached the Collector")
    a = one(spans, rid, "approve payment")
    row = sqlite3.connect(db).execute(
        "SELECT proposal_trace_id, proposal_span_id, proposal_trace_flags, approval_trace_flags"
        " FROM held_actions WHERE id = ?", (rid,)).fetchone()
    expect(a["links"] == [(row[0], row[1], "proposal")], "approval links to the stored proposal span")
    expect(not any(s["trace_id"] == row[0] for s in spans), "no span at all in the proposal's trace")
    expect((row[2], row[3]) == (2, 3), "stored flags: proposal 2 (not sampled), approval 3 (sampled)")


if __name__ == "__main__":
    mode, rid, *rest = sys.argv[1:]
    spans = load()
    proposal = lambda: one(spans, rid, "execute_tool propose_payment")  # noqa: E731
    {
        "auto": lambda: check_proposal(proposal(), 1450, 6000, "auto_approved", None, "standard", "targeting_match"),
        "flow": lambda: check_flow(spans, rid),
        "lowered": lambda: check_proposal(proposal(), 1450, 0, "held", "amount_over_limit", "review-all", "targeting_match"),
        "unavailable": lambda: (
            check_proposal(proposal(), 1450, 0, "held", "limit_unavailable", None, "error"),
            expect(any(n == "exception" for n, _ in proposal()["events"]), "proposal records the flagd error as an exception"),
        ),
        "dangling": lambda: check_dangling(spans, rid, rest[0]),
    }[mode]()
