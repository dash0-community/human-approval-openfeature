"""Propose, hold, approve, execute: one trace per step, tied together by span links.

The approval limit is not in this file. The platform team owns it as the
OpenFeature flag `payment-approval-limit`, served by flagd, and the agent asks
for it before every payment.
"""

import sqlite3
import sys
import time
import uuid

from openfeature import api
from openfeature.client import OpenFeatureClient
from openfeature.contrib.hook.opentelemetry import TracingHook
from openfeature.contrib.provider.flagd import FlagdProvider
from openfeature.contrib.provider.flagd.config import ResolverType
from openfeature.evaluation_context import EvaluationContext
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Link, SpanContext, TraceFlags

AGENT = "payments-agent"
CURRENCY = "EUR"
DB = "held_actions.db"
LIMIT_FLAG = "payment-approval-limit"
FAIL_CLOSED_LIMIT = 0  # if the flag can't be read, every payment waits for a person


def tracer_for(service_name: str) -> trace.Tracer:
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    return trace.get_tracer("human-approval")


def flag_client() -> OpenFeatureClient:
    """An OpenFeature client backed by flagd, with evaluations recorded on the current span."""
    try:
        api.set_provider_and_wait(FlagdProvider(resolver_type=ResolverType.RPC, deadline_ms=1000))
    except Exception:  # flagd is unreachable: every evaluation returns its default value
        pass
    api.add_hooks([TracingHook()])
    return api.get_client()


def approval_limit(flags: OpenFeatureClient) -> tuple[int, str]:
    """This agent's limit, and the hold reason to record if a payment is over it."""
    context = EvaluationContext(targeting_key=AGENT, attributes={"agent": AGENT})
    details = flags.get_integer_details(LIMIT_FLAG, FAIL_CLOSED_LIMIT, context)
    if details.error_code is not None:
        return FAIL_CLOSED_LIMIT, "limit_unavailable"
    return details.value, "amount_over_limit"


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS held_actions (
        id TEXT PRIMARY KEY, amount INTEGER, status TEXT, held_at REAL,
        proposal_trace_id TEXT, proposal_span_id TEXT, proposal_trace_flags INTEGER,
        approval_trace_id TEXT, approval_span_id TEXT, approval_trace_flags INTEGER,
        reviewer TEXT)""")
    return conn


def stored(ctx: SpanContext) -> tuple[str, str, int]:
    """The parts of a SpanContext worth keeping on the record."""
    return format(ctx.trace_id, "032x"), format(ctx.span_id, "016x"), int(ctx.trace_flags)


def link_from(trace_id: str, span_id: str, trace_flags: int, link_type: str) -> Link:
    ctx = SpanContext(
        trace_id=int(trace_id, 16),
        span_id=int(span_id, 16),
        is_remote=True,
        trace_flags=TraceFlags(trace_flags),
    )
    return Link(ctx, attributes={"hitl.link.type": link_type})


def propose(amount: int) -> None:
    tracer = tracer_for(AGENT)
    flags = flag_client()
    # The agent's tool call, named and attributed per the GenAI semantic conventions.
    with tracer.start_as_current_span("execute_tool propose_payment") as span:
        request_id = uuid.uuid4().hex[:8]
        span.set_attribute("gen_ai.operation.name", "execute_tool")
        span.set_attribute("gen_ai.tool.name", "propose_payment")
        span.set_attribute("gen_ai.agent.name", AGENT)
        span.set_attribute("hitl.request.id", request_id)
        span.set_attribute("hitl.payment.amount", amount)
        span.set_attribute("hitl.payment.currency", CURRENCY)
        limit, hold_reason = approval_limit(flags)  # TracingHook adds the evaluation to this span
        span.set_attribute("hitl.approval.limit", limit)
        if amount <= limit:
            span.set_attribute("hitl.outcome", "auto_approved")
            print(f"{request_id}: {CURRENCY} {amount} is within the limit of {limit}, paid without review")
            return
        span.set_attribute("hitl.outcome", "held")
        span.set_attribute("hitl.hold.reason", hold_reason)
        with db() as conn:
            conn.execute(
                "INSERT INTO held_actions (id, amount, status, held_at, proposal_trace_id,"
                " proposal_span_id, proposal_trace_flags) VALUES (?, ?, 'held', ?, ?, ?, ?)",
                (request_id, amount, time.time(), *stored(span.get_span_context())),
            )
        if hold_reason == "limit_unavailable":
            print(f"{request_id}: no approval limit from flagd, {CURRENCY} {amount} held for review")
        else:
            print(f"{request_id}: {CURRENCY} {amount} is over the limit of {limit}, held for review")


def approve(request_id: str, reviewer: str) -> None:
    tracer = tracer_for("review-ui")
    with db() as conn:
        row = conn.execute("SELECT * FROM held_actions WHERE id = ?", (request_id,)).fetchone()
    proposal = link_from(row["proposal_trace_id"], row["proposal_span_id"],
                         row["proposal_trace_flags"], "proposal")
    # A new root span: the reviewer's click starts its own trace.
    with tracer.start_as_current_span("approve payment", links=[proposal]) as span:
        span.set_attribute("hitl.request.id", request_id)
        span.set_attribute("user.id", reviewer)
        span.set_attribute("hitl.wait.duration", round(time.time() - row["held_at"], 3))
        span.set_attribute("hitl.outcome", "approved")
        with db() as conn:
            conn.execute(
                "UPDATE held_actions SET status = 'approved', reviewer = ?, approval_trace_id = ?,"
                " approval_span_id = ?, approval_trace_flags = ? WHERE id = ?",
                (reviewer, *stored(span.get_span_context()), request_id),
            )
    print(f"{request_id}: approved by {reviewer}")


def execute(request_id: str) -> None:
    tracer = tracer_for("payments-executor")
    with db() as conn:
        row = conn.execute("SELECT * FROM held_actions WHERE id = ?", (request_id,)).fetchone()
    links = [
        link_from(row["proposal_trace_id"], row["proposal_span_id"],
                  row["proposal_trace_flags"], "proposal"),
        link_from(row["approval_trace_id"], row["approval_span_id"],
                  row["approval_trace_flags"], "approval"),
    ]
    with tracer.start_as_current_span("execute payment", links=links) as span:
        span.set_attribute("hitl.request.id", request_id)
        span.set_attribute("hitl.payment.amount", row["amount"])
        span.set_attribute("hitl.payment.currency", CURRENCY)
        with db() as conn:
            conn.execute("UPDATE held_actions SET status = 'executed' WHERE id = ?", (request_id,))
    print(f"{request_id}: executed")


if __name__ == "__main__":
    command, *args = sys.argv[1:]
    try:
        {"propose": lambda: propose(int(args[0])),
         "approve": lambda: approve(args[0], args[1]),
         "execute": lambda: execute(args[0])}[command]()
    finally:
        trace.get_tracer_provider().shutdown()
        api.shutdown()
