<p align="center">
  <a href="https://www.dash0.com/?utm_source=github&utm_medium=demo-repo&utm_campaign=human-approval-openfeature">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset=".github/assets/dash0-logo-dark.svg">
      <img alt="Dash0" src=".github/assets/dash0-logo-light.svg" height="32">
    </picture>
  </a>
</p>

# Human-in-the-loop AI agents with OpenFeature and span links

The companion project for Dash0's guide
[Human-in-the-Loop AI Agents with OpenFeature and Span Links](https://www.dash0.com/guides/human-in-the-loop-ai-agents-openfeature-span-links?utm_source=github&utm_medium=demo-repo&utm_campaign=human-approval-openfeature).

Two [Google ADK](https://google.github.io/adk-docs/) agents settle insurance
claims. `claims_agent` hands each payment to `payments_agent` over the
[Agent2Agent protocol (A2A)](https://a2a-protocol.org/latest/specification/).
Whether a person has to approve a payment isn't decided in the agent's code:
the platform team owns the approval limit as the
[OpenFeature](https://openfeature.dev/) flag `payment-approval-limit`, served
by [flagd](https://flagd.dev/). `payments_agent` asks for the limit before
every payment. Anything over it waits for a person through ADK's tool
confirmation, which keeps the A2A task in `input-required` until a reviewer
answers. If flagd can't answer, the limit is 0 and every payment waits.

The OpenFeature
[OpenTelemetry hook](https://github.com/open-feature/python-sdk-contrib/tree/main/hooks/openfeature-hooks-opentelemetry)
records each flag evaluation on ADK's tool span, a2a-sdk's
[OpenTelemetry plugin](https://github.com/a2aproject/a2a-python/tree/main/src/a2a/plugins/otel)
traces the A2A calls, and
[span links](https://opentelemetry.io/docs/concepts/signals/traces/#span-links)
tie the reviewer's trace back to the trace that held the payment.

<!-- demo:start -->

```text
claims_agent --A2A--> payments_agent --OpenFeature--> flagd (payment-approval-limit)
                           |
                           +-- within the limit: paid
                           +-- over the limit: task input-required
                                     ^
review_ui (a person) --A2A-----------+  approve: ADK runs pay_claim again, paid
```

## Versions

| Component | Version |
|---|---|
| `google-adk` | 2.16.1 |
| `a2a-sdk` (`http-server` and `telemetry` extras) | 1.4.1 |
| `anthropic` | 2.21.0 |
| `openfeature-sdk` | 0.11.0 |
| `openfeature-provider-flagd` (RPC resolver) | 0.6.1 |
| `openfeature-hooks-opentelemetry` | 0.3.1 |
| `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-grpc` | 1.45.2 |
| flagd (`ghcr.io/open-feature/flagd`) | v0.19.0 |
| OpenTelemetry Collector (`otel/opentelemetry-collector-contrib`) | 0.167.0 |
| Model | `claude-haiku-5-5` |

## Prerequisites

- Docker with Docker Compose
- An [Anthropic API key](https://console.anthropic.com/) (required: both agents run on `claude-haiku-5-5`)
- Python 3, for `scripts/set-limit.sh`
- Free local port 8001

## Run it

```bash
git clone https://github.com/dash0-community/human-approval-openfeature.git
cd human-approval-openfeature
cp .env.template .env   # then set ANTHROPIC_API_KEY
docker compose up -d --build --wait
```

That starts flagd, the Collector and `payments_agent`. Hand a claim to the
claims agent:

```bash
docker compose run --rm claims-agent "Settle claim C-1042: pay EUR 9200 to the policyholder."
```

List what waits for a person, and approve it as a reviewer:

```bash
docker compose run --rm review-ui pending
docker compose run --rm review-ui approve <task-id> alice@example.com
```

Change the limit the way the platform team would, without touching the agents:

```bash
./scripts/set-limit.sh review-all   # 0: every payment waits for a person
./scripts/set-limit.sh standard     # 6000
./scripts/set-limit.sh trusted      # 10000
```

flagd picks up the change in about a second. To see the agent fail closed,
run `docker compose stop flagd`, and pass `--no-deps` to `docker compose run`
so it doesn't start flagd again.

The Collector prints every span (`docker compose logs otel-collector`) and
writes them to `/outputs/traces.jsonl` in the `outputs` volume. To print them
as trees:

```bash
docker compose run --rm --entrypoint python check /app/scripts/span_tree.py /outputs/traces.jsonl
```

To run every scenario in the guide and assert its outcome:

```bash
./scripts/verify.sh
```

## What's inside

| Path | What it is |
|---|---|
| `agents/payments_agent.py` | The A2A agent with the `pay_claim` tool: the flag evaluation, the tool confirmation and the span link |
| `agents/claims_agent.py` | The agent that hands payments to `payments_agent` over A2A |
| `agents/review_ui.py` | The person in the loop: lists waiting tasks and approves or rejects them over A2A |
| `agents/telemetry.py` | OpenTelemetry setup, a2a-sdk's plugin, and `traceparent` helpers |
| `agents/link_aware_sampler.py`, `agents/check_sampler.py` | A sampler that keeps a root span when a span it links to was kept, and its check |
| `flags/payments.flagd.json` | The `payment-approval-limit` flag |
| `compose.yaml`, `Dockerfile` | The stack |
| `collector.yaml`, `collector-dash0.yaml` | Collector configs, without and with Dash0 |
| `scripts/set-limit.sh` | Switch the variant `payments_agent` gets |
| `scripts/check_traces.py`, `scripts/verify.sh` | The guide's claims as assertions |

## Send it to Dash0

Set `DASH0_AUTH_TOKEN`, `DASH0_DATASET` and `DASH0_ENDPOINT_OTLP_GRPC` in
`.env` and run `docker compose up -d --wait` again. The Collector then uses
`collector-dash0.yaml` and sends the same spans to
[Dash0](https://www.dash0.com/?utm_source=github&utm_medium=demo-repo&utm_campaign=human-approval-openfeature).

No Dash0 account yet?
[Start a free trial](https://www.dash0.com/sign-up?utm_source=github&utm_medium=demo-repo&utm_campaign=human-approval-openfeature).

## Clean up

```bash
docker compose down -v
```

<!-- demo:end -->

## About Dash0

[Dash0](https://www.dash0.com/?utm_source=github&utm_medium=demo-repo&utm_campaign=human-approval-openfeature)
is OpenTelemetry-native observability that closes the loop between the code
you ship and how it runs in production. You see logs, metrics and traces
together, find what broke and why, and take the fix back to your code, all
from the same signals.

Find more hands-on guides at
[dash0.com/guides](https://www.dash0.com/guides?utm_source=github&utm_medium=demo-repo&utm_campaign=human-approval-openfeature).

## License

Apache-2.0. See [LICENSE](LICENSE).
