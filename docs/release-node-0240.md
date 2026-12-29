# Link Node 0.24.0

- Fixed administrator sync hints so device, membership, management and Agent
  state changes trigger a snapshot when required.
- Centralized task lifecycle transitions and Work state projections.
- Split session-creation receipts from project-turn receipts and migrate old
  rows without replaying a request.
- Unified device, administrator and console revision sources.
- Reused one watched provider runtime per native project share. Generic ACP
  providers keep request-scoped connections because they have no native watch
  API.
- Removed unused Agent Card, A2A task wrapper, adapter capability metadata and
  the unused runner timeout setting. Legacy `runner.timeout` values are
  discarded at the config boundary so existing Node data starts normally.
- Added Store domain facades for events, tasks, synchronization and audit
  records while keeping the existing Store API.

Validation completed with the repository virtual environment.

```text
ruff check link_node tests
python scripts/generate_protocol.py --check
pytest -q
244 passed, 2 skipped
```
