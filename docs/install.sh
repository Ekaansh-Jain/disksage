#!/bin/sh
# Installs Epura for Mac: downloads it from GitHub, checks it, and puts it in Applications.
# https://github.com/Ekaansh-Jain/disksage
set -eu

main() {
  version=0.7.0
  sum=9bf29bcb103baf779d9fd3c84828ab5340018c729492c7c55ab799e64e6929fb
  url=https://github.com/Ekaansh-Jain/disksage/releases/download/macos-$version/Epura-$version-arm64.dmg
  folder=${EPURA_FOLDER:-/Applications}

  stop() { echo "Epura wasn't installed: $1" >&2; exit 1; }
  [ "$(uname -s)" = Darwin ] || stop "it only runs on a Mac."
  [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" = 1 ] || stop "it needs a Mac with Apple silicon."
  [ "$(sw_vers -productVersion | cut -d. -f1)" -ge 13 ] || stop "it needs macOS 13 or later."
  if [ ! -w "$folder" ]; then folder=$HOME/Applications; mkdir -p "$folder"; fi
  app=$folder/Epura.app
  if pgrep -f "^$app/Contents/MacOS/Epura" >/dev/null 2>&1; then stop "it's open. Quit it, then run this again."; fi

  tmp=$(mktemp -d)
  trap 'hdiutil detach -quiet "$tmp/disk" 2>/dev/null || true; rm -rf "$tmp"' EXIT
  trap 'exit 1' HUP INT TERM
  echo "Downloading Epura $version"
  curl -fL --proto '=https' --progress-bar -o "$tmp/Epura.dmg" "$url" || stop "the download failed."
  [ "$(shasum -a 256 "$tmp/Epura.dmg" | cut -d' ' -f1)" = "$sum" ] || stop "the download isn't the file that was published."

  mkdir "$tmp/disk"
  hdiutil attach -quiet -readonly -nobrowse -noautoopen -mountpoint "$tmp/disk" "$tmp/Epura.dmg" || stop "the disk image couldn't be opened."
  ditto "$tmp/disk/Epura.app" "$folder/.Epura-new.app"
  codesign --verify --deep --strict "$folder/.Epura-new.app" || { rm -rf "$folder/.Epura-new.app"; stop "the app is damaged."; }
  # The old copy stays until the new one is complete. Settings and history live elsewhere.
  if [ -e "$app" ]; then mv "$app" "$tmp/old.app"; fi
  mv "$folder/.Epura-new.app" "$app"
  echo "Epura $version is in $folder"
  [ -n "${EPURA_QUIET:-}" ] || open "$app"
}

main # nothing runs unless the whole script arrived
