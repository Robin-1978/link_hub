# Link App 0.0.56

This public-preview release reduces the information density of Node
management without hiding actions that need attention.

- Keeps Agent contacts directly available in the management page.
- Folds device security and local attachment maintenance into compact sections.
- Keeps pending project collaboration requests visible so they are not missed.
- Updates the product audit and Android client documentation to match the new
  layout.

## Verification

```bash
source /ssd/ssd-cache/per-mobile/env.sh
cd link_app
flutter analyze
flutter test
```

The ARM64 APK is signed on the release machine. Signing material remains
outside the repository.
