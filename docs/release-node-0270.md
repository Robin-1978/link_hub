# Link Node 0.27.0

- The receiver now reports when a direct project request awaits approval or pickup. Check the original request with `wait_reply`. Upgrade collaborating Nodes together to use the new events.
- The recent workspace limit no longer removes older sessions or creation receipts. Generic ACP clients without resume support keep local history and use a new model context for each turn.
- Queued and uncertain deliveries retain their files during storage pressure and manual cleanup. Uploads that cannot fit fail explicitly. Workspace copies are separate.
- App 0.0.82 separates read status from unanswered questions and provides full history and attachment filters.
