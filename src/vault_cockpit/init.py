"""First steps: read a vault, propose a `cockpit.json`, and open the demo vault.

The proposal is derived from the pages themselves. Every finding says what it is
based on, so that the owner can judge it before anything is written.
"""
import json
import os
import re
import shutil
from collections import Counter
from pathlib import Path

from . import config, fm

SKIP = {"node_modules", "venv", "__pycache__", "templates", "template"}
RAW = {"raw"}
SOURCE = ["source", "sources", "quelle", "reference", "literature", "clipping", "article"]
DECISION = ["decision", "entscheidung", "adr"]
ITEM = ["open", "open-item", "offen", "open-question"]
PROJECT = ["project", "projekt"]
ACTIVE = ["active", "aktiv", "in progress", "in-progress", "ongoing", "laufend"]
FINISHED = ["finished", "done", "archived", "closed", "completed", "abgeschlossen", "erledigt", "archiviert"]
UPDATED = ["updated", "last_updated", "modified", "last_modified", "aktualisiert", "geaendert", "date", "datum"]
SOURCE_DATE = ["source_date", "published", "quelldatum", "date", "datum"]
VERIFIED = ["last_verified", "verified", "geprueft"]
MARKERS = ["[unread]", "[not read]", "[nicht gelesen]", "[ungelesen]"]
OVERVIEWS = ["open.md", "open-questions.md", "questions.md", "offen.md", "offene-fragen.md", "offene-punkte.md"]
LINTS = ["_tools/lint.py", "tools/lint.py", "scripts/lint.py"]
WORDS = {"en": re.compile(r"\b(the|and|is|not|with|of|for)\b", re.I),
         "de": re.compile(r"\b(der|die|das|und|ist|nicht|mit|für)\b", re.I)}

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


def _files(vault):
    out = []
    for root, dirs, names in os.walk(vault):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in SKIP)
        out += [Path(root) / n for n in sorted(names) if n.endswith(".md")]
        if len(out) > 50000:
            raise RuntimeError(f"{vault} has too many files for a vault; pass the vault folder with --vault")
    return out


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
    return name if n >= 0.8 * sum(tops.values()) else "."


def _pick(counter, words):
    """The most frequent of the known words, in the vault's own spelling."""
    hits = {v: n for v, n in counter.items() if v.lower() in words}
    return max(hits, key=hits.get) if hits else None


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
    files = _files(vault)
    wiki = _wiki_folder(vault, files)
    root = vault / wiki
    raw = next((d.name for d in sorted(vault.iterdir()) if d.is_dir() and d.name.lower() in RAW), "RAW")
    out, found, hints = {}, [], []

    pages = []
    for p in files:
        rel = p.relative_to(vault).parts
        if (wiki != "." and rel[0] != wiki) or rel[0] == raw:
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        data, body = fm.parse(text)
        pages.append((p, data, body))
    found.append(("Pages", f"{len(pages)} in {wiki if wiki != '.' else 'the vault folder'}"))
    typed = [x for x in pages if x[1].get("type")]
    types = Counter(str(d["type"]) for _, d, _ in typed)
    status = Counter(str(d["status"]) for _, d, _ in pages if d.get("status"))

    score = {k: sum(len(rx.findall(b[:3000])) for _, _, b in pages[:400]) for k, rx in WORDS.items()}
    lang = "de" if score["de"] > score["en"] else "en"
    found.append(("Language", {"en": "English", "de": "German"}[lang]))
    if lang == "de":
        out["ui_language"] = out["vault_language"] = "de"

    source, decision, item = _pick(types, SOURCE), _pick(types, DECISION), _pick(types, ITEM)
    kinds = {"item": item or ("offen" if lang == "de" else "open"),
             "decision": decision or ("entscheidung" if lang == "de" else "decision"),
             "source": source or ("quelle" if lang == "de" else "source")}
    out["types"] = kinds
    of = lambda kind: [p for p, d, _ in typed if str(d["type"]) == kind]
    if source:
        found.append(("Source pages", f"{types[source]} with the type “{source}”"))
    else:
        hints.append("No source pages found. The cockpit can only tell which pages fall behind if pages about sources "
                     "share a type. Set types.source once they do.")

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
        found.append(("Domains", ", ".join(domains)))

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
        found.append(("Decisions", f"{types[decision]} in {', '.join(out['paths']['decisions'])}"))
    listed = root / over
    if over.lower() in names and "vault-cockpit" not in listed.read_text(encoding="utf-8", errors="replace"):
        found.append(("Open questions", f"a list kept by hand in {pre}{over}"))
        hints.append(f"Run `migrate` before you use the cockpit. It turns {pre}{over} into one file per question.")

    fields = Counter(k for _, d, _ in pages for k in d)
    on_sources = Counter(k for _, d, _ in typed if str(d["type"]) == source for k in d)
    pf = {"updated": next((k for k in UPDATED if fields[k]), None),
          "source_date": next((k for k in SOURCE_DATE if on_sources[k]), None),
          "verified": next((k for k in VERIFIED if fields[k]), None)}
    out["page_fields"] = {k: v for k, v in pf.items() if v}
    if not pf["updated"]:
        hints.append("No page has a date like `updated`. Without one the cockpit cannot tell how old a page is.")
    know = {"active_status": [s for s in status if s.lower() in ACTIVE],
            "finished_status": [s for s in status if s.lower() in FINISHED],
            "boost_types": [x for x in types if x.lower() in PROJECT]}
    out["knowledge"] = {k: v for k, v in know.items() if v}

    marks = Counter({m: sum(b.count(m) for _, _, b in pages) for m in MARKERS})
    mark, n = marks.most_common(1)[0]
    if n:
        out["unread_marker"] = mark
        found.append(("Unread signals", f"{n} marked {mark}"))

    # checks that the existing pages would fail on their first change are relaxed, and said so
    need = config.DEFAULTS["required_fields"]
    known = [k for k in need if typed and sum(k in d for _, d, _ in typed) >= 0.98 * len(typed)]
    if typed and known != need:
        out["required_fields"] = known
        hints.append(f"Pages do not always have: {', '.join(k for k in need if k not in known)}. "
                     "These fields are not required.")
    stems = {p.stem for p, _, _ in pages}
    linked = [b for _, _, b in pages if fm.links(b)]
    broken = sum(1 for b in linked if any(x not in stems and not x.startswith("attachments/") for x in fm.links(b)))
    if linked and broken > 0.05 * len(linked):
        out["check_links"] = False
        hints.append(f"{broken} of {len(linked)} pages link to pages that do not exist, so links are not checked.")
    plain = sum(1 for _, _, b in pages if re.search(r"\]\([^)\s]+\.md\)", b))
    if plain > len(linked):
        hints.append("Most links are written as [text](page.md). The cockpit reads and writes [[wiki links]], so it does "
                     "not see these connections, and tools without wiki links show its own as plain text.")

    if (vault / ".obsidian").is_dir():
        out["obsidian_vault"] = vault.name
        found.append(("Obsidian", "links open in Obsidian"))
    if (vault / ".git").exists():
        hints.append('Git found. Set "git": {"commit": true} if every action should become a commit.')
    lint = next((x for x in LINTS if (vault / x).exists()), None)
    if lint:
        hints.append(f"Found {lint}. To run it with every change, set commands.lint (see docs/REFERENCE.md).")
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
