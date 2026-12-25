# Link Hub project instructions

## Network

When direct access to external official documentation or GitHub is unavailable,
use the HTTP proxy `operator-provided HTTP proxy` for that command only. Keep
internal node, Hub and localhost traffic direct.

## Android build environment

The Android build toolchain is already provisioned on `/ssd`. Do not download a
new Flutter or Android SDK for this repository. Before building the app, run

```bash
source /ssd/ssd-cache/per-mobile/env.sh
```

This selects Flutter 3.44.2, Dart 3.12.2, JDK 17, the Android SDK, Gradle
cache and Pub cache on `/ssd/ssd-cache/per-mobile`. Use the repository's
`scripts/package-android.sh` for signed ARM64 APK builds. The signing files are
local under `$HOME/.config/link-app` and must never be committed or printed.
