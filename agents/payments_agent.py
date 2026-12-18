"""payments_agent: pays insurance claims, served over A2A on port 8001.

The approval limit is not in this file. The platform team owns it as the
OpenFeature flag payment-approval-limit, served by flagd, and pay_claim asks
for it before every payment. A payment over the limit waits for a person:
the tool requests a confirmation, and the A2A task stays in input-required
until a reviewer answers.
"""

import uuid

import uvicorn
from google.adk.a2a.utils.agent_to_a2a import to_a2a
from google.adk.agents import LlmAgent
from google.adk.models.anthropic_llm import AnthropicLlm
from google.adk.tools import ToolContext
from openfeature import api
from openfeature.contrib.hook.opentelemetry import TracingHook
from openfeature.contrib.provider.flagd import FlagdProvider
from openfeature.contrib.provider.flagd.config import ResolverType
from openfeature.evaluation_context import EvaluationContext
from opentelemetry import trace
from opentelemetry.instrumentation.asgi import OpenTelemetryMiddleware

import telemetry

telemetry.setup("payments-agent")

AGENT = "payments_agent"
CURRENCY = "EUR"
LIMIT_FLAG = "payment-approval-limit"
FAIL_CLOSED_LIMIT = 0  # if the flag can't be read, every payment waits for a person

# An OpenFeature client backed by flagd (FLAGD_HOST comes from the environment),
# with every evaluation recorded on the current span.
try:
    api.set_provider_and_wait(FlagdProvider(resolver_type=ResolverType.RPC, deadline_ms=1000))
except Exception:  # flagd is unreachable: every evaluation returns its default value
    pass
api.add_hooks([TracingHook()])
flags = api.get_client()


def approval_limit() -> tuple[int, str]:
    """This agent's limit, and the hold reason to record if a payment is over it."""
    context = EvaluationContext(targeting_key=AGENT, attributes={"agent": AGENT})
    details = flags.get_integer_details(LIMIT_FLAG, FAIL_CLOSED_LIMIT, context)
    if details.error_code is not None:
        return FAIL_CLOSED_LIMIT, "limit_unavailable"
    return details.value, "amount_over_limit"


def pay_claim(claim_id: str, amount: int, tool_context: ToolContext) -> dict:
    """Pays an insurance claim. Payments over this agent's approval limit wait
    for a person to approve them.

    Args:
      claim_id: The claim to pay, for example C-1042.
      amount: The amount to pay, in whole euros.
    """
    span = trace.get_current_span()  # ADK's execute_tool pay_claim span
    span.set_attributes({"hitl.claim.id": claim_id, "hitl.payment.amount": amount,
                         "hitl.payment.currency": CURRENCY})
    if amount < 1:
        # The model fills in amount, so check it before any limit applies.
        span.set_attribute("hitl.outcome", "refused")
        return {"status": "refused", "reason": "amount must be at least 1"}

    confirmation = tool_context.tool_confirmation
    if confirmation is None:
        # First call: ask the platform's flag for the limit.
        request_id = uuid.uuid4().hex[:8]
        span.set_attribute("hitl.request.id", request_id)
        limit, hold_reason = approval_limit()  # TracingHook adds the evaluation to this span
        span.set_attribute("hitl.approval.limit", limit)
        if amount <= limit:
            span.set_attribute("hitl.outcome", "auto_approved")
            return {"status": "paid", "request_id": request_id, "approval_limit": limit}
        span.set_attributes({"hitl.outcome": "held", "hitl.hold.reason": hold_reason})
        tool_context.request_confirmation(
            hint=f"{CURRENCY} {amount} for claim {claim_id} is over the approval limit of {limit}.",
            payload={"request_id": request_id, "claim_id": claim_id, "proposal": telemetry.traceparent(span)},
        )
        return {"status": "held", "request_id": request_id, "approval_limit": limit}

    # Second call: ADK runs the tool again with the reviewer's answer. This
    # span is in the reviewer's trace, so it links back to the proposal.
    request_id = confirmation.payload["request_id"]
    span.set_attribute("hitl.request.id", request_id)
    span.add_link(telemetry.span_context(confirmation.payload["proposal"]), {"hitl.link.type": "proposal"})
    if not confirmation.confirmed:
        span.set_attribute("hitl.outcome", "rejected")
        return {"status": "rejected", "request_id": request_id}
    span.set_attribute("hitl.outcome", "executed")
    return {"status": "paid", "request_id": request_id, "approved_by": confirmation.payload.get("reviewer")}


agent = LlmAgent(
    name=AGENT,
    model=AnthropicLlm(model="claude-haiku-5-5", max_tokens=1024),
    description="Pays approved insurance claims.",
    instruction=(
        "Pay the claim you are given with pay_claim, once. Then answer in one sentence: "
        "the claim, the amount and the status pay_claim returned."
    ),
    tools=[pay_claim],
)

# to_a2a serves the Agent Card at /.well-known/agent-card.json and A2A
# JSON-RPC at /. The middleware creates the HTTP server span that the plugin
# names and enriches.
app = OpenTelemetryMiddleware(
    to_a2a(agent, host="payments-agent", port=8001),
    exclude_spans=["receive", "send"],
)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8001)
