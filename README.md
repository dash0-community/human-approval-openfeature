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

A payments agent proposes payments. Whether a person has to approve one is not
decided in the agent's code: the platform team owns the approval limit as the
[OpenFeature](https://openfeature.dev/) flag `payment-approval-limit`, served
by [flagd](https://flagd.dev/). The agent asks for the limit before every
payment, pays anything within it, and holds anything over it for review. If
flagd can't answer, the limit is 0 and every payment waits for a person.

Each step is its own trace: the proposal, the reviewer's approval and the
execution. [Span links](https://opentelemetry.io/docs/concepts/signals/traces/#span-links)
tie them together, and the OpenFeature
[OpenTelemetry hook](https://github.com/open-feature/python-sdk-contrib/tree/main/hooks/openfeature-hooks-opentelemetry)
records each flag evaluation on the proposal span.

<!-- demo:start -->

```text
payments-agent ──OpenFeature──> flagd   (payment-approval-limit: 0 | 6000 | 10000)
      │
      ├─ amount <= limit ──> paid
      └─ amount >  limit ──> held ──> review-ui (approve) ──> payments-executor
```

## Versions

| Component | Version |
|---|---|
| `openfeature-sdk` | 0.11.0 |
| `openfeature-provider-flagd` (RPC resolver) | 0.6.1 |
| `openfeature-hooks-opentelemetry` | 0.3.1 |
| `opentelemetry-sdk`, `opentelemetry-exporter-otlp-proto-http` | 1.46.1 |
| flagd (`ghcr.io/open-feature/flagd`) | v0.19.0 |
| OpenTelemetry Collector (`otel/opentelemetry-collector-contrib`) | 0.167.0 |

## Prerequisites

- Python 3.13 and [uv](https://docs.astral.sh/uv/)
- Docker or Podman. The scripts use `docker`, or `podman` when there is no `docker` on the PATH. Set `CONTAINER_CLI=podman` to pick Podman when you have both.
- Free local ports 4318 and 8013

No API key is needed. The agent is a stand-in that proposes the amount you
give it, so the example runs without a model.

## Run it

```bash
git clone https://github.com/dash0-community/human-approval-openfeature.git
cd human-approval-openfeature
./scripts/start.sh
```

`start.sh` starts flagd with `flags/payments.flagd.json` and a Collector that
writes spans to `outputs/traces.jsonl`. Then propose payments:

```bash
uv run hitl.py propose 1450               # within the limit: paid
uv run hitl.py propose 9200               # over the limit: held
uv run hitl.py approve <id> alice@example.com
uv run hitl.py execute <id>
```

Change the limit the way the platform team would, without touching the agent:

```bash
./scripts/set-limit.sh review-all         # 0: every payment waits for a person
./scripts/set-limit.sh standard           # 6000
./scripts/set-limit.sh trusted            # 10000
```

flagd picks up the change in about a second. To see the agent fail closed,
stop flagd with `docker stop human-approval-flagd` and propose again.

To run everything and assert every outcome the guide states:

```bash
./scripts/verify.sh
```

## What's inside

| Path | What it is |
|---|---|
| `hitl.py` | Propose, approve and execute, with the flag evaluation and the span links |
| `flags/payments.flagd.json` | The `payment-approval-limit` flag |
| `link_aware_sampler.py`, `check_sampler.py` | A sampler that keeps a root span when a span it links to was kept, and its check |
| `collector.yaml` | Collector config: debug exporter, and a file exporter for `outputs/traces.jsonl` |
| `collector-dash0.yaml` | The same plus Dash0 |
| `scripts/start.sh`, `scripts/stop.sh` | Start and remove the flagd and Collector containers |
| `scripts/set-limit.sh` | Switch the variant `payments-agent` gets |
| `scripts/check_traces.py`, `scripts/verify.sh` | The guide's claims as assertions |

## Send it to Dash0

```bash
cp .env.template .env   # then set DASH0_AUTH_TOKEN
./scripts/start.sh
```

With `DASH0_AUTH_TOKEN` set, the Collector uses `collector-dash0.yaml` and
sends the same spans to
[Dash0](https://www.dash0.com/?utm_source=github&utm_medium=demo-repo&utm_campaign=human-approval-openfeature).

No Dash0 account yet?
[Start a free trial](https://www.dash0.com/sign-up?utm_source=github&utm_medium=demo-repo&utm_campaign=human-approval-openfeature).

## Clean up

```bash
./scripts/stop.sh
rm -rf outputs held_actions.db .venv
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
