"""Deterministic local worker. No network, model, shell, or credentials."""

import json
import sys

job = json.load(sys.stdin)
if not job["checkpoint"]:
    response = {"question": "Which text should I count?"}
else:
    text = job["answer"]["text"]
    response = {"text": f"{len(text)} characters"}
print(json.dumps(response))
