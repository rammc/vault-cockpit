#!/bin/bash
# Builds "Vault Cockpit.app" into mac/build.
#   PYTHON_RUNTIME=dir   a relocatable Python (the folder with bin/python3) to put into the app
#   SIGN_IDENTITY=name   sign with this certificate; without it the app only runs on this Mac
set -euo pipefail
cd "$(dirname "$0")"
version=$(sed -n 's/__version__ = "\(.*\)"/\1/p' ../src/vault_cockpit/__init__.py)
app="build/Vault Cockpit.app"
rm -rf "$app" build/icon.iconset
swift build -c release --product VaultCockpit
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources/bin" "$app/Contents/Resources/lib"
cp "$(swift build -c release --show-bin-path)/VaultCockpit" "$app/Contents/MacOS/"
install -m 755 launcher.sh "$app/Contents/Resources/bin/vault-cockpit"
rsync -a --exclude __pycache__ ../src/vault_cockpit "$app/Contents/Resources/lib/"
cp ../LICENSE "$app/Contents/Resources/"
if [ -n "${PYTHON_RUNTIME:-}" ]; then
  rsync -a --exclude __pycache__ --exclude /include --exclude /share --exclude /lib/pkgconfig --exclude '/lib/*.tbd.in' \
    --exclude '/lib/tcl*' --exclude '/lib/tk*' --exclude '/lib/itcl*' --exclude '/lib/thread*' --exclude '/lib/libtcl*' \
    --exclude '/lib/libtk*' --exclude '/lib/python3*/test' --exclude '/lib/python3*/idlelib' --exclude '/lib/python3*/tkinter' \
    --exclude '/lib/python3*/ensurepip' --exclude '/lib/python3*/site-packages' \
    "$PYTHON_RUNTIME/" "$app/Contents/Resources/python/"
  "$app/Contents/Resources/python/bin/python3" -I -m compileall -q "$app/Contents/Resources/python/lib" "$app/Contents/Resources/lib" || true
fi
swift icon.swift ../src/vault_cockpit/web/icon.svg build/icon.iconset
iconutil -c icns build/icon.iconset -o "$app/Contents/Resources/AppIcon.icns"
sed "s/@VERSION@/$version/g" Info.plist > "$app/Contents/Info.plist"
sign=(codesign --force --sign "${SIGN_IDENTITY:--}")
[ -n "${SIGN_IDENTITY:-}" ] && sign+=(--timestamp --options runtime)
if [ -d "$app/Contents/Resources/python" ]; then
  find "$app/Contents/Resources/python" -type f \( -name '*.so' -o -name '*.dylib' -o -path '*/bin/python3*' \) -print0 |
    while IFS= read -r -d '' f; do file -b "$f" | grep -q Mach-O && "${sign[@]}" "$f"; done
fi
"${sign[@]}" --entitlements Entitlements.plist "$app"
codesign --verify --deep --strict "$app"
# start it once the way the app does: input is closed, so it ends at once
probe=$(mktemp -d)
"$app/Contents/Resources/bin/vault-cockpit" --vault "$probe" serve --app --port 0 </dev/null | grep -q '"url"'
rmdir "$probe"
du -sh "$app"
