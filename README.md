# Vault Cockpit

[![test](https://github.com/rammc/vault-cockpit/actions/workflows/test.yml/badge.svg)](https://github.com/rammc/vault-cockpit/actions/workflows/test.yml)

**Manage your Knowledge Graph with the help of Claude.** See how your notes connect, find what is outdated,
answer open questions and tidy up the structure, in one place.

![The Today view: a small selection for the day, the chosen question with what the wiki says now, and the answer form next to it](docs/today.png)

Linked notes are easy to start and hard to keep in shape. Pages fall behind, open questions pile up, and
settled ones get reopened. This also happens when Claude maintains them for you, as in an
[LLM wiki](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f). Vault Cockpit shows what needs
you, and Claude does the legwork. Everything stays in your vault as plain Markdown files:

- **Today** shows what needs you: due follow-ups, decisions to review, suggestions by Claude, and the oldest questions. You answer right there.
- **Knowledge that stays current.** It finds pages that fell behind their sources, areas that are getting old, and what was removed from the wiki.
- **A tidy structure.** It shows which kinds of pages, relations and words your notes really use. Claude suggests what to clean up, you apply it in one go and can undo it.
- **Your own thoughts.** For sources Claude read and you did not, two sentences are enough. Claude links them to the right pages.
- **Your words are kept.** Each answer is stored verbatim as evidence before the wiki changes.
- **Only you decide.** Claude can ask, suggest and report back. It has no tool to answer, close or decide.
- **All or nothing.** Every change passes the checks of your vault, or nothing is written.
- **Local.** It runs on your computer, without dependencies. Your text leaves it only when you use Claude, for example to smooth an answer or to run the [vault check](docs/REFERENCE.md#vault-check). The page “What goes where” shows what was sent and lets you turn Claude off in the cockpit.

## Try it

**Mac app.** Download the disk image from the [latest release](https://github.com/rammc/vault-cockpit/releases/latest), move the
app to your applications and choose the folder of your vault. It needs macOS 14 and a Mac with Apple silicon, and brings its own Python.

**Any system.** You need Python 3.9 or newer and [pipx](https://pipx.pypa.io).

```bash
pipx install git+https://github.com/rammc/vault-cockpit
vault-cockpit demo
```

This opens a fictional vault in your browser. Your changes are gone when you stop it.

## Use it with your vault

1. Start the cockpit with `vault-cockpit --vault ~/my-vault serve`. It only reads at first, and shows what it found: folders, language, sources, and your own words for types and statuses. Once you confirm, it stores that in `cockpit.json`. `vault-cockpit --vault ~/my-vault init` does the same in the terminal.
2. If you already keep a list of open questions, `vault-cockpit --vault ~/my-vault migrate` shows how it would be split into files. Add `--write` to do it.
3. The question mark at the bottom left explains the daily routine and shows which setup steps are missing.

Or let Claude Code do the setup with the [setup prompt](docs/SETUP_PROMPT.md). It also asks about the things `init` cannot see.

## Connect Claude

Open “How it works” (the question mark at the bottom left) and click **Connect Claude**. The page checks the connection
and says what to do if something is missing. To do it by hand, run this in the folder of your vault:

```bash
claude mcp add vault-cockpit -- vault-cockpit --vault ~/my-vault mcp
```

Optionally copy `skill/vault-cockpit/` into `~/.claude/skills/`. Then say “Work through the cockpit inbox.”
Claude reads your answers, updates the wiki pages and reports each one back. Other MCP clients
can use the same command, and everything also works on the [command line](docs/REFERENCE.md#cli).

## What your vault needs

| Works with | Does not work with |
|---|---|
| A folder of Markdown files, with or without properties: Obsidian, Foam, Dendron, Logseq folders, Notion exports, plain folders | Notion itself, Logseq databases, Roam, anything not stored as `.md` files |
| Any folder layout: `Wiki/` + `RAW/` as in the LLM wiki pattern, or a flat vault (`"wiki": "."`) | |
| English or German for generated text; any language for status words and field names (mapped in `cockpit.json`) | Generated sentences in other languages (contributions welcome in `texts.py`) |
| macOS and Linux (tested), Windows (in CI) | Running the server on a network or shared machine (local only, see [SECURITY.md](SECURITY.md)) |

Good to know before you start:

- The cockpit reads `[[wiki links]]` and `[text](page.md)`, but writes `[[wiki links]]`. Tools that only understand `[text](page.md)`
  show them as plain text.
- By default every write is rejected if one of its `[[links]]` points to a page
  that does not exist. Set `"check_links": false` if your vault links to pages
  you have not written yet.
- Git is optional. With `"git": {"commit": true}` every action becomes one commit.
- Lint and index scripts are optional. Without them the cockpit runs its own checks.

## More

- [Reference](docs/REFERENCE.md): commands, configuration, MCP tools, keyboard
- [Architecture](docs/ARCHITECTURE.md): principles, data flow, security, roadmap
- [File format](spec/FORMAT.md)
- [Changelog](CHANGELOG.md)
- [Security](SECURITY.md)

Run the tests with `python3 -m unittest discover -s tests`.

## License

[MIT](LICENSE)
