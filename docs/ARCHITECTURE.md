# Architecture

The structure follows a TOGAF architecture description: vision, principles, the four
architecture domains, building blocks, then gaps, risks and governance.

## 1. Architecture vision

### Problem

An LLM wiki is good at remembering. It is weak at deciding. Two symptoms show
up after a few weeks of use:

| Symptom | Cause | Effect |
|---|---|---|
| The open-questions page grows to hundreds of lines | Every ingest appends, nobody closes | Real questions drown, stale ones never leave |
| Pages fall behind their sources | An ingest updates some pages and misses others | The wiki sounds certain and is out of date |
| Decisions blur into the model's last rewrite | A rewrite is the model's reading, not a commitment someone made | Settled questions get reopened |

### Target state

- Every open question is a file with an owner, a status and a history.
- Every human answer is stored verbatim as evidence before the wiki changes.
- Every decision lives in a sealed register. Only a human changes its status.
- The agent proposes (triage, review hints, drafts). The human confirms in one place.
- Every change is all or nothing, checked by the vault's own lint.

### Stakeholders and concerns

| Stakeholder | Concern | Addressed by |
|---|---|---|
| Vault owner (human) | Answer and decide fast, without editing markdown | Web cockpit, triage in batches |
| Agent (Claude Code) | Know what to work in, never overstep | MCP tools or CLI, skill |
| Future reader | Trace why something is so | RAW evidence, history, log, register links |
| Vault schema (e.g. `CLAUDE.md`) | Rules hold regardless of who writes | Transaction checks, configurable lint |

### Scope

In scope: open items, the decision register, the generated overview, evidence,
log, the state of the wiki (stale pages, changes, unread sources, doubts, fixed questions), and one field for finding and noting down.
Out of scope: ingest and wiki page authoring, which stay with the agent, and reading, which stays with the vault's editor.

Search was out of scope until 0.7. It came in with the field for own thoughts: whoever writes a thought should see
what is already there. It compares words, keeps no index on disk, calls no model, and leads to the place
instead of showing the page. Only a vault without Obsidian gets the plain text of a file, read only.

## 2. Architecture principles

| # | Principle | Rationale | Implication |
|---|---|---|---|
| P1 | **Evidence first** | A wiki sentence is only as good as its source | Human statements go to a new `RAW/` file before any wiki write |
| P2 | **RAW is immutable** | Sources must not drift | The transaction refuses to modify existing RAW files |
| P3 | **Humans decide validity** | An agent's rewrite is not a decision | Only cockpit actions set `valid`, `superseded`, `withdrawn`, or close items |
| P4 | **Nothing is deleted** | History explains the present | Closed items stay; superseded decisions link to their successor |
| P5 | **All or nothing** | A half-written change is worse than none | One transaction per action, rollback on any failed check |
| P6 | **Generated, not edited** | Two writers on one page diverge | The overview page is rebuilt from item files on every change |
| P7 | **Files over database** | The vault must stay readable in any editor | Markdown plus frontmatter, documented in [`spec/`](../spec/FORMAT.md) |
| P8 | **Configuration over code** | Every vault has its own vocabulary | Paths, status values and field names live in `cockpit.json` |
| P9 | **Read is not true** | Reading a source says nothing about whether a statement is right | A doubt is a state of its own: it stays on the page until the owner settles it, and leaves a trace after that |
| P10 | **Local only** | Vault content is private | Binds to `127.0.0.1`, no external calls of its own, no dependencies. Text leaves the computer only through Claude Code and only on a click: “Smooth” and “Write email” when Claude does the wording, and the vault check, which runs a command the owner configured. “What goes where” lists what was sent and can switch Claude off |

## 3. Business architecture

### Actors and roles

| Actor | Role | Channel |
|---|---|---|
| Owner | Answers, decides, triages | Web cockpit |
| Agent | Ingests, records questions, proposes, works answers in | MCP server or CLI, skill |
| Obsidian (or any editor) | Reads the vault | Files, `obsidian://` links from the cockpit |
| Git | Undo and audit trail | One commit per action (optional) |

### Business capabilities

| Capability | Owner | Agent |
|---|---|---|
| Capture open question | ✓ (cockpit) | ✓ (`add` during ingest) |
| Answer open question | ✓ | |
| Work answer into wiki | | ✓ (inbox, `done`) |
| Propose closing (done, stale, duplicate) | | ✓ (`suggest`) |
| Close items | ✓ (triage, discard) | |
| Record decision | ✓ | drafts sections only |
| Change decision status | ✓ | |
| Find pages behind their sources | sees them in the cockpit | ✓ (`stale`) |
| Update such a page | requests it, confirms it, or lets it rest | ✓ (inbox, `done`) |
| Add an own thought, to a source or on its own | ✓ | links it, never rewords it |
| Doubt a statement | ✓ raises and settles it | checks it (inbox, `done`), never removes the marker |
| Wait for a person | ✓ answer is stored under that person's name | attributes it to them |
| Put many questions aside | ✓ (`park`), they come back as open. Overdue ones only if nobody else owes the answer | |
| Flag decision for review | | ✓ (`add --decision`) |

### Value stream: from question to settled knowledge

```mermaid
flowchart LR
    A[Ingest finds a gap] --> B[Open item]
    B --> C{Owner}
    C -->|answers| D[Evidence in RAW]
    C -->|later| W[Waiting until date] --> B
    C -->|discards| X[Discarded, kept]
    D --> E{Then}
    E -->|integrate| F[Inbox] --> G[Agent updates pages] --> H[Settled knowledge]
    E -->|close| H
    E -->|decision| R[Register entry] --> G
```

## 4. Data architecture

### Data entities

```mermaid
erDiagram
    OPEN_ITEM }o--o{ WIKI_PAGE : "pages"
    OPEN_ITEM }o--o| DECISION : "review hint for"
    OPEN_ITEM }o--o| OPEN_ITEM : "duplicate_of"
    OPEN_ITEM ||--o{ RAW_EVIDENCE : "sources"
    DECISION ||--|{ RAW_EVIDENCE : "sources"
    DECISION |o--o| DECISION : "supersedes"
    OVERVIEW ||--o{ OPEN_ITEM : "generated from"
    LOG ||--o{ TRANSACTION : "one entry per"
    TRANSACTION ||--|{ RAW_EVIDENCE : "creates"

    OPEN_ITEM {
        string id "O-0001"
        string status "open waiting answered discarded duplicate"
        string owner
        date created
        date due
        bool integrate "queued for the agent"
        string suggestion "done stale duplicate"
    }
    DECISION {
        string slug "date-title"
        string status "proposed valid superseded withdrawn"
        string subject "max one valid per subject"
        string decided_by
        date decided_on
    }
    RAW_EVIDENCE {
        string path "RAW/chat or RAW/decisions"
        string statement "verbatim, never edited"
    }
```

| Entity | Location (default) | Master | Written by |
|---|---|---|---|
| Open item | `Wiki/open/O-0001.md` | Item file | Cockpit, agent via CLI |
| Decision | `Wiki/<domain>/decisions/<date>-<slug>.md` | Decision file | Cockpit (status), agent (draft sections) |
| RAW evidence | `RAW/chat/`, `RAW/decisions/` | RAW file | Cockpit, create only |
| Thought | `RAW/thoughts/<date>-<source>.md` | RAW file | Cockpit, create only |
| Doubt | `RAW/thoughts/<date>-doubt-<source>.md` and a marker on the line | RAW file | Cockpit; the agent's `done` changes the marker to “checked” |
| Sent to Claude | `.vault-cockpit/sent.json`, ignored by git | That file | Cockpit: time, purpose and amount, never the text |
| Care fields | `last_verified`, `update_requested`, `rest_until` on wiki pages | Page file | Cockpit, agent (`done`) |
| Overview | `Wiki/open.md` | Derived | Generator only |
| Log | `Wiki/log.md` | Append only | Every transaction |
| Index | `Wiki/index.md` | Derived | The vault's own index command |

Formats are specified in [`spec/FORMAT.md`](../spec/FORMAT.md) with JSON schemas
for [items](../spec/open-item.schema.json), [decisions](../spec/decision.schema.json)
and [configuration](../spec/cockpit.schema.json).

### Data flow

Two loops share the same files. The owner's loop writes evidence and status
through the cockpit. The agent's loop reads that evidence and updates the wiki.

**Owner loop: one answer, one transaction**

```mermaid
flowchart TB
    UI["Web UI"] -- "1 read state" --> API["HTTP API"]
    UI -- "2 answer + token" --> API
    API --> ACT["Actions"] --> TX["Transaction"]

    TX -- "3 create" --> RAW[("RAW evidence")]
    TX -- "4 status, sources, history" --> ITEM[("Item and<br/>decision files")]
    TX -- "5 append" --> LOG[("log.md")]
    TX -- "6 rebuild" --> OV[("open.md")]
    TX -- "7 run" --> IDX["Index command"] --> INDEX[("index.md")]
    TX -- "8 check" --> CHK{"Built-in checks<br/>+ vault lint"}
    CHK -- "pass: 10 commit" --> GIT["git"]
    CHK -. "fail: 9 restore all" .-> TX
```

**Agent loop: from inbox to settled knowledge**

```mermaid
flowchart LR
    SK["Claude Code<br/>skill"] -- "11 inbox --json" --> CLI["CLI"]
    CLI -- "reads" --> ITEM[("Item and<br/>decision files<br/>integrate: true")]
    SK -- "12 read" --> RAW[("RAW evidence")]
    SK -- "13 update" --> PAGES[("Wiki pages")]
    SK -- "14 done · add · suggest" --> CLI
    CLI --> TX["Transaction<br/>same checks<br/>as above"] --> ITEM
```

| Step | What happens | Principle |
|---|---|---|
| 1 | The UI loads items, decisions and review hints as one JSON state | |
| 2 | The answer is posted with the per-session token | P10 |
| 3 | The verbatim answer becomes a new RAW file | P1, P2 |
| 4 | The item gets status, evidence link and a history line. For decisions: status and links | P3, P4 |
| 5 | One log entry per transaction | |
| 6 | The overview page is regenerated from all item files | P6 |
| 7 | The vault's index command runs. Files it changes join the transaction | |
| 8 | Built-in checks on touched pages, then the vault lint | P5 |
| 9 | Any failure restores every file and removes new ones | P5 |
| 10 | Optional commit with exactly the touched files, never a push | |
| 11–14 | The agent reads its inbox, reads the evidence, updates the pages, reports back | P3 |

### Transaction sequence

```mermaid
sequenceDiagram
    autonumber
    participant UI as Web UI
    participant S as server.py
    participant A as actions.py
    participant T as Transaction
    participant V as Vault files
    participant L as Vault lint

    UI->>S: POST /api/items/O-0001/answer
    S->>S: check Host, Origin, token
    S->>A: answer(id, text, then)
    A->>T: open (lock, lint baseline)
    T->>L: run lint, store counts
    A->>T: create RAW evidence
    T->>V: write RAW/chat/…-o-0001.md
    A->>T: update item, append log
    T->>V: write item, log
    A-->>T: close
    T->>V: regenerate overview, run index
    T->>T: built-in checks
    T->>L: run lint, compare counts
    alt all checks pass
        T->>V: git commit touched files (optional)
        T-->>S: files written
        S-->>UI: 200 + file list
    else a check fails
        T->>V: restore originals, delete new files
        T-->>S: CheckFailed(problems)
        S-->>UI: 409 + problems, nothing written
    end
```

### Data lifecycles

```mermaid
stateDiagram-v2
    direction LR
    state "Open item" as I {
        [*] --> open
        open --> waiting: later / ask someone
        waiting --> open: reopen
        open --> answered: answer
        open --> discarded: discard / triage stale
        open --> duplicate: duplicate / triage
        answered --> answered: agent done (integrate false)
        discarded --> open: reopen
        duplicate --> open: reopen
    }
```

```mermaid
stateDiagram-v2
    direction LR
    state "Decision" as D {
        [*] --> proposed: agent or owner records
        [*] --> valid: owner records
        proposed --> valid: confirm
        valid --> superseded: supersede (new valid entry, same subject)
        proposed --> superseded: supersede
        valid --> withdrawn: withdraw
        proposed --> withdrawn: withdraw
    }
```

## 5. Application architecture

### Components

| Component | File | Responsibility |
|---|---|---|
| Web UI | `web/index.html` | Single page, vanilla JS, no build step. Views: Today, questions, waiting for, item, doubt, what goes where, the field for finding and noting down, register, decision, suggestions, knowledge, changes, reading, vault check, inbox, new. German and English, light and dark. Built for the desktop |
| HTTP API | `server.py` | `GET /api/state`, `POST /api/...` for every action. Host, Origin and token checks |
| MCP server | `mcp.py` | The agent's actions as tools on stdin/stdout. No tool answers, closes or decides |
| First setup | `init.py` | Reads a vault and proposes `cockpit.json`; copies the demo vault |
| CLI | `cli.py` | `init`, `demo`, `serve`, `mcp`, `migrate`, `generate`, `list`, `add`, `inbox`, `done`, `suggest`, `stale` |
| Actions | `actions.py` | Business logic of every change, one transaction each |
| Transaction | `txn.py` | Lock, RAW guard, rollback, generators, checks, lint, git |
| Pages | `pages.py` | Finds page files, follows links of every kind, reads dates and Notion properties |
| Reader | `store.py` | Parses items and decisions, attaches review hints |
| Knowledge | `knowledge.py` | Read only: links between pages, stale pages, areas, changes from git, unread signals, the inbox |
| Search | `search.py` | Read only: finds words in items, decisions, pages and RAW, and the passage of a source a statement probably comes from |
| Structure | `structure.py` | Reads types, relations and vocabulary from the pages and points out what does not fit; needs no settings |
| Tidying up | `cleanup.py` | Keeps the agent's suggestions for page fields, writes the confirmed ones in one transaction, takes the last round back |
| Connection | `connect.py` | Asks Claude Code about its entry for this vault, adds or renews it after the owner's click; calls no model |
| Vault check | `questions.py` | Runs `commands.ask` per fixed question in the background, compares the named pages, saves the run |
| Frontmatter | `fm.py` | Reads a YAML subset, edits single keys in place without reflowing the header |
| Overview | `generate.py` | Builds `open.md`: review hints, by domain, waiting, inbox, recently closed, archive |
| Migration | `migrate.py` | Splits a hand-kept overview into item files, with triage suggestions |
| Configuration | `config.py` | Defaults merged with `cockpit.json`, canonical names to vault names |
| Vault texts | `texts.py` | Headings, history lines and RAW templates in the vault's language |
| Skill | `skill/vault-cockpit/SKILL.md` | Instructions for Claude Code |

### Interfaces

| Interface | Consumer | Contract |
|---|---|---|
| `GET /api/state` | Web UI | `{config, today, items[], decisions[], care[], reading[], inbox[]}` |
| `GET /api/{knowledge,changes,diff,check}` | Web UI | loaded when a view needs them |
| `POST /api/pages/{name}/{request,verify,rest,clear}` | Web UI | care for a page |
| `POST /api/read/{source}` | Web UI | `{text, doubts: [{page, text, why}], rest}`, empty for read without a note; without `rest` only the doubted statements count as read |
| `POST /api/text` | Web UI | `{path}` of a wiki or RAW file, answered with its plain text |
| `POST /api/doubts/{id}/{settle,keep}` | Web UI | `{text}`; settle or renew a doubt |
| `POST /api/{search,thoughts,source/{source}}` | Web UI | `{q}`; `{text}`; `{statements}`, answered with the original and the likely passages |
| `POST /api/{park,unpark}` | Web UI | `{ids, due}`; everything that is parked |
| `GET /api/sent`, `POST /api/claude/switch` | Web UI | what the cockpit sent lately; `{on}` |
| `POST /api/check/{setup,start,cancel}` | Web UI | vault check |
| `GET /api/claude`, `POST /api/claude/{connect,open}` | Web UI | state of the connection to Claude Code, set it up, start Claude Code in a terminal window |
| `GET /api/cleanup`, `POST /api/cleanup/{apply,undo}`, `POST /api/cleanup/{id}/decline` | Web UI | `{changes: [{id, to?}]}`; suggestions, apply, take back, decline |
| `POST /api/items` | Web UI | create item |
| `POST /api/write/{smooth,mail}` | Web UI | word a text with Claude, or return the prompt for the model on the Mac; writes nothing |
| `POST /api/items/{id}/{answer,snooze,reopen,discard,duplicate,owner}` | Web UI | item actions |
| `POST /api/triage` | Web UI | `{verdicts: [{id, verdict, other?}]}` |
| `POST /api/decisions` | Web UI | create decision |
| `POST /api/decisions/{slug}/{confirm,keep,supersede,withdraw}` | Web UI | review actions |
| `vault-cockpit mcp` | Agent | `get_inbox`, `list_stale_pages`, `list_open_items`, `get_open_item`, `list_decisions`, `get_decision`, `add_open_item`, `suggest_triage`, `get_structure`, `suggest_cleanup`, `mark_integrated` |
| `vault-cockpit inbox --json` | Agent | entries queued for integration |
| `vault-cockpit add / suggest / done` | Agent | capture, propose, report back |
| `commands.lint`, `commands.index` | Cockpit | external vault tools, run in the vault root |
| `commands.ask` | Cockpit | prompt on standard input, answer with a `PAGES:` line on standard output |

Errors: `400` invalid input, `404` unknown item or decision, `409` checks
failed (nothing written), `403` wrong host, origin or token.

## 6. Technology architecture

| Concern | Choice | Why |
|---|---|---|
| Runtime | Python 3.9+ standard library | Runs on a stock macOS Python, nothing to install |
| Server | `http.server.ThreadingHTTPServer` on `127.0.0.1` | Local tool, no framework needed |
| Front end | One HTML file, inline CSS and JS | No build, no CDN, works offline |
| Storage | Markdown files with YAML frontmatter | Readable in Obsidian, diffable in git |
| Concurrency | One lock per vault across processes (thread lock plus `flock` on a file in the temp dir); git commit retries while another git process holds the index and unstages on failure | Server and CLI run side by side (owner answers while the agent integrates) |
| Packaging | `pyproject.toml`, `pipx` / `uvx` | One command install |
| CI | GitHub Actions, Python 3.9 and 3.12 | Tests plus an installed smoke run |

### Security

| Threat | Control |
|---|---|
| Other machines on the network | Binds to `127.0.0.1` only |
| Other websites posting to the server (CSRF) | Per-session token in a custom header, Origin check |
| DNS rebinding | `Host` header must be `127.0.0.1:<port>` or `localhost:<port>` |
| Path traversal via ids | Ids and slugs validated by pattern before any file access |
| Injected markup from vault content | All content escaped before rendering, strict CSP |
| Overwriting sources | Transaction refuses to modify existing RAW files |

## 7. Building blocks

TOGAF separates what is needed (architecture building blocks, ABB) from how it
is built (solution building blocks, SBB).

| Architecture building block | Solution building block |
|---|---|
| Item store | One markdown file per item, `store.py` |
| Decision register | Decision pages with sealed status, `store.py`, built-in subject check |
| Evidence store | `RAW/` create-only files, `actions.raw_answer` / `raw_decision` |
| Change control | `txn.Transaction` with rollback |
| Quality gate | Built-in checks plus the vault's lint (`exit` or `no-regression` mode) |
| Derived views | `generate.py` (overview), the vault's index command |
| Human interface | Web UI |
| Agent interface | MCP server or CLI, plus skill |
| Audit trail | Item history, `log.md`, optional git commit per action |
| Vocabulary mapping | `cockpit.json`, `config.py`, `texts.py` |

## 8. Requirements and constraints

| Type | Statement |
|---|---|
| Functional | Capture, answer, defer, discard, deduplicate and assign open items |
| Functional | Record, confirm, keep, supersede and withdraw decisions; show review hints |
| Functional | One queue of what needs the owner today; batch triage of agent suggestions; inbox for the agent |
| Functional | One-off migration from a hand-kept overview page |
| Quality | No partial writes; every change passes the vault's own lint |
| Quality | Every vault file stays readable and editable without the cockpit |
| Constraint | No third-party dependencies, Python 3.9 |
| Constraint | Never push, never call external services. Only `commands.ask` may, after the owner starts it |
| Constraint | Existing frontmatter is edited key by key, never reformatted |

### Checks in detail

`commands.lint` runs the vault's lint after every change.

- `exit` mode: a non-zero exit code fails the change.
- `no-regression` mode: every `Label: N` line of the output is compared with
  the state before the change. If a count rises, the change fails.
  `lint_ignore` lists counts that may rise, such as the page count.

Built-in checks always run on the touched pages: frontmatter, required fields,
links, RAW sources, and at most one valid decision per subject.

## 9. Gaps and roadmap

| From (baseline) | To (target) | Gap | Status |
|---|---|---|---|
| One hand-kept overview page | One file per item, generated overview | Migration with suggestions | Done (`migrate`) |
| Answers given in chat | Answers in the cockpit, evidence first | Answer flow, RAW templates | Done |
| Decisions edited by the agent | Status set by the owner only | Review actions, register view | Done |
| Agent edits overview by hand | Agent uses `add` / `suggest` / `done` | Skill | Done |
| Rules checked after the fact | Rules enforced while writing | MCP server exposing the same actions to the agent | Done (`mcp`) |
| Pages fall behind unnoticed | Ranked list, a few a day | `knowledge.py`, Today and Knowledge views | Done |
| Settings written by hand | Proposed from the vault | `init` | Done |
| No measure of retrieval quality | Fixed questions with expected pages | Vault check | Done |
| Structure only visible page by page | Model read from the notes, changes suggested and applied together | `structure.py`, `cleanup.py` | Done |
| Setup in a terminal | Mac app, one click to connect Claude | `mac/`, `connect.py` | Done |
| Single owner | Several owners | Owner list exists; per-owner views and notifications | Open |

## 10. Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Agent edits item files directly and bypasses checks | Medium | Medium | Tools cover every action the agent needs; skill forbids it; the vault lint still runs on the next action; git history |
| Two writers at once (cockpit and an editor) | Low | Medium | Writes are small and atomic per file; git shows conflicts |
| Migration misreads an unusual overview layout | Medium | Low | Dry run first; nothing is closed automatically |
| Lint output format changes | Low | Medium | `no-regression` only compares `Label: N` lines; `exit` mode as fallback |
| Overview edited by hand | Medium | Low | Header says "generated"; the next action overwrites it. A page without that header is never replaced, except by `migrate` |

## 11. Architecture governance

- **Decisions about this tool** follow its own rules. A change to the vault
  schema that the cockpit relies on (for example, introducing item files) is
  recorded in the vault's decision register first, with the owner's words in RAW.
- **Format changes** bump the version in [`spec/FORMAT.md`](../spec/FORMAT.md) and
  the JSON schemas, and ship with a migration note.
- **Compliance check** for a vault: `migrate` (dry run), then the built-in
  checks and the vault lint on every write.
- **Tests** cover every action, rollback in both lint modes, the RAW guard,
  git commits, a German-mapped vault and the HTTP layer:
  `python3 -m unittest discover -s tests`.
