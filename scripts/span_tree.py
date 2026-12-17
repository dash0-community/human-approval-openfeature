"""Prints the spans in an OTLP JSON file (the Collector's file exporter) as trees."""

import json
import sys
from collections import defaultdict

KIND = {1: "INTERNAL", 2: "SERVER", 3: "CLIENT", 4: "PRODUCER", 5: "CONSUMER"}
SHOWN = ("hitl.", "user.id", "a2a.", "gen_ai.agent.name", "gen_ai.conversation.id", "gen_ai.operation.name", "gen_ai.tool.name")


def value(v):
    if "arrayValue" in v:
        return [value(x) for x in v["arrayValue"].get("values", [])]
    return next(iter(v.values()), None)


def load(path):
    spans = []
    for line in open(path):
        for rs in json.loads(line).get("resourceSpans", []):
            res = {a["key"]: value(a["value"]) for a in rs["resource"].get("attributes", [])}
            for ss in rs.get("scopeSpans", []):
                for s in ss.get("spans", []):
                    spans.append({
                        "service": res.get("service.name"),
                        "scope": ss.get("scope", {}).get("name"),
                        "name": s["name"],
                        "kind": KIND.get(s.get("kind"), "UNSPECIFIED"),
                        "id": s["spanId"],
                        "parent": s.get("parentSpanId", ""),
                        "trace": s["traceId"],
                        "attributes": {a["key"]: value(a["value"]) for a in s.get("attributes", [])},
                    })
    return spans


def main(path, verbose=False):
    spans = load(path)
    ids = {s["id"] for s in spans}
    children = defaultdict(list)
    for s in spans:
        children[s["parent"]].append(s)

    def show(s, depth):
        attrs = {k: v for k, v in s["attributes"].items() if k.startswith(SHOWN)} if verbose else {}
        print(f"{'  ' * depth}{s['name']}  {s['kind']}  {s['service']}  {json.dumps(attrs) if attrs else ''}".rstrip())
        for c in children[s["id"]]:
            show(c, depth + 1)

    print(f"{len(spans)} spans in {len({s['trace'] for s in spans})} trace(s)")
    for s in spans:
        if s["parent"] not in ids:
            show(s, 0)


if __name__ == "__main__":
    main(sys.argv[1], "-v" in sys.argv)
