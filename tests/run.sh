#!/bin/bash
# Runs all tests side by side: the core, the page in two browsers, the Mac app. Takes about a minute.
#   tests/run.sh          everything this computer can run
#   DICTATION=1 tests/run.sh    also listens to a spoken sentence (macOS 26)
cd "$(dirname "$0")/.." || exit 1
python=python3
[ -x .venv/bin/python ] && python=.venv/bin/python
out=$(mktemp -d)
names=() pids=()
start() { local name=$1; shift; ("$@") > "$out/$name" 2>&1 & names+=("$name"); pids+=($!); }
for c in $(sed -n 's/^class \([A-Za-z]*Test\)(.*/\1/p' tests/test_cockpit.py); do start "core-$c" python3 -m unittest "tests.test_cockpit.$c"; done
if "$python" -c 'import playwright' 2>/dev/null; then
  for b in webkit chrome; do
    start "ui-$b-pages" env BROWSER=$b "$python" tests/ui/test_ui.py EveryPage
    start "ui-$b-use" env BROWSER=$b "$python" tests/ui/test_ui.py Answering InABrowser LookFirst
    start "ui-$b-mac" env BROWSER=$b "$python" tests/ui/test_ui.py InTheMacApp
  done
else echo "skipped: the page in a browser (see docs/TESTING.md)"; fi
if [ "$(uname)" = Darwin ] && command -v swift > /dev/null; then start mac swift test --package-path mac; else echo "skipped: the Mac app"; fi
failed=0
for i in "${!pids[@]}"; do
  if wait "${pids[$i]}"; then echo "ok      ${names[$i]}  $(grep -hoE '^Ran .*|Test run with .*' "$out/${names[$i]}" | tail -1)"
  else failed=1; echo "FAILED  ${names[$i]}"; tail -40 "$out/${names[$i]}"; fi
done
rm -rf "$out"
exit $failed
