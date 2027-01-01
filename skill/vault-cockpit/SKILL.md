---
name: vault-cockpit
description: Work through the vault cockpit inbox (answers and decision drafts a human entered in the cockpit), record new open questions as items, propose triage verdicts, and update pages that fell behind their sources. Use when the user says "work through the cockpit inbox", "Cockpit-Inbox abarbeiten", or when an ingest produces open questions in a vault that has a cockpit.json.
---

# Vault Cockpit

The vault keeps open questions as one file per item and decisions in a sealed
register. The human answers and decides in the cockpit (`vault-cockpit serve`);
you work the answers into the wiki. Format: `spec/FORMAT.md` in the
vault-cockpit repo. The vault's own schema (e.g. `CLAUDE.md`) takes precedence.

If the tools of the `vault-cockpit` MCP server are available, use them instead
of the commands below: `get_inbox`, `mark_integrated` (`done`), `add_open_item`
(`add`), `suggest_triage` (`suggest`), `list_open_items` (`list`), `list_stale_pages` (`stale`). The rules are the same.

Run every command from the vault root, or pass `--vault <path>`. If `vault-cockpit` is not on the PATH, use the call the vault's schema names
(for example a wrapper script) or `python3 -m vault_cockpit`.

## 1. Work through the inbox

```bash
vault-cockpit inbox --json
```

For each entry:

- **item**: read the item file and the RAW evidence in its `sources` (the
  human's answer). If `answer.by` names somebody, that person said it: attribute
  the statement to them, not to the owner. Update the affected wiki pages (`pages`, links in
  the text) as the vault schema requires, citing the RAW file. Then:
  `vault-cockpit done <id>`.
- **decision**: the cockpit created the page with the verbatim statement and
  placeholder sections. Fill in *Assumptions and facts*, *Rejected options*,
  *Expected outcome* and *Review when* from the sources and context. Mark the
  triggers you propose with the vault's unconfirmed marker so the human
  confirms them in the cockpit. Never change `status`. Then:
  `vault-cockpit done <slug>`.

- **page**: newer sources refer to this page. Read the page and the listed
  sources, bring the page up to date, cite the sources and set its date. If the
  sources change nothing, leave the text alone. Then: `vault-cockpit done <page>`.
- **thought**: the human's own note, on a source or on its own, in RAW. Link it as
  `[[<file name>]]` on the pages it concerns, as their position, in their words. If the
  vault's lint rejects links into RAW, name the path of the file instead.
  Never reword or extend it. It leaves the inbox once a page links it. If no page
  fits, leave it in the inbox and say so in your report. Do not add an open item for it.
- **doubt**: the human objects to a statement (`title`, on the page `path`); `text` is
  the objection, empty if they gave no reason, `was` the statement they objected to.
  Check it against `sources`. Then correct the statement, back it with a source, or
  mark it as refuted and say by what. Never delete it. Keep the marker
  `[doubted: RAW/…]` at the end of its line; it is not yours to remove. If
  `marker_missing` is true, the page was rewritten without it: put the statement and
  `[doubted: <first file in sources>]` back first. Then: `vault-cockpit done <id>`.
  The human settles the doubt in the cockpit.

Report what you changed per entry. If an answer contradicts a page, say so
instead of choosing silently.

## 2. Record new open questions

Look at `vault-cockpit list` first, so that nothing is asked twice. Instead of
editing the overview page (it is generated), add items:

```bash
vault-cockpit add "Which product category goes first?" --page shop-relaunch --origin "Ingest quote 2026-07-10"
vault-cockpit add "Trigger may have fired" --decision 2026-09-02-hosted-search --text "..."
```

Use `--decision <slug>` for review hints on the register: a contradiction or a
"review when" trigger that may have fired. Never set a decision's status yourself.

## 3. Propose triage

When an item looks resolved, stale or duplicated, propose; the human decides
in the Triage view:

```bash
vault-cockpit suggest O-0042 done "The 2026-10-12 meeting notes record the answer."
vault-cockpit suggest O-0043 stale "The meeting on 2026-10-02 is over."
vault-cockpit suggest O-0044 duplicate "Same question as O-0012."
```

Give a reason a human can check in one glance, with the source.

## 4. Maintenance run

`vault-cockpit stale --json` lists pages behind their sources, the most
important first. When the user asks for maintenance, work through the top of the
list: read the new sources and update the page. If a source contradicts the page
and the answer is not clear, add an open item instead of choosing.

## 5. Tidy up

When the user asks to tidy up the structure and the MCP server is available,
start with `get_structure` and hand in each change with `suggest_cleanup`.
The human applies them in the cockpit. Do not edit the pages yourself.

- Similar spelling is only a hint. Open the pages before you merge words that
  could mean different things (a company name and a common word, for example).
- Look for the same thing in two languages or under two names as well.
- Keep the more frequent word unless the vault's schema names another.
- Write a missing summary from the page itself, in the style of its neighbours.
- Leave out what is doubtful. A short list gets read.

## Rules

- Never edit RAW files, never close items, never change decision status.
- If a command fails its checks, nothing was written: fix the cause, retry.
- `vault-cockpit list` shows what is open; `--json` for details.
