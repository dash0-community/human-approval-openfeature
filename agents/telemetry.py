"""OpenTelemetry setup shared by the agents and the review UI."""

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanContext
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator


def setup(service_name: str) -> TracerProvider:
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)

    # Outgoing HTTP spans, and the traceparent header on every request.
    HTTPXClientInstrumentor().instrument()

    # a2a-sdk's OpenTelemetry plugin. Register it before any A2A client or
    # request handler is created.
    from a2a import plugins
    from a2a.plugins.otel import OpenTelemetryPlugin

    plugins.set_global(plugins.sequential(OpenTelemetryPlugin()))
    return provider


def traceparent(span: trace.Span) -> str:
    """The W3C traceparent of a span, to keep with the work it started."""
    carrier: dict[str, str] = {}
    TraceContextTextMapPropagator().inject(carrier, trace.set_span_in_context(span))
    return carrier["traceparent"]


def span_context(value: str) -> SpanContext:
    """The span context in a traceparent string, to link to."""
    ctx = TraceContextTextMapPropagator().extract({"traceparent": value})
    return trace.get_current_span(ctx).get_span_context()
