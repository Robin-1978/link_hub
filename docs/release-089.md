# Link App 0.0.89

Android 10+ · ARM64 · versionCode 2093

- **Skip and execute queue** starts the first ordinary follow-up. The confirmation keeps the action you chose even when new input arrives. If the queue has emptied, the current turn can keep running. Link never resends a steer from the preview.
- A slow history read no longer holds up the stop confirmation. Sending, stopping and answering a prompt stay ordered on the same Node session.
- A change notification targets the affected work pages. Concurrent requests share the in-flight read. The phone stores history in one persistent cache and skips writes when only live progress or queue previews change.
- A delayed sync keeps the last known content visible and retries automatically. You can retry from **Nodes**. A disconnected transport reconnects separately. Identity and certificate checks still apply.

Use [Link Node 0.32.3](release-node-0323.md) on each participating computer for the queue and control fixes. Device bindings remain valid.
