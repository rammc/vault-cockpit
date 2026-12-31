"""The vault check: fixed questions with the page that should carry the answer.

The questions live in a Markdown table (`| 1 | question | expected-page |`).
The cockpit itself calls no model: it runs the command from `commands.ask`
once per question, with the prompt on standard input, and looks at which
pages the answer names.
"""
import copy
import json
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import config, fm, init, knowledge, pages, writing
from .actions import Invalid, log
from .store import today
from .texts import T
from .txn import Transaction

PROMPT = """Answer the following question using only the notes in the current directory. Work the way you
normally answer questions about them. Do not change any file.

Question: {question}

Keep the answer to three sentences, in the language of the question. End with one line that names the pages
that carry the answer, most important first, in exactly this form:
PAGES: [[page-name]], [[page-name]]
"""
_ROW = re.compile(r"^\|\s*(\d+)\s*\|(.*)\|\s*$")


def _cells(line):
    m = _ROW.match(line)
    return (m.group(1), [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", m.group(2))]) if m else None


def _slugs(cell):
    return [s.strip(" []`").split("|")[0] for s in re.split(r"[,;]| or | oder ", cell) if s.strip(" []`")]


def questions(cfg):
    p = cfg["paths"]["questions"] and cfg.path("questions")
    if not p or not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").split("\n"):
        c = _cells(line)
        if c and len(c[1]) >= 2 and c[1][0] and _slugs(c[1][1]):
            out.append({"n": c[0], "question": c[1][0], "expected": _slugs(c[1][1])})
    return out


ASK = ["claude", "-p", "--allowedTools", "Read,Grep,Glob"]
STARTERS = 5
_NO_TOPIC = {"index", "home", "readme", "start", "log", "todo", "inbox", "moc"}


def starters(cfg):
    """A few questions to begin with: about the pages the others link to most, one per page."""
    done = cfg["knowledge"]["finished_status"]
    rows = [p for p in knowledge.scan(cfg).values()
            if not p["is_source"] and not p["is_decision"] and p["status"] not in done and p["slug"].lower() not in _NO_TOPIC
            and not knowledge.DATED.match(p["slug"]) and _slugs(p["slug"]) == [p["slug"]]]
    rows.sort(key=lambda p: (-len(p["inbound"]), p["slug"]))
    return rows[:STARTERS]


def setup(cfg):
    """Fill in what the vault check still needs. Existing settings and questions stay as they are."""
    t, before = T(cfg), cfg.data
    file = cfg.vault / "cockpit.json"
    try:
        return _setup(cfg, t, before, file)
    except BaseException:
        cfg.data = before
        raise


def _setup(cfg, t, before, file):
    with Transaction(cfg, "cockpit: set up the vault check") as tx:
        own = json.loads(file.read_text(encoding="utf-8-sig")) if file.exists() else {}
        paths = own.setdefault("paths", {})
        if not cfg["paths"]["questions"]:
            paths["questions"] = "checks/questions.md"
        if not cfg["paths"]["question_runs"]:
            paths["question_runs"] = "checks/runs"
        if not cfg["commands"]["ask"]:
            own.setdefault("commands", {})["ask"] = ASK
        if cfg["paths"]["wiki"] == "." and "checks" not in cfg["ignore"] and any(
                str(paths.get(k, "")).startswith("checks/") for k in ("questions", "question_runs")):
            own["ignore"] = [*cfg["ignore"], "checks"]
        cfg.data = config._merge(copy.deepcopy(before), own)
        if not questions(cfg):
            rows = starters(cfg)
            if not rows:
                raise Invalid("there are no pages to ask about yet")
            cell = lambda s: " ".join(str(s).split()).replace("|", "\\|")
            table = "".join(f"| {n} | {cell(t['check_starter'].format(title=p['title']))} | {p['slug']} |\n" for n, p in enumerate(rows, 1))
            q = cfg.path("questions")
            if q.exists():
                raise Invalid(f"{tx.rel(q)} has no table of questions; add rows like | 1 | question | page |")
            tx.write(q, f"# {t['check_file']}\n\n{t['check_intro']}\n\n| # | {t['check_question']} | {t['check_expected']} |\n|---|---|---|\n{table}")
        tx.write(file, init.dump(own) + "\n")
        tx.result = out = {}
    return out


def runs(cfg):
    """Earlier results, newest first."""
    d = cfg["paths"]["question_runs"] and cfg.path("question_runs")
    out = []
    for p in sorted(d.glob("*.md"), key=lambda p: (p.stem[:10], p.stat().st_mtime), reverse=True) if d and d.is_dir() else []:
        rows = {}
        for line in p.read_text(encoding="utf-8").split("\n"):
            c = _cells(line)
            if c and len(c[1]) >= 4:
                rows[c[1][0]] = {"hit": c[1][2] == "✓", "failed": c[1][2] == "!", "found": _slugs(c[1][3])}
        if rows:
            out.append({"name": p.stem, "hits": sum(r["hit"] for r in rows.values()), "total": len(rows), "rows": rows})
    return out


class Runner:
    """At most one check at a time, in the background."""

    def __init__(self, cfg):
        self.cfg, self.lock = cfg, threading.Lock()
        self.active, self.stop, self.results, self.total, self.error = False, False, [], 0, ""
        self.procs = set()

    def state(self):
        with self.lock:
            return {"active": self.active, "done": len(self.results), "total": self.total, "error": self.error,
                    "results": sorted(self.results, key=lambda r: int(r["n"]))}

    def start(self):
        writing.allowed(self.cfg)
        cmd, qs = self.cfg["commands"]["ask"], questions(self.cfg)
        if not cmd or not self.cfg["paths"]["question_runs"]:
            raise Invalid("commands.ask and paths.question_runs have to be set in cockpit.json")
        if not qs:
            raise Invalid("no questions found")
        with self.lock:
            if self.active:
                raise Invalid("a check is already running")
            writing.note(self.cfg, "check", questions=len(qs))
            self.active, self.stop, self.results, self.total, self.error = True, False, [], len(qs), ""
        threading.Thread(target=self._run, args=(cmd, qs), daemon=True).start()
        return self.state()

    def cancel(self):
        with self.lock:
            self.stop = True
            procs = list(self.procs)
        for p in procs:
            p.terminate()
        return self.state()

    def _run(self, cmd, qs):
        try:
            with ThreadPoolExecutor(max(1, self.cfg["knowledge"]["parallel_questions"])) as pool:
                list(pool.map(lambda q: self._ask(cmd, q), qs))
            if not self.stop:
                self._save()
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
        finally:
            with self.lock:
                self.active = False

    def _ask(self, cmd, q):
        if self.stop:
            return
        t0, out, error = time.time(), "", ""
        try:
            p = subprocess.Popen(cmd, cwd=self.cfg.vault, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
            with self.lock:
                self.procs.add(p)
            try:
                out, err = p.communicate(PROMPT.format(question=q["question"]), self.cfg["knowledge"]["question_timeout"])
                if p.returncode:
                    error = (err or out).strip()[-300:] or f"exit code {p.returncode}"
            except subprocess.TimeoutExpired:
                p.kill()
                p.communicate()
                error = "timeout"
            finally:
                with self.lock:
                    self.procs.discard(p)
        except OSError as e:
            error = str(e)
        if self.stop:
            return
        head, _, tail = out.rpartition("PAGES:")
        found = list(dict.fromkeys(x.strip() for x in fm.LINK.findall(tail if head else out)))
        ix = pages.index(self.cfg)
        same = lambda names: {ix.resolve(n) or n for n in names}
        with self.lock:
            self.results.append({"n": q["n"], "question": q["question"], "expected": q["expected"], "found": found,
                                 "hit": not error and bool(same(found) & same(q["expected"])), "error": error,
                                 "answer": (head or out).strip(), "seconds": round(time.time() - t0)})

    def _save(self):
        cfg, t = self.cfg, T(self.cfg)
        rows = self.state()["results"]
        hits = sum(r["hit"] for r in rows)
        cell = lambda s: " ".join(str(s).split()).replace("|", "\\|")
        body = f"\n# {t['check_title'].format(date=today())}\n\n{t['check_hits'].format(hits=hits, total=len(rows))}\n\n"
        body += f"| # | {t['check_question']} | {t['check_expected']} | {t['check_hit']} | {t['check_found']} | s |\n|---|---|---|---|---|---|\n"
        for r in rows:
            body += (f"| {r['n']} | {cell(r['question'])} | {', '.join(r['expected'])} | "
                     f"{'!' if r['error'] else '✓' if r['hit'] else '–'} | {cell(', '.join(r['found']))} | {r['seconds']} |\n")
        for r in rows:
            if not r["hit"]:
                body += f"\n## {r['n']}. {r['question']}\n\n{r['error'] or r['answer']}\n"
        with Transaction(cfg, f"cockpit: vault check {hits}/{len(rows)}") as tx:
            head = {"title": t["check_title"].format(date=today()), "date": today()}
            p = tx.create(cfg.path("question_runs") / f"{today()}.md", fm.render(head, body))
            log(tx, cfg, tx.rel(p), t["check_hits"].format(hits=hits, total=len(rows)))
