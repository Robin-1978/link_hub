# Link Node 0.29.1

Follow the [installation guide](node-service.md) for a source checkout or a platform-specific offline bundle. Use the Python version printed in the bundle. Linux installs a systemd user service. New Windows installations use a per-user login task with pythonw. A Windows CLI alone does not implement the [service entry point](https://learn.microsoft.com/en-us/windows/win32/services/service-entry-point).

The local console can set a workspace during client setup, before or after phone binding. Existing administrator devices can set a different root from the binding list. Link MCP installation remains a separate explicit step.

Use [App 0.0.83](release-083.md) for workspace guidance and the parallel work picker. Includes [session and directory fixes](release-node-0281.md) and [prioritized work](release-node-0290.md). Hub and MCP versions are unchanged.
