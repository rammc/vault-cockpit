"""How reliable the wiki is: pages that fell behind their sources, what changed, what was never read.

Everything here only reads. A *source page* summarises one piece of evidence; a
*knowledge page* is what the agent keeps up to date from many of them.
"""
import datetime as dt
import math
import re
import subprocess

from . import fm, store
from .store import today

DATED = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:-|$)")
_cache = {}  # path -> (stamp, parsed page)


def _list(v):
    return v if isinstance(v, list) else [v] if v else []


def source_types(cfg):
    return ", ".join(_list(cfg["types"]["source"]))


def _date(v):
    m = DATED.match(str(v or "")[:10])
    return m.group(1) if m else ""


def _read(cfg, p):
    st = p.stat()
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _cache.get(p)
    if hit and hit[0] == stamp:
        return hit[1]
    text = p.read_text(encoding="utf-8", errors="replace")
    data, body = fm.parse(text)
    links = {x.strip() for x in fm.LINK.findall(text)}
    for k, v in data.items():  # relations kept as plain names, e.g. `projects: [shop-relaunch]`
        if isinstance(v, list) and k not in ("tags", "aliases", "sources"):
            links |= {str(x) for x in v if x}
    marker = cfg["unread_marker"]
    page = {"data": data, "links": links - {p.stem}, "title": data.get("title") or p.stem,
            "unread": [l.strip() for l in body.split("\n") if marker in l] if marker else []}
    _cache[p] = (stamp, page)
    return page


def scan(cfg):
    """All wiki pages by name, with resolved links in both directions."""
    wiki, own = cfg.path("wiki"), {cfg.path("overview"), cfg.path("log")}
    items = cfg.path("items")
    raw = [cfg.path(k) for k in ("raw_answers", "raw_decisions", "raw_thoughts")]
    pages = {}
    for p in wiki.rglob("*.md"):
        if p in own or items in p.parents or any(r in p.parents for r in raw):
            continue
        page = _read(cfg, p)
        d = page["data"]
        kind = str(d.get("type") or "")
        pages[p.stem] = dict(page, slug=p.stem, path=store.rel(cfg, p), type=kind,
                             area=p.parent.relative_to(wiki).as_posix(),
                             domain=d.get("domain") or "", status=str(d.get("status") or ""),
                             is_source=kind in _list(cfg["types"]["source"]),
                             is_decision=kind == cfg["types"]["decision"],
                             updated=_date(d.get(cfg.pfield("updated"))),
                             verified=_date(d.get(cfg.pfield("verified"))),
                             requested=_date(d.get(cfg.pfield("requested"))),
                             rest_until=_date(d.get(cfg.pfield("rest_until"))),
                             source_date=_date(d.get(cfg.pfield("source_date"))) or _date(p.stem),
                             inbound=set())
    for s, page in pages.items():
        page["out"] = {x for x in page["links"] if x in pages}
        for x in page["out"]:
            pages[x]["inbound"].add(s)
    return pages


def _is_knowledge(p):
    return bool(p["updated"]) and not p["is_source"] and not p["is_decision"]


def _checked(p):
    return max(p["updated"], p["verified"])


def newer_sources(pages, p):
    """Source pages that refer to p, are younger than its last check, and that p does not cite."""
    own, since, now = set(_list(p["data"].get("sources"))), _checked(p), today()
    out = [pages[s] for s in p["inbound"] if pages[s]["is_source"] and since < pages[s]["source_date"] <= now
           and s not in p["out"] and not own & set(_list(pages[s]["data"].get("sources")))]
    return sorted(out, key=lambda s: (s["source_date"], s["slug"]), reverse=True)


def stale(cfg, pages=None):
    """Knowledge pages behind their sources, the most important first. Snapshots with a date in
    the name, finished pages, resting pages and pages already queued for the agent are left out."""
    pages = scan(cfg) if pages is None else pages
    k, rows = cfg["knowledge"], []
    for p in pages.values():
        if (not _is_knowledge(p) or p["requested"] or p["rest_until"] > today() or DATED.match(p["slug"])
                or p["status"] in k["finished_status"]):
            continue
        new = newer_sources(pages, p)
        if not new:
            continue
        # a source that touches many pages (a weekly scan) says less about each of them
        weight = sum(1 / math.sqrt(len(s["out"]) or 1) for s in new) * (1 + math.log10(1 + len(p["inbound"])))
        if p["type"] in k["boost_types"] and p["status"] in k["active_status"]:
            weight *= 1.5
        rows.append((weight, p, new))
    rows.sort(key=lambda r: (-r[0], r[1]["slug"]))
    return [dict(brief(p), new_sources=[{"slug": s["slug"], "title": s["title"], "date": s["source_date"],
                                         "path": s["path"], "summary": s["data"].get("summary") or ""} for s in new])
            for _, p, new in rows]


def brief(p):
    return {"slug": p["slug"], "title": p["title"], "path": p["path"], "type": p["type"], "area": p["area"],
            "domain": p["domain"], "status": p["status"], "updated": p["updated"], "verified": p["verified"],
            "requested": p["requested"], "rest_until": p["rest_until"], "inbound": len(p["inbound"]),
            "summary": p["data"].get("summary") or ""}


def rest_date(cfg):
    return (dt.date.today() + dt.timedelta(days=cfg["knowledge"]["rest_days"])).isoformat()


def due_today(cfg, pages, rows):
    """The day's share of stale pages. What was handled today counts, so the list really ends."""
    done = sum(1 for p in pages.values() if today() in (p["verified"], p["requested"]) or p["rest_until"] == rest_date(cfg))
    return rows[:max(0, cfg["knowledge"]["per_day"] - done)]


# -- reading ------------------------------------------------------------------

def signal_source(pages, line):
    """The source an unread line belongs to: the first source page it links."""
    return next((x.strip() for x in fm.LINK.findall(line) if pages.get(x.strip(), {}).get("is_source")), None)


def unread(cfg, pages=None):
    """Sources whose signals still carry the unread marker, newest first."""
    pages = scan(cfg) if pages is None else pages
    marker, out = cfg["unread_marker"], {}
    for p in pages.values():
        if p["is_source"]:
            continue
        for line in p["unread"]:
            src = signal_source(pages, line)
            if src:
                s = pages[src]
                e = out.setdefault(src, {"slug": src, "title": s["title"], "date": s["source_date"], "path": s["path"],
                                         "summary": s["data"].get("summary") or "", "signals": []})
                e["signals"].append({"page": p["slug"], "text": re.sub(r"^[-*+]\s+", "", line.replace(marker, "").strip())})
    return sorted(out.values(), key=lambda e: (e["date"], e["slug"]), reverse=True)


def thoughts(cfg):
    d = cfg.path("raw_thoughts")
    return sorted(d.glob("*.md")) if d.is_dir() else []


# -- the agent's inbox --------------------------------------------------------

def inbox(cfg, pages=None):
    pages = scan(cfg) if pages is None else pages
    rows = [{"kind": "item", "id": i["id"], "title": i["title"], "status": i["status"], "path": i["path"],
             "pages": i["pages"], "answer": i["last_answer"], "sources": i["sources"]}
            for i in store.items(cfg) if i["integrate"]]
    rows += [{"kind": "decision", "id": d["slug"], "title": d["title"], "status": d["status"], "path": d["path"],
              "sources": d["sources"]} for d in store.decisions(cfg, with_hints=False) if d["integrate"]]
    rows += [{"kind": "page", "id": p["slug"], "title": p["title"], "path": p["path"],
              "sources": [s["path"] for s in newer_sources(pages, p)]}
             for p in sorted(pages.values(), key=lambda p: p["slug"]) if p["requested"]]
    linked = {x for p in pages.values() for x in p["links"]}
    cited = {x for p in pages.values() for x in _list(p["data"].get("sources"))}
    for t in thoughts(cfg):  # done as soon as a page links or cites it
        if t.stem not in linked and store.rel(cfg, t) not in cited:
            data, body = fm.parse(t.read_text(encoding="utf-8", errors="replace"))
            rows.append({"kind": "thought", "id": t.stem, "title": data.get("title") or t.stem,
                         "path": store.rel(cfg, t), "text": body.strip(), "sources": []})
    return rows


# -- what changed ---------------------------------------------------------------

def areas(cfg, pages, rows):
    """Per area: how many pages changed lately, how many fell behind, how much new input arrived."""
    now, behind, out = dt.date.today(), {r["slug"] for r in rows}, {}
    age = lambda d: (now - dt.date.fromisoformat(d)).days
    for p in pages.values():
        if not _is_knowledge(p):
            continue
        a = out.setdefault(p["area"], {"area": p["area"], "domain": p["domain"], "pages": 0, "d7": 0, "d30": 0,
                                       "d90": 0, "older": 0, "behind": 0, "last": ""})
        n = age(p["updated"])
        a["pages"] += 1
        a["d7" if n <= 7 else "d30" if n <= 30 else "d90" if n <= 90 else "older"] += 1
        a["behind"] += p["slug"] in behind
        a["last"] = max(a["last"], p["updated"])
    return sorted(out.values(), key=lambda a: a["area"])


def overview(cfg):
    pages = scan(cfg)
    rows = stale(cfg, pages)
    count = {r["slug"]: len(r["new_sources"]) for r in rows}
    return {"areas": areas(cfg, pages, rows), "stale": rows,
            "pages": [dict(brief(p), behind=count.get(p["slug"], 0)) for p in pages.values() if _is_knowledge(p)]}


def _git(cfg, *args):
    r = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=cfg.vault, input="", capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[:300] or "git failed")
    return r.stdout


def _base(cfg, days):
    """The last commit before the period, or the empty tree if the vault is younger."""
    if not (cfg.vault / ".git").exists():
        return None
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    rev = _git(cfg, "rev-list", "-1", f"--before={since}T00:00:00", "HEAD").strip()
    return rev or _git(cfg, "hash-object", "-t", "tree", "--stdin").strip() or None


def _new_files(cfg):
    return _git(cfg, "ls-files", "--others", "--exclude-standard", "-z", "--", cfg["paths"]["wiki"]).split("\0")


def _lines(cfg, path):
    return (cfg.vault / path).read_text(encoding="utf-8", errors="replace").splitlines()


def changes(cfg, days):
    """Knowledge pages and decisions whose content changed in the last days, from git."""
    base = _base(cfg, days)
    if base is None:
        return {"git": False, "rows": []}
    by_path = {p["path"]: p for p in scan(cfg).values() if _is_knowledge(p) or p["is_decision"]}
    rows = []
    for rec in _git(cfg, "diff", "--numstat", "--no-renames", "-z", base, "--", cfg["paths"]["wiki"]).split("\0"):
        parts = rec.split("\t", 2)
        if len(parts) == 3 and parts[2] in by_path and parts[0] != "-":
            rows.append(dict(brief(by_path[parts[2]]), added=int(parts[0]), removed=int(parts[1])))
    for path in _new_files(cfg):  # not in git yet, so the diff does not know them
        if path in by_path:
            rows.append(dict(brief(by_path[path]), added=len(_lines(cfg, path)), removed=0))
    rows.sort(key=lambda r: (r["removed"], r["added"]), reverse=True)
    return {"git": True, "rows": rows}


def diff(cfg, slug, days):
    """One page as text runs: [kind, text] with kind same, add, del, line or gap."""
    page, base = scan(cfg).get(slug), _base(cfg, days)
    if page is None or base is None:
        raise KeyError(slug)
    if page["path"] in _new_files(cfg):
        out = [["gap", ""]] + [r for l in _lines(cfg, page["path"]) for r in (["add", l], ["line", ""])]
        return {"slug": slug, "title": page["title"], "path": page["path"], "runs": out[:4000], "cut": len(out) > 4000}
    out, started = [], False
    for line in _git(cfg, "diff", "--word-diff=porcelain", "--no-renames", "-U0", base, "--", page["path"]).split("\n"):
        if line.startswith("@@"):
            started = True
            out.append(["gap", ""])
        elif started and line[:1] in (" ", "+", "-"):
            out.append([{" ": "same", "+": "add", "-": "del"}[line[0]], line[1:]])
        elif started and line == "~":
            out.append(["line", ""])
    return {"slug": slug, "title": page["title"], "path": page["path"], "runs": out[:4000], "cut": len(out) > 4000}
