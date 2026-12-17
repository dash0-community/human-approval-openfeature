from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import Link, SpanContext, TraceFlags

from link_aware_sampler import LinkAwareSampler

provider = TracerProvider(sampler=ParentBased(root=LinkAwareSampler(TraceIdRatioBased(0.01))))
tracer = provider.get_tracer("check")


def proposal(flags: int) -> SpanContext:
    return SpanContext(trace_id=0x33AD19606E1265089F091C554D278719, span_id=0x6F6704FD8E1A5EBF,
                       is_remote=True, trace_flags=TraceFlags(flags))


for flags in (3, 2):
    with tracer.start_as_current_span("approve payment", links=[Link(proposal(flags))]) as span:
        print(f"links= at start, proposal flags {flags}: sampled={span.get_span_context().trace_flags.sampled}")

with tracer.start_as_current_span("approve payment") as span:
    span.add_link(proposal(3))
    print(f"add_link() after start, proposal flags 3: sampled={span.get_span_context().trace_flags.sampled}")
