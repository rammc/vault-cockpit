"""Every change the cockpit can make. Each one is a single transaction.

Rule of thumb: whatever a human says goes verbatim into a new RAW file first,
the wiki only references it.
"""
import re
import unicodedata

from . import fm, store
from .store import today
from .texts import T
from .txn import Transaction


class Invalid(Exception):
    pass


# -- helpers ------------------------------------------------------------------

def slugify(s, limit=60):
    s = s.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return s[:limit].rstrip("-") or "eintrag"


def _speaker(cfg):
    return cfg["owner_name"] or cfg["owner_default"]


def _quote_block(text):
    return "\n".join("> " + l if l.strip() else ">" for l in text.strip().split("\n"))


def add_history(cfg, text, line):
    head = f"## {T(cfg)['history']}"
    entry = f"- {today()} {line}"
    if head in text:
        a = text.index(head) + len(head)
        nxt = text.find("\n## ", a)
        if nxt == -1:
            return text.rstrip("\n") + "\n" + entry + "\n"
        return text[:nxt].rstrip("\n") + "\n" + entry + "\n" + text[nxt:]
    return text.rstrip("\n") + f"\n\n{head}\n\n{entry}\n"


def log(tx, cfg, target, text):
    tx.append(cfg.path("log"), f"\n## [{today()}] {T(cfg)['log_kind']} | {target}\n{text}\n")


def _add_source(data_sources, raw):
    src = list(data_sources or [])
    if raw not in src:
        src.append(raw)
    return src


def _dictated(cfg, dictated, statement):
    """What was said, if the stored wording differs from it. One paragraph, so that no line can pass for a quote."""
    said = " ".join(str(dictated or "").split())
    return f"\n## {T(cfg)['raw_dictated']}\n\n{said.lstrip('> ')}\n" if said and said != " ".join(statement.split()) else ""


def raw_answer(tx, cfg, item, statement, title=None, dictated="", said_by=""):
    t, me = T(cfg), _speaker(cfg)
    data = {
        "title": title or t["raw_answer_title"].format(id=item["id"], title=item["title"]),
        "date": today(),
        t["raw_from"]: said_by or me,
        "channel": cfg["channel"],
        t["raw_regarding"]: item["path"],
    }
    if said_by:
        data[t["raw_recorded_by"]] = me
    head = t["raw_answer_by"].format(who=said_by, me=me) if said_by else t["raw_answer"]
    body = (f"\n## {t['raw_question'].format(id=item['id'])}\n\n{item['title']}\n\n"
            f"## {head}\n\n{_quote_block(statement)}\n{_dictated(cfg, dictated, statement)}")
    name = f"{today()}-{item['id'].lower()}.md"
    return tx.rel(tx.create(cfg.path("raw_answers") / name, fm.render(data, body, set())))


def raw_decision(tx, cfg, slug, title, statement, occasion="", dictated="", decided_by=""):
    t, me = T(cfg), _speaker(cfg)
    data = {
        "title": title,
        "date": today(),
        "decided_by": decided_by or me,
        "channel": cfg["channel"],
        "note": t["raw_note"],
    }
    if decided_by and decided_by != me:
        data[t["raw_recorded_by"]] = me
    body = ""
    if occasion.strip():
        body += f"\n## {t['raw_occasion']}\n\n{occasion.strip()}\n"
    body += f"\n## {t['raw_statement']}\n\n{_quote_block(statement)}\n{_dictated(cfg, dictated, statement)}"
    name = slug if slug.startswith(f"{today()}-") else f"{today()}-{slug}"
    return tx.rel(tx.create(cfg.path("raw_decisions") / f"{name}.md", fm.render(data, body, set())))


def _update_item(tx, cfg, item_id, history_line, raw=None, **fields):
    p = store.item_path(cfg, item_id)
    text = p.read_text(encoding="utf-8")
    data, _ = fm.parse(text)
    fields["updated"] = today()
    if raw:
        fields["sources"] = _add_source(data.get("sources"), raw)
    mapped = {}
    for k, v in fields.items():
        mapped[cfg.ifield(k) if k in cfg["item_fields"] else k] = v
    text = fm.set_fields(text, **mapped)
    if history_line:
        text = add_history(cfg, text, history_line)
    tx.write(p, text)
    return p


def _need(value, what):
    if not value or not str(value).strip():
        raise Invalid(f"{what} is required")
    return str(value).strip()


def _result(tx, **extra):
    # the transaction fills in the final file list (overview, index) when it closes
    tx.result = dict(files=tx.files(), **extra)
    return tx.result


# -- open items -----------------------------------------------------------------

def create_item(cfg, title, text="", domain="", pages=(), owner="", decision="", origin=""):
    t = T(cfg)
    title = _need(title, "title")
    if decision:
        store.decision_path(cfg, decision)  # a hint on a decision that does not exist would never be seen
    if not domain and pages:
        page = store.wiki_pages(cfg).get(pages[0])
        domain = store.page_domain(cfg, page) if page else ""
    with Transaction(cfg, f"cockpit: new open item “{title[:50]}”") as tx:
        item_id = store.next_id(cfg)
        f = cfg.ifield
        data = {
            "id": item_id,
            "title": title,
            "type": cfg["types"]["item"],
            "domain": domain or cfg["default_domain"],
            "status": cfg.ist("open"),
            f("owner"): owner or cfg["owner_default"],
            f("created"): today(),
            f("origin"): origin or cfg["channel"],
            f("pages"): list(pages),
            "updated": today(),
            "sources": [],
        }
        if decision:
            data[f("decision")] = decision
        refs = ", ".join(f"[[{p}]]" for p in pages)
        body = f"\n# {title}\n\n"
        if text.strip():
            body += text.strip() + "\n\n"
        if refs:
            body += f"{t['regarding']}: {refs}\n\n"
        body += f"## {t['history']}\n\n- {today()} {t['created_by_cockpit']}\n"
        tx.write(cfg.path("items") / f"{item_id}.md", fm.render(data, body))
        log(tx, cfg, f"{cfg['paths']['items']}/{item_id}.md", f"{item_id}: {title}")
        return _result(tx, id=item_id)


def answer(cfg, item_id, statement, then="integrate", decision=None, due="", dictated="", said_by=""):
    """then: integrate (Claude works it in) | close | decision (record as decision)
    | wait (still open: keep the answer as the current state, back on the list on `due`).
    said_by: who gave the answer, if it was not the owner."""
    t, said_by = T(cfg), " ".join(str(said_by or "").split())
    if said_by == _speaker(cfg):
        said_by = ""
    statement = _need(statement, "answer")
    if then == "wait" and not re.match(r"^\d{4}-\d{2}-\d{2}$", due or ""):
        raise Invalid("a follow-up date (YYYY-MM-DD) is required")
    item = store.parse_item(cfg, store.item_path(cfg, item_id))
    with Transaction(cfg, f"cockpit: answer {item_id}") as tx:
        raw = raw_answer(tx, cfg, item, statement, dictated=dictated, said_by=said_by)
        extra = {}
        if then == "wait":
            line = t["answered_wait"].format(raw=raw, due=due)
            fields = {"status": cfg.ist("waiting"), "due": due, "integrate": True}
        else:
            line = t["answered_integrate" if then == "integrate" else "answered"].format(raw=raw)
            fields = {"status": cfg.ist("answered"), "integrate": then == "integrate"}
        if said_by:
            line += "; " + t["said_by"].format(who=said_by)
        if then == "decision":
            d = decision or {}
            slug = _create_decision(tx, cfg, title=_need(d.get("title"), "decision title"),
                                    subject=_need(d.get("subject"), "subject"), statement=statement,
                                    domain=d.get("domain") or item["domain"],
                                    decided_by=d.get("decided_by") or said_by or _speaker(cfg),
                                    occasion=item["title"], refs=[item_id])
            line += "; " + t["decision_created"].format(slug=slug)
            extra["decision"] = slug
        _update_item(tx, cfg, item_id, line, raw=raw, **fields)
        log(tx, cfg, item["path"], f"{item_id} {line}.")
        return _result(tx, **extra)


def snooze(cfg, item_id, due, asked=None):
    """asked: whom the owner wrote to about it, noted in the history; empty if they fill that in later."""
    t = T(cfg)
    who = " ".join(str(asked or "").split())
    due = _need(due, "date")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", due):
        raise Invalid("date must be YYYY-MM-DD")
    line = t["snoozed" if asked is None else "asked" if who else "asked_open"].format(who=who, due=due)
    with Transaction(cfg, f"cockpit: {item_id} waiting until {due}") as tx:
        _update_item(tx, cfg, item_id, line, status=cfg.ist("waiting"), due=due)
        return _result(tx)


def reopen(cfg, item_id):
    with Transaction(cfg, f"cockpit: reopen {item_id}") as tx:
        _update_item(tx, cfg, item_id, T(cfg)["reopened"], status=cfg.ist("open"), due=None)
        return _result(tx)


def park(cfg, ids, due):
    """Put many items aside at once: open ones, and overdue ones unless somebody else owes the answer.
    They come back by themselves, as open questions and not as overdue ones."""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", due or "") or due <= today():
        raise Invalid("a date in the future (YYYY-MM-DD) is required")
    with Transaction(cfg, f"cockpit: {len(ids)} items parked until {due}") as tx:
        rows = [store.parse_item(cfg, store.item_path(cfg, i)) for i in dict.fromkeys(ids)]
        done = [i for i in rows if i["status"] == "open" or store.is_due(cfg, i) and not i["asked"]]
        if not done:
            raise Invalid("none of these items is open or overdue")
        for i in done:
            line = T(cfg)["parked" if i["status"] == "open" else "parked_due"].format(due=due, was=i["due"])
            _update_item(tx, cfg, i["id"], line, status=cfg.ist("waiting"), due=due)
        return _result(tx, parked=len(done))


def unpark(cfg):
    """Take back everything that is parked, whatever the date. What was overdue gets its old date again."""
    with Transaction(cfg, "cockpit: parked items are back") as tx:
        rows = [i for i in store.items(cfg) if i["parked"]]
        if not rows:
            raise Invalid("nothing is parked")
        for i in rows:
            was = store.due_before(i["history"])
            line = T(cfg)["snoozed"].format(due=was) if was else T(cfg)["reopened"]
            _update_item(tx, cfg, i["id"], line, status=cfg.ist("waiting" if was else "open"), due=was or None)
        return _result(tx, back=len(rows))


def discard(cfg, item_id, reason="", dictated=""):
    t = T(cfg)
    item = store.parse_item(cfg, store.item_path(cfg, item_id))
    with Transaction(cfg, f"cockpit: discard {item_id}") as tx:
        raw = raw_answer(tx, cfg, item, reason, dictated=dictated) if reason.strip() else None
        line = t["discarded"].format(raw=raw) if raw else t["discarded_plain"]
        _update_item(tx, cfg, item_id, line, raw=raw, status=cfg.ist("discarded"), integrate=False)
        log(tx, cfg, item["path"], f"{item_id} {line}.")
        return _result(tx)


def duplicate(cfg, item_id, other):
    other = _need(other, "other item")
    store.item_path(cfg, other)
    if other == item_id:
        raise Invalid("an item cannot duplicate itself")
    with Transaction(cfg, f"cockpit: {item_id} duplicates {other}") as tx:
        _update_item(tx, cfg, item_id, T(cfg)["duplicate"].format(other=other),
                     status=cfg.ist("duplicate"), duplicate_of=other)
        return _result(tx)


def set_owner(cfg, item_id, owner):
    owner = _need(owner, "owner")
    with Transaction(cfg, f"cockpit: owner of {item_id}") as tx:
        _update_item(tx, cfg, item_id, T(cfg)["owner"].format(owner=owner), owner=owner)
        return _result(tx)


def integrated(cfg, target):
    """Claude reports that an answer or a decision draft has been worked in."""
    with Transaction(cfg, f"cockpit: integrated {target}") as tx:
        if store.ID_RE.match(target):
            _update_item(tx, cfg, target, T(cfg)["integrated"], integrate=False)
        elif _doubt_line(cfg, target):
            _mark_doubt(tx, cfg, target, "doubt_checked")
        elif any((d / f"{target}.md").exists() for d in cfg.decision_dirs()):
            p = store.decision_path(cfg, target)
            tx.write(p, fm.set_fields(p.read_text(encoding="utf-8"), **{cfg.ifield("integrate"): False}))
        else:
            _mark_page(tx, cfg, target, "page_done", verified=today())
        return _result(tx)


VERDICTS = ("keep", "done", "stale", "duplicate")


def suggest(cfg, item_id, verdict, reason, other=""):
    """Claude proposes a verdict; the human confirms it in the cockpit. `keep` withdraws the proposal."""
    if verdict not in VERDICTS:
        raise Invalid(f"unknown verdict {verdict}")
    p = store.item_path(cfg, item_id)
    keep = verdict == "keep"
    if not keep:
        reason = _need(reason, "reason")
        if store.parse_item(cfg, p)["status"] not in ("open", "waiting"):
            raise Invalid(f"{item_id} is already closed")
    if verdict == "duplicate":
        store.item_path(cfg, _need(other, "the other item's id"))
        if other == item_id:
            raise Invalid("an item cannot duplicate itself")
    with Transaction(cfg, f"cockpit: suggestion for {item_id}") as tx:
        tx.write(p, fm.set_fields(p.read_text(encoding="utf-8"), **{
            cfg.ifield("suggestion"): None if keep else verdict,
            cfg.ifield("suggestion_reason"): None if keep else reason,
            cfg.ifield("duplicate_of"): other if verdict == "duplicate" else None}))
        return _result(tx, id=item_id)


def triage(cfg, verdicts):
    """verdicts: [{id, verdict: keep|done|stale|duplicate, other?}]. One RAW note for the batch."""
    t = T(cfg)
    rows = []
    for v in verdicts:
        if v.get("verdict") not in VERDICTS:
            raise Invalid(f"unknown verdict {v.get('verdict')}")
        it = store.parse_item(cfg, store.item_path(cfg, v["id"]))
        rows.append((it, v))
    if not rows:
        raise Invalid("nothing selected")
    with Transaction(cfg, f"cockpit: triage of {len(rows)} items") as tx:
        lines = [f"- {it['id']} ({it['title']}): {v['verdict']}"
                 + (f" → {v['other']}" if v.get("other") else "")
                 + (f". {it['suggestion_reason']}" if it["suggestion_reason"] and v["verdict"] != "keep" else "")
                 for it, v in rows]
        data = {"title": t["raw_triage_title"].format(date=today()), "date": today(),
                t["raw_from"]: _speaker(cfg), "channel": cfg["channel"],
                t["raw_regarding"]: cfg["paths"]["items"]}
        body = f"\n{t['raw_triage_intro']}\n\n" + "\n".join(lines) + "\n"
        raw = tx.rel(tx.create(cfg.path("raw_answers") / f"{today()}-triage.md", fm.render(data, body, set())))
        status = {"keep": None, "done": "answered", "stale": "discarded", "duplicate": "duplicate"}
        for it, v in rows:
            fields = {"suggestion": None, "suggestion_reason": None}
            if status[v["verdict"]]:
                fields["status"] = cfg.ist(status[v["verdict"]])
            if v["verdict"] == "duplicate":
                fields["duplicate_of"] = _need(v.get("other"), "other item")
            _update_item(tx, cfg, it["id"], t["triage"].format(verdict=v["verdict"], raw=raw), raw=raw, **fields)
        log(tx, cfg, raw, f"Triage: {len(rows)} items.")
        return _result(tx, raw=raw)


# -- pages ------------------------------------------------------------------

def _mark_page(tx, cfg, slug, message=None, **fields):
    """Set care fields on a knowledge page. A new mark always replaces an open request or a rest."""
    p = store.wiki_pages(cfg).get(slug)
    if p is None or cfg.path("items") in p.parents:
        raise KeyError(slug)
    if cfg["date_fallback"]:  # the mark changes the file, so its age has to be written down first
        from .knowledge import scan
        page = next(x for x in scan(cfg).values() if x["file"] == p)
        if page["dated"] in ("git", "file"):
            fields = {"updated": page["updated"], **fields}
    text = fm.drop_fields(p.read_text(encoding="utf-8"), cfg.pfield("requested"), cfg.pfield("rest_until"))
    if fields:
        text = fm.set_fields(text, **{cfg.pfield(k): v for k, v in fields.items()})
    tx.write(p, text)
    if message:
        log(tx, cfg, tx.rel(p), T(cfg)[message])


def care(cfg, slug, action):
    """request (the agent brings the page up to date) | verify (still correct) | rest (ask again later) | clear"""
    from .knowledge import rest_date
    marks = {"request": ("page_requested", {"requested": today()}), "verify": ("page_verified", {"verified": today()}),
             "rest": (None, {"rest_until": rest_date(cfg)}), "clear": (None, {})}
    if action not in marks:
        raise Invalid(f"unknown action {action}")
    message, fields = marks[action]
    with Transaction(cfg, f"cockpit: page {slug} {action}") as tx:
        _mark_page(tx, cfg, slug, message, **fields)
        return _result(tx)


def read_source(cfg, slug, thought="", dictated="", doubts=(), rest=True):
    """The human has read a source, with or without a thought of their own. The thought is stored
    verbatim; the unread marker goes from the lines that belong to the source. Having read something does
    not make it true: a line named in `doubts` ({page, text, why, dictated}) gets the doubt as its marker.
    Without `rest` only those lines count as read, the others stay unread."""
    from . import knowledge
    t, marker, pages = T(cfg), cfg["unread_marker"], knowledge.scan(cfg)
    src = pages.get(slug)
    if not marker or src is None or not src["is_source"]:
        raise KeyError(slug)
    left = {(d.get("page"), d.get("text")): d for d in doubts}
    rest = rest or not left
    with Transaction(cfg, f"cockpit: read {slug}") as tx:
        for page in pages.values():
            if page["is_source"] or not page["unread"]:
                continue
            p = cfg.vault / page["path"]
            lines = p.read_text(encoding="utf-8").split("\n")
            new = []
            for l in lines:
                if marker in l and knowledge.signal_source(pages, l) == slug:
                    said = knowledge.signal_text(cfg, l)
                    d = left.pop((page["slug"], said), None)
                    if d or rest:
                        l = re.sub(r"[ \t]*" + re.escape(marker), "", l)
                    if d:
                        raw = _raw_doubt(tx, cfg, src, page, said, d.get("why", ""), d.get("dictated", ""))
                        l = f"{l.rstrip()} [{t['doubted']}: {raw}]"
                        log(tx, cfg, page["path"], t["doubt_log"].format(source=slug, raw=raw))
                new.append(l)
            if new != lines:
                tx.write(p, "\n".join(new))
        if left:
            raise Invalid("a doubted statement is no longer on its page; reload and look again")
        if thought.strip():
            _raw_thought(tx, cfg, t["thought_title"].format(title=src["title"]), re.sub(r"^\d{4}-\d{2}-\d{2}-", "", slug.rsplit("/", 1)[-1]),
                         thought, dictated, src["path"])
        if thought.strip() or rest:
            log(tx, cfg, src["path"], t["thought_log"].format(source=slug) if thought.strip() else t["read_log"])
        return _result(tx)


def _raw_thought(tx, cfg, title, name, thought, dictated="", about=""):
    t = T(cfg)
    data = {"title": title, "date": today(), t["raw_from"]: _speaker(cfg), "channel": cfg["channel"]}
    if about:
        data[t["thought_on"]] = about
    return tx.rel(tx.create(cfg.path("raw_thoughts") / f"{today()}-{name}.md",
                            fm.render(data, "\n" + thought.strip() + "\n" + _dictated(cfg, dictated, thought), set())))


def add_thought(cfg, thought, dictated=""):
    """A thought of its own, without a source, title or place. The agent finds the place later."""
    thought = _need(thought, "thought")
    first = " ".join(re.sub(r"^[#>*+\-\s]+", "", thought).split())
    title = first if len(first) <= 80 else first[:80].rsplit(" ", 1)[0] + "…"
    with Transaction(cfg, "cockpit: thought") as tx:
        raw = _raw_thought(tx, cfg, title or thought[:80], slugify(title, 40), thought, dictated)
        log(tx, cfg, raw, T(cfg)["thought_new"])
        return _result(tx, path=raw)


# -- doubts ------------------------------------------------------------------
# A doubt lives in two places: the words in RAW, and a marker with the path of that file on the line it is about.

def _raw_doubt(tx, cfg, src, page, statement, why, dictated=""):
    t, why = T(cfg), str(why or "").strip()
    data = {"title": t["doubt_title"].format(title=src["title"]), "date": today(), t["raw_from"]: _speaker(cfg), "channel": cfg["channel"],
            "kind": "doubt", t["thought_on"]: src["path"], t["raw_regarding"]: page["path"]}
    name = slugify(re.sub(r"^\d{4}-\d{2}-\d{2}-", "", src["slug"].rsplit("/", 1)[-1]))
    body = f"\n## {t['doubt_statement']}\n\n{_quote_block(statement)}\n\n## {t['doubt_why']}\n\n"
    body += (_quote_block(why) if why else t["doubt_no_why"]) + "\n" + _dictated(cfg, dictated, why)
    return tx.rel(tx.create(cfg.path("raw_thoughts") / f"{today()}-{t['doubt_name']}-{name}.md", fm.render(data, body, set())))


def _doubt_line(cfg, doubt_id):
    from . import knowledge
    return next((d for d in knowledge.doubts(cfg) if d["id"] == doubt_id), None)


def _mark_doubt(tx, cfg, doubt_id, state, more=""):
    """Give the marker on the page another state. Settled: a plain reference stays, so the trail is not lost."""
    from . import knowledge
    t, d = T(cfg), _doubt_line(cfg, doubt_id)
    p, raw = cfg.vault / d["path"], ", ".join([*d["raw"], *([more] if more else [])])
    text = p.read_text(encoding="utf-8")
    mark = f"({t[state]}: {raw})" if state == "doubt_settled" else f"[{t[state]}: {raw}]"
    if d["state"] != "lost":
        text = knowledge.doubt_mark(cfg).sub(lambda m: mark if d["raw"][0] in m.group(2) else m.group(0), text)
    elif state == "doubt_settled":
        text = text.rstrip("\n") + f"\n\n{mark}\n"
    else:
        raise Invalid("the page no longer carries this doubt: put its marker back on the statement first")
    tx.write(p, text)
    log(tx, cfg, d["path"], t[{"doubted": "doubt_log_kept"}.get(state, "doubt_log_" + state.split("_")[-1])].format(raw=raw))


def review_doubt(cfg, doubt_id, action, why="", dictated=""):
    """settle: the statement holds, or is marked as refuted | keep: the doubt remains, with a new reason if there is one"""
    from . import knowledge
    if action not in ("settle", "keep"):
        raise Invalid(f"unknown action {action}")
    d = _doubt_line(cfg, doubt_id)
    if d is None:
        raise KeyError(doubt_id)
    with Transaction(cfg, f"cockpit: doubt {doubt_id} {action}") as tx:
        more = ""
        if action == "keep" and str(why).strip():
            pages = knowledge.scan(cfg)
            src = pages.get(d["source"]) or {"title": d["source"], "path": d["source"], "slug": d["source"] or d["page"]}
            more = _raw_doubt(tx, cfg, src, pages[d["page"]], d["text"], why, dictated)
        _mark_doubt(tx, cfg, doubt_id, "doubt_settled" if action == "settle" else "doubted", more)
        return _result(tx)


# -- decisions ------------------------------------------------------------------

def _create_decision(tx, cfg, title, subject, statement, domain, decided_by, occasion="", refs=(), supersedes=None, dictated=""):
    t = T(cfg)
    slug = f"{today()}-{slugify(title)}"
    raw = raw_decision(tx, cfg, slug, t["raw_decision_title"].format(title=title), statement, occasion, dictated, decided_by)
    f = cfg.dfield
    data = {
        "title": title,
        "type": cfg["types"]["decision"],
        "domain": domain or cfg["default_domain"],
        "status": cfg.dst("valid"),
        "updated": today(),
        f("decided_by"): decided_by,
        f("decided_on"): today(),
        f("subject"): subject,
        f("supersedes"): [supersedes] if supersedes else [],
        f("superseded_by"): None,
        "sources": [raw],
        "summary": statement.strip().split("\n")[0][:240],
        cfg.ifield("integrate"): True,
    }
    target_dir = _decision_dir(cfg, domain, supersedes)
    body = f"\n# {title}\n\n## {t['sec_decision']}\n\n{t['quote'].format(text=statement.strip())} {t['cite'].format(raw=raw)}\n"
    if supersedes:
        body += "\n" + t["supersedes_note"].format(old=supersedes) + "\n"
    for sec in ("sec_assumptions", "sec_rejected", "sec_outcome", "sec_review"):
        body += f"\n## {t[sec]}\n\n{t['draft']}\n"
    links = ([supersedes] if supersedes else []) + list(refs)
    body += f"\n## {t['sec_refs']}\n\n" + (", ".join(f"[[{l}]]" for l in links) if links else "") + "\n"
    path = tx.create(target_dir / f"{slug}.md", fm.render(data, body))
    log(tx, cfg, tx.rel(path), f"{title}. {t['cite'].format(raw=raw)}")
    return path.stem


def _decision_dir(cfg, domain, near=None):
    if near:
        return store.decision_path(cfg, near).parent
    dirs = cfg.decision_dirs()
    for d in dirs:
        if domain and domain in d.parts:
            return d
    if dirs:
        return dirs[0]
    first = cfg["paths"]["decisions"][0]
    if "*" in first:
        raise Invalid("no decision folder exists yet")
    return cfg.vault / first


def create_decision(cfg, title, subject, statement, domain="", decided_by="", occasion="", dictated=""):
    with Transaction(cfg, f"cockpit: decision “{title[:50]}”") as tx:
        slug = _create_decision(tx, cfg, _need(title, "title"), _need(subject, "subject"),
                                _need(statement, "statement"), domain, decided_by or _speaker(cfg), occasion, dictated=dictated)
        return _result(tx, decision=slug)


REVIEW = ("confirm", "keep", "supersede", "withdraw")


def review_decision(cfg, slug, action, statement="", new_title="", confirm_triggers=False, dictated=""):
    if action not in REVIEW:
        raise Invalid(f"unknown action {action}")
    t = T(cfg)
    p = store.decision_path(cfg, slug)
    d = store.parse_decision(cfg, p)
    if d["status"] in ("superseded", "withdrawn"):
        raise Invalid("this decision is no longer in force")
    if action in ("supersede", "withdraw"):
        _need(statement, "statement")
    if action == "confirm" and d["status"] != "proposed" and not confirm_triggers:
        raise Invalid("already valid; nothing to confirm")
    statement = statement.strip() or t["act_" + action].capitalize() + "."
    hints = [x["id"] for dd in store.decisions(cfg) if dd["slug"] == slug for x in dd["hints"]]
    with Transaction(cfg, f"cockpit: decision {slug} {action}") as tx:
        occasion = "; ".join(store.parse_item(cfg, store.item_path(cfg, h))["title"] for h in hints)
        raw = raw_decision(tx, cfg, f"{slug}-{action}",
                           t["raw_decision_review_title"].format(slug=slug, action=t["act_" + action]),
                           statement, occasion, dictated)
        text = p.read_text(encoding="utf-8")
        data, _ = fm.parse(text)
        fields = {"updated": today(), "sources": _add_source(data.get("sources"), raw)}
        result = {}
        if action == "confirm":
            fields["status"] = cfg.dst("valid")
        elif action == "withdraw":
            fields["status"] = cfg.dst("withdrawn")
        elif action == "supersede":
            new = _create_decision(tx, cfg, title=_need(new_title, "title of the new version"),
                                   subject=d["subject"], statement=statement, domain=d["domain"],
                                   decided_by=_speaker(cfg), occasion=d["title"], supersedes=slug)
            fields["status"] = cfg.dst("superseded")
            fields[cfg.dfield("superseded_by")] = new
            result["decision"] = new
        if action != "keep":
            text = fm.set_fields(text, **fields)
        if confirm_triggers and cfg["unconfirmed_trigger_marker"]:
            marker = cfg["unconfirmed_trigger_marker"]
            text = "\n".join(t["triggers_confirmed"].format(date=today(), raw=raw) if marker in l else l
                             for l in text.split("\n"))
            if action == "keep":
                text = fm.set_fields(text, updated=today(), sources=_add_source(data.get("sources"), raw))
        tx.write(p, text)
        for h in hints:
            _update_item(tx, cfg, h, t["answered"].format(raw=raw), raw=raw, status=cfg.ist("answered"))
        log(tx, cfg, d["path"], f"{t['act_' + action].capitalize()}. {t['cite'].format(raw=raw)}")
        return _result(tx, **result)
