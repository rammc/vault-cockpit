"""Help with wording: clean up a dictation, or turn notes into an email.

Nothing here writes to the vault. The result goes back into the text field, and only what the owner
then saves counts. Claude is called without tools and outside the vault, so a text cannot make it do anything.
"""
import shutil
import subprocess
import tempfile

from . import knowledge
from .actions import Invalid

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


def available():
    return bool(shutil.which("claude"))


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
    p = prompt(cfg, task, *args, names=True, **kw)
    exe = shutil.which("claude")
    if not exe:
        raise Invalid("Claude Code was not found on this computer")
    cmd = [exe, "-p", "--model", MODEL[task], "--tools", "", "--strict-mcp-config", "--no-session-persistence"]
    with tempfile.TemporaryDirectory(prefix="vault-cockpit-") as empty:
        try:
            r = subprocess.run(cmd, cwd=empty, input=f"{p['system']}\n\n{p['text']}\n", capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=90)
        except subprocess.TimeoutExpired:
            raise Invalid("Claude did not answer in time")
    if r.returncode or not r.stdout.strip():
        raise Invalid((r.stderr or r.stdout).strip()[-300:] or "Claude gave no answer")
    return {"text": r.stdout.strip()}
