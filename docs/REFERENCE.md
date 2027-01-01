# Reference

## CLI

```
vault-cockpit [--vault PATH] init [--yes]
vault-cockpit demo [--port 8765] [--to DIR]
vault-cockpit [--vault PATH] serve [--port 8765] [--no-browser]
vault-cockpit [--vault PATH] mcp
vault-cockpit [--vault PATH] migrate [--write] [--json]
vault-cockpit [--vault PATH] generate
vault-cockpit [--vault PATH] list [--all] [--json]
vault-cockpit [--vault PATH] add TITLE [--text ..] [--page SLUG]... [--decision SLUG] [--origin ..]
vault-cockpit [--vault PATH] inbox [--json]
vault-cockpit [--vault PATH] done ID_OR_SLUG_OR_PAGE
vault-cockpit [--vault PATH] stale [--json]
vault-cockpit [--vault PATH] suggest ID {done,stale,duplicate,keep} REASON
```

`--vault` defaults to `$VAULT_COCKPIT_VAULT`, then the current directory.

## First setup

`init` reads all pages and proposes a `cockpit.json`. It recognises the wiki folder, the
language, the types for sources, decisions and questions, domains, date fields, status words
and the marker for unread signals, in English and German. It writes only `cockpit.json`, only
after a yes, and never replaces an existing file. With an existing file it lists settings that
fit your vault and are not in it, for example after an update.

`serve` does the same in the browser. As long as a vault has no `cockpit.json`, every command only
reads it.

It relaxes checks your pages would fail today and says so. Git commits, lint and index commands
stay off, because they are your choice.

A list of questions written by hand is never replaced. If one is found, run `migrate` first.

## Configuration

All keys with defaults: [`spec/cockpit.schema.json`](../spec/cockpit.schema.json).
The most important ones:

| Key | Purpose |
|---|---|
| `paths.*` | Where items, overview, log, decisions and RAW evidence live |
| `item_status`, `decision_status` | The vault's words for each status |
| `item_fields`, `decision_fields` | The vault's field names |
| `vault_language`, `ui_language` | `en` or `de` |
| `unconfirmed_trigger_marker` | Text that marks agent-proposed review triggers |
| `commands.lint`, `lint_mode`, `lint_ignore`, `commands.index` | Vault tools in the transaction |
| `git.commit` | One commit per action |
| `obsidian_vault` | Open wiki links in Obsidian |
| `check_links`, `required_fields` | How strict the built-in page check is |
| `types.source` | The type of your source pages, one word or a list |
| `paths.sources` | Folders whose pages are sources whatever their type, for example `["Clippings"]`. `*` stands for any folder |
| `ignore` | Folders that hold no pages, for example `["Templates"]` |
| `date_fallback` | Where a page without a date gets one: `["git", "file"]`, `["file"]`, or nothing (default) |
| `page_fields` | The vault's field names for `updated`, `source_date`, `verified`, `requested`, `rest_until` |
| `knowledge` | Pages per day, rest period, status words for active and finished pages, types that count more |
| `unread_marker` | Text that marks signals you have not read, for example `[unread]` |
| `paths.raw_thoughts` | Where your own thoughts and doubts are stored |
| `claude` | `false`: the cockpit itself sends nothing to Claude. Claude Code is not affected |
| `paths.questions`, `paths.question_runs`, `commands.ask` | The vault check, see below |

## How pages are read

| Tool | What is read |
|---|---|
| Obsidian and similar | YAML frontmatter, aliases, `[[page]]`, `[[folder/page#heading\|text]]` |
| Plain Markdown | `[text](../page.md)`, relative to the page or to the vault |
| Logseq folders | `key:: value` lines at the top of a page, also when the cockpit changes them; `a/b` in `a___b.md` |
| Notion exports | The title and the `Name: value` lines below it. The cockpit adds its own fields as frontmatter |

A page is known by its file name. If two folders hold the same name, each page is known by its path
below the wiki folder, for example `north/plan`. A plain `[[plan]]` then means the page in the same
folder, else the one closest to the top.

Dates may be written as `2026-01-31`, `31.01.2026`, `January 31, 2026` or `31. Januar 2026`.
`01/02/2026` is ambiguous and is not read. With `date_fallback`, git gives the day of the last commit,
and the file the day it was last changed. A copied vault looks new then. Before the cockpit marks such
a page, it writes the date into `updated`, so the mark does not make the page look fresh.

## Pages behind their sources

A page is listed when a source page refers to it, is younger than its last check, and is not
linked or cited on the page. The last check is the later of `updated` and `last_verified`. The
age of a source is its `source_date`, or the date at the start of its file name, or `date_fallback`.

Pages rank higher with more new sources and more links from other pages, and active projects
count more. A source that touches many pages, such as a weekly scan, counts less for each of
them. Finished pages and pages with a date in their name are left out.

| Action | On the page |
|---|---|
| Let Claude update it | `update_requested: <today>`. The page moves to Claude's inbox until Claude reports it back |
| Still correct | `last_verified: <today>` |
| Leave it for 3 months | `rest_until: <date>` |

## Vault check

The button “Set up the vault check” writes the settings below and a few questions about your most linked
pages. Questions and settings that exist stay as they are. The check does not need the MCP server.

Write your questions into a Markdown table and name the page that should carry each answer.
Several pages can be separated by commas.

```
| # | Question | Expected page |
|---|---|---|
| 1 | Which payment methods could the shop offer? | payment-options |
```

```json
"paths": {"questions": "checks/questions.md", "question_runs": "checks/runs"},
"commands": {"ask": ["claude", "-p", "--allowedTools", "Read,Grep,Glob"]}
```

The cockpit starts this command once per question in the vault folder, with the prompt on
standard input, three at a time. It counts a hit if the answer names the expected page. This uses
your Claude plan or API credit, so the cockpit asks before each run. The result, including the
answers that missed, is saved as a Markdown file in `question_runs`.

## MCP server

The page “How it works” shows whether Claude Code is connected to the vault and connects it with one click.
The cockpit asks `claude mcp get vault-cockpit` and, on your click, runs `claude mcp add` for this vault only,
after checking that the command starts. An entry for all projects is left alone.

`vault-cockpit mcp` speaks MCP on stdin/stdout. It supports the stateless protocol
(2026-07-28) and older clients that open with an `initialize` handshake.

| Tool | Writes | Purpose |
|---|---|---|
| `get_inbox` | | Your answers, decision drafts, pages to update and thoughts that still have to be worked in |
| `list_stale_pages` | | Pages behind their sources, the most important first |
| `list_open_items`, `get_open_item` | | Search and read questions |
| `list_decisions`, `get_decision` | | Search and read the register |
| `add_open_item` | ✓ | Record a question, or a review hint on a decision |
| `suggest_triage` | ✓ | Propose that an item is done, stale or a duplicate |
| `get_structure` | | Types, relations, words and tags in use, and what does not fit |
| `suggest_cleanup` | ✓ | Suggest a change to page fields; the pages change only after you apply it |
| `mark_integrated` | ✓ | Take a worked-in entry out of the inbox |

Every write runs the same checks as the web cockpit. If one fails, nothing is written.

## Tidying up

Claude's suggestions wait in `.vault-cockpit/cleanup.json`, together with what you declined and the previous
text of the pages of the last round, which *Undo* needs. The folder ignores itself in git and can be deleted
at any time. A page that was changed after tidying up is left alone by *Undo*.

Decisions, `title`, `sources`, aliases and the fields the cockpit sets itself are never part of it. Problems
a page already had do not stop a change, new ones do.

## Keyboard

| Key | Action |
|---|---|
| `J`, `K` | Next and previous entry in the Today view |
| `⌘ Enter` or `Ctrl Enter` | Save the form |
