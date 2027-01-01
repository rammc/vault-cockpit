"""Tidying up the fields of many pages: the agent suggests, the owner confirms, the cockpit writes.

Three kinds of change, all of them limited to the header of a page:

    merge   the words `words` of a field become `to`, on every page
    set     a page gets a field it does not have yet
    move    a page names something in the wrong field: it moves to the field `to`, or goes if `to` is empty

Suggestions wait in `.vault-cockpit/cleanup.json`. That folder is a workbench, not part of the wiki: git
ignores it, and it can be deleted at any time.
"""
import hashlib
import json
import os

from . import fm, knowledge
from .actions import Invalid, _need, log
from .store import today
from .texts import T
from .txn import Transaction, builtin_check

KINDS = ("merge", "set", "move")
PROTECTED = {"id", "title", "sources", "aliases", "alias"}


# -- the workbench ------------------------------------------------------------

def _file(cfg):
    return cfg.vault / ".vault-cockpit" / "cleanup.json"


def _load(cfg):
    try:
        d = json.loads(_file(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return {"next": 1, "open": [], "declined": [], "undo": None, **(d if isinstance(d, dict) else {})}


def _save(cfg, d):
    write_json(_file(cfg), d)


def write_json(f, d):
    f.parent.mkdir(exist_ok=True)
    if not (f.parent / ".gitignore").exists():
        (f.parent / ".gitignore").write_text("*\n", encoding="utf-8")
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


def _key(s):
    return [s["kind"], s["field"], s["page"], sorted([*s["words"], s["to"]]) if s["kind"] == "merge" else [*s["words"], s["to"]]]


def count(cfg):
    return len(_load(cfg)["open"])


# -- what a suggestion changes ---------------------------------------------------

def _word(field, x):
    return str(x).strip().lstrip("#") if field == "tags" else str(x).strip()


def _change(s, data):
    """The new values of the fields a suggestion changes on one page; {} if it changes nothing."""
    field, v = s["field"], data.get(s["field"])
    if s["kind"] == "set":
        return {} if v not in (None, "", []) else {field: s["to"]}
    if s["kind"] == "merge":
        if not isinstance(v, list):
            return {field: s["to"]} if isinstance(v, str) and _word(field, v) in s["words"] else {}
        if not any(_word(field, x) in s["words"] for x in v):
            return {}
        return {field: list(dict.fromkeys(s["to"] if _word(field, x) in s["words"] else x for x in v))}
    gone = [x for x in knowledge._list(v) if str(x).strip("[] ") in s["words"]]
    if not gone:
        return {}
    out = {field: [x for x in v if x not in gone] if isinstance(v, list) else None}
    if s["to"]:
        out[s["to"]] = list(dict.fromkeys([*knowledge._list(data.get(s["to"])), *gone]))
    return out


def _pages(cfg, s, pages):
    """Decisions are sealed, so they are never part of it."""
    rows = [pages[s["page"]]] if s["page"] in pages else [] if s["page"] else pages.values()
    return [p for p in rows if not p["is_decision"]]


def _check(cfg, s, pages):
    protected = PROTECTED | set(cfg["page_fields"].values())
    if s["kind"] not in KINDS:
        raise Invalid(f"unknown kind {s['kind']}")
    if s["field"] in protected or (s["kind"] == "move" and s["to"] in protected):
        raise Invalid("this field is not part of tidying up")
    if "\n" in s["to"] or len(s["to"]) > 600:
        raise Invalid("the new value has to be one line of at most 600 characters")
    if s["kind"] != "merge" and s["page"] not in pages:
        raise Invalid(f"page not found: {s['page']}")
    if s["kind"] != "set" and not s["words"]:
        raise Invalid("words are missing")
    if s["kind"] != "move":
        _need(s["to"], "the new value")
    if s["kind"] == "merge" and s["to"] in s["words"]:
        raise Invalid("a word cannot become itself")
    if not any(_change(s, p["data"]) for p in _pages(cfg, s, pages)):
        raise Invalid("this would change nothing")


# -- for the agent ------------------------------------------------------------

def suggest(cfg, kind, field, reason, to="", words=(), page=""):
    pages = knowledge.scan(cfg)
    field = _need(field, "field")
    s = {"kind": kind, "field": field, "page": (pages.index.resolve(page) or page) if page and kind != "merge" else "",
         "words": list(dict.fromkeys(_word(field, w) for w in words if w.strip())), "to": _word(field, to) if kind == "merge" else to.strip(),
         "reason": _need(reason, "reason")}
    if cfg.readonly:
        raise Invalid("confirm the settings of this vault first")
    _check(cfg, s, pages)
    d = _load(cfg)
    if _key(s) in d["declined"]:
        raise Invalid("the human has already declined this")
    for o in d["open"]:
        same = {*o["words"], o["to"]} & {*s["words"], s["to"]} if kind == "merge" else kind == "set" or set(o["words"]) & set(s["words"])
        if same and (o["kind"], o["field"], o["page"]) == (kind, field, s["page"]):
            raise Invalid(f"already suggested: {o['id']}")
    s["id"] = f"C-{d['next']}"
    d["next"] += 1
    d["open"].append(s)
    _save(cfg, d)
    return {"id": s["id"], "pages": sum(bool(_change(s, p["data"])) for p in _pages(cfg, s, pages))}


# -- for the owner ------------------------------------------------------------

def overview(cfg):
    pages, d = knowledge.scan(cfg), _load(cfg)
    rows = []
    for s in d["open"]:
        hit = []
        for p in _pages(cfg, s, pages):
            # for a merge every page with one of the words, so that the count is right whichever word stays
            words = [w for w in [*s["words"], s["to"]] if any(_word(s["field"], x) == w for x in knowledge._list(p["data"].get(s["field"])))] \
                if s["kind"] == "merge" else []
            if words or (s["kind"] != "merge" and _change(s, p["data"])):
                hit.append({"slug": p["slug"], "title": p["title"], "words": words})
        rows.append({**s, "title": pages[s["page"]]["title"] if s["page"] in pages else "", "pages": hit})
    u = d["undo"]
    return {"open": rows, "undo": u and {"date": u["date"], "changes": len(u["applied"]), "pages": len(u["pages"])}}


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _write(cfg, tx, texts):
    """Write whole pages. Problems these pages had before do not count against the change."""
    files = list(texts)
    tx.accepted = set(builtin_check(cfg, files))
    stamps = {p: p.stat() for p in files}
    for p, text in texts.items():
        tx.write(p, text)
        if "file" in cfg["date_fallback"]:  # where the file date says how old a page is, tidying up must not make it new
            os.utime(p, ns=(stamps[p].st_atime_ns, stamps[p].st_mtime_ns + 10 ** 9))


def apply(cfg, changes):
    """changes: [{id, to?}]. `to` is the owner's own choice: the word that stays, or another text."""
    d = _load(cfg)
    known, pages, chosen = {s["id"]: s for s in d["open"]}, knowledge.scan(cfg), []
    for c in changes:
        s = dict(known[c["id"]])
        to = str(c.get("to") or s["to"]).strip()
        if to != s["to"] and s["kind"] == "move":
            raise Invalid("only the word or the text can be changed")
        if to != s["to"] and s["kind"] == "merge":
            if to not in s["words"]:
                raise Invalid(f"{to} is not one of the words")
            s["words"] = [w for w in [*s["words"], s["to"]] if w != to]
        s["to"] = to
        _check(cfg, s, pages)
        chosen.append(s)
    if not chosen:
        raise Invalid("nothing selected")
    t, data, new = T(cfg), {}, {}
    for s in chosen:
        for p in _pages(cfg, s, pages):
            now = data.get(p["slug"], p["data"])
            fields = _change(s, now)
            if fields:
                data[p["slug"]] = {**now, **fields}
                new.setdefault(p["slug"], {}).update(fields)
    with Transaction(cfg, f"cockpit: tidy up {len(new)} pages") as tx:
        texts = {}
        for slug, fields in new.items():
            p = pages[slug]["file"].resolve()
            texts[p] = fm.set_fields(p.read_text(encoding="utf-8"), **fields)
        _write(cfg, tx, texts)
        lines = "\n".join(f"- {_line(s)}" for s in chosen)
        log(tx, cfg, t["tidy"], f"{t['tidy_done'].format(n=len(new))}\n{lines}")
        tx.result = out = {}
    undo = {"date": today(), "applied": [known[s["id"]] for s in chosen],
            "pages": {tx.rel(p): {"before": tx.before[p].decode("utf-8"), "after": _sha(p.read_bytes())} for p in texts}}
    done = {s["id"] for s in chosen}
    fresh = _load(cfg)  # the agent may have added something meanwhile
    _save(cfg, {**fresh, "open": [s for s in fresh["open"] if s["id"] not in done], "undo": undo})
    return {**out, "pages": len(new)}


def _line(s):
    if s["kind"] == "merge":
        return f"{s['field']}: {', '.join(s['words'])} → {s['to']}"
    if s["kind"] == "set":
        return f"[[{s['page']}]]: {s['field']} +"
    return f"[[{s['page']}]]: {', '.join(s['words'])}, {s['field']} → {s['to'] or '–'}"


def decline(cfg, id_):
    d = _load(cfg)
    s = next((s for s in d["open"] if s["id"] == id_), None)
    if s is None:
        raise KeyError(id_)
    _save(cfg, {**d, "open": [o for o in d["open"] if o is not s], "declined": [*d["declined"], _key(s)]})
    return {"declined": id_}


def undo(cfg):
    """Put the pages of the last round back. Pages somebody changed since then stay as they are."""
    d = _load(cfg)
    u = d["undo"]
    if not u:
        raise Invalid("there is nothing to undo")
    texts, kept = {}, 0
    for rel, page in u["pages"].items():
        p = (cfg.vault / rel).resolve()
        if p.is_file() and _sha(p.read_bytes()) == page["after"]:
            texts[p] = page["before"]
        else:
            kept += 1
    t = T(cfg)
    if texts:
        with Transaction(cfg, f"cockpit: undo tidying up {len(texts)} pages") as tx:
            _write(cfg, tx, texts)
            log(tx, cfg, t["tidy"], t["tidy_undone"].format(n=len(texts)))
    fresh = _load(cfg)
    _save(cfg, {**fresh, "open": [*u["applied"], *fresh["open"]], "undo": None})
    return {"pages": len(texts), "kept": kept}
