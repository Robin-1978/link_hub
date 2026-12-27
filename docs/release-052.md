# Link App 0.0.55

This follow-up public-preview release completes the English polish for the
remaining collaboration and Node identity surfaces.

- Localized cross-project collaboration approvals and Node certificate labels.
- Kept transport, status and attachment messages consistent with the language
  selected in the App.
- Preserved the Chinese first-run default and the original language of Agent
  output.

## Verification

```bash
source /ssd/ssd-cache/per-mobile/env.sh
cd link_app
flutter analyze
flutter test
```

The ARM64 APK is signed on the release machine. Signing material remains
outside the repository.
