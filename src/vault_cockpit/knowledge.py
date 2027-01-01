"""How reliable the wiki is: pages that fell behind their sources, what changed, what was never read.

Everything here only reads. A *source page* summarises one piece of evidence; a
*knowledge page* is what the agent keeps up to date from many of them.
"""
import datetime as dt
import math
import re
import subprocess

from . import fm, pages as reader, store
from .store import today
from .texts import TEXTS

DATED = re.compile(r"^\d{4}[-_]\d{2}[-_]\d{2}(?:[-_ ]|$)")
_cache = {}  # path -> (stamp, parsed page)
_git_cache = {}  # vault -> (HEAD, dates)


def _list(v):
    return v if isinstance(v, list) else [v] if v else []


def source_types(cfg):
    return ", ".join(_list(cfg["types"]["source"]))


def _read(cfg, p):
    st, marker, mark = p.stat(), cfg["unread_marker"], doubt_mark(cfg)
    stamp = (st.st_mtime_ns, st.st_size, marker, mark.pattern)
    hit = _cache.get(p)
    if hit and hit[0] == stamp:
        return hit[1]
    text = p.read_text(encoding="utf-8", errors="replace")
    data, body, title = reader.parse(p, text)
    names = set(reader.wiki_links(text))
    for k, v in data.items():  # relations kept as plain names, e.g. `projects: [shop-relaunch]`
        if isinstance(v, list) and k not in ("tags", "aliases", "alias", "sources"):
            names |= {str(x).strip("[]") for x in v if x}
    page = {"data": data, "names": names, "paths": set(reader.md_links(text)), "title": title,
            "unread": [l.strip() for l in body.split("\n") if marker in l] if marker else [],
            "doubted": [l.strip() for l in body.split("\n") if mark.search(l)],
            "notes": set(re.findall(re.escape(cfg["paths"]["raw_thoughts"]) + r"/[^\]\[(),\n]+?\.md", text))}
    _cache[p] = (stamp, page)
    return page


class Pages(dict):
    """All pages by id, with the index that follows links between them."""
    index = None

    def targets(self, page):
        """The ids a page links to, in whichever way."""
        base, ix = page["file"], self.index
        out = {ix.resolve(x, base) for x in page["names"]} | {ix.resolve_path(x, base) for x in page["paths"]}
        for x in map(str, _list(page["data"].get("sources"))):  # `sources` may name pages, too
            out.add(ix.resolve_path(x, base) if "/" in x or x.lower().endswith(".md") else ix.resolve(x.strip("[]"), base))
        return out - {None, page["slug"]}


def _git_dates(cfg):
    """First and last commit date of every file, and the files changed since."""
    head = _git(cfg, "rev-parse", "HEAD").strip()
    hit = _git_cache.get(cfg.vault)
    if not hit or hit[0] != head:
        dates, day = {}, ""
        for line in _git(cfg, "log", "--format=%x01%ad", "--date=short", "--name-only", "--no-renames", "--",
                         cfg["paths"]["wiki"]).split("\n"):
            if line.startswith("\x01"):
                day = line[1:]
            elif line:
                k = reader.nfc(line)
                dates[k] = (day, dates.get(k, (day, day))[1])  # newest first, so the last one seen is the oldest
        hit = _git_cache[cfg.vault] = (head, dates)
    changed = _git(cfg, "diff", "--name-only", "--no-renames", "-z", "HEAD", "--", cfg["paths"]["wiki"]).split("\0")
    return hit[1], set(map(reader.nfc, changed))


def _file_dates(cfg):
    """A function that dates a file by git or by the file itself, for pages that carry no date."""
    use, dates, changed = cfg["date_fallback"], {}, set()
    if "git" in use and store.has_git(cfg):
        try:
            dates, changed = _git_dates(cfg)
        except (OSError, RuntimeError, subprocess.SubprocessError):
            pass  # no git, or no commit yet: the file has to do

    def of(p):
        k = reader.nfc(store.rel(cfg, p))
        if k in dates and k not in changed:
            return (*dates[k], "git")
        if "file" not in use and k not in dates:
            return "", "", ""
        st = p.stat()
        day = lambda ts: dt.date.fromtimestamp(ts).isoformat()
        last = day(st.st_mtime)
        first = dates[k][0] if k in dates else day(min(st.st_mtime, getattr(st, "st_birthtime", st.st_mtime)))
        return first, last, "file"
    return of


def scan(cfg):
    """All wiki pages by id, with resolved links in both directions."""
    own = {cfg.path("overview"), cfg.path("log")}
    skip = [cfg.path(k) for k in ("items", "raw_answers", "raw_decisions", "raw_thoughts")]
    wiki, source_dirs, dated = cfg.path("wiki"), set(cfg.source_dirs()), _file_dates(cfg)
    pages = Pages()
    pages.index = ix = reader.Index(cfg.vault, wiki, [p for p in reader.files(cfg)
                                                      if p not in own and not any(d in p.parents for d in skip)])
    for slug, p in ix.path.items():
        page = _read(cfg, p)
        d = page["data"]
        kind = str(d.get("type") or "")
        for name in reader.names(d):
            ix.add_alias(name, slug)
        is_decision = kind == cfg["types"]["decision"]
        updated, src = (reader.date(d.get(cfg.pfield(k))) for k in ("updated", "source_date"))
        src = src or reader.date(p.stem)
        how = "field" if updated else ""
        if not updated or not src:
            first, last, by = dated(p)
            src = src or first
            if not updated:
                updated, how = last, by
        pages[slug] = dict(page, slug=slug, file=p, path=store.rel(cfg, p), type=kind,
                           area=p.parent.relative_to(wiki).as_posix(),
                           domain=d.get("domain") or "", status=str(d.get("status") or ""),
                           is_source=kind in _list(cfg["types"]["source"])
                           or (not is_decision and bool(source_dirs & set(p.parents))),
                           is_decision=is_decision, updated=updated, dated=how,
                           verified=reader.date(d.get(cfg.pfield("verified"))),
                           requested=reader.date(d.get(cfg.pfield("requested"))),
                           rest_until=reader.date(d.get(cfg.pfield("rest_until"))),
                           source_date=src, inbound=set())
    for s, page in pages.items():
        page["out"] = pages.targets(page)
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
            "dated": p["dated"], "requested": p["requested"], "rest_until": p["rest_until"], "doubts": len(p["doubted"]), "inbound": len(p["inbound"]),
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
    ids = [pages.index.resolve(x) for x in reader.wiki_links(line)] + [pages.index.resolve_path(x) for x in reader.md_links(line)]
    return next((x for x in ids if x and pages[x]["is_source"]), None)


def signal_text(cfg, line):
    """A marked line as a sentence, without its bullet and markers."""
    marker = cfg["unread_marker"]
    line = doubt_mark(cfg).sub("", line.replace(marker, "") if marker else line)
    return re.sub(r"^[-*+]\s+", "", line.strip()).strip()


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
                e["signals"].append({"page": p["slug"], "text": signal_text(cfg, line)})
    return sorted(out.values(), key=lambda e: (e["date"], e["slug"]), reverse=True)


def thoughts(cfg):
    d = cfg.path("raw_thoughts")
    return sorted(d.glob("*.md")) if d.is_dir() else []


# -- doubts ---------------------------------------------------------------------

def doubt_mark(cfg):
    """`[doubted: RAW/thoughts/….md]` in any language the cockpit writes."""
    words = "|".join(re.escape(t[k]) for t in TEXTS.values() for k in ("doubt_checked", "doubted"))
    return re.compile(r"\[(" + words + r"): (" + re.escape(cfg["paths"]["raw_thoughts"]) + r"/[^\]]+)\]")


def _doubt_file(cfg, path):
    """What the owner wrote down when they doubted a statement; {} if it is something else."""
    try:
        data, body = fm.parse(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}
    if data.get("kind") != "doubt":
        return {}
    _, _, secs, order = store._sections(body)
    quoted = lambda n: "\n".join(l[1:].strip() for l in (secs[order[n]] if len(order) > n else "").split("\n") if l.startswith(">"))
    first = lambda k: next((data[t[k]] for t in TEXTS.values() if data.get(t[k])), "")
    return {"statement": quoted(0), "why": quoted(1), "source": first("thought_on"), "page": first("raw_regarding"), "date": str(data.get("date") or "")}


def doubts(cfg, pages=None):
    """Statements the owner objected to. state: open (Claude's turn), checked (the owner's turn), lost (the
    page no longer carries the marker, so the objection would be forgotten)."""
    pages = scan(cfg) if pages is None else pages
    checked, mark, out = {t["doubt_checked"] for t in TEXTS.values()}, doubt_mark(cfg), []
    by_path = {p["path"]: p for p in pages.values()}
    seen = {n for p in pages.values() for n in p["notes"]}
    def row(p, raw, state, text):
        said = [f for f in (_doubt_file(cfg, cfg.vault / r) for r in raw) if f]
        src = by_path.get(said[0]["source"]) if said else None
        return {"id": raw[0].rsplit("/", 1)[-1][:-3], "page": p["slug"], "title": p["title"], "path": p["path"], "state": state, "raw": raw,
                "text": text, "was": said[0]["statement"] if said else "", "why": [f["why"] for f in said if f["why"]],
                "date": said[0]["date"] if said else "", "source": src["slug"] if src else ""}
    for p in pages.values():
        for line in p["doubted"]:
            m = mark.search(line)
            out.append(row(p, [x.strip() for x in m.group(2).split(",")], "checked" if m.group(1) in checked else "open", signal_text(cfg, line)))
    for f in thoughts(cfg):
        path = store.rel(cfg, f)
        if path not in seen:
            d = _doubt_file(cfg, f)
            if d and d["page"] in by_path:
                out.append(row(by_path[d["page"]], [path], "lost", d["statement"]))
    return sorted(out, key=lambda d: (d["date"], d["id"]))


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
    rows += [{"kind": "doubt", "id": d["id"], "title": d["text"], "path": d["path"], "text": "\n\n".join(d["why"]), "was": d["was"],
              "marker_missing": d["state"] == "lost", "sources": d["raw"] + ([d["source"]] if d["source"] else [])}
             for d in doubts(cfg, pages) if d["state"] != "checked"]
    linked = {reader.nfc(x).rsplit("/", 1)[-1].removesuffix(".md") for p in pages.values() for x in p["names"] | p["paths"]}
    cited = {x for p in pages.values() for x in [*_list(p["data"].get("sources")), *p["notes"]]}
    for t in thoughts(cfg):  # done as soon as a page links or cites it
        if reader.nfc(t.stem) not in linked and store.rel(cfg, t) not in cited:
            data, body = fm.parse(t.read_text(encoding="utf-8", errors="replace"))
            if data.get("kind") == "doubt":
                continue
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
    if not store.has_git(cfg):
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
    by_path = {reader.nfc(p["path"]): p for p in scan(cfg).values() if _is_knowledge(p) or p["is_decision"]}
    rows = []
    for rec in _git(cfg, "diff", "--numstat", "--no-renames", "-z", base, "--", cfg["paths"]["wiki"]).split("\0"):
        parts = rec.split("\t", 2)
        if len(parts) == 3 and reader.nfc(parts[2]) in by_path and parts[0] != "-":
            rows.append(dict(brief(by_path[reader.nfc(parts[2])]), added=int(parts[0]), removed=int(parts[1])))
    for path in _new_files(cfg):  # not in git yet, so the diff does not know them
        if reader.nfc(path) in by_path:
            rows.append(dict(brief(by_path[reader.nfc(path)]), added=len(_lines(cfg, path)), removed=0))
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
