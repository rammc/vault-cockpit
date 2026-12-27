#!/bin/bash
# Puts the built app into a disk image, and has Apple notarise it if NOTARY_PROFILE is set.
set -euo pipefail
cd "$(dirname "$0")"
app="build/Vault Cockpit.app"
version=$(defaults read "$PWD/$app/Contents/Info" CFBundleShortVersionString)
dmg="build/Vault-Cockpit-$version-$(lipo -archs "$app/Contents/MacOS/VaultCockpit" | tr ' ' '-').dmg"
rm -rf build/image "$dmg"
mkdir build/image
cp -R "$app" build/image/
ln -s /Applications build/image/Applications
hdiutil create -quiet -volname "Vault Cockpit" -srcfolder build/image -format UDZO "$dmg"
rm -rf build/image
if [ -n "${SIGN_IDENTITY:-}" ]; then codesign --sign "$SIGN_IDENTITY" --timestamp "$dmg"; fi
if [ -n "${NOTARY_PROFILE:-}" ]; then
  xcrun notarytool submit "$dmg" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$dmg"
fi
ls -lh "$dmg"
