# Changelog

Notable changes to this project, newest first.

## 0.4.0 (2026-12-27)

### New
- **`vault-cockpit init`** reads your vault and proposes a `cockpit.json`: folders, language, and your words for types, statuses and fields. It says what each part is based on and asks before it writes.
- **`vault-cockpit demo`** opens a fictional vault with one command, without cloning the repository.
- The page “How it works” shows whether your vault has its own settings.

### Changed
- A list of open questions written by hand is no longer replaced by the first action. Run `migrate` first, or choose another file for the overview.
- `sources` in the frontmatter may contain web addresses.
- A clear message if the port is already in use.

## 0.3.0 (2026-12-27)

### New
- **Pages behind their sources.** The cockpit finds wiki pages that newer sources refer to but that do not mention them yet, the most important first. Today shows up to five a day: let Claude update the page, confirm that it is still correct, or leave it for three months.
- **Knowledge view.** For each area: when its pages last changed, how many are older than 90 days, and how many are behind their sources. Click an area to see its oldest pages.
- **Changes.** What was added and removed in the last 7, 30 or 90 days, by area and page, with the text itself. Needs git.
- **Reading.** Signals Claude took in but you have not read, grouped by source. Add your own thought, which is stored verbatim, or mark the source as read. Today offers one a day.
- **Vault check.** Asks Claude your fixed questions and shows whether it finds the expected page, and what got better or worse since the last run. Off until you set `commands.ask`.
- **How it works.** A page for new users with the daily routine and a setup list that shows what is done and what is missing. An empty vault opens with it.
- If there is no wiki folder, the command line names the folders it found and prints a `cockpit.json` to start with.
- `vault-cockpit stale` and the MCP tool `list_stale_pages` for maintenance runs.

### Changed
- Refresh, theme and language are icons at the bottom of the navigation.
- The inbox for Claude also contains pages to update and your own thoughts.
- `done` and `mark_integrated` also accept a page name. The page then gets today's date in `last_verified`.

All new settings are optional. Set `types.source` if your source pages use another type than `source`.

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
