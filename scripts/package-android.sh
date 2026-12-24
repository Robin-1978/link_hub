#!/usr/bin/env bash
# Create architecture-specific builds and export only APKs signed by the expected identity.
set -euo pipefail
cd "$(dirname "$0")/.."
export LINK_ANDROID_KEY_PROPERTIES=${LINK_ANDROID_KEY_PROPERTIES:-"$HOME/.config/link-app/key.properties"}
cert=${LINK_ANDROID_CERT:-"$HOME/.config/link-app/link-internal.pem"}
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:?Set ANDROID_HOME or ANDROID_SDK_ROOT}}
tools=$(find "$sdk/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)
expected=$(openssl x509 -in "$cert" -noout -fingerprint -sha256 | cut -d= -f2 | tr -d ':' | tr A-F a-f)
[[ ${#expected} == 64 ]]
(cd link_app && flutter build apk --release --split-per-abi --target-platform android-arm64,android-x64 --no-pub)
mkdir -p dist
for abi in arm64-v8a x86_64; do
    apk="link_app/build/app/outputs/flutter-apk/app-$abi-release.apk"
    "$tools/zipalign" -c -P 16 4 "$apk"
    report=$("$tools/apksigner" verify --verbose --print-certs "$apk")
    if ! grep -Fxq "Signer #1 certificate SHA-256 digest: $expected" <<<"$report"; then
        echo "Unexpected signing certificate for $abi" >&2
        exit 1
    fi
    metadata=$("$tools/aapt" dump badging "$apk")
    if [[ "$metadata" == *application-debuggable* || "$metadata" != *"native-code: '$abi'"* ]]; then
        echo "Unexpected APK build type or ABI for $abi" >&2
        exit 1
    fi
    code=$(sed -n "s/^package: name='dev.linkhub.link_app' versionCode='\([0-9]*\)'.*/\1/p" <<<"$metadata")
    [[ -n "$code" ]]
    out="dist/link-app-$code-$abi.apk"
    cp "$apk" "$out"
    sha256sum "$out"
done
