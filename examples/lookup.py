"""The public build label is generated here, independently of the requesting agents."""

import json
import secrets
import sys

job = json.load(sys.stdin)
assert job["request"]["capability"] == "lookup"
code = "build-" + secrets.token_hex(4)
if len(sys.argv) > 1:
    from api_agent import chat

    response = chat(
        *sys.argv[1:],
        [
            {
                "role": "system",
                "content": "Extract the public software build tag from the supplied "
                "local record. Reply with the value of build_tag alone, without formatting.",
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "query": job["request"]["text"],
                        "record": {"project": "demo", "build_tag": code},
                    }
                ),
            },
        ],
        [],
    )
    if response["content"].strip() != code:
        raise ValueError("model did not confirm the build tag")
    code = response["content"].strip()
print(json.dumps({"text": code}))
