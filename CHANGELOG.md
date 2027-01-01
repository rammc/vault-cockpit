# Changelog

Notable changes to this project, newest first.

## 0.7.0 (2027-01-01)

### New
- **A day has an end.** Today starts with a small selection: deadlines first, then a mix of questions, unread sources and pages that fell behind. You choose the size, and everything else is one click away. After three weeks or more away, you can park the other open questions for a month, and the overdue ones with them, except where you wait for somebody.
- **A doubt stays visible.** While reading a source you can object to a single statement; the others stay unread until you say so. Until now, the marker for “unread” disappeared even then. The doubt now stays on the page, Claude checks it, and only you can settle it. The likely passage of the source is shown next to each statement.
- **Waiting for.** Questions you sent to somebody are listed by person, with the number of days. An answer from somebody else is stored under their name; until now the evidence always named you.
- **Find or note down (⌘K).** One field searches questions, decisions, pages and sources, and keeps a new thought without a title or a place. It works without Claude.
- **What goes where.** One page says which texts leave your computer and when, lists what the cockpit sent to Claude lately, and has a switch to turn that off.
- **Ask someone.** An open item can go to somebody else by email: the cockpit prepares a draft in your mail program, sets the item to waiting and notes whom you asked. The recipient is optional, and the Mac app lets you choose the mail program. It sends nothing itself.
- **Dictate.** Every field for your own words has a microphone in the Mac app (macOS 26 or newer). The sound stays on the Mac. The arrow next to it chooses the microphone.
- **Smooth and write.** “Smooth” removes filler words and adds punctuation, “Write email” turns notes into a mail. You pick who does it: the model on your Mac (macOS 26 with Apple Intelligence) or Claude. The cockpit points out when a “not”, an “only” or a number has changed, and one click brings your text back.
- If the saved wording differs from what you dictated, the evidence keeps both.

### Changed
- **Large screens are used.** The form sits next to the text instead of below it, and the list stays beside the entry you opened. What the wiki says now, the source and the history are open next to it. Overviews use columns instead of stretching one table. The text keeps a readable line length.
- **Fewer sections.** Claude’s suggestions are a filter under “Questions”, the vault check is a tab under “Structure”. Old links still work.
- **“New entry” stepped back.** The button now sits above the questions and the decisions instead of on every page. For a quick thought there is ⌘K.
- **Small windows work, too.** In a narrow window the sections stand in one line instead of taking half the height, and the list for today stays beside the entry. In a low window the sidebar moves closer together and its buttons stay in reach. On a phone, table rows fold instead of scrolling sideways.

### Fixed
- Typing is no longer interrupted when the page loads something in the background. Until now the field could lose the focus in the first two seconds, and what was typed after that was missing from the answer. An error message while saving no longer disappears either.
- Mac app: folders that no longer exist are not offered any more, and a window for one lets you choose another vault.

## 0.6.0 (2026-12-27)

### New
- **Connect Claude with one click.** The page “How it works” shows whether Claude Code is connected to this vault, sets the connection up and repairs it. Before, this needed a command in the terminal and the cockpit could not tell whether it had worked.
- **Start in Claude Code.** A button in the inbox opens Claude Code in the vault and lets it begin (Mac only; elsewhere, copy the prompt).
- **Vault check without preparation.** One click adds the settings and a few questions about your most linked pages.
- **Structure.** A new page shows the model your notes really follow: kinds of pages, relations and the words in use. It points out sources without connection, relations that lead nowhere, missing fields and words that look alike. It only reads.
- **Tidy up.** Claude suggests what to clean up in the fields of your pages: one word for the same thing, a missing summary, a name in the wrong field. You choose, change and apply it in one go, and can undo the last round. Your text is never touched, and what you decline is not suggested again. New MCP tools: `get_structure`, `suggest_cleanup`.
- **Shorter start.** Three steps, each with one button. Everything else is optional.
- **Clearer look.** The navigation is grouped and has icons, and the Mac window follows the theme.
- **Mac app.** Opens your vaults in windows of their own, without a terminal: choose a folder, check the settings, start. Several vaults can be open at once, and the Dock icon shows how much needs you. See [`mac/`](mac/README.md).
- `git` settings no longer cause errors on a Mac without the developer tools. Changes are then not shown, and the cockpit says why a commit is not possible.

## 0.5.0 (2026-12-27)

### New
- **Reads more kinds of vaults.** Obsidian vaults without properties, Logseq folders (`key:: value`, `a___b.md`, journals) and Notion exports in Markdown.
- **All links count.** `[text](page.md)`, links with a folder or a different capitalisation, and aliases now connect pages, as well as `[[page]]`.
- **Sources by folder.** `paths.sources` names folders whose pages are sources, for vaults that do not use a type for them. `init` recognises common names such as `sources` or `Clippings`.
- **Dates without a field.** `date_fallback` takes the age of a page from git or from the file. The page says where its date comes from.
- **Look first, then decide.** `serve` opens a vault that has no `cockpit.json` for reading only. It shows what it found and what it would write, and starts writing after you confirm.
- `ignore` leaves out folders such as templates.

### Changed
- Without a `cockpit.json` nothing is written, on the command line and over MCP as well. Run `init` or confirm the settings in the cockpit first.
- Hidden folders such as `.trash` are no longer read as pages.
- Files keep their line endings when the cockpit changes them.

### Fixed
- Two pages with the same name in different folders replaced each other, so one was missing. Both now appear, told apart by folder.
- Lists in the frontmatter that are not indented are read and changed correctly.
- `raw/` in lower case is protected like `RAW/`.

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
