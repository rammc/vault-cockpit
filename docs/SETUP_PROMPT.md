# Setup prompt for Claude Code

Claude Code can set the cockpit up for your vault. Open Claude Code in the vault root and paste:

````text
Set up Vault Cockpit (https://github.com/rammc/vault-cockpit) for the vault in
the current directory. Work in this order and stop where I need to confirm.

1. Prerequisites: check python3 (3.9 or newer), git, and pipx or uv. Install
   the tool with `pipx install git+https://github.com/rammc/vault-cockpit`
   (or use uvx). Clone the repo to a temporary directory so you can read
   README.md ("What your vault needs"), docs/, spec/FORMAT.md,
   spec/cockpit.schema.json, examples/ and skill/.

2. Read my vault before writing anything: the schema or instruction file
   (CLAUDE.md, AGENTS.md or similar), the folder layout, how pages use
   frontmatter and links, where open questions are kept today, whether there
   is a decision register, the language, and any lint or index scripts.
   Summarise what you found. If the vault does not fit "What your vault
   needs" (for example no Markdown files, or only [text](page.md) links),
   tell me what will not work and ask whether to continue.

3. Ask me, in one message, only the questions you could not answer from the
   vault, and propose a default for each:
   - Where should open items, the generated overview, the log, decisions and
     the verbatim evidence (answers, decision statements) live?
   - Do I already keep a list of open questions that should be migrated?
   - Which words do I use for statuses (open, waiting, answered, discarded,
     duplicate; proposed, valid, superseded, withdrawn) and for field names?
   - Which language for the cockpit UI and for generated text (en or de)?
   - Do I use domains or areas (for example work, personal) to group items?
   - Who besides me can own an item?
   - Should every action be a git commit?
   - Should writes be rejected when a [[link]] points to a missing page?
   - Which lint or index commands should run inside each transaction?

4. Run `vault-cockpit init </dev/null` for a first proposal. Complete it with
   my answers and draft cockpit.json (schema: spec/cockpit.schema.json;
   examples/german.cockpit.json shows a fully mapped German vault). Show me
   the file and wait for my OK.

5. If I have an existing list, run `vault-cockpit migrate` (dry run) and show
   me how it would split into item files. Run `migrate --write` only after I
   agree. Otherwise create a first item with `vault-cockpit add` as a test.

6. Copy skill/vault-cockpit/ from the clone into ~/.claude/skills/. Show me
   the command that registers the MCP server (`claude mcp add vault-cockpit --
   vault-cockpit --vault <path> mcp`) and run it after I agree. If
   `vault-cockpit` is not on my PATH, tell me how you will call it instead.

7. Propose a short section for my vault's schema file that says: open
   questions are item files created with `vault-cockpit add`, the overview
   page is generated and never edited by hand, answers and decisions are
   recorded verbatim before the wiki changes, and only I change a decision's
   status. Show the text and add it only after I agree.

8. Start `vault-cockpit serve` and tell me the URL. Explain in three
   sentences how I answer an item and how you then pick it up.

Rules: never change or delete existing notes or evidence files. Do not commit
or push anything I have not seen. If my vault does not fit the format, say
where it differs instead of reshaping it on your own.
````
