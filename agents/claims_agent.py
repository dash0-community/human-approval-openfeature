"""claims_agent: settles insurance claims and hands payments to payments_agent over A2A."""

import asyncio
import os
import sys

import httpx
from a2a.client import A2ACardResolver
from google.adk.agents import LlmAgent
from google.adk.agents.remote_a2a_agent import RemoteA2aAgent
from google.adk.models.anthropic_llm import AnthropicLlm
from google.adk.runners import InMemoryRunner
from google.genai import types

import telemetry

provider = telemetry.setup("claims-agent")

PAYMENTS_AGENT_URL = os.getenv("PAYMENTS_AGENT_URL", "http://payments-agent:8001")



async def main(claim: str) -> None:
    # ADK fetches an Agent Card by URL only over https or from localhost. Between
    # containers the card comes over plain http, so fetch it here and pass it in.
    async with httpx.AsyncClient() as http:
        card = await A2ACardResolver(http, PAYMENTS_AGENT_URL).get_agent_card()
    payments_agent = RemoteA2aAgent(name="payments_agent", agent_card=card)
    claims_agent = LlmAgent(
        name="claims_agent",
        model=AnthropicLlm(model="claude-haiku-5-5", max_tokens=1024),
        description="Settles insurance claims.",
        instruction="Settle the claim you are given. Hand the payment to payments_agent.",
        sub_agents=[payments_agent],
    )
    runner = InMemoryRunner(agent=claims_agent, app_name="claims-agent")
    session = await runner.session_service.create_session(app_name="claims-agent", user_id="demo")
    message = types.Content(role="user", parts=[types.Part(text=claim)])
    answers = []
    async for event in runner.run_async(user_id="demo", session_id=session.id, new_message=message):
        if event.content and event.content.parts:
            text = "".join(part.text or "" for part in event.content.parts).strip()
            answer = f"{event.author}: {text}"
            if text and answer not in answers:  # ADK reports the remote agent's answer twice
                answers.append(answer)
                print(answer)
    provider.shutdown()


if __name__ == "__main__":
    asyncio.run(main(" ".join(sys.argv[1:])))
