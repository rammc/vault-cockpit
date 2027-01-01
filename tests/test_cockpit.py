import json
import shutil
import sys
import tempfile
import threading
import unittest
import unittest.mock
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from vault_cockpit import actions, cleanup, cli, config, connect, fm, generate, init, knowledge, mcp, migrate, pages, questions, search, server, store, structure, texts, writing  # noqa: E402
from vault_cockpit.txn import CheckFailed  # noqa: E402

DEMO = ROOT / "src" / "vault_cockpit" / "demo_vault"


def _rmtree(path):
    """shutil.rmtree that also removes read-only files (git objects on Windows)."""
    import os
    import stat

    def onerror(func, p, _):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    shutil.rmtree(path, onerror=onerror)


def snapshot(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class VaultCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp / "vault"
        shutil.copytree(DEMO, self.vault)
        self.cfg = config.load(self.vault)

    def tearDown(self):
        _rmtree(self.tmp)

    def reconfigure(self, **over):
        data = json.loads((self.vault / "cockpit.json").read_text(encoding="utf-8"))
        for k, v in over.items():
            if isinstance(v, dict):
                data.setdefault(k, {}).update(v)
            else:
                data[k] = v
        (self.vault / "cockpit.json").write_text(json.dumps(data), encoding="utf-8")
        self.cfg = config.load(self.vault)

    def item(self, i):
        return store.parse_item(self.cfg, store.item_path(self.cfg, i))


class FrontmatterTest(unittest.TestCase):
    def test_roundtrip_keeps_unknown_lines(self):
        text = '---\ntitle: "A: b"\nnested:\n  x: 1\nsources:\n  - RAW/a.md\ntags: [a, b]\n---\nbody\n'
        data, body = fm.parse(text)
        self.assertEqual(data["title"], "A: b")
        self.assertEqual(data["sources"], ["RAW/a.md"])
        self.assertEqual(data["tags"], ["a", "b"])
        out = fm.set_fields(text, status="gilt", sources=["RAW/a.md", "RAW/b.md"])
        self.assertIn("nested:\n  x: 1\n", out)
        self.assertIn("sources:\n  - RAW/a.md\n  - RAW/b.md\n", out)
        self.assertIn("tags: [a, b]", out)
        self.assertTrue(out.endswith("---\nbody\n"))
        self.assertEqual(fm.parse(out)[0]["status"], "gilt")

    def test_quotes_when_needed(self):
        self.assertEqual(fm.dump_scalar("plain-slug"), "plain-slug")
        self.assertEqual(fm.dump_scalar("a: b"), '"a: b"')
        self.assertEqual(fm.dump_scalar('say "hi"'), '"say \\"hi\\""')

    def test_block_list_keeps_quotes_on_paths_with_spaces(self):
        text = '---\nsources:\n  - RAW/a.md\n  - "RAW/b c.md"\n---\n'
        data, _ = fm.parse(text)
        out = fm.set_fields(text, sources=data["sources"] + ["RAW/d.md"])
        self.assertIn('  - "RAW/b c.md"', out)
        self.assertEqual(fm.parse(out)[0]["sources"], ["RAW/a.md", "RAW/b c.md", "RAW/d.md"])


class MigrateTest(unittest.TestCase):
    def test_split_row_respects_link_pipes(self):
        cells = migrate.split_row("| [[a|Alias]], [[b]] | text with `x|y` | 2026-01-01 |")
        self.assertEqual(cells, ["[[a|Alias]], [[b]]", "text with `x|y`", "2026-01-01"])

    def test_title(self):
        self.assertEqual(migrate.make_title("Is the deck from 28.09. final? More text."), "Is the deck from 28.09. final?")

    def test_demo_was_migrated_from_fixture(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            v = tmp / "v"
            shutil.copytree(DEMO, v)
            shutil.rmtree(v / "Wiki" / "open")
            shutil.copy(ROOT / "tests" / "fixtures" / "legacy-open.md", v / "Wiki" / "open.md")
            cfg = config.load(v)
            summary, drafts = migrate.run(cfg, write=True)
            self.assertEqual(summary["items"], 14)
            self.assertEqual(summary["by_suggestion"].get("done"), 1)
            self.assertEqual(summary["by_suggestion"].get("duplicate"), 1)
            review = [d for d in drafts if d["decision"]]
            self.assertEqual({d["decision"] for d in review}, {"2026-09-02-hosted-search"})
            self.assertEqual(len(list((v / "Wiki" / "open").glob("*.md"))), 14)
            with self.assertRaises(RuntimeError):
                migrate.run(cfg, write=True)
        finally:
            _rmtree(tmp)


class ItemActionsTest(VaultCase):
    def test_answer_writes_evidence_first(self):
        r = actions.answer(self.cfg, "O-0001", "Cards at launch, invoice in the second release.", "integrate")
        it = self.item("O-0001")
        self.assertEqual(it["status"], "answered")
        self.assertTrue(it["integrate"])
        raw = [f for f in r["files"] if f.startswith("RAW/chat/")]
        self.assertEqual(len(raw), 1)
        self.assertIn(raw[0], it["sources"])
        raw_text = (self.vault / raw[0]).read_text(encoding="utf-8")
        self.assertIn("> Cards at launch, invoice in the second release.", raw_text)
        self.assertIn("## Question (O-0001)", raw_text)
        self.assertIn(f"sources:\n  - {raw[0]}\n", (self.vault / "Wiki/open/O-0001.md").read_text(encoding="utf-8"))
        self.assertIn("O-0001", (self.vault / "Wiki/log.md").read_text(encoding="utf-8"))
        self.assertIn("Queued for Claude", (self.vault / "Wiki/open.md").read_text(encoding="utf-8"))
        actions.integrated(self.cfg, "O-0001")
        self.assertFalse(self.item("O-0001")["integrate"])

    def test_answer_but_still_open(self):
        actions.answer(self.cfg, "O-0002", "Not decided yet, expected in Q4.", "wait", due="2026-12-01")
        it = self.item("O-0002")
        self.assertEqual((it["status"], it["due"]), ("waiting", "2026-12-01"))
        self.assertTrue(it["integrate"])
        self.assertEqual(it["last_answer"]["text"], "Not decided yet, expected in Q4.")
        with self.assertRaises(actions.Invalid):
            actions.answer(self.cfg, "O-0003", "No date given", "wait")

    def test_answer_as_decision(self):
        r = actions.answer(self.cfg, "O-0002", "Garden tools go first.", "decision",
                           {"title": "Garden tools go live first", "subject": "release-order"})
        d = store.parse_decision(self.cfg, store.decision_path(self.cfg, r["decision"]))
        self.assertEqual(d["status"], "valid")
        self.assertEqual(d["subject"], "release-order")
        self.assertTrue(d["integrate"])

    def test_dictation_is_kept_beside_the_wording(self):
        r = actions.answer(self.cfg, "O-0001", "Not before January.", dictated="uh not\n> before uh January")
        raw = (self.vault / next(f for f in r["files"] if f.startswith("RAW/"))).read_text(encoding="utf-8")
        self.assertIn("## Dictation, before it was edited\n\nuh not > before uh January\n", raw)
        self.assertEqual(self.item("O-0001")["last_answer"]["text"], "Not before January.")
        r = actions.answer(self.cfg, "O-0002", "Same words.", dictated=" Same  words.")
        self.assertNotIn("Dictation", (self.vault / next(f for f in r["files"] if f.startswith("RAW/"))).read_text(encoding="utf-8"))
        r = actions.create_decision(self.cfg, "Keep it", "keep-it", "We keep it.", dictated="we uh keep it")
        self.assertIn("we uh keep it", (self.vault / next(f for f in r["files"] if f.startswith("RAW/"))).read_text(encoding="utf-8"))

    @unittest.skipIf(sys.platform == "win32", "uses a shell script as claude")
    def test_wording_with_claude(self):
        from unittest import mock
        folder = self.vault.parent / "bin"
        folder.mkdir()
        fake = folder / "claude"
        fake.write_text('#!/bin/sh\necho warning >&2\npwd\necho "$@"\ncat\n', encoding="utf-8")
        fake.chmod(0o755)
        with mock.patch.object(writing.shutil, "which", return_value=str(fake)):
            out = writing.claude(self.cfg, "smooth", "uh not before January", "en")["text"]
            mail = writing.claude(self.cfg, "mail", "ask Sam", "de", question="Which?", context="Internal")["text"]
        self.assertIn("--tools  --strict-mcp-config", out)
        self.assertNotIn(str(self.vault), out)
        self.assertNotIn("warning", out)
        self.assertIn("Shop relaunch", out)
        self.assertIn("Frage: Which?\n\nHintergrund: Internal", mail)
        for task, text, error in (("smooth", " ", actions.Invalid), ("smooth", "x" * 20000, actions.Invalid), ("rm", "x", KeyError)):
            with self.assertRaises(error):
                writing.prompt(self.cfg, task, text)

    def test_waiting_for_a_person(self):
        self.assertIsNone(self.item("O-0003")["asked"])
        actions.snooze(self.cfg, "O-0003", "2026-01-05", "Sam Miller")
        actions.snooze(self.cfg, "O-0003", "2026-01-09")  # more time does not end the waiting
        actions.snooze(self.cfg, "O-0003", "2026-01-12", "")
        a = self.item("O-0003")["asked"]
        self.assertEqual((a["who"], a["times"], a["since"]), ("Sam Miller", 2, store.today()))
        actions.answer(self.cfg, "O-0003", "Kitchens first.", then="wait", due="2026-02-01", said_by="Sam Miller")
        i = self.item("O-0003")
        self.assertIsNone(i["asked"])  # what is left is a date
        self.assertEqual(i["last_answer"]["by"], "Sam Miller")
        self.assertIn("said by Sam Miller", i["history"][-1])
        data, body = fm.parse((self.vault / i["last_answer"]["path"]).read_text(encoding="utf-8"))
        self.assertEqual((data["from"], data["recorded_by"]), ("Sam Miller", "Alex Example"))
        self.assertIn("## Answer from Sam Miller, as noted by Alex Example", body)
        actions.answer(self.cfg, "O-0004", "My own words.", said_by="Alex Example")
        self.assertNotIn("by", self.item("O-0004")["last_answer"])
        self.assertEqual(store.asked(["2026-12-01 nachgefragt per E-Mail bei Kim, wartet bis 2026-12-08", "2026-12-02 Owner gesetzt: ich"])["who"], "Kim")

    def test_park_and_bring_back(self):
        with self.assertRaises(actions.Invalid):
            actions.park(self.cfg, ["O-0003"], store.today())
        actions.snooze(self.cfg, "O-0012", "2099-02-01")
        self.assertEqual(actions.park(self.cfg, ["O-0003", "O-0004", "O-0012"], "2099-01-01")["parked"], 2)  # O-0012 waits already
        i = self.item("O-0003")
        self.assertEqual((i["status"], i["due"], i["parked"]), ("waiting", "2099-01-01", True))
        self.assertFalse(self.item("O-0012")["parked"])
        self.assertEqual(actions.unpark(self.cfg)["back"], 2)
        self.assertEqual((self.item("O-0003")["status"], self.item("O-0012")["status"]), ("open", "waiting"))

    def test_park_what_is_overdue(self):
        for i, who in (("O-0003", None), ("O-0004", "Kim")):
            actions.snooze(self.cfg, i, "2099-02-01", who)
            p = store.item_path(self.cfg, i)
            p.write_text(p.read_text(encoding="utf-8").replace("2099-02-01", "2026-01-02"), encoding="utf-8")
        self.assertEqual(actions.park(self.cfg, ["O-0003", "O-0004"], "2099-01-01")["parked"], 1)
        self.assertEqual((self.item("O-0003")["due"], self.item("O-0003")["parked"], self.item("O-0004")["due"]), ("2099-01-01", True, "2026-01-02"))
        actions.unpark(self.cfg)
        self.assertEqual((self.item("O-0003")["status"], self.item("O-0003")["due"], self.item("O-0003")["parked"]), ("waiting", "2026-01-02", False))

    def test_claude_can_be_switched_off_and_what_went_out_is_noted(self):
        done = unittest.mock.Mock(returncode=0, stdout="Fine.", stderr="")
        with unittest.mock.patch.object(writing.shutil, "which", return_value="/x/claude"), \
                unittest.mock.patch.object(writing.subprocess, "run", return_value=done) as run:
            writing.claude(self.cfg, "smooth", "a secret sentence", "en")
            row = writing.sent(self.cfg)[0]
            self.assertEqual(row["task"], "smooth")
            self.assertGreater(row["titles"], 0)
            self.assertNotIn("secret", writing._file(self.cfg).read_text(encoding="utf-8"))
            writing.switch(self.cfg, False)
            self.assertFalse(writing.available(self.cfg))
            self.assertFalse(config.load(self.vault)["claude"])
            with self.assertRaises(actions.Invalid):
                writing.claude(self.cfg, "smooth", "again", "en")
            with self.assertRaises(actions.Invalid):
                questions.Runner(self.cfg).start()
            self.assertEqual(run.call_count, 1)
            writing.switch(self.cfg, True)
            self.assertTrue(writing.available(self.cfg))
            self.cfg.readonly = True
            with self.assertRaises(actions.Invalid):
                writing.claude(self.cfg, "smooth", "too early", "en")
        self.assertEqual(len(writing.sent(self.cfg)), 1)

    def test_snooze_discard_duplicate_owner_reopen(self):
        actions.snooze(self.cfg, "O-0003", "2026-01-01")
        it = self.item("O-0003")
        self.assertEqual((it["status"], it["due"]), ("waiting", "2026-01-01"))
        self.assertTrue(store.is_due(self.cfg, it))
        actions.reopen(self.cfg, "O-0003")
        self.assertEqual(self.item("O-0003")["due"], "")
        actions.snooze(self.cfg, "O-0003", "2026-01-01", "sam@example.com\n## x")
        self.assertEqual(self.item("O-0003")["status"], "waiting")
        self.assertIn("asked sam@example.com ## x by email, waiting until 2026-01-01", self.item("O-0003")["history"][-1])
        actions.snooze(self.cfg, "O-0003", "2026-01-02", "")
        self.assertIn("asked by email, waiting until 2026-01-02", self.item("O-0003")["history"][-1])
        actions.reopen(self.cfg, "O-0003")
        actions.discard(self.cfg, "O-0006", "Export bug, fixed upstream.")
        self.assertEqual(len(self.item("O-0006")["sources"]), 1)
        actions.duplicate(self.cfg, "O-0013", "O-0004")
        self.assertEqual(self.item("O-0013")["duplicate_of"], "O-0004")
        actions.set_owner(self.cfg, "O-0004", "Sam (team lead)")
        self.assertEqual(self.item("O-0004")["owner"], "Sam (team lead)")
        self.assertIn("[[O-0006]]", (self.vault / "Wiki/open.md").read_text(encoding="utf-8"))

    def test_create_item(self):
        r = actions.create_item(self.cfg, "New question?", "Some text", "work", ["shop-relaunch"])
        self.assertEqual(r["id"], "O-0015")
        self.assertEqual(self.item("O-0015")["pages"], ["shop-relaunch"])

    def test_triage_batch(self):
        r = actions.triage(self.cfg, [{"id": "O-0005", "verdict": "done"},
                                      {"id": "O-0013", "verdict": "duplicate", "other": "O-0004"},
                                      {"id": "O-0009", "verdict": "keep"}])
        self.assertEqual(self.item("O-0005")["status"], "answered")
        self.assertEqual(self.item("O-0013")["status"], "duplicate")
        self.assertEqual(self.item("O-0009")["status"], "open")
        self.assertEqual(self.item("O-0009")["suggestion"], "")
        self.assertIn(r["raw"], self.item("O-0005")["sources"])

    def test_validation(self):
        with self.assertRaises(actions.Invalid):
            actions.answer(self.cfg, "O-0001", "  ")
        with self.assertRaises(KeyError):
            actions.answer(self.cfg, "../../etc", "x")


class DecisionActionsTest(VaultCase):
    SLUG = "2026-09-02-hosted-search"

    def test_hints_attach(self):
        d = [x for x in store.decisions(self.cfg) if x["slug"] == self.SLUG][0]
        self.assertEqual(len(d["hints"]), 2)
        self.assertTrue(d["unconfirmed_triggers"])

    def test_confirm_closes_hints_and_triggers(self):
        actions.review_decision(self.cfg, self.SLUG, "confirm", "Yes, this holds.", confirm_triggers=True)
        d = store.parse_decision(self.cfg, store.decision_path(self.cfg, self.SLUG))
        self.assertEqual(d["status"], "valid")
        self.assertFalse(d["unconfirmed_triggers"])
        self.assertEqual(self.item("O-0011")["status"], "answered")

    def test_supersede(self):
        r = actions.review_decision(self.cfg, self.SLUG, "supersede", "Use it; the filters stay our own component.",
                                    new_title="Use the hosted search, filters as own component")
        old = store.parse_decision(self.cfg, store.decision_path(self.cfg, self.SLUG))
        new = store.parse_decision(self.cfg, store.decision_path(self.cfg, r["decision"]))
        self.assertEqual(old["status"], "superseded")
        self.assertEqual(old["superseded_by"], r["decision"])
        self.assertEqual(new["supersedes"], [self.SLUG])
        self.assertEqual(new["subject"], old["subject"])
        with self.assertRaises(actions.Invalid):
            actions.review_decision(self.cfg, self.SLUG, "withdraw", "again")

    def test_withdraw_needs_words(self):
        with self.assertRaises(actions.Invalid):
            actions.review_decision(self.cfg, "2026-05-20-sprint-demo", "withdraw", "")

    def test_second_valid_decision_for_subject_is_rejected(self):
        before = snapshot(self.vault)
        with self.assertRaises(CheckFailed):
            actions.create_decision(self.cfg, "Skip the demo", "sprint-review", "We skip the sprint demo.")
        self.assertEqual(before, snapshot(self.vault))


class TransactionTest(VaultCase):
    def test_failing_lint_rolls_back_everything(self):
        self.reconfigure(commands={"lint": [sys.executable, "-c", "import sys; sys.exit(1)"], "lint_mode": "exit"})
        before = snapshot(self.vault)
        with self.assertRaises(CheckFailed):
            actions.answer(self.cfg, "O-0001", "Some answer", "integrate")
        self.assertEqual(before, snapshot(self.vault))

    def test_no_regression_mode(self):
        lint = self.vault / "lint.py"
        lint.write_text("import pathlib\nn=len(list(pathlib.Path('RAW/chat').glob('*.md')))\n"
                        "print('Pages: 9')\nprint(f'Broken links: {n}')\nprint('Duplicates: keine')\n")
        self.reconfigure(commands={"lint": [sys.executable, "lint.py"], "lint_mode": "no-regression"})
        before = snapshot(self.vault)
        with self.assertRaises(CheckFailed) as cm:
            actions.answer(self.cfg, "O-0001", "Some answer")
        self.assertIn("Broken links", cm.exception.problems[0])
        self.assertEqual(before, snapshot(self.vault))
        self.reconfigure(commands={"lint_ignore": ["Broken links"]})
        actions.answer(self.cfg, "O-0001", "Some answer")

    def test_index_command_output_is_not_checked_as_a_page(self):
        (self.vault / "Wiki/index.md").write_text("# Index\n", encoding="utf-8")
        (self.vault / "idx.py").write_text("import pathlib\np=pathlib.Path('Wiki/index.md')\np.write_text(p.read_text(encoding='utf-8')+'- x\\n', encoding='utf-8')\n")
        self.reconfigure(commands={"index": [sys.executable, "idx.py"]})
        r = actions.answer(self.cfg, "O-0001", "Indexed answer", "close")
        self.assertIn("Wiki/index.md", r["files"])

    def test_broken_link_is_caught(self):
        before = snapshot(self.vault)
        with self.assertRaises(CheckFailed):
            actions.create_item(self.cfg, "Points nowhere", pages=["does-not-exist"])
        self.assertEqual(before, snapshot(self.vault))

    def test_raw_is_never_overwritten(self):
        from vault_cockpit.txn import Transaction
        raw = self.vault / "RAW/docs/2026-07-10-quote-shop-relaunch.md"
        with self.assertRaises(ValueError):
            with Transaction(self.cfg, "x") as tx:
                tx.write(raw, "changed")
        self.assertIn("Fictional sample", raw.read_text(encoding="utf-8"))

    def test_git_commit(self):
        import subprocess
        subprocess.run(["git", "init", "-q"], cwd=self.vault, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "add", "-A"], cwd=self.vault, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"], cwd=self.vault, check=True)
        (self.vault / "unrelated.txt").write_text("not part of the commit", encoding="utf-8")
        self.reconfigure(git={"commit": True})
        env_cfg = ["-c", "user.email=t@t", "-c", "user.name=t"]
        subprocess.run(["git"] + env_cfg + ["config", "user.email", "t@t"], cwd=self.vault, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.vault, check=True)
        actions.answer(self.cfg, "O-0001", "Committed answer", "close")
        log = subprocess.run(["git", "log", "--stat", "-1"], cwd=self.vault, capture_output=True, text=True).stdout
        self.assertIn("cockpit: answer O-0001", log)
        self.assertIn("Wiki/open/O-0001.md", log)
        status = subprocess.run(["git", "status", "--short"], cwd=self.vault, capture_output=True, text=True).stdout
        self.assertIn("unrelated.txt", status)

    def test_failed_git_commit_rolls_back_files_and_index(self):
        import subprocess
        subprocess.run(["git", "init", "-q"], cwd=self.vault, check=True)
        subprocess.run(["git", "config", "user.email", "t@t"], cwd=self.vault, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.vault, check=True)
        self.reconfigure(git={"commit": True})
        subprocess.run(["git", "add", "-A"], cwd=self.vault, check=True)
        subprocess.run(["git", "commit", "-qm", "init"], cwd=self.vault, check=True)
        before = snapshot(self.vault / "Wiki")
        (self.vault / ".git" / "index.lock").write_text("", encoding="utf-8")  # another git process holds the index
        with self.assertRaises(CheckFailed):
            actions.answer(self.cfg, "O-0001", "Blocked answer", "close")
        (self.vault / ".git" / "index.lock").unlink()
        self.assertEqual(snapshot(self.vault / "Wiki"), before)
        status = subprocess.run(["git", "status", "--short"], cwd=self.vault, capture_output=True, text=True).stdout
        self.assertEqual(status.strip(), "")


class GermanVaultTest(VaultCase):
    """A vault that keeps German status values and field names, like a German-language vault."""

    def test_mapping(self):
        self.reconfigure(vault_language="de", item_status={"open": "offen", "answered": "beantwortet"},
                         decision_status={"proposed": "vorgeschlagen", "valid": "gilt", "superseded": "ersetzt"},
                         decision_fields={"subject": "gegenstand", "superseded_by": "ersetzt_durch", "supersedes": "ersetzt"})
        p = store.decision_path(self.cfg, "2026-05-20-sprint-demo")
        p.write_text(p.read_text(encoding="utf-8").replace("status: valid", "status: gilt").replace("subject:", "gegenstand:"), encoding="utf-8")
        for f in (self.vault / "Wiki/open").glob("*.md"):
            f.write_text(f.read_text(encoding="utf-8").replace("status: open", "status: offen"), encoding="utf-8")
        actions.answer(self.cfg, "O-0001", "Antwort.", "close")
        text = (self.vault / "Wiki/open/O-0001.md").read_text(encoding="utf-8")
        self.assertIn("status: beantwortet", text)
        self.assertIn("## History", text)  # existing heading kept
        self.assertIn("beantwortet (Beleg:", text)
        raw = next((self.vault / "RAW/chat").glob("*o-0001.md")).read_text(encoding="utf-8")
        self.assertIn("von: Alex Example", raw)
        self.assertIn("## Antwort (wörtlich)", raw)
        d = store.parse_decision(self.cfg, p)
        self.assertEqual((d["status"], d["subject"]), ("valid", "sprint-review"))
        self.assertIn("Offene Fragen und Lücken", generate.overview(self.cfg))


class ServerTest(VaultCase):
    def setUp(self):
        super().setUp()
        from http.server import ThreadingHTTPServer
        from vault_cockpit.server import make_handler
        import socket
        s = socket.socket(); s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]; s.close()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.port), make_handler(self.cfg, "tok", self.port))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def req(self, path, body=None, token="tok", host=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", method="POST" if body is not None else "GET",
                                   data=json.dumps(body).encode() if body is not None else None)
        r.add_header("Content-Type", "application/json")
        if token:
            r.add_header("X-Cockpit-Token", token)
        if host:
            r.add_header("Host", host)
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_flow(self):
        code, page = self.req("/")
        self.assertEqual(code, 200)
        self.assertIn(b'let TOKEN = "tok"', page)
        self.assertEqual(self.req("/icon.svg")[0], 200)
        code, st = self.req("/api/state")
        st = json.loads(st)
        self.assertEqual(len(st["items"]), 14)
        self.assertEqual(len(st["decisions"]), 4)
        code, _ = self.req("/api/items/O-0001/answer", {"text": "x"}, token="wrong")
        self.assertEqual(code, 403)
        code, _ = self.req("/api/state", host="evil.example:80")
        self.assertEqual(code, 403)
        code, out = self.req("/api/items/O-0001/answer", {"text": "Answer via HTTP", "then": "close"})
        self.assertEqual(code, 200, out)
        code, out = self.req("/api/items/O-0001/answer", {"text": ""})
        self.assertEqual(code, 400)
        code, out = self.req("/api/items", {"title": "Broken", "pages": ["nope"]})
        self.assertEqual(code, 409)
        self.assertIn("broken link", json.loads(out)["problems"][0])



class FlatVaultTest(unittest.TestCase):
    """A plain Obsidian vault: no Wiki/ folder, no overview page, RAW evidence inside the vault, no git."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.vault = self.tmp
        (self.vault / "Notes").mkdir()
        (self.vault / "Notes/garden.md").write_text("---\ntitle: Garden\n---\n# Garden\n", encoding="utf-8")
        (self.vault / "cockpit.json").write_text(json.dumps({"paths": {
            "wiki": ".", "items": "Open", "overview": "Open.md", "log": "log.md", "decisions": ["Decisions"],
            "raw_answers": "Sources/answers", "raw_decisions": "Sources/decisions"}}), encoding="utf-8")
        self.cfg = config.load(self.vault)

    def tearDown(self):
        _rmtree(self.tmp)

    def test_fresh_vault_flow(self):
        summary, drafts = migrate.run(self.cfg, write=True)
        self.assertEqual((summary["items"], drafts), (0, []))
        r = actions.create_item(self.cfg, "When to plant tomatoes?", "", "", ["garden"])
        actions.answer(self.cfg, r["id"], "Mid May.", "integrate")
        d = actions.create_decision(self.cfg, "Grow tomatoes in pots", "tomatoes", "We grow them in pots.")
        raw = sorted(p.name for p in (self.vault / "Sources/decisions").iterdir())
        self.assertEqual(raw, [f"{d['decision']}.md"])
        actions.create_item(self.cfg, "Which variety?", "", "", ["garden"])
        self.assertIn("## Open items", (self.vault / "Open.md").read_text(encoding="utf-8"))

    def test_link_check_can_be_switched_off(self):
        with self.assertRaises(CheckFailed):
            actions.create_item(self.cfg, "Compost?", "", "", ["no-such-page"])
        self.cfg.data["check_links"] = False
        actions.create_item(self.cfg, "Compost?", "", "", ["no-such-page"])



class McpTest(VaultCase):
    def setUp(self):
        super().setUp()
        self.server = mcp.Server(self.cfg)

    def rpc(self, method, version=mcp.MODERN, **params):
        params["_meta"] = {mcp.META + "protocolVersion": version, mcp.META + "clientCapabilities": {}}
        return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    def call(self, name, **args):
        r = self.rpc("tools/call", name=name, arguments=args)["result"]
        text = r["content"][0]["text"]
        return text if r["isError"] else json.loads(text)

    def test_modern_protocol(self):
        d = self.rpc("server/discover")["result"]
        self.assertEqual((d["supportedVersions"], d["resultType"]), ([mcp.MODERN], "complete"))
        listed = self.rpc("tools/list")["result"]
        self.assertIn("ttlMs", listed)
        self.assertEqual(len(listed["tools"]), 11)
        err = self.rpc("tools/list", version="1900-01-01")["error"]
        self.assertEqual((err["code"], err["data"]["supported"]), (-32022, [mcp.MODERN]))
        self.assertEqual(self.rpc("resources/list")["error"]["code"], -32601)
        self.assertEqual(self.rpc("tools/call", name="nope")["error"]["code"], -32602)
        bare = self.server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(bare["error"]["code"], -32602)

    def test_handshake_protocol(self):
        def send(method, **params):
            return self.server.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        r = send("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "t", "version": "1"})
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(send("ping")["result"], {})
        self.assertNotIn("resultType", send("tools/list")["result"])
        self.assertFalse(send("tools/call", name="get_inbox")["result"]["isError"])

    def test_agent_loop(self):
        new = self.call("add_open_item", title="Which font?", pages=["product-filters"], origin="Ingest")
        self.assertEqual(self.call("list_open_items", query="which font")["items"][0]["id"], new["id"])
        self.assertIn("not in the inbox", self.call("mark_integrated", id=new["id"]))
        actions.answer(self.cfg, new["id"], "The system font.", "integrate")
        entry = self.call("get_inbox")["entries"][0]
        self.assertEqual((entry["id"], entry["answer"]["text"]), (new["id"], "The system font."))
        self.call("mark_integrated", id=new["id"])
        self.assertEqual(self.call("get_inbox")["total"], 0)
        self.assertEqual(self.item(new["id"])["status"], "answered")

    def test_domain_follows_the_page(self):
        new = self.call("add_open_item", title="Which grout?", pages=["kitchen-renovation"])
        self.assertEqual(self.item(new["id"])["domain"], "personal")

    def test_suggest_leaves_the_item_open(self):
        self.call("suggest_triage", id="O-0014", verdict="done", reason="See the plan.")
        self.assertEqual((self.item("O-0014")["suggestion"], self.item("O-0014")["status"]), ("done", "open"))
        self.assertIn("other item", self.call("suggest_triage", id="O-0014", verdict="duplicate", reason="same"))
        self.call("suggest_triage", id="O-0014", verdict="keep", reason="")
        self.assertEqual(self.item("O-0014")["suggestion"], "")

    def test_failures_write_nothing(self):
        before = snapshot(self.vault)
        self.assertIn("nothing was written", self.call("add_open_item", title="x", pages=["no-such-page"]))
        self.assertIn("Not found", self.call("add_open_item", title="x", decision="no-such-decision"))
        self.assertIn("title is required", self.call("add_open_item"))
        self.assertIn("unknown argument", self.call("get_open_item", id="O-0001", status="answered"))
        self.assertIn("must be of type", self.call("list_open_items", limit="5"))
        self.assertIn("Not found", self.call("get_open_item", id="../../etc/passwd"))
        self.assertEqual(snapshot(self.vault), before)

    def test_no_tool_answers_closes_or_decides(self):
        self.assertEqual([n for n, (_, s) in mcp.TOOLS.items() if not s["annotations"]["readOnlyHint"]],
                         ["add_open_item", "suggest_triage", "suggest_cleanup", "mark_integrated"])

    def test_process_keeps_stdout_clean(self):
        import os
        import subprocess
        noisy = [sys.executable, "-c", "import os; os.write(1, b'noise')"]
        self.reconfigure(commands={"index": noisy})
        meta = {mcp.META + "protocolVersion": mcp.MODERN, mcp.META + "clientCapabilities": {}}
        lines = [json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {
            "name": "add_open_item", "arguments": {"title": "Größe?"}, "_meta": meta}}, ensure_ascii=False), "not json"]
        p = subprocess.run([sys.executable, "-m", "vault_cockpit", "--vault", str(self.vault), "mcp"],
                           input=("\n".join(lines) + "\n").encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           env=dict(os.environ, PYTHONPATH=str(ROOT / "src")), timeout=60)
        out = [json.loads(l) for l in p.stdout.decode("utf-8").splitlines()]
        self.assertEqual((p.returncode, len(out)), (0, 2), p.stderr)
        self.assertFalse(out[0]["result"]["isError"], out[0])
        self.assertEqual(out[1]["error"]["code"], -32700)


class FirstStepsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()

    def tearDown(self):
        _rmtree(self.tmp)

    def page(self, name, text):
        p = self.tmp / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def cli(self, *args, answer=None):
        import contextlib
        import io
        from unittest import mock
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch("builtins.input", side_effect=[answer] if answer else EOFError):
            cli.main(["--vault", str(self.tmp), *args])
        return out.getvalue()

    def test_init_asks_and_never_overwrites(self):
        self.page("notes/Garden.md", "# Garden\n\nThe garden and the tools.\n")
        with self.assertRaises(SystemExit) as e:
            self.cli("list")
        self.assertIn(" init`", str(e.exception.code))
        self.assertIn("Nothing written", self.cli("init"))
        self.assertFalse((self.tmp / "cockpit.json").exists())
        self.cli("init", answer="y")
        self.assertEqual(config.load(self.tmp)["paths"]["wiki"], "notes")
        self.cli("add", "First question?", "--page", "Garden")
        self.assertEqual(len(server.state(config.load(self.tmp))["items"]), 1)
        before = (self.tmp / "cockpit.json").read_bytes()
        self.assertIn("already exists", self.cli("init", "--yes"))
        self.assertEqual((self.tmp / "cockpit.json").read_bytes(), before)

    def test_init_finds_the_words_of_a_german_vault(self):
        for area in ("beruf", "privat"):
            for n in (1, 2):
                self.page(f"Wiki/{area}/entscheidungen/2026-0{n}-01-{area}.md",
                          f"---\ntitle: E\ntype: entscheidung\ndomain: {area}\nstatus: gilt\nentschieden_von: ich\n---\n\nDas ist die Wahl.\n")
        self.page("Wiki/beruf/quellen/2026-03-01-brief.md", "---\ntitle: B\ntype: quelle\ndomain: beruf\nstatus: aktiv\n"
                  "updated: 2026-03-02\n---\n\nDer Brief ist nicht lang. [nicht gelesen]\n")
        p, _, _ = init.propose(self.tmp)
        self.assertEqual((p["vault_language"], p["types"]["source"], p["unread_marker"]), ("de", "quelle", "[nicht gelesen]"))
        self.assertEqual(p["paths"]["decisions"], ["Wiki/*/entscheidungen"])
        self.assertEqual(p["decision_fields"]["decided_by"], "entschieden_von")
        self.assertEqual(p["knowledge"]["active_status"], ["aktiv"])

    def test_a_hand_written_list_is_never_replaced(self):
        text = "# Open questions\n\n## Shop\n\n- Which payment methods do we offer?\n- Who signs the contract?\n"
        self.page("Wiki/open.md", text)
        self.assertIn("migrate", self.cli("init", "--yes"))
        cfg = config.load(self.tmp)
        with self.assertRaises(CheckFailed):
            actions.create_item(cfg, "New one?")
        self.assertEqual((self.tmp / "Wiki/open.md").read_text(encoding="utf-8"), text)
        self.assertEqual(store.items(cfg), [])
        migrate.run(cfg, write=True)
        actions.create_item(cfg, "New one?")
        self.assertEqual(len(store.items(cfg)), 3)

    def test_demo_copy(self):
        self.cli("demo", "--to", str(self.tmp / "demo"))
        self.assertEqual(snapshot(self.tmp / "demo"), snapshot(DEMO))

    def test_missing_settings(self):
        shutil.copytree(DEMO, self.tmp / "v")
        f = self.tmp / "v" / "cockpit.json"
        data = json.loads(f.read_text(encoding="utf-8"))
        del data["unread_marker"], data["types"]
        f.write_text(json.dumps(data), encoding="utf-8")
        new = init.missing(self.tmp / "v", init.propose(self.tmp / "v")[0])
        self.assertEqual((new["unread_marker"], new["types"]["source"]), ("[unread]", "quelle"))


class OtherVaultsTest(unittest.TestCase):
    """Vaults made with other tools and other habits: detect, read, then write without breaking them."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()

    def tearDown(self):
        _rmtree(self.tmp)

    def page(self, name, text, day=None):
        import os
        import time
        p = self.tmp / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text.encode("utf-8"))
        if day:
            ts = time.mktime(time.strptime(day + " 12", "%Y-%m-%d %H"))
            os.utime(p, (ts, ts))
        return p

    def open(self):
        cfg = init.preview(self.tmp)
        return cfg, knowledge.scan(cfg)

    def stale(self):
        cfg, pages_ = self.open()
        return {r["slug"]: [s["slug"] for s in r["new_sources"]] for r in knowledge.stale(cfg, pages_)}

    def test_obsidian_without_properties(self):
        (self.tmp / ".obsidian").mkdir()
        self.page(".obsidian/templates.json", '{"folder": "Meta/Forms"}')
        self.page(".trash/Old.md", "# Old")
        self.page("Meta/Forms/Daily.md", "# {{title}}")
        self.page("Garden/Tomatoes.md", "# Tomatoes\n\nThe [[garden/soil#Lime|soil]] is fine. ![[bed.png]]\n", "2026-01-10")
        self.page("Garden/Soil.md", "The soil. See [[Tomatoes\\|them]].\n", "2026-01-10")
        self.page("Clippings/2026-03-01 Blight.md", "The blight. About [[tomatoes]].\n", "2026-03-02")
        cfg, p = self.open()
        self.assertEqual(set(p), {"Tomatoes", "Soil", "2026-03-01 Blight"})
        self.assertEqual((p["Tomatoes"]["out"], p["Soil"]["out"]), ({"Soil"}, {"Tomatoes"}))
        self.assertEqual((p["Tomatoes"]["updated"], p["Tomatoes"]["dated"], p["Tomatoes"]["title"]), ("2026-01-10", "file", "Tomatoes"))
        self.assertTrue(cfg["check_links"])
        self.assertEqual(self.stale(), {"Tomatoes": ["2026-03-01 Blight"]})

    def test_sources_known_by_their_folder(self):
        self.page("wiki/concepts/sleep.md", "---\ntitle: Sleep\ntags:\n- health\n- rest\nupdated: 2026-01-01\n---\nThe sleep.\n")
        self.page("wiki/sources/study.md", "---\ntitle: Study\nupdated: 2026-05-01\n---\nOn [[sleep]].\n")
        cfg, p = self.open()
        self.assertEqual(cfg["paths"]["sources"], ["wiki/sources"])
        self.assertEqual(p["sleep"]["data"]["tags"], ["health", "rest"])
        self.assertEqual(self.stale(), {"sleep": ["study"]})

    def test_markdown_links(self):
        for n in "abc":
            self.page(f"docs/{n}.md", f"---\ntype: page\nupdated: 2026-01-01\n---\n[x](<my source.md>) [w](https://x.org/a.md)\n")
        self.page("docs/deep/d.md", "---\ntype: page\nupdated: 2026-01-01\n---\n[a](../a.md#top)\n")
        self.page("docs/my source.md", "---\ntype: source\ndate: 2026-02-01\n---\n[d](deep/d.md) [a](a.md)\n")
        _, p = self.open()
        self.assertEqual((p["a"]["out"], p["d"]["out"]), ({"my source"}, {"a"}))
        self.assertEqual(self.stale(), {"d": ["my source"]})

    def test_same_name_in_two_folders(self):
        self.page("Wiki/north/plan.md", "---\ntitle: North\nupdated: 2026-01-01\n---\nThe plan.\n")
        self.page("Wiki/south/plan.md", "---\ntitle: South\nupdated: 2026-01-01\n---\nThe plan.\n")
        self.page("Wiki/south/team.md", "---\ntitle: Team\nupdated: 2026-01-01\n---\n[[plan]] and [[north/plan]]\n")
        cfg, p = self.open()
        self.assertEqual(set(p), {"north/plan", "south/plan", "team"})
        self.assertEqual(p["team"]["out"], {"north/plan", "south/plan"})
        init.write(self.tmp, init.propose(self.tmp)[0])
        cfg = config.load(self.tmp)
        actions.care(cfg, "south/plan", "verify")
        self.assertIn("last_verified", (self.tmp / "Wiki/south/plan.md").read_text(encoding="utf-8"))
        self.assertNotIn("last_verified", (self.tmp / "Wiki/north/plan.md").read_text(encoding="utf-8"))
        actions.create_item(cfg, "Which plan?", pages=["south/plan"])

    def test_logseq(self):
        self.page("logseq/config.edn", "{}")
        self.page("logseq/bak/pages/Tea.md", "- old")
        self.page("pages/Tea.md", "type:: note\nupdated:: [[2026-01-05]]\nalias:: Chai, Green Tea\n\n- The tea [[drinks/Water]]\n")
        self.page("pages/drinks___Water.md", "type:: note\nupdated:: 2026-01-05\n- The water\n")
        self.page("journals/2026_02_01.md", "- the day [[Tea]]\n")
        _, p = self.open()
        self.assertEqual(set(p), {"Tea", "drinks___Water", "2026_02_01"})
        self.assertEqual((p["Tea"]["updated"], p["Tea"]["out"]), ("2026-01-05", {"drinks___Water"}))
        init.write(self.tmp, init.propose(self.tmp)[0])
        actions.care(config.load(self.tmp), "Tea", "verify")
        text = (self.tmp / "pages/Tea.md").read_text(encoding="utf-8")
        self.assertNotIn("---", text)
        self.assertIn(f"alias:: Chai, Green Tea\nlast_verified:: {store.today()}\n\n- The tea", text)

    def test_notion_export(self):
        a, b = "0" * 31 + "a", "0" * 31 + "b"
        self.page(f"Export/Trip {a}.md", f"# Trip\n\nStatus: Active\nLast edited time: March 2, 2026 9:15 AM\n\nThe [Hotel](Hotel%20{b}.md)\n")
        self.page(f"Export/Hotel {b}.md", "# Hotel\n\nLast edited time: 3. März 2026\n\nThe hotel.\n")
        cfg, p = self.open()
        trip = p[f"Trip {a}"]
        self.assertEqual((trip["title"], trip["updated"], trip["out"]), ("Trip", "2026-03-02", {f"Hotel {b}"}))
        self.assertEqual(p[f"Hotel {b}"]["updated"], "2026-03-03")

    def test_a_mark_keeps_the_age_of_a_page_without_a_date(self):
        self.page("Notes/Bread.md", "# Bread\r\n\r\nThe bread.\r\n", "2026-01-10")
        self.page("Notes/Flour.md", "# Flour\n\nThe flour.\n", "2026-01-10")
        init.write(self.tmp, init.propose(self.tmp)[0])
        cfg = config.load(self.tmp)
        actions.care(cfg, "Bread", "request")
        p = knowledge.scan(cfg)["Bread"]
        self.assertEqual((p["updated"], p["dated"], p["requested"]), ("2026-01-10", "field", store.today()))
        raw = (self.tmp / "Notes/Bread.md").read_bytes()
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))

    def test_dates_from_git(self):
        import os
        import subprocess

        def git(*a, day="2026-01-01"):
            env = dict(os.environ, GIT_AUTHOR_DATE=day + "T12:00:00", GIT_COMMITTER_DATE=day + "T12:00:00")
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *a], cwd=self.tmp, check=True,
                           capture_output=True, env=env)
        git("init", "-q")
        self.page("Notes/Käse.md", "The cheese.\n")
        self.page("Notes/Milk.md", "The milk.\n")
        git("add", "-A")
        git("commit", "-qm", "1")
        self.page("Notes/Milk.md", "The milk is fresh.\n")
        git("commit", "-qam", "2", day="2026-02-01")
        _, p = self.open()
        self.assertEqual([(p[k]["updated"], p[k]["dated"]) for k in ("Käse", "Milk")], [("2026-01-01", "git"), ("2026-02-01", "git")])
        self.page("Notes/Milk.md", "The milk is sour.\n")
        self.assertEqual(self.open()[1]["Milk"]["dated"], "file")

    def test_only_read_until_confirmed(self):
        self.page("Notes/Bread.md", "# Bread\n\nThe bread.\n")
        cfg, _ = self.open()
        before = snapshot(self.tmp)
        with self.assertRaises(CheckFailed):
            actions.create_item(cfg, "New?")
        self.assertTrue(server.state(cfg)["config"]["readonly"])
        self.assertEqual({f["label"] for f in server.setup(cfg)["found"]}, {"pages", "lang", "dates"})
        self.assertEqual(snapshot(self.tmp), before)
        server.confirm(cfg)
        self.assertFalse(server.state(cfg)["config"]["readonly"])
        self.assertEqual({k: v for k, v in snapshot(self.tmp).items() if k != "cockpit.json"}, before)
        actions.create_item(cfg, "New?", pages=["Bread"])
        with self.assertRaises(actions.Invalid):
            server.confirm(cfg)

    def test_app_mode(self):
        import subprocess
        env = dict(__import__("os").environ, PYTHONPATH=str(ROOT / "src"), VAULT_COCKPIT_COMMAND="/My App/vault-cockpit")
        p = subprocess.Popen([sys.executable, "-m", "vault_cockpit", "--vault", str(self.tmp), "serve", "--app", "--port", "0"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env)
        lines = [p.stdout.readline() for _ in range(1)]
        url = json.loads(lines[0])["url"]
        with urllib.request.urlopen(url + "api/state") as r:
            s = json.load(r)
        self.assertTrue(s["config"]["readonly"])
        with urllib.request.urlopen(url + "api/claude") as r:
            self.assertIn("vault-cockpit", json.load(r)["add"])
        p.stdin.close()
        self.assertEqual(p.wait(10), 0)
        p.stdout.close()
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_dates(self):
        for text, want in {"2026-01-02T10:00": "2026-01-02", "January 1, 2026 3:04 PM": "2026-01-01", "3. März 2026": "2026-03-03",
                           "03.02.2026": "2026-02-03", "[[Jan 1st, 2026]]": "2026-01-01", "01/02/2026": "", "soon": ""}.items():
            self.assertEqual(pages.date(text), want, text)

    def test_browser_texts_are_complete(self):
        import re
        html = (ROOT / "src/vault_cockpit/web/index.html").read_text(encoding="utf-8")
        en, de = html.split("  de: {\n")[0].split("  en: {\n")[1], html.split("  de: {\n")[1].split("\n  }\n")[0]
        for part in (en, de):
            for k in [f"fn_{k}" for k in init.TEXTS] + [f"fl_{k}" for k in init.LABELS]:
                self.assertRegex(part, r"\b" + k + ":")
        strip = lambda x: set(re.findall(r"(?:^|, |\s{4})(\w+):\"", x))
        self.assertEqual(strip(en), strip(de))


class KnowledgeTest(VaultCase):
    def slugs(self):
        return [r["slug"] for r in knowledge.stale(self.cfg)]

    def page(self, slug):
        return fm.parse(store.wiki_pages(self.cfg).get(slug).read_text(encoding="utf-8"))[0]

    def test_stale_pages(self):
        rows = {r["slug"]: r for r in knowledge.stale(self.cfg)}
        self.assertEqual(set(rows), {"shop-relaunch", "payment-options", "product-filters"})
        self.assertEqual(rows["payment-options"]["new_sources"][0]["slug"], "2026-11-20-supplier-call")

    def test_citing_the_source_settles_a_page(self):
        p = store.wiki_pages(self.cfg).get("payment-options")
        p.write_text(p.read_text(encoding="utf-8") + "\nHigher fee (Source: [[2026-11-20-supplier-call]]).\n", encoding="utf-8")
        self.assertNotIn("payment-options", self.slugs())

    def test_request_goes_through_the_inbox(self):
        actions.care(self.cfg, "payment-options", "request")
        self.assertNotIn("payment-options", self.slugs())
        e = knowledge.inbox(self.cfg)[0]
        self.assertEqual((e["kind"], e["id"], e["sources"]),
                         ("page", "payment-options", ["Wiki/work/sources/2026-11-20-supplier-call.md"]))
        actions.integrated(self.cfg, "payment-options")
        self.assertEqual(knowledge.inbox(self.cfg), [])
        self.assertNotIn("update_requested", self.page("payment-options"))
        self.assertEqual(str(self.page("payment-options")["last_verified"]), store.today())

    def test_verify_rest_and_clear(self):
        before = store.wiki_pages(self.cfg).get("shop-relaunch").read_text(encoding="utf-8")
        actions.care(self.cfg, "shop-relaunch", "rest")
        self.assertNotIn("shop-relaunch", self.slugs())
        actions.care(self.cfg, "shop-relaunch", "clear")
        self.assertEqual(store.wiki_pages(self.cfg).get("shop-relaunch").read_text(encoding="utf-8"), before)
        actions.care(self.cfg, "shop-relaunch", "verify")
        self.assertNotIn("shop-relaunch", self.slugs())
        with self.assertRaises(KeyError):
            actions.care(self.cfg, "no-such-page", "verify")

    def test_the_daily_share_ends(self):
        self.cfg.data["knowledge"]["per_day"] = 2
        left = lambda: len(server.state(self.cfg)["care"])
        self.assertEqual(left(), 2)
        for n, slug in enumerate(["shop-relaunch", "payment-options"]):
            actions.care(self.cfg, slug, ["rest", "request"][n])
            self.assertEqual(left(), 1 - n)
        self.assertEqual(len(self.slugs()), 1)

    def test_thought(self):
        src = "2026-12-01-shop-newsletter"
        self.assertEqual(len(knowledge.unread(self.cfg)[0]["signals"]), 2)
        actions.read_source(self.cfg, src, "We should try real photos.")
        self.assertEqual(knowledge.unread(self.cfg), [])
        text = store.wiki_pages(self.cfg).get("shop-trends").read_text(encoding="utf-8")
        self.assertIn("(Source: [[2026-12-01-shop-newsletter]]).\n", text)
        e = knowledge.inbox(self.cfg)[0]
        self.assertEqual((e["kind"], e["text"]), ("thought", "We should try real photos."))
        p = store.wiki_pages(self.cfg).get("shop-trends")
        p.write_text(text + f"\nPosition (Thought: [[{e['id']}]]).\n", encoding="utf-8")
        self.assertEqual(knowledge.inbox(self.cfg), [])
        actions.care(self.cfg, "shop-trends", "verify")  # the link to the thought is not a broken link

    SRC = "2026-12-01-shop-newsletter"

    def doubt(self, why="Only two shops were asked."):
        x = knowledge.unread(self.cfg)[0]["signals"][0]
        actions.read_source(self.cfg, self.SRC, doubts=[{"page": x["page"], "text": x["text"], "why": why}])
        return knowledge.doubts(self.cfg)[0]

    def trends(self):
        return store.wiki_pages(self.cfg).get("shop-trends")

    def test_a_doubt_stays_until_the_owner_settles_it(self):
        d = self.doubt()
        lines = self.trends().read_text(encoding="utf-8").split("\n")
        self.assertEqual(sum("[unread]" in l for l in lines), 0)  # read is one thing
        self.assertEqual([l.endswith(f"[doubted: {d['raw'][0]}]") for l in lines if l.startswith("- ")], [True, False])  # true another
        self.assertEqual((d["state"], d["why"], d["source"], d["page"]), ("open", ["Only two shops were asked."], self.SRC, "shop-trends"))
        self.assertIn("> Only two shops were asked.", (self.vault / d["raw"][0]).read_text(encoding="utf-8"))
        self.assertEqual([(e["kind"], e["id"]) for e in knowledge.inbox(self.cfg)], [("doubt", d["id"])])
        p = self.trends()
        p.write_text(p.read_text(encoding="utf-8").replace("Small shops report", "Two small shops report"), encoding="utf-8")
        self.assertFalse(mcp.call_tool(self.cfg, "mark_integrated", {"id": d["id"]})["isError"])
        d = knowledge.doubts(self.cfg)[0]
        self.assertEqual(d["state"], "checked")
        self.assertIn("Two small shops", d["text"])
        self.assertTrue(d["was"].startswith("**Returns:** Small shops"))
        self.assertEqual(knowledge.inbox(self.cfg), [])
        actions.review_doubt(self.cfg, d["id"], "keep", "Which two?")
        d = knowledge.doubts(self.cfg)[0]
        self.assertEqual((d["state"], d["why"], len(d["raw"])), ("open", ["Only two shops were asked.", "Which two?"], 2))
        actions.review_doubt(self.cfg, d["id"], "settle")
        self.assertEqual((knowledge.doubts(self.cfg), knowledge.inbox(self.cfg)), ([], []))
        self.assertIn(f"(Doubt settled: {', '.join(d['raw'])})", self.trends().read_text(encoding="utf-8"))
        actions.care(self.cfg, "shop-trends", "verify")

    def test_two_doubts_on_one_source_keep_both_texts(self):
        x = knowledge.unread(self.cfg)[0]["signals"]
        actions.read_source(self.cfg, self.SRC, doubts=[{"page": s["page"], "text": s["text"], "why": w} for s, w in zip(x, ("First", "Second"))])
        a, b = sorted(knowledge.doubts(self.cfg), key=lambda d: d["why"])
        self.assertEqual((a["why"], b["why"]), (["First"], ["Second"]))
        self.assertNotEqual(a["raw"], b["raw"])
        self.assertEqual([d["was"] for d in (a, b)], [s["text"] for s in x])
        actions.review_doubt(self.cfg, a["id"], "settle")
        self.assertEqual([d["why"] for d in knowledge.doubts(self.cfg)], [["Second"]])

    def test_a_doubt_leaves_the_neighbour_unread(self):
        x = knowledge.unread(self.cfg)[0]["signals"]
        actions.read_source(self.cfg, self.SRC, doubts=[{"page": x[0]["page"], "text": x[0]["text"], "why": ""}], rest=False)
        self.assertEqual([s["text"] for s in knowledge.unread(self.cfg)[0]["signals"]], [x[1]["text"]])
        self.assertNotIn(texts.TEXTS["en"]["read_log"], (self.vault / self.cfg["paths"]["log"]).read_text(encoding="utf-8"))
        actions.read_source(self.cfg, self.SRC)
        self.assertEqual(knowledge.unread(self.cfg), [])
        self.assertEqual(len(knowledge.doubts(self.cfg)), 1)

    def test_a_doubt_the_page_lost_comes_back(self):
        d = self.doubt("")
        p, mark = self.trends(), f" [doubted: {d['raw'][0]}]"
        p.write_text(p.read_text(encoding="utf-8").replace(mark, ""), encoding="utf-8")
        self.assertEqual(knowledge.doubts(self.cfg)[0]["state"], "lost")
        self.assertTrue(knowledge.inbox(self.cfg)[0]["marker_missing"])
        self.assertTrue(mcp.call_tool(self.cfg, "mark_integrated", {"id": d["id"]})["isError"])
        actions.review_doubt(self.cfg, d["id"], "settle")
        self.assertEqual(knowledge.doubts(self.cfg), [])

    def test_a_doubt_about_a_changed_statement_writes_nothing(self):
        before = snapshot(self.vault)
        with self.assertRaises(actions.Invalid):
            actions.read_source(self.cfg, self.SRC, "A thought", doubts=[{"page": "shop-trends", "text": "Something else", "why": ""}])
        self.assertEqual(snapshot(self.vault), before)

    def test_thought_without_a_source(self):
        raw = actions.add_thought(self.cfg, "Photos sell better than words. We should test it.")["path"]
        self.assertTrue(raw.startswith("RAW/thoughts/"))
        e = knowledge.inbox(self.cfg)[0]
        self.assertEqual((e["kind"], e["text"]), ("thought", "Photos sell better than words. We should test it."))
        p = self.trends()
        p.write_text(p.read_text(encoding="utf-8") + f"\nPosition (Thought: {raw}).\n", encoding="utf-8")
        self.assertEqual(knowledge.inbox(self.cfg), [])  # naming the path counts as well as a link
        with self.assertRaises(actions.Invalid):
            actions.add_thought(self.cfg, "  ")

    def test_search(self):
        actions.add_thought(self.cfg, "Real photos before anything else")
        kinds = lambda q: {g["kind"]: g for g in search.search(self.cfg, q)["groups"]}
        g = kinds("real PHOTOS")
        self.assertLessEqual({"page", "thought", "raw"}, set(g))
        self.assertIn("real photos", g["page"]["rows"][0]["note"])
        self.assertIn("item", kinds("O-0001"))
        self.assertIn("decision", kinds("hosted search"))
        self.assertEqual(kinds("photos zeppelin"), {})  # a few words all have to occur
        self.assertIn("page", kinds("I think that real photos lead to fewer returns in shops like ours"))
        self.assertEqual(kinds(" . "), {})
        self.assertIn("thought", kinds("réal phótos"))  # accents do not matter
        actions.snooze(self.cfg, "O-0003", "2099-01-05", "Sam Miller")
        row = kinds("sam miller")["item"]["rows"][0]
        self.assertEqual((row["id"], row["who"]), ("O-0003", "Sam Miller"))
        g = kinds("work")["item"]
        self.assertGreater(g["total"], len(g["rows"]))
        self.assertEqual(len(next(x for x in search.search(self.cfg, "work", "item")["groups"] if x["kind"] == "item")["rows"]), g["total"])

    def test_file_text_stays_in_the_vault(self):
        raw = actions.add_thought(self.cfg, "My own words.")["path"]
        self.assertEqual(search.file_text(self.cfg, raw)["text"], "My own words.")
        (self.tmp / "secret.md").write_text("outside", encoding="utf-8")
        for bad in ("../secret.md", "/etc/hosts", "cockpit.json", ".git/config", "RAW/nothing.md", ""):
            with self.assertRaises(KeyError):
                search.file_text(self.cfg, bad)

    def test_source_text_and_passages(self):
        said = [x["text"] for x in knowledge.unread(self.cfg)[0]["signals"]] + ["Completely unrelated zeppelins"]
        r = search.source_text(self.cfg, self.SRC, said)
        self.assertIn("Small shops report fewer returns", r["passages"][0])
        self.assertIsNone(r["passages"][2])
        self.assertEqual(r["files"][0]["path"], "RAW/docs/2026-12-01-shop-newsletter.md")
        p = store.wiki_pages(self.cfg).get(self.SRC)
        (self.tmp / "secret.md").write_text("outside", encoding="utf-8")
        p.write_text(p.read_text(encoding="utf-8").replace("RAW/docs/2026-12-01-shop-newsletter.md", "../secret.md"), encoding="utf-8")
        r = search.source_text(self.cfg, self.SRC)
        self.assertTrue(r["own"])
        self.assertNotIn("outside", r["files"][0]["text"])
        with self.assertRaises(KeyError):
            search.source_text(self.cfg, "shop-trends")

    def test_areas_changes_and_diff(self):
        import subprocess
        areas = {a["area"]: a for a in knowledge.overview(self.cfg)["areas"]}
        self.assertEqual((areas["work/topics"]["pages"], areas["work/topics"]["behind"]), (3, 2))
        self.assertFalse(knowledge.changes(self.cfg, 30)["git"])
        git = lambda *a: subprocess.run(["git", *a], cwd=self.vault, check=True, capture_output=True)
        git("init", "-q")
        git("add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x", "--date=2026-01-01T00:00:00")
        rows = knowledge.changes(self.cfg, 30)["rows"]  # younger than the period: everything is new
        self.assertIn("shop-trends", [r["slug"] for r in rows])
        self.assertNotIn("2026-12-01-shop-newsletter", [r["slug"] for r in rows])
        self.assertIn(["add", "# Shop trends"], knowledge.diff(self.cfg, "shop-trends", 30)["runs"])
        new = store.wiki_pages(self.cfg).get("shop-trends").with_name("brand-new.md")
        new.write_text("---\ntitle: New\ntype: thema\nupdated: 2026-12-01\n---\n\nHello.\n", encoding="utf-8")
        self.assertIn(("brand-new", 7), [(r["slug"], r["added"]) for r in knowledge.changes(self.cfg, 30)["rows"]])
        self.assertIn(["add", "Hello."], knowledge.diff(self.cfg, "brand-new", 30)["runs"])
        with self.assertRaises(KeyError):
            knowledge.diff(self.cfg, "../cockpit", 30)

    def test_vault_check(self):
        import time
        fake = ("import sys; q = sys.stdin.read(); "
                "sys.exit('boom') if 'planning' in q else print('Text.\\nPAGES: [[payment-options]], [[other]]')")
        runner = questions.Runner(self.cfg)
        with self.assertRaises(actions.Invalid):
            runner.start()
        self.cfg.data["commands"]["ask"] = [sys.executable, "-c", fake]
        runner.start()
        for _ in range(200):
            if not runner.state()["active"]:
                break
            time.sleep(0.05)
        st = runner.state()
        self.assertEqual((st["error"], st["done"], [r["hit"] for r in st["results"]]), ("", 4, [True, False, False, False]))
        last = questions.runs(self.cfg)[0]
        self.assertEqual((last["hits"], last["total"]), (1, 4))
        self.assertTrue(last["rows"]["Who runs the planning round?"]["failed"])

    def test_check_setup(self):
        self.reconfigure(paths={"questions": "", "question_runs": ""})
        shutil.rmtree(self.vault / "checks")
        out = questions.setup(self.cfg)
        self.assertIn("checks/questions.md", out["files"])
        self.assertTrue(self.cfg.public()["ask"])
        qs = questions.questions(self.cfg)
        self.assertEqual(len(qs), questions.STARTERS)
        known = pages.index(self.cfg)
        self.assertTrue(all(known.resolve(q["expected"][0]) for q in qs))
        again = config.load(self.vault)
        self.assertEqual((again["commands"]["ask"], again["paths"]["wiki"]), (questions.ASK, self.cfg["paths"]["wiki"]))
        mine = (self.vault / "checks/questions.md").read_bytes()
        questions.setup(self.cfg)  # questions that exist stay
        self.assertEqual((self.vault / "checks/questions.md").read_bytes(), mine)

    def test_check_setup_keeps_everything_when_it_fails(self):
        self.reconfigure(paths={"questions": "", "question_runs": ""}, commands={"lint": [sys.executable, "-c", "exit(1)"], "lint_mode": "exit"})
        before = snapshot(self.vault)
        with self.assertRaises(CheckFailed):
            questions.setup(self.cfg)
        self.assertEqual(snapshot(self.vault), before)
        self.assertFalse(self.cfg.public()["ask"])

    def test_check_setup_in_a_vault_without_wiki_folder(self):
        flat = self.tmp / "flat"
        flat.mkdir()
        for n in ("Garden", "Tomatoes"):
            (flat / f"{n}.md").write_text(f"---\ntype: note\n---\n# {n}\n\n[[Garden]] [[Tomatoes]]\n", encoding="utf-8")
        init.write(flat, init.propose(flat)[0])
        cfg = config.load(flat)
        self.assertEqual(cfg["paths"]["wiki"], ".")
        questions.setup(cfg)
        self.assertEqual({q["expected"][0] for q in questions.questions(cfg)}, {"Garden", "Tomatoes"})
        self.assertEqual(set(knowledge.scan(cfg)), {"Garden", "Tomatoes"})


class StructureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(_rmtree, self.tmp)

    def page(self, name, body="", **data):
        f = self.tmp / "Wiki" / f"{name}.md"
        f.parent.mkdir(exist_ok=True)
        rows = "".join(f"{k}: {json.dumps(v)}\n" for k, v in data.items())
        f.write_text(f"---\ntitle: {name}\n{rows}---\n{body}\n", encoding="utf-8")

    def test_words_that_look_alike(self):
        same = lambda *w: len(structure.variants(dict.fromkeys(w, 1))) == 1
        for pair in (("meeting-transcript", "meeting-transkript"), ("one-pager", "onepager"), ("event", "events"), ("Präsentation", "praesentation")):
            self.assertTrue(same(*pair), pair)
        for pair in (("sales-ai", "sales-api"), ("release-2025", "release-2026"), ("delivery", "delivery-ai"), ("import", "export")):
            self.assertFalse(same(*pair), pair)

    def test_overview(self):
        for i in range(10):
            self.page(f"topic{i}", type="topic", status="active", summary="x")
        self.page("project", "[[topic1]]", type="project", status="active")
        for i in range(20):
            self.page(f"s{i}", type="source", status="done", topics=[f"topic{i % 9}"], kind="web-page")
        self.page("odd", type="source", status="done", topics=["project", "nowhere"], kind="webpage")
        self.page("loose", type="source", status="done", topics=[], kind="web-page")
        self.page("text", "[[topic2]]", type="source", status="done", kind="web-page")
        self.page("contents", " ".join(f"[[{p.stem}]]" for p in (self.tmp / "Wiki").glob("*.md")))
        before = snapshot(self.tmp)
        o = structure.overview(config.load(self.tmp))
        self.assertEqual(snapshot(self.tmp), before)
        rel = o["relations"][0]
        self.assertEqual((rel["field"], rel["n"], rel["main"]), ("topics", 21, "topic"))
        self.assertEqual([(x["slug"], x["target"]) for x in rel["broken"] + rel["other"]], [("odd", "nowhere"), ("odd", "project")])
        slugs = lambda k: [p["slug"] for p in o[k]["pages"]]
        self.assertEqual(o["lists"], ["contents"])
        self.assertNotIn("", [x["type"] for x in o["types"]])
        self.assertEqual((slugs("loose"), slugs("unnamed"), slugs("orphans")), (["loose"], ["loose", "text"], ["topic9"]))
        self.assertEqual([[v["word"] for v in g] for f in o["words"] if f["field"] == "kind" for g in f["variants"]], [["web-page", "webpage"]])
        self.assertIn(("source", "topics", 1), [(m["type"], m["field"], m["total"]) for m in o["missing"]])

    def test_vault_without_types(self):
        (self.tmp / "Wiki").mkdir()
        (self.tmp / "Wiki" / "a.md").write_text("Just [[b]]", encoding="utf-8")
        o = structure.overview(config.load(self.tmp))
        self.assertEqual((o["types"][0]["type"], o["relations"], o["words"]), ("", [], []))
        self.assertEqual(structure.overview(config.load(self.tmp / "Wiki"))["total"], 0)


class CleanupTest(VaultCase):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.page("a", "tags: [prompt, garden]\nthemes: [b]"), self.page("b", "tags:\n  - prompts\n  - prompt")
        self.c = self.page("c", "tags: [other]\npeople: [b, Alex]")

    def page(self, name, head):
        p = self.cfg.path("wiki") / f"{name}.md"
        p.write_text(f"---\ntitle: {name.upper()}\ntype: topic\ndomain: work\nstatus: active\nupdated: 2026-09-01\nsources: []\n{head}\n---\n# {name}\n\nText #prompts\n", encoding="utf-8")
        return p

    def data(self, p):
        return fm.parse(p.read_text(encoding="utf-8"))[0]

    def test_suggest_apply_and_undo(self):
        before = snapshot(self.vault)
        one = cleanup.suggest(self.cfg, "merge", "tags", "Same word", "prompt", ["prompts"])
        two = cleanup.suggest(self.cfg, "set", "summary", "Missing", "A page: short", page="c")
        three = cleanup.suggest(self.cfg, "move", "people", "A topic", "themes", ["b"], "c")
        self.assertEqual(one["pages"], 1)
        self.assertEqual({k: v for k, v in snapshot(self.vault).items() if ".vault-cockpit" not in k}, before)
        o = cleanup.overview(self.cfg)
        self.assertEqual([(p["slug"], p["words"]) for p in o["open"][0]["pages"]], [("a", ["prompt"]), ("b", ["prompts", "prompt"])])
        out = cleanup.apply(self.cfg, [{"id": x["id"]} for x in (one, two, three)])
        self.assertEqual(out["pages"], 2)
        self.assertEqual(self.data(self.b)["tags"], ["prompt"])
        c = self.data(self.c)
        self.assertEqual((c["summary"], c["people"], c["themes"]), ("A page: short", ["Alex"], ["b"]))
        self.assertIn("Text #prompts", self.b.read_text(encoding="utf-8"))
        self.assertEqual(cleanup.count(self.cfg), 0)
        self.c.write_text(self.c.read_text(encoding="utf-8") + "More\n", encoding="utf-8")
        self.assertEqual(cleanup.undo(self.cfg), {"pages": 1, "kept": 1})
        self.assertEqual(self.b.read_bytes(), before[str(self.b.relative_to(self.cfg.vault))])
        self.assertIn("More", self.c.read_text(encoding="utf-8"))
        self.assertEqual(cleanup.count(self.cfg), 3)
        with self.assertRaises(actions.Invalid):
            cleanup.undo(self.cfg)

    def test_the_owner_picks_the_other_word(self):
        i = cleanup.suggest(self.cfg, "merge", "tags", "Same word", "prompt", ["prompts"])["id"]
        with self.assertRaises(actions.Invalid):
            cleanup.apply(self.cfg, [{"id": i, "to": "unheard"}])
        cleanup.apply(self.cfg, [{"id": i, "to": "prompts"}])
        self.assertEqual((self.data(self.a)["tags"], self.data(self.b)["tags"]), (["prompts", "garden"], ["prompts"]))

    def test_declined_stays_declined(self):
        i = cleanup.suggest(self.cfg, "merge", "tags", "Same word", "prompt", ["prompts"])["id"]
        with self.assertRaises(actions.Invalid):
            cleanup.suggest(self.cfg, "merge", "tags", "Again", "prompts", ["prompt"])
        cleanup.decline(self.cfg, i)
        for to, words in (("prompt", ["prompts"]), ("prompts", ["prompt"])):
            with self.assertRaises(actions.Invalid):
                cleanup.suggest(self.cfg, "merge", "tags", "Again", to, words)

    def test_what_cannot_be_suggested(self):
        for args in (("merge", "tags", "r", "x", ["nowhere"]), ("merge", "title", "r", "x", ["A"]), ("set", "tags", "r", "x", (), "a"),
                     ("set", "summary", "r", "x", (), "nowhere"), ("move", "themes", "r", "sources", ["b"], "a"), ("set", "summary", "r", "a\nb", (), "a")):
            with self.assertRaises(actions.Invalid, msg=args):
                cleanup.suggest(self.cfg, *args)
        d = store.decisions(self.cfg)[0]["slug"]
        with self.assertRaises(actions.Invalid):
            cleanup.suggest(self.cfg, "set", "summary", "r", "x", page=d)

    def test_problems_a_page_had_before_do_not_stop_it(self):
        self.b.write_text(self.b.read_text(encoding="utf-8").replace("domain: work\n", "") + "[[gone]]\n", encoding="utf-8")
        i = cleanup.suggest(self.cfg, "merge", "tags", "Same word", "prompt", ["prompts"])["id"]
        cleanup.apply(self.cfg, [{"id": i}])
        self.assertEqual(self.data(self.b)["tags"], ["prompt"])

    def test_nothing_changes_when_the_lint_fails(self):
        i = cleanup.suggest(self.cfg, "merge", "tags", "Same word", "prompt", ["prompts"])["id"]
        self.reconfigure(commands={"lint": [sys.executable, "-c", "exit(1)"], "lint_mode": "exit"})
        before = snapshot(self.vault)
        with self.assertRaises(CheckFailed):
            cleanup.apply(self.cfg, [{"id": i}])
        self.assertEqual(snapshot(self.vault), before)

    def test_tools(self):
        out = mcp.call_tool(self.cfg, "suggest_cleanup", {"kind": "merge", "field": "tags", "words": ["prompts"], "to": "prompt", "reason": "Same"})
        self.assertFalse(out["isError"], out)
        seen = json.loads(mcp.call_tool(self.cfg, "get_structure", {})["content"][0]["text"])
        self.assertIn("prompt (2), prompts (1)", seen["similar_tags"])
        self.assertEqual(seen["already_suggested"][0]["to"], "prompt")


FAKE_CLAUDE = """#!{python}
import json, os, subprocess, sys
f = {state!r}
have = json.load(open(f)) if os.path.exists(f) else None
a = sys.argv[2:]
if a[0] == "get":
    if not have:
        sys.exit('No MCP server named "vault-cockpit".')
    ok = have[0] != "/broken"
    print("vault-cockpit:\\n  Scope: Local config (private to you in this project)\\n  Status: " + ("✔ Connected" if ok else "✘ Failed to connect"))
    print("  Command: " + have[0] + "\\n  Args: " + " ".join(have[1:]))
elif a[0] == "remove":
    os.remove(f)
elif a[0] == "add":
    if have:
        sys.exit("already exists")
    json.dump(a[a.index("--") + 1:], open(f, "w"))
"""


@unittest.skipIf(sys.platform == "win32", "the stand-in for Claude Code is a script")
class ConnectTest(VaultCase):
    def setUp(self):
        import os
        super().setUp()
        (self.tmp / "bin").mkdir()
        self.registered = self.tmp / "registered.json"
        exe, own = self.tmp / "bin" / "claude", self.tmp / "bin" / "vault cockpit"
        exe.write_text(FAKE_CLAUDE.format(python=sys.executable, state=str(self.registered)), encoding="utf-8")
        own.write_text(f"#!/bin/sh\nPYTHONPATH='{ROOT / 'src'}' exec '{sys.executable}' -m vault_cockpit \"$@\"\n", encoding="utf-8")
        for p in (exe, own):
            p.chmod(0o755)
        patch = unittest.mock.patch.dict(os.environ, PATH=str(self.tmp / "bin"), VAULT_COCKPIT_COMMAND=str(own), PYTHONUTF8="1")
        patch.start()
        self.addCleanup(patch.stop)

    def test_connect(self):
        self.assertEqual(connect.status(self.cfg)["state"], "none")
        self.assertFalse(self.registered.exists())
        now = connect.connect(self.cfg)
        self.assertEqual((now["state"], now["own"]), ("connected", True))
        self.assertEqual(json.loads(self.registered.read_text())[1:], ["--vault", str(self.cfg.vault), "mcp"])

    def test_other_connections(self):
        for entry, state in ((["/broken", "mcp"], "failed"), (["/other/cockpit", "mcp"], "connected"),
                             (["/x", "--vault", "/another", "mcp"], "elsewhere")):
            self.registered.write_text(json.dumps(entry))
            now = connect.status(self.cfg)
            self.assertEqual((now["state"], now["own"]), (state, False))
            self.assertTrue(connect.connect(self.cfg)["own"])

    def test_a_cockpit_that_does_not_start_replaces_nothing(self):
        import os
        self.registered.write_text('["/other/cockpit", "mcp"]')
        os.environ["VAULT_COCKPIT_COMMAND"] = "/does/not/exist"
        with self.assertRaises(actions.Invalid):
            connect.connect(self.cfg)
        self.assertEqual(self.registered.read_text(), '["/other/cockpit", "mcp"]')

    def test_without_claude_or_confirmed_settings(self):
        self.cfg.readonly = True
        with self.assertRaises(actions.Invalid):
            connect.connect(self.cfg)
        self.cfg.readonly = False
        (self.tmp / "bin" / "claude").unlink()
        self.assertEqual(connect.status(self.cfg)["state"], "missing")
        with self.assertRaises(actions.Invalid):
            connect.connect(self.cfg)


if __name__ == "__main__":
    unittest.main()
