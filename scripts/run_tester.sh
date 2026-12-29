#!/usr/bin/env bash
set -euo pipefail

mkdir -p results
exec > >(tee -a results/debug.log) 2>&1

on_err() {
  local rc=$?
  local tail_msg
  tail_msg="$(tail -n 5 results/debug.log | tr '\n' ' ' | sed 's/%/%25/g')"
  echo "::error::run_tester.sh failed (exit $rc): $tail_msg"
  exit "$rc"
}
trap on_err ERR

echo "=== Tester ${PERSONA:-unknown} starting ==="
echo "PWD: $(pwd)"
echo "Emulator ABI list: $(adb shell getprop ro.product.cpu.abilist || true)"

adb shell settings put system font_scale "${FONT_SCALE:-1.0}"
if [ "${DARK_MODE:-false}" = "true" ]; then
  adb shell cmd uimode night yes
fi

if [ ! -f /tmp/app.apk ] && [ -n "${APK_URL:-}" ]; then
  echo "Downloading APK from APK_URL..."
  curl -fSL "$APK_URL" -o /tmp/app.dl
  if file /tmp/app.dl | grep -qi zip; then
    mkdir -p /tmp/app_zip
    unzip -qo /tmp/app.dl -d /tmp/app_zip || true
    APK_FILE="$(find /tmp/app_zip -name "*.apk" | head -n 1 || true)"
    if [ -n "$APK_FILE" ]; then
      cp "$APK_FILE" /tmp/app.apk
    else
      cp /tmp/app.dl /tmp/app.apk
    fi
  else
    cp /tmp/app.dl /tmp/app.apk
  fi
fi

if [ -f /tmp/app.apk ]; then
  echo "Installing /tmp/app.apk ($(ls -lh /tmp/app.apk))..."
  adb install -r -d /tmp/app.apk
else
  echo "No /tmp/app.apk found."
fi

echo "Launching ${APP_ID:-com.android.settings}..."
adb shell monkey -p "${APP_ID:-com.android.settings}" -c android.intent.category.LAUNCHER 1 || true
sleep 4

echo "Running scripts/agent_loop.py..."
python3 scripts/agent_loop.py
