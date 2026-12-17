from opentelemetry.sdk.trace.sampling import Decision, Sampler, SamplingResult


class LinkAwareSampler(Sampler):
    """Keep a root span whenever a span it links to was kept; otherwise defer."""

    def __init__(self, fallback: Sampler):
        self._fallback = fallback

    def should_sample(self, parent_context, trace_id, name, kind=None,
                      attributes=None, links=None, trace_state=None):
        if any(link.context.trace_flags.sampled for link in links or ()):
            return SamplingResult(Decision.RECORD_AND_SAMPLE, attributes, trace_state)
        return self._fallback.should_sample(parent_context, trace_id, name, kind,
                                            attributes, links, trace_state)

    def get_description(self) -> str:
        return f"LinkAwareSampler{{{self._fallback.get_description()}}}"
