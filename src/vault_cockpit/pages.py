"""Finding pages and following links, whichever tool the notes come from.

A page is known by its file name, as in Obsidian. Where several folders hold a page
of the same name, each is known by its path below the wiki folder, so none is lost.
"""
import os
import posixpath
import re
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import unquote

from . import fm

SKIP = {"node_modules", "venv", "__pycache__"}
_MD = re.compile(r"(?<!!)\[[^\]\n]*\]\((?:<([^>\n]+)>|([^)\s]+))(?:[ \t]+[\"'][^)\n]*)?\)")
_ASSET = re.compile(r"\.(png|jpe?g|gif|svg|webp|heic|bmp|pdf|mp[34]|m4a|wav|mov|webm|canvas|base|csv|xlsx?|docx?|pptx?|zip|excalidraw)$", re.I)
NOTION_FILE = re.compile(r" [0-9a-f]{32}$")
_NOTION = re.compile(r"^([^\W_][^:\n]{0,40}):[ \t]+(.+)$")


def nfc(s):
    """macOS may store ü as two characters; links mostly use one."""
    return unicodedata.normalize("NFC", str(s))


def key(s):
    return nfc(s).casefold()


def walk(root, ignore=()):
    """All Markdown files below root, without hidden folders, tool folders and the ignored ones."""
    ignore, out = {Path(p) for p in ignore}, []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in SKIP and Path(folder) / d not in ignore)
        out += [Path(folder) / n for n in sorted(names)
                if n.endswith(".md") and not n.startswith(".") and not n.endswith(".excalidraw.md")]
    return out


def files(cfg):
    return walk(cfg.path("wiki"), [cfg.vault / p for p in cfg["ignore"]])


def wiki_links(text):
    """Targets of [[wiki links]] to pages. Pictures and other attachments are left out."""
    out = [x.rstrip("\\").strip() for x in fm.links(text)]
    return [x for x in out if x and not _ASSET.search(x) and not x.startswith("attachments/")]


def md_links(text):
    """Targets of [text](page.md) links to pages in the vault."""
    out = []
    for a, b in _MD.findall(text):
        t = unquote(a or b).split("#")[0]
        if t.lower().endswith(".md") and "://" not in t:
            out.append(t)
    return out


class Index:
    """Page ids and their files, and what a link points to."""

    def __init__(self, vault, wiki, paths):
        self.vault, self.wiki = Path(vault), Path(wiki)
        prefix = self.wiki.relative_to(self.vault).as_posix()
        self.prefix = "" if prefix == "." else key(prefix) + "/"
        count = Counter(key(p.stem) for p in paths)
        self.path, self.at, self.named, self.alias = {}, {}, {}, {}
        for p in paths:
            below = nfc(p.relative_to(self.wiki).with_suffix("").as_posix())
            stem = nfc(p.stem)
            id_ = stem if count[key(stem)] == 1 else below
            self.path[id_] = p
            self.at[key(p.relative_to(self.vault).with_suffix("").as_posix())] = id_
            self.named.setdefault(key(stem), []).append(id_)
        self.ids = {p: i for i, p in self.path.items()}

    def __contains__(self, target):
        return self.resolve(target) is not None

    def get(self, target):
        """The file a page id or link target stands for."""
        return self.path.get(self.resolve(target))

    def add_alias(self, name, id_):
        self.alias.setdefault(key(name), id_)

    def _at(self, path, base=None):
        """A page by its path: next to the linking page, from the vault, or from the wiki folder."""
        path = key(path)
        tries = [path.lstrip("/"), self.prefix + path.lstrip("/")]
        if base is not None and not path.startswith("/"):
            tries.insert(0, key(base.parent.relative_to(self.vault).as_posix()) + "/" + path)
        return next((self.at[t] for t in map(posixpath.normpath, tries) if t in self.at), None)

    def resolve_path(self, target, base=None):
        """The id behind a file path such as `../notes/garden.md`, or None."""
        t = nfc(target).strip()
        return self._at(t[:-3] if t.lower().endswith(".md") else t, base)

    def resolve(self, target, base=None):
        """The id behind a wiki link, or None. `base` is the file that holds the link."""
        t = nfc(target).strip()
        if t in self.path:
            return t
        if t.lower().endswith(".md"):
            t = t[:-3]
        if "/" in t:
            hit = self._at(t, base)
            if hit:
                return hit
            tail = "/" + key(t).lstrip("./")
            ends = [i for i in self.named.get(key(t.rsplit("/", 1)[1]), ())
                    if ("/" + key(self.path[i].relative_to(self.vault).with_suffix("").as_posix())).endswith(tail)]
            if ends:
                return self._nearest(ends, base)
            for sep in ("___", "%2F"):  # Logseq keeps `a/b` in one file
                if key(t.replace("/", sep)) in self.named:
                    return self.named[key(t.replace("/", sep))][0]
        elif key(t) in self.named:
            return self._nearest(self.named[key(t)], base)
        return self.alias.get(key(t))

    def _nearest(self, ids, base):
        """Of several pages with one name: the one in the same folder, else the one closest to the top."""
        return min(ids, key=lambda i: (base is None or self.path[i].parent != base.parent,
                                       len(self.path[i].parts), key(i)))


def names(data):
    """Other names a page can be linked by."""
    many = lambda v: v if isinstance(v, list) else [v] if v else []
    return [str(x) for k in ("aliases", "alias", "title") for x in many(data.get(k))]


def index(cfg):
    return Index(cfg.vault, cfg.path("wiki"), files(cfg))


def parse(path, text):
    """(properties, body, title). Reads what fm.parse reads, plus the property lines of a Notion export."""
    data, body = fm.parse(text)
    title, rest = "", body.lstrip("\n")
    if rest.startswith("# "):
        head, _, rest = rest.partition("\n")
        title = head[2:].strip()
    if NOTION_FILE.search(path.stem):
        found = {}
        for line in rest.lstrip("\n").split("\n"):
            m = _NOTION.match(line)
            if not m:
                break
            found[m.group(1)] = m.group(2).strip()
        data = {**found, **data}
        title = title or NOTION_FILE.sub("", path.stem)
    title = data.get("title") or title or nfc(path.stem)
    return data, body, title if isinstance(title, str) else nfc(path.stem)


_MONTHS = {n: i % 12 + 1 for i, n in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec jan feb mär apr mai jun jul aug sep okt nov dez".split())}
_ISO = re.compile(r"^\D?(\d{4})[-/_.](\d{2})[-/_.](\d{2})(?!\d)")
_DOTS = re.compile(r"^(\d{1,2})\.(\d{1,2})\.(\d{4})")
_WORDS = re.compile(r"^(?:(\d{1,2})\.?[ ])?([^\W\d_]{3,})\.?(?:[ ](\d{1,2})(?:st|nd|rd|th)?,)?[ ](\d{4})")


def date(v):
    """YYYY-MM-DD from the ways notes write a date, or an empty string. 01/02/2026 stays unread: it is ambiguous."""
    s = str(v or "").strip().strip("[]")
    y = m = d = 0
    if _ISO.match(s):
        y, m, d = map(int, _ISO.match(s).groups())
    elif _DOTS.match(s):
        d, m, y = map(int, _DOTS.match(s).groups())
    elif _WORDS.match(s):
        a, name, b, year = _WORDS.match(s).groups()
        y, m, d = int(year), _MONTHS.get(name[:3].lower(), 0), int(a or b or 0)
    return f"{y:04d}-{m:02d}-{d:02d}" if y and 1 <= m <= 12 and 1 <= d <= 31 else ""
