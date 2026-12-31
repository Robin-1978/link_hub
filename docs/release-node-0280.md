# Link Node 0.28.0

Use Link MCP 0.11.1 and [Link App 0.0.82](release-082.md). Update the Nodes participating in a collaboration together so each side understands approval and pickup events. Existing Hub installations need no changes for these features.

- The administrator snapshot includes a reference to the latest work request per Agent. It follows the contact list and omits request content. Opening the record uses that Agent's read scope without changing the phone's sender.
- Native session summaries include project, last activity and confirmed running or pending state where available. Opening the workbench does not start additional IDE processes.
- [Installation and execution](release-node-0260.md) covers the offline Node and MCP bundle, local client setup and task IDs.
- [Session continuity and attachments](release-node-0270.md) covers retained history, first-time approvals and queued file protection.

From a separate terminal, back up the Node directory, install the new packages and restart the Node. Run `link_node status <directory> --expect-version 0.28.0` to check the running process. Restart IDE MCP clients to pick up the new tool version. See [Node installation](node-service.md).
