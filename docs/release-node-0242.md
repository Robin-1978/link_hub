# Link Node 0.24.2

- Keeps Codex and OpenCode live entries in native provider order.
- Starts a fresh Codex live slice when a new user item arrives inside an
  active turn, so older temporary frames do not move after the new input.
- Removes App-side reordering that moved live activity around the previous
  final answer.

Validation completed with the repository virtual environment.

```text
python scripts/generate_protocol.py --check
pytest -q
```
