"""The model a wiki really follows: types of pages, relations between them, and the words used for both.

Nothing here is configured. It is read from the pages, so it shows what they do, not what a schema says.
Everything here only reads.
"""
import re
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher

from . import knowledge
from .store import today

NOT_RELATIONS = {"tags", "sources", "aliases", "alias", "title"}
NOT_WORDS = {"title", "summary", "description", "id", "aliases", "alias", "tags", "sources"}
MANY_WORDS = 40   # a field with more different values is free text
SHOWN = 200       # pages listed per finding; the totals are complete
_DATE = re.compile(r"^\d{4}-\d{2}(-\d{2})?")
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def _plain(word):
    s = unicodedata.normalize("NFKD", unicodedata.normalize("NFC", word).casefold().translate(_UMLAUTS))
    return "".join(c for c in s if c.isalnum())


def _alike(a, b):
    """Two spellings of one word. Part by part, so that `sales-ai` and `sales-api` stay apart."""
    a, b = ([_plain(x) for x in re.split(r"[-_/ .]+", w) if x] for w in (a, b))
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x != y and (min(len(x), len(y)) < 5 or re.sub(r"\D", "", x) != re.sub(r"\D", "", y)
                       or SequenceMatcher(None, x, y, autojunk=False).ratio() < .85):
            return False
    return True


def variants(count):
    """Groups of words that look like one: other punctuation, or almost the same letters."""
    groups = defaultdict(list)
    for w in count:
        groups[_plain(w) or w].append(w)
    near = defaultdict(list)
    for p in sorted(groups, key=lambda p: (-sum(count[w] for w in groups[p]), p)):
        same = next((q for q in near[p[:3]] if any(_alike(x, y) for x in groups[p] for y in groups[q])), None)
        if same is None:
            near[p[:3]].append(p)
        else:
            groups[same] += groups.pop(p)
    out = [[{"word": w, "n": count[w]} for w in sorted(g, key=lambda w: (-count[w], w))] for g in groups.values() if len(g) > 1]
    return sorted(out, key=lambda g: (-sum(w["n"] for w in g), g[0]["word"]))


def _refs(key, v):
    """The names in a field that may hold a relation; a single value only counts when written as a link."""
    if key in NOT_RELATIONS:
        return []
    if isinstance(v, list):
        return [str(x).strip().strip("[]").split("|")[0].split("#")[0].strip() for x in v if x]
    return re.findall(r"\[\[([^\]|#]+)", v) if isinstance(v, str) else []


def _some(pages, slugs):
    slugs = sorted(set(slugs))
    return {"total": len(slugs), "pages": [{"slug": s, "title": pages[s]["title"]} for s in slugs[:SHOWN]]}


def _relations(pages):
    seen = defaultdict(lambda: {"from": Counter(), "to": Counter(), "refs": [], "broken": []})
    for p in pages.values():
        for k, v in p["data"].items():
            for name in _refs(k, v):
                r, hit = seen[k], pages.index.resolve(name, p["file"])
                if hit in pages:
                    r["refs"].append((p["slug"], hit))
                    r["from"][p["type"]] += 1
                    r["to"][pages[hit]["type"]] += 1
                else:
                    r["broken"].append((p["slug"], name))
    out = []
    for k, r in seen.items():
        n = len(r["refs"])
        if n < 2 or n < len(r["broken"]):  # mostly words, not pages
            continue
        main, hits = r["to"].most_common(1)[0]
        other = [(a, b) for a, b in r["refs"] if pages[b]["type"] != main] if hits >= .8 * n else []
        pair = lambda a, b: {"slug": a, "title": pages[a]["title"], "target": b}
        out.append({"field": k, "n": n, "from": r["from"].most_common(), "to": r["to"].most_common(), "main": main,
                    "broken": [pair(*x) for x in r["broken"][:SHOWN]], "broken_total": len(r["broken"]),
                    "other": [pair(*x) for x in other[:SHOWN]], "other_total": len(other)})
    return sorted(out, key=lambda r: -r["n"])


def _words(pages):
    """Fields with a small set of values, such as a status."""
    count = defaultdict(Counter)
    for p in pages.values():
        for k, v in p["data"].items():
            if k not in NOT_WORDS and isinstance(v, str) and v.strip() and "[[" not in v and not _DATE.match(v):
                count[k][v.strip()] += 1
    return [{"field": k, "n": sum(c.values()), "values": [{"word": w, "n": n} for w, n in c.most_common()], "variants": variants(c)}
            for k, c in sorted(count.items(), key=lambda kc: -sum(kc[1].values()))
            if 2 <= len(c) <= MANY_WORDS and sum(c.values()) >= 2.5 * len(c)]


def _missing(pages, by_type):
    """Fields nearly every page of a type has, and the pages without them."""
    out = []
    for kind, group in by_type.items():
        have = Counter(k for p in group for k in p["data"])
        for k, n in have.items():
            if len(group) >= 5 and .9 * len(group) <= n < len(group):
                out.append({"type": kind, "field": k, **_some(pages, [p["slug"] for p in group if k not in p["data"]])})
    return sorted(out, key=lambda m: (-m["total"], m["type"], m["field"]))


def overview(cfg):
    pages = knowledge.scan(cfg)
    # an index that lists everything connects nothing
    lists = {s for s, p in pages.items() if len(pages) >= 20 and len(p["out"]) >= len(pages) / 2}
    by_type, links, tags = defaultdict(list), Counter(), Counter()
    for p in pages.values():
        if p["slug"] not in lists:
            by_type[p["type"]].append(p)
        tags.update({str(x).strip().lstrip("#") for x in knowledge._list(p["data"].get("tags")) if x})
        for x in p["out"] - lists if p["slug"] not in lists else ():
            links[p["type"], pages[x]["type"]] += 1
    relations = _relations(pages)
    fields = {r["field"] for r in relations}
    sources = [p for p in pages.values() if p["is_source"]]
    solid = {s for s, p in pages.items() if not p["is_source"]} - lists
    return {
        "today": today(), "total": len(pages),
        "types": [{"type": k, "n": len(g), "source": sum(p["is_source"] for p in g) * 2 > len(g),
                   "status": Counter(p["status"] for p in g if p["status"]).most_common(6)}
                  for k, g in sorted(by_type.items(), key=lambda kg: -len(kg[1]))],
        "links": [{"from": a, "to": b, "n": n} for (a, b), n in links.most_common()],
        "relations": relations, "words": _words(pages), "missing": _missing(pages, by_type),
        "tags": {"total": len(tags), "once": sum(n == 1 for n in tags.values()), "variants": variants(tags),
                 "often": [{"word": w, "n": n} for w, n in tags.most_common() if n > 1]},
        "lists": sorted(lists), "sources": len(sources),
        # no link in either direction to a page that keeps knowledge
        "loose": _some(pages, [p["slug"] for p in sources if not (p["out"] | p["inbound"]) & solid]),
        "unnamed": _some(pages, [p["slug"] for p in sources if not any(_refs(k, p["data"].get(k)) for k in fields)]) if fields else _some(pages, []),
        "orphans": _some(pages, [s for s in solid if not pages[s]["inbound"] - lists]),
    }
