# Reference

## CLI

```
vault-cockpit [--vault PATH] serve [--port 8765] [--no-browser]
vault-cockpit [--vault PATH] mcp
vault-cockpit [--vault PATH] migrate [--write] [--json]
vault-cockpit [--vault PATH] generate
vault-cockpit [--vault PATH] list [--all] [--json]
vault-cockpit [--vault PATH] add TITLE [--text ..] [--page SLUG]... [--decision SLUG] [--origin ..]
vault-cockpit [--vault PATH] inbox [--json]
vault-cockpit [--vault PATH] done ID_OR_SLUG
vault-cockpit [--vault PATH] suggest ID {done,stale,duplicate,keep} REASON
```

`--vault` defaults to `$VAULT_COCKPIT_VAULT`, then the current directory.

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

## MCP server

`vault-cockpit mcp` speaks MCP on stdin/stdout. It supports the stateless protocol
(2026-07-28) and older clients that open with an `initialize` handshake.

| Tool | Writes | Purpose |
|---|---|---|
| `get_inbox` | | Your answers and decision drafts that still have to be worked into the pages |
| `list_open_items`, `get_open_item` | | Search and read questions |
| `list_decisions`, `get_decision` | | Search and read the register |
| `add_open_item` | ✓ | Record a question, or a review hint on a decision |
| `suggest_triage` | ✓ | Propose that an item is done, stale or a duplicate |
| `mark_integrated` | ✓ | Take a worked-in entry out of the inbox |

Every write runs the same checks as the web cockpit. If one fails, nothing is written.

## Keyboard

| Key | Action |
|---|---|
| `J`, `K` | Next and previous entry in the Today view |
| `⌘ Enter` or `Ctrl Enter` | Save the form |
