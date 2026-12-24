#!/usr/bin/env bash
# Only the signed phone APK may be attached to a GitHub draft. Keys stay on this machine.
set -euo pipefail
cd "$(dirname "$0")/.."
mode=${1:-phone}
abi=arm64-v8a
target=android-arm64
output=dist
repo=Robin-1978/link_hub
if (( $# > 1 )); then
    echo "Usage: $0 [--emulator|--draft]" >&2
    exit 2
fi
case "$mode" in
    phone) ;;
    --emulator) abi=x86_64; target=android-x64; output=build/link-android ;;
    --draft)
        if [[ -n "$(git status --porcelain -- link_app scripts/package-android.sh)" ]]; then
            echo "Commit and push the Android source before creating a release draft." >&2
            exit 1
        fi
        commit=$(git rev-parse HEAD)
        gh api "repos/$repo/commits/$commit" --silent
        ;;
    *) echo "Usage: $0 [--emulator|--draft]" >&2; exit 2 ;;
esac
export LINK_ANDROID_KEY_PROPERTIES=${LINK_ANDROID_KEY_PROPERTIES:-"$HOME/.config/link-app/key.properties"}
cert=${LINK_ANDROID_CERT:-"$HOME/.config/link-app/link-internal.pem"}
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:?Set ANDROID_HOME or ANDROID_SDK_ROOT}}
tools=$(find -L "$sdk/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)
[[ -n "$tools" ]] || { echo "Android SDK Build Tools are required" >&2; exit 1; }
expected=$(openssl x509 -in "$cert" -noout -fingerprint -sha256)
(cd link_app && flutter build apk --release --split-per-abi --target-platform "$target" --no-pub)
apk="link_app/build/app/outputs/flutter-apk/app-$abi-release.apk"
"$tools/zipalign" -c -P 16 4 "$apk"
# Build Tools 37 changed signer labels. Verify the APK and read the certificate
# itself so a label change cannot affect the single-signer identity check.
report=$("$tools/apksigner" verify --print-certs-pem "$apk")
if [[ $(grep -c '^-----BEGIN CERTIFICATE-----$' <<<"$report") != 1 ]]; then
    echo "Expected exactly one signing certificate for $abi" >&2
    exit 1
fi
actual=$(openssl x509 -noout -fingerprint -sha256 <<<"$report")
if [[ "$actual" != "$expected" ]]; then
    echo "Unexpected signing certificate for $abi" >&2
    exit 1
fi
metadata=$("$tools/aapt" dump badging "$apk")
if [[ "$metadata" == *application-debuggable* || "$metadata" != *"native-code: '$abi'"* ]]; then
    echo "Unexpected APK build type or ABI for $abi" >&2
    exit 1
fi
code=$(sed -n "s/^package: name='dev.linkhub.link_app' versionCode='\([0-9]*\)'.*/\1/p" <<<"$metadata")
version=$(sed -n "s/^package: .*versionName='\([^']*\)'.*/\1/p" <<<"$metadata")
[[ -n "$code" && "$version" =~ ^[0-9][0-9A-Za-z._+-]*$ ]]
mkdir -p "$output"
out="$output/link-app-$code-$abi.apk"
cp "$apk" "$out"
sha256sum "$out"
if [[ "$mode" == --draft ]]; then
    sha=$(sha256sum "$out" | cut -d' ' -f1)
    gh release create "link-app-v$version" "$out" --repo "$repo" --draft --target "$commit" \
        --title "Link Android $version ($code)" \
        --notes "Android 10+ · ARM64 · SHA-256 \`$sha\`"
fi
