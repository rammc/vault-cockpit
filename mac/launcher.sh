#!/bin/sh
# Starts the cockpit with the Python inside the app. A development build uses the installed python3.
self=$0
while [ -L "$self" ]; do
  link=$(readlink "$self")
  case $link in /*) self=$link ;; *) self=$(dirname "$self")/$link ;; esac
done
here=$(cd "$(dirname "$self")/.." && pwd)
python="$here/python/bin/python3"
[ -x "$python" ] || python=python3
exec "$python" -I -B -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); from vault_cockpit.cli import main; main()' "$here/lib" "$@"
