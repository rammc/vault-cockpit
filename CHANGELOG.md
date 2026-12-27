# Changelog

Notable changes to this project, newest first.

## 0.2.0 (2026-12-27)

### New
- **Today view.** The cockpit opens with what needs you: due follow-ups, decisions to review, suggestions by Claude, and the oldest open questions. You answer next to the list, and the next entry follows after saving.
- **MCP server.** `vault-cockpit mcp` gives Claude and other MCP clients checked tools to read the inbox, record questions, suggest closing them, and report back. There is no tool to answer, close or decide.
- Buttons for a follow-up in one week, one month or three months.
- Keyboard: `J` and `K` move through the list, `⌘ Enter` or `Ctrl Enter` saves.
- A light or dark theme can be chosen. Until now it always followed the system.

### Changed
- New design with a fixed navigation, made for the desktop.
- A started answer is kept when you switch to another entry.
- The README fits on a few screens. Architecture, reference and setup prompt moved to `docs/`.
- `suggest` rejects closed items, and duplicates whose reason does not name an existing item.
- A question without a domain takes the domain of its first page.
- A review hint has to name an existing decision.

## 0.1.2 and earlier

See the [commit history](https://github.com/rammc/vault-cockpit/commits/main).
