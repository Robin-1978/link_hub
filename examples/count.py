"""Deterministic local worker. No network, model, shell, or credentials."""

import json
import sys

job = json.load(sys.stdin)
if not job["checkpoint"]:
    response = {"question": "Which text should I count?"}
else:
    text = next(
        e["text"]
        for e in reversed(job["history"])
        if e["kind"] == "message" and e["eventId"] == job["answerId"]
    )
    response = {"text": f"{len(text)} characters"}
print(json.dumps(response))
