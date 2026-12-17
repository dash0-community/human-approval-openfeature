"""review_ui: the person in the loop. Lists the payments that wait for approval,
and approves or rejects one by answering its A2A task.

    review_ui.py pending
    review_ui.py approve <task-id> <reviewer>
    review_ui.py reject <task-id> <reviewer>
"""

import asyncio
import os
import sys
import time
import uuid

from a2a.client import create_client
from a2a.types import GetTaskRequest, ListTasksRequest, Message, Role, SendMessageRequest, TaskState
from google.adk.a2a.converters.part_converter import convert_genai_part_to_a2a_part
from google.genai import types
from google.protobuf.json_format import MessageToDict
from opentelemetry import trace
from opentelemetry.trace import Link

import telemetry

provider = telemetry.setup("review-ui")
tracer = trace.get_tracer("review-ui")

PAYMENTS_AGENT_URL = os.getenv("PAYMENTS_AGENT_URL", "http://payments-agent:8001")


def confirmation_request(task) -> dict | None:
    """The tool confirmation the payments agent is waiting for, if any."""
    if task.status.state != TaskState.TASK_STATE_INPUT_REQUIRED:
        return None
    for part in MessageToDict(task.status.message).get("parts", []):
        data = part.get("data", {})
        if data.get("name") == "adk_request_confirmation":
            return {"call_id": data["id"], **data["args"]["toolConfirmation"]}
    return None


async def pending() -> None:
    client = await create_client(PAYMENTS_AGENT_URL)
    response = await client.list_tasks(ListTasksRequest(status=TaskState.TASK_STATE_INPUT_REQUIRED))
    for task in response.tasks:
        if request := confirmation_request(task):
            print(f"{task.id}  {request['hint']}")


async def decide(task_id: str, reviewer: str, approved: bool) -> None:
    client = await create_client(PAYMENTS_AGENT_URL)
    task = await client.get_task(GetTaskRequest(id=task_id))
    request = confirmation_request(task)
    if request is None:
        sys.exit(f"{task_id} is not waiting for approval")
    payload = request["payload"]
    held_for = time.time() - task.status.timestamp.ToSeconds()

    # A new root span: the reviewer's decision starts its own trace, linked
    # to the span that held the payment.
    proposal = Link(telemetry.span_context(payload["proposal"]), {"hitl.link.type": "proposal"})
    with tracer.start_as_current_span("approve payment" if approved else "reject payment", links=[proposal]) as span:
        span.set_attributes({
            "hitl.request.id": payload["request_id"],
            "hitl.claim.id": payload["claim_id"],
            "user.id": reviewer,
            "hitl.wait.duration": round(held_for, 3),
            "hitl.outcome": "approved" if approved else "rejected",
        })
        # Answer the confirmation. ADK then runs pay_claim again, in this trace.
        answer = types.Part(function_response=types.FunctionResponse(
            id=request["call_id"],
            name="adk_request_confirmation",
            response={"confirmed": approved, "payload": {**payload, "reviewer": reviewer}},
        ))
        message = Message(
            message_id=str(uuid.uuid4()),
            task_id=task.id,
            context_id=task.context_id,
            role=Role.ROLE_USER,
            parts=[convert_genai_part_to_a2a_part(answer)],
        )
        print(f"{payload['request_id']}: {'approved' if approved else 'rejected'} by {reviewer}")
        async for response in client.send_message(SendMessageRequest(message=message)):
            for part in MessageToDict(response).get("artifactUpdate", {}).get("artifact", {}).get("parts", []):
                print(f"payments_agent: {part.get('text', '')}")


if __name__ == "__main__":
    command, *args = sys.argv[1:] or ["pending"]
    try:
        if command == "pending":
            asyncio.run(pending())
        else:
            asyncio.run(decide(args[0], args[1], approved=command == "approve"))
    finally:
        provider.shutdown()
