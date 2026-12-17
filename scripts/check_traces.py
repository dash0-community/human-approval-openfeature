"""Assert on the spans the Collector wrote to /outputs/traces.jsonl.

Usage:
  check_traces.py auto <claim-id>          paid without review, flag said 6000
  check_traces.py flow <claim-id>          held, approved by alice, paid in the approval's trace
  check_traces.py lowered <claim-id>       held after the platform lowered the limit
  check_traces.py unavailable <claim-id>   held because flagd was down
  check_traces.py dangling <claim-id>      approved, but the proposal trace was not sampled

Exits non-zero on the first mismatch.
"""

import json
import sys

TRACES = "/outputs/traces.jsonl"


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


def find(spans: list[dict], claim: str, name: str, **where) -> list[dict]:
    return [s for s in spans if s["name"] == name and s["attrs"].get("hitl.claim.id") == claim
            and all(s["attrs"].get(k) == v for k, v in where.items())]


def one(found: list[dict], what: str) -> dict:
    if len(found) != 1:
        fail(f"expected exactly one {what}, found {len(found)}")
    return found[0]


def a2a_server_span(spans: list[dict], trace_id: str) -> dict:
    return one([s for s in spans if s["trace_id"] == trace_id and s["service"] == "payments-agent"
                and s["name"] == "SendStreamingMessage"], f"A2A server span in trace {trace_id}")


def check_proposal(spans, claim, amount, limit, outcome, hold_reason, variant, reason) -> dict:
    s = one(find(spans, claim, "execute_tool pay_claim", **{"hitl.outcome": outcome}), f"{outcome} pay_claim span")
    a = s["attrs"]
    expect(s["service"] == "payments-agent", "the tool span is from payments-agent")
    expect(a.get("gen_ai.tool.name") == "pay_claim", "gen_ai.tool.name is pay_claim")
    expect(a.get("hitl.payment.amount") == amount, f"hitl.payment.amount is {amount}")
    expect(a.get("hitl.approval.limit") == limit, f"hitl.approval.limit is {limit}")
    expect(a.get("hitl.hold.reason") == hold_reason, f"hitl.hold.reason is {hold_reason}")
    events = dict(s["events"])
    expect("feature_flag.evaluation" in events, "the span has a feature_flag.evaluation event")
    e = events["feature_flag.evaluation"]
    expect(e.get("feature_flag.key") == "payment-approval-limit", "the event names payment-approval-limit")
    expect(e.get("feature_flag.result.variant") == variant, f"the variant is {variant}")
    expect(e.get("feature_flag.result.reason") == reason, f"the reason is {reason}")
    if reason == "error":
        expect(bool(e.get("error.type")), "the event carries error.type")
        expect("exception" in events, "the span has an exception event")
    server = a2a_server_span(spans, s["trace_id"])
    expect(bool(server["attrs"].get("a2a.task.id")), "the trace has the A2A server span with a2a.task.id")
    client = [c for c in spans if c["trace_id"] == s["trace_id"] and c["service"] == "claims-agent"
              and c["name"] == "SendStreamingMessage"]
    expect(len(client) == 1, "claims-agent's A2A client span is in the same trace")
    return s


def main() -> None:
    mode, claim = sys.argv[1], sys.argv[2]
    spans = load()
    if mode == "auto":
        check_proposal(spans, claim, 1450, 6000, "auto_approved", None, "standard", "targeting_match")
    elif mode == "lowered":
        check_proposal(spans, claim, 1450, 0, "held", "amount_over_limit", "review-all", "targeting_match")
    elif mode == "unavailable":
        check_proposal(spans, claim, 1450, 0, "held", "limit_unavailable", None, "error")
    elif mode == "flow":
        held = check_proposal(spans, claim, 9200, 6000, "held", "amount_over_limit", "standard", "targeting_match")
        task_id = a2a_server_span(spans, held["trace_id"])["attrs"]["a2a.task.id"]
        approval = one(find(spans, claim, "approve payment"), "approve payment span")
        expect(approval["service"] == "review-ui", "the approval span is from review-ui")
        expect(approval["parent"] == "", "the approval span is a root span")
        expect(approval["trace_id"] != held["trace_id"], "the approval is a separate trace")
        expect(approval["attrs"].get("user.id") == "alice@example.com", "user.id is alice@example.com")
        expect(approval["links"] == [(held["trace_id"], held["span_id"], "proposal")],
               "the approval links to the held span with hitl.link.type=proposal")
        resumed = a2a_server_span(spans, approval["trace_id"])
        expect(resumed["attrs"].get("a2a.task.id") == task_id, "the approval resumes the same A2A task")
        paid = one(find(spans, claim, "execute_tool pay_claim", **{"hitl.outcome": "executed"}), "executed pay_claim span")
        expect(paid["trace_id"] == approval["trace_id"], "the payment runs in the approval's trace")
        expect(paid["links"] == [(held["trace_id"], held["span_id"], "proposal")],
               "the payment links to the held span with hitl.link.type=proposal")
    elif mode == "dangling":
        expect(not find(spans, claim, "execute_tool pay_claim", **{"hitl.outcome": "held"}), "the held span was not exported")
        approval = one(find(spans, claim, "approve payment"), "approve payment span")
        (trace_id, _, _), = approval["links"]
        expect(all(s["trace_id"] != trace_id for s in spans), "the approval's link points at a trace that never arrived")
    else:
        fail(f"unknown mode {mode}")


if __name__ == "__main__":
    main()
