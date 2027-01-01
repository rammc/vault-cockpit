# Testing

```bash
tests/run.sh               # everything this computer can run, side by side, about a minute
DICTATION=1 tests/run.sh   # also speaks a sentence and listens to it (macOS 26)
```

| Layer | Where | What it answers |
|---|---|---|
| Core | `tests/test_cockpit.py` | Do the files end up right? Is nothing written if a check fails? Python only, runs on three systems. |
| Page | `tests/ui/test_ui.py` | Can a person get it done? A real browser, a real server, a fresh sample vault. WebKit is what the Mac app uses, Chrome stands for other browsers. |
| Mac app | `mac/Tests` | What only the app does: microphone, mail program, recent vaults. |

GitHub runs all three on every push. The page tests need Playwright once:

```bash
python3 -m venv .venv && .venv/bin/pip install playwright
PLAYWRIGHT_SKIP_BROWSER_GC=1 .venv/bin/playwright install webkit   # the variable keeps browsers of other projects
```

Without it `run.sh` skips them and says so. Chrome is used as installed.

## Rules

- A test uses a copy of the sample vault, never a real one, and never calls Claude. `writing.claude` is replaced.
- Every bug that is fixed gets a test that failed before.
- A page test says what a person does and sees. It uses the names of buttons, not their classes, where it can.

## By hand, before a release

These need a person, a microphone or somebody else's program:

1. Dictate one sentence with the built-in microphone and one with another. macOS asks for permission the first time.
2. Smooth it once with “Local” and once with “Claude”.
3. Quit Outlook, then “Ask someone”. The draft appears, with line breaks, and Outlook still reacts. Again with Outlook open, and with Apple Mail.
4. Start the app from the disk image on a Mac or an account that never had it.
