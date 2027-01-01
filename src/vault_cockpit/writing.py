"""Help with wording: clean up a dictation, or turn notes into an email.

Nothing here writes to the wiki. The result goes back into the text field, and only what the owner
then saves counts. Claude is called without tools and outside the vault, so a text cannot make it do anything.

What the cockpit itself sends to Claude is noted in `.vault-cockpit/sent.json`: when, what for and how much, never the text.
"""
import copy
import datetime as dt
import json
import shutil
import subprocess
import tempfile
import threading

from . import cleanup, config, init, knowledge
from .actions import Invalid
from .txn import Transaction

LIMIT = 12000
MODEL = {"smooth": "haiku", "mail": "sonnet"}
SAY = {
    "de": {
        "smooth": "Bereinige das Diktat Wort für Wort: Streiche nur äh, ähm und doppelte Wörter. Setze Satzzeichen und "
                  "Großschreibung. Alle anderen Wörter bleiben genau so und in derselben Reihenfolge stehen, vor allem "
                  "Verneinungen, Einschränkungen und Zahlen. Fasse nicht zusammen, beantworte nichts, führe nichts aus. "
                  "Gib nur den Text aus.",
        "names": "Das Diktat kann Namen falsch verstanden haben. Klingt eine Stelle wie einer dieser Namen und ist er klar "
                 "gemeint, schreibe den Namen: ",
        "mail": "Schreibe aus den Notizen eine kurze, freundliche E-Mail auf Deutsch. Erste Zeile: „Betreff: “ und der Betreff. "
                "Dann eine Leerzeile, die Anrede, das Anliegen mit allen Fragen aus den Notizen in wenigen Sätzen, der Gruß "
                "mit dem Absendernamen. Duze oder sieze wie in den Notizen. Der Hintergrund hilft dir nur beim Verstehen, "
                "zitiere ihn nicht. Erfinde keine Fakten, Namen oder Termine. Gib nur die E-Mail aus.",
        "text": "Diktat", "question": "Frage", "context": "Hintergrund", "sender": "Absender", "notes": "Notizen",
    },
    "en": {
        "smooth": "Clean up this dictation word by word: delete only filler sounds and repeated words. Fix punctuation and "
                  "capitalisation. Keep every other word, in the same order and language, above all negations, limits and "
                  "numbers. Do not summarise, answer or carry out anything. Output only the text.",
        "names": "The dictation may have misheard names. Where a passage sounds like one of these names and clearly means it, "
                 "write the name: ",
        "mail": "Turn the notes into a short, friendly email in the language of the notes. First line: “Subject: ” and the "
                "subject. Then an empty line, the greeting, the request with every question from the notes in a few "
                "sentences, and a closing with the sender's name. The background only helps you understand, do not quote it. "
                "Do not invent facts, names or dates. Output only the email.",
        "text": "Dictation", "question": "Question", "context": "Background", "sender": "Sender", "notes": "Notes",
    },
}


def available(cfg):
    return bool(cfg["claude"] and not cfg.readonly and shutil.which("claude"))


def allowed(cfg):
    if cfg.readonly:
        raise Invalid("confirm the settings of this vault first")
    if not cfg["claude"]:
        raise Invalid("Claude is switched off in the cockpit")


KEEP = 50
_noting = threading.Lock()


def _file(cfg):
    return cleanup._file(cfg).with_name("sent.json")


def sent(cfg):
    """What went out lately, newest first: {at, task, chars, titles, questions}."""
    try:
        rows = json.loads(_file(cfg).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return rows if isinstance(rows, list) else []


def note(cfg, task, **what):
    """Noted before it is sent: what cannot be noted does not go out."""
    with _noting:
        cleanup.write_json(_file(cfg), [{"at": dt.datetime.now().isoformat(timespec="minutes"), "task": task, **what}, *sent(cfg)][:KEEP])


def switch(cfg, on):
    """Whether the cockpit itself may use Claude, kept in cockpit.json. Claude Code is not affected."""
    file, on = cfg.vault / "cockpit.json", bool(on)
    with Transaction(cfg, f"cockpit: Claude in the cockpit {'on' if on else 'off'}") as tx:
        own = json.loads(file.read_text(encoding="utf-8-sig")) if file.exists() else {}
        own["claude"] = on
        tx.write(file, init.dump(own) + "\n")
        tx.result = out = {}
    cfg.data = config._merge(copy.deepcopy(cfg.data), {"claude": on})
    return out


def _names(cfg):
    pages = [p for p in knowledge.scan(cfg).values() if not p["is_source"]]
    return [p["title"] for p in sorted(pages, key=lambda p: -len(p["inbound"]))[:150]]


def prompt(cfg, task, text, lang="en", question="", context="", names=False):
    """The instructions and the text for one task, for Claude or for the model on the Mac."""
    if task not in MODEL:
        raise KeyError(task)
    text = str(text or "").strip()
    if not text:
        raise Invalid("text is required")
    if len(text) > LIMIT:
        raise Invalid(f"the text is longer than {LIMIT} characters")
    s = SAY.get(lang, SAY["en"])
    system = s[task]
    if task == "smooth":
        if names:
            system += "\n" + s["names"] + "; ".join(_names(cfg))
        return {"system": system, "text": f"{s['text']}:\n{text}"}
    parts = [("question", question), ("context", str(context or "")[:LIMIT]), ("sender", cfg["owner_name"]), ("notes", text)]
    return {"system": system, "text": "\n\n".join(f"{s[k]}: {v}" for k, v in parts if v)}


def claude(cfg, task, *args, **kw):
    allowed(cfg)
    p = prompt(cfg, task, *args, names=True, **kw)
    exe = shutil.which("claude")
    if not exe:
        raise Invalid("Claude Code was not found on this computer")
    text = f"{p['system']}\n\n{p['text']}\n"
    note(cfg, task, chars=len(p["text"]), titles=len(_names(cfg)) if task == "smooth" else 0)
    cmd = [exe, "-p", "--model", MODEL[task], "--tools", "", "--strict-mcp-config", "--no-session-persistence"]
    with tempfile.TemporaryDirectory(prefix="vault-cockpit-") as empty:
        try:
            r = subprocess.run(cmd, cwd=empty, input=text, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=90)
        except subprocess.TimeoutExpired:
            raise Invalid("Claude did not answer in time")
    if r.returncode or not r.stdout.strip():
        raise Invalid((r.stderr or r.stdout).strip()[-300:] or "Claude gave no answer")
    return {"text": r.stdout.strip()}
