# Link App 0.0.54

This public-preview release adds a bilingual user interface while keeping
Agent-generated content unchanged.

- Added Chinese, English and system-following language choices in Node settings.
- Localized the first-run flow, Workbench, Node management, inbox, contacts,
  conversations, session history, project picker, development workspace,
  approvals, attachments and update prompts.
- Added English mappings for common connection, authorization, attachment and
  synchronization errors.
- Kept Chinese as the first-run default so existing users see the same UI after
  upgrading.
- Kept attachment transfers streaming and SHA-256 verified.

## Verification

```bash
source /ssd/ssd-cache/per-mobile/env.sh
cd link_app
flutter analyze
flutter test
```

The ARM64 APK is signed on the release machine. The signing material remains
outside the repository.
