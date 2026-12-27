"""First steps: read a vault, propose a `cockpit.json`, and open the demo vault.

The proposal is derived from the pages themselves. Every finding says what it is
based on, so that the owner can judge it before anything is written.
"""
import json
import re
import shutil
from collections import Counter
from pathlib import Path

from . import config, fm, pages as reader

TEMPLATES = {"templates", "template", "vorlagen"}
RAW = {"raw"}
SOURCE = ["source", "sources", "quelle", "reference", "literature", "clipping", "article"]
SOURCE_DIRS = {"sources", "source", "quellen", "clippings", "clips", "web clips", "literature", "literature notes",
               "literatur", "references", "articles", "artikel", "readwise", "highlights"}
DECISION = ["decision", "entscheidung", "adr"]
ITEM = ["open", "open-item", "offen", "open-question"]
PROJECT = ["project", "projekt"]
ACTIVE = ["active", "aktiv", "in progress", "in-progress", "ongoing", "laufend"]
FINISHED = ["finished", "done", "archived", "closed", "completed", "abgeschlossen", "erledigt", "archiviert"]
UPDATED = ["updated", "last_updated", "modified", "last_modified", "aktualisiert", "geaendert", "geändert", "last edited time",
           "last edited", "zuletzt bearbeitet", "date", "datum"]
SOURCE_DATE = ["source_date", "published", "quelldatum", "date", "datum", "clipped", "captured", "created", "created time",
               "erstellt", "erstellt am"]
VERIFIED = ["last_verified", "verified", "geprueft"]
MARKERS = ["[unread]", "[not read]", "[nicht gelesen]", "[ungelesen]"]
OVERVIEWS = ["open.md", "open-questions.md", "questions.md", "offen.md", "offene-fragen.md", "offene-punkte.md"]
LINTS = ["_tools/lint.py", "tools/lint.py", "scripts/lint.py"]
WORDS = {"en": re.compile(r"\b(the|and|is|not|with|of|for)\b", re.I),
         "de": re.compile(r"\b(der|die|das|und|ist|nicht|mit|für)\b", re.I)}

# What `propose` can say. The browser has its own translations under the same keys.
TEXTS = {
    "pages": "{n} in {folder}",
    "pages_root": "{n} in the vault folder",
    "lang_en": "English",
    "lang_de": "German",
    "sources_type": "{n} with the type “{type}”",
    "sources_dir": "{n} in {folder}",
    "domains": "{names}",
    "decisions": "{n} in {folder}",
    "by_hand": "a list kept by hand in {file}",
    "unread": "{n} marked {marker}",
    "app_obsidian": "Obsidian; links open there",
    "app_logseq": "Logseq; `key:: value` lines are read as properties",
    "app_notion": "a Notion export; the lines below the title are read as properties",
    "dates_field": "from the field “{field}”",
    "dates_git": "from git, where a page has no date of its own",
    "dates_file": "from the file, where a page has no date of its own",
    "h_sources": "No source pages found. The cockpit can only tell which pages fall behind if it knows the pages about "
                 "sources. Set types.source to the type they share, or paths.sources to their folder.",
    "h_migrate": "Run `migrate` before you use the cockpit. It turns {file} into one file per question.",
    "h_file_dates": "Dates come from the files. A copied or freshly downloaded vault looks new then, so an `updated` "
                    "field in your pages is more reliable.",
    "h_required": "Pages do not always have: {fields}. These fields are not required.",
    "h_links": "{n} of {total} pages link to pages that do not exist, so links are not checked.",
    "h_same": "{n} pages share their name with another page. The cockpit tells them apart by folder.",
    "h_mdlinks": "Most links are written as [text](page.md). The cockpit reads them, but writes [[wiki links]] on its own pages.",
    "h_logseq": "Logseq only shows files in `pages` and `journals`. What the cockpit writes goes into folders of its own.",
    "h_git": 'Git found. Set "git": {{"commit": true}} if every action should become a commit.',
    "h_lint": "Found {file}. To run it with every change, set commands.lint (see docs/REFERENCE.md).",
}
LABELS = {"pages": "Pages", "app": "Made with", "lang": "Language", "sources": "Source pages", "domains": "Domains",
          "decisions": "Decisions", "questions": "Open questions", "unread": "Unread signals", "dates": "Dates"}


class Note(str):
    """A sentence in English that also carries its key and values, for the translation in the browser."""

    def __new__(cls, key, **args):
        self = super().__new__(cls, TEXTS[key].format(**args))
        self.key, self.args = key, args
        return self


GERMAN = {
    "owner_default": "ich",
    "item_status": {"open": "offen", "waiting": "wartet", "answered": "beantwortet", "discarded": "verworfen",
                    "duplicate": "doppelt"},
    "item_fields": {"created": "seit", "due": "wiedervorlage", "origin": "herkunft", "pages": "seiten",
                    "owner": "owner", "suggestion": "vorschlag", "suggestion_reason": "vorschlag_grund",
                    "integrate": "einarbeiten", "decision": "entscheidung", "duplicate_of": "doppelt_zu"},
    "decision_status": {"proposed": "vorgeschlagen", "valid": "gilt", "superseded": "ersetzt",
                        "withdrawn": "zurueckgenommen"},
    "decision_fields": {"decided_by": "entschieden_von", "decided_on": "entschieden_am", "subject": "gegenstand",
                        "supersedes": "ersetzt", "superseded_by": "ersetzt_durch"},
    "unconfirmed_trigger_marker": "noch nicht bestätigt",
}


def _wiki_folder(vault, files):
    """The folder that holds the pages: `Wiki`, or the one with most of them, or the vault itself."""
    tops = Counter()
    for p in files:
        parts = p.relative_to(vault).parts
        if len(parts) == 1:
            tops["."] += parts[0].lower() not in ("readme.md", "claude.md", "agents.md")
        elif parts[0].lower() not in RAW:
            tops[parts[0]] += 1
    for name in tops:
        if name.lower() == "wiki":
            return name
    if not tops:
        return "Wiki"
    name, n = tops.most_common(1)[0]
    if any(t.lower() in SOURCE_DIRS for t in tops):
        return "."  # sources next to the notes belong to the same wiki
    return name if n >= 0.8 * sum(tops.values()) else "."


def _ignored(vault, files, wiki, raw):
    """Folders below the wiki whose files are not pages: templates, raw evidence, Logseq's own files."""
    dirs = {d for p in files for d in p.relative_to(vault).parents if d.parts}
    out = {d.as_posix() for d in dirs if d.name.lower() in TEMPLATES}
    try:
        own = json.loads((vault / ".obsidian" / "templates.json").read_text(encoding="utf-8")).get("folder")
        if own and own.strip("/") and (vault / own.strip("/")).is_dir():
            out.add(own.strip("/"))
    except (OSError, ValueError, AttributeError):
        pass
    if (vault / "logseq" / "config.edn").exists():
        out.add("logseq")
    if wiki == "." and (vault / raw).is_dir():
        out.add(raw)
    return sorted(d for d in out if wiki == "." or d.split("/")[0] == wiki)


def _source_dirs(vault, paths):
    """The topmost folders that by their name hold sources."""
    out = set()
    for p in paths:
        for d in reversed(p.relative_to(vault).parents):
            if d.name.lower() in SOURCE_DIRS:
                out.add(d.as_posix())
                break
    return sorted(out)


def _pick(counter, words):
    """The most frequent of the known words, in the vault's own spelling."""
    hits = {v: n for v, n in counter.items() if v.lower() in words}
    return max(hits, key=hits.get) if hits else None


def _field(counter, names, least=1):
    """The first of the known fields that is used, in the vault's own spelling."""
    for n in names:
        hits = {k: c for k, c in counter.items() if k.lower() == n and c >= least}
        if hits:
            return max(hits, key=hits.get)
    return None


def _folders(vault, wiki, paths, domains=()):
    """Folders as the config writes them; the same name below several domains becomes `Wiki/*/name`."""
    dirs = sorted({p.parent.relative_to(vault) for p in paths})
    if dirs and len({(d.parts[:-2], d.name) for d in dirs}) == 1 and all(len(d.parts) >= 2 and d.parts[-2] in domains for d in dirs):
        return ["/".join(dirs[0].parts[:-2] + ("*", dirs[0].name))]
    return [d.as_posix() for d in dirs]


def propose(vault):
    """Return (settings that differ from the defaults, findings, hints)."""
    vault = Path(vault).expanduser().resolve()
    if not vault.is_dir():
        raise RuntimeError(f"no folder at {vault}")
    if vault == Path.home():
        raise RuntimeError("this is your home folder; pass the vault folder with --vault")
    files = reader.walk(vault)
    if len(files) > 50000:
        raise RuntimeError(f"{vault} has too many files for a vault; pass the vault folder with --vault")
    wiki = _wiki_folder(vault, files)
    root = vault / wiki
    raw = next((d.name for d in sorted(vault.iterdir()) if d.is_dir() and d.name.lower() in RAW), "RAW")
    out, found, hints = {}, [], []
    say = lambda label, key, **args: found.append((LABELS[label], Note(key, **args)))
    hint = lambda key, **args: hints.append(Note(key, **args))

    ignored = _ignored(vault, files, wiki, raw)
    if ignored:
        out["ignore"] = ignored
    pages = []
    for p in reader.walk(root, [vault / d for d in ignored]) if root.is_dir() else []:
        data, body, _ = reader.parse(p, p.read_text(encoding="utf-8", errors="replace"))
        pages.append((p, data, body))
    index = reader.Index(vault, root, [p for p, _, _ in pages])
    for i, (p, d, _) in zip(index.path, pages):
        for name in reader.names(d):
            index.add_alias(name, i)
    if wiki == ".":
        say("pages", "pages_root", n=len(pages))
    else:
        say("pages", "pages", n=len(pages), folder=wiki)
    logseq = (vault / "logseq" / "config.edn").exists()
    notion = sum(bool(reader.NOTION_FILE.search(p.stem)) for p, _, _ in pages) > 0.5 * len(pages)
    if (vault / ".obsidian").is_dir():
        out["obsidian_vault"] = vault.name
        say("app", "app_obsidian")
    if logseq:
        say("app", "app_logseq")
    if notion:
        say("app", "app_notion")
    typed = [x for x in pages if x[1].get("type")]
    types = Counter(str(d["type"]) for _, d, _ in typed)
    status = Counter(str(d["status"]) for _, d, _ in pages if d.get("status"))

    score = {k: sum(len(rx.findall(b[:3000])) for _, _, b in pages[:400]) for k, rx in WORDS.items()}
    lang = "de" if score["de"] > score["en"] else "en"
    say("lang", "lang_" + lang)
    if lang == "de":
        out["ui_language"] = out["vault_language"] = "de"

    source, decision, item = _pick(types, SOURCE), _pick(types, DECISION), _pick(types, ITEM)
    kinds = {"item": item or ("offen" if lang == "de" else "open"),
             "decision": decision or ("entscheidung" if lang == "de" else "decision"),
             "source": source or ("quelle" if lang == "de" else "source")}
    out["types"] = kinds
    of = lambda kind: [p for p, d, _ in typed if str(d["type"]) == kind]
    dirs = _source_dirs(vault, [p for p, d, _ in pages if not d.get("type")])
    in_dirs = [(p, d) for p, d, _ in pages if any(vault / x in p.parents for x in dirs)]
    if source:
        say("sources", "sources_type", n=types[source], type=source)
    if dirs:
        say("sources", "sources_dir", n=len(in_dirs), folder=", ".join(dirs))
    if not source and not dirs:
        hint("h_sources")

    # the vault's own words: German only where the existing pages do not already use English ones
    def german(kind, group):
        keys = Counter(k for _, d, _ in typed if str(d["type"]) == kind for k in d)
        de = en = 0
        for canon, word in GERMAN[group].items():
            other = config.DEFAULTS[group][canon]
            if word != other:
                de += keys[word]
                en += keys[other]
        return de > en if de or en else lang == "de"
    if german(kinds["item"], "item_fields"):
        out.update(item_status=GERMAN["item_status"], item_fields=GERMAN["item_fields"], owner_default="ich")
    if german(kinds["decision"], "decision_fields"):
        out.update(decision_status=GERMAN["decision_status"], decision_fields=GERMAN["decision_fields"],
                   unconfirmed_trigger_marker=GERMAN["unconfirmed_trigger_marker"])

    domains = [k for k, n in Counter(str(d["domain"]) for _, d, _ in pages if d.get("domain")).most_common(12) if n > 1]
    if domains:
        out["domains"] = domains
        say("domains", "domains", names=", ".join(domains))

    pre = "" if wiki == "." else wiki + "/"
    names = {p.name.lower(): p.name for p, _, _ in pages if p.parent == root}
    over = next((names[n] for n in OVERVIEWS if n in names), "offen.md" if lang == "de" else "open.md")
    items = _folders(vault, wiki, of(item)) if item else []
    decisions = _folders(vault, wiki, of(decision), domains) if decision else []
    de = lang == "de"
    out["paths"] = {
        "wiki": wiki,
        "items": items[0] if len(items) == 1 else pre + ("offen" if de else "open"),
        "overview": pre + over,
        "log": pre + names.get("log.md", "log.md"),
        "decisions": decisions or [pre + ("entscheidungen" if de else "decisions")],
        "raw_answers": f"{raw}/chat",
        "raw_decisions": f"{raw}/" + ("entscheidungen" if de else "decisions"),
        "raw_thoughts": f"{raw}/" + ("gedanken" if de else "thoughts"),
    }
    if decision:
        say("decisions", "decisions", n=types[decision], folder=", ".join(out["paths"]["decisions"]))
    if dirs:
        out["paths"]["sources"] = dirs
    listed = root / over
    if over.lower() in names and "vault-cockpit" not in listed.read_text(encoding="utf-8", errors="replace"):
        say("questions", "by_hand", file=pre + over)
        hint("h_migrate", file=pre + over)

    fields = Counter(k for _, d, _ in pages for k in d)
    is_source = {p for p in of(source)} | {p for p, _ in in_dirs}
    on_sources = Counter(k for p, d, _ in pages if p in is_source for k in d)
    on_pages = Counter(k for p, d, _ in pages if p not in is_source for k in d)
    pf = {"updated": _field(on_pages, UPDATED, max(1, 0.05 * (len(pages) - len(is_source)))),
          "source_date": _field(on_sources, SOURCE_DATE + UPDATED), "verified": _field(fields, VERIFIED)}
    out["page_fields"] = {k: v for k, v in pf.items() if v}
    if pf["updated"]:
        say("dates", "dates_field", field=pf["updated"])
    rest = [p for p, d, _ in pages if p not in is_source and not reader.date(d.get(pf["updated"]))]
    if len(rest) > 0.02 * len(pages) or (is_source and not pf["source_date"]):
        git = (vault / ".git").exists()
        out["date_fallback"] = ["git", "file"] if git else ["file"]
        say("dates", "dates_git" if git else "dates_file")
        if not git and not pf["updated"]:
            hint("h_file_dates")
    know = {"active_status": [s for s in status if s.lower() in ACTIVE],
            "finished_status": [s for s in status if s.lower() in FINISHED],
            "boost_types": [x for x in types if x.lower() in PROJECT]}
    out["knowledge"] = {k: v for k, v in know.items() if v}

    marks = Counter({m: sum(b.count(m) for _, _, b in pages) for m in MARKERS})
    mark, n = marks.most_common(1)[0]
    if n:
        out["unread_marker"] = mark
        say("unread", "unread", n=n, marker=mark)

    # checks that the existing pages would fail on their first change are relaxed, and said so
    need = config.DEFAULTS["required_fields"]
    base = typed or pages
    known = [k for k in need if base and sum(k in d for _, d, _ in base) >= 0.98 * len(base)]
    if base and known != need:
        out["required_fields"] = known
        if typed:
            hint("h_required", fields=", ".join(k for k in need if k not in known))
    linked = [(p, reader.wiki_links(b)) for p, _, b in pages]
    linked = [(p, x) for p, x in linked if x]
    broken = sum(1 for p, links in linked if any(index.resolve(x, p) is None for x in links))
    if linked and broken > 0.05 * len(linked):
        out["check_links"] = False
        hint("h_links", n=broken, total=len(linked))
    same = sum(1 for i, p in index.path.items() if i != reader.nfc(p.stem))
    if same:
        hint("h_same", n=same)
    if sum(1 for _, _, b in pages if reader.md_links(b)) > len(linked):
        hint("h_mdlinks")
    if logseq:
        hint("h_logseq")
    if (vault / ".git").exists():
        hint("h_git")
    lint = next((x for x in LINTS if (vault / x).exists()), None)
    if lint:
        hint("h_lint", file=lint)
    return _changed(out, config.DEFAULTS, keep={"paths", "types"}), found, hints


def _changed(new, base, keep=()):
    """Only what differs from the defaults; paths and types stay complete because people look them up."""
    out = {}
    for k, v in new.items():
        if k in keep:
            out[k] = v
        elif isinstance(v, dict) and isinstance(base.get(k), dict):
            sub = _changed(v, base[k])
            if sub:
                out[k] = sub
        elif v != base.get(k):
            out[k] = v
    return out


def preview(vault):
    """The settings to read a vault with that has no cockpit.json. Nothing can be written until they are confirmed."""
    cfg = config.load(vault, propose(vault)[0])
    cfg.readonly = True
    return cfg


def missing(vault, proposal):
    """Proposed settings an existing cockpit.json does not mention."""
    own = json.loads((Path(vault) / "cockpit.json").read_text(encoding="utf-8"))
    out = {}
    for k, v in proposal.items():
        if k not in own:
            out[k] = v
        elif isinstance(v, dict) and isinstance(own[k], dict):
            sub = {a: b for a, b in v.items() if a not in own[k] and b != config.DEFAULTS.get(k, {}).get(a)}
            if sub:
                out[k] = sub
    return out


def write(vault, proposal):
    vault = Path(vault).expanduser().resolve()
    with open(vault / "cockpit.json", "x", encoding="utf-8") as f:  # never replaces an existing file
        f.write(dump(proposal) + "\n")
    (vault / proposal["paths"]["wiki"]).mkdir(exist_ok=True)


def dump(obj):
    """JSON with short lists and objects on one line."""
    def one(v, pad):
        flat = json.dumps(v, ensure_ascii=False)
        if not isinstance(v, dict) or len(flat) + len(pad) <= 100:
            return flat
        rows = [f"{pad}  {json.dumps(k, ensure_ascii=False)}: {one(x, pad + '  ')}" for k, x in v.items()]
        return "{\n" + ",\n".join(rows) + f"\n{pad}}}"
    rows = [f"  {json.dumps(k)}: {one(v, '  ')}" for k, v in obj.items()]
    return "{\n" + ",\n".join(rows) + "\n}"


def copy_demo(target):
    shutil.copytree(Path(__file__).parent / "demo_vault", target)
    return Path(target)
