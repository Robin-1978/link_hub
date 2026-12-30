# Link Node 0.24.1

- Aligns Codex follow-up input with the native active-turn `turn/steer` boundary.
- Falls back to `thread/queue/add` when the active turn has no readable turn ID.
- Sends OpenCode v2 active prompts with `delivery: "steer"` and idle prompts with
  `delivery: "queue"`.
- Keeps model and reasoning changes restricted to a new idle turn.
- Adds App timeline coordination, attachment service boundaries and project
  read coalescing used by the 0.0.75 Android client.

Validation completed with the repository virtual environment.

```text
ruff check link_node tests
python scripts/generate_protocol.py --check
pytest -q
248 passed, 1 skipped
```
