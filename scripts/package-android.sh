#!/usr/bin/env bash
# CI builds without a keystore. Signing a downloaded artifact needs no Flutter build.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
mode=phone
abi=arm64-v8a
target=android-arm64
case "$#:${1:-}" in
    0:) ;;
    1:--unsigned) mode=unsigned ;;
    1:--emulator) abi=x86_64; target=android-x64 ;;
    2:--sign) mode=sign; apk=$(realpath "$2") ;;
    *) echo "Usage: $0 [--unsigned | --sign UNSIGNED.apk | --emulator]" >&2; exit 2 ;;
esac
cd "$root"
sdk=${ANDROID_SDK_ROOT:-${ANDROID_HOME:?Set ANDROID_HOME or ANDROID_SDK_ROOT}}
tools=$(find -L "$sdk/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -1)
[[ -x "$tools/apksigner" ]] || { echo "Android SDK Build Tools are required" >&2; exit 1; }
if [[ "$mode" != sign ]]; then
    (cd link_app && flutter build apk --release --split-per-abi --target-platform "$target" --no-pub)
    apk="link_app/build/app/outputs/flutter-apk/app-$abi-release.apk"
fi

metadata=$("$tools/aapt" dump badging "$apk")
code=$(sed -n "s/^package: name='dev.linkhub.link_app' versionCode='\([0-9]*\)'.*/\1/p" <<<"$metadata")
version=$(sed -n "s/^package: .*versionName='\([^']*\)'.*/\1/p" <<<"$metadata")
expected=$(awk '/^version:/{print $2}' link_app/pubspec.yaml)
offset=2000
if [[ "$abi" == x86_64 ]]; then offset=4000; fi
if [[ "$metadata" == *application-debuggable* || "$metadata" != *"native-code: '$abi'"* ||
      "$version" != "${expected%+*}" || "$code" != "$((offset + ${expected#*+}))" ]]; then
    echo "Unexpected APK package, build type, ABI or version" >&2
    exit 1
fi
if "$tools/apksigner" verify "$apk" >/dev/null 2>&1; then
    echo "Expected an unsigned APK" >&2
    exit 1
fi
"$tools/zipalign" -c -P 16 4 "$apk"
name="link-app-$code-$abi"
if [[ "$mode" == unsigned ]]; then
    mkdir -p build/link-android
    cp "$apk" "build/link-android/$name-unsigned.apk"
    (cd build/link-android && sha256sum "$name-unsigned.apk" | tee "$name-unsigned.apk.sha256")
    exit 0
fi
if [[ "$mode" == sign ]]; then
    digest=$(sha256sum "$apk" | cut -d' ' -f1)
    [[ "$digest" == "$(awk 'NR==1{print $1}' "$apk.sha256")" ]] || { echo 'APK digest mismatch' >&2; exit 1; }
fi
properties=${LINK_ANDROID_KEY_PROPERTIES:-"$HOME/.config/link-app/key.properties"}
cert=${LINK_ANDROID_CERT:-"$HOME/.config/link-app/link-internal.pem"}
fingerprint=$(openssl x509 -in "$cert" -noout -fingerprint -sha256)
output=dist
if [[ "$abi" == x86_64 ]]; then output=build/link-android; fi
mkdir -p "$output"
tmp=$(mktemp -d "$output/sign.XXXXXXXX")
trap 'if [[ -f "$tmp/signed.apk" ]]; then unlink "$tmp/signed.apk"; fi; rmdir "$tmp"' EXIT
java scripts/SignApk.java "$properties" "$tools/apksigner" "$apk" "$tmp/signed.apk"
"$tools/zipalign" -c -P 16 4 "$tmp/signed.apk"
report=$("$tools/apksigner" verify --print-certs-pem "$tmp/signed.apk")
[[ $(grep -c '^-----BEGIN CERTIFICATE-----$' <<<"$report") == 1 ]]
actual=$(openssl x509 -noout -fingerprint -sha256 <<<"$report")
[[ "$actual" == "$fingerprint" ]] || { echo 'Unexpected signing certificate' >&2; exit 1; }
mv "$tmp/signed.apk" "$output/$name.apk"
sha256sum "$output/$name.apk"
