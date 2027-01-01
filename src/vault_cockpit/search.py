"""Finding things again: questions, decisions, pages, the owner's thoughts and the sources themselves.

Plain words, no index on disk and no model. It leads to a place; reading happens in the vault's own editor. Only without
one (no `obsidian_vault`) the page shows the plain text of a file, or a find would end at a path.
"""
import re
import unicodedata

from . import fm, knowledge, pages as reader, store

LIMIT = 6  # per kind
BIG = 3_000_000  # larger files are exports, not something a person reads
_texts = {}  # path -> (stamp, title, folded title, folded text as bytes)


def _fold(s):
    """Without case and accents: whoever types "koln" finds "Köln"."""
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c))


def _text(p):
    st = p.stat()
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _texts.get(p)
    if not hit or hit[0] != stamp:
        raw = p.read_text(encoding="utf-8", errors="replace")
        title = reader.parse(p, raw)[2] if p.suffix == ".md" else p.stem
        hit = _texts[p] = (stamp, title, _fold(title), _fold(raw).encode("utf-8"))
    return hit


def raw_files(cfg):
    """All readable files with evidence, wherever the vault keeps them."""
    wiki, dirs = cfg.path("wiki"), set()
    for k in ("raw_answers", "raw_decisions", "raw_thoughts"):
        d = cfg.path(k)
        top = cfg.vault / d.relative_to(cfg.vault).parts[0]
        dirs.add(d if top == wiki or top in wiki.parents or wiki == cfg.vault else top)
    out = {}
    for d in dirs:
        for p in (d.rglob("*") if d.is_dir() else ()):
            if p.suffix.lower() in (".md", ".txt") and not any(x.startswith(".") for x in p.relative_to(cfg.vault).parts) and p.is_file() \
                    and p.stat().st_size <= BIG:
                out[p] = True
    return list(out)


def _snippet(text, words, size=150):
    """The first place that holds the most words, cut to one line."""
    best, most = "", 0
    for line in re.split(r"\n+", text):
        low = _fold(line)
        n = sum(w in low for w in words)
        if n > most and not line.startswith("---"):
            best, most = line, n
            if n == len(words):
                break
    best = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]|]*)\]\]", r"\1", best).replace("**", "")
    best = " ".join(re.sub(r"^[#>*+\-|\s]+", "", best).split())
    at = min((i for i in (_fold(best).find(w) for w in words) if i >= 0), default=0)
    start = max(0, at - size // 3)
    if start:  # begin with a whole word
        start = best.find(" ", start, at) + 1 or start
    return ("…" if start else "") + best[start:start + size] + ("…" if len(best) > start + size else "")


def search(cfg, query, every=""):
    """{groups: [{kind, total, rows: [{id, title, path, note}]}]}. A few words all have to occur; of a longer text
    half of them, so that writing a thought shows what is already there. All rows of the kind named in `every`."""
    words = list(dict.fromkeys(w for w in re.findall(r"[\w'’.-]*\w", _fold(query)) if len(w) > 1))
    if not words:
        return {"groups": []}
    long = len(words) > 4
    if long:
        words = [w for w in words if len(w) > 3] or words
    need = max(2, (len(words) + 1) // 2) if long else len(words)
    coded = [w.encode("utf-8") for w in words]
    found = {}

    def look(kind, folded, text, make):
        in_title = sum(w in folded for w in words)
        n = sum(w in text for w in coded)
        if n >= need:
            found.setdefault(kind, []).append((-n, -in_title, make))

    for i in store.items(cfg):
        said, who = i["last_answer"] or {}, (i["asked"] or {}).get("who", "")
        look("item", _fold(i["title"]), _fold(" ".join([i["id"], i["title"], i["text"], i["origin"], i["domain"], *i["pages"], who, said.get("text", ""), said.get("by", "")])).encode("utf-8"),
             dict(id=i["id"], title=i["title"], path=i["path"], status="parked" if i["parked"] else i["status"], who=who,
                  note=", ".join(x for x in [i["domain"], *i["pages"][:2]] if x), date=i["created"]))
    for d in store.decisions(cfg, with_hints=False):
        look("decision", _fold(d["title"]), _fold(" ".join([d["title"], d["subject"], *(s["text"] for s in d["sections"])])).encode("utf-8"),
             dict(id=d["slug"], title=d["title"], path=d["path"], status=d["status"], note="", date=d["decided_on"]))
    for p in knowledge.scan(cfg).values():
        if not p["is_decision"]:
            _, _, folded, text = _text(p["file"])
            look("source" if p["is_source"] else "page", folded + " " + _fold(p["slug"]), text,
                 dict(id=p["slug"], title=p["title"], path=p["path"], file=p["file"], date=p["source_date"] if p["is_source"] else p["updated"]))
    own = cfg.path("raw_thoughts")
    for f in raw_files(cfg):
        _, title, folded, text = _text(f)
        path = store.rel(cfg, f)
        look("thought" if own in f.parents else "raw", folded, text, dict(id=path, title=title, path=path, file=f, date=reader.date(f.stem)))
    out = []
    for kind in ("item", "decision", "page", "thought", "source", "raw"):
        rows = sorted(found.get(kind, []), key=lambda r: r[2]["date"], reverse=True)  # newest first among equals
        rows.sort(key=lambda r: r[:2])
        top = []
        for _, _, r in rows if kind == every else rows[:LIMIT]:
            f = r.pop("file", None)
            if f:
                r["note"] = _snippet(fm.parse(f.read_text(encoding="utf-8", errors="replace"))[1], words)
            top.append(r)
        if top:
            out.append({"kind": kind, "total": len(rows), "rows": top})
    return {"groups": out}


def file_text(cfg, path, page=""):
    """One file of the wiki or the evidence as plain text, by its path or as a page by its name."""
    if page:
        path = knowledge.scan(cfg)[page]["path"]
    f = (cfg.vault / path).resolve()
    if f not in {p["file"].resolve() for p in knowledge.scan(cfg).values()} | {p.resolve() for p in raw_files(cfg)} or cfg.vault not in f.parents:
        raise KeyError(path)
    raw = f.read_text(encoding="utf-8", errors="replace")
    text = (fm.parse(raw)[1] if f.suffix.lower() == ".md" else raw).strip()
    return {"path": store.rel(cfg, f), "title": _text(f)[1], "date": reader.date(f.stem), "text": text[:CUT], "cut": len(text) > CUT}


# -- the source next to a statement ---------------------------------------------

CUT = 60000  # characters of one file on the page
_COMMON = set("aber alle auch dass denn dies diese dieser doch durch eine einen einer eines haben hier ihre kann mehr nach nicht noch oder "
              "quelle sein sich sind über unter wenn werden wird wurde zwischen about been from have into more only other source since than "
              "that their them then there they this were what when which will with your".split())


def _terms(s):
    s = re.sub(r"\[\[[^\]]*\]\]|\((?:Quelle|Source|Gedanke|Thought)[^)]*\)", " ", s)
    return {w for w in re.findall(r"\w{4,}|\d+", _fold(s)) if w not in _COMMON}


def source_text(cfg, slug, statements=()):
    """The evidence behind a source page in its own words, and for each statement the passage it probably
    comes from. That is a guess from shared words: without a clear winner it is None."""
    page = knowledge.scan(cfg).get(slug)
    if page is None or not page["is_source"]:
        raise KeyError(slug)
    files = []
    for s in map(str, knowledge._list(page["data"].get("sources"))):
        f = (cfg.vault / s).resolve()
        if cfg.vault in f.parents and f.suffix.lower() in (".md", ".txt") and f.is_file():
            files.append(f)
    own = not files
    texts = []
    for f in files or [page["file"]]:
        raw = f.read_text(encoding="utf-8", errors="replace")
        texts.append({"path": store.rel(cfg, f), "text": (fm.parse(raw)[1] if f.suffix.lower() == ".md" else raw).strip()})
    parts = [" ".join(p.split()) for x in texts for p in re.split(r"\n\s*\n|\n(?=[-*+|#] ?)", x["text"]) if p.strip() and not p.startswith("#")]
    terms = [(p, _terms(p)) for p in parts]
    def passage(statement):
        want = _terms(statement)
        best = max(((len(want & have), -len(p), p) for p, have in terms), default=(0, 0, ""))
        return best[2][:900] if best[0] >= 2 and best[0] >= len(want) * .3 else None
    for x in texts:
        x["cut"], x["text"] = len(x["text"]) > CUT, x["text"][:CUT]
    return {"own": own, "files": texts, "passages": [passage(s) for s in statements]}
