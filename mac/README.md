# Vault Cockpit for Mac

A thin app around the cockpit. Each window starts the same local server as `vault-cockpit serve` for one
vault and shows its page. The server ends with its window, also if the app crashes.

It needs macOS 14 or newer. Git and Claude Code are not included: without git the cockpit shows no
changes and makes no commits, without Claude Code there is no vault check. Everything else works.

Dictation and wording “on this Mac” need macOS 26, the latter also Apple Intelligence. macOS asks for the microphone
the first time and may load its speech model for your language.

## Build

```bash
./mac/build.sh
```

This needs Xcode 26 or newer and creates `mac/build/Vault Cockpit.app`. Without further settings it uses the
`python3` on your Mac and only runs there.

| Variable | Purpose |
|---|---|
| `PYTHON_RUNTIME` | Folder of a relocatable Python to put into the app, for example from [python-build-standalone](https://github.com/astral-sh/python-build-standalone) (`install_only_stripped`) |
| `SIGN_IDENTITY` | Name of a “Developer ID Application” certificate |

`./mac/release.sh` puts the app into a disk image. With `NOTARY_PROFILE`, the name of a profile stored with
`xcrun notarytool store-credentials`, it also has Apple notarise it.

## Command line and Claude

The app contains the full command line. Connect Claude with the command that the page “How it works” shows, or use
`/Applications/Vault Cockpit.app/Contents/Resources/bin/vault-cockpit` directly.
